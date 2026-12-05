from __future__ import annotations
import csv
from datetime import datetime, timezone
import importlib.metadata
import io
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote
import urllib.request
import uuid

from . import __version__
from .downloads import download_model, TOTAL_ESTIMATE, MODEL_ID, REVISION

LOG = logging.getLogger('cellgemma')
ID_RE = re.compile(r'^[a-f0-9]{32}$')
MAX_UPLOAD = 2 * 1024**3

class BusyError(RuntimeError):
    pass

class Service:
    def __init__(self, root, model_dir=None):
        self.root = Path(root).resolve()
        self.data_dir = self.root / 'data'
        self.model_dir = Path(model_dir or self.root / 'models' / 'google-cellgemma-e4b').resolve()
        for name in ['runs', 'imports', 'logs']:
            (self.data_dir / name).mkdir(parents=True, exist_ok=True)
        self.engine = None
        self.jobs = {}
        self.lock = threading.RLock()
        self.active_id = None
        self._environment = None

    def get_engine(self):
        with self.lock:
            if self.engine is None:
                from .engine import CellGemmaEngine
                self.engine = CellGemmaEngine(str(self.model_dir))
            return self.engine

    @staticmethod
    def public_job(job):
        return {k: v for k, v in job.items() if not k.startswith('_')}

    def job(self, ident):
        with self.lock:
            if ident not in self.jobs:
                raise FileNotFoundError('任务不存在')
            return self.public_job(self.jobs[ident])

    def submit(self, kind, function):
        with self.lock:
            if self.active_id and self.jobs[self.active_id]['status'] in ('queued', 'running'):
                raise BusyError('当前已有运行任务，请等待完成或取消后重试')
            ident = uuid.uuid4().hex
            event = threading.Event()
            job = {'id': ident, 'kind': kind, 'status': 'queued', 'stage': '准备中', 'progress': None,
                   'created_at': datetime.now(timezone.utc).isoformat(), 'error': None, '_cancel': event}
            self.jobs[ident] = job
            self.active_id = ident
        def progress(stage, fraction=None):
            with self.lock:
                job.update(stage=str(stage), progress=fraction)
        def run():
            with self.lock:
                job['status'] = 'running'
            try:
                result = function(progress, event)
                with self.lock:
                    if event.is_set():
                        job.update(status='cancelled', stage='任务已取消')
                    else:
                        job.update(status='completed', stage='完成', progress=1.0)
                        if result:
                            job.update(result)
            except Exception as exc:
                LOG.exception('Job %s failed', kind)
                with self.lock:
                    cancelled = event.is_set()
                    job.update(status='cancelled' if cancelled else 'failed', stage='已取消' if cancelled else '任务出错', error=str(exc))
            finally:
                with self.lock:
                    job['finished_at'] = datetime.now(timezone.utc).isoformat()
                    if self.active_id == ident:
                        self.active_id = None
        threading.Thread(target=run, name=f'cellgemma-{kind}', daemon=True).start()
        return {'job_id': ident}

    def cancel(self, ident):
        with self.lock:
            if ident not in self.jobs:
                raise FileNotFoundError('任务不存在')
            job = self.jobs[ident]
            if job['status'] in ('queued', 'running'):
                job['_cancel'].set()
                job['stage'] = '正在取消，请等待当前计算步骤结束'
        return {'ok': True}

    def environment(self):
        if self._environment is None:
            versions = {}
            for package in ('torch', 'transformers', 'PySide6'):
                try:
                    versions[package] = importlib.metadata.version(package)
                except importlib.metadata.PackageNotFoundError:
                    versions[package] = '未安装'
            gpu = '未检测到 NVIDIA GPU'
            cuda = False
            try:
                cmd = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader'],
                                     capture_output=True, text=True, timeout=5,
                                     creationflags=0x08000000 if os.name == 'nt' else 0)
                if cmd.returncode == 0 and cmd.stdout.strip():
                    gpu, cuda = cmd.stdout.strip(), True
            except (OSError, subprocess.TimeoutExpired):
                pass
            try:
                import psutil
                ram = round(psutil.virtual_memory().total / 1024**3, 1)
            except ImportError:
                ram = None
            self._environment = {'python': sys.version.split()[0], **versions, 'cuda': cuda,
                                 'gpu': gpu, 'ram_gb': ram, 'cuda_detection': 'nvidia-smi; torch availability checked on load'}
        return self._environment

    def status(self):
        manifest_path = self.model_dir / 'manifest.json'
        total, done, downloaded, integrity_error = TOTAL_ESTIMATE, 0, False, None
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
                total = manifest.get('total_bytes', total)
                downloaded = bool(manifest['files']) and all((self.model_dir / item['path']).resolve().is_relative_to(self.model_dir) and (self.model_dir / item['path']).is_file() and (self.model_dir / item['path']).stat().st_size == item['size'] for item in manifest['files'])
                if downloaded:
                    done = total
            except (ValueError, KeyError, TypeError, OSError) as exc:
                integrity_error = '模型校验清单损坏，请重新校验与修复：' + str(exc)
        if not done and self.model_dir.exists():
            done = sum(p.stat().st_size for p in self.model_dir.rglob('*') if p.is_file() and '.invalid-' not in p.name and '.cache' not in p.parts)
        estate = self.engine.status() if self.engine else {}
        with self.lock:
            active = self.public_job(self.jobs[self.active_id]) if self.active_id else None
        return {'app_version': __version__, 'model': {**estate, 'downloaded': downloaded,
                'loaded': estate.get('loaded', False), 'device': estate.get('device', '未加载'),
                'path': str(self.model_dir), 'download_bytes': done, 'total_bytes': total,
                'id': MODEL_ID, 'revision': REVISION, 'integrity_error': integrity_error}, 'environment': self.environment(), 'active_job': active}

    def catalog(self):
        return self.get_engine().catalog()

    def start_download(self, source='modelscope'):
        if source not in ('modelscope', 'huggingface'):
            raise ValueError('下载源应为 modelscope 或 huggingface')
        def work(progress, event):
            download_model(self.model_dir, progress, event, source=source)
            return {}
        return self.submit('download', work)

    def start_load(self, request):
        device = request.get('device', 'auto')
        if device not in ('auto', 'cuda', 'cpu'):
            raise ValueError('请选择 auto / cuda / cpu 设备')
        def work(progress, event):
            engine = self.get_engine()
            engine.load(progress=progress, cancel_event=event, device=device)
            return {}
        return self.submit('load', work)

    def unload(self):
        with self.lock:
            if self.active_id:
                raise BusyError('请先停止正在运行的任务')
            if self.engine:
                self.engine.unload()
        return {'ok': True}

    def checked_file(self, area, ident):
        if not ID_RE.fullmatch(ident):
            raise ValueError('记录编号格式不正确')
        return self.data_dir / area / (ident + '.json')

    @staticmethod
    def save_json(path, result):
        temp = path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        os.replace(temp, path)

    def import_file(self, upload, name, scale, target_sum):
        from .data_io import import_expression
        result = import_expression(str(upload), scale=scale, target_sum=target_sum)
        ident = uuid.uuid4().hex
        result['name'] = name
        result['import_id'] = ident
        self.save_json(self.checked_file('imports', ident), result)
        return {k: v for k, v in result.items() if k not in ('genes', 'values')}

    def read_import(self, ident):
        path = self.checked_file('imports', ident)
        if not path.exists():
            raise FileNotFoundError('导入数据不存在，请重新导入')
        return json.loads(path.read_text(encoding='utf-8'))

    def predict(self, request):
        request = dict(request)
        for source, dest in [('control_import_id', 'custom_control'), ('observed_import_id', 'observed')]:
            if request.get(source):
                request[dest] = self.read_import(request.pop(source))
        def work(progress, event):
            engine = self.get_engine()
            result = engine.predict(request, progress=progress, cancel_event=event)
            if event.is_set():
                return {}
            ident = uuid.uuid4().hex
            result.update(id=ident, created_at=datetime.now(timezone.utc).isoformat())
            result.setdefault('metadata', {})['input_provenance'] = {
                'control': {k: v for k, v in request.get('custom_control', {}).items() if k not in ('genes', 'values', 'preview')},
                'observed': {k: v for k, v in request.get('observed', {}).items() if k not in ('genes', 'values', 'preview')}}
            result['metadata']['perturbation'] = request.get('perturbation', {})
            self.save_json(self.checked_file('runs', ident), result)
            return {'result_id': ident}
        return self.submit('predict', work)

    def result(self, ident):
        path = self.checked_file('runs', ident)
        if not path.exists():
            raise FileNotFoundError('结果记录不存在')
        return json.loads(path.read_text(encoding='utf-8'))

    def history(self):
        records = []
        for path in sorted((self.data_dir / 'runs').glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:500]:
            try:
                r = json.loads(path.read_text(encoding='utf-8'))
                records.append({'id': r['id'], 'created_at': r.get('created_at'),
                                'dataset': r.get('metadata', {}).get('dataset'),
                                'perturbation': r.get('metadata', {}).get('perturbation', {}),
                                'genes_count': len(r.get('rows', []))})
            except (ValueError, KeyError):
                LOG.warning('Invalid history record: %s', path)
        return {'runs': records}

    @staticmethod
    def chemical(query):
        query = str(query).strip()
        if not query or len(query) > 200:
            raise ValueError('请输入不超过200字符的药物名称或PubChem CID')
        endpoint = 'cid' if query.isdigit() else 'name'
        url = f'https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/{endpoint}/{quote(query, safe="")}/property/CanonicalSMILES,IsomericSMILES,Title/JSON'
        req = urllib.request.Request(url, headers={'User-Agent': 'CellGemma-Windows/1.0'})
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.load(response)['PropertyTable']['Properties'][0]
        return {'name': result.get('Title', query), 'cid': result['CID'], 'smiles': result.get('SMILES') or result.get('IsomericSMILES') or result.get('CanonicalSMILES') or result.get('ConnectivitySMILES', '')}


def make_server(service, web_dir, port=0):
    web_dir = Path(web_dir).resolve()
    token = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        server_version = 'CellGemma/1.0'
        def log_message(self, fmt, *args):
            LOG.debug('%s ' + fmt, self.address_string(), *args)
        def send(self, status, data, content_type='application/json; charset=utf-8', extra=None):
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            elif isinstance(data, str):
                data = data.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            try:
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                # Closing/reloading a browser cancels in-flight HTTP responses.
                # Do not attempt to send a second error response to that socket.
                pass
        def auth(self):
            expected_host = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != expected_host:
                self.send(403, {'error': '请求来源不正确'})
                return False
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + expected_host:
                self.send(403, {'error': '请求来源不正确'})
                return False
            if not secrets.compare_digest(self.headers.get('X-Session-Token', ''), token):
                self.send(403, {'error': '会话已过期，请重新启动程序'})
                return False
            return True
        def json_body(self):
            length = int(self.headers.get('Content-Length', '0'))
            if length > 4 * 1024**2 or length < 0:
                raise ValueError('请求内容过大')
            value = json.loads(self.rfile.read(length) or b'{}')
            if not isinstance(value, dict):
                raise ValueError('请求必须为JSON对象')
            return value
        def do_GET(self):
            parsed = urlparse(self.path)
            try:
                if parsed.path.startswith('/api/'):
                    if not self.auth():
                        return
                    parts = parsed.path.strip('/').split('/')
                    route = parsed.path
                    if route == '/api/status': result = service.status()
                    elif route == '/api/catalog': result = service.catalog()
                    elif route == '/api/history': result = service.history()
                    elif len(parts) == 3 and parts[1] == 'jobs': result = service.job(parts[2])
                    elif len(parts) in (3, 4) and parts[1] == 'results':
                        result = service.result(parts[2])
                        if len(parts) == 4:
                            if parts[3] != 'csv': raise FileNotFoundError('路径不存在')
                            stream = io.StringIO(newline='')
                            fields = ['gene','control','mean_global','predicted','delta','residual']
                            if any('observed' in row for row in result['rows']): fields += ['observed']
                            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
                            writer.writeheader()
                            writer.writerows(result['rows'])
                            self.send(200, '\ufeff' + stream.getvalue(), 'text/csv; charset=utf-8', {'Content-Disposition': f'attachment; filename="cellgemma-{parts[2]}.csv"'})
                            return
                    else: raise FileNotFoundError('路径不存在')
                    self.send(200, result)
                else:
                    candidate = web_dir / ('index.html' if parsed.path == '/' else parsed.path.lstrip('/'))
                    if not candidate.resolve().is_relative_to(web_dir) or not candidate.is_file():
                        raise FileNotFoundError('文件不存在')
                    self.send(200, candidate.read_bytes(), mimetypes.guess_type(candidate.name)[0] or 'application/octet-stream')
            except Exception as exc:
                self.error(exc)
        def do_POST(self):
            if not self.auth(): return
            parsed = urlparse(self.path)
            try:
                if parsed.path == '/api/import':
                    options = parse_qs(parsed.query)
                    name = Path(options.get('name', ['expression.csv'])[0].replace('\\', '/')).name
                    suffix = Path(name).suffix.lower()
                    if suffix not in ('.csv', '.tsv', '.txt', '.h5ad'):
                        raise ValueError('请选择CSV、TSV或H5AD文件')
                    length = int(self.headers.get('Content-Length', '0'))
                    if length <= 0 or length > MAX_UPLOAD:
                        raise ValueError('导入文件应大于0且不超过2GB')
                    upload = service.data_dir / 'imports' / (uuid.uuid4().hex + suffix)
                    try:
                        remaining = length
                        with open(upload, 'xb') as output:
                            while remaining:
                                chunk = self.rfile.read(min(4 * 1024**2, remaining))
                                if not chunk: raise ValueError('文件上传不完整')
                                output.write(chunk)
                                remaining -= len(chunk)
                        result = service.import_file(upload, name, options.get('scale', ['log1p'])[0], float(options.get('target_sum', ['10000'])[0]))
                    finally:
                        # This randomly named temporary is always confined to the imports directory.
                        if upload.resolve().parent == (service.data_dir / 'imports').resolve() and upload.exists(): upload.unlink()
                else:
                    body = self.json_body()
                    route = parsed.path
                    parts = route.strip('/').split('/')
                    if route == '/api/model/download': result = service.start_download(body.get('source', 'modelscope'))
                    elif route == '/api/model/load': result = service.start_load(body)
                    elif route == '/api/model/unload': result = service.unload()
                    elif route == '/api/predict': result = service.predict(body)
                    elif route == '/api/chemical/lookup': result = service.chemical(body.get('query', ''))
                    elif len(parts) == 4 and parts[1] == 'jobs' and parts[3] == 'cancel': result = service.cancel(parts[2])
                    else: raise FileNotFoundError('路径不存在')
                self.send(200, result)
            except Exception as exc:
                self.error(exc)
        def error(self, exc):
            code = 409 if isinstance(exc, BusyError) else 404 if isinstance(exc, FileNotFoundError) else 400 if isinstance(exc, (ValueError, KeyError)) else 500
            LOG.exception('Request error')
            self.send(code, {'error': str(exc)})
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server, token
