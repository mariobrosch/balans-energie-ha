"""Direct source selection for the battery model. No prices from meter files."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from math import isfinite

from .history import NL, day_bounds


def weighted(items):
    """Preserve signed prices and volume-weight mixed markets."""
    cost = volume = Decimal(0)
    for item in items:
        qty, price = item.get("volume_kwh"), item.get("price_eur_per_kwh")
        if type(qty) not in (int, Decimal) or not Decimal(qty).is_finite() or qty < 0:
            raise ValueError("Invalid market volume")
        if not qty:
            continue
        if type(price) not in (int, Decimal) or not Decimal(price).is_finite():
            raise ValueError("Missing market price")
        cost += qty*price
        volume += qty
    return float(cost/volume) if volume else None


def provider_day(payload, label):
    pricing = payload["pricing"]
    if (payload["period"] != label or payload["interval"] != "day" or
            payload["timezone"] != "Europe/Amsterdam" or
            pricing["include_vat"] is not False or pricing["include_delivery_cost"] is not False
            or len(payload["series"]) != 1 or payload["series"][0]["date"] != label
            or payload["series"][0]["status"] != "complete"):
        raise ValueError("Not a closed bare-price day")
    start, end = day_bounds(label)
    result = {}
    for row in payload["day_detail"]["intervals"]:
        dt = datetime.fromisoformat(row["timestamp"])
        if dt.utcoffset() is None or dt.timestamp() % 900:
            raise ValueError("Unaligned provider interval")
        t = int(dt.timestamp())
        finish = datetime.fromisoformat(row["end_timestamp"])
        if finish.utcoffset() is None or finish.timestamp() != t+900 or str(t) in result:
            raise ValueError("Invalid or duplicate provider interval")
        info = row.get("market_breakdown") or {}
        if info.get("available") is not True or info.get("include_vat") is not False:
            raise ValueError("Missing price breakdown")
        result[str(t)] = [weighted(info["purchases"]), weighted(info["sales"])]
    if set(result) != {str(t) for t in range(start, end, 900)}:
        raise ValueError("Incomplete provider day")
    return result


def choose(provider, settlement, evidence, indicative=None):
    """Never use a generic price for a known plan or activation."""
    pair, sources = [], []
    raw = evidence.get("prices", {})
    for i, side in enumerate(("import", "export")):
        planned = side in (evidence.get("plans") or [])
        active = side in (evidence.get("directions") or [])
        if provider and provider[i] is not None:
            value, source = provider[i], "Balans"
        elif planned or active:
            kind = "day_ahead_afrr" if planned and active else "day_ahead" if planned else "afrr"
            value, source = raw.get(kind+"_"+side), "Balans-live"
            if planned and active:
                value = None
        elif settlement and settlement[i] is not None:
            value, source = settlement[i], "TenneT"
        else:
            value, source = raw.get("onbalans_"+side), "Balans-live"
            if value is None and indicative and evidence and evidence.get("plans") is not None:
                value, source = indicative[i], "Tenergy"
        if value is not None:
            value = float(value)
            if not isfinite(value):
                raise ValueError("Invalid quote")
        pair.append(value)
        sources.append(source if value is not None else None)
    return pair, sources


def attach_prices(data, cache, history):
    counts = Counter()
    missing = []
    end = max(map(int, data["rows"])) + 900
    for key, row in data["rows"].items():
        t = int(key)
        label = datetime.fromtimestamp(t, NL).date().isoformat()
        day = cache.get(label, {})
        record = history.get(str(t*1000), {})
        evidence = record.get("evidence", {})
        if record.get("pending"):
            # Retain known plans but wait for activation evidence before using live quotes.
            evidence = {**evidence, "prices": {}}
        pair, sources = choose(day.get("Balans", {}).get(key), day.get("TenneT", {}).get(key),
                               evidence, None if record.get("pending") else day.get("Tenergy", {}).get(key))
        required = set()
        for side, energy, share in row["runs"]:
            if share > 0:
                required.add(0 if side == "in" else 1)
            if energy > share:
                required.add(1 if side == "in" else 0)
        if t >= data["anchor"]:
            counts.update(sources[i] for i in required if sources[i])
            if any(pair[i] is None for i in required):
                missing.append(t)
        used = {sources[i] for i in required}
        if not used:
            row["quality"] = "unused"
        elif None in used:
            row["quality"] = "missing"
        elif used == {"Balans"}:
            row["quality"] = "final"
        elif used <= {"Balans", "TenneT"}:
            row["quality"] = "settlement"
        else:
            row["quality"] = "provisional"
        confirmed = used == {"Balans"}
        row["price"] = [*pair, "history" if confirmed else "estimate"]
    return {"price_sources":dict(counts), "missing_quarters":len(missing),
            "priced_until":min(missing, default=end), "meter_end":end}
