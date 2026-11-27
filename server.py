"""Chạy backend: python server.py [--port 8790] [--no-kill]"""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def kill_port_windows(port: int) -> bool:
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20
        ).stdout
    except Exception:
        return False
    killed = False
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3] == "LISTENING":
            pid = parts[4]
            try:
                subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, timeout=15)
                killed = True
            except Exception:
                pass
    return killed


def main() -> int:
    ap = argparse.ArgumentParser(description="AUTO BUY backend")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--kill-port", dest="kill", action="store_true", default=True)
    ap.add_argument("--no-kill-port", dest="kill", action="store_false")
    args = ap.parse_args()

    if port_busy(args.host, args.port):
        if args.kill and sys.platform == "win32":
            print(f"[server] Cổng {args.port} bận — giải phóng tiến trình cũ...")
            kill_port_windows(args.port)
        if port_busy(args.host, args.port):
            print(f"[server] Cổng {args.port} vẫn bận. Dùng --port <khác>.")
            return 1

    sys.path.insert(0, str(ROOT))
    from engine.api import run

    print(f"[server] API: http://{args.host}:{args.port}/docs")
    run(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
