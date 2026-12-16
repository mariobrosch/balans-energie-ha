"""Decode observed dashboard updates without assuming billing units."""
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


@dataclass(frozen=True)
class DashboardQuarter:
    start: datetime
    end: datetime
    onbalans_import: Decimal | None
    provisional: bool | None
    fresh: bool | None
    updated_at: datetime | None = None


def _updated_at(value):
    if isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.utcoffset() is not None:
                return stamp.astimezone(timezone.utc)
        except (ValueError, OverflowError):
            pass
    return None


def latest_import(rows, now, previous=None):
    """Keep the most recent priced quarter, including corrections for that quarter."""
    latest = previous
    for row in rows:
        if row.start <= now and row.onbalans_import is not None:
            if latest is None or row.start >= latest.start:
                latest = row
    return latest


def parse_quarter_updates(body: str) -> tuple[DashboardQuarter, ...]:
    """Read only price updates, never a full snapshot or removal instructions."""
    return _parse_rows(json.loads(body, parse_float=Decimal), "quarterUpdates")


def apply_dashboard_response(
    previous: dict[datetime, DashboardQuarter], body: str
) -> dict[datetime, DashboardQuarter]:
    """Start a new set from prices or replace individual rows in arrival order."""
    data = json.loads(body, parse_float=Decimal)
    if not isinstance(data, dict) or ("prices" in data) == ("quarterUpdates" in data):
        raise ValueError("Onbekend type dashboardrespons")
    if data.get("removedQuarters", []) != []:
        raise ValueError("Onbekend verwijderformaat, haal een nieuwe prijzenlijst op")
    snapshot = "prices" in data
    rows = _parse_rows(data, "prices" if snapshot else "quarterUpdates")
    result = {} if snapshot else previous.copy()
    result.update((row.start, row) for row in rows)
    return result


def _parse_rows(data: dict, key: str) -> tuple[DashboardQuarter, ...]:
    try:
        updates = data[key]
        if not isinstance(updates, list):
            raise ValueError("Ongeldige kwartierlijst")
        result = []
        for update in updates:
            price = update if key == "prices" else update["price"]
            start, end = price["start"], price["end"]
            if (type(start) is not int or type(end) is not int
                    or type(update["start"]) is not int or update["start"] != start
                    or start % 900_000 or end - start != 900_000):
                raise ValueError("Ongeldig dashboardkwartier")
            provisional, fresh = price.get("provisional"), price.get("fresh")
            if any(flag is not None and type(flag) is not bool for flag in (provisional, fresh)):
                raise ValueError("Ongeldige dashboardstatus")
            values = price.get("values")
            if values is None:
                values = {}
            if not isinstance(values, dict):
                raise ValueError("Ongeldige prijsvelden")
            value = values.get("onbalans_import")
            if value is not None and type(value) not in (int, Decimal):
                raise ValueError("Ongeldige onbalanswaarde")
            result.append(DashboardQuarter(
                datetime.fromtimestamp(start // 1000, timezone.utc),
                datetime.fromtimestamp(end // 1000, timezone.utc),
                Decimal(value) if value is not None else None,
                provisional, fresh, _updated_at(price.get("updatedAt")),
            ))
        return tuple(result)
    except (KeyError, TypeError, OverflowError, OSError) as exc:
        raise ValueError("Ongeldige dashboardrespons") from exc


def parse_snapshot(data: dict) -> tuple[DashboardQuarter, ...]:
    """The parameterless endpoint must provide a complete list."""
    if "quarterUpdates" in data or data.get("removedQuarters", []) != []:
        raise ValueError("Geen volledige prijzenlijst")
    rows = _parse_rows(data, "prices")
    if len({row.start for row in rows}) != len(rows):
        raise ValueError("Dubbel dashboardkwartier")
    return rows


def dashboard_values(rows, now, previous=None):
    """Select dashboard values and sparse history."""
    current = next((p for p in rows if p.start <= now < p.end), None)
    latest = latest_import(rows, now, previous)
    history = [
        {"start": p.start.isoformat(), "value": str(p.onbalans_import),
         "provisional": p.provisional}
        for p in sorted(rows, key=lambda p: p.start)
        if p.start <= now and p.onbalans_import is not None
    ]
    return {
        "latest": latest, "last_import": latest.onbalans_import if latest else None,
        "dashboard_current": current, "onbalans_import": current.onbalans_import if current else None,
        "price_count": len(history), "history": history,
    }
