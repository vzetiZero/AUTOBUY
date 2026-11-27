"""Giải phóng cổng TCP bị chiếm: python tools/free_port.py 8790"""
from __future__ import annotations

import socket
import subprocess
import sys
import time


def port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def find_pids(port: int) -> list[str]:
    """Tìm PID đang LISTEN trên cổng (Windows: netstat, POSIX: lsof)."""
    pids: list[str] = []
    if sys.platform == "win32":
        try:
            out = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20
            ).stdout
        except Exception:
            return pids
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3].upper() == "LISTENING":
                if parts[4] not in pids:
                    pids.append(parts[4])
    else:
        try:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}"], capture_output=True, text=True, timeout=20).stdout
            pids = [p.strip() for p in out.splitlines() if p.strip()]
        except Exception:
            pass
    return pids


def kill_pids(pids: list[str]) -> int:
    killed = 0
    for pid in pids:
        try:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, timeout=15)
            else:
                subprocess.run(["kill", "-9", pid], capture_output=True, timeout=15)
            killed += 1
        except Exception:
            pass
    return killed


def free_port(port: int, host: str = "127.0.0.1", quiet: bool = False) -> bool:
    if not port_busy(host, port):
        return True
    pids = find_pids(port)
    if not pids:
        return False
    if not quiet:
        print(f"[free_port] Port {port} busy by PID {', '.join(pids)} - terminating...")
    kill_pids(pids)
    for _ in range(20):
        if not port_busy(host, port):
            return True
        time.sleep(0.2)
    return not port_busy(host, port)


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    host = sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1"
    ok = free_port(port, host)
    print(f"[free_port] {'OK' if ok else 'FAILED'} - port {port}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
