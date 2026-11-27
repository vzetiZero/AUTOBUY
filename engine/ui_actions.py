"""Chọn phần tử theo danh sách selector dự phòng (site đổi giao diện thì chỉ sửa JSON)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

ROOT = Path(__file__).resolve().parent.parent
SELECTORS_FILE = Path(os.environ.get("AB_SELECTORS", ROOT / "engine" / "selectors.json"))


def load_selectors() -> dict[str, Any]:
    return json.loads(SELECTORS_FILE.read_text(encoding="utf-8"))


def save_selectors(data: dict[str, Any]) -> None:
    SELECTORS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_selector(sel: str) -> tuple[str, str]:
    """Hỗ trợ cú pháp `css=`, `xpath=`, `text=` và `:has-text("…")`."""
    sel = sel.strip()
    if sel.startswith("xpath="):
        return "xpath", sel[len("xpath="):]
    if sel.startswith("css="):
        return "css", sel[len("css="):]
    if sel.startswith("text="):
        text = sel[len("text="):]
        return "xpath", f"//*[contains(normalize-space(.), {json.dumps(text, ensure_ascii=False)})]"

    # `a:has-text('…')` → XPath tương đương
    if ":has-text(" in sel:
        head, rest = sel.split(":has-text(", 1)
        raw = rest.rsplit(")", 1)[0].strip()
        quote = raw[0] if raw[:1] in "\"'" else ""
        text = raw.strip("\"'")
        tag = head.strip() or "*"
        return "xpath", (
            f"//{tag}[contains(normalize-space(.), {json.dumps(text, ensure_ascii=False)})]"
        )
    return "css", sel


def find_all(driver: WebDriver, selectors: Iterable[str], timeout: float = 0.0) -> list[WebElement]:
    """Trả về phần tử của selector ĐẦU TIÊN khớp, ưu tiên phần tử đang hiện."""
    deadline = time.time() + timeout
    while True:
        for sel in selectors:
            try:
                by, value = _normalize_selector(sel)
                elems = driver.find_elements(by, value)
                visible = [e for e in elems if _is_visible(e)]
                if visible:
                    return visible
                if elems and timeout <= 0:
                    return elems
            except (WebDriverException, StaleElementReferenceException):
                continue
        if time.time() >= deadline:
            return []
        time.sleep(0.25)


def find(driver: WebDriver, selectors: Iterable[str], timeout: float = 10.0) -> WebElement | None:
    elems = find_all(driver, selectors, timeout=timeout)
    return elems[0] if elems else None


def _is_visible(el: WebElement) -> bool:
    try:
        return el.is_displayed() and el.size.get("height", 0) > 0
    except Exception:
        return False


def click(driver: WebDriver, selectors: Iterable[str], timeout: float = 10.0) -> bool:
    el = find(driver, selectors, timeout=timeout)
    if el is None:
        return False
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        time.sleep(0.15)
        try:
            el.click()
        except WebDriverException:
            driver.execute_script("arguments[0].click();", el)
        return True
    except Exception:
        return False


def type_text(driver: WebDriver, selectors: Iterable[str], text: str, timeout: float = 10.0) -> bool:
    el = find(driver, selectors, timeout=timeout)
    if el is None:
        return False
    try:
        el.clear()
        el.send_keys(text)
        return True
    except Exception:
        return False


def page_text(driver: WebDriver) -> str:
    try:
        return driver.find_element("tag name", "body").text or ""
    except Exception:
        return ""


def wait_any_text(driver: WebDriver, needles: Iterable[str], timeout: float = 20.0) -> str | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        text = page_text(driver)
        for n in needles:
            if n and n in text:
                return n
        time.sleep(0.3)
    return None


def is_blocked(driver: WebDriver, blocked: Iterable[str]) -> bool:
    text = page_text(driver)
    return any(b in text for b in blocked)


def parse_price(raw: str) -> int:
    digits = "".join(ch for ch in raw if ch.isdigit())
    return int(digits) if digits else 0
