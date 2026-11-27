"""Chạy toàn bộ kiểm thử hồi quy.

    .venv\\Scripts\\python.exe tests\\run_all.py

Mỗi file test tự bật một backend riêng trên cổng riêng với `AB_DATA_DIR` tạm,
nên không đụng vào `data/` thật và không cần tắt app đang chạy.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["test_api_contract.py", "test_mvp_flows.py"]


def main() -> int:
    failed: list[str] = []
    for name in FILES:
        print(f"\n=== {name} " + "=" * (58 - len(name)), flush=True)
        proc = subprocess.run([sys.executable, str(HERE / name)])
        if proc.returncode != 0:
            failed.append(name)
    print("\n" + "=" * 70)
    if failed:
        print("THẤT BẠI:", ", ".join(failed))
        return 1
    print("TẤT CẢ ĐỀU ĐẠT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
