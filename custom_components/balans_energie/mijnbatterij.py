"""Local contract rehearsal. This module cannot open a connection or accept a key."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json

from .history import day_bounds, NL


def _fixed(value, digits):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Invalid metric")
    return format(number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP), "f")


def drafts(label, day, *, partial=False):
    """Allowlist the observed API fields. All previews stay test-only and invalid."""
    start, end = day_bounds(label)
    intervals = day["intervals"]
    if partial and 0 < len(intervals) < (end-start)//900:
        end = start + 900*len(intervals)
    elif len(intervals) != (end-start)//900:
        raise ValueError("Incomplete day")
    fields = {"charged": "batteryChargedKwh", "discharged": "batteryDischargedKwh",
              "import": "gridImportedKwh", "export": "gridExportedKwh"}
    records = []
    for i, row in enumerate(intervals):
        stamp = start + i*900
        if datetime.fromisoformat(row["start"]).timestamp() != stamp:
            raise ValueError("Unexpected quarter")
        if any(row[k] < 0 for k in fields):
            raise ValueError("Negative meter delta")
        records.append({"start": datetime.fromtimestamp(stamp, NL).isoformat(),
                        **{field: _fixed(row[k], 4) for k, field in fields.items()}})
    shared = {"test": True, "invalid": True, "batteryResult": _fixed(day["result"], 2),
              "batterySavings": _fixed(day["savings"], 2),
              "chargedToday": _fixed(sum(r["charged"] for r in intervals), 3),
              "dischargedToday": _fixed(sum(r["discharged"] for r in intervals), 3)}
    live = {**shared, "timestamp": datetime.fromtimestamp(end-1, NL).isoformat(),
            "gridImportToday": _fixed(sum(r["import"] for r in intervals), 3),
            "gridExportToday": _fixed(sum(r["export"] for r in intervals), 3)}
    if day.get("observed_soc") is not None:
        live["batteryCharge"] = _fixed(day["observed_soc"], 1)
    if partial:
        return {"/api/live": live}
    return {"/api/live": live, "/api/results/daily": {**shared, "date": label,
            "note": "Local estimate only", "intervals": records}}


def simulate(ledger, path, body, quality, status=200):
    """Pure mock response handling. Never mark a preview as a real delivery."""
    if path not in ("/api/live", "/api/results/daily") or body.get("test") is not True:
        raise ValueError("Only offline drafts are supported")
    if body.get("invalid") is not True or not 0 <= quality <= 1:
        raise ValueError("Invalid preview")
    key = path + "/" + (body["date"] if path.endswith("daily") else body["timestamp"])
    message = json.dumps(body, sort_keys=True, allow_nan=False)
    previous = ledger.get(key)
    if previous:
        if previous["quality"] > quality:
            return "lower_quality"
        if previous["message"] == message and previous["quality"] == quality:
            return "duplicate"
    if status in (401, 403):
        return "auth_error"
    if status == 429 or 500 <= status < 600:
        return "retry_later"
    if not 200 <= status < 300:
        return "rejected"
    ledger[key] = {"message": message, "quality": quality}
    return "revision_preview" if previous else "new_preview"
