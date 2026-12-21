"""Optional Mijnbatterij adapter. Only explicitly activated sync can use HTTP."""
import asyncio
from datetime import datetime, timedelta
from hashlib import sha256
import json
from time import time

from aiohttp import ClientError
from homeassistant.helpers.storage import Store

from .history import NL
from .mijnbatterij import simulate
from .prices import retry_after_seconds


DAILY = "/api/results/daily"
LIVE = "/api/live"


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


class Refused(Exception):
    """A safe status code, never a remote response or credential."""


class Sharing:
    def __init__(self, hass, entry, scope):
        self.hass, self.entry = hass, entry
        self.options = dict(entry.options)
        self.mode = self.options.get("mb_mode", "off")
        self.lock = asyncio.Lock()
        self.store = Store(hass, 1, "balans_energie.mb." + scope, private=True)
        self.state = None
        self.jobs = {}
        self.task = None
        self.preview = None
        self.status = {"mijnbatterij": self.mode, "sync_status": self.mode, "uploaded": False}

    def allowed(self):
        return (self.mode == "sync" and self.options.get("api_key")
                and self.options == dict(self.entry.options)
                and self.options.get("mb_installation") == self.entry.data.get("installation")
                and self.entry.data.get("installation")
                and not self.hass.config_entries.async_entries("be_mijnbatterij"))

    async def request(self, path, body=None, label=None):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        if not self.allowed() or path not in (LIVE, DAILY):
            raise Refused("blocked")
        if body is not None and ("test" in body or body.get("invalid") is not False):
            raise Refused("invalid")
        headers = {"Authorization": "Bearer " + self.options["api_key"],
                   "Accept": "application/json"}
        session = async_get_clientsession(self.hass)
        async with session.request("GET" if body is None else "POST",
                                   "https://api.mijnbatterij.nl" + path,
                                   params={"from":label,"to":label} if label else None,
                                   headers=headers, json=body, timeout=12,
                                   allow_redirects=False) as response:
            if response.status == 429:
                self.state["retry"] = time()+max(900, retry_after_seconds(response.headers.get("Retry-After")))
                raise Refused("rate_limited")
            if response.status in (401, 403):
                self.state["retry"] = time()+3600
                raise Refused("auth_error")
            if not 200 <= response.status < 300:
                raise Refused("http_error")
            if body is not None:
                return
            data = await response.json()
            rows = data.get("results") if isinstance(data, dict) else data
            if not isinstance(rows, list) or len(rows) > 1:
                raise Refused("unexpected_response")
            if rows and (not isinstance(rows[0], dict) or str(rows[0].get("date"))[:10] != label):
                raise Refused("unexpected_response")
            return rows[0] if rows else None

    def prepare(self, jobs):
        self.jobs = jobs or {}
        if self.mode == "offline":
            ledger = {}
            for path, body, coverage, _, _ in self.jobs.values():
                simulate(ledger, path, body, coverage)
            self.status.update(simulated=len(ledger), sync_status="local_preview")
        return self.status.copy()

    async def load(self):
        if self.state is None:
            key_id = digest(self.options.get("api_key"))
            saved = await self.store.async_load() or {}
            self.state = saved if saved.get("account") == key_id else {"account": key_id, "sent": {}}
        if time() < self.state.get("retry", 0):
            raise Refused("waiting")

    def payload(self, label):
        path, draft, coverage, estimated, reference = self.jobs[label]
        if coverage < .99 or coverage > 1 or reference:
            raise Refused("insufficient_quality")
        body = {k:v for k,v in draft.items() if k != "test"}
        body["invalid"] = False
        if path == DAILY:
            body["note"] = f"Balans Energie HA · indicatief · {estimated} voorlopige kwartieren"
        return path, body, [estimated, -coverage]

    async def deliver(self, label, manual=False, expected=None):
        path, body, quality = self.payload(label)
        key = label if path == DAILY else "live"
        old = self.state["sent"].get(key)
        fingerprint = digest(body)
        if old and old["hash"] == fingerprint:
            return "duplicate"
        if path == DAILY:
            if old and (any(a > b for a,b in zip(quality, old["quality"])) or
                        (not manual and (not self.options.get("corrections") or quality == old["quality"]))):
                return "protected"
            remote = await self.request(DAILY, label=label)
            if manual and digest(remote) != expected:
                raise Refused("changed")
            if remote is not None:
                if not old or any(remote.get(k) != v for k,v in old["check"].items()):
                    return "protected"
            elif old:
                return "protected"
        elif manual or not 0 <= time()-datetime.fromisoformat(body["timestamp"]).timestamp() <= 2100:
            return "stale"
        await self.request(path, body)
        check = {k:body[k] for k in ("note", "batteryResult", "batterySavings",
                                      "chargedToday", "dischargedToday") if k in body}
        self.state["sent"][key] = {"hash": fingerprint, "quality": quality, "check": check}
        self.state["last"] = datetime.now(NL).isoformat()
        await self.store.async_save(self.state)
        self.status.update(uploaded=True, last_upload=self.state["last"])
        return "sent"

    async def run(self, label=None, token=None):
        async with self.lock:
            try:
                return await self.process(label, token)
            except Refused as exc:
                error = str(exc)
            except (ClientError, TimeoutError, OSError, TypeError, ValueError, KeyError):
                error = "connection_error"
            self.status.update(sync_status=error, last_error=error)
            if self.state is not None and error not in ("waiting", "changed", "insufficient_quality"):
                self.state["retry"] = max(time()+300, self.state.get("retry", 0))
                await self.store.async_save(self.state)
            return {"status": error}

    async def process(self, label, token):
        if self.mode not in ("offline", "sync"):
            return {"status":"off"}
        if self.mode == "sync":
            if not self.allowed():
                raise Refused("blocked")
            await self.load()
            self.status.update(last_upload=self.state.get("last"), last_error=None)
        if label is not None:
            if label not in self.jobs or self.jobs[label][0] != DAILY:
                return {"status":"no_closed_day"}
            _, draft, coverage, estimated, reference = self.jobs[label]
            if token:
                preview, self.preview = self.preview, None
                if not preview or preview[:3] != (label, token, digest(self.jobs[label])) or time() > preview[3]:
                    raise Refused("changed")
                if self.mode == "offline":
                    return {"status":"local_preview", "uploaded":False}
                result = await self.deliver(label, True, preview[4])
                self.status["sync_status"] = result
                return {"status":result}
            remote = await self.request(DAILY, label=label) if self.mode == "sync" else None
            from secrets import token_hex
            token = token_hex(16)
            self.preview = (label, token, digest(self.jobs[label]), time()+600, digest(remote))
            fields = ("batteryResult", "batterySavings", "chargedToday", "dischargedToday")
            return {"status":"preview", "mode":self.mode, "date":label, "coverage":coverage,
                    "estimated":estimated, "reference":reference, "token":token,
                    "differences":{k:{"local":draft[k], "remote":(remote or {}).get(k)} for k in fields}}
        if self.mode != "sync" or not self.options.get("automatic"):
            self.status["sync_status"] = "manual"
            return {"status":"manual"}
        today = datetime.now(NL).date().isoformat()
        results = []
        for day in sorted(self.jobs, reverse=True):
            yesterday = (datetime.now(NL).date() - timedelta(days=1)).isoformat()
            if day < yesterday and day not in self.state["sent"]:
                continue
            if day < self.options["mb_since"] or day > today:
                continue
            path = self.jobs[day][0]
            if path == LIVE and day != today:
                continue
            try:
                outcome = await self.deliver(day)
            except Refused as exc:
                if str(exc) != "insufficient_quality":
                    raise
                outcome = str(exc)
            if outcome != "duplicate":
                results.append(outcome)
            if results.count("sent") >= 3:
                break
        self.status["sync_status"] = ", ".join(sorted(set(results))) or "up_to_date"
        return self.status.copy()


def register_history(hass):
    import probatio
    from homeassistant.core import SupportsResponse
    from homeassistant.helpers.service import async_register_admin_service
    from .const import DOMAIN

    async def action(call):
        entry = hass.config_entries.async_get_entry(call.data["entry_id"])
        battery = getattr(getattr(entry, "runtime_data", None), "battery", None)
        if not entry or entry.domain != DOMAIN or not battery or not battery.last_update_success:
            return {"status":"no_data"}
        token = call.data.get("token")
        if bool(token) != call.data.get("confirm", False):
            return {"status":"confirmation_required"}
        result = await battery.sharing.run(call.data["date"], token)
        if battery.data:
            battery.data.update(battery.sharing.status)
            battery.async_update_listeners()
        return result

    async_register_admin_service(hass, DOMAIN, "mijnbatterij_day", action,
        schema=probatio.Schema({probatio.Required("entry_id"):str, probatio.Required("date"):str,
                                probatio.Optional("token"):str, probatio.Optional("confirm"):bool}),
        supports_response=SupportsResponse.ONLY)
