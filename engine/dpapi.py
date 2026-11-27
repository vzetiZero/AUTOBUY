"""Mã hoá cục bộ cho các trường nhạy cảm (DPAPI trên Windows, base64 ở nơi khác)."""
from __future__ import annotations

import base64
import ctypes
import sys
from ctypes import POINTER, Structure, c_char, c_void_p

PREFIX = "dpapi:"
_PLAIN_PREFIX = "b64:"


class _Blob(Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(c_char))]


def _to_blob(data: bytes) -> _Blob:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, POINTER(c_char)))


def _from_blob(blob: _Blob) -> bytes:
    return ctypes.string_at(blob.pbData, blob.cbData)


def _available() -> bool:
    return sys.platform == "win32"


def protect(value: str) -> str:
    """Mã hoá chuỗi; trả về chuỗi có tiền tố để nhận biết khi đọc."""
    if not value:
        return ""
    raw = value.encode("utf-8")
    if _available():
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in = _to_blob(raw)
        blob_out = _Blob()
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        )
        if ok:
            try:
                return PREFIX + base64.b64encode(_from_blob(blob_out)).decode("ascii")
            finally:
                kernel32.LocalFree(blob_out.pbData)
    return _PLAIN_PREFIX + base64.b64encode(raw).decode("ascii")


def unprotect(value: str) -> str:
    if not value:
        return ""
    if value.startswith(PREFIX) and _available():
        try:
            data = base64.b64decode(value[len(PREFIX):])
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            blob_in = _to_blob(data)
            blob_out = _Blob()
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
            )
            if ok:
                try:
                    return _from_blob(blob_out).decode("utf-8")
                finally:
                    kernel32.LocalFree(blob_out.pbData)
        except Exception:
            return ""
    if value.startswith(_PLAIN_PREFIX):
        return base64.b64decode(value[len(_PLAIN_PREFIX):]).decode("utf-8")
    return value


def mask(value: str, keep: int = 4) -> str:
    """Che giá trị; `keep=0` = che toàn bộ (dùng cho mật khẩu)."""
    if not value:
        return ""
    if keep <= 0 or len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]


def is_masked(value: str) -> bool:
    """True nếu chuỗi chỉ gồm dấu * (UI gửi lại giá trị đã che, không ghi đè)."""
    return bool(value) and set(value) == {"*"}
