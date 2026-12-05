"""Build the standalone .NET Framework 4.8 installer (Windows, no NuGet).

python scripts/installer/build_installer.py --manifest release-manifest.json \
    --out build/installer/CellGemma-Desktop-Setup.exe

--test-build enables a separate loopback-only fixture interface. Never publish it.
The resulting production EXE has no Python/Node/gh or administrator dependency.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
RESOURCE = "CellGemma.Installer.Manifest.json"
REPOSITORY = "jerryyao46-ux/cellgemma-desktop"


def validate_manifest(value: dict) -> None:
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    def integer(x: object, name: str) -> int:
        require(type(x) is int and 0 <= x <= 2**63 - 1, f"{name}: expected nonnegative int64")
        return x

    def sha(x: object) -> bool:
        return isinstance(x, str) and re.fullmatch(r"[a-fA-F0-9]{64}", x) is not None

    require(type(value.get("format")) is int and value["format"] == 1, "format must be 1")
    require(value.get("version") == "1.2.0", "version must be 1.2.0")
    require(value.get("repository") == REPOSITORY, "repository mismatch")
    require(value.get("release_tag") == "v1.2.0", "release_tag mismatch")
    flavor = value.get("flavor", "full")
    require(flavor in ("full", "app"), "flavor must be full or app")
    archive = value["archive"]
    expected_name = f"CellGemma-Desktop-v1.2.0-Windows-x64-{'Full' if flavor == 'full' else 'App'}.zip"
    require(archive.get("name") == expected_name, "archive.name mismatch")
    require(archive.get("root_directory") == "CellGemma Desktop", "archive.root_directory mismatch")
    require(archive.get("executable") == "CellGemma Desktop.exe", "archive.executable mismatch")
    size = integer(archive["bytes"], "archive.bytes")
    require(size > 0 and sha(archive.get("sha256")), "archive size/hash invalid")
    require(size <= integer(value["required_free_bytes"], "required_free_bytes") <= 10**15, "required_free_bytes invalid")
    maximum = integer(value.get("max_relative_path_chars", 195), "max_relative_path_chars")
    require(len("CellGemma Desktop/CellGemma Desktop.exe") <= maximum <= 239, "max_relative_path_chars invalid")
    parts = value["parts"]
    require(isinstance(parts, list) and 1 <= len(parts) <= 999, "parts invalid")
    total = 0
    for index, part in enumerate(parts, 1):
        name = f"{expected_name}.{index:03d}"
        require(part.get("name") == name, "part filename sequence invalid")
        n = integer(part["bytes"], "part.bytes")
        require(0 < n < 2**31 and sha(part.get("sha256")), "part size/hash invalid")
        require(part.get("url") == f"https://github.com/{REPOSITORY}/releases/download/v1.2.0/{name}", "part URL must be fixed GitHub HTTPS")
        total += n
    require(total == size, "part sum does not match archive.bytes")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--test-build", action="store_true")
    args = parser.parse_args()
    manifest = args.manifest.resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    validate_manifest(data)
    csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.is_file():
        raise SystemExit(f".NET Framework C# compiler not found: {csc}")
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    args_list = [str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001", "/utf8output",
                 "/out:" + str(out), "/win32manifest:" + str(ROOT / "scripts/installer/app.manifest"),
                 "/win32icon:" + str(ROOT / "web/icon.ico"), "/resource:" + str(manifest) + "," + RESOURCE]
    if args.test_build:
        args_list.append("/define:TEST_BUILD")
    for reference in ("System.dll", "System.Core.dll", "System.Drawing.dll", "System.Windows.Forms.dll", "System.Web.Extensions.dll",
                      "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll"):
        args_list.append("/reference:" + str(csc.parent / reference))
    args_list.append(str(ROOT / "scripts/installer/Installer.cs"))
    subprocess.run(args_list, check=True)
    print(json.dumps({"out": str(out), "bytes": out.stat().st_size, "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
                      "resource": RESOURCE, "fixture_build": args.test_build, "flavor": data.get("flavor", "full")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
