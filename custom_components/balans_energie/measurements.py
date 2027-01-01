"""Build battery quarters from Home Assistant's Recorder."""
from datetime import datetime, timedelta, timezone

from .history import MIN_QUARTER_COVERAGE, NL, day_bounds, integrate, reading
from .meters import normalize

INPUTS = {
    "dc": "battery_power", "ac": "inverter_ac_power", "grid": "grid_power",
    "soc": "battery_soc", "charged": "battery_charge", "discharged": "battery_discharge",
}


def configured(data):
    meters = [data.get(key) for key in INPUTS.values()]
    return all(meters) and len(set(meters)) == len(meters)


def recorder_series(hass, config, start, end):
    from homeassistant.components.recorder.history import get_significant_states

    entities = [config[k] for k in INPUTS.values()]
    history = get_significant_states(
        hass, datetime.fromtimestamp(start, timezone.utc),
        datetime.fromtimestamp(end, timezone.utc), entities,
        include_start_time_state=False, significant_changes_only=False,
    )
    return {role: [(s.last_updated.timestamp(), normalize(key, s, config))
                   for s in history.get(config[key], [])] for role, key in INPUTS.items()}


def build_rows(series, start, end):
    rows = {}
    for stamp in range(start, end, 900):
        missing = set()
        totals, runs = integrate(series, stamp, stamp+900, missing=missing)
        if not totals["covered"] and not rows:
            continue
        rows[stamp] = dict(totals, runs=runs, **{
            key: reading(series[key], stamp+900, age)
            for key, age in (("soc", 3600), ("charged", 86400), ("discharged", 86400))
        })
        if totals["covered"] < MIN_QUARTER_COVERAGE:
            rows[stamp]["missing_inputs"] = sorted(missing)
    return rows


class RecorderMeasurements:
    def __init__(self, hass, entry, store):
        self.hass = hass
        self.entry = entry
        self.store = store
        self.rows = None

    async def read(self, now):
        from homeassistant.components.recorder import get_instance

        config = self.entry.data
        signature = {k: config.get(k) for k in (*INPUTS.values(), "invert_grid_power",
                                                 "invert_battery_power", "invert_inverter_ac_power")}
        if self.rows is None:
            saved = await self.store.async_load() or {}
            self.rows = {int(k):v for k,v in saved.get("rows", {}).items()
                         if saved.get("sensors") == signature}
        end = (int(now)-60)//900*900
        first = end-92*86400
        start = max(first, max(self.rows, default=end-7*86400+1800)-1800)
        if self.rows.get(end-900, {}).get("covered", 0) < 891:
            recorder = get_instance(self.hass)
            series = await recorder.async_add_executor_job(
                recorder_series, self.hass, config, start-86401, end+1)
            rows = await self.hass.async_add_executor_job(build_rows, series, start, end)
            self.rows = {k:v for k,v in self.rows.items() if first <= k < end}
            self.rows.update(rows)
            self.store.async_delay_save(lambda: {"sensors":signature, "rows":self.rows}, 5)
        if not self.rows:
            raise ValueError("Selected sensors have no recent Recorder data")
        earliest = datetime.fromtimestamp(min(self.rows), NL).date()+timedelta(days=2)
        contract = self.entry.options.get("contract_start")
        anchor = max(day_bounds(earliest.isoformat())[0], day_bounds(contract)[0] if contract else 0)
        if end <= anchor:
            raise ValueError("Insufficient Recorder history for opening inventory")
        terms = {"from":"0001-01-01", "until":None}
        for side in ("import", "export"):
            terms[side] = [config.get(f"{side}_{k}",0) for k in ("tax","fee","vat")]
        terms["be_all_in"] = self.entry.options.get("be_all_in", False)
        terms["be_reexport_credit"] = self.entry.options.get("be_reexport_credit", False)
        terms["be_net_metering"] = self.entry.options.get("be_net_metering", True)
        terms["reference"] = not terms["be_all_in"] and not any(terms["import"]+terms["export"])
        # Older cache entries carry only joint coverage, so inspect the first
        # affected quarter in Recorder once to find its contributing sensors.
        gap = next((stamp for stamp in range(anchor, end, 900)
                    if self.rows.get(stamp, {}).get("covered", 0) < MIN_QUARTER_COVERAGE), None)
        gap_inputs = {}
        if gap is not None and "missing_inputs" not in self.rows.get(gap, {}):
            recorder = get_instance(self.hass)
            series = await recorder.async_add_executor_job(
                recorder_series, self.hass, config, gap-90, gap+900)
            missing = set()
            integrate(series, gap, gap+900, missing=missing)
            gap_inputs[gap] = sorted(missing)
            if gap in self.rows:
                self.rows[gap]["missing_inputs"] = gap_inputs[gap]
                self.store.async_delay_save(lambda: {"sensors":signature, "rows":self.rows}, 5)
        return dict(generated=now, rows={str(k):v.copy() for k,v in self.rows.items()},
                    terms=[terms], anchor=anchor, expected_end=end, gap_inputs=gap_inputs,
                    input_entities={role:config[key] for role,key in INPUTS.items()})
