"""Actual Windows installer integration tests using tiny, explicitly synthetic ZIP64 fixtures.

Run: python -m unittest discover -s tests -p test_installer_manifest.py -v
No model/application claims are derived from these fixtures. All generated files
are scoped below build/installer; no network request leaves loopback in fixture tests.
"""
from __future__ import annotations

import copy
import hashlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import unittest
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / "scripts/installer/build_installer.py"
ARCHIVE_NAME = "CellGemma-Desktop-v1.2.0-Windows-x64-Full.zip"
ROOT_NAME = "CellGemma Desktop"
EXE_NAME = "CellGemma Desktop.exe"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_zip(extra: list[tuple[str, bytes]] | None = None, symlink: bool = False) -> bytes:
    memory = io.BytesIO()
    previous_limit = zipfile.ZIP64_LIMIT
    zipfile.ZIP64_LIMIT = 1024  # Exercise real ZIP64 central records using a tiny fixture.
    try:
        with zipfile.ZipFile(memory, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            archive.writestr(f"{ROOT_NAME}/", b"")
            archive.writestr(f"{ROOT_NAME}/data/", b"")
            archive.writestr(f"{ROOT_NAME}/{EXE_NAME}", b"TEST FIXTURE ONLY - not a runnable model or application")
            archive.writestr(f"{ROOT_NAME}/data/payload.bin", os.urandom(2 * 1024 * 1024))
            archive.writestr(f"{ROOT_NAME}/data/sentinel.txt", b"fixture payload retained")
            for name, content in extra or []:
                archive.writestr(name, content)
            if symlink:
                item = zipfile.ZipInfo(f"{ROOT_NAME}/link")
                item.create_system = 3
                item.external_attr = 0o120777 << 16
                archive.writestr(item, "../outside")
    finally:
        zipfile.ZIP64_LIMIT = previous_limit
    assert b"PK\x06\x06" in memory.getvalue(), "fixture must exercise ZIP64"
    return memory.getvalue()


def manifest_for(data: bytes, base: str, *, production: bool = False) -> tuple[dict, dict[str, bytes]]:
    chunks = [data[i:i + 800_000] for i in range(0, len(data), 800_000)]
    files = {f"{ARCHIVE_NAME}.{index:03d}": value for index, value in enumerate(chunks, 1)}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        maximum = max(len(x.filename.rstrip("/")) for x in archive.infolist())
    m = {"format": 1, "version": "1.2.0", "flavor": "full", "repository": "jerryyao46-ux/cellgemma-desktop",
         "release_tag": "v1.2.0", "archive": {"name": ARCHIVE_NAME, "bytes": len(data), "sha256": digest(data),
         "root_directory": ROOT_NAME, "executable": EXE_NAME}, "required_free_bytes": 20_000_000,
         "max_relative_path_chars": max(maximum, len(ROOT_NAME + "/" + EXE_NAME)), "parts": []}
    for name, value in files.items():
        url = f"https://github.com/jerryyao46-ux/cellgemma-desktop/releases/download/v1.2.0/{name}" if production else base + "/" + name
        m["parts"].append({"name": name, "bytes": len(value), "sha256": digest(value), "url": url})
    return m, files


class FixtureServer:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self.mode = "normal"
        self.requests: list[dict] = []
        self.truncated = False
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                name = self.path.rsplit("/", 1)[-1]
                value = parent.files.get(name)
                if value is None:
                    self.send_error(404)
                    return
                header = self.headers.get("Range")
                offset = int(header.removeprefix("bytes=").split("-")[0]) if header else 0
                status = 206 if header and parent.mode != "ignore-range" else 200
                if status == 200:
                    offset = 0
                content = value[offset:]
                if parent.mode == "corrupt":
                    content = bytes([content[0] ^ 0xFF]) + content[1:]
                self.send_response(status)
                self.send_header("Content-Length", str(len(content)))
                if status == 206:
                    wrong = 1 if parent.mode == "bad-range" else 0
                    self.send_header("Content-Range", f"bytes {offset + wrong}-{len(value) - 1}/{len(value)}")
                self.end_headers()
                parent.requests.append({"name": name, "range": header, "offset": offset, "status": status})
                try:
                    if parent.mode == "disconnect" and not parent.truncated:
                        parent.truncated = True
                        self.wfile.write(content[:65_536])
                        self.wfile.flush()
                        self.connection.shutdown(socket.SHUT_RDWR)
                        self.connection.close()
                    else:
                        self.wfile.write(content)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@unittest.skipUnless(os.name == "nt", "requires Windows .NET Framework csc and runtime")
class InstallerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = ROOT / "build/installer" / ("tests-" + uuid.uuid4().hex[:8])
        cls.base.mkdir(parents=True)
        cls.zip_bytes = make_zip()
        cls.embedded, cls.part_data = manifest_for(cls.zip_bytes, "", production=True)
        embedded_path = cls.base / "embedded.json"
        embedded_path.write_text(json.dumps(cls.embedded), encoding="utf-8")
        cls.fixture_exe = cls.base / "Fixture-Setup.exe"
        cls.production_exe = cls.base / "Production-Setup.exe"
        for out, extra in ((cls.fixture_exe, ["--test-build"]), (cls.production_exe, [])):
            subprocess.run([sys.executable, str(BUILD_SCRIPT), "--manifest", str(embedded_path), "--out", str(out), *extra], check=True)
        cls.app_exe = cls.base / "App-Production-Setup.exe"
        app = copy.deepcopy(cls.embedded)
        app["flavor"] = "app"
        app["archive"]["name"] = app["archive"]["name"].replace("-Full.zip", "-App.zip")
        for part in app["parts"]:
            part["name"] = part["name"].replace("-Full.zip", "-App.zip")
            part["url"] = part["url"].replace("-Full.zip", "-App.zip")
        app_path = cls.base / "embedded-app.json"
        app_path.write_text(json.dumps(app), encoding="utf-8")
        subprocess.run([sys.executable, str(BUILD_SCRIPT), "--manifest", str(app_path), "--out", str(cls.app_exe)], check=True)
        cls.results = []

    @classmethod
    def tearDownClass(cls):
        summary = {"fixture_only": True, "contains_real_model": False, "tests": cls.results,
                   "test_root": str(cls.base), "production_exe": str(cls.production_exe), "fixture_exe": str(cls.fixture_exe)}
        path = ROOT / "build/installer/test-summary.json"
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nInstaller fixture evidence: {path}")

    def setUp(self):
        self.work = self.base / self._testMethodName.removeprefix("test_")
        self.work.mkdir()
        self.destination = self.work / "install"
        self.offline = self.work / "offline"
        self.offline.mkdir()
        self.counter = 0

    def run_exe(self, exe: Path, args: list[str]):
        self.counter += 1
        report = self.work / f"report-{self.counter}.json"
        result = subprocess.run([str(exe), *map(str, args), "--report-json", str(report)], timeout=60)
        self.assertTrue(report.is_file(), "installer must produce machine-readable result")
        data = json.loads(report.read_text(encoding="utf-8"))
        self.results.append({"test": self._testMethodName, "returncode": result.returncode, "report": data})
        return result.returncode, data

    def install(self, m: dict, *, destination=None, cancel=0):
        self.counter += 1
        manifest = self.work / f"manifest-{self.counter}.json"
        manifest.write_text(json.dumps(m), encoding="utf-8")
        flags = ["--test-install", "--manifest", manifest, "--dest", destination or self.destination, "--offline-dir", self.offline]
        if cancel:
            flags += ["--cancel-after-bytes", str(cancel)]
        return self.run_exe(self.fixture_exe, flags)

    def with_server(self):
        return FixtureServer(self.part_data)

    def server_manifest(self, server):
        return manifest_for(self.zip_bytes, server.url)[0]

    def cache_part(self, m):
        return self.destination / "download-cache" / ("1.2.0-" + m["archive"]["sha256"][:12]) / (m["parts"][0]["name"] + ".part")

    def assert_installed(self, report):
        self.assertTrue(report["success"], report)
        self.assertTrue(report["archive_verified"])
        self.assertEqual(report["verified_parts"], len(self.part_data))
        self.assertEqual((Path(report["final_path"]) / "data/sentinel.txt").read_bytes(), b"fixture payload retained")
        self.assertFalse(list(self.destination.glob(".cg-*")))

    def test_download_zip64_and_existing_install(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            code, report = self.install(m)
            self.assertEqual(code, 0)
            self.assert_installed(report)
            marker = self.destination / ROOT_NAME / "data/KEEP.txt"
            marker.write_text("keep original user data", encoding="utf-8")
            count = len(server.requests)
            code, second = self.install(m)
            self.assertEqual(code, 1)
            self.assertIn("已存在", second["error"])
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep original user data")
            self.assertEqual(len(server.requests), count)

    def test_cancel_then_http_range_resume(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            code, report = self.install(m, cancel=100_000)
            self.assertEqual(code, 2)
            self.assertTrue(report["cancelled"])
            partial = self.cache_part(m)
            saved = partial.stat().st_size
            self.assertGreater(saved, 0)
            self.assertLess(saved, m["parts"][0]["bytes"])
            self.assertFalse((self.destination / ROOT_NAME).exists())
            code, report = self.install(m)
            self.assertEqual(code, 0)
            self.assert_installed(report)
            self.assertGreaterEqual(report["resumed_bytes"], saved)
            self.assertTrue(any(r["range"] == f"bytes={saved}-" for r in server.requests))

    def test_http_200_restarts_instead_of_append(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            self.install(m, cancel=100_000)
            server.mode = "ignore-range"
            code, report = self.install(m)
            self.assertEqual(code, 0)
            self.assert_installed(report)
            self.assertGreater(report["restarted_downloads"], 0)

    def test_bad_content_range_does_not_append(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            self.install(m, cancel=100_000)
            partial = self.cache_part(m)
            before = partial.read_bytes()
            server.mode = "bad-range"
            code, report = self.install(m)
            self.assertEqual(code, 1)
            self.assertIn("Content-Range", report["error"])
            self.assertEqual(partial.read_bytes(), before)
            self.assertFalse((self.destination / ROOT_NAME).exists())

    def test_connection_loss_retries_and_resumes(self):
        with self.with_server() as server:
            server.mode = "disconnect"
            code, report = self.install(self.server_manifest(server))
            self.assertEqual(code, 0)
            self.assert_installed(report)
            self.assertGreater(report["retries"], 0)
            self.assertGreater(report["range_requests"], 0)

    def test_wrong_part_hash_quarantines(self):
        with self.with_server() as server:
            server.mode = "corrupt"
            code, report = self.install(self.server_manifest(server))
            self.assertEqual(code, 1)
            self.assertIn("SHA256", report["error"])
            self.assertGreater(report["quarantined_files"], 0)
            self.assertTrue(list(self.destination.rglob("*.invalid-*")))
            self.assertFalse((self.destination / ROOT_NAME).exists())

    def test_wrong_archive_hash_blocks_extract(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            m["archive"]["sha256"] = "0" * 64
            code, report = self.install(m)
            self.assertEqual(code, 1)
            self.assertFalse(report["archive_verified"])
            self.assertEqual(report["extracted_files"], 0)
            self.assertIn("完整ZIP SHA256", report["error"])
            self.assertFalse((self.destination / ROOT_NAME).exists())

    def test_offline_parts_skip_http(self):
        with self.with_server() as server:
            for name, value in self.part_data.items():
                (self.offline / name).write_bytes(value)
            code, report = self.install(self.server_manifest(server))
            self.assertEqual(code, 0)
            self.assert_installed(report)
            self.assertEqual(server.requests, [])
            self.assertEqual(report["downloaded_bytes"], 0)

    def test_zip_slip_absolute_and_symlink(self):
        cases = [("parent", [(f"{ROOT_NAME}/../escape.txt", b"evil")], False),
                 ("absolute", [("/escape.txt", b"evil")], False),
                 ("drive", [("C:/escape.txt", b"evil")], False),
                 ("symlink", [], True)]
        for name, extra, symlink in cases:
            with self.subTest(name=name):
                value = make_zip(extra, symlink)
                m, files = manifest_for(value, "http://127.0.0.1:1")
                for filename, body in files.items():
                    (self.offline / filename).write_bytes(body)
                code, report = self.install(m, destination=self.work / name)
                self.assertEqual(code, 1)
                self.assertTrue(report["archive_verified"])
                self.assertEqual(report["extracted_files"], 0)
                self.assertFalse((self.work / name / ROOT_NAME).exists())
                self.assertFalse((self.work / name / "escape.txt").exists())

    def test_long_destination_rejected_before_download(self):
        with self.with_server() as server:
            m = self.server_manifest(server)
            m["max_relative_path_chars"] = 195
            target = self.work / ("a" * 70)
            code, report = self.install(m, destination=target)
            self.assertEqual(code, 1)
            self.assertIn("过长", report["error"])
            self.assertEqual(server.requests, [])
            self.assertFalse(target.exists())

    def test_manifest_validation_int64_and_bad_fields(self):
        m = copy.deepcopy(self.embedded)
        m["archive"]["bytes"] = 3_800_000_000
        m["required_free_bytes"] = 55_000_000_000
        m["parts"] = m["parts"][:2]
        for p in m["parts"]:
            p["bytes"] = 1_900_000_000
            p["url"] = "http://127.0.0.1:1/" + p["name"]
        path = self.work / "valid-large.json"
        path.write_text(json.dumps(m), encoding="utf-8")
        code, report = self.run_exe(self.fixture_exe, ["--self-test", "--manifest", path])
        self.assertEqual(code, 0)
        self.assertEqual(report["archive_bytes"], 3_800_000_000)
        changes = [lambda x: x["parts"][0].update(name="../bad"), lambda x: x["parts"][0].update(sha256="g" * 64),
                   lambda x: x["archive"].update(bytes=1), lambda x: x["archive"].update(root_directory=".."),
                   lambda x: x["parts"][0].update(url="http://example.com/not-loopback"),
                   lambda x: x["parts"][0].update(bytes=1.5), lambda x: x["archive"].update(executable="../evil.exe")]
        for index, change in enumerate(changes):
            bad = copy.deepcopy(m)
            change(bad)
            path = self.work / f"bad-{index}.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            code, report = self.run_exe(self.fixture_exe, ["--self-test", "--manifest", path])
            self.assertEqual(code, 1)
            self.assertFalse(report["success"])

    def test_production_embedded_only_and_offline_silent(self):
        code, report = self.run_exe(self.production_exe, ["--self-test"])
        self.assertEqual(code, 0)
        code, report = self.run_exe(self.production_exe, ["--test-install", "--manifest", "anything", "--dest", self.destination])
        self.assertEqual(code, 1)
        code, report = self.run_exe(self.production_exe, ["--install", "--target", self.destination, "--manifest", "anything"])
        self.assertEqual(code, 1)
        for name, body in self.part_data.items():
            (self.production_exe.parent / name).write_bytes(body)
        code, report = self.run_exe(self.production_exe, ["--install", "--target", self.destination, "--no-launch"])
        self.assertEqual(code, 0)
        self.assert_installed(report)
        self.assertEqual(report["downloaded_bytes"], 0)

    def test_app_flavor_production_offline_silent(self):
        code, report = self.run_exe(self.app_exe, ["--self-test"])
        self.assertEqual(code, 0)
        for name, body in self.part_data.items():
            (self.app_exe.parent / name.replace("-Full.zip", "-App.zip")).write_bytes(body)
        report_path = self.work / "alias-report.json"
        process = subprocess.run([str(self.app_exe), "--install", "--target", str(self.destination), "--report", str(report_path), "--no-launch"], timeout=60)
        self.assertEqual(process.returncode, 0)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assert_installed(report)
        self.assertEqual(report["downloaded_bytes"], 0)

    def test_bad_offline_part_is_not_used_or_changed(self):
        with self.with_server() as server:
            name = next(iter(self.part_data))
            broken = bytes([self.part_data[name][0] ^ 0xFF]) + self.part_data[name][1:]
            (self.offline / name).write_bytes(broken)
            code, report = self.install(self.server_manifest(server))
            self.assertEqual(code, 0)
            self.assert_installed(report)
            self.assertEqual((self.offline / name).read_bytes(), broken)
            self.assertGreater(report["downloaded_bytes"], 0)

    def test_python_build_validation_rejects_remote_or_traversal(self):
        spec = importlib.util.spec_from_file_location("installer_build", BUILD_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.validate_manifest(copy.deepcopy(self.embedded))
        for mutate in (lambda x: x["parts"][0].update(url="http://github.com/x"),
                       lambda x: x["archive"].update(name="../x.zip"),
                       lambda x: x["parts"][0].update(bytes=True)):
            bad = copy.deepcopy(self.embedded)
            mutate(bad)
            with self.assertRaises(ValueError):
                module.validate_manifest(bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
