"""Calculate indicative results from a private, entry-specific meter feed."""
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from .finance import Flow, Stock, account
from .history import MIN_QUARTER_COVERAGE, NL, ZERO, _amount, capacity, day_bounds


def fit(rows, start, end):
    """Use complete days only. Reduce sensitivity to the counter reporting cadence."""
    first = max(start, end - 28*86400)
    samples = []
    for hours in (1, 2, 3):
        points = []
        for t in range(first, end+1, 3600*hours):
            r = rows.get(t-900, {})
            values = [r.get(k) for k in ("charged", "discharged", "soc")]
            if None not in values:
                points.append(values)
        try:
            samples.append(capacity(points))
        except ValueError:
            continue
    if len(samples) < 2:
        raise ValueError("Insufficient independent fits")
    full_in, full_out = map(median, zip(*samples))
    totals = {k: sum(q[k] for t,q in rows.items() if first <= t < end)
              for k in ("ac_in", "dc_in", "ac_out", "dc_out", "covered")}
    if totals["covered"] < .99*(end-first):
        raise ValueError("Insufficient power coverage")
    charge = totals["dc_in"]/totals["ac_in"]
    discharge = totals["ac_out"]/totals["dc_out"]
    if not (0 < charge <= 1 and 0 < discharge <= 1):
        raise ValueError("Invalid AC/DC balance")
    return full_in, full_out, charge, discharge


# BE Mijnbatterij all-in assumptions, in EUR/kWh.
# https://github.com/paqpaqpaq/be_mijnbatterij/blob/08b09a06d8539454a2403c0110ca0fbe78251fde/custom_components/be_mijnbatterij/calc.py
BE_ENERGY_TAX = {2025: Decimal("0.10154"), 2026: Decimal("0.09161"), 2027: Decimal("0.08802")}
BE_VAT_FACTOR = Decimal("1.21")
BE_SURCHARGE = Decimal("0.02")
BE_REEXPORT_FACTOR = Decimal("1.10")


def tariffs(terms, stamp, prices):
    label = datetime.fromtimestamp(stamp, NL).date().isoformat()
    term, = [v for v in terms if v["from"] <= label and
             (v.get("until") is None or label < v["until"])]
    buy, sell, source = prices
    if term.get("be_all_in"):
        year = int(label[:4])
        tax = BE_ENERGY_TAX.get(year)
        if tax is None:
            raise ValueError("No BE all-in tariff for this year")
        tax_with_vat = tax * BE_VAT_FACTOR
        export = None
        if sell is not None:
            if year >= 2027:
                export = _amount(sell) - BE_SURCHARGE / BE_VAT_FACTOR
            else:
                export = _amount(sell) * BE_VAT_FACTOR - BE_SURCHARGE
                if term.get("be_net_metering"):
                    export += tax_with_vat
        return (
            None if buy is None else _amount(buy) * BE_VAT_FACTOR + BE_SURCHARGE + tax_with_vat,
            export,
            source,
        )
    if term.get("reference"):
        source = "reference"
    if "import" in term:
        prices = []
        for quote, side in ((buy, "import"), (sell, "export")):
            tax, fee, vat = map(_amount, term[side])
            prices.append(None if quote is None else (_amount(quote)+tax+fee)*(1+vat/100))
        return *prices, source
    fee, multiplier = _amount(term["fee"]), _amount(term["multiplier"])
    return (None if buy is None else _amount(buy)*multiplier+fee,
            None if sell is None else _amount(sell)*multiplier-fee, source)


def monthly_tax_credit(rows, end, terms):
    """Estimate a credit through the latest measured quarter of its local month."""
    if not any(term.get("be_reexport_credit") for term in terms):
        return None
    day = datetime.fromtimestamp(end - 1, NL).date()
    tax = BE_ENERGY_TAX.get(day.year)
    if day.year < 2027 or tax is None:
        return None
    first = day.replace(day=1).isoformat()
    start, _ = day_bounds(first)
    last = day.isoformat()
    if not any(term.get("be_all_in") and term.get("be_reexport_credit")
               and term["from"] <= first
               and (term.get("until") is None or last < term["until"]) for term in terms):
        return None
    charged = exported = ZERO
    for stamp in range(start, end, 900):
        row = rows.get(stamp)
        if (row is None or row.get("covered", 0) < MIN_QUARTER_COVERAGE
                or "grid_charge" not in row or "battery_export" not in row):
            return None
        charged += _amount(row["grid_charge"])
        exported += _amount(row["battery_export"])
    volume = min(charged, exported * BE_REEXPORT_FACTOR)
    return dict(amount=float(volume * tax * BE_VAT_FACTOR), kwh=float(volume), month=first[:7],
                through=datetime.fromtimestamp(end, NL).isoformat())


def opening(rows, anchor, terms, eta, full):
    """Estimate only the unknown opening lot, then let its share run down."""
    expense = energy = ZERO
    for t, q in rows.items():
        if not anchor-172800 <= t < anchor or q["covered"] < 891 or not q.get("price"):
            continue
        buy, sell, _ = tariffs(terms, t, q["price"])
        if buy is None or sell is None:
            continue
        grid, total = _amount(q["grid_charge"]), _amount(q["ac_in"])
        expense += grid*buy + (total-grid)*sell
        energy += total
    if energy <= 0:
        raise ValueError("No replacement cost observations")
    energy_at_start = _amount(rows[anchor-900]["soc"])*_amount(full)/100
    return Stock(energy_at_start, energy_at_start*expense/energy/eta)


def replay_anchor(rows, start):
    anchor = max(start, day_bounds(
        (datetime.fromtimestamp(min(rows), NL).date()+timedelta(days=2)).isoformat())[0])
    if start-min(rows) >= 86400:
        anchor = start
    return anchor


def calculate(data, now, status=None, days=None, *, resume=None, fit_end=None):
    rows = {int(k):v for k,v in data["rows"].items()}
    anchor = replay_anchor(rows, data["anchor"])
    end = max(rows)+900
    freshness = data.get("expected_end", end) if (status or {}).get("measurement_gap") else end
    if not 0 <= now-freshness <= 2100 or not 0 <= now-data["generated"] <= 1800:
        raise ValueError("Stale measurements")
    measurement_end = end
    if status and status.get("measurement_gap"):
        measurement_end = min(measurement_end, status["measurement_gap"]["timestamp"])
    last_closed = day_bounds(datetime.fromtimestamp(measurement_end, NL).date().isoformat())[0]
    full_in, full_out, eta_in, eta_out = fit(rows, anchor, fit_end or last_closed)
    if resume is not None:
        anchor = resume
    end = measurement_end
    if status and status["missing_quarters"] and status["priced_until"] < end:
        # Never roll stock across an unpriced flow or present an incomplete daily profit.
        gap = datetime.fromtimestamp(status["priced_until"], NL)
        end = min(end, day_bounds(gap.date().isoformat())[0])
    if end <= anchor:
        raise ValueError("No complete priced interval")
    ratio = _amount(full_out)/_amount(full_in)
    initial = opening(rows, anchor, data["terms"], _amount(eta_in)*ratio, full_out)
    stock = initial
    remaining = Decimal(1)
    daily = []
    t = anchor
    while t < end:
        label = datetime.fromtimestamp(t, NL).date().isoformat()
        _, midnight = day_bounds(label)
        stop = min(end, midnight)
        block = [rows[k] for k in range(t, stop, 900)]
        sums = {k: sum(q[k] for q in block) for k in
                ("covered","ac_in","dc_in","ac_out","dc_out")}
        # Partial days use observed conversion where available.
        ci = sums["dc_in"]/sums["ac_in"] if sums["ac_in"] else eta_in
        co = sums["ac_out"]/sums["dc_out"] if sums["dc_out"] else eta_out
        ci = _amount(ci if 0 < ci <= 1 else eta_in)*ratio
        co = _amount(co if 0 < co <= 1 else eta_out)
        savings = trading = spent = released = ZERO
        estimated = 0
        reference = False
        grid_cost = ZERO
        grid_known = True
        opening_cost = stock.cost
        for stamp,q in zip(range(t,stop,900),block,strict=True):
            if q["covered"] < MIN_QUARTER_COVERAGE or not q.get("price"):
                raise ValueError("Missing interval")
            buy, sell, source = tariffs(data["terms"], stamp, q["price"])
            if (q["grid_in"] and buy is None) or (q["grid_out"] and sell is None):
                grid_known = False
            else:
                grid_cost += _amount(q["grid_in"])*(buy or ZERO) - _amount(q["grid_out"])*(sell or ZERO)
            estimated += int(source != "history")
            reference |= source == "reference"
            for side, energy, share in q["runs"]:
                ac, grid = _amount(energy), _amount(share)
                if side == "in":
                    flow = Flow(grid, ZERO, ac-grid, ZERO, ac, ZERO)
                elif side == "out":
                    flow = Flow(ZERO, grid, ZERO, ac-grid, ZERO, ac)
                else:
                    raise ValueError("Invalid direction")
                result = account(stock, flow, buy, sell, ci, co)
                if result is None:
                    raise ValueError("Insufficient inventory or missing price")
                if side == "out":
                    remaining *= result["stock"].energy / stock.energy
                stock = result["stock"]
                savings += result["savings"]
                trading += result["trading"]
                spent += result["charge_expense"] + result["foregone_export"]
                released += result["released_cost"]
        soc = block[-1]["soc"]
        if soc is None or not 0 <= soc <= 100:
            raise ValueError("Missing SOC")
        measured = _amount(soc)*_amount(full_out)/100
        delta = measured-stock.energy
        # Reconcile the energy at midnight; retain the full remaining book cost.
        if stop == midnight and measured > 0 and stock.energy > 0:
            stock = Stock(measured, stock.cost)
        day = dict(date=label, result=float(savings+trading), savings=float(savings),
                   trading=float(trading), spent=float(spent), released=float(released),
                   estimated=estimated, reference=reference, quarters=len(block), coverage=sums["covered"]/(stop-t),
                   observed_soc=soc, correction=float(delta), cost=float(stock.cost),
                   stock=float(stock.energy), complete=t==day_bounds(label)[0] and stop==midnight)
        day["charge_loss_kwh"] = max(0, sums["ac_in"] - sums["dc_in"])
        day["discharge_loss_kwh"] = max(0, sums["dc_out"] - sums["ac_out"])
        if all("standby_kwh" in q for q in block):
            day["standby_kwh"] = sum(q["standby_kwh"] for q in block)
        daily.append(day)
        if days is not None:
            days[label] = {k:day[k] for k in ("result","trading","savings","reference","complete","spent","released")}
            days[label].update(grid_cost=float(grid_cost) if grid_known else None,
                               stock_change=float(stock.cost-opening_cost),
                               charged=sums["dc_in"], discharged=sums["dc_out"])
        t = stop
    day = daily[-1]
    return {**day, **(status or {}), "stamp":end, "through":datetime.fromtimestamp(end, NL).isoformat(),
            "previous":daily[-2] if len(daily)>1 else None,
            "history": [{k:v[k] for k in ("date","result","estimated","quarters")}
                        for v in daily[-7:]],
            "eta_in":eta_in, "eta_out":eta_out, "cycle":eta_in*eta_out*float(ratio),
            "capacity":full_out, "opening_kwh":float(initial.energy),
            "opening_cost":float(initial.cost), "opening_share":float(remaining),
            "quality":"indicative"}


def priced_result(data, now, cache, history, archive=None, contract=None, provider=None):
    from .direct import attach_prices
    status = attach_prices(data, cache, history)
    rows = {int(key): row for key, row in data["rows"].items()}
    end = data.get("expected_end", status["meter_end"])
    anchor = replay_anchor(rows, data["anchor"])
    gaps = [timestamp for timestamp in range(anchor, end, 900)
            if rows.get(timestamp, {}).get("covered", 0) < MIN_QUARTER_COVERAGE
            or rows[timestamp].get("soc") is None]
    if gaps:
        timestamp = gaps[0]
        row = rows.get(timestamp, {})
        inputs = set(row.get("missing_inputs", data.get("gap_inputs", {}).get(timestamp, ())))
        if row and row.get("soc") is None:
            inputs.add("soc")
        status["measurement_gap"] = {
            "timestamp": timestamp,
            "quarter": datetime.fromtimestamp(timestamp, NL).isoformat(),
            "meters": [entity for role, entity in data.get("input_entities", {}).items()
                       if role in inputs],
        }
    unpriced = [t for t, row in rows.items() if anchor <= t < end and row["quality"] == "missing"]
    days = {}
    try:
        result = calculate(data, now, status, days)
    except ValueError:
        if not gaps and not unpriced:
            raise
        days.clear()
        result = status
    interruptions = gaps + unpriced
    if interruptions:
        # Keep the verified prefix and begin a separate estimate after the interruption.
        resume = max(interruptions) + 1800
        if resume < end:
            fit_end = day_bounds(datetime.fromtimestamp(min(interruptions), NL).date().isoformat())[0]
            resumed_days = {}
            recovered = {
                "missing_quarters": 0, "priced_until": end, "meter_end": end,
                "price_sources": status["price_sources"],
                "historical_missing_quarters": status["missing_quarters"],
                "resumed_at": datetime.fromtimestamp(resume, NL).isoformat(),
            }
            if gaps:
                recovered["historical_measurement_gap"] = status["measurement_gap"]
            try:
                resumed = calculate(data, now, recovered, resumed_days, resume=resume, fit_end=fit_end)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                pass
            else:
                days.update(resumed_days)
                result = resumed
    credit = monthly_tax_credit(rows, end, data["terms"])
    if credit is not None:
        result["monthly_tax_credit"] = credit
    if not days:
        return result
    start = contract or datetime.fromtimestamp(data["anchor"], NL).date().isoformat()
    result["contract_start"] = start
    result["periods"] = periods(days, data["rows"], status["meter_end"], archive, start, result, provider)
    return result


def periods(days, rows, end, archive=None, contract=None, report=None, provider=None):
    """Sum current Amsterdam calendar periods, retaining closed days beyond the feed."""
    from collections import Counter
    from datetime import date

    today = datetime.fromtimestamp(end-1, NL).date()
    year = today.isoformat()[:4]
    first = min(days)
    # Rebuild the entire mutable window including any newly unpriced days.
    resumed_date = (report or {}).get("resumed_at", "")[:10]
    retained = {k:v for k,v in (archive or {}).items()
                if (k < first or (k < resumed_date and k not in days))
                and (contract or k.startswith(year))}
    for key, row in rows.items():
        label = datetime.fromtimestamp(int(key), NL).date().isoformat()
        if label < first or label in retained or (not contract and not label.startswith(year)):
            continue
        record = days.setdefault(label, {})
        record.setdefault("counts", Counter())[row["quality"]] += 1
    current = {**retained, **{k:v for k,v in days.items() if contract or k.startswith(year)}}
    if archive is not None:
        archive.clear()
        archive.update({k:v for k,v in current.items() if v.get("complete")})
    if contract:
        current = {k:v for k,v in current.items() if k >= contract}
    if report is not None:
        valid_days = {k:v for k,v in sorted(current.items()) if "result" in v}
        report["contract_totals"] = {
            field:sum(v[field] for v in valid_days.values()) if valid_days and
            all(field in v for v in valid_days.values()) else None
            for field in ("result","trading","savings","spent")}
        report["trend"] = []
        cumulative = 0
        for label, v in valid_days.items():
            cumulative += v["result"]
            counts = v["counts"]
            report["trend"].append([label, round(v["result"],5), round(cumulative,5),
                                    bool(counts.get("provisional") or v["reference"])])
        report["trend"] = report["trend"][-31:]
        report["checks"] = compare_days(valid_days, provider or {})
    result = {}
    for key, start in (("day", today), ("month", today.replace(day=1)),
                       ("year", today.replace(day=1, month=1))):
        if contract:
            start = max(start, date.fromisoformat(contract))
        labels = sorted(k for k in current if start.isoformat() <= k <= today.isoformat())
        counts = Counter()
        for label in labels:
            counts.update(current[label]["counts"])
        valid = [k for k in labels if "result" in current[k]]
        sums = {field:sum(current[k][field] for k in valid) if valid else None
                for field in ("result","trading","savings")}
        result[key] = dict(**sums, counts=dict(counts), date=today.isoformat(),
                           first=min(valid, default=None), last=max(valid, default=None),
                           days=len(valid), expected=max(0,(today-start).days+1),
                           reference=any(current[k]["reference"] for k in valid))
    return result


def compare_days(days, provider):
    """Compare matching dates only. Whole-house savings have a different baseline."""
    checks = []
    for label in sorted(days.keys() & provider.keys())[-7:]:
        day, row = days[label], provider[label]
        if not day.get("complete") or "spent" not in day:
            continue
        def value(key):
            return float(row[key]) if row.get(key) is not None else None
        buy, sell = value("total_buy_eur"), value("total_sell_eur")
        net = buy-sell if buy is not None and sell is not None else None
        checks.append(dict(date=label, result=day["result"], trading=day["trading"],
                           savings=day["savings"], charged=day["charged"], discharged=day["discharged"],
                           provider_charged=value("battery_charged_kwh"),
                           provider_discharged=value("battery_discharged_kwh"),
                           spent=day["spent"], released=day["released"], stock_change=day["stock_change"],
                           grid_cost=day["grid_cost"], provider_net=net,
                           provider_fixed=value("savings_vs_fixed_eur"),
                           provider_trade_buy=value("trade_buy_eur"), provider_trade_sell=value("trade_sell_eur")))
    return checks
