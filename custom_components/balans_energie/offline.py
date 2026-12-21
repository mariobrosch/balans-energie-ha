"""Private offline replay for a prepared file under the HA config directory."""
import gzip
import json
from pathlib import Path

from .history import replay
from .mijnbatterij import drafts, simulate

FILE = "balans_energie_replay.json.gz"


def run_file(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing local replay input")
    with gzip.open(path) as stream:
        raw = stream.read(32*1024*1024+1)
    if len(raw) > 32*1024*1024:
        raise ValueError("Replay input too large")
    data = json.loads(raw)
    report = replay(data)
    ledger = {}
    for label, day in report["days"].items():
        messages = drafts(label, day)
        day["simulation"] = {key: simulate(ledger, key, body, day["coverage"])
                             for key, body in messages.items()}
        day["quarters"] = len(day.pop("intervals"))
    return report


def register_replay(hass):
    import probatio
    from homeassistant.core import SupportsResponse
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.service import async_register_admin_service
    from .const import DOMAIN

    async def preview_history(call):
        try:
            return await hass.async_add_executor_job(run_file, Path(hass.config.path(FILE)))
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError, EOFError,
                AttributeError, IndexError):
            raise HomeAssistantError("Check local replay data and coverage") from None

    async_register_admin_service(hass, DOMAIN, "preview_history", preview_history,
                                 schema=probatio.Schema({}), supports_response=SupportsResponse.ONLY)
