"""Dashboard errors and rate limiting."""
from datetime import datetime, timezone


class PriceError(Exception):
    def __init__(self, reason: str, retry_after: str | None = None):
        self.reason = reason
        super().__init__(reason)
        self.retry_after = retry_after


def retry_after_seconds(value: str | None) -> float:
    from email.utils import parsedate_to_datetime
    try:
        return max(30.0, float(int(value)))
    except (TypeError, ValueError, OverflowError):
        try:
            when = parsedate_to_datetime(value)
            return max(30.0, (when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 120.0
