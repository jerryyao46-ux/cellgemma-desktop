"""Relocation/read-only regressions using temporary fixtures, never system ACLs."""
import io
import json
from pathlib import Path

import pytest

from cellgemma import paths
import main as desktop


def model_fixture(directory, *, sharded=False):
    directory.mkdir(parents=True, exist_ok=True)
    names = set(paths._REQUIRED_MODEL_FILES)
    names.update(f'decoders/{decoder}/{part}' for decoder in paths._DECODERS
                 for part in ('config.json', 'model.safetensors', 'mean_delta_global.json'))
    names.add('model-00001-of-00001.safetensors' if sharded else 'model.safetensors')
    for name in names:
        asset = directory / name
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(b'test asset')
    if sharded:
        name = 'model.safetensors.index.json'
        (directory / name).write_text(json.dumps({'weight_map': {'tensor': 'model-00001-of-00001.safetensors'}}), encoding='utf-8')
        names.add(name)
    manifest = {'files': [{'path': name, 'size': (directory / name).stat().st_size} for name in sorted(names)]}
    (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return directory


def deny_writes(monkeypatch, *roots):
    original = paths._probe_writable_directory
    denied = [root.resolve() for root in roots]
    calls = []
    def probe(directory):
        directory = directory.resolve()
        calls.append(directory)
        if any(directory == root or directory.is_relative_to(root) for root in denied):
            raise PermissionError(f'simulated read-only fixture: {directory}')
        original(directory)
    monkeypatch.setattr(paths, '_probe_writable_directory', probe)
    return calls


@pytest.fixture
def local_appdata(tmp_path, monkeypatch):
    local = tmp_path / '用户 本地数据'
    monkeypatch.setenv('LOCALAPPDATA', str(local))
    return local / paths.APP_DIRECTORY


def test_portable_preserves_existing_records_and_removes_only_own_probes(tmp_path, local_appdata):
    app = tmp_path / '应用 目录'
    records = app / 'data' / 'runs'
    records.mkdir(parents=True)
    record = records / 'existing.json'
    record.write_bytes(b'{"history": true}')
    unrelated = app / '.cellgemma-write-user.tmp'
    unrelated.write_bytes(b'preserve')
    result = paths.choose_paths(app)
    assert result.app_root == result.state_root == app.resolve()
    assert result.web_dir == app / 'web'
    assert result.model_dir == app / paths.MODEL_DIRECTORY
    assert record.read_bytes() == b'{"history": true}'
    assert unrelated.read_bytes() == b'preserve'
    assert list(app.rglob('.cellgemma-write-*.tmp')) == [unrelated]
    assert not local_appdata.exists()


def test_readonly_install_uses_local_state_without_changing_resource_root(tmp_path, local_appdata, monkeypatch):
    app = tmp_path / 'Read only app'
    app.mkdir()
    deny_writes(monkeypatch, app)
    result = paths.choose_paths(app)
    assert result.state_root == local_appdata
    assert result.app_root == app
    assert result.web_dir == app / 'web'
    assert result.model_dir == local_appdata / paths.MODEL_DIRECTORY
    assert (local_appdata / 'data' / 'logs').is_dir()
    assert not (app / 'data').exists()


def test_readonly_existing_cache_triggers_fallback(tmp_path, local_appdata, monkeypatch):
    app = tmp_path / 'App'
    deny_writes(monkeypatch, app / 'data' / 'web-cache')
    result = paths.choose_paths(app)
    assert result.state_root == local_appdata


def test_explicit_state_root_never_redirects_resources(tmp_path, local_appdata):
    app, state = tmp_path / 'app', tmp_path / 'selected data'
    result = paths.choose_paths(app, state)
    assert result.state_root == state
    assert result.web_dir == app / 'web'
    assert result.model_dir == state / paths.MODEL_DIRECTORY
    assert not (app / 'data').exists()
    assert not local_appdata.exists()


def test_explicit_readonly_state_raises_without_local_fallback(tmp_path, local_appdata, monkeypatch):
    explicit = tmp_path / 'chosen readonly'
    calls = deny_writes(monkeypatch, explicit)
    with pytest.raises(paths.PathSelectionError, match='--data-root') as error:
        paths.choose_paths(tmp_path / 'app', explicit)
    assert str(explicit) in str(error.value)
    assert local_appdata not in calls
    assert not local_appdata.exists()


def test_explicit_model_overrides_bundle_and_remains_independent_of_state(tmp_path, local_appdata):
    app, state, model = tmp_path / 'app', tmp_path / 'data', tmp_path / 'existing models'
    model_fixture(app / paths.MODEL_DIRECTORY)
    result = paths.choose_paths(app, state, model)
    assert result.state_root == state
    assert result.model_dir == model
    assert not model.exists(), 'explicit models are not modified just by resolving a path'


def test_relative_chinese_space_paths_resolve_against_working_directory(tmp_path, local_appdata, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = paths.choose_paths('安装 包', '实验 数据', '已有 模型')
    assert result.app_root == tmp_path / '安装 包'
    assert result.web_dir == tmp_path / '安装 包' / 'web'
    assert result.state_root == tmp_path / '实验 数据'
    assert result.model_dir == tmp_path / '已有 模型'


@pytest.mark.parametrize('sharded', [False, True])
def test_readonly_complete_bundle_is_reused_without_any_model_write(tmp_path, local_appdata, monkeypatch, sharded):
    app = tmp_path / 'readonly app'
    bundle = model_fixture(app / paths.MODEL_DIRECTORY, sharded=sharded)
    before = {str(p.relative_to(bundle)): p.read_bytes() for p in bundle.rglob('*') if p.is_file()}
    calls = deny_writes(monkeypatch, app)
    result = paths.choose_paths(app)
    assert result.model_dir == bundle
    assert result.state_root == local_appdata
    assert bundle not in calls, 'complete read-only bundles need no write probe'
    assert before == {str(p.relative_to(bundle)): p.read_bytes() for p in bundle.rglob('*') if p.is_file()}
    assert not (local_appdata / 'models').exists()


def test_bundle_preferred_even_with_explicit_state_root(tmp_path, local_appdata):
    app = tmp_path / 'app'
    bundle = model_fixture(app / paths.MODEL_DIRECTORY)
    result = paths.choose_paths(app, tmp_path / 'different state')
    assert result.model_dir == bundle


def test_partial_writable_bundle_preserves_download_progress(tmp_path, local_appdata):
    app = tmp_path / 'app'
    bundle = app / paths.MODEL_DIRECTORY
    bundle.mkdir(parents=True)
    partial = bundle / 'model.safetensors.part'
    partial.write_bytes(b'existing download prefix')
    result = paths.choose_paths(app, tmp_path / 'different state')
    assert result.model_dir == bundle
    assert partial.read_bytes() == b'existing download prefix'


def test_partial_readonly_bundle_errors_instead_of_redownloading(tmp_path, local_appdata, monkeypatch):
    app = tmp_path / 'readonly app'
    bundle = app / paths.MODEL_DIRECTORY
    bundle.mkdir(parents=True)
    partial = bundle / 'model.safetensors.part'
    partial.write_bytes(b'existing download prefix')
    deny_writes(monkeypatch, app)
    with pytest.raises(paths.PathSelectionError, match='--model-dir') as error:
        paths.choose_paths(app)
    assert str(bundle) in str(error.value)
    assert '未开始新下载' in str(error.value)
    assert partial.read_bytes() == b'existing download prefix'
    assert not (local_appdata / 'models').exists()
    # An explicit alternative is a user decision, so it bypasses the partial bundle.
    assert paths.choose_paths(app, explicit_model_dir=tmp_path / 'selected model').model_dir == tmp_path / 'selected model'


def test_empty_readonly_bundle_uses_writable_state(tmp_path, local_appdata, monkeypatch):
    app = tmp_path / 'readonly app'
    (app / paths.MODEL_DIRECTORY).mkdir(parents=True)
    deny_writes(monkeypatch, app)
    assert paths.choose_paths(app).model_dir == local_appdata / paths.MODEL_DIRECTORY


@pytest.mark.parametrize('damage', ['missing-primary', 'empty-primary', 'bad-manifest', 'manifest-traversal', 'empty-index'])
def test_incomplete_readonly_manifest_never_claimed_complete(tmp_path, local_appdata, monkeypatch, damage):
    app = tmp_path / 'readonly app'
    bundle = model_fixture(app / paths.MODEL_DIRECTORY, sharded=True)
    if damage == 'missing-primary':
        (bundle / 'tokenizer.json').unlink()
    elif damage == 'empty-primary':
        (bundle / 'tokenizer.json').write_bytes(b'')
    elif damage == 'bad-manifest':
        (bundle / 'manifest.json').write_text('{', encoding='utf-8')
    elif damage == 'manifest-traversal':
        manifest = json.loads((bundle / 'manifest.json').read_text(encoding='utf-8'))
        manifest['files'][0]['path'] = '../outside.json'
        (bundle / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    else:
        (bundle / 'model.safetensors.index.json').write_text('{"weight_map": {}}', encoding='utf-8')
    deny_writes(monkeypatch, app)
    with pytest.raises(paths.PathSelectionError, match='资产不完整'):
        paths.choose_paths(app)


def test_unwritable_portable_and_local_fallback_reports_both(tmp_path, local_appdata, monkeypatch):
    app = tmp_path / 'readonly app'
    deny_writes(monkeypatch, app, local_appdata)
    with pytest.raises(paths.PathSelectionError, match='--data-root') as error:
        paths.choose_paths(app)
    assert str(app) in str(error.value)
    assert str(local_appdata) in str(error.value)


def test_no_localappdata_uses_current_user_home(tmp_path, monkeypatch):
    monkeypatch.delenv('LOCALAPPDATA', raising=False)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path / 'user'))
    assert paths.local_state_root() == tmp_path / 'user' / 'AppData' / 'Local' / paths.APP_DIRECTORY


def test_main_passes_separate_model_state_and_web_to_service(tmp_path, local_appdata, monkeypatch):
    from cellgemma import server
    app = tmp_path / 'relocated app'
    bundle = model_fixture(app / paths.MODEL_DIRECTORY)
    state = tmp_path / 'separate state'
    calls = {}
    class Service:
        active_id = None
        def __init__(self, root, model_dir=None):
            calls.update(root=root, model_dir=model_dir)
    class Server:
        server_port = 12345
        def serve_forever(self): pass
        def server_close(self): calls['closed'] = True
    def make_server(service, web, port):
        calls['web'] = web
        return Server(), 'test-token'
    monkeypatch.setattr(desktop, 'app_paths', lambda: (app, app / 'web'))
    monkeypatch.setattr(server, 'Service', Service)
    monkeypatch.setattr(server, 'make_server', make_server)
    monkeypatch.setattr(desktop, 'RotatingFileHandler', lambda filename, **kwargs: calls.update(log=filename))
    monkeypatch.setattr(desktop.logging, 'basicConfig', lambda **kwargs: None)
    assert desktop.run(['--headless', '--data-root', str(state)]) == 0
    assert calls == {'root': state, 'model_dir': bundle, 'web': app / 'web',
                     'log': state / 'data' / 'logs' / 'desktop.log', 'closed': True}


def test_startup_error_logs_use_state_then_local_then_temp(tmp_path, local_appdata, monkeypatch):
    import tempfile
    state = tmp_path / 'state'
    temporary = tmp_path / 'temp'
    monkeypatch.setattr(tempfile, 'gettempdir', lambda: str(temporary))
    candidates = list(desktop._startup_log_candidates(state))
    assert candidates == [state / 'data/logs/startup-error.txt', local_appdata / 'data/logs/startup-error.txt',
                          temporary / paths.APP_DIRECTORY / 'startup-error.txt']
    original = Path.write_text
    tried = []
    def write(path, text, **kwargs):
        tried.append(path)
        if len(tried) < 3:
            raise PermissionError('simulated log access failure')
        return original(path, text, **kwargs)
    monkeypatch.setattr(Path, 'write_text', write)
    monkeypatch.setattr(desktop.sys, 'stderr', io.StringIO())
    detail = 'OriginalException: preserve me'
    result = desktop.report_startup_error(detail, state)
    assert result == candidates[-1]
    assert result.read_text(encoding='utf-8') == detail
    assert tried == candidates
    assert detail in desktop.sys.stderr.getvalue()


@pytest.mark.parametrize('gui', [False, True])
def test_all_log_writes_fail_but_original_detail_is_reported(tmp_path, monkeypatch, gui):
    candidates = [tmp_path / f'{index}/startup-error.txt' for index in range(3)]
    monkeypatch.setattr(desktop, '_startup_log_candidates', lambda root: iter(candidates))
    def failed_write(*args, **kwargs): raise PermissionError('secondary filesystem error')
    monkeypatch.setattr(Path, 'write_text', failed_write)
    stream, dialogs = io.StringIO(), []
    monkeypatch.setattr(desktop.sys, 'stderr', stream)
    monkeypatch.setattr(desktop, '_show_startup_error', dialogs.append)
    detail = 'OriginalException: startup import failed'
    assert desktop.report_startup_error(detail, gui=gui) is None
    assert detail in stream.getvalue()
    assert all(str(path) in stream.getvalue() for path in candidates)
    assert len(dialogs) == int(gui)
    if gui:
        assert detail in dialogs[0]


@pytest.mark.parametrize('argv', [['--headless'], ['--download-model'], ['--exit-after=1'], ['--screenshot', 'test.png']])
def test_pre_parser_failure_never_blocks_automation(tmp_path, monkeypatch, argv):
    original = RuntimeError('original pre-parser failure')
    def fail_before_parser(arguments): raise original
    monkeypatch.setattr(desktop, 'main', fail_before_parser)
    monkeypatch.setattr(desktop, '_startup_log_candidates', lambda root: iter([tmp_path / 'error.txt']))
    monkeypatch.setattr(desktop.sys, 'stderr', io.StringIO())
    dialogs = []
    monkeypatch.setattr(desktop, '_show_startup_error', dialogs.append)
    with pytest.raises(RuntimeError) as error:
        desktop.run(argv)
    assert error.value is original
    assert dialogs == []
    assert 'original pre-parser failure' in (tmp_path / 'error.txt').read_text(encoding='utf-8')


def test_reporting_and_console_failures_never_mask_original(monkeypatch):
    original = RuntimeError('original startup failure')
    def fail(arguments): raise original
    def reporting_failed(*args, **kwargs): raise OSError('secondary reporting failure')
    monkeypatch.setattr(desktop, 'main', fail)
    monkeypatch.setattr(desktop, 'report_startup_error', reporting_failed)
    with pytest.raises(RuntimeError) as error:
        desktop.run(['--headless'])
    assert error.value is original


def test_entrypoint_preserves_exception_when_every_log_and_dialog_fail(tmp_path, monkeypatch):
    original = RuntimeError('the original startup failure')
    def fail(arguments): raise original
    def secondary(*args, **kwargs): raise OSError('secondary reporting failure')
    monkeypatch.setattr(desktop, 'main', fail)
    monkeypatch.setattr(desktop, '_startup_log_candidates', lambda root: iter([tmp_path / 'error.txt']))
    monkeypatch.setattr(Path, 'write_text', secondary)
    monkeypatch.setattr(desktop.sys, 'stderr', None)
    monkeypatch.setattr(desktop.sys, '__stderr__', None)
    monkeypatch.setattr(desktop, '_show_startup_error', secondary)
    with pytest.raises(RuntimeError) as error:
        desktop.run([])
    assert error.value is original


def test_missing_or_broken_console_does_not_prevent_gui_error(tmp_path, monkeypatch):
    class BrokenStream:
        def write(self, message): raise OSError('broken stream')
    monkeypatch.setattr(desktop.sys, 'stderr', BrokenStream())
    monkeypatch.setattr(desktop.sys, '__stderr__', None)
    monkeypatch.setattr(desktop, '_startup_log_candidates', lambda root: iter([]))
    dialogs = []
    monkeypatch.setattr(desktop, '_show_startup_error', dialogs.append)
    assert desktop.report_startup_error('OriginalException: no console', gui=True) is None
    assert 'OriginalException: no console' in dialogs[0]
