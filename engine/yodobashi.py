"""Một lượt chạy mua hàng cho MỘT tài khoản (Selenium + Chrome thật)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from selenium.webdriver.remote.webdriver import WebDriver

from . import browser, ui_actions as ui
from .hub import RunOptions
from .store import Store

JST = timezone(timedelta(hours=9))
Log = Callable[[str, str], None]  # (level, text)
Check = Callable[[], bool]  # True nếu đã bị yêu cầu dừng


class Stopped(Exception):
    pass


class PurchaseRunner:
    def __init__(
        self,
        store: Store,
        account_id: str,
        options: RunOptions,
        log: Log,
        should_stop: Check,
        should_pause: Callable[[], None] | None = None,
    ) -> None:
        self.store = store
        self.account_id = account_id
        self.opts = options
        self.log = log
        self.should_stop = should_stop
        self.should_pause = should_pause
        self.driver: WebDriver | None = None
        self.selectors = ui.load_selectors()
        self.account = store.account_secret(account_id)
        self.proxy = store.proxy_secret(account_id)
        self.settings = store.settings_raw()
        self.result: dict[str, Any] = {"status": "pending", "order_no": "", "note": ""}

    # ---------- tiện ích ----------
    def _check_stop(self) -> None:
        if self.should_stop():
            raise Stopped("Đã dừng theo yêu cầu")

    def _jst_now(self) -> datetime:
        return datetime.now(JST)

    def parse_open_at(self) -> datetime | None:
        raw = self.opts.open_at_jst
        if not raw:
            return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
            try:
                return datetime.strptime(raw, fmt).replace(tzinfo=JST)
            except ValueError:
                continue
        self.log("warn", f"Giờ mở bán không đọc được: {raw!r} — bỏ qua hẹn giờ.")
        return None

    def sleep_until(self, target: datetime) -> None:
        while True:
            self._check_stop()
            remaining = (target - self._jst_now()).total_seconds()
            if remaining <= 0:
                return
            if remaining > 60:
                self.log("info", f"[WAIT] còn {int(remaining)}s tới mốc {target:%Y-%m-%d %H:%M:%S} JST")
                time.sleep(min(30, max(1, remaining - 30)))
            elif remaining > 5:
                time.sleep(min(5, remaining - 3))
            else:
                time.sleep(0.35)

    # ---------- luồng ----------
    def run(self) -> dict[str, Any]:
        try:
            self._run()
        except Stopped:
            self.result["status"] = "stopped"
            self.log("warn", "Đã dừng tài khoản này.")
        except Exception as exc:  # noqa: BLE001
            self.result["status"] = "error"
            self.result["note"] = str(exc)
            self.log("error", f"Lỗi: {exc}")
            if self.driver:
                shot = browser.save_shot(self.driver, "error")
                if shot:
                    self.log("info", f"Ảnh lỗi: {shot}")
        finally:
            if self.driver:
                try:
                    self.driver.quit()
                except Exception:
                    pass
                self.driver = None
        return self.result

    def _run(self) -> None:
        if not self.account.get("email"):
            raise RuntimeError("Tài khoản chưa có email.")
        if not self.opts.product_url:
            raise RuntimeError("Chưa nhập URL sản phẩm.")

        open_at = self.parse_open_at()
        login_lead = float(self.settings.get("login_before_min") or 4) * 60

        if open_at and self._jst_now() < open_at - timedelta(seconds=login_lead):
            target = open_at - timedelta(seconds=login_lead)
            self.log("info", f"Hẹn đăng nhập lúc {target:%H:%M:%S} JST (trước giờ mở bán {login_lead/60:.0f} phút).")
            if not self.opts.login_now:
                self.sleep_until(target)

        self.log("info", "Khởi động Chrome...")
        self.driver = browser.build_driver(
            self.account_id,
            proxy=self.proxy,
            headless=bool(self.settings.get("headless")),
            log=lambda m: self.log("info", m),
        )
        self._proxy_ext = None

        if self.opts.clear_cart:
            self._clear_cart()

        self._login()
        if open_at and self._jst_now() < open_at:
            self.log("info", f"Đã đăng nhập. Chờ tới giờ mở bán {open_at:%H:%M:%S} JST.")
            self.sleep_until(open_at)

        self._buy()

    def _domain_guard(self) -> None:
        assert self.driver
        if ui.is_blocked(self.driver, self.selectors.get("blocked", [])):
            raise RuntimeError("IP bị chặn (アクセスが制限されています) — đổi proxy rồi chạy lại.")

    def _goto(self, url: str, label: str = "") -> None:
        assert self.driver
        self._check_stop()
        self.log("info", f"Mở {label or url}")
        self.driver.get(url)
        time.sleep(0.8)
        self._domain_guard()

    def _clear_cart(self) -> None:
        assert self.driver
        cart_url = self.selectors["cart_url"]
        self.log("info", "Xoá giỏ trước khi mua...")
        self._goto(cart_url, "trang giỏ")
        removed = 0
        for _ in range(30):
            self._check_stop()
            rows = ui.find_all(self.driver, self.selectors["cart"]["remove"], timeout=1.0)
            if not rows:
                break
            try:
                rows[0].click()
            except Exception:
                try:
                    self.driver.execute_script("arguments[0].click();", rows[0])
                except Exception:
                    break
            removed += 1
            time.sleep(0.6)
        self.log("info", f"[CLEAR-CART] đã dọn {removed} dòng.")

    def _is_logged_in(self) -> bool:
        assert self.driver
        # Truy cập trang member rồi kiểm tra marker
        try:
            self.driver.get("https://www.yodobashi.com/ec/member/index.html")
            time.sleep(0.7)
        except Exception:
            return False
        if "login" in (self.driver.current_url or "").lower():
            return False
        return ui.find(self.driver, self.selectors["login"]["logged_in_markers"], timeout=1.0) is not None

    def _login(self) -> None:
        assert self.driver
        self.log("info", "Kiểm tra đăng nhập...")
        if self._is_logged_in():
            self.log("ok", "Đã đăng nhập sẵn (cookie còn hạn).")
            return
        self._goto(self.selectors["login_url"], "trang đăng nhập")
        if not ui.type_text(self.driver, self.selectors["login"]["email"], self.account["email"]):
            raise RuntimeError("Không thấy ô email đăng nhập.")
        if not ui.type_text(self.driver, self.selectors["login"]["password"], self.account.get("password", "")):
            raise RuntimeError("Không thấy ô mật khẩu.")
        if not ui.click(self.driver, self.selectors["login"]["submit"]):
            raise RuntimeError("Không bấm được nút đăng nhập.")
        self.log("info", "Đã gửi thông tin đăng nhập, chờ kết quả...")
        deadline = time.time() + 30
        while time.time() < deadline:
            self._check_stop()
            time.sleep(0.7)
            if self._is_logged_in():
                self.log("ok", "Đăng nhập thành công.")
                return
            err = ui.find(self.driver, self.selectors["login"]["error"], timeout=0.3)
            if err is not None:
                raise RuntimeError(f"Đăng nhập thất bại: {err.text.strip()[:200]}")
        raise RuntimeError("Đăng nhập quá thời gian chờ (30s).")

    def _read_price(self) -> int:
        assert self.driver
        el = ui.find(self.driver, self.selectors["product"]["price"], timeout=2.0)
        return ui.parse_price(el.text) if el is not None else 0

    def _buy(self) -> None:
        assert self.driver
        self._goto(self.opts.product_url, "trang sản phẩm")

        if ui.find(self.driver, self.selectors["product"]["out_of_stock"], timeout=0.5) is not None:
            self.result["status"] = "out_of_stock"
            self.log("warn", "Hết hàng — dừng.")
            return

        price = self._read_price()
        title = ""
        el = ui.find(self.driver, self.selectors["product"]["title"], timeout=0.5)
        if el is not None:
            title = el.text.strip()[:120]
        self.result["price"] = price
        self.result["title"] = title
        self.log("info", f"Sản phẩm: {title or '(không đọc được tên)'} — giá {price:,} ¥")

        limit = self.opts.max_price or 0
        if limit and price and price > limit:
            self.result["status"] = "price_skip"
            self.log("warn", f"Giá {price:,} ¥ vượt mức {limit:,} ¥ — bỏ qua.")
            return

        # chọn số lượng nếu là select
        if not self.opts.max_to_cart:
            qty_selects = ui.find_all(self.driver, self.selectors["product"]["quantity"], timeout=1.0)
            if qty_selects:
                from selenium.webdriver.support.ui import Select

                try:
                    Select(qty_selects[0]).select_by_visible_text(str(self.opts.quantity))
                except Exception:
                    try:
                        Select(qty_selects[0]).select_by_index(min(self.opts.quantity - 1, len(Select(qty_selects[0]).options) - 1))
                    except Exception:
                        self.log("warn", f"Không chọn được số lượng {self.opts.quantity}.")

        self.log("info", "Bấm カートに入れる...")
        if not ui.click(self.driver, self.selectors["product"]["add_to_cart"], timeout=12.0):
            self.result["status"] = "add_failed"
            self.log("error", "Không bấm được nút thêm vào giỏ (kiểm tra selector trong selectors.json).")
            return
        time.sleep(1.2)
        self.log("ok", "Đã thêm vào giỏ.")

        if self.opts.dry_run:
            self.result["status"] = "dry_run"
            self.log("ok", "Dry-run: đã thêm giỏ, không thanh toán.")
            return

        self._goto(self.selectors["cart_url"], "trang giỏ")
        self._verify_cart_total()

        # Điểm dừng an toàn: người dùng có thể bấm Tạm dừng trước khi đặt hàng
        if self.should_pause:
            self.should_pause()
        self._check_stop()

        self.log("info", "Tiến hành 購入手続きへ...")
        if not ui.click(self.driver, self.selectors["cart"]["proceed"], timeout=12.0):
            self.result["status"] = "checkout_failed"
            self.log("error", "Không vào được trang thanh toán.")
            return

        self._fill_card()
        self._advance_checkout()

    def _verify_cart_total(self) -> None:
        """Đọc tổng tiền trong giỏ và so với giới hạn `max_total`."""
        assert self.driver
        if not self.opts.max_total:
            return
        el = ui.find(self.driver, self.selectors["cart"].get("total", []), timeout=2.0)
        if el is None:
            self.log("warn", "Không đọc được tổng tiền trong giỏ — bỏ qua kiểm tra max_total.")
            return
        total = ui.parse_price(el.text)
        self.result["cart_total"] = total
        if total > self.opts.max_total:
            self.result["status"] = "price_skip"
            self.log("warn", f"Tổng giỏ {total:,} ¥ vượt mức {self.opts.max_total:,} ¥ — không thanh toán.")
            raise Stopped("Tổng tiền vượt giới hạn")
        self.log("info", f"Tổng giỏ: {total:,} ¥ (giới hạn {self.opts.max_total:,} ¥).")

    def _fill_card(self) -> None:
        assert self.driver
        profile = None
        if self.account.get("profile"):
            profile = self.store.profile_by_name(self.account["profile"])
        if not profile:
            self.log("warn", "Tài khoản chưa gắn tên profile/thẻ — bỏ qua điền CVV.")
            return
        if ui.type_text(self.driver, self.selectors["checkout"]["cvv"], profile.get("cvv", ""), timeout=5.0):
            self.log("ok", "Đã điền CVV từ profile (không in ra log).")
        else:
            self.log("warn", "Không thấy ô CVV trên trang thanh toán.")

    def _advance_checkout(self) -> None:
        assert self.driver
        wait_next = float(self.settings.get("wait_card_next") or 45)
        wait_3ds = float(self.settings.get("wait_3ds") or 180)
        wait_done = float(self.settings.get("wait_checkout") or 45)

        for step in range(3):
            self._check_stop()
            if self._is_done():
                break
            if ui.click(self.driver, self.selectors["checkout"]["next"], timeout=6.0):
                self.log("info", f"Bấm 次へ進む (bước {step + 1}).")
                time.sleep(1.2)
            if self._has_3ds():
                self.log("warn", f"3-D Secure xuất hiện — nhập OTP trong cửa sổ Chrome (chờ tối đa {wait_3ds:.0f}s).")
                if ui.wait_any_text(self.driver, self.selectors["checkout"]["done"], timeout=wait_3ds):
                    break
            if self._is_done():
                break
            time.sleep(min(2.0, max(0.5, wait_next / 20)))

        if self.opts.dry_run:
            self.result["status"] = "dry_run"
            return

        if not self.opts.auto_confirm:
            self.result["status"] = "awaiting_confirm"
            self.log("warn", "Đã tới bước xác nhận. Chưa bấm 注文を確定する (tự bấm đang TẮT).")
            self.log("info", f"Chờ bạn tự xác nhận trong Chrome (tối đa {wait_done:.0f}s)...")
            if ui.wait_any_text(self.driver, self.selectors["checkout"]["done"], timeout=wait_done):
                self.result["status"] = "ordered"
                self.result["order_no"] = self._order_number()
                self.log("ok", f"Đã xác nhận thủ công. Mã đơn: {self.result['order_no'] or '(không đọc được)'}")
            else:
                self.log("warn", "Chưa thấy xác nhận — kiểm tra cửa sổ Chrome.")
            return

        self.log("info", "Bấm 注文を確定する...")
        if not ui.click(self.driver, self.selectors["checkout"]["confirm"], timeout=15.0):
            self.result["status"] = "confirm_failed"
            self.log("error", "Không bấm được nút xác nhận đơn (kiểm tra selector checkout.confirm).")
            return

        found = ui.wait_any_text(self.driver, self.selectors["checkout"]["done"], timeout=wait_done)
        if found:
            self.result["status"] = "ordered"
            self.result["order_no"] = self._order_number()
            self.log("ok", f"Đặt hàng thành công. Mã đơn: {self.result['order_no'] or '(không đọc được)'}")
            shot = browser.save_shot(self.driver, f"ordered-{self.result['order_no'] or 'order'}")
            if shot:
                self.log("info", f"Ảnh xác nhận: {shot}")
        else:
            self.result["status"] = "unverified"
            self.log("warn", "Đã bấm xác nhận nhưng chưa thấy thông báo hoàn tất.")

    def _is_done(self) -> bool:
        assert self.driver
        if "order/complete" in (self.driver.current_url or ""):
            return True
        return ui.find(self.driver, self.selectors["checkout"]["done"], timeout=0.5) is not None

    def _has_3ds(self) -> bool:
        assert self.driver
        return ui.find(self.driver, self.selectors["checkout"]["3ds_frame"], timeout=0.3) is not None

    def _order_number(self) -> str:
        import re

        text = ui.page_text(self.driver) if self.driver else ""
        m = re.search(r"(?:注文番号|ご注文番号)\s*[:：]?\s*([A-Za-z0-9\-]+)", text)
        return m.group(1) if m else ""


def run_clear_cart(store: Store, account_id: str, log: Log, stop: Check) -> dict[str, Any]:
    """Mở Chrome, đăng nhập và dọn sạch giỏ (dùng cho nút "Xoá giỏ")."""
    acc = store.account_secret(account_id)
    proxy = store.proxy_secret(account_id)
    settings = store.settings_raw()
    runner = PurchaseRunner.__new__(PurchaseRunner)
    runner.store, runner.account_id, runner.account = store, account_id, acc
    runner.proxy, runner.settings = proxy, settings
    runner.selectors = ui.load_selectors()
    runner.log = log
    runner.should_stop = stop
    runner.result = {"status": "pending", "order_no": "", "note": ""}
    log("info", f"[CLEAR-CART] Mở Chrome cho {acc.get('email', '')}.")
    driver = browser.build_driver(
        account_id, proxy=proxy, headless=bool(settings.get("headless")), log=lambda m: log("info", m)
    )
    try:
        runner.driver = driver
        if not runner._is_logged_in():
            runner._login()
        runner._clear_cart()
        runner.result["status"] = "cart_cleared"
        return runner.result
    finally:
        runner.driver = None
        try:
            driver.quit()
        except Exception:
            pass


def run_keepalive(store: Store, account_id: str, log: Log, stop: Check) -> None:
    """Giữ đăng nhập: mở Chrome, đăng nhập, refresh định kỳ tới khi dừng."""
    acc = store.account_secret(account_id)
    proxy = store.proxy_secret(account_id)
    settings = store.settings_raw()
    runner = PurchaseRunner.__new__(PurchaseRunner)
    runner.store, runner.account_id, runner.account = store, account_id, acc
    runner.proxy, runner.settings = proxy, settings
    runner.selectors = ui.load_selectors()
    runner.log = log
    runner.should_stop = stop
    log("info", f"[LOGIN-NOW] Mở Chrome cho {acc.get('email','')}.")
    driver = browser.build_driver(account_id, proxy=proxy, headless=bool(settings.get("headless")), log=lambda m: log("info", m))
    try:
        driver.get(runner.selectors["login_url"])
        time.sleep(1.0)
        ui.type_text(driver, runner.selectors["login"]["email"], acc.get("email", ""))
        ui.type_text(driver, runner.selectors["login"]["password"], acc.get("password", ""))
        ui.click(driver, runner.selectors["login"]["submit"])
        time.sleep(3.0)
        if ui.find(driver, runner.selectors["login"]["error"], timeout=0.5) is not None:
            log("warn", "Keepalive: đăng nhập có thể thất bại — kiểm tra cửa sổ Chrome.")
        else:
            log("ok", "Đã đăng nhập, giữ phiên sẵn sàng.")
        waited = 0
        while not stop():
            time.sleep(5)
            waited += 5
            if waited >= 300:  # refresh mỗi 5 phút cho phiên không bị hết hạn
                waited = 0
                try:
                    driver.refresh()
                    log("info", "Keepalive: đã làm mới trang.")
                except Exception:
                    log("warn", "Keepalive: trang không phản hồi, thử lại sau.")
        log("info", "Keepalive: đã bỏ treo.")
    finally:
        try:
            driver.quit()
        except Exception:
            pass
