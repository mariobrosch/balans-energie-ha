"""Offline battery accounting. Explicit AC flows, DC stock, signed EUR amounts."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

ZERO = Decimal(0)
ONE = Decimal(1)


@dataclass(frozen=True)
class Tariff:
    """Exclusive end. Tax and fees here must be pre-VAT, raw prices untaxed."""

    start: date
    end: date
    fixed: Decimal
    variable: Decimal
    energy_tax: Decimal
    vat_percent: Decimal


def components(day, raw, rates):
    """Call only for a verified bare rate. Pass import and export terms separately."""
    valid = [r for r in rates if r.start <= day < r.end]
    if raw is None or len(valid) != 1:
        return None
    rate, = valid
    base = raw + rate.fixed + rate.variable + rate.energy_tax
    vat = base * rate.vat_percent / 100
    return dict(raw=raw, fixed=rate.fixed, variable=rate.variable,
                energy_tax=rate.energy_tax, vat=vat, effective=base + vat)


@dataclass(frozen=True)
class Stock:
    energy: Decimal
    cost: Decimal


@dataclass(frozen=True)
class Flow:
    """Single-direction segment in AC kWh. Resolve reversals before aggregating."""

    grid_in: Decimal
    grid_out: Decimal
    solar: Decimal
    load: Decimal
    charge: Decimal
    discharge: Decimal


def account(stock, flow, buy, sell, eta_in, eta_out):
    """PV first serves load. Carry unreleased cost across midnight."""
    if any(v is None for v in (stock, flow, eta_in, eta_out)):
        return None
    if not (ZERO < eta_in <= ONE and ZERO < eta_out <= ONE):
        raise ValueError("Invalid conversion efficiency")
    if stock.energy < 0 or (not stock.energy and stock.cost):
        raise ValueError("Invalid opening stock")
    if any(v < 0 or not v.is_finite() for v in vars(flow).values()):
        raise ValueError("Invalid energy")
    if flow.grid_in and flow.grid_out or flow.charge and flow.discharge:
        return None
    if flow.grid_in + flow.solar + flow.discharge != flow.load + flow.grid_out + flow.charge:
        return None
    pv_home = min(flow.load, flow.solar)
    pv_charge = min(flow.solar - pv_home, flow.charge)
    pv_export = flow.solar - pv_home - pv_charge
    grid_charge = flow.charge - pv_charge
    home = min(flow.discharge, flow.load - pv_home)
    export = flow.discharge - home
    if (flow.grid_in or home) and buy is None or (flow.grid_out or pv_charge) and sell is None:
        return None
    stored, drawn = flow.charge * eta_in, flow.discharge / eta_out
    if drawn > stock.energy:
        return None
    expense = grid_charge * buy if grid_charge else ZERO
    opportunity = pv_charge * sell if pv_charge else ZERO
    released = stock.cost * drawn / stock.energy if drawn else ZERO
    home_cost = released * home / flow.discharge if home else ZERO
    avoided = home * buy if home else ZERO
    proceeds = export * sell if export else ZERO
    trading = proceeds - (released - home_cost)
    savings = avoided - home_cost
    return dict(stock=Stock(stock.energy + stored - drawn,
                            stock.cost + expense + opportunity - released),
                grid_charge=grid_charge, pv_charge=pv_charge, pv_home=pv_home, pv_export=pv_export,
                battery_home=home, battery_export=export, charge_expense=expense,
                foregone_export=opportunity, released_cost=released, avoided=avoided,
                proceeds=proceeds, loss=flow.charge - stored + drawn - flow.discharge,
                trading=trading, savings=savings, result=trading + savings,
                grid_expense=flow.grid_in * buy if flow.grid_in else ZERO,
                grid_income=flow.grid_out * sell if flow.grid_out else ZERO)


def preview(data):
    """Replay consecutive UTC quarters locally. No credentials, storage or network."""
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo

    def number(value):
        if type(value) not in (int, float, str) or len(str(value)) > 32:
            raise ValueError("Invalid input")
        n = Decimal(str(value))
        if not n.is_finite() or abs(n) > 10**9 or n.as_tuple().exponent < -12:
            raise ValueError("Invalid number")
        return n

    zone = ZoneInfo("Europe/Amsterdam")
    day = date.fromisoformat(data["date"])
    midnight = datetime.combine(day, datetime.min.time(), zone)
    start = midnight.astimezone(timezone.utc)
    end = (midnight + timedelta(days=1)).astimezone(timezone.utc)
    expected = int((end-start).total_seconds() // 900)
    stock = Stock(number(data["opening_kwh"]), number(data["opening_eur"]))
    eta_in, eta_out = number(data["eta_in"]), number(data["eta_out"])
    rows = data["intervals"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= expected:
        raise ValueError("Invalid interval count")
    totals = {}
    count = 0
    for row in rows:
        if datetime.fromisoformat(row["start"]) != start:
            break
        flow = Flow(**{name: number(row[name]) for name in Flow.__annotations__})
        buy, sell = (number(row[k]) if row.get(k) is not None else None for k in ("buy", "sell"))
        outcome = account(stock, flow, buy, sell, eta_in, eta_out)
        if outcome is None:
            break
        stock = outcome.pop("stock")
        for key, value in outcome.items():
            totals[key] = totals.get(key, ZERO) + value
        count += 1
        start += timedelta(minutes=15)
    return {"date": day.isoformat(), "processed": count, "expected": expected,
            "status": "indicative" if count == expected else "incomplete",
            "uploaded": False, "subtotal": {k: str(v) for k, v in totals.items()},
            "stock_kwh": str(stock.energy), "stock_eur": str(stock.cost)}
