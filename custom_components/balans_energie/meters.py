"""Normalize optional HA readings without guessing a sensor's identity or sign."""
from decimal import Decimal, InvalidOperation

METERS = {
    "grid_power": "W", "battery_power": "W", "inverter_ac_power": "W", "solar_power": "W", "battery_soc": "%",
    "grid_import": "kWh", "grid_export": "kWh", "battery_charge": "kWh",
    "battery_discharge": "kWh", "solar_energy": "kWh",
}
INVERT = ("invert_grid_power", "invert_battery_power", "invert_inverter_ac_power")
SCALES = {("kW", "W"): 1000, ("Wh", "kWh"): Decimal("0.001")}


def readings(config, states, now):
    result = {}
    for key, unit in METERS.items():
        if not config.get(key):
            continue
        state = states.get(config[key])
        if not state or not 0 <= (now - state.last_reported).total_seconds() <= 600:
            continue
        value = normalize(key, state, config)
        if value is not None:
            result[key] = value
    return result


def normalize(key, state, config):
    unit = METERS[key]
    actual = state.attributes.get("unit_of_measurement")
    scale = 1 if actual == unit else SCALES.get((actual, unit))
    if not scale:
        return None
    try:
        value = Decimal(state.state) * scale
    except (InvalidOperation, TypeError):
        return None
    if not value.is_finite() or (unit == "%" and not 0 <= value <= 100):
        return None
    if value < 0 and key not in ("grid_power", "battery_power", "inverter_ac_power"):
        return None
    return float(-value if config.get("invert_" + key) else value)
