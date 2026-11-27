# AUTO BUY — Roadmap triển khai MVC/MVP

Tài liệu này là **bản đồ truy vết** của app. Nguyên tắc duy nhất:

> Mỗi phần tử đang có trong giao diện gốc phải đi trọn một đường:
> **View (nút/ô) → Controller (endpoint) → Service (nghiệp vụ) → Model (bảng)**.
> Không thêm endpoint không có nút gọi nó, không thêm nút không có endpoint.

Nhờ vậy khi Yodobashi đổi giao diện, hoặc khi cần bỏ một tính năng, chỉ cần lần theo
đúng một hàng trong bảng dưới đây.

---

## 1. Kiến trúc

```
ui/index.html + app.js          View        — chỉ hiển thị, gọi HTTP
        │  fetch /api/*
        ▼
engine/api.py                   Router      — lắp ráp, không nghiệp vụ
engine/controllers/__init__.py  Controller  — validate HTTP, đổi ServiceError → status
        │  gọi hàm service
        ▼
engine/services/*.py            Service     — toàn bộ nghiệp vụ
        │  đọc/ghi qua store
        ▼
engine/store.py + engine/db.py  Model       — SQLite, DPAPI, không biết HTTP
```

Thành phần phụ (không phải tầng):

| File | Vai trò |
|---|---|
| `engine/container.py` | composition root — tạo Store, 7 service, LogBuffer, Monitor; `bootstrap()` |
| `engine/errors.py` | `ServiceError` mang sẵn HTTP status (400/404/409/422) |
| `engine/hub.py` | `LogBuffer`, `Task`, `TaskRegistry`, `RunOptions` (trạng thái trong RAM) |
| `engine/yodobashi.py` | luồng mua thật bằng Selenium |
| `engine/browser.py` | tạo Chrome theo tài khoản + `probe_site()` |
| `engine/proxy_relay.py` | relay 127.0.0.1 để Chrome dùng được proxy có user/pass |
| `engine/discord_monitor.py` | gateway Discord, bắt link |
| `engine/selectors.json` | selector site — dữ liệu, không phải code |

**Quy ước đặt tên:** `*_service.py` = nghiệp vụ; router trong `controllers/__init__.py`
chỉ có `try/except ServiceError → _http(exc)`.

---

## 2. Truy vết 8 tab → tầng

### Tab Tasks (`#panel-tasks`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#account-picker` (tick acc) | `GET /api/accounts` | `AccountService.list` | `accounts` |
| `#f-url`, `#f-qty`, `#f-maxprice`, `#f-maxtotal`, `#f-maxcart`, `#f-autoconfirm`, `#f-dryrun`, `#f-openat`, `#f-loginnow`, `#f-clearcart` | — (giữ trong `localStorage` `ab.taskform.v1`) | — | — |
| `#btn-start` | `POST /api/tasks/start` | `TaskService.start` → `RunOptions.apply_mode` | `runs` |
| `#btn-stopall` | `POST /api/tasks/stop-all` | `TaskService.stop_all` | `runs` |
| `#btn-pausetask` / `#btn-resumetask` | `POST /api/tasks/{id}/pause·resume` | `TaskService.pause/resume` | — |
| `#btn-precheck` | `POST /api/check-link` | `SystemService.check_link` | — |
| `#btn-clearcart` | `POST /api/tasks/clear-cart` | `TaskService.clear_carts` → `yodobashi.run_clear_cart` | `events` |
| `#btn-clearfinished` | `POST /api/tasks/clear` | `TaskService.clear` | — |
| `#task-table` | `GET /api/tasks` (poll 1s) | `TaskService.list` (ẩn `hold-*`, `cart-*`) | `registry` |
| `#hist-table` | `GET /api/tasks/history` | `TaskService.history` | `runs` |

### Tab Nhật ký (`#panel-log`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#log-tasklist`, `#log-rows` | `GET /api/logs?after=&task_id=` | `api.py` (đọc thẳng `LogBuffer`) | — |
| `#log-clear` | `DELETE /api/logs[?task_id=]` | `LogBuffer.clear` | — |
| `#log-search`, `#log-level`, `#log-follow` | — (lọc phía client) | — | — |
| `#log-copy`, `#log-save`, `#log-folder` | — (Blob / Electron IPC `yb:open-log-folder`) | — | — |

### Tab Monitor (`#panel-monitor`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#m-start` / `#m-stop` | `POST /api/monitor/start·stop` | `MonitorService.start/stop` | `kv` monitor |
| `#m-dry` | `POST /api/monitor/dry` (400 khi chưa chạy) | `MonitorService.set_dry` | — (runtime) |
| `#m-token`, `#m-autostart`, `#m-mode`, `#m-qty`, `#m-maxqty`, `#m-maxprice`, `#m-dedupe`, `#m-hold`, `#m-holdmax`, `#m-kw-*`, `#m-channels`, `#m-accounts`, `#m-sound` | `PUT /api/monitor` + `#m-save` | `MonitorService.update` | `kv` monitor |
| `#m-test` | `POST /api/monitor/discord/test` | `MonitorService.test_token` | — |
| `#m-fetchchannels` | `GET /api/monitor/discord/channels` | `MonitorService.discord_channels` | — |
| `#m-h3x-check` | `POST /api/check-link` | `SystemService.check_link` | — |
| `#m-holdstart` / `#m-holdstop` | `POST /api/tasks/hold/start·stop` | `TaskService.start_hold/stop_hold` | `registry` |
| `#m-held` | `GET /api/tasks/hold/list` | `TaskService.held` | `registry` |
| `#m-queue` | `GET /api/monitor/queue` | `MonitorService.queue` | `events` |
| `#m-queueclear` | `POST /api/monitor/queue/clear` | `MonitorService.clear_queue` | — |
| `#m-stat-*`, `#m-status`, `#m-dot` | `GET /api/monitor` (poll 2s) | `MonitorService.state` | — |
| `#m-clear` | `DELETE /api/logs?task_id=monitor` | `LogBuffer.clear` | — |

### Tab Account (`#panel-account`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#acc-table` | `GET /api/accounts` | `AccountService.list` (`has_password`, che mật khẩu) | `accounts` |
| `#acc-add` | `POST /api/accounts` | `AccountService.create` (trùng email → 409) | `accounts` |
| `#acc-edit` | `PUT /api/accounts/{id}` | `AccountService.update` (`***` không ghi đè) | `accounts` |
| `#acc-del` | `DELETE /api/accounts/{id}` | `AccountService.delete` (đang chạy → 409) | `accounts` |
| `#acc-toggle` | `POST /api/accounts/{id}/toggle` | `AccountService.toggle` | `accounts` |

### Tab Proxy (`#panel-proxy`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#proxy-table` | `GET /api/proxies` | `ProxyService.list` | `proxies` |
| `#px-test1` | `POST /api/proxies/{acc}/test` | `ProxyService.test` → `_probe` (api.ipify.org) | `proxies.test_*` |
| `#px-testall` | `POST /api/proxies/test-all` | `ProxyService.test_all` (song song) | `proxies.test_*` |
| **`#px-sitetest`** | **`POST /api/proxies/test-site`** | **`ProxyService.test_site_all` → `browser.probe_site`** | **`proxies.site_*`** |
| `#px-edit` | `PUT /api/proxies/{acc}` | `ProxyService.set` | `proxies` |
| `#px-del` | `PUT /api/proxies/{acc}` body rỗng | `ProxyService.remove` | `proxies` |
| `#px-bulk-text`, `#px-bulk-target`, `#px-bulk-mode`, `#px-bulk-clear` | — | — | — |
| `#px-bulk-apply` | `POST /api/proxies/bulk` | `ProxyService.bulk` (each/rotate/reuse) | `proxies`, `events` |
| `#px-bulk-test` | bulk + `test-all` | như trên | `proxies.test_*` |
| `#px-bulk-site` | bulk + `test-site` | như trên | `proxies.site_*` |
| **`#px-prune`** | **`POST /api/proxies/prune-blocked`** | **`ProxyService.prune_blocked`** (chỉ xoá `site_ok = 0`) | **`proxies`, `events`** |
| `#px-file`, `#px-file-input` | — (đọc `.txt/.csv/.json` phía client) | `parse_lines` / `_parse_json` | — |

### Tab Tên profile (`#panel-profile`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#profile-table` | `GET /api/profiles` | `ProfileService.list` | `profiles` |
| `#pf-add` | `POST /api/profiles` | `ProfileService.create` | `profiles` |
| `#pf-cvv` | `POST /api/profiles/{id}/reveal` | `ProfileService.reveal_cvv` | `profiles` |
| `#pf-del` | `DELETE /api/profiles/{id}` | `ProfileService.delete` (đang dùng → 409) | `profiles` |

### Tab Settings (`#panel-settings`)

| View | Endpoint | Service | Model |
|---|---|---|---|
| `#s-webhook`, `#s-autoconfirm`, `#s-headless`, `#s-timeout`, `#s-cycle`, `#s-lead`, `#s-3ds`, `#s-cardnext`, `#s-checkout` | `PUT /api/settings` + `#s-save` | `SettingsService.update` (kiểm tra khoảng) | `kv` settings |
| `#s-testhook` | `POST /api/settings/webhook-test` | `SettingsService.test_webhook` (bắt buộc https) | — |
| `#s-api`, `#s-version`, `#s-selenium`, `#s-dbtype`, `#s-count-*` | `GET /api/health` + `GET /api/db/stats` | `SystemService.health/stats` | `meta`, `runs` |
| `#s-backup` | `POST /api/db/backup` | `SystemService.backup` | file `.db` |
| `#s-backup-count` | `GET /api/db/backups` | `SystemService.backups` | — |
| `#s-openlogs` | `window.AB_OPEN_LOG` (Electron IPC) | — | — |
| `#s-cleanup` | `POST /api/system/cleanup` | `SystemService.cleanup` | `events`, `runs` |

### Tab Hướng dẫn (`#panel-guide`)

`#guide-body` do `ui/app.js` render từ hằng `GUIDE` — thuần View, không gọi API.

---

## 3. Vòng đời một lượt chạy (MVP path)

Đây là "xương sống" cần đúng trước mọi thứ khác:

1. `#btn-start` → `POST /api/tasks/start` (account_ids, product_url, options…).
2. `TaskService.start` lọc tài khoản hợp lệ, áp `RunOptions.apply_mode()` (Monitor mode →
   `dry_run`/`auto_confirm`), chặn acc đang chạy (`skip_running`) và acc có proxy đã test
   bị site chặn (`skip_blocked_proxy`; dry-run luôn được phép).
3. Tạo `Task` trong `TaskRegistry`, chạy thread → `yodobashi.run_purchase`.
4. `run_purchase`: `browser.build_driver` (proxy qua relay) → đăng nhập → kiểm tra
   giá/tồn → thêm giỏ → `_verify_cart_total` → `_advance_checkout` → xác nhận.
5. Mỗi bước gọi `log()` → `LogBuffer` (UI đọc `/api/logs`) và cập nhật `task.step`.
6. Kết thúc: `store.save_run` (bảng `runs`), `store.log_event("run.finish")`, webhook nếu bật.
7. UI thấy qua `GET /api/tasks` (đang chạy) và `GET /api/tasks/history` (đã xong).

Trạng thái ghi vào `runs`: `done` · `stopped` · `error`, kèm `step`:
`ordered` · `dry_run` · `out_of_stock` · `price_skip` · `awaiting_confirm` ·
`add_failed` · `checkout_failed` · `confirm_failed` · `unverified`.

---

## 4. Đã chốt (đừng làm lại)

- SQLite `data/yodobashi.db`, WAL, backup nóng, **schema v4**.
- Bí mật (mật khẩu, số thẻ, CVV, token, webhook) qua **DPAPI**; API chỉ trả dạng che;
  gửi lại `***` **không** ghi đè.
- Selector nằm trong `engine/selectors.json`.
- FastAPI `127.0.0.1:8790`, Electron tự bật/tắt backend.
- Proxy: `host:port:user:pass`, `user:pass@host:port`, URL, CSV, JSON, nhãn `label|proxy`.
- **Chrome 137+ chặn `--load-extension`** ⇒ proxy có user/pass đi qua `engine/proxy_relay.py`
  (relay nội bộ thêm `Proxy-Authorization`). Không dùng extension nữa.
- **`requests(auth=...)` không phải auth proxy** ⇒ phải nhúng `user:pass` vào URL proxy
  (`build_requests_proxies`).
- **Test proxy 2 mức**: `test` (proxy sống?) ≠ `test-site` (mở được yodobashi.com?).
- **`test-site` là nguồn quyết định**: `site_ok = false` ⇒ `TaskService` bỏ qua acc đó khi
  chạy thật; `site_ok IS NULL` (chưa test) chỉ cảnh báo, không chặn.

---

## 5. Việc còn lại (theo thứ tự)

| # | Việc | Ghi chú |
|---|---|---|
| 1 | Kiểm thử thật một lượt mua (dry-run → thật) với proxy đã pass `site_ok` | cần tài khoản thật |
| 2 | (tuỳ chọn) chỉ gán proxy đã pass khi hàng loạt | hiện `bulk` gán đúng thứ tự dòng; `#px-prune` xoá cái đã chứng minh bị chặn |
| 3 | Commit + push bằng `push.bat` | bắt buộc theo quy tắc dự án |

Đã xong ở lượt này (trước đây là việc #1–#3):

- **Chặn trước khi chạy**: `TaskService.start` bỏ qua tài khoản có proxy `site_ok = false`
  (409 kèm tên tài khoản + mã lỗi) — không còn đốt thời gian mở Chrome cho proxy chắc chắn hỏng.
  Dry-run vẫn được phép; tắt bằng `skip_blocked_proxy: false`.
- **Cảnh báo mềm**: proxy chưa từng test site → trả `warnings[]`, UI hiện toast vàng, task vẫn chạy.
- **Dọn proxy bị chặn**: `#px-prune` → `POST /api/proxies/prune-blocked`, chỉ xoá `site_ok = 0`,
  giữ nguyên proxy chưa test.
- **Bulk báo thiếu**: `missing`/`missing_ids` thay vì im lặng bỏ qua các acc không có proxy.

---

## 6. Cách kiểm tra sau mỗi thay đổi

```powershell
# 1. cú pháp
node --check ui\app.js
.venv\Scripts\python.exe -c "import ast,pathlib;[ast.parse(p.read_text(encoding='utf-8')) for p in pathlib.Path('engine').rglob('*.py')]"

# 2. kiểm thử hồi quy (107 check, tự bật backend riêng + DB tạm)
$env:PYTHONIOENCODING='utf-8'; .venv\Scripts\python.exe tests\run_all.py

# 3. backend sống (thủ công)
.venv\Scripts\python.exe tools\free_port.py 8790
.venv\Scripts\python.exe server.py --port 8790 --no-kill-port
.venv\Scripts\python.exe tools\wait_api.py 8790 40

# 4. giao diện: mở ui/index.html, kiểm tra Console không lỗi, đủ 8 tab
```

Checklist thủ công mỗi lần sửa UI:

- [ ] 8 tab bấm được, không lỗi Console.
- [ ] Mọi `id` trong `index.html` có handler trong `app.js`.
- [ ] Thêm/sửa/xoá tài khoản → bảng Account và picker Tasks cùng cập nhật.
- [ ] Proxy: dán danh sách → đếm đúng → gán → `Test kết nối` → `Test Yodobashi` ra khác nhau.
- [ ] Acc có proxy bị chặn → `Bắt đầu` phải báo 409 tên tài khoản, không tạo task; bật Dry-run thì chạy được.
- [ ] `Dọn proxy bị chặn` chỉ xoá dòng đỏ, giữ dòng "Chưa test".
- [ ] Task dry-run: start → stop → có dòng trong Lịch sử chạy với `step`.
- [ ] Settings: lưu, tải lại app vẫn giữ; `#s-count-*` khớp `/api/db/stats`.

---

## 7. Bất biến (invariants)

Những điều **luôn đúng**, nếu vi phạm là bug kiến trúc:

1. Không controller nào chứa nghiệp vụ; không service nào `import fastapi`.
2. Không endpoint nào không được UI gọi (trừ `/api/health`, `/api/db/*` cho vận hành).
3. Không secret nào rời khỏi `store` ở dạng rõ — trừ `*_secret()` nội bộ service.
4. Một tài khoản = một profile Chrome = một cửa sổ; `active_for(acc)` chặn chạy trùng.
5. Task `hold-*` và `cart-*` không xuất hiện trong bảng task mua.
6. Mọi thay đổi schema phải thêm vào `MIGRATIONS` trong `engine/db.py` và tăng `SCHEMA_VERSION`.
7. `site_ok = false` là **bằng chứng** proxy hỏng với site ⇒ không bao giờ chạy thật qua nó.
   `site_ok IS NULL` chỉ là "chưa biết" ⇒ cảnh báo, không chặn.
