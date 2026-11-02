"""本地 API 的统一错误类型。

所有错误信息都使用中文，方便桌面端直接展示给用户。
"""

from __future__ import annotations


class AppError(Exception):
    """带 HTTP 状态码的业务错误。"""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = str(message)
        if status_code is not None:
            self.status_code = int(status_code)


class ValidationError(AppError):
    status_code = 400


class PathSecurityError(ValidationError):
    """路径逃出允许的根目录。"""


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class PayloadTooLargeError(AppError):
    status_code = 413


class CloudError(AppError):
    status_code = 502
