"""Public Tenergy indications, independent of dashboard authentication."""
from datetime import datetime, timezone
from decimal import Decimal
import json
import re

URL = "https://services.tenergy.nl/public.aspx/actualimbalanceprices"


def market(html):
    decoder = json.JSONDecoder(parse_float=Decimal)
    for match in re.finditer(r"\bdata\s*=\s*(?=\{)", html):
        try:
            chart, _ = decoder.raw_decode(html, match.end())
        except ValueError:
            continue
        if "ChartSeries" in chart and any(
            axis.get("Id") == "€/MWh" for axis in chart.get("YAxises", [])
        ):
            break
    else:
        raise ValueError("Grafiek of eenheid ontbreekt")
    series = {}
    for line in chart["ChartSeries"]:
        key = line["Id"]
        if key not in ("PRICES_TAKE", "PRICES_FEED"):
            continue
        points = series[key] = {}
        for point in line["Data"]:
            stamp = re.fullmatch(r"/Date\((\d+)\)/", point["Key"])
            value = point.get("Value")
            if stamp and type(value) in (int, Decimal) and abs(value) <= 15000:
                ms = int(stamp[1])
                if ms % 60000 == 0:
                    points[ms // 1000] = Decimal(value) / 1000
    if not series.get("PRICES_TAKE"):
        raise ValueError("Geen afnamereeks")
    return series["PRICES_TAKE"], series.get("PRICES_FEED", {})



def indications(series, now):
    """Use the latest observed minute in each three-minute-shifted window."""
    cutoff = int(now.timestamp())
    current = cutoff // 900 * 900
    result = {}
    for points, direction in zip(series, ("take", "feed"), strict=True):
        for stamp in sorted(points):
            start = (stamp - 180) // 900 * 900
            if stamp > cutoff or start < current - 95 * 900:
                continue
            if start == current and cutoff - stamp > 600:
                continue
            slot = result.setdefault(datetime.fromtimestamp(start, timezone.utc), {})
            slot[direction] = points[stamp]
            slot[direction + "_at"] = datetime.fromtimestamp(stamp, timezone.utc)
    return result


def combined(values, series, now):
    slots = indications(series, now)
    start = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    current = slots.get(start, {})
    row = values["dashboard_current"]
    value = values["onbalans_import"]
    if value is not None:
        source = "Balans"
        quality = ("stale" if row.fresh is False else "provisional" if row.provisional
                   else "reported" if row.provisional is False else "unknown")
    else:
        value = current.get("take")
        source, quality = ("Tenergy", "indicative") if value is not None else ("none", "missing")
    history = {p["start"]: {**p, "source": "Balans"} for p in values["history"]}
    for stamp, slot in slots.items():
        if "take" in slot:
            history.setdefault(stamp.isoformat(), {
                "start": stamp.isoformat(), "value": str(slot["take"]), "source": "Tenergy",
            })
    return {
        "selected_import": value, "indicative_export": current.get("feed"),
        "import_source": source, "import_quality": quality,
        "selected_history": [history[k] for k in sorted(history)[-96:]],
        "selected_start": start.isoformat(), "feed_at": current.get("feed_at"),
        "take_at": current.get("take_at") if source == "Tenergy" else None,
    }
