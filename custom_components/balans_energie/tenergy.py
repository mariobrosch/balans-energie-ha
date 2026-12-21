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


def activations(html, now):
    """Match the recent Dutch activation table to unambiguous UTC minutes."""
    from .history import NL

    times = {}
    for minute in range(now // 60 * 60, now - 5400, -60):
        label = datetime.fromtimestamp(minute, NL).strftime("%H:%M")
        times[label] = None if label in times else minute
    result = {}
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>", html, re.I | re.S):
        if not re.search(r"Opregelen.*Afregelen.*Noodvermogen", table, re.I | re.S):
            continue
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.I | re.S):
            cells = [re.sub("<[^>]+>", "", s).strip() for s in
                     re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)]
            if len(cells) < 9 or times.get(cells[2]) is None:
                continue
            if not all(re.fullmatch(r"-?[0-9.]+(?:,[0-9]+)?", v) and v.replace(".", "").strip("-")
                       for v in cells[3:7]):
                continue
            up, down, reserve_up, reserve_down = [
                Decimal(v.replace(".", "").replace(",", ".")) > 0 for v in cells[3:7]]
            result[times[cells[2]]] = (up or reserve_up, down or reserve_down)
    return result


def quarter_estimates(series, signals, now):
    """Return closed quarter estimates, with the last common minute as fallback."""
    buy, sell = series
    groups = {}
    for t in sorted(buy.keys() & sell.keys()):
        q = t - t % 900
        if q + 900 <= now and q >= now - 3*86400:
            groups.setdefault(q, []).append(t)
    for q, minutes in groups.items():
        last = minutes[-1]
        pair = buy[last], sell[last]
        observed = [t for t in minutes if t in signals]
        regulated = len(observed) >= 10
        if regulated:
            up = [t for t in observed if signals[t][0]]
            down = [t for t in observed if signals[t][1]]
            if up and down:
                pair = max(buy[t] for t in minutes), min(sell[t] for t in minutes)
            elif up or down:
                value = (max if up else min)(line[t] for line in series for t in (up or down))
                pair = value, value
        yield q, [float(v) for v in pair], [last == q+840, regulated, last]
