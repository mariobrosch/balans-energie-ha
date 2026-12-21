"""One-way local export for HA Test. Run as an unprivileged user without networking."""
import gzip
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from custom_components.balans_energie.history import integrate, reading


def measurements(db, entities, start, end):
    series = {}
    for key, entity in entities.items():
        sql = """SELECT last_updated_ts,state FROM states
                 WHERE metadata_id=(SELECT metadata_id FROM states_meta WHERE entity_id=?)
                 AND last_updated_ts>=? AND last_updated_ts<=? ORDER BY last_updated_ts"""
        rows = []
        for t, value in db.execute(sql, (entity, start-(120 if key in ("ac","dc","grid") else 86400), end)):
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = None
            rows.append((t, value))
        series[key] = rows
    return series


def prices(cache):
    """Only numeric price fields enter the handoff. No credentials or raw account files."""
    result = {}
    for day in cache.get("tennet", {}).values():
        if day.get("compleet"):
            for t, row in day["rows"].items():
                result[int(t)//1000] = [row.get("ki"), row.get("ke"), "market"]
    for t, row in cache.get("prijzen", {}).items():
        stamp = int(t)//1000
        pair = result.setdefault(stamp, [None, None, "estimate"])
        for i, (name, field, regular) in enumerate((
            ("mi","ki","onbalans_import"), ("me","ke","onbalans_export")
        )):
            if row.get(name) != regular or pair[i] is None:
                pair[i] = row.get(field)
        pair[2] = "estimate"
    for day in cache.get("def", {}).values():
        for t, row in day["kw"].items():
            stamp = int(t)//1000
            fallback = result.get(stamp, [None, None])
            result[stamp] = [v if v is not None else fallback[i]
                             for i, v in enumerate((row.get("mIn"), row.get("mUit")))] + ["history"]
    return result


def collect(config):
    now = int(time.time())
    end = (now-60)//900*900
    target = Path(config["output"])
    if target.exists():
        with gzip.open(target) as f:
            old = json.load(f)
        rows = {int(t): row for t,row in old["rows"].items()}
    else:
        rows = {}
    first = max(config["start"], end-92*86400)
    start = max(first, max(rows, default=first)-1800)
    with sqlite3.connect(Path(config["recorder"]).as_uri()+"?mode=ro", uri=True, timeout=3) as db:
        db.execute("PRAGMA query_only=ON")
        series = measurements(db, config["entities"], start, end)
    for t in range(start, end, 900):
        totals, runs = integrate(series, t, t+900)
        if totals["covered"] < 1 and t in rows:
            continue
        row = dict(totals, runs=runs)
        for key in ("soc","charged","discharged"):
            row[key] = reading(series[key],t+900,3600 if key=="soc" else 86400)
        if t in rows:
            row["price"] = rows[t].get("price")
        rows[t] = row
    source = Path(config["local_prices"])
    if source.is_file():
        for stamp, price in prices(json.loads(source.read_text())["data"]).items():
            if stamp in rows:
                rows[stamp]["price"] = price
    rows = {t: row for t,row in rows.items() if first <= t < end}
    if not rows or rows[max(rows)]["covered"] == 0:
        raise ValueError("Recorder has no current samples")
    payload = {"generated": now, "rows": rows, "terms": config["terms"],
               "anchor": config["anchor"]}
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        f.write(gzip.compress(json.dumps(payload, allow_nan=False).encode(), compresslevel=2))
    os.replace(f.name, target)
    print("Exported", len(rows), "local quarters through", end)


if __name__ == "__main__":
    collect(json.loads(Path(sys.argv[1]).read_text()))
