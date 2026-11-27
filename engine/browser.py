"""Khởi tạo Chrome cho từng tài khoản (Selenium 4 + Chrome thật).

Mỗi tài khoản có user-data-dir riêng nên cookie/đăng nhập được giữ lại giữa
các lần chạy. Proxy có xác thực được nạp bằng extension tạm vì Chrome không
nhận user:pass trong `--proxy-server`.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("AB_DATA_DIR", ROOT / "data"))
PROFILE_ROOT = DATA_DIR / "chrome_profiles"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"
)


def _proxy_extension(proxy: dict[str, Any]) -> str | None:
    """Sinh extension giải quyết proxy-auth (chỉ khi proxy có user/pass)."""
    if not proxy or not proxy.get("username"):
        return None
    if str(proxy.get("kind", "http")).startswith("socks"):
        # Chrome không hỗ trợ SOCKS có mật khẩu.
        return None

    ext_dir = Path(tempfile.mkdtemp(prefix="ybproxy_"))
    host = proxy.get("host", "")
    port = proxy.get("port", "")
    user = json.dumps(proxy.get("username", ""))
    pwd = json.dumps(proxy.get("password", ""))

    (ext_dir / "manifest.json").write_text(
        json.dumps(
            {
                "name": "yb-proxy-auth",
                "version": "1.0",
                "manifest_version": 2,
                "permissions": [
                    "proxy",
                    "tabs",
                    "unlimitedStorage",
                    "storage",
                    "<all_urls>",
                    "webRequest",
                    "webRequestBlocking",
                ],
                "background": {"scripts": ["background.js"]},
                "minimum_chrome_version": "22.0.0",
            }
        ),
        encoding="utf-8",
    )
    (ext_dir / "background.js").write_text(
        f"""
var config = {{
  mode: "fixed_servers",
  rules: {{
    singleProxy: {{ scheme: "http", host: {json.dumps(host)}, port: parseInt({json.dumps(str(port))}) }},
    bypassList: ["localhost"]
  }}
}};
chrome.proxy.settings.set({{value: config, scope: "regular"}}, function() {{}});
chrome.webRequest.onAuthRequired.addListener(
  function(details, callback) {{
    callback({{authCredentials: {{username: {user}, password: {pwd}}}}});
  }},
  {{urls: ["<all_urls>"]}},
  ["blocking"]
);
""",
        encoding="utf-8",
    )
    return str(ext_dir)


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

    if proxy and proxy.get("host"):
        ext = _proxy_extension(proxy)
        if ext:
            opts.add_argument(f"--load-extension={ext}")
        elif str(proxy.get("kind", "http")).startswith("socks"):
            opts.add_argument(f"--proxy-server=socks5://{proxy['host']}:{proxy['port']}")
        else:
            opts.add_argument(f"--proxy-server=http://{proxy['host']}:{proxy['port']}")

    try:
        service = Service()
        driver = webdriver.Chrome(options=opts, service=service)
    except Exception:
        log("Không khởi động được Chrome; thử dùng Selenium Manager mặc định.")
        driver = webdriver.Chrome(options=opts)

    driver.set_page_load_timeout(45)
    driver.implicitly_wait(0)
    _patch_webdriver_flag(driver)
    return driver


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


def cleanup_proxy_ext(ext_path: str | None) -> None:
    if not ext_path:
        return
    try:
        shutil.rmtree(ext_path, ignore_errors=True)
    except Exception:
        pass
