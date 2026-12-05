"""Reproducible, source-preserving portable Windows distribution.

Run with .venv\\Scripts\\python.exe scripts\\build_portable.py
--sync-app only refreshes main.py/cellgemma/web and the launcher. It never touches
models/ or data/. No dependency is imported just to discover its hidden imports.
"""
from __future__ import annotations
import argparse
from collections import deque
from datetime import datetime, timezone
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'release' / 'CellGemma Desktop'
BUILD = ROOT / 'build' / 'portable'
ROOT_DISTRIBUTIONS = ['torch', 'transformers', 'accelerate', 'PySide6', 'anndata', 'h5py', 'psutil', 'hf-xet', 'pillow']


def dependency_closure():
    env = default_environment()
    queue = deque((name, '') for name in ROOT_DISTRIBUTIONS)
    processed, distributions, issues = set(), {}, []
    while queue:
        name, extra = queue.popleft()
        key = canonicalize_name(name)
        if (key, extra) in processed:
            continue
        processed.add((key, extra))
        dist = metadata.distribution(name)
        distributions[key] = dist
        for spec in dist.requires or []:
            req = Requirement(spec)
            if req.marker and not req.marker.evaluate({**env, 'extra': extra}):
                continue
            dependency = metadata.distribution(req.name)
            if req.specifier and not req.specifier.contains(dependency.version, prereleases=True):
                issues.append(f'{dist.metadata["Name"]}: requires {req}, found {dependency.version}')
            queue.append((req.name, ''))
            queue.extend((req.name, item) for item in req.extras)
    if issues:
        raise RuntimeError('Dependency constraints are not satisfied:\n' + '\n'.join(sorted(set(issues))))
    return distributions


def copy_file(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        a, b = source.stat(), target.stat()
        if a.st_size == b.st_size and a.st_mtime_ns == b.st_mtime_ns:
            return
    shutil.copy2(source, target)


def copy_tree(source: Path, target: Path, *, stdlib=False):
    for current, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d != '__pycache__' and (not stdlib or d not in {'site-packages', 'test', 'tests', 'idlelib', 'turtledemo', 'ensurepip', 'venv'})]
        relative = Path(current).relative_to(source)
        for name in files:
            if not name.endswith(('.pyc', '.pyo')):
                copy_file(Path(current) / name, target / relative / name)


def copy_distribution(dist, destination):
    count, size = 0, 0
    for item in dist.files or []:
        relative = Path(str(item))
        if relative.is_absolute() or '..' in relative.parts or '__pycache__' in relative.parts or relative.suffix in {'.pyc', '.pyo'}:
            continue
        # RECORD preserves native libraries, QtWebEngine resources/locales,
        # HF metadata, Python sources required by inspect, package data/licenses.
        source = Path(dist.locate_file(item))
        if source.is_file():
            copy_file(source, destination / relative)
            count += 1
            size += source.stat().st_size
    if count == 0:
        raise RuntimeError(f'No wheel files found for {dist.metadata["Name"]}')
    return {'name': dist.metadata['Name'], 'version': dist.version, 'files': count, 'bytes': size}


def bundle_app_local_msvc(runtime: Path):
    """Keep wheel-distributed Microsoft C++ DLLs beside the Python executable.

    torch can be imported before Qt; it must not depend on a development machine's
    System32 MSVC redistributable. CPython's newer vcruntime files stay untouched.
    """
    source = runtime / 'Lib' / 'site-packages' / 'PySide6'
    names = ('msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
             'msvcp140_codecvt_ids.dll', 'concrt140.dll', 'vcomp140.dll',
             'vcamp140.dll', 'vccorlib140.dll')
    if not (source / 'msvcp140.dll').is_file():
        raise FileNotFoundError('The installed PySide6 wheel does not include the required app-local MSVC DLL')
    copied = []
    for name in names:
        if (source / name).is_file():
            copy_file(source / name, runtime / name)
            copied.append({'file': name, 'source': 'PySide6 wheel', 'sha256': hashlib.sha256((runtime/name).read_bytes()).hexdigest()})
    manifest_path = OUTPUT / 'dependency-manifest.json'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['app_local_msvc'] = copied
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return copied


def sync_app():
    if (OUTPUT / 'runtime').is_dir():
        bundle_app_local_msvc(OUTPUT / 'runtime')
    if not (ROOT / 'web' / 'index.html').is_file():
        raise FileNotFoundError('web/index.html is not ready; rerun --sync-app after frontend completion')
    copy_file(ROOT / 'main.py', OUTPUT / 'main.py')
    copy_file(ROOT / 'scripts' / 'build_runtime_selftest.py', OUTPUT / 'runtime-selftest.py')
    for name in ('cellgemma', 'web', 'licenses', 'license', 'docs'):
        if (ROOT / name).is_dir():
            copy_tree(ROOT / name, OUTPUT / name)
    for name in ('README.md', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_NOTICES.txt', 'LICENSE', 'LICENSE.txt', 'NOTICE', 'CONTRIBUTING.md', 'SECURITY.md', 'CHANGELOG.md'):
        if (ROOT / name).is_file():
            copy_file(ROOT / name, OUTPUT / name)
    csc = Path(os.environ['WINDIR']) / 'Microsoft.NET' / 'Framework64' / 'v4.0.30319' / 'csc.exe'
    command = [str(csc), '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/reference:System.Windows.Forms.dll', '/out:' + str(OUTPUT / 'CellGemma Desktop.exe')]
    icon = ROOT / 'web' / 'icon.ico'
    if icon.is_file():
        command.append('/win32icon:' + str(icon))
    desktop_manifest = ROOT / 'scripts' / 'desktop.manifest'
    command.append('/win32manifest:' + str(desktop_manifest))
    launcher_source = ROOT / 'scripts' / 'build_launcher.cs'
    command.append(str(launcher_source))
    input_hashes = {'source_sha256': hashlib.sha256(launcher_source.read_bytes()).hexdigest(), 'icon_sha256': hashlib.sha256(icon.read_bytes()).hexdigest() if icon.is_file() else None, 'manifest_sha256': hashlib.sha256(desktop_manifest.read_bytes()).hexdigest()}
    fingerprint = BUILD / 'launcher-fingerprint.json'
    previous = json.loads(fingerprint.read_text(encoding='utf-8')) if fingerprint.is_file() else None
    if previous != input_hashes or not (OUTPUT / 'CellGemma Desktop.exe').is_file():
        subprocess.run(command, check=True)
        fingerprint.write_text(json.dumps(input_hashes, indent=2), encoding='utf-8')
    (OUTPUT / 'CellGemma Desktop.exe.config').write_text('<?xml version="1.0" encoding="utf-8"?><configuration><startup><supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.8"/></startup><runtime><AppContextSwitchOverrides value="Switch.System.IO.UseLegacyPathHandling=false;Switch.System.IO.BlockLongPaths=false"/></runtime></configuration>\n', encoding='utf-8')
    files = [OUTPUT / 'main.py', OUTPUT / 'CellGemma Desktop.exe', OUTPUT / 'CellGemma Desktop.exe.config', OUTPUT / 'runtime-selftest.py']
    files.extend(OUTPUT / name for name in ('README.md', 'THIRD_PARTY_NOTICES.md', 'THIRD_PARTY_NOTICES.txt', 'LICENSE', 'LICENSE.txt', 'NOTICE', 'CONTRIBUTING.md', 'SECURITY.md', 'CHANGELOG.md') if (OUTPUT / name).is_file())
    for name in ('cellgemma', 'web', 'licenses', 'license', 'docs'):
        if (OUTPUT / name).is_dir():
            files.extend(p for p in (OUTPUT / name).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    hashes = {str(p.relative_to(OUTPUT)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}
    (OUTPUT / 'app-manifest.json').write_text(json.dumps({'updated_utc': datetime.now(timezone.utc).isoformat(), 'sha256': hashes}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('App and launcher synchronized: ' + str(OUTPUT), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sync-app', action='store_true')
    parser.add_argument('--runtime-only', action='store_true')
    parser.add_argument('--plan', action='store_true')
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    if not args.sync_app:
        distributions = dependency_closure()
        print('\n'.join(f'{key}=={dist.version}' for key, dist in sorted(distributions.items())), flush=True)
        if args.plan:
            return
        runtime = OUTPUT / 'runtime'
        runtime.mkdir(exist_ok=True)
        base = Path(sys.base_prefix)
        for name in ('python.exe', 'pythonw.exe', 'python3.dll', f'python{sys.version_info.major}{sys.version_info.minor}.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt'):
            copy_file(base / name, runtime / name)
        copy_tree(base / 'Lib', runtime / 'Lib', stdlib=True)
        copy_tree(base / 'DLLs', runtime / 'DLLs')
        # No import site: registry, user-site, PYTHONPATH, .pth and global installs
        # are deliberately ignored. '..' is this distribution's application root.
        (runtime / f'python{sys.version_info.major}{sys.version_info.minor}._pth').write_text('Lib\nDLLs\nLib/site-packages\n..\n', encoding='ascii')
        packaged = []
        for key, dist in sorted(distributions.items()):
            print(f'Copy {key} {dist.version}', flush=True)
            packaged.append(copy_distribution(dist, runtime / 'Lib' / 'site-packages'))
        manifest = {'format': 'isolated-cpython-portable', 'python': sys.version, 'architecture': 'windows-x86_64', 'created_utc': datetime.now(timezone.utc).isoformat(), 'packages': packaged, 'model_included': False, 'system_requirements': ['Windows 10/11 x64', '.NET Framework 4.8 (built into supported Windows)', 'NVIDIA driver for CUDA inference; CPU is supported without an NVIDIA GPU']}
        (OUTPUT / 'dependency-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        (ROOT / 'requirements-portable-lock.txt').write_text('# Runtime dependency closure (Python 3.14 x64). Build uses installed wheel RECORD files.\n# PyTorch CUDA 12.8 wheels: https://download.pytorch.org/whl/cu128\n' + '\n'.join(f'{x["name"]}=={x["version"]}' for x in packaged) + '\n', encoding='utf-8')
        print(f'Runtime complete: {len(packaged)} distributions', flush=True)
    if not args.runtime_only:
        sync_app()
    (OUTPUT / 'PORTABLE-README.txt').write_text('CellGemma Desktop — Windows x64\n\n双击 CellGemma Desktop.exe。请保留整个目录，不要单独移动 EXE。\nPython、CUDA运行库、QtWebEngine和科学计算依赖均在 runtime 中；无需安装Python。\n系统组件：Windows 10/11 x64、.NET Framework 4.8；GPU推理另需兼容NVIDIA驱动。\n模型目录：models\\google-cellgemma-e4b；此基础发行包不含模型权重。\n数据与日志：data；所有推理使用本地模型。模型下载与PubChem查询由用户操作触发。\n\n自动化测试参数：--headless --port-file PATH --data-root PATH --model-dir PATH\n窗口测试参数：--screenshot PATH --exit-after 15\n\n开发者重建：.venv\\Scripts\\python.exe scripts\\build_portable.py\n仅同步应用：.venv\\Scripts\\python.exe scripts\\build_portable.py --sync-app\n离线依赖自检：runtime\\python.exe -I runtime-selftest.py --output data\\runtime-diagnostics\n\n依赖与版本详见 dependency-manifest.json；应用SHA256详见 app-manifest.json。\n此包保留Python源与各组件原始许可证/元数据，便于inspect和离线诊断。\n', encoding='utf-8')


if __name__ == '__main__':
    main()
