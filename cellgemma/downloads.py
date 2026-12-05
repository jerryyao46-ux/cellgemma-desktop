"""Pinned, resumable and checksum-verified public model downloads."""
from __future__ import annotations
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import urllib.request

MODEL_ID = 'google/cellgemma-e4b'
REVISION = '6212145e0131d3744171739ea5232afc6aaa7c76'
MODELSCOPE_REVISION = 'fe239565a388df5429ed8a565252c8c52ba31479'
TOTAL_ESTIMATE = 15_600_000_000

class DownloadCancelled(RuntimeError):
    pass

def fetch_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'CellGemma-Windows/1.0'})
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)

def file_digest(path, entry):
    lfs = entry.get('lfs')
    h = hashlib.sha256() if lfs else hashlib.sha1()
    if not lfs:
        h.update(f'blob {entry["size"]}\0'.encode())
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest(), (lfs['oid'] if lfs else entry['oid'])

def download_model_http(model_dir, progress=lambda stage, fraction: None, cancel_event=None, source='huggingface'):
    if source not in ('huggingface', 'modelscope'):
        raise ValueError('下载源应为 modelscope 或 huggingface')
    cancel_event = cancel_event or threading.Event()
    stop_event = threading.Event()
    if cancel_event.is_set():
        raise DownloadCancelled('下载已取消，保留断点文件')
    root = Path(model_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    progress('读取官方模型清单', 0.0)
    entries = fetch_json(f'https://huggingface.co/api/models/{MODEL_ID}/tree/{REVISION}?recursive=true&limit=1000')
    entries = [e for e in entries if e['type'] == 'file' and e['path'] != '.gitattributes']
    if len(entries) < 40:
        raise RuntimeError('官方模型清单不完整，请重试')
    for e in entries:
        p = root / e['path']
        if not p.resolve().is_relative_to(root):
            raise ValueError('模型文件路径异常')
    total = sum(e['size'] for e in entries)
    sizes, lock, last = {}, threading.Lock(), [0.0]
    def report(path, n, force=False):
        with lock:
            sizes[path] = n
            now = time.monotonic()
            if force or now - last[0] > 2.0:
                last[0] = now
                done = sum(sizes.values())
                progress(f'模型下载 {done / 1e9:.2f} / {total / 1e9:.2f} GB · {path}', min(done / total, 0.999))
    def check_cancel():
        if cancel_event.is_set() or stop_event.is_set():
            raise DownloadCancelled('下载已取消，保留断点文件')
    check_cancel()
    def one(e):
        check_cancel()
        path = root / e['path']
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.stat().st_size == e['size']:
                actual, expected = file_digest(path, e)
                if actual == expected:
                    report(e['path'], e['size'], True)
                    return
            # Preserve mismatching artifacts for inspection rather than overwriting.
            os.replace(path, path.with_name(path.name + f'.invalid-{time.time_ns()}'))
        partial = path.with_name(path.name + '.part')
        for attempt in range(5):
            check_cancel()
            offset = partial.stat().st_size if partial.exists() else 0
            if offset > e['size']:
                raise RuntimeError(f'断点文件超过预期大小：{partial.name}')
            if offset == e['size']:
                break
            headers = {'User-Agent': 'CellGemma-Windows/1.0', 'Accept-Encoding': 'identity'}
            if offset:
                headers['Range'] = f'bytes={offset}-'
            if source == 'modelscope':
                from urllib.parse import quote
                url = f'https://modelscope.cn/api/v1/models/{MODEL_ID}/repo?Revision={MODELSCOPE_REVISION}&FilePath={quote(e["path"], safe="/")}'
            else:
                url = f'https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{e["path"]}?download=true'
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=90) as response:
                    if offset and response.status != 206:
                        offset = 0
                    if offset and not response.headers.get('Content-Range', '').startswith(f'bytes {offset}-'):
                        raise RuntimeError('下载续传范围不匹配')
                    with open(partial, 'ab' if offset else 'wb') as f:
                        while True:
                            check_cancel()
                            chunk = response.read(2 * 1024 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                            offset += len(chunk)
                            if offset > e['size']:
                                raise RuntimeError('下载内容超过声明大小')
                            report(e['path'], offset)
                if offset == e['size']:
                    break
                raise IOError('网络连接中断，文件尚未下载完整')
            except DownloadCancelled:
                raise
            except Exception:
                if attempt == 4:
                    raise
                if cancel_event.wait(min(2 ** attempt, 10)):
                    check_cancel()
        actual, expected = file_digest(partial, e)
        if actual != expected:
            os.replace(partial, partial.with_name(partial.name + f'.invalid-{int(time.time())}'))
            raise RuntimeError(f'文件完整性校验失败：{e["path"]}')
        os.replace(partial, path)
        report(e['path'], e['size'], True)
    # Small metadata and reference samples first, then three independent shards.
    entries.sort(key=lambda e: e['size'])
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(one, e) for e in entries]
        try:
            for future in concurrent.futures.as_completed(futures):
                future.result()
        except Exception:
            stop_event.set()
            raise
    manifest = {'model_id': MODEL_ID, 'revision': REVISION, 'download_source': source, 'source_revision': MODELSCOPE_REVISION if source == 'modelscope' else REVISION, 'downloaded_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                'total_bytes': total, 'files': [{'path': e['path'], 'size': e['size'], 'digest': e.get('lfs', {}).get('oid', e['oid']), 'algorithm': 'sha256' if e.get('lfs') else 'git-blob-sha1'} for e in entries]}
    temporary = root / 'manifest.json.tmp'
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, root / 'manifest.json')
    progress('全部模型文件已下载并通过校验', 1.0)
    return manifest

def download_model(model_dir, progress=lambda stage, fraction: None, cancel_event=None, source='huggingface'):
    """Pinned mirror or official Xet transport, always verified against Google's hashes."""
    if source == 'modelscope':
        return download_model_http(model_dir, progress, cancel_event, source='modelscope')
    if source != 'huggingface':
        raise ValueError('下载源应为 modelscope 或 huggingface')
    cancel_event = cancel_event or threading.Event()
    def check_cancel():
        if cancel_event.is_set():
            raise DownloadCancelled('下载已取消；已完成文件会保留')
    check_cancel()
    root = Path(model_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('HF_HUB_DISABLE_IMPLICIT_TOKEN', '1')
    os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
    os.environ.setdefault('HF_XET_HIGH_PERFORMANCE', '1')
    # hf_xet 1.8.0 issue #1100: long partial reports ratchet adaptive
    # concurrency down to its floor. Equal MIN/MAX (alias below) avoids it.
    os.environ.setdefault('HF_XET_FIXED_DOWNLOAD_CONCURRENCY', '16')
    os.environ.setdefault('HF_XET_CLIENT_ENABLE_ADAPTIVE_CONCURRENCY', 'false')
    from huggingface_hub import snapshot_download
    from tqdm.auto import tqdm
    progress('读取官方模型清单', 0.0)
    entries = fetch_json(f'https://huggingface.co/api/models/{MODEL_ID}/tree/{REVISION}?recursive=true&limit=1000')
    entries = [e for e in entries if e['type'] == 'file' and e['path'] != '.gitattributes']
    if len(entries) < 40:
        raise RuntimeError('官方模型清单不完整')
    check_cancel()
    missing = []
    for entry in entries:
        check_cancel()
        path = root / entry['path']
        if not path.resolve().is_relative_to(root):
            raise ValueError('模型文件路径异常')
        if not path.exists():
            missing.append(entry['path'])
        elif path.stat().st_size != entry['size']:
            os.replace(path, path.with_name(path.name + f'.invalid-{time.time_ns()}'))
            missing.append(entry['path'])
        else:
            actual, expected = file_digest(path, entry)
            if actual != expected:
                # An HF local metadata entry can otherwise make a corrupt file
                # look current forever. Preserve it, then fetch the missing path.
                os.replace(path, path.with_name(path.name + f'.invalid-{time.time_ns()}'))
                missing.append(entry['path'])
    class DownloadProgress(tqdm):
        def __init__(self, *args, **kwargs):
            import io
            import sys
            if kwargs.get('file') is None:
                kwargs['file'] = sys.stderr if sys.stderr is not None else io.StringIO()
            kwargs['disable'] = False
            kwargs['mininterval'] = 2.0
            super().__init__(*args, **kwargs)
        def update(self, n=1):
            if cancel_event.is_set():
                raise DownloadCancelled('下载已取消；已完成文件会保留')
            result = super().update(n)
            if result:
                fraction = (self.n / self.total) if self.total else None
                progress(f'{self.desc or "下载模型"} {self.n} / {self.total or "?"}', None if fraction is None else min(fraction * .95, .95))
            return result
    if missing:
        check_cancel()
        progress('官方分块下载：约15.61GB；已完成文件会复用', None)
        snapshot_download(MODEL_ID, revision=REVISION, local_dir=str(root), token=False,
                          allow_patterns=missing, max_workers=3, tqdm_class=DownloadProgress)
    for index, entry in enumerate(entries):
        if cancel_event.is_set():
            raise DownloadCancelled('下载已取消')
        progress(f'校验文件 {index + 1}/{len(entries)} · {entry["path"]}', .95 + .05 * index / len(entries))
        actual, expected = file_digest(root / entry['path'], entry)
        if actual != expected:
            raise RuntimeError(f'模型校验失败：{entry["path"]}')
    total = sum(e['size'] for e in entries)
    manifest = {'model_id': MODEL_ID, 'revision': REVISION, 'download_source': source, 'source_revision': MODELSCOPE_REVISION if source == 'modelscope' else REVISION, 'downloaded_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                'total_bytes': total, 'files': [{'path': e['path'], 'size': e['size'], 'digest': e.get('lfs', {}).get('oid', e['oid']), 'algorithm': 'sha256' if e.get('lfs') else 'git-blob-sha1'} for e in entries]}
    temporary = root / 'manifest.json.tmp'
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temporary, root / 'manifest.json')
    progress('全部模型文件已下载并通过校验', 1.0)
    return manifest

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('destination', nargs='?', default='models/google-cellgemma-e4b')
    parser.add_argument('--source', choices=['huggingface', 'modelscope'], default='modelscope')
    args = parser.parse_args()
    download_model(args.destination, lambda s, p: print(s, flush=True), source=args.source)
