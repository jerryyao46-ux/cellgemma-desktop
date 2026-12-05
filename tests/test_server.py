"""HTTP integration tests use clearly-labelled unit fixtures, never fake model results in app."""
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

import pytest
from cellgemma.server import Service, make_server


@pytest.fixture
def api(tmp_path):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text('<title>Test fixture</title>', encoding='utf8')
    service = Service(tmp_path)
    server, token = make_server(service, web)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    yield service, base, token
    server.shutdown()
    server.server_close()


def call(api, path, body=None, headers=None, raw=None):
    _, base, token = api
    h = {'X-Session-Token': token, **(headers or {})}
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def test_static_page(api):
    status, data, headers = call(api, '/')
    assert status == 200 and b'Test fixture' in data
    assert 'nosniff' in headers['X-Content-Type-Options']


def test_token_required(api):
    assert call(api, '/api/history', headers={'X-Session-Token': 'bad'})[0] == 403


def test_origin_rejected(api):
    assert call(api, '/api/history', headers={'Origin': 'https://example.com'})[0] == 403


def test_host_rejected(api):
    assert call(api, '/api/history', headers={'Host': 'malicious.example'})[0] == 403


def test_empty_history(api):
    assert json.loads(call(api, '/api/history')[1]) == {'runs': []}


def test_unknown_api(api):
    assert call(api, '/api/unknown')[0] == 404


def test_traversal_not_exposed(api):
    assert call(api, '/../data/window.ini')[0] == 404
    assert call(api, '/api/results/not-an-id')[0] == 400


def test_import_counts(api):
    status, result, _ = call(api, '/api/import?name=fixture.csv&scale=counts&target_sum=10000', raw=b'gene,cell1,cell2\nTP53,10,20\nMYC,5,10\n')
    r = json.loads(result)
    assert status == 200
    assert r['genes_count'] == 2 and r['cells_count'] == 2
    assert 'genes' not in r and 'values' not in r
    saved = api[0].read_import(r['import_id'])
    assert saved['genes'] == ['TP53', 'MYC']
    assert saved['values'][0] > saved['values'][1]


def test_invalid_import_leaves_no_uploaded_file(api):
    assert call(api, '/api/import?name=x.csv', raw=b'gene,expression\nTP53,NaN')[0] == 400
    assert list((api[0].data_dir / 'imports').glob('*.csv')) == []


def test_bad_extension(api):
    assert call(api, '/api/import?name=x.exe', raw=b'data')[0] == 400


def test_nonobject_json(api):
    assert call(api, '/api/predict', raw=b'[]')[0] == 400


def test_result_export(api):
    service = api[0]
    ident = 'b' * 32
    fixture = {'id': ident, 'rows': [{'gene': 'TP53', 'control': 1, 'mean_global': 2, 'predicted': 3, 'delta': 2, 'residual': 1}], 'metadata': {'dataset': 'unit-fixture'}}
    service.save_json(service.checked_file('runs', ident), fixture)
    status, data, _ = call(api, '/api/results/' + ident + '/csv')
    assert status == 200
    assert 'gene,control,mean_global,predicted,delta,residual' in data.decode('utf-8-sig')
    assert json.loads(call(api, '/api/history')[1])['runs'][0]['dataset'] == 'unit-fixture'


def test_job_cancellation_and_busy(api):
    service = api[0]
    entered = threading.Event()
    def work(progress, cancel):
        entered.set()
        progress('unit fixture waiting', .1)
        cancel.wait(10)
        return {}
    job = service.submit('fixture', work)['job_id']
    assert entered.wait(5)
    assert call(api, '/api/model/download', {})[0] == 409
    assert call(api, f'/api/jobs/{job}/cancel', {})[0] == 200
    for _ in range(100):
        if service.job(job)['status'] == 'cancelled': break
        time.sleep(.01)
    assert service.job(job)['status'] == 'cancelled'


def test_job_exception(api):
    service = api[0]
    def work(progress, cancel): raise ValueError('intentional test error')
    ident = service.submit('fixture', work)['job_id']
    for _ in range(100):
        if service.job(ident)['status'] == 'failed': break
        time.sleep(.01)
    assert service.job(ident)['error'] == 'intentional test error'


def test_bad_device(api):
    assert call(api, '/api/model/load', {'device': 'invalid'})[0] == 400


@pytest.mark.parametrize('abort_at', ['headers', 'body'])
def test_browser_disconnect_does_not_raise_secondary_http_error(tmp_path, abort_at):
    import types
    service = Service(tmp_path)
    server, _ = make_server(service, tmp_path)
    handler = server.RequestHandlerClass.__new__(server.RequestHandlerClass)
    handler.send_response = lambda status: None
    handler.send_header = lambda *args: None
    def abort(*args):
        raise ConnectionAbortedError('browser closed during response')
    handler.end_headers = abort if abort_at == 'headers' else lambda: None
    handler.wfile = types.SimpleNamespace(write=abort)
    try:
        handler.send(200, {'fixture': True})
    finally:
        server.server_close()
