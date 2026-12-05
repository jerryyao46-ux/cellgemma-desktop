import hashlib
import json
from pathlib import Path
import sys
import threading
import types
import pytest
from cellgemma import downloads


def fixture_entries():
    content = {}
    entries = []
    for i in range(40):
        name = f'fixture-{i}.json'
        body = json.dumps({'fixture': i}).encode()
        content[name] = body
        digest = hashlib.sha1(f'blob {len(body)}\0'.encode() + body).hexdigest()
        entries.append({'path': name, 'type': 'file', 'size': len(body), 'oid': digest})
    return entries, content


def test_download_is_pinned_anonymous_verified_and_repairs_corruption(tmp_path, monkeypatch):
    entries, content = fixture_entries()
    monkeypatch.setattr(downloads, 'fetch_json', lambda url: entries)
    (tmp_path / 'fixture-0.json').write_bytes(b'CORRUPTED DATA')
    calls=[]
    def snapshot(repo, **kwargs):
        calls.append(kwargs)
        assert repo == downloads.MODEL_ID
        assert kwargs['revision'] == downloads.REVISION
        assert kwargs['token'] is False
        assert not (tmp_path / 'fixture-0.json').exists()
        for name in kwargs['allow_patterns']:
            (tmp_path / name).write_bytes(content[name])
        progress = kwargs['tqdm_class'](total=1, desc='test-fixture')
        progress.update(1)
        progress.close()
    monkeypatch.setitem(sys.modules, 'huggingface_hub', types.SimpleNamespace(snapshot_download=snapshot))
    # Reproduce pythonw semantics without relying on main.py to create a console.
    monkeypatch.setattr(sys, 'stderr', None)
    result = downloads.download_model(tmp_path)
    assert result['revision'] == downloads.REVISION
    assert len(result['files']) == 40
    assert list(tmp_path.glob('fixture-0.json.invalid-*'))
    assert (tmp_path / 'manifest.json').exists()
    downloads.download_model(tmp_path)
    assert len(calls) == 1, 'already-verified data should not be fetched again'


@pytest.mark.parametrize('source', ['huggingface', 'modelscope'])
def test_pre_cancel_starts_no_network(tmp_path, monkeypatch, source):
    event = threading.Event()
    event.set()
    called=[]
    monkeypatch.setattr(downloads, 'fetch_json', lambda url: called.append(url))
    with pytest.raises(downloads.DownloadCancelled):
        downloads.download_model(tmp_path, cancel_event=event, source=source)
    assert not called


def test_checksum_rejects_wrong_download(tmp_path, monkeypatch):
    entries, content = fixture_entries()
    monkeypatch.setattr(downloads, 'fetch_json', lambda url: entries)
    def snapshot(repo, **kwargs):
        for name, body in content.items(): (tmp_path / name).write_bytes(body)
        (tmp_path / 'fixture-3.json').write_bytes(b'not the official object')
    monkeypatch.setitem(sys.modules, 'huggingface_hub', types.SimpleNamespace(snapshot_download=snapshot))
    with pytest.raises(RuntimeError, match='校验失败'):
        downloads.download_model(tmp_path)
    assert not (tmp_path / 'manifest.json').exists()


def test_mirror_resumes_only_http_prefix_and_verifies_google_hash(tmp_path, monkeypatch):
    import io
    from urllib.parse import urlparse, parse_qs
    entries, content = fixture_entries()
    monkeypatch.setattr(downloads, 'fetch_json', lambda url: entries)
    (tmp_path / 'fixture-0.json.part').write_bytes(content['fixture-0.json'][:4])
    ranges=[]
    class Response(io.BytesIO):
        pass
    def open_url(req, timeout):
        query=parse_qs(urlparse(req.full_url).query)
        assert query['Revision']==[downloads.MODELSCOPE_REVISION]
        name=query['FilePath'][0]
        header=req.get_header('Range')
        start=int(header.split('=')[1].split('-')[0]) if header else 0
        if header:ranges.append((name,start))
        response=Response(content[name][start:])
        response.status=206 if start else 200
        response.headers={'Content-Range':f'bytes {start}-{len(content[name])-1}/{len(content[name])}'}
        return response
    monkeypatch.setattr(downloads.urllib.request, 'urlopen', open_url)
    manifest=downloads.download_model(tmp_path, source='modelscope')
    assert ('fixture-0.json',4) in ranges
    assert manifest['revision']==downloads.REVISION
    assert manifest['source_revision']==downloads.MODELSCOPE_REVISION
    assert manifest['download_source']=='modelscope'
    assert not list(tmp_path.glob('*.part'))
