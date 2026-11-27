"""Lỗi nghiệp vụ dùng chung giữa service và controller.

Service chỉ ném `ServiceError`; controller/api chuyển thành HTTP response,
nhờ vậy tầng nghiệp vụ không phụ thuộc FastAPI.
"""
from __future__ import annotations


class ServiceError(Exception):
    """Lỗi có mã HTTP đi kèm (mặc định 400)."""

    status = 400

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status is not None:
            self.status = status


class NotFound(ServiceError):
    status = 404

    def __init__(self, message: str = "Không tìm thấy dữ liệu.") -> None:
        super().__init__(message)


class Conflict(ServiceError):
    status = 409


class DependencyError(ServiceError):
    """Thiếu điều kiện tiên quyết (chưa có proxy, chưa có token...)."""

    status = 412
