"""Dashboard errors and rate limiting."""
from datetime import datetime, timezone
from decimal import Decimal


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


TARIFFS = ("import_tax", "import_fee", "import_vat", "export_tax", "export_fee", "export_vat")
PRICE_KEYS = ("effective_import", "effective_export")


def apply_tariffs(values, config):
    """Apply configured adjustments to the current import and export indications."""
    for direction, key, source in (
        ("import", "selected_import", values["import_source"]),
        ("export", "indicative_export", "Tenergy"),
    ):
        base = values[key]
        tax, fee, vat = (Decimal(str(config.get(f"{direction}_{part}", 0)))
                         for part in ("tax", "fee", "vat"))
        values[f"effective_{direction}"] = (
            None if base is None else (base + tax + fee) * (1 + vat / 100)
        )
        values[f"effective_{direction}_source"] = "none" if base is None else source
