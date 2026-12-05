"""Native desktop entry point; the model and API remain entirely on this computer."""
from __future__ import annotations
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading


def app_paths():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent, Path(sys._MEIPASS) / 'web'
    root = Path(__file__).resolve().parent
    return root, root / 'web'


def main():
    parser = argparse.ArgumentParser(description='CellGemma Desktop for Windows')
    parser.add_argument('--headless', action='store_true', help='Start local API for automated tests')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--port-file', type=Path)
    parser.add_argument('--data-root', type=Path)
    parser.add_argument('--model-dir', type=Path)
    parser.add_argument('--screenshot', type=Path)
    parser.add_argument('--exit-after', type=int, default=0)
    parser.add_argument('--download-model', action='store_true')
    parser.add_argument('--download-source', choices=('modelscope', 'huggingface'), default='modelscope')
    args = parser.parse_args()
    root, web = app_paths()
    root = args.data_root or root
    os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
    os.environ.setdefault('HF_HUB_DISABLE_IMPLICIT_TOKEN', '1')
    os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')
    os.environ.setdefault('HF_XET_HIGH_PERFORMANCE', '1')
    os.environ.setdefault('HF_XET_FIXED_DOWNLOAD_CONCURRENCY', '16')
    os.environ.setdefault('HF_XET_CLIENT_ENABLE_ADAPTIVE_CONCURRENCY', 'false')
    os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')
    (root / 'data' / 'logs').mkdir(parents=True, exist_ok=True)
    # pythonw.exe has no console streams; Torch/Transformers/tqdm still use them.
    if sys.stdout is None or sys.stderr is None:
        output_stream = open(root / 'data' / 'logs' / 'process-output.log', 'a', encoding='utf-8', buffering=1)
        if sys.stdout is None: sys.stdout = output_stream
        if sys.stderr is None: sys.stderr = output_stream
    log = RotatingFileHandler(root / 'data' / 'logs' / 'desktop.log', maxBytes=5*1024**2, backupCount=3, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[log], format='%(asctime)s %(levelname)s %(name)s %(message)s')
    if args.download_model:
        from cellgemma.downloads import download_model
        download_model(args.model_dir or root / 'models' / 'google-cellgemma-e4b', lambda s,p: print(s, flush=True), source=args.download_source)
        return 0
    from cellgemma.server import Service, make_server
    service = Service(root, args.model_dir)
    server, token = make_server(service, web, args.port)
    address = f'http://127.0.0.1:{server.server_port}'
    url = address + '/#token=' + token
    if args.port_file:
        args.port_file.parent.mkdir(parents=True, exist_ok=True)
        args.port_file.write_text(json.dumps({'base_url': address, 'token': token, 'pid': os.getpid()}), encoding='utf-8')
    if args.headless:
        print(json.dumps({'base_url': address, 'token': token, 'pid': os.getpid()}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if service.active_id: service.cancel(service.active_id)
            server.server_close()
        return 0
    from PySide6.QtCore import QUrl, QTimer, QSettings
    from PySide6.QtGui import QDesktopServices, QIcon
    from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QFileDialog
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    app = QApplication(sys.argv[:1])
    app.setApplicationName('CellGemma Desktop')
    from cellgemma import __version__
    app.setApplicationVersion(__version__)
    icon_path = web / 'icon.ico'
    if icon_path.exists(): app.setWindowIcon(QIcon(str(icon_path)))
    settings = QSettings(str(root / 'data' / 'window.ini'), QSettings.IniFormat)
    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, target, nav_type, is_main):
            if target.scheme() == 'http' and target.host() == '127.0.0.1' and target.port() == server.server_port:
                return True
            if target.scheme() in ('http', 'https') and nav_type == QWebEnginePage.NavigationTypeLinkClicked:
                QDesktopServices.openUrl(target)
            return False
        def createWindow(self, window_type):
            # Open an explicit external link in the user's normal browser.
            child = QWebEnginePage(self.profile(), self)
            def on_url(target):
                if target.scheme() in ('http', 'https'):
                    QDesktopServices.openUrl(target)
                child.deleteLater()
            child.urlChanged.connect(on_url)
            return child
    class Window(QMainWindow):
        def closeEvent(self, event):
            active = service.active_id
            if active:
                answer = QMessageBox.question(self, '任务仍在运行', '关闭窗口将停止当前任务。确定退出？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if answer != QMessageBox.Yes:
                    event.ignore()
                    return
                service.cancel(active)
            settings.setValue('geometry', self.saveGeometry())
            event.accept()
    window = Window()
    window.setWindowTitle('CellGemma Desktop · Windows 本地工作台')
    window.resize(1460, 960)
    window.setMinimumSize(1000, 700)
    geometry = settings.value('geometry')
    if geometry: window.restoreGeometry(geometry)
    view = QWebEngineView(window)
    profile = QWebEngineProfile('CellGemma', view)
    profile.setPersistentStoragePath(str(root / 'data' / 'web-profile'))
    profile.setCachePath(str(root / 'data' / 'web-cache'))
    page = Page(profile, view)
    page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
    view.setPage(page)
    def download(item):
        initial = str(Path.home() / 'Downloads' / item.downloadFileName())
        filename, _ = QFileDialog.getSaveFileName(window, '导出分析结果', initial)
        if filename:
            item.setDownloadDirectory(str(Path(filename).parent))
            item.setDownloadFileName(Path(filename).name)
            item.accept()
        else:
            item.cancel()
    profile.downloadRequested.connect(download)
    window.setCentralWidget(view)
    thread = threading.Thread(target=server.serve_forever, daemon=True, name='local-api')
    thread.start()
    view.setUrl(QUrl(url))
    window.show()
    if args.screenshot:
        def capture():
            args.screenshot.parent.mkdir(parents=True, exist_ok=True)
            view.grab().save(str(args.screenshot))
        QTimer.singleShot(8000, capture)
    if args.exit_after:
        QTimer.singleShot(args.exit_after * 1000, app.quit)
    code = app.exec()
    if service.active_id: service.cancel(service.active_id)
    server.shutdown()
    server.server_close()
    return code


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        import traceback
        detail = traceback.format_exc()
        root, _ = app_paths()
        (root / 'startup-error.txt').write_text(detail, encoding='utf-8')
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f'程序启动出现问题，详细信息已写入：\n{root / "startup-error.txt"}\n\n{detail[-1500:]}', 'CellGemma Desktop', 0x10)
        except Exception:
            pass
        raise
