"""Run from a disposable HA config with only the sanitized local fixture."""
import asyncio
import gzip
import json
from pathlib import Path
import sys

attempts = []


def block_network(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.sendmsg"):
        attempts.append(event)
        raise PermissionError("Offline rehearsal")


sys.addaudithook(block_network)
from homeassistant.core import HomeAssistant
from custom_components.balans_energie.offline import FILE, register_replay
from custom_components.balans_energie.history import day_bounds, integrate, reading, replay
from custom_components.balans_energie.mijnbatterij import drafts, simulate


async def main():
    hass = HomeAssistant(str(Path.cwd()))
    try:
        register_replay(hass)
        result = await hass.services.async_call("balans_energie", "preview_history", {},
                                                blocking=True, return_response=True)
        assert not result["uploaded"]
        return result
    finally:
        await hass.async_stop()


report = asyncio.run(main())
data = json.load(gzip.open(FILE))
fit = report["calibration"]
end = day_bounds(max(data["days"]))[1]
hold, _ = integrate(data["series"], end, end+86400)
soc = data["series"]["soc"]
observed = reading(soc, end, 3600)
expected = observed + 100*(hold["dc_in"]/fit["dc_full_in"]-hold["dc_out"]/fit["dc_full_out"])
report["holdout"] = dict(start_soc=observed, expected_soc=expected,
                         end_soc=reading(soc, end+86400, 3600), **hold)
# Sensitivity is linear in initial carrying cost for fixed energy flows.
alternate = replay(data, report["opening_rate"]+0.01)
for label, day in report["days"].items():
    alt = alternate["days"][label]
    day["change_per_cent"] = alt["result"]-day["result"]
    assert abs(day["result"]-day["savings"]-day["trading"]) < 1e-8
    assert abs(day["opening_cost"]+day["charge_expense"]+day["foregone_export"]
               -day["released_cost"]-day["stock_cost"]) < 1e-8
    ledger = {}
    for path, body in drafts(label, alt).items():
        assert simulate(ledger, path, body, alt["coverage"]) == "new_preview"
        assert simulate(json.loads(json.dumps(ledger)), path, body, alt["coverage"]) == "duplicate"
assert not attempts
report["network_attempts"] = len(attempts)
print(json.dumps(report, indent=2, allow_nan=False))
