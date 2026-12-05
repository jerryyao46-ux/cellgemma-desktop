"""Resolve installation resources independently of writable user state.

Path selection never downloads, copies, renames, or repairs model assets. A
manifest/size check is a startup availability check, not a checksum verification.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile

APP_DIRECTORY = 'CellGemmaDesktop'
MODEL_DIRECTORY = Path('models') / 'google-cellgemma-e4b'
_STATE_DIRECTORIES = ('', 'data', 'data/logs', 'data/runs', 'data/imports',
                      'data/web-profile', 'data/web-cache')
_REQUIRED_MODEL_FILES = {'config.json', 'tokenizer.json', 'tokenizer_config.json',
                         'controls_sample.json', 'kg_sentences.json'}
_DECODERS = ('tahoe', 'emeraldbay', 'sciplex', 'l1000', 'hepg2', 'jurkat', 'k562',
             'rpe1', 'vcc', 'norman', 'parse', 'dong', 'tisch')


@dataclass(frozen=True)
class ResolvedPaths:
    app_root: Path
    web_dir: Path
    state_root: Path
    model_dir: Path


class PathSelectionError(OSError):
    """A selected state/model location needs an explicit user decision."""


def local_state_root() -> Path:
    """Use the Windows user-local location, without any developer-machine path."""
    local = os.environ.get('LOCALAPPDATA')
    base = Path(local).expanduser() if local else Path.home() / 'AppData' / 'Local'
    return (base / APP_DIRECTORY).resolve()


def _probe_writable_directory(directory: Path) -> None:
    """Create/write/close/unlink only our own exclusively-created tiny probe.

    os.access and permission bits do not reliably describe Windows ACLs. Never
    alter permissions or open an existing user file as a writeability test.
    """
    directory.mkdir(parents=True, exist_ok=True)
    descriptor, filename = tempfile.mkstemp(prefix='.cellgemma-write-', suffix='.tmp', dir=directory)
    probe = Path(filename)
    try:
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(b'CellGemma write probe\n')
    finally:
        # filename came from mkstemp in this exact directory; no other file is
        # ever removed. Failure to delete also makes this location unsuitable.
        probe.unlink()


def _prepare_state_root(root: Path) -> None:
    for relative in _STATE_DIRECTORIES:
        _probe_writable_directory(root / relative)


def _bundle_complete(bundle: Path) -> bool:
    """Check manifest containment/sizes and inference assets, without hashing GBs."""
    try:
        manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
        entries = manifest['files']
        if not isinstance(entries, list) or not entries:
            return False
        names = set()
        for entry in entries:
            name, size = entry['path'], entry['size']
            if not isinstance(name, str) or not name or not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                return False
            relative = Path(name)
            asset = (bundle / relative).resolve()
            if relative.is_absolute() or '..' in relative.parts or not asset.is_relative_to(bundle):
                return False
            if name in names or not asset.is_file() or asset.stat().st_size != size:
                return False
            names.add(name)
        required = set(_REQUIRED_MODEL_FILES)
        required.update(f'decoders/{decoder}/{part}' for decoder in _DECODERS
                        for part in ('config.json', 'model.safetensors', 'mean_delta_global.json'))
        index_path = bundle / 'model.safetensors.index.json'
        if index_path.is_file():
            index = json.loads(index_path.read_text(encoding='utf-8'))
            shards = index['weight_map'].values()
            if not shards or any(not isinstance(shard, str) or not shard for shard in shards):
                return False
            required.update(shards)
            required.add('model.safetensors.index.json')
        else:
            required.add('model.safetensors')
        return required.issubset(names)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _has_model_assets(bundle: Path) -> bool:
    if not bundle.exists():
        return False
    if not bundle.is_dir():
        raise PathSelectionError(f'模型路径不是目录：{bundle}')
    # Include unfinished downloads and cache metadata: do not silently abandon
    # an existing large download simply because it lacks a final manifest.
    return any(path.is_file() for path in bundle.rglob('*'))


def choose_paths(app_root, explicit_data_root=None, explicit_model_dir=None) -> ResolvedPaths:
    """Keep portable state when writable; otherwise use LOCALAPPDATA.

    Explicit paths are relative to the current working directory (not the
    installation). Complete bundled models remain usable in a read-only install.
    Partial writable bundles retain their download progress. A partial read-only
    bundle raises an actionable error instead of silently downloading another
    15GB model or modifying the original. Empty bundles use writable state.
    """
    app_root = Path(app_root).expanduser().resolve()
    if explicit_data_root is not None:
        state_root = Path(explicit_data_root).expanduser().resolve()
        try:
            _prepare_state_root(state_root)
        except OSError as exc:
            raise PathSelectionError(f'显式 --data-root 目录不可写：{state_root}\n{exc}') from exc
    else:
        state_root = app_root
        try:
            _prepare_state_root(state_root)
        except OSError as portable_error:
            try:
                state_root = local_state_root()
                _prepare_state_root(state_root)
            except OSError as fallback_error:
                raise PathSelectionError(
                    f'应用目录与用户数据目录均不可写。\n应用：{app_root}\n{portable_error}'
                    f'\n用户数据：{state_root}\n{fallback_error}\n请用 --data-root 指定可写目录。'
                ) from fallback_error

    if explicit_model_dir is not None:
        model_dir = Path(explicit_model_dir).expanduser().resolve()
    else:
        bundle = (app_root / MODEL_DIRECTORY).resolve()
        if _bundle_complete(bundle):
            model_dir = bundle
        elif _has_model_assets(bundle):
            try:
                _probe_writable_directory(bundle)
            except OSError as exc:
                raise PathSelectionError(
                    f'随包模型资产不完整，且模型目录不可写：{bundle}\n'
                    '原资产保持不变，也未开始新下载。请将整个模型目录复制到可写位置，'
                    '使用 --model-dir 指向该副本后执行模型校验与修复；已验证文件可复用。'
                ) from exc
            model_dir = bundle
        else:
            model_dir = state_root / MODEL_DIRECTORY
    return ResolvedPaths(app_root, app_root / 'web', state_root, model_dir)
