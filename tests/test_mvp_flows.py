import os, sys, tempfile, json, time, subprocess
from pathlib import Path

# Chạy được ở mọi máy: repo root = thư mục cha của tests/, dùng chính Python đang chạy
ROOT = str(Path(__file__).resolve().parent.parent)
tmp = tempfile.mkdtemp()
env = {**os.environ, "AB_DATA_DIR": tmp, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
PORT = 8823

proc = subprocess.Popen([sys.executable, "server.py", "--port", str(PORT), "--no-kill-port"],
                        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
import requests
base = f"http://127.0.0.1:{PORT}"
for _ in range(80):
    try:
        requests.get(base + "/api/health", timeout=1); break
    except Exception: time.sleep(0.4)

ok = 0
fail = 0
def chk(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  OK   {label}")
    else: fail += 1; print(f"  FAIL {label}  {extra}")

def J(r):
    try: return r.json()
    except Exception: return {}

try:
    h = J(requests.get(base + "/api/health"))
    chk("health 1.1.0", h.get("ok") and h.get("version") == "1.1.0", h)

    a1 = J(requests.post(base + "/api/accounts", json={"name": "acc1", "email": "a1@x.com", "password": "pw1"}))
    a2 = J(requests.post(base + "/api/accounts", json={"name": "acc2", "email": "a2@x.com", "password": "pw2"}))
    chk("2 accounts", bool(a1.get("id") and a2.get("id")))

    # ---- check-link (endpoint mới)
    r = requests.post(base + "/api/check-link", json={"url": ""})
    chk("check-link empty -> 400", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/check-link", json={"url": "ftp://x"})
    chk("check-link bad scheme -> 400", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/check-link", json={"url": "https://example.invalid/"})
    d = J(r)
    chk("check-link unreachable -> ok:false", r.status_code == 200 and d.get("ok") is False and d.get("error"), d)

    # ---- monitor: dry flag + set_dry chưa chạy
    m = J(requests.get(base + "/api/monitor"))
    chk("monitor has dry/queue/held", all(k in m for k in ("dry", "queue", "held", "has_token")), list(m))
    r = requests.post(base + "/api/monitor/dry", json={"dry": True})
    chk("monitor/dry khi chưa chạy -> 400", r.status_code == 400, r.status_code)

    # ---- settings discord_token lưu được (cho luồng monitor)
    r = J(requests.put(base + "/api/settings", json={"discord_token": "fake-token-1234"}))
    chk("settings lưu token", r.get("has_discord_token") is True, r)
    m = J(requests.get(base + "/api/monitor"))
    chk("monitor thấy has_token", m.get("has_token") is True)
    r = requests.post(base + "/api/monitor/discord/test")
    d = J(r)
    chk("discord/test token sai -> ok:false", r.status_code == 200 and d.get("ok") is False, d)

    # ---- clear-cart (endpoint mới): chặn khi chưa chọn, chặn khi acc đang chạy task
    r = requests.post(base + "/api/tasks/clear-cart", json={"account_ids": []})
    chk("clear-cart no accounts -> 400", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/tasks/clear-cart", json={"account_ids": ["nope"]})
    chk("clear-cart unknown acc -> 400", r.status_code == 400, r.status_code)

    # ---- logs: xoá theo task
    requests.get(base + "/api/logs")
    r = requests.delete(base + "/api/logs")
    chk("logs clear all", J(r).get("ok") is True, J(r))

    # ---- proxy 2 mức: "sống" và "mở được site" phải tách nhau
    requests.put(base + f"/api/proxies/{a1['id']}", json={"proxy": "127.0.0.1:9:u:p"})
    rows = J(requests.get(base + "/api/proxies"))
    row = next((x for x in rows if x["account_id"] == a1["id"]), {})
    chk("proxies trả cả 'test' và 'site'", "test" in row and "site" in row, list(row))
    chk("site mặc định = null", row.get("site", {}).get("ok", "x") is None, row.get("site"))

    # build_requests_proxies phải nhúng user/pass vào URL (auth= của requests là auth server đích)
    import sys as _sys
    _sys.path.insert(0, ROOT)
    from engine.services.proxy_service import build_requests_proxies

    purl = build_requests_proxies({"host": "1.2.3.4", "port": 8080, "username": "u", "password": "p"})["http"]
    chk("proxy auth nằm trong URL", purl == "http://u:p@1.2.3.4:8080", purl)
    purl = build_requests_proxies({"host": "h", "port": 1, "username": "a@b", "password": "p:x"})["https"]
    chk("proxy auth được URL-encode", "a%40b" in purl and "p%3Ax" in purl, purl)

    # ---- proxy bị Yodobashi chặn phải chặn trước khi chạy (đốt thời gian mở Chrome)
    import sqlite3

    def mark_site_blocked(account_id):
        """Đánh dấu proxy đã test và bị chặn, đúng như test-site ghi vào DB."""
        con = sqlite3.connect(str(Path(tmp) / "yodobashi.db"), timeout=10)
        con.execute("UPDATE proxies SET site_ok = 0, site_status = 403 WHERE account_id = ?", (account_id,))
        con.commit()
        con.close()

    sys.path.insert(0, ROOT)
    from engine.hub import LogBuffer, RunOptions, TaskRegistry
    from engine.services.task_service import TaskService

    # Stub Store: chỉ cần proxy_for để kiểm tra quyết định chặn, không mở DB thật
    class _ProxyStore:
        def __init__(self, site):
            self._site = site

        def proxy_for(self, account_id):
            return {"label": "x", "test": {"ok": True}, "site": self._site}

        def account(self, account_id):
            return {"id": account_id, "name": account_id}

    svc = TaskService(_ProxyStore({"ok": False, "status": 403}), TaskRegistry(), LogBuffer())
    real = RunOptions({"account_ids": ["a"], "product_url": "https://x", "dry_run": False})
    real.apply_mode()
    why = svc._blocked_proxy_reason("a", real)
    chk("proxy bị chặn -> có lý do chặn", "Yodobashi" in why and "403" in why, why)

    dry = RunOptions({"account_ids": ["a"], "product_url": "https://x", "dry_run": True})
    dry.apply_mode()
    chk("dry-run vẫn cho chạy", svc._blocked_proxy_reason("a", dry) == "", "phải rỗng")

    off = RunOptions({"account_ids": ["a"], "product_url": "https://x", "skip_blocked_proxy": False})
    off.apply_mode()
    chk("tắt skip_blocked_proxy -> không chặn", svc._blocked_proxy_reason("a", off) == "")

    untested = TaskService(_ProxyStore({"ok": None, "status": None}), TaskRegistry(), LogBuffer())
    chk("proxy chưa test -> chỉ cảnh báo", untested._blocked_proxy_reason("a", real) == ""
        and "chưa test" in untested._untested_proxy_note("a", real))

    # start thật (không dry-run) qua API phải bị 409 kèm hướng dẫn
    mark_site_blocked(a1["id"])
    r = requests.post(base + "/api/tasks/start", json={
        "account_ids": [a1["id"]], "product_url": "https://example.invalid/x", "dry_run": False
    })
    d = J(r)
    chk("start acc proxy bị chặn -> 409", r.status_code == 409, r.status_code)
    chk("409 nói rõ bị Yodobashi chặn", "Yodobashi" in str(d.get("detail", "")), d)
    chk("409 dùng tên tài khoản, không phải id", "acc1" in str(d.get("detail", "")), d)

    # ---- proxy chưa test thì không bị dọn
    requests.put(base + f"/api/proxies/{a2['id']}", json={"proxy": "5.5.5.5:80:u:p"})
    pr = J(requests.post(base + "/api/proxies/prune-blocked"))
    chk("prune-blocked xoá đúng 1 proxy bị chặn", pr.get("removed") == 1, pr)
    rows = J(requests.get(base + "/api/proxies"))
    by_id = {x["account_id"]: x for x in rows}
    chk("proxy bị chặn đã bị xoá", not by_id[a1["id"]]["has_proxy"], by_id[a1["id"]])
    chk("proxy chưa test được giữ lại", by_id[a2["id"]]["has_proxy"], by_id[a2["id"]])

    # ---- bulk thiếu proxy phải báo số acc bị bỏ trống thay vì im lặng
    requests.delete(base + f"/api/proxies/{a2['id']}")
    bulk2 = J(requests.post(base + "/api/proxies/bulk", json={"text": "7.7.7.7:1:u:p", "target": "all", "mode": "each"}))
    chk("bulk báo số acc thiếu proxy", bulk2.get("applied") == 1 and bulk2.get("missing") == 1, bulk2)

    # ---- tasks: start, pause, resume, stop
    t = J(requests.post(base + "/api/tasks/start", json={
        "account_ids": [a1["id"]], "product_url": "https://example.invalid/x",
        "dry_run": True, "source": "test", "open_at_jst": ""
    }))
    tid = (t.get("ids") or [None])[0]
    chk("task start", bool(tid), t)
    time.sleep(0.8)
    r = requests.post(base + f"/api/tasks/{tid}/pause")
    chk("task pause", r.status_code == 200, r.status_code)
    r = requests.post(base + f"/api/tasks/{tid}/resume")
    chk("task resume", r.status_code == 200, r.status_code)
    r = requests.get(base + f"/api/tasks/{tid}")
    chk("task detail", J(r).get("id") == tid, J(r))
    r = requests.post(base + "/api/tasks/stop-all")
    chk("stop all", J(r).get("ok") is True, J(r))
    deadline = time.time() + 90
    tasks = []
    while time.time() < deadline:
        tasks = [x for x in J(requests.get(base + "/api/tasks")) if x["id"] == tid]
        if tasks and tasks[0]["status"] not in ("running", "queued", "paused"):
            break
        time.sleep(1.0)
    chk("task dừng và có step", bool(tasks) and tasks[0]["status"] in ("stopped", "done", "error"), tasks)
    hist = [x for x in J(requests.get(base + "/api/tasks/history")) if x["id"] == tid]
    chk("history ghi nhận", bool(hist), hist)

    # ---- hold
    r = requests.post(base + "/api/tasks/hold/start", json={"account_ids": [a2["id"]], "limit": 1})
    chk("hold start", J(r).get("ok") is True or r.status_code == 400, r.status_code)
    held = J(requests.get(base + "/api/tasks/hold/list"))
    chk("hold list", isinstance(held, list), held)
    r = requests.post(base + "/api/tasks/hold/stop", json={})
    chk("hold stop all", J(r).get("ok") is True, J(r))

    # ---- system
    b = J(requests.post(base + "/api/db/backup"))
    chk("backup", b.get("ok") is True and b.get("size", 0) > 0, b)
    lg = J(requests.get(base + "/api/logs"))
    chk("logs stream", "lines" in lg and "seq" in lg, list(lg))
    ev = J(requests.get(base + "/api/db/events"))
    kinds = {e["kind"] for e in ev}
    chk("events có run.finish", "run.finish" in kinds, sorted(kinds))
    st = J(requests.get(base + "/api/db/stats"))
    chk("db stats có runs/events", "runs" in st and "events" in st, st)
finally:
    proc.terminate()
    try: proc.wait(timeout=10)
    except Exception: proc.kill()

print(f"\n=== {ok} OK / {fail} FAIL ===")
sys.exit(1 if fail else 0)
