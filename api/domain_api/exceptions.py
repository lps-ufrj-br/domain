from __future__ import annotations

from typing import Optional


class DomainAPIError(Exception):
    """Structured exception raised when the Domain REST API returns an error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        error_code: str = "API_ERROR",
        detail: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail or message

    def __str__(self) -> str:
        if self.status_code:
            return f"API Error ({self.status_code} {self.error_code}): {self.detail}"
        return f"API Error ({self.error_code}): {self.detail}"
