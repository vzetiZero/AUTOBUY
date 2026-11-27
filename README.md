# AUTO BUY

AUTO BUY — app desktop tự động hoá mua hàng trên yodobashi.com.

- **Engine**: Python 3.10+ · FastAPI · Selenium 4 (Chrome thật, mỗi tài khoản một profile)
- **Giao diện**: Electron (Node.js 18+)

> **Quy tắc dự án:** mọi update và sửa chữa đều phải commit và push lên
> <https://github.com/vzetiZero/AUTOBUY.git>.

## Tính năng

| Tab | Chức năng |
|---|---|
| Tasks | Chạy mua theo tài khoản: URL sản phẩm, số lượng, giá tối đa, giờ mở bán JST, tự bấm 注文を確定する, dry-run, xoá giỏ |
| Nhật ký | Log realtime từng task/lần chạy, tìm & lọc theo mức, sao chép / lưu file |
| Monitor | Nghe kênh Discord (user token), lọc từ khoá, bắt link Yodobashi mới → tự tạo task |
| Account | Thêm/sửa/xoá tài khoản, bật/tắt, gán profile & proxy |
| Proxy | Proxy riêng từng tài khoản (http/socks), nhập danh sách hàng loạt hoặc tải file .txt/.csv/.json, test IP + độ trễ, **test riêng với yodobashi.com** (phát hiện proxy bị site chặn) |
| Tên profile | Hồ sơ tên in trên thẻ + CVV (mã hoá DPAPI) |
| Settings | Webhook Discord, timeout, chu kỳ monitor, chờ 3-D Secure, chạy ẩn Chrome |
| Hướng dẫn | Hướng dẫn sử dụng trong app |

## Cập nhật lên GitHub

Mọi thay đổi phải được đẩy lên <https://github.com/vzetiZero/AUTOBUY.git>.

```powershell
push.bat                       # hỏi mô tả thay đổi rồi commit + push
push.bat "sua loi proxy"       # commit + push với mô tả cho sẵn
```

## Cài đặt

```powershell
install.bat
```

`install.bat` sẽ: kiểm tra Python 3.10+ và Node.js 18+, tạo `.venv`, cài thư viện Python,
cài Electron, giải nén binary Electron nếu cần, và tạo thư mục `data/`.

## Chạy

```powershell
start.bat                          # giải phóng cổng, bật API rồi mở giao diện
.venv\Scripts\python.exe start.py --web   # chỉ backend (http://127.0.0.1:8790/docs)
```

Đổi cổng API: `set AB_API_PORT=8800` trước khi chạy `start.bat`.

## Cấu trúc

```
engine/
  api.py               lắp ráp FastAPI (không nghiệp vụ)
  container.py         composition root: Store + 7 service + Monitor
  errors.py            ServiceError mang HTTP status
  controllers/         HTTP router theo từng nhóm (accounts, proxies, tasks…)
  services/            nghiệp vụ: account, proxy, profile, settings, task, monitor, system
  yodobashi.py         luồng mua: login → giỏ → thanh toán → xác nhận
  browser.py           tạo Chrome riêng cho từng tài khoản + probe_site()
  proxy_relay.py       relay 127.0.0.1 để Chrome dùng proxy có user/pass
  discord_monitor.py   gateway Discord, lọc link
  ui_actions.py        trợ giúp Selenium (selector dự phòng, chờ, click)
  selectors.json       selector site — sửa khi Yodobashi đổi giao diện
  db.py                lớp SQLite (WAL, ghi nguyên tử, migration)
  store.py             kho dữ liệu accounts/proxies/profiles/settings/runs/events
  dpapi.py             mã hoá/che dữ liệu nhạy cảm
  hub.py               log buffer + task registry
tools/
  check_env.py         kiểm tra Python/Node
  free_port.py         giải phóng cổng TCP
  wait_api.py          chờ backend sẵn sàng
desktop/
  main.js              cửa sổ Electron, tự bật/tắt backend
  preload.js           cầu nối an toàn
ui/
  index.html           giao diện 8 tab
  styles.css           theme tối
  app.js               logic giao diện
server.py              chạy riêng backend
start.py               launcher (dùng bởi start.bat)
install.bat            cài đặt môi trường
start.bat              chạy ứng dụng
tests/                 kiểm thử hồi quy (tự bật backend riêng, DB tạm)
ROADMAP.md             bản đồ MVC: tab → endpoint → service → bảng
data/                  yodobashi.db, chrome_profiles/, shots/, logs/, backups/ (không commit)
```

Chi tiết kiến trúc, truy vết từng nút và checklist kiểm tra: **[ROADMAP.md](ROADMAP.md)**.

## Kiểm thử

```powershell
$env:PYTHONIOENCODING='utf-8'; .venv\Scripts\python.exe tests\run_all.py
```

107 check: hợp đồng API (validate, 400/404/409, DPAPI che dữ liệu, backup/restore, logs,
runs/events) và luồng MVP (task dry-run → lịch sử, hold, clear-cart, proxy 2 mức
`test` / `test-site`, chặn acc có proxy bị Yodobashi chặn, dọn proxy hỏng).
Mỗi file tự bật backend trên cổng riêng với DB tạm, không đụng `data/`.

## Bảo mật

- Dữ liệu lưu trong **SQLite** `data/yodobashi.db`; mật khẩu, số thẻ, CVV, token, webhook được mã hoá DPAPI (Windows) trước khi ghi.
- API không trả mật khẩu/CVV; UI chỉ thấy dạng đã che. Gửi lại giá trị `****` sẽ không ghi đè dữ liệu cũ.
- Sao lưu nóng: `POST /api/db/backup` → `data/backups/yodobashi-<thời-gian>.db`.
- Không commit thư mục `data/`.

## Lưu ý

- Selector nằm trong `engine/selectors.json` — site đổi giao diện thì sửa dữ liệu, không sửa code.
- Bản cá nhân: không cần license, không có bước xác minh.
- Tự động hoá mua hàng có thể vi phạm điều khoản của Yodobashi; tự chịu trách nhiệm khi dùng.
- Monitor Discord dùng user token (self-bot) vi phạm ToS Discord — nên dùng tài khoản phụ.
