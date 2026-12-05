"""Build a privacy-audited source repository, optionally a Windows distribution.

Default: source only. Large runtime/weights are release assets, never Git contents.
No command here creates a commit, remote repository, or upload.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deliverables'
APP = ROOT / 'release' / 'CellGemma Desktop'
SKIP = {'__pycache__', '.cache', '.pytest_cache', 'node_modules', '.venv', '.git'}
ROOT_FILES = ('main.py', 'README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md',
              'CONTRIBUTING.md', 'SECURITY.md', 'CHANGELOG.md', '.gitignore', '.gitattributes',
              'pyproject.toml', 'requirements-portable-lock.txt')
SOURCE_DIRS = ('cellgemma', 'web', 'scripts', 'tests', 'licenses', 'docs', '.github')
TEXT_EXT = {'.py', '.md', '.txt', '.json', '.js', '.mjs', '.html', '.css', '.toml', '.yml', '.yaml', '.cs', '.svg'}


def version():
    text = (ROOT / 'cellgemma' / '__init__.py').read_text(encoding='utf-8')
    return re.search(r"__version__\s*=\s*['\"]([^'\"]+)", text)[1]


def include_file(path):
    return not any(part in SKIP for part in path.parts) and path.suffix not in ('.pyc', '.pyo', '.part', '.incomplete')


def collect_source():
    selected = [(ROOT / name, Path(name)) for name in ROOT_FILES if (ROOT / name).is_file()]
    for name in SOURCE_DIRS:
        for file in sorted((ROOT / name).rglob('*')):
            if file.is_file() and include_file(file): selected.append((file, file.relative_to(ROOT)))
    qa = ROOT / 'tools' / 'qa'
    for file in sorted(qa.glob('*')):
        if file.is_file() and (file.suffix == '.mjs' or file.name in ('package.json', 'pnpm-lock.yaml')):
            selected.append((file, file.relative_to(ROOT)))
    return selected


def audit_source(files):
    issues = []
    personal_path = re.compile(r'[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]', re.I)
    private_key = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')
    for file, relative in files:
        if file.stat().st_size > 20 * 1024**2:
            issues.append(str(relative) + ': unexpectedly large source asset')
        if file.suffix.lower() in TEXT_EXT or file.name in ('LICENSE', 'NOTICE', '.gitignore'):
            text = file.read_text(encoding='utf-8-sig')
            if personal_path.search(text): issues.append(str(relative) + ': personal absolute path')
            if private_key.search(text): issues.append(str(relative) + ': private key material')
            # Connection files and machine-generated benchmark traces are not on the allowlist.
            if file.name in ('server.json', 'connection.json', 'port.json'): issues.append(str(relative) + ': local session file')
    if issues: raise ValueError('Public source audit failed:\n' + '\n'.join(issues))
    required = set(ROOT_FILES) - {'requirements-portable-lock.txt'}
    present = {str(relative) for _, relative in files}
    if not required.issubset(present): raise ValueError('Required repository files missing: ' + ', '.join(sorted(required - present)))


def create_zip(target, files, prefix, extra=None):
    OUT.mkdir(exist_ok=True)
    target = target.resolve()
    if target.parent != OUT.resolve(): raise ValueError('Archive target must be inside deliverables')
    temporary = target.with_suffix('.zip.part')
    extra = extra or {}
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        for i, (file, relative) in enumerate(files):
            key = relative.as_posix()
            if key in extra: continue
            compress = zipfile.ZIP_STORED if file.suffix == '.safetensors' else zipfile.ZIP_DEFLATED
            archive.write(file, (Path(prefix) / relative).as_posix(), compress_type=compress)
            if i % 1000 == 0: print(f'{target.name}: {i}/{len(files)}', flush=True)
        for name, content in extra.items(): archive.writestr((Path(prefix) / name).as_posix(), content)
    # Both absolute paths are confined to this task's output directory.
    os.replace(temporary, target)
    with zipfile.ZipFile(target) as archive:
        bad = archive.testzip()
        if bad: raise RuntimeError('Archive CRC error: ' + bad)
    h = hashlib.sha256()
    with target.open('rb') as handle:
        for block in iter(lambda: handle.read(8*1024**2), b''): h.update(block)
    return {'file': target.name, 'bytes': target.stat().st_size, 'sha256': h.hexdigest(), 'entries': len(files)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--app', action='store_true', help='Also archive the portable runtime, without model weights')
    p.add_argument('--include-model', action='store_true', help='Also archive the full offline Windows package')
    p.add_argument('--source-only', action='store_true', help='Source only (the default)')
    args = p.parse_args()
    release = version()
    source = collect_source()
    audit_source(source)
    records = [create_zip(OUT/f'CellGemma-Desktop-v{release}-OpenSource.zip', source, f'CellGemma-Desktop-v{release}')]
    flavors = ([False] if args.app else []) + ([True] if args.include_model else [])
    for include_model in ([] if args.source_only else flavors):
        files = []
        # Runtime validation logs can contain local paths; only public docs and app files ship.
        for file in sorted(APP.rglob('*')):
            if not file.is_file() or not include_file(file): continue
            relative = file.relative_to(APP)
            if relative.parts[0] in ('data', 'validation'): continue
            if relative.name in ('VALIDATION.md', 'PACKAGING-VALIDATION.md', 'startup-error.txt', 'launcher-error.txt'): continue
            if relative.parts[0] == 'models' and not include_model: continue
            if '.invalid-' in file.name: continue
            files.append((file, relative))
        metadata = json.loads((APP/'dependency-manifest.json').read_text(encoding='utf-8'))
        metadata['model_included'] = include_model
        note = 'Complete offline package: model weights included.' if include_model else 'Application/runtime only: download model weights in the app before inference.'
        extra = {'dependency-manifest.json': json.dumps(metadata, ensure_ascii=False, indent=2),
                 'DISTRIBUTION.txt': f'CellGemma Desktop {release}\n{note}\nKeep the entire folder together.\nSource code: Apache-2.0; see LICENSE and NOTICE.\n'}
        if not include_model:
            readme = (APP/'PORTABLE-README.txt').read_text(encoding='utf-8')
            readme = readme.replace('此完整发行目录已包含全部模型权重，首次启动无需重新下载。', '此应用包不含模型权重，请在模型管理中下载。')
            extra['PORTABLE-README.txt'] = readme
        suffix = 'Full' if include_model else 'App'
        records.append(create_zip(OUT/f'CellGemma-Desktop-v{release}-Windows-x64-{suffix}.zip', files, 'CellGemma Desktop', extra))
    manifest = OUT / f'checksums-v{release}.json'
    manifest.write_text(json.dumps({'version': release, 'source_audit': 'passed', 'artifacts': records}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(records, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__': main()
