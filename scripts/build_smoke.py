"""Exercise the actual desktop .exe, local HTTP API, import path and GUI capture."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--gui', action='store_true')
    parser.add_argument('--package', type=Path, help='Actual unpacked application directory to test')
    parser.add_argument('--output', type=Path, help='Evidence directory outside the application')
    parser.add_argument('--fixture', type=Path, help='Existing H5AD fixture to import')
    args = parser.parse_args()
    package = (args.package or ROOT / 'release' / 'CellGemma Desktop').resolve()
    exe = package / 'CellGemma Desktop.exe'
    output = args.output or ROOT / 'build' / 'portable' / ('gui-' if args.gui else 'api-')
    output = output.with_name(output.name + uuid.uuid4().hex[:8]).resolve()
    output.mkdir(parents=True)
    port_file = output / 'port.json'
    command = [str(exe), '--port-file', str(port_file), '--data-root', str(output / 'appdata'), '--model-dir', str(output / 'no-model')]
    if args.gui:
        command += ['--screenshot', str(output / 'desktop.png'), '--exit-after', '18']
    else:
        command += ['--headless']
    # These poisoned variables must have no influence on the bundled interpreter.
    env = dict(os.environ, PYTHONHOME=r'C:\not-a-python', PYTHONPATH=r'C:\not-a-python', VIRTUAL_ENV=r'C:\not-a-venv')
    process = subprocess.Popen(command, cwd=str(output), env=env)
    manifest = json.loads((package / 'dependency-manifest.json').read_text(encoding='utf-8'))
    versions = {item['name'].lower().replace('_','-'): item['version'] for item in manifest['packages']}
    report = {'executable': str(exe), 'command': command, 'launcher_pid': process.pid, 'checks': {}}
    try:
        deadline = time.monotonic() + 45
        while not port_file.exists():
            if process.poll() is not None:
                raise RuntimeError(f'Launcher exited early: {process.returncode}')
            if time.monotonic() > deadline:
                raise TimeoutError('Local API did not write --port-file')
            time.sleep(.2)
        connection = json.loads(port_file.read_text(encoding='utf-8'))
        base = connection['base_url']
        def request(route, data=None, content_type='application/json', auth=True):
            headers = {'Content-Type': content_type}
            if auth:
                headers['X-Session-Token'] = connection['token']
            req = urllib.request.Request(base + route, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as response:
                return response.status, response.read()
        for route in ('/api/status','/api/catalog','/api/history'):
            code, body = request(route)
            parsed = json.loads(body)
            report['checks'][route] = {'status': code, 'result': parsed}
            if route == '/api/status':
                assert parsed['model']['loaded'] is False
                assert parsed['environment']['torch'] == versions['torch']
                assert parsed['environment']['transformers'] == versions['transformers']
            if route == '/api/catalog':
                assert len(parsed['datasets']) == 13
        code, body = request('/', auth=False)
        assert code == 200 and b'<html' in body.lower()
        report['checks']['index_html'] = {'status': code, 'bytes': len(body)}
        try:
            request('/api/status', auth=False)
            raise AssertionError('Missing token unexpectedly accepted')
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
            report['checks']['missing_token'] = 403
        code, body = request('/api/import?name=fixture.csv&scale=log1p', b'gene,c1,c2\nTP53,1,3\nEGFR,2,4\nGAPDH,3,5\n', 'application/octet-stream')
        imported = json.loads(body)
        assert imported['genes_count'] == 3 and imported['cells_count'] == 2
        report['checks']['csv_import'] = {'status': code, 'result': imported}
        fixture = args.fixture or ROOT / 'build' / 'portable' / 'selftest' / 'fixture.h5ad'
        if fixture.exists():
            code, body = request('/api/import?name=fixture.h5ad&scale=log1p', fixture.read_bytes(), 'application/octet-stream')
            imported = json.loads(body)
            assert imported['genes_count'] == 3 and imported['cells_count'] == 2
            report['checks']['h5ad_import'] = {'status': code, 'result': imported}
        if args.gui:
            process.wait(timeout=40)
            assert process.returncode == 0
            screenshot = output / 'desktop.png'
            assert screenshot.stat().st_size > 10_000
            report['checks']['gui'] = {'exit_code': process.returncode, 'screenshot': str(screenshot), 'bytes': screenshot.stat().st_size}
        report['ok'] = True
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
        (output / 'smoke-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print('Evidence: ' + str(output))


if __name__ == '__main__':
    main()
