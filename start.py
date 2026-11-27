"""Khởi động AUTO BUY: kiểm tra phụ thuộc, bật API rồi mở Electron."""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API_HOST = "127.0.0.1"
API_PORT = int(os.environ.get("AB_API_PORT", "8790"))

REQUIRED = ["fastapi", "uvicorn", "selenium", "requests", "websocket"]


def have(module: str) -> bool:
    try:
        __import__(module)
        return True
    except Exception:
        return False


def ensure_deps() -> None:
    missing = [m for m in REQUIRED if not have(m)]
    if not missing:
        return
    print("[start] Thiếu thư viện:", ", ".join(missing))
    print("[start] Đang cài requirements.txt ...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=False)


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((API_HOST, port)) == 0


def free_port() -> None:
    if not port_busy(API_PORT):
        return
    print(f"[start] Cổng {API_PORT} bận — giải phóng...")
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(f":{API_PORT}") and parts[3] == "LISTENING":
                subprocess.run(["taskkill", "/F", "/PID", parts[4]], capture_output=True, timeout=15)
    except Exception as exc:  # noqa: BLE001
        print("[start] Không giải phóng được cổng:", exc)
    time.sleep(0.7)


def start_api() -> subprocess.Popen:
    print(f"[start] Bật backend API ở {API_HOST}:{API_PORT}")
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    return subprocess.Popen(
        [sys.executable, "server.py", "--port", str(API_PORT), "--no-kill-port"],
        cwd=ROOT,
        env=env,
    )


def wait_api(timeout: float = 40) -> bool:
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://{API_HOST}:{API_PORT}/api/health", timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def start_electron() -> int:
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    if not (ROOT / "node_modules").exists():
        print("[start] Cài thư viện Node (npm install)...")
        subprocess.run([npm, "install"], cwd=ROOT, check=False)
    print("[start] Mở giao diện Electron...")
    return subprocess.run([npm, "start"], cwd=ROOT).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="AUTO BUY launcher")
    ap.add_argument("--web", action="store_true", help="Chỉ chạy API (không mở Electron)")
    ap.add_argument("--no-install", action="store_true", help="Không tự cài thư viện thiếu")
    args = ap.parse_args()

    print(json.dumps({"root": str(ROOT), "port": API_PORT}, ensure_ascii=False))
    if not args.no_install:
        ensure_deps()
    free_port()
    api = start_api()
    try:
        if wait_api():
            print("[start] Backend sẵn sàng.")
        else:
            print("[start] Backend chưa phản hồi — vẫn thử mở UI.")
        if args.web:
            print(f"[start] API: http://{API_HOST}:{API_PORT}/docs")
            api.wait()
            return 0
        return start_electron()
    except KeyboardInterrupt:
        return 0
    finally:
        if api.poll() is None:
            api.terminate()
            try:
                api.wait(timeout=8)
            except subprocess.TimeoutExpired:
                api.kill()


if __name__ == "__main__":
    raise SystemExit(main())
