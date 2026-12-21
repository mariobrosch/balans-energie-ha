"""Read provider results without reconstructing the contract or filling gaps."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

NL = ZoneInfo("Europe/Amsterdam")
RESULT_KEYS = ("provider_day", "provider_month", "provider_year")
FIELDS = (
    "savings_vs_fixed_eur", "savings_vs_dynamic_eur", "total_buy_eur", "total_sell_eur",
    "trade_buy_eur", "trade_sell_eur", "battery_charged_kwh", "battery_discharged_kwh",
    "afrr_import_kwh", "afrr_export_kwh", "import_kwh", "export_kwh",
    "avg_buy_price_eur_per_kwh", "avg_sell_price_eur_per_kwh",
)


def metrics(row):
    result = {}
    for key in FIELDS:
        value = row.get(key)
        if value is not None:
            if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
                raise ValueError("Invalid metric")
            result[key] = Decimal(value)
    return result


def provider_results(data, interval, period, today):
    """The latest completed day may predate yesterday. Preserve its actual date."""
    monthly = interval == "month"
    pricing = data["pricing"]
    if (interval not in ("year", "month") or data["interval"] != interval
            or data["period"] != period or data["timezone"] != "Europe/Amsterdam"
            or data["granularity"] != ("day" if monthly else "month")
            or pricing["include_vat"] is not True or pricing["include_delivery_cost"] is not True):
        raise ValueError("Unexpected provider result")
    rows = {}
    for row in data["series"]:
        label = row["date" if monthly else "month"]
        day = date.fromisoformat(label if monthly else label + "-01")
        if not label.startswith(period + "-") or label in rows or day > today:
            raise ValueError("Inconsistent period")
        rows[label] = row
    complete = sorted(k for k, r in rows.items() if r.get("status") == "complete")
    if not complete:
        return {}
    until = datetime.fromisoformat(data["range_end"]).astimezone(NL).date()
    if until > today:
        raise ValueError("Open result period")
    key = "provider_" + interval
    result = {key: dict(metrics(data["totals"]), period=period,
                        range_end_exclusive=until.isoformat(), completed_rows=len(complete),
                        row_unit=data["granularity"])}
    if monthly:
        last = complete[-1]
        if date.fromisoformat(last) >= until:
            raise ValueError("Day outside result range")
        result["provider_day"] = dict(metrics(rows[last]), period=last)
        result[key]["completed_dates"] = complete
    return result


def day_audit(payload, label):
    """Check time coverage and provider amounts independently of live indications."""
    from datetime import timedelta, timezone

    day = date.fromisoformat(label)
    midnight = datetime.combine(day, datetime.min.time(), NL)
    start = midnight.astimezone(timezone.utc)
    end = (midnight + timedelta(days=1)).astimezone(timezone.utc)
    pricing = payload["pricing"]
    if (payload["period"] != label or payload["interval"] != "day"
            or payload["timezone"] != "Europe/Amsterdam"
            or pricing["include_vat"] is not True or pricing["include_delivery_cost"] is not True
            or len(payload["series"]) != 1 or payload["series"][0]["status"] != "complete"
            or payload["series"][0]["date"] != label):
        raise ValueError("Day not complete")
    rows = payload["day_detail"]["intervals"]
    expected = int((end - start).total_seconds() // 900)
    if len(rows) != expected:
        raise ValueError("Incomplete day")
    totals = {"import_cost_eur": Decimal(0), "export_revenue_eur": Decimal(0)}
    active = {"afrr_import_kwh": 0, "afrr_export_kwh": 0}
    covered = 0
    for row in sorted(rows, key=lambda r: r["timestamp"]):
        if datetime.fromisoformat(row["timestamp"]) != start:
            raise ValueError("Missing or repeated quarter")
        start += timedelta(minutes=15)
        if datetime.fromisoformat(row["end_timestamp"]) != start:
            raise ValueError("Unexpected interval")
        for key in (*totals, *active):
            value = row[key]
            if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
                raise ValueError("Missing interval value")
            if key in active:
                if value < 0:
                    raise ValueError("Invalid activation")
                active[key] += int(value > 0)
            else:
                totals[key] += value
        breakdown = row.get("market_breakdown") or {}
        if breakdown.get("available") is True and breakdown.get("include_vat") is True:
            covered += 1
    day_totals = metrics(payload["totals"])
    # The API rounds daily amounts to 0.001 and quarter amounts to 0.000001.
    tolerance = Decimal("0.0005") + expected * Decimal("0.0000005")
    matches = all(abs(totals[k] - day_totals[total]) <= tolerance for k, total in (
        ("import_cost_eur", "total_buy_eur"), ("export_revenue_eur", "total_sell_eur")))
    return {"quarters": expected, "breakdown_quarters": covered, "amounts_match": matches,
            "afrr_import_quarters": active["afrr_import_kwh"],
            "afrr_export_quarters": active["afrr_export_kwh"], **totals}
