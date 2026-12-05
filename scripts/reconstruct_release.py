#!/usr/bin/env python3
"""Reconstruct the release ZIP byte-for-byte; Python 3.12+ standard library only.

No decompression/recompression, source modification, uploads, or package imports.
Recipe offsets are file offsets (base 0). Build compares actual source bytes.
Restore authenticates complete inputs and the concatenated output with SHA256.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import tempfile
import time
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile

FORMAT = 'cellgemma-exact-zip-v1'
REPOSITORY = 'google/cellgemma-e4b'
REVISION = '6212145e0131d3744171739ea5232afc6aaa7c76'
MODEL_PREFIX = 'CellGemma Desktop/models/google-cellgemma-e4b/'
BUFFER = 8 * 1024 * 1024
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
MODEL_RE = re.compile(r'(?:model-0000[123]-of-00003\.safetensors|decoders/[a-z0-9_-]+/model\.safetensors)\Z')


def log(message):
    print(message, flush=True)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_relative(value, *, basename=False):
    require(isinstance(value, str) and value and '\\' not in value and ':' not in value,
            'Invalid relative source name')
    p = PurePosixPath(value)
    require(not p.is_absolute() and all(x not in ('', '.', '..') for x in value.split('/')),
            'Unsafe relative source name')
    require(not basename or len(p.parts) == 1, 'Expected source basename')
    return value


def model_url(path):
    require(bool(MODEL_RE.fullmatch(path)), 'Model path outside fixed allowlist: ' + path)
    return 'https://huggingface.co/' + REPOSITORY + '/resolve/' + REVISION + '/' + quote(path, safe='/')


def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as src:
        while block := src.read(BUFFER):
            digest.update(block)
    return digest.hexdigest()


def verify_file(path, spec):
    path = Path(path)
    require(path.stat().st_size == spec['size'], 'Source size mismatch: ' + spec['name'])
    digest = sha_file(path)
    require(digest == spec['sha256'], 'Source SHA256 mismatch: ' + spec['name'])
    log('Verified ' + spec['name'] + ' ' + digest)


def read_exact(handle, length):
    data = handle.read(length)
    require(len(data) == length, 'Unexpected end of input')
    return data


def equal_ranges(left, lo, right, ro, length, digest=None):
    left.seek(lo)
    right.seek(ro)
    remaining = length
    while remaining:
        count = min(remaining, BUFFER)
        a = read_exact(left, count)
        b = read_exact(right, count)
        if a != b:
            return False
        if digest is not None:
            digest.update(b)
        remaining -= count
    return True


def zip_records(path):
    with zipfile.ZipFile(path) as archive:
        items = sorted(archive.infolist(), key=lambda entry: entry.header_offset)
        central = archive.start_dir
    require(items and 0 <= items[0].header_offset < central <= path.stat().st_size,
            'Invalid ZIP layout')
    require(len({entry.filename for entry in items}) == len(items), 'Duplicate ZIP entry names')
    records = []
    with path.open('rb') as source:
        for index, entry in enumerate(items):
            start = entry.header_offset
            end = items[index + 1].header_offset if index + 1 < len(items) else central
            source.seek(start)
            header = read_exact(source, 30)
            fields = struct.unpack('<4s5H3I2H', header)
            require(fields[0] == b'PK\x03\x04', 'Invalid local header: ' + entry.filename)
            require(not fields[2] & 1, 'Encrypted ZIP entries are unsupported')
            payload = start + 30 + fields[-2] + fields[-1]
            require(start < payload <= payload + entry.compress_size <= end,
                    'Overlapping ZIP entry: ' + entry.filename)
            records.append({'info': entry, 'start': start, 'payload': payload,
                            'payload_end': payload + entry.compress_size, 'end': end})
    return records, central


class RecipeBuilder:
    def __init__(self, full, patch):
        self.full = full
        self.patch = patch
        self.patch_digest = hashlib.sha256()
        self.segments = []
        self.stats = Counter()

    def reference(self, source, offset, length):
        if not length:
            return
        if self.segments and self.segments[-1]['source'] == source and \
                self.segments[-1]['offset'] + self.segments[-1]['length'] == offset:
            self.segments[-1]['length'] += length
        else:
            self.segments.append({'source': source, 'offset': offset, 'length': length})
        self.stats[source.split(':')[0] + '_bytes'] += length

    def literal(self, offset, length):
        if not length:
            return
        patch_offset = self.patch.tell()
        self.full.seek(offset)
        remaining = length
        while remaining:
            block = read_exact(self.full, min(BUFFER, remaining))
            self.patch.write(block)
            self.patch_digest.update(block)
            remaining -= len(block)
        self.reference('patch', patch_offset, length)


def build(args):
    started = time.monotonic()
    app, full, models, output = (Path(p).resolve() for p in
                                  (args.app, args.full, args.models, args.output))
    require(app != full, 'App and Full must be distinct inputs')
    output.mkdir(parents=True, exist_ok=True)
    recipe_path, patch_path = output / 'recipe.json', output / 'patch.bin'
    require(not recipe_path.exists() and not patch_path.exists(), 'Build artifacts already exist')
    app_records, _ = zip_records(app)
    full_records, central = zip_records(full)
    app_map = {entry['info'].filename: entry for entry in app_records}
    sources = {}
    sources['app'] = {'kind': 'app', 'name': app.name, 'size': app.stat().st_size,
                      'sha256': sha_file(app)}
    target_hash = sha_file(full)
    if args.expect_app_sha256:
        require(sources['app']['sha256'] == args.expect_app_sha256, 'Unexpected App SHA256')
    if args.expect_full_sha256:
        require(target_hash == args.expect_full_sha256, 'Unexpected Full SHA256')
    log('App SHA256 ' + sources['app']['sha256'])
    log('Full SHA256 ' + target_hash)
    with app.open('rb') as a, full.open('rb') as f, patch_path.open('xb') as patch:
        builder = RecipeBuilder(f, patch)
        builder.literal(0, full_records[0]['start'])
        for record in full_records:
            info = record['info']
            start, end = record['start'], record['end']
            other = app_map.get(info.filename)
            if other and end - start == other['end'] - other['start'] and \
                    equal_ranges(f, start, a, other['start'], end - start):
                builder.reference('app', other['start'], end - start)
                builder.stats['identical_app_records'] += 1
                continue
            if other and info.compress_size == other['info'].compress_size and \
                    equal_ranges(f, record['payload'], a, other['payload'], info.compress_size):
                builder.literal(start, record['payload'] - start)
                builder.reference('app', other['payload'], info.compress_size)
                builder.literal(record['payload_end'], end - record['payload_end'])
                builder.stats['app_payload_records'] += 1
                continue
            relative = info.filename.removeprefix(MODEL_PREFIX)
            if info.filename.startswith(MODEL_PREFIX) and MODEL_RE.fullmatch(relative) and \
                    info.compress_type == zipfile.ZIP_STORED:
                require(info.file_size == info.compress_size, 'Invalid stored model size')
                path = models.joinpath(*PurePosixPath(relative).parts)
                require(path.is_file() and path.stat().st_size == info.file_size,
                        'Missing or wrong-size local model: ' + relative)
                digest = hashlib.sha256()
                with path.open('rb') as model:
                    require(equal_ranges(f, record['payload'], model, 0, info.file_size, digest),
                            'ZIP stored model differs from local model: ' + relative)
                key = 'model:' + relative
                sources[key] = {'kind': 'model', 'name': relative, 'size': info.file_size,
                                'sha256': digest.hexdigest(), 'url': model_url(relative)}
                builder.literal(start, record['payload'] - start)
                builder.reference(key, 0, info.file_size)
                builder.literal(record['payload_end'], end - record['payload_end'])
                builder.stats['stored_model_records'] += 1
                log('Matched stored model ' + relative + ' ' + digest.hexdigest())
                continue
            builder.literal(start, end - start)
            builder.stats['literal_records'] += 1
        builder.literal(central, full.stat().st_size - central)
        patch_size = patch.tell()
        sources['patch'] = {'kind': 'patch', 'name': 'patch.bin', 'size': patch_size,
                            'sha256': builder.patch_digest.hexdigest()}
    require(sum(item['length'] for item in builder.segments) == full.stat().st_size,
            'Recipe coverage differs from Full ZIP size')
    stats = dict(builder.stats)
    stats.update({'app_entries': len(app_records), 'full_entries': len(full_records),
                  'segments': len(builder.segments), 'central_directory_offset': central,
                  'central_directory_and_trailer_bytes': full.stat().st_size - central})
    recipe = {'format': FORMAT, 'model_repository': REPOSITORY, 'model_revision': REVISION,
              'target': {'name': full.name, 'size': full.stat().st_size, 'sha256': target_hash},
              'sources': sources, 'segments': builder.segments, 'statistics': stats}
    validate_recipe(recipe)
    with recipe_path.open('x', encoding='utf-8', newline='\n') as destination:
        json.dump(recipe, destination, ensure_ascii=True, indent=2)
        destination.write('\n')
    report = {'recipe_bytes': recipe_path.stat().st_size, 'recipe_sha256': sha_file(recipe_path),
              'patch_bytes': patch_size, 'patch_sha256': sources['patch']['sha256'],
              'target': recipe['target'], 'statistics': stats,
              'elapsed_seconds': round(time.monotonic() - started, 3)}
    (output / 'build-report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    log(json.dumps(report, indent=2))


def valid_spec(spec):
    require(isinstance(spec, dict), 'Invalid source specification')
    require(type(spec.get('size')) is int and spec['size'] >= 0, 'Invalid source size')
    require(isinstance(spec.get('sha256'), str) and bool(SHA_RE.fullmatch(spec['sha256'])),
            'Invalid SHA256')


def validate_recipe(recipe):
    require(recipe.get('format') == FORMAT, 'Unsupported recipe format')
    require(recipe.get('model_repository') == REPOSITORY and recipe.get('model_revision') == REVISION,
            'Recipe model repository/revision differs from fixed release')
    valid_spec(recipe['target'])
    safe_relative(recipe['target']['name'], basename=True)
    sources = recipe['sources']
    require(isinstance(sources, dict) and set(('app', 'patch')).issubset(sources), 'Missing sources')
    for key, spec in sources.items():
        valid_spec(spec)
        if key in ('app', 'patch'):
            require(spec.get('kind') == key, 'Unexpected source kind')
            safe_relative(spec['name'], basename=True)
            if key == 'patch':
                require(spec['name'] == 'patch.bin', 'Patch name must be patch.bin')
            require('url' not in spec, 'App and patch URLs are not recipe-controlled')
        else:
            require(spec.get('kind') == 'model' and key == 'model:' + spec['name'],
                    'Unexpected source reference')
            safe_relative(spec['name'])
            require(spec.get('url') == model_url(spec['name']), 'Noncanonical model URL')
    require(isinstance(recipe['segments'], list) and recipe['segments'], 'Missing segments')
    coverage = 0
    counts = Counter()
    for segment in recipe['segments']:
        require(set(segment) == {'source', 'offset', 'length'}, 'Unexpected segment fields')
        key = segment['source']
        require(key in sources, 'Unknown source')
        offset, length = segment['offset'], segment['length']
        require(type(offset) is int and type(length) is int and offset >= 0 and length > 0 and
                offset + length <= sources[key]['size'], 'Source range out of bounds')
        if sources[key]['kind'] == 'model':
            require(offset == 0 and length == sources[key]['size'], 'Model must be one complete payload')
        coverage += length
        counts[key] += 1
    require(coverage == recipe['target']['size'], 'Recipe does not cover target size')
    require(all(counts[key] == 1 for key in sources if sources[key]['kind'] == 'model'),
            'Models must each appear once (bounded download storage)')


class FixedHTTPSRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        host = parsed.hostname or ''
        require(parsed.scheme == 'https' and not parsed.username and not parsed.password and
                (host == 'huggingface.co' or host.endswith('.huggingface.co') or host.endswith('.hf.co')),
                'Model redirect outside fixed HTTPS host allowlist')
        result = super().redirect_request(req, fp, code, msg, headers, newurl)
        if result is not None and parsed.hostname != urlsplit(req.full_url).hostname:
            result.remove_header('Authorization')
        return result


def download_model(spec, temp_root):
    # The TemporaryDirectory owns every created file and removes it after use/error.
    destination = Path(temp_root) / 'payload.safetensors'
    headers = {'User-Agent': 'CellGemma-Exact-ZIP/1.0'}
    token = os.environ.get('HF_TOKEN')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(spec['url'], headers=headers)
    digest = hashlib.sha256()
    size = 0
    log('Downloading fixed revision ' + spec['name'])
    with build_opener(FixedHTTPSRedirect()).open(request, timeout=120) as response, destination.open('xb') as target:
        while block := response.read(BUFFER):
            size += len(block)
            require(size <= spec['size'], 'Model download exceeds expected size')
            target.write(block)
            digest.update(block)
    require(size == spec['size'] and digest.hexdigest() == spec['sha256'],
            'Downloaded model size/SHA256 mismatch: ' + spec['name'])
    log('Verified download ' + spec['name'] + ' ' + digest.hexdigest())
    return destination


class OutputWriter:
    def __init__(self, target, output, parts_output, part_bytes):
        self.target = target
        self.output = output
        self.parts_output = parts_output
        self.part_bytes = part_bytes
        self.total = 0
        self.digest = hashlib.sha256()
        self.handle = None
        self.part_size = 0
        self.part_digest = None
        self.parts = []
        self.current = None
        if parts_output:
            parts_output.mkdir(parents=True, exist_ok=True)
            expected_count = (target['size'] + part_bytes - 1) // part_bytes
            require(all(not (parts_output / (target['name'] + f'.{i:03d}')).exists()
                        for i in range(1, expected_count + 1)), 'Output parts already exist')
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            require(not output.exists(), 'Output ZIP already exists')

    def open_next(self):
        name = self.target['name'] + f'.{len(self.parts) + 1:03d}' if self.parts_output else self.output.name
        self.current = self.parts_output / name if self.parts_output else self.output
        self.handle = self.current.open('xb')
        self.part_size = 0
        self.part_digest = hashlib.sha256()

    def close_part(self):
        if self.handle is not None:
            self.handle.close()
            self.parts.append({'name': self.current.name, 'bytes': self.part_size,
                               'sha256': self.part_digest.hexdigest()})
            if self.parts_output:
                log('Wrote ' + self.current.name + ' ' + str(self.part_size) + ' bytes')
            self.handle = None

    def write(self, block):
        data = memoryview(block)
        while data:
            if self.handle is None:
                self.open_next()
            capacity = self.part_bytes - self.part_size if self.parts_output else len(data)
            portion = data[:capacity]
            self.handle.write(portion)
            self.digest.update(portion)
            self.part_digest.update(portion)
            self.total += len(portion)
            self.part_size += len(portion)
            data = data[len(portion):]
            if self.parts_output and self.part_size == self.part_bytes:
                self.close_part()

    def finish(self):
        self.close_part()
        require(self.total == self.target['size'], 'Reconstructed ZIP size mismatch')
        require(self.digest.hexdigest() == self.target['sha256'], 'Reconstructed ZIP SHA256 mismatch')
        return {'verified': True, 'archive': {'name': self.target['name'], 'bytes': self.total,
                                            'sha256': self.digest.hexdigest()},
                'output_mode': 'parts' if self.parts_output else 'zip', 'parts': self.parts}


def restore(args):
    started = time.monotonic()
    recipe_path = Path(args.recipe).resolve()
    require(recipe_path.stat().st_size <= 64 * 1024 * 1024, 'Recipe exceeds size limit')
    if args.expect_recipe_sha256:
        require(sha_file(recipe_path) == args.expect_recipe_sha256, 'Recipe SHA256 mismatch')
    recipe = json.loads(recipe_path.read_text(encoding='utf-8'))
    validate_recipe(recipe)
    if args.expect_full_sha256:
        require(recipe['target']['sha256'] == args.expect_full_sha256, 'Unexpected target SHA256')
    app = Path(args.app).resolve()
    patch = recipe_path.parent / 'patch.bin'
    output = Path(args.output).resolve() if args.output else None
    parts_output = Path(args.parts_output).resolve() if args.parts_output else None
    report_path = Path(args.report).resolve() if args.report else (parts_output / 'reconstruction-report.json' if parts_output else output.with_suffix(output.suffix + '.verification.json'))
    require(not report_path.exists(), 'Verification report already exists')
    models = Path(args.models).resolve() if args.models else None
    require(models is not None or args.download_models, 'Supply --models or --download-models')
    require(0 < args.part_bytes < 2 * 1024**3, 'Part size must be positive and below 2 GiB')
    protected = {app, patch.resolve(), recipe_path}
    if models:
        protected.update(models.joinpath(*PurePosixPath(s['name']).parts).resolve()
                         for s in recipe['sources'].values() if s['kind'] == 'model')
    require(output not in protected and report_path not in protected, 'Output overlaps input')
    verify_file(app, recipe['sources']['app'])
    verify_file(patch, recipe['sources']['patch'])
    writer = OutputWriter(recipe['target'], output, parts_output, args.part_bytes)
    def stream(source, segment):
        source.seek(segment['offset'])
        remaining = segment['length']
        while remaining:
            block = read_exact(source, min(BUFFER, remaining))
            writer.write(block)
            remaining -= len(block)
    try:
        with ExitStack() as stack:
            handles = {'app': stack.enter_context(app.open('rb')),
                       'patch': stack.enter_context(patch.open('rb'))}
            for segment in recipe['segments']:
                key = segment['source']
                spec = recipe['sources'][key]
                if spec['kind'] != 'model':
                    stream(handles[key], segment)
                    continue
                local = models.joinpath(*PurePosixPath(spec['name']).parts) if models else None
                if local is not None and local.is_file():
                    verify_file(local, spec)
                    with local.open('rb') as source:
                        stream(source, segment)
                else:
                    require(args.download_models, 'Missing model: ' + spec['name'])
                    if args.temp_dir:
                        Path(args.temp_dir).mkdir(parents=True, exist_ok=True)
                    with tempfile.TemporaryDirectory(prefix='cellgemma-model-', dir=args.temp_dir) as temporary:
                        downloaded = download_model(spec, temporary)
                        with downloaded.open('rb') as source:
                            stream(source, segment)
        result = writer.finish()
    finally:
        if writer.handle is not None:
            writer.handle.close()
    result.update({'recipe_sha256': sha_file(recipe_path),
                   'elapsed_seconds': round(time.monotonic() - started, 3),
                   'model_repository': REPOSITORY, 'model_revision': REVISION})
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open('x', encoding='utf-8', newline='\n') as report:
        json.dump(result, report, indent=2)
        report.write('\n')
    log(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='command', required=True)
    bp = subparsers.add_parser('build', help='Compare local ZIP records and build recipe.json + patch.bin')
    bp.add_argument('--app', required=True)
    bp.add_argument('--full', required=True)
    bp.add_argument('--models', required=True)
    bp.add_argument('--output', required=True)
    bp.add_argument('--expect-app-sha256')
    bp.add_argument('--expect-full-sha256')
    bp.set_defaults(function=build)
    rp = subparsers.add_parser('restore', help='Restore exact ZIP bytes, optionally directly into release parts')
    rp.add_argument('--recipe', required=True)
    rp.add_argument('--app', required=True)
    rp.add_argument('--models')
    rp.add_argument('--download-models', action='store_true', help='Fetch only fixed Hugging Face revision, verify before use')
    rp.add_argument('--temp-dir', help='Parent for one self-owned model download at a time')
    outputs = rp.add_mutually_exclusive_group(required=True)
    outputs.add_argument('--output', help='Destination ZIP (must not exist)')
    outputs.add_argument('--parts-output', help='Destination directory for exact concatenation parts')
    rp.add_argument('--part-bytes', type=int, default=1_900_000_000)
    rp.add_argument('--report', help='Verification JSON; default next to output')
    rp.add_argument('--expect-recipe-sha256')
    rp.add_argument('--expect-full-sha256')
    rp.set_defaults(function=restore)
    args = parser.parse_args()
    try:
        args.function(args)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
