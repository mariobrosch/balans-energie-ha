"""Offline stock calibration and replay. No HA, account or network dependencies."""
from bisect import bisect_right
from datetime import date, datetime, timedelta
from decimal import Decimal
from math import isfinite

from .const import NL
from .finance import Stock, Flow, account

D = Decimal
ZERO = D(0)
MIN_QUARTER_COVERAGE = 810


def day_bounds(label):
    start = datetime.combine(date.fromisoformat(label), datetime.min.time(), NL)
    return int(start.timestamp()), int((start + timedelta(days=1)).timestamp())


def capacity(points):
    """Fit delta SOC in percentage points to separate cumulative DC counters."""
    if len(points) < 9:
        raise ValueError("Too few counter readings")
    xx = xy = yy = xz = yz = 0
    for a, b in zip(points, points[1:]):
        x, y, z = (j-i for i, j in zip(a, b, strict=True))
        if min(x, y) < 0 or not 0 <= a[2] <= 100 or not 0 <= b[2] <= 100:
            raise ValueError("Counter reset or invalid SOC")
        xx += x*x
        xy += x*y
        yy += y*y
        xz += x*z
        yz += y*z
    det = xx*yy - xy*xy
    if det <= 0 or min(xz*yy-yz*xy, xz*xy-yz*xx) <= 0:
        raise ValueError("Both directions required")
    charge, discharge = 100*det/(xz*yy-yz*xy), 100*det/(xz*xy-yz*xx)
    if not 0 < discharge <= charge:
        raise ValueError("Unphysical SOC fit")
    return charge, discharge


def reading(series, stamp, age):
    i = bisect_right(series, stamp, key=lambda row: row[0])
    if not i or stamp-series[i-1][0] > age:
        return None
    return series[i-1][1]


def integrate(series, start, end, *, missing=None):
    """Split at each change, retaining order of reversals. Cap holds at 90 s."""
    keys = ("dc", "ac", "grid")
    indices = {k: bisect_right(series[k], start, key=lambda r: r[0]) for k in keys}
    totals = dict.fromkeys(("dc_in", "dc_out", "ac_in", "ac_out", "covered",
                            "grid_charge", "battery_export", "auxiliary", "standby_kwh", "grid_in", "grid_out"), 0.)
    runs = []
    t = start
    while t < end:
        stop = end
        values = {}
        for k in keys:
            rows, i = series[k], indices[k]
            while i < len(rows) and rows[i][0] <= t:
                i += 1
            indices[k] = i
            if i < len(rows):
                stop = min(stop, rows[i][0])
            if i and rows[i-1][1] is not None and t < rows[i-1][0]+90:
                stop = min(stop, rows[i-1][0]+90)
                values[k] = rows[i-1][1]
        seconds = stop-t
        t = stop
        if len(values) != 3:
            if missing is not None:
                missing.update(k for k in keys if k not in values)
            continue
        totals["covered"] += seconds
        dc, ac, grid = (values[k]*seconds/3600000 for k in keys)
        totals["grid_in"] += max(0, grid)
        totals["grid_out"] += max(0, -grid)
        if dc*ac <= 0:
            totals["auxiliary"] += abs(ac)
            if dc == 0 and ac < 0:
                totals["standby_kwh"] -= ac
            continue
        side = "in" if dc < 0 else "out"
        totals["dc_"+side] += abs(dc)
        totals["ac_"+side] += abs(ac)
        # Grid is positive on import. PV is external to this inverter.
        share = min(-ac, max(0, grid)) if dc < 0 else min(ac, max(0, -grid))
        totals["grid_charge" if dc < 0 else "battery_export"] += share
        if not runs or runs[-1][0] != side:
            runs.append([side, 0., 0.])
        runs[-1][1] += abs(ac)
        runs[-1][2] += share
    return totals, runs


def calibration(series, start, end):
    counters = [[reading(series[k], t, age) for k, age in
                 (("charged",86400), ("discharged",86400), ("soc",3600))]
                for t in range(start, end+1, 10800)]
    if not all(v is not None for row in counters for v in row):
        raise ValueError("Missing counter or SOC")
    full_in, full_out = capacity(counters)
    totals, _ = integrate(series, start, end)
    if totals["covered"] < .99*(end-start):
        raise ValueError("Insufficient calibration coverage")
    if min(totals["ac_in"], totals["dc_out"]) <= 0:
        raise ValueError("Both power directions required")
    eta_in = totals["dc_in"]/totals["ac_in"]
    eta_out = totals["ac_out"]/totals["dc_out"]
    if not 0 < eta_in <= 1 or not 0 < eta_out <= 1:
        raise ValueError("Invalid AC/DC balance")
    return dict(dc_full_in=full_in, dc_full_out=full_out, eta_in=eta_in, eta_out=eta_out,
                cycle=eta_in*eta_out*full_out/full_in, **totals)


def opening_proxy(series, prices, start, fee, multiplier):
    """Replacement-cost scenario from observed prior AC charging, never a book cost."""
    cost = energy = 0.
    for stamp in sorted(prices):
        if stamp + 900 > start or stamp < start-2*86400:
            continue
        totals, _ = integrate(series, stamp, stamp+900)
        if totals["covered"] < 891:
            continue
        buy, sell = prices[stamp]
        if not all(isfinite(n) for n in (buy, sell)):
            raise ValueError("Invalid replacement price")
        grid = totals["grid_charge"]
        cost += grid*(buy*multiplier+fee) + (totals["ac_in"]-grid)*(sell*multiplier-fee)
        energy += totals["ac_in"]
    if not energy:
        raise ValueError("No previous charging observations")
    return cost/energy, energy


def _amount(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("Missing or non-finite value")
    return D(str(value))


def replay(data, opening_rate=None):
    """Use time-aligned AC/DC measurements, rerunning from the same opening on revisions."""
    series = data["series"]
    labels = sorted(data["days"])
    if not labels:
        raise ValueError("No dates")
    start = day_bounds(labels[0])[0]
    end = day_bounds(labels[-1])[1]
    if end - start > 32*86400:
        raise ValueError("Limit replay to one month")
    for key in ("dc", "ac", "grid", "charged", "discharged", "soc"):
        previous = None
        for t, value in series[key]:
            if not isfinite(t) or previous is not None and t <= previous:
                raise ValueError("Unordered readings")
            if value is not None:
                _amount(value)
            previous = t
    fit = calibration(series, start, end)
    ratio = _amount(fit["dc_full_out"])/_amount(fit["dc_full_in"])
    first_soc = reading(series["soc"], start, 3600)
    opening = _amount(first_soc)*_amount(fit["dc_full_out"])/100
    valid_from = day_bounds(data["valid_from"])[0]
    public = {int(k): v for k, v in data["public"].items()
              if valid_from <= int(k) < end and int(k) % 900 == 0}
    fee, multiplier = data["fee"], data["multiplier"]
    if not (0 < multiplier <= 2 and isfinite(fee)):
        raise ValueError("Invalid price variant")
    if valid_from > start or day_bounds(data["valid_until"])[0] < end:
        raise ValueError("Missing tariff period")
    prior_buy, prior_ac = (opening_proxy(series, public, start, fee, multiplier)
                           if opening_rate is None else (None, None))
    unit = prior_buy/(fit["eta_in"]*float(ratio)) if opening_rate is None else opening_rate
    stock = Stock(opening, opening*_amount(unit))
    report = {"calibration": fit, "opening_soc": first_soc, "opening_kwh": float(opening),
              "opening_rate": unit, "opening_cost": float(stock.cost),
              "prior_charge_ac": prior_ac, "prior_price": prior_buy,
              "days": {}, "status": "indicative", "uploaded": False}
    for label in labels:
        a, b = day_bounds(label)
        if a != start:
            raise ValueError("Nonconsecutive days")
        start = b
        rows = data["days"][label]
        if set(rows) != {str(t) for t in range(a, b, 900)}:
            raise ValueError("Incomplete price day")
        totals = dict.fromkeys(("result", "trading", "savings", "released_cost", "charge_expense",
                                "foregone_export", "avoided", "proceeds", "battery_export",
                                "battery_home", "grid_charge", "pv_charge"), ZERO)
        coverage = auxiliary = fallback_kwh = 0.
        mixed = fallback = 0
        dc_in = dc_out = ac_in = ac_out = 0.
        before = stock
        intervals = []
        # AC and DC observations arrive asynchronously. Use measured daily
        # conversion ratios, preserving reversal order and total DC throughput.
        segments = {t: integrate(series, t, t+900) for t in range(a, b, 900)}
        daily = {k: sum(v[k] for v, _ in segments.values())
                 for k in ("dc_in", "dc_out", "ac_in", "ac_out")}
        eta_in = (_amount(daily["dc_in"])*ratio/_amount(daily["ac_in"])
                  if daily["ac_in"] else D(1))
        eta_out = (_amount(daily["ac_out"])/_amount(daily["dc_out"])
                   if daily["dc_out"] else D(1))
        for stamp, (powers, runs) in segments.items():
            q = rows[str(stamp)]
            coverage += powers["covered"]
            if powers["covered"] < 810:
                raise ValueError("Insufficient interval coverage")
            auxiliary += powers["auxiliary"]
            dc_in += powers["dc_in"]
            dc_out += powers["dc_out"]
            ac_in += powers["ac_in"]
            ac_out += powers["ac_out"]
            mixed += int(len(runs) > 1)
            buy = _amount(q["buy"])*_amount(multiplier)+_amount(fee)
            sell = q["sell"]
            exposed = powers["battery_export"] + powers["ac_in"]-powers["grid_charge"]
            if sell is None and exposed > 1e-10:
                sell = public[stamp][1]
                fallback += 1
                fallback_kwh += exposed
            if sell is not None:
                sell = _amount(sell)*_amount(multiplier)-_amount(fee)
            for direction, ac, share in runs:
                ac, share = map(_amount, (ac, share))
                if direction == "in":
                    flow = Flow(share, ZERO, ac-share, ZERO, ac, ZERO)
                else:
                    flow = Flow(ZERO, share, ZERO, ac-share, ZERO, ac)
                result = account(stock, flow, buy, sell, eta_in, eta_out)
                if result is None:
                    raise ValueError("Unresolved stock or price")
                stock = result["stock"]
                for key in totals:
                    totals[key] += result[key]
            intervals.append({"start": datetime.fromtimestamp(stamp, NL).isoformat(),
                              **{k: float(_amount(q[k])) for k in ("charged","discharged","import","export")}})
        if any(row[k] < 0 for row in intervals for k in ("charged","discharged","import","export")):
            raise ValueError("Negative meter delta")
        end_soc = reading(series["soc"], b, 3600)
        if end_soc is None or not 0 <= end_soc <= 100:
            raise ValueError("Missing or invalid end SOC")
        report["days"][label] = {
            **{k: float(v) for k, v in totals.items()}, "intervals": intervals,
            "opening_cost": float(before.cost), "stock_cost": float(stock.cost),
            "stock_kwh": float(stock.energy), "observed_soc": end_soc,
            "estimated_soc": float(stock.energy)*100/fit["dc_full_out"],
            "coverage": coverage/(b-a), "mixed": mixed, "auxiliary_ac_kwh": auxiliary,
            "fallback_quarters": fallback, "fallback_kwh": fallback_kwh,
            "dc_in": dc_in, "dc_out": dc_out, "ac_in": ac_in, "ac_out": ac_out}
    return report
