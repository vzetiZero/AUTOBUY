"""Kiểm tra môi trường trước khi cài: python tools/check_env.py"""
from __future__ import annotations

import json
import shutil
import sys


def main() -> int:
    report: dict[str, object] = {
        "python_ok": sys.version_info >= (3, 10),
        "python": sys.version.split()[0],
        "python_exe": sys.executable,
        "node": shutil.which("node") or "",
        "npm": shutil.which("npm") or "",
        "electron_exe": "",
    }
    try:
        out = __import__("subprocess").run(["node", "--version"], capture_output=True, text=True, timeout=15)
        report["node_version"] = out.stdout.strip()
    except Exception:
        report["node_version"] = ""
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["python_ok"] and report["node"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
