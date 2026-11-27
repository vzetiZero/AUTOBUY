import os, sys, tempfile, json, time, subprocess
from pathlib import Path

# Chạy được ở mọi máy: repo root = thư mục cha của tests/, dùng chính Python đang chạy
ROOT = str(Path(__file__).resolve().parent.parent)
tmp = tempfile.mkdtemp()
env = {**os.environ, "AB_DATA_DIR": tmp, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
PORT = 8821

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
    chk("health", h.get("ok") and h.get("version") == "1.1.0", h)
    chk("health has tasks/monitor/db", all(k in h for k in ("tasks", "monitor", "db")), list(h))

    ov = J(requests.get(base + "/api/overview"))
    chk("overview", "health" in ov and "runs" in ov)

    # --- accounts: validation
    r = requests.post(base + "/api/accounts", json={"email": "", "password": "x"})
    chk("account reject empty email", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/accounts", json={"email": "a@x.com"})
    chk("account reject empty password", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/accounts", json={"email": "bad-email", "password": "p"})
    chk("account reject bad email", r.status_code == 400, r.status_code)

    a1 = J(requests.post(base + "/api/accounts", json={"name": "acc1", "email": "a1@x.com", "password": "pw1"}))
    chk("account create", bool(a1.get("id")), a1)
    chk("account has_password", a1.get("has_password") is True, a1)
    chk("account no password leak", "password" not in a1 or not a1.get("password"), a1)

    r = requests.post(base + "/api/accounts", json={"name": "dup", "email": "a1@x.com", "password": "pw"})
    chk("account reject duplicate email", r.status_code == 409, r.status_code)

    a2 = J(requests.post(base + "/api/accounts", json={"name": "acc2", "email": "a2@x.com", "password": "pw2"}))
    chk("account 2", bool(a2.get("id")))

    lst = J(requests.get(base + "/api/accounts"))
    chk("account list 2", len(lst) == 2, len(lst))
    chk("account list has ready", "ready" in lst[0], lst[0])

    r = requests.get(base + "/api/accounts/nope")
    chk("account 404", r.status_code == 404, r.status_code)

    r = J(requests.post(base + f"/api/accounts/{a1['id']}/toggle"))
    chk("toggle -> disabled", r.get("enabled") is False, r)
    r = J(requests.post(base + f"/api/accounts/{a1['id']}/enable", json={"enabled": True}))
    chk("enable back", r.get("enabled") is True, r)

    # --- profiles
    p1 = J(requests.post(base + "/api/profiles", json={"name": "card A", "card_number": "4111 1111 1111 1111", "card_exp": "12/28", "cvv": "123"}))
    chk("profile create", bool(p1.get("id")), p1)
    chk("profile masks card", "1111" in (p1.get("card_number") or ""), p1.get("card_number"))
    r = requests.post(base + "/api/profiles", json={"name": "card A", "card_number": "4111111111111111"})
    chk("profile dup name 409", r.status_code == 409, r.status_code)
    r = requests.post(base + "/api/profiles", json={"name": "x", "card_number": "123"})
    chk("profile bad card 400", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/profiles", json={"name": "y", "card_exp": "13/2028"})
    chk("profile bad exp 400", r.status_code == 400, r.status_code)
    rv = J(requests.post(base + f"/api/profiles/{p1['id']}/reveal"))
    chk("profile reveal cvv", rv.get("cvv") == "123", rv)

    # gán profile
    r = J(requests.post(base + f"/api/accounts/{a1['id']}/profile", json={"profile": "card A"}))
    chk("assign profile", r.get("profile") == "card A", r)
    r = requests.post(base + f"/api/accounts/{a1['id']}/profile", json={"profile": "khong-co"})
    chk("assign missing profile 404", r.status_code == 404, r.status_code)
    r = requests.delete(base + f"/api/profiles/{p1['id']}")
    chk("delete in-use profile 409", r.status_code == 409, r.status_code)

    # --- proxies
    r = requests.put(base + f"/api/proxies/{a1['id']}", json={"proxy": "not a proxy"})
    chk("proxy bad format 400", r.status_code == 400, r.status_code)
    pr = J(requests.put(base + f"/api/proxies/{a1['id']}", json={"proxy": "1.1.1.1:8080:u:p"}))
    chk("proxy set", pr.get("label") == "u@1.1.1.1:8080", pr)
    chk("proxy hides password", "password" not in pr or not pr.get("password"), pr)

    bulk = J(requests.post(base + "/api/proxies/bulk", json={"text": "2.2.2.2:80:a:b\n3.3.3.3:81:c:d\n# x", "target": "all", "clear": True}))
    chk("proxy bulk applied", bulk.get("applied") == 2 and bulk.get("parsed") == 2, bulk)
    r = requests.post(base + "/api/proxies/bulk", json={"text": "", "target": "all"})
    chk("proxy bulk empty 400", r.status_code == 400, r.status_code)
    dist = J(requests.post(base + "/api/proxies/distribute", json={"text": "9.9.9.9:1:u:p", "target": "all"}))
    chk("proxy distribute", dist.get("applied") == 2, dist)
    rows = J(requests.get(base + "/api/proxies"))
    chk("proxy list rows", len(rows) == 2 and all(x["has_proxy"] for x in rows), rows)
    r = J(requests.delete(base + f"/api/proxies/{a1['id']}"))
    chk("proxy delete", r.get("ok") is True, r)

    # --- settings
    s = J(requests.get(base + "/api/settings"))
    chk("settings get", "auto_confirm" in s)
    r = requests.put(base + "/api/settings", json={"timeout_request": 999})
    chk("settings reject out of range", r.status_code == 400, r.status_code)
    r = requests.put(base + "/api/settings", json={"timeout_request": 20, "headless": True})
    chk("settings update", r.status_code == 200 and J(r).get("timeout_request") == 20, J(r).get("timeout_request"))
    r = requests.put(base + "/api/settings", json={"webhook_url": "http://insecure"})
    chk("settings reject http webhook", r.status_code == 400, r.status_code)

    # --- monitor config validation
    r = requests.put(base + "/api/monitor", json={"channels": "abc"})
    chk("monitor reject channels non-list", r.status_code == 400, r.status_code)
    r = requests.put(base + "/api/monitor", json={"channels": [{"id": "111", "name": "test"}], "keywords_any": ["yodobashi"]})
    chk("monitor update", r.status_code == 200, r.status_code)
    m = J(requests.get(base + "/api/monitor"))
    chk("monitor state", "running" in m and "has_token" in m and m.get("has_token") is False, list(m))
    r = requests.post(base + "/api/monitor/start", json={})
    chk("monitor start without token 400", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/monitor/discord/test")
    chk("discord test without token 400", r.status_code == 400, r.status_code)

    # --- tasks: validation
    r = requests.post(base + "/api/tasks/start", json={"account_ids": [], "product_url": "https://x"})
    chk("task reject no account", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/tasks/start", json={"account_ids": [a1["id"]], "product_url": ""})
    chk("task reject no url", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/tasks/start", json={"account_ids": [a1["id"]], "product_url": "ftp://x"})
    chk("task reject bad scheme", r.status_code == 400, r.status_code)
    r = requests.post(base + "/api/tasks/start", json={"account_ids": ["nope"], "product_url": "https://x.com"})
    chk("task unknown account 404/409", r.status_code in (404, 409), r.status_code)

    # dry-run task thật (sẽ lỗi Chrome/URL nhưng phải vào registry và ghi lịch sử)
    t = J(requests.post(base + "/api/tasks/start", json={
        "account_ids": [a1["id"]], "product_url": "https://www.yodobashi.com/", "dry_run": True, "source": "test"
    }))
    chk("task start returns ids", bool(t.get("ids")), t)
    time.sleep(1.0)
    tl = J(requests.get(base + "/api/tasks"))
    chk("task in registry", len(tl) >= 1, tl)
    hist = J(requests.get(base + "/api/tasks/history"))
    chk("task history row", len(hist) >= 1, hist)
    if hist:
        chk("history has source", hist[0].get("source") == "test", hist[0].get("source"))
    st = J(requests.get(base + "/api/tasks/stats"))
    chk("task stats", "active" in st and "history" in st, st)

    r = requests.post(base + "/api/tasks/task9999/stop")
    chk("stop unknown task 404", r.status_code == 404, r.status_code)
    r = J(requests.post(base + "/api/tasks/stop-all"))
    chk("stop all", "stopped" in r, r)

    # hold
    r = requests.post(base + "/api/tasks/hold/start", json={"account_ids": [], "limit": 2})
    chk("hold no accounts 400", r.status_code == 400, r.status_code)
    held = J(requests.get(base + "/api/tasks/hold/list"))
    chk("hold list empty", held == [], held)

    # --- system
    b = J(requests.post(base + "/api/db/backup"))
    chk("backup ok", b.get("ok") is True and b.get("size", 0) > 0, b)
    bl = J(requests.get(base + "/api/db/backups"))
    chk("backup list", len(bl) >= 1, bl)
    r = requests.post(base + "/api/db/restore", json={"name": "khong-co.db"})
    chk("restore missing 400", r.status_code == 400, r.status_code)
    lf = J(requests.get(base + "/api/logs/files"))
    chk("log files", isinstance(lf, list), lf)
    r = requests.get(base + "/api/logs/file", params={"name": "khong-co.log"})
    chk("read missing log 400", r.status_code == 400, r.status_code)
    cl = J(requests.post(base + "/api/system/cleanup", json={"days": 1}))
    chk("cleanup", cl.get("ok") is True, cl)
    pr = J(requests.post(base + "/api/system/prune-runs", json={"keep": 5}))
    chk("prune runs", pr.get("ok") is True, pr)

    # logs stream
    lg = J(requests.get(base + "/api/logs"))
    chk("logs endpoint", "lines" in lg and "seq" in lg, list(lg))
    ev = J(requests.get(base + "/api/db/events"))
    chk("events logged", isinstance(ev, list), ev)
    rs = J(requests.get(base + "/api/db/runs"))
    chk("runs endpoint", isinstance(rs, list), rs)

    # dọn
    requests.delete(base + f"/api/accounts/{a1['id']}")
    requests.delete(base + f"/api/accounts/{a2['id']}")
finally:
    proc.terminate()
    try: proc.wait(timeout=10)
    except Exception: proc.kill()

print(f"\n=== {ok} OK / {fail} FAIL ===")
sys.exit(1 if fail else 0)
