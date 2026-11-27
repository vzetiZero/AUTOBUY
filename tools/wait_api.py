"""Chờ backend sẵn sàng: python tools/wait_api.py 8790 [timeout_giây]"""
from __future__ import annotations

import json
import socket
import sys
import time
import urllib.error
import urllib.request


def api_up(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=1.2) as r:
            body = json.loads(r.read().decode("utf-8"))
            return bool(body.get("ok"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return False


def socket_up(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    timeout = float(sys.argv[2]) if len(sys.argv) > 2 else 40
    host = "127.0.0.1"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if api_up(port, host):
            print(f"[wait_api] OK - http://{host}:{port}")
            return 0
        time.sleep(0.4)
    if socket_up(port, host):
        print(f"[wait_api] Port {port} is open but /api/health did not answer.")
    else:
        print(f"[wait_api] Backend not ready after {int(timeout)}s.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
