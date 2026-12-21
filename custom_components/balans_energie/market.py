"""Quarter-specific evidence. Never convert an unverified dashboard unit."""
from decimal import Decimal

DIRECTIONS = ("import", "export")
RAW = ("onbalans_import", "onbalans_export", "afrr_import", "afrr_export", "day_ahead_import",
       "day_ahead_export", "day_ahead_afrr_import", "day_ahead_afrr_export")
QUARTER = 900_000


def observations(payload):
    """Keep only market fields. Ignore commands, IDs and other account data."""
    result = {}
    for row in payload["prices"]:
        fields = row.get("values") or {}
        result.setdefault(row["start"], {}).update({
            k: Decimal(fields[k]) for k in RAW
            if type(fields.get(k)) in (int, Decimal) and Decimal(fields[k]).is_finite()
        })
    for key in ("afrrDiscovery", "dayAheadPlans"):
        rows = payload.get(key)
        if not isinstance(rows, list) or any(
            not isinstance(r, dict) or type(r.get("start")) is not int
            or r["start"] % QUARTER for r in rows
        ):
            continue
        if key == "afrrDiscovery" and payload.get("afrrAvailable") is True:
            seen = set()
            for row in rows:
                start = row["start"]
                # Discovery can precede the first price row after a boundary.
                result.setdefault(start, {})
                directions = row.get("directions")
                until = row.get("observedUntil")
                if start in seen:
                    result[start].pop("discovery", None)
                elif (isinstance(directions, list) and all(d in DIRECTIONS for d in directions)
                      and type(until) is int and start <= until <= start + QUARTER):
                    result[start]["discovery"] = (directions, row.get("complete") is True, until)
                seen.add(start)
        if key == "dayAheadPlans" and payload.get("dayAheadUnavailableWindows") == []:
            plans = set()
            for row in rows:
                if row.get("direction") not in DIRECTIONS or row.get("end") != row["start"] + QUARTER:
                    break
                plans.add((row["start"], row["direction"]))
            else:
                for start, entry in result.items():
                    entry["plans"] = [d for d in DIRECTIONS if (start, d) in plans]
    generated = payload.get("generatedAt")
    return (generated if type(generated) is int else None, result)


def select(snapshot, now, minutes, spot):
    """Return evidence up to the observation time, never settlement prices."""
    ms = int(now.timestamp() * 1000)
    start = ms // QUARTER * QUARTER
    generated, rows = snapshot
    row = rows.get(start, {})
    current = generated is not None and start <= generated <= ms and ms - generated <= 180_000
    plans = row.get("plans") if current else None
    directions, complete, until = row.get("discovery", ([], False, 0))
    observed = current and 0 <= ms - until <= 180_000
    flags, estimates = {}, {}
    for direction in DIRECTIONS:
        active = (direction in directions if observed and (complete or direction in directions)
                  else None)
        planned = direction in plans if plans is not None else None
        flags["afrr_" + direction] = active
        flags["dynamic_" + direction] = planned
        if active is None or planned is None or (active and planned):
            continue
        if planned:
            if direction == "import" and "day_ahead_import" not in row and spot is not None:
                estimates[direction] = (spot, "EPEX", start)
            continue
        side = "take" if (direction == "import") != active else "feed"
        points = minutes[0 if side == "take" else 1]
        # Exclude the first three minutes because the chart may lag.
        stamp = max((t for t in points if start + 180_000 <= t * 1000 <= ms
                     and ms - t * 1000 <= 180_000), default=None)
        if stamp is not None:
            estimates[direction] = (points[stamp], "Tenergy " + side, stamp * 1000)
    modes = [key for key, value in flags.items() if value]
    mode = "+".join(modes) or ("imbalance" if None not in flags.values() else None)
    return {"market_mode": mode, "signals": flags, "estimates": estimates,
            "raw": {k: row[k] for k in RAW if k in row},
            "generated": generated, "observed_until": until if observed else None}


def archive(previous, snapshot, now):
    """Keep quotes independently of closed activation evidence for 90 days."""
    generated, rows = snapshot
    ms = int(now.timestamp() * 1000)
    cutoff = ms - 90 * 86400000
    result = {k: v for k, v in previous.items() if cutoff <= int(k) <= ms + 2 * 86400000}
    if type(generated) is not int or generated > ms:
        return result
    for start, row in rows.items():
        if not cutoff <= start <= ms + 2 * 86400000:
            continue
        key = str(start)
        old = result.get(key)
        if old and old["as_of"] > generated:
            continue
        prior = old["evidence"] if old else {}
        prices = {**prior.get("prices", {}), **{k: str(row[k]) for k in RAW if k in row}}
        directions, complete, until = row.get("discovery", ([], False, 0))
        closed = complete and start + QUARTER <= min(generated, until)
        if not closed and not prices:
            continue
        pending = not closed and (not old or old.get("pending", False))
        evidence = {
            "directions": sorted(set(directions)) if closed else prior.get("directions", []),
            "plans": row.get("plans", prior.get("plans")),
            "prices": prices,
        }
        if old and prior == evidence and old.get("pending", False) == pending:
            continue
        result[key] = {"as_of": generated, "evidence": evidence,
                       "revisions": old["revisions"] + 1 if old else 0}
        if pending:
            result[key]["pending"] = True
    return result


def archive_summary(history):
    history = {k: v for k, v in history.items() if not v.get("pending")}
    active = [int(k) for k, v in history.items() if v["evidence"]["directions"]]
    return {"covered_quarters": len(history), "afrr_quarters": len(active),
            "latest_afrr_ms": max(active, default=None)}
