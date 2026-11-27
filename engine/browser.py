"""Khởi tạo Chrome cho từng tài khoản (Selenium 4 + Chrome thật).

Mỗi tài khoản có user-data-dir riêng nên cookie/đăng nhập được giữ lại giữa
các lần chạy.

Proxy: Chrome không nhận `user:pass` trong `--proxy-server`, và từ Chrome 137
cờ `--load-extension` cũng bị chặn nên extension cấp credential không còn tác
dụng. Vì vậy proxy HTTP có xác thực được đẩy qua một relay nội bộ
(`engine.proxy_relay`) — Chrome chỉ cần trỏ vào 127.0.0.1, relay tự thêm
header `Proxy-Authorization`.
"""
from __future__ import annotations

import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait

from .proxy_relay import ProxyRelay

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("AB_DATA_DIR", ROOT / "data"))
PROFILE_ROOT = DATA_DIR / "chrome_profiles"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)


def profile_dir(account_id: str) -> Path:
    d = PROFILE_ROOT / account_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_driver(
    account_id: str,
    proxy: dict[str, Any] | None = None,
    headless: bool = False,
    log=print,
) -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--user-agent=" + USER_AGENT)
    opts.add_argument(f"--user-data-dir={profile_dir(account_id)}")
    opts.add_argument("--profile-directory=Default")
    opts.add_argument("--no-first-run")
    opts.add_argument("--no-default-browser-check")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1280,900")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)

    if headless:
        opts.add_argument("--headless=new")
        opts.add_argument("--disable-gpu")

    relay: ProxyRelay | None = None
    if proxy and proxy.get("host"):
        kind = str(proxy.get("kind", "http") or "http")
        if kind.startswith("socks"):
            # Chrome không hỗ trợ SOCKS có mật khẩu; dùng trực tiếp nếu không auth.
            opts.add_argument(f"--proxy-server=socks5://{proxy['host']}:{proxy['port']}")
            log(f"[PROXY] SOCKS5 {proxy['host']}:{proxy['port']}")
        elif proxy.get("username"):
            relay = ProxyRelay(proxy)
            port = relay.start()
            opts.add_argument(f"--proxy-server=http://127.0.0.1:{port}")
            opts.add_argument("--proxy-bypass-list=<-loopback>")
            log(f"[PROXY] {proxy.get('label') or proxy['host']} qua relay 127.0.0.1:{port}")
        else:
            opts.add_argument(f"--proxy-server=http://{proxy['host']}:{proxy['port']}")
            log(f"[PROXY] {proxy['host']}:{proxy['port']}")

    try:
        service = Service()
        driver = webdriver.Chrome(options=opts, service=service)
    except Exception:
        log("Không khởi động được Chrome; thử dùng Selenium Manager mặc định.")
        driver = webdriver.Chrome(options=opts)

    if relay is not None:
        _attach_relay(driver, relay)

    driver.set_page_load_timeout(45)
    driver.implicitly_wait(0)
    _patch_webdriver_flag(driver)
    return driver


def _attach_relay(driver: webdriver.Chrome, relay: ProxyRelay) -> None:
    """Gắn relay vào driver để `quit()` tự dọn cổng (không rò thread/socket)."""
    original_quit = driver.quit

    def quit_with_relay(*args: Any, **kwargs: Any) -> Any:
        try:
            return original_quit(*args, **kwargs)
        finally:
            relay.stop()

    driver.relay = relay  # type: ignore[attr-defined]
    driver.quit = quit_with_relay  # type: ignore[method-assign]


def _patch_webdriver_flag(driver: webdriver.Chrome) -> None:
    try:
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = window.chrome || {runtime: {}};
"""
            },
        )
    except Exception:
        pass


def wait_for(driver: webdriver.Chrome, timeout: float = 15) -> WebDriverWait:
    return WebDriverWait(driver, timeout)


def save_shot(driver: webdriver.Chrome, name: str) -> str:
    shots = DATA_DIR / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    path = shots / f"{int(time.time())}_{uuid.uuid4().hex[:6]}_{name}.png"
    try:
        driver.save_screenshot(str(path))
    except Exception:
        return ""
    return str(path)


BLOCK_MARKERS = ("access denied", "forbidden", "not acceptable", "too many requests")


def probe_site(proxy: dict[str, Any] | None, url: str, headless: bool = True, timeout: float = 45) -> dict[str, Any]:
    """Mở `url` bằng Chrome thật (qua proxy nếu có) để biết proxy dùng được không.

    Không dùng `requests` cho việc này: yodobashi.com chặn theo dấu vết TLS/header
    nên request thường bị 403 dù Chrome thật vẫn mở được bình thường.
    """
    started = time.time()
    driver = None
    probe_id = f"probe-{uuid.uuid4().hex[:8]}"
    try:
        driver = build_driver(probe_id, proxy=proxy, headless=headless, log=lambda _m: None)
        driver.set_page_load_timeout(timeout)
        try:
            driver.get(url)
        except Exception:
            # Hết thời gian tải vẫn có thể đã có nội dung — đọc những gì đang có
            pass
        time.sleep(1.2)
        title = (driver.title or "").strip()
        try:
            body = (driver.find_element("tag name", "body").text or "")[:1200]
        except Exception:
            body = ""
        low = f"{title}\n{body}".lower()
        blocked = any(m in low for m in BLOCK_MARKERS)
        ms = int((time.time() - started) * 1000)
        if "about:blank" in (driver.current_url or "") or not title:
            return {"ok": False, "status": 0, "ms": ms, "title": title, "error": "Không tải được trang"}
        if blocked:
            return {"ok": False, "status": 403, "ms": ms, "title": title[:80], "error": "Site chặn proxy (Access Denied/bot)"}
        return {"ok": True, "status": 200, "ms": ms, "title": title[:80]}
    except Exception as exc:  # noqa: BLE001
        ms = int((time.time() - started) * 1000)
        return {"ok": False, "status": 0, "ms": ms, "error": f"Chrome lỗi: {str(exc).splitlines()[0][:100]}"}
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        # profile tạm của lần dò — dọn để không phình data/chrome_profiles
        try:
            shutil.rmtree(PROFILE_ROOT / probe_id, ignore_errors=True)
        except Exception:
            pass
