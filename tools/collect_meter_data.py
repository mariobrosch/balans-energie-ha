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
        rows[t] = row
    # Strip legacy quotes even from retained quarters during upgrades.
    for row in rows.values():
        row.pop("price", None)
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
