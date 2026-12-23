"""One shared poll for all price sensors."""
import asyncio
from datetime import datetime, timedelta
import logging
from hashlib import sha256

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from homeassistant.util import dt as dt_util

from . import epex, market as market_model
from .tenergy import URL, combined, market, activations, quarter_estimates
from .dashboard import dashboard_values
from .meters import readings
from .const import DOMAIN
from .prices import PriceError

_LOGGER = logging.getLogger(__name__)


class BalansEnergieCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, client):
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN,
            update_interval=timedelta(seconds=60),
        )
        self.client = client
        self._failures = 0
        self._retry_at = 0.0
        self._compare_after = 0.0
        self.values = {}
        self._market = ({}, {})
        self._signals = {}
        self._next_market = 0.0
        self._spot = {}
        self._next_spot = 0.0
        self._store = None
        self._scope = None
        self._history = None

    async def _record_market(self, now):
        snapshot = self.client.market_snapshot
        if not isinstance(snapshot, tuple) or not snapshot[0]:
            return
        installation = self.client.installation
        if not installation:
            return
        scope = sha256(installation.encode()).hexdigest()[:16]
        if self._scope != scope:
            key = f"{DOMAIN}.market.{self.config_entry.entry_id}.{scope}"
            store = Store(self.hass, 1, key, private=True)
            self._history = None
            self._history = await store.async_load() or {}
            self._scope, self._store = scope, store
        updated = market_model.archive(self._history, snapshot, now)
        if updated != self._history:
            self._history = updated
            self._store.async_delay_save(lambda: updated, 10)


    async def _refresh_spot(self):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .prices import retry_after_seconds

        clock = self.hass.loop.time()
        if clock < self._next_spot:
            return
        self._next_spot = clock + 900
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(epex.URL, params=epex.query(dt_util.utcnow()),
                                   timeout=10, allow_redirects=False) as response:
                if response.status != 200:
                    self._next_spot = clock + max(
                        900, retry_after_seconds(response.headers.get("Retry-After"))
                    )
                    return
                prices = epex.parse_prices(await response.json())
            if prices:
                cutoff = int(dt_util.utcnow().timestamp()) - 86400
                self._spot = {k: v for k, v in self._spot.items() if k >= cutoff}
                self._spot.update(prices)
        except (ClientError, OSError, TimeoutError, ValueError, TypeError,
                KeyError, AttributeError, ArithmeticError):
            _LOGGER.debug("Energy-Charts unavailable, retaining cached quarters")


    async def _refresh_market(self):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from .prices import retry_after_seconds

        clock = self.hass.loop.time()
        if clock < self._next_market:
            return
        self._next_market = clock + 300
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(URL, timeout=10, allow_redirects=False) as response:
                if response.status != 200:
                    self._next_market = clock + max(
                        300, retry_after_seconds(response.headers.get("Retry-After"))
                    )
                    return
                html = await response.text(encoding="utf-8-sig")
            self._market = await self.hass.async_add_executor_job(market, html)
            now = int(dt_util.utcnow().timestamp())
            self._signals = {t:v for t,v in self._signals.items() if t >= now-86400}
            self._signals.update(await self.hass.async_add_executor_job(activations, html, now))
        except (ClientError, OSError, TimeoutError, ValueError, TypeError,
                KeyError, AttributeError, ArithmeticError):
            _LOGGER.debug("Tenergy unavailable, retaining cached minutes")

    async def _async_update_data(self):
        await asyncio.gather(self._refresh_market(), self._refresh_spot())
        self._public_values(dt_util.utcnow())
        self.values["meters"] = readings(self.config_entry.data, self.hass.states, dt_util.utcnow())
        if self.hass.loop.time() < self._retry_at:
            raise UpdateFailed("Waiting before next price request")
        try:
            prices = await self.client.async_get_prices()
            now = dt_util.utcnow()
            try:
                await self._record_market(now)
            except (OSError, ValueError, TypeError, KeyError, HomeAssistantError):
                _LOGGER.warning("Market history unavailable")
            self._select(prices, now)
            self.values["last_update"] = now
            self._failures = 0
            return prices
        except PriceError as error:
            if error.reason == "invalid_auth":
                raise ConfigEntryAuthFailed("Dashboard login required") from None
            if error.reason == "rate_limited":
                from .prices import retry_after_seconds
                self._retry_at = self.hass.loop.time() + retry_after_seconds(error.retry_after)
            else:
                self._backoff()
            raise UpdateFailed(f"Price source: {error.reason}") from None
        except (ClientError, OSError, TimeoutError, ValueError):
            self._backoff()
            raise UpdateFailed("Cannot read price source") from None

    def _public_values(self, now):
        public = dashboard_values((), now)
        public.update(combined(public, self._market, now))
        epex.select(public, self._spot, now, {})
        for key in ("epex_price", "epex_history", "epex_tomorrow", "epex_forecast",
                    "epex_next_24h", "epex_next_24h_prices",
                    "indicative_export", "feed_at", "selected_start"):
            self.values[key] = public[key]

    def _select(self, prices, now):
        self.values = dashboard_values(prices, now, self.values.get("latest"))
        self.values["meters"] = readings(self.config_entry.data, self.hass.states, now)
        self.values.update(combined(self.values, self._market, now))
        epex.select(self.values, self._spot, now, self.config_entry.data)
        self.values.update(market_model.archive_summary(self._history or {}))
        snapshot = self.client.market_snapshot
        if isinstance(snapshot, tuple):
            self.values.update(market_model.select(snapshot, now, self._market, self.values["epex_price"]))

    @callback
    def start_clock(self):
        """Switch cached quarters independently of HTTP polling."""
        self._schedule_boundary(dt_util.utcnow())
        self.config_entry.async_on_unload(self._stop_clock)

    @callback
    def _stop_clock(self):
        self._cancel_boundary()

    @callback
    def _schedule_boundary(self, now):
        start = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
        self._cancel_boundary = async_track_point_in_utc_time(
            self.hass, self._boundary, start + timedelta(minutes=15)
        )

    @callback
    def _boundary(self, now):
        self._schedule_boundary(now)
        if self.last_update_success and self.data is not None:
            last = self.values["last_update"]
            self._select(self.data, now)
            self.values["last_update"] = last
        else:
            self._public_values(now)
        self.async_update_listeners()

    def _backoff(self):
        delay = min(900, 60 * 2 ** min(self._failures, 4))
        self._failures += 1
        self._retry_at = self.hass.loop.time() + delay

    async def async_compare_prices(self, installation=None):
        """Manually compare the last successful poll with the sync endpoint."""
        from homeassistant.exceptions import HomeAssistantError
        from .prices import retry_after_seconds

        clock = self.hass.loop.time()
        if not self.last_update_success or clock < max(self._retry_at, self._compare_after):
            raise HomeAssistantError("Wait for the next successful poll")
        self._compare_after = clock + 60
        try:
            result = await self.client.async_compare(dt_util.utcnow(), self.data, installation)
            result["snapshot_received"] = self.values["last_update"].isoformat()
            return result
        except PriceError as exc:
            if exc.reason == "rate_limited":
                self._retry_at = self.hass.loop.time() + retry_after_seconds(exc.retry_after)
            return {"sync": exc.reason}
        except (ClientError, OSError, ValueError, ArithmeticError):
            return {"sync": "unavailable"}


class SummaryCoordinator(DataUpdateCoordinator):
    """Poll separately so a failed summary never interrupts quarter updates."""

    def __init__(self, hass, entry, client):
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_summary",
            update_interval=timedelta(minutes=5),
        )
        self.client = client
        self._retry_at = 0.0

    async def _async_update_data(self):
        if self.hass.loop.time() < self._retry_at:
            raise UpdateFailed("Waiting before next summary request")
        try:
            return await self.client.async_get_summary()
        except PriceError as error:
            if error.reason == "rate_limited":
                from .prices import retry_after_seconds
                self._retry_at = self.hass.loop.time() + retry_after_seconds(error.retry_after)
            raise UpdateFailed(f"Dashboard summary: {error.reason}") from None
        except (ClientError, OSError, TimeoutError, ValueError, ArithmeticError):
            raise UpdateFailed("Cannot read dashboard summary") from None
        finally:
            self._persist_installation()

    def _persist_installation(self):
        entry = self.config_entry
        installation = self.client.installation
        if not installation or entry.data.get("installation"):
            return
        entries = self.hass.config_entries
        entries.async_update_entry(entry, data={**entry.data, "installation": installation})
        # Initial sensor setup already reads the updated entry. An existing
        # setup needs one reload to pick up the installation-specific meter feed.
        if entry.state is ConfigEntryState.LOADED:
            entries.async_schedule_reload(entry.entry_id)


class ResultsCoordinator(DataUpdateCoordinator):
    """Keep provider totals off the fast poll and retry only on a later refresh."""

    def __init__(self, hass, entry, client):
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_results",
                         update_interval=timedelta(hours=2))
        self.client = client
        self._retry_at = 0.0
        self._next_public = 0.0
        self.latest_prices = None
        self.closed_days = {}

    async def _compare_settlement(self, period):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from . import settlement
        from .prices import retry_after_seconds

        clock = self.hass.loop.time()
        if clock < self._next_public:
            return {}
        self._next_public = clock + 3600
        session = async_get_clientsession(self.hass)
        async with session.get(settlement.URL, params=settlement.query(period),
                               timeout=12, allow_redirects=False) as response:
            if response.status != 200:
                self._next_public = clock + max(
                    3600, retry_after_seconds(response.headers.get("Retry-After")))
                return {}
            html = await response.text()
        prices = await self.hass.async_add_executor_job(settlement.parse, html, period)
        bare = await self.client.async_results("day", period, bare=True)
        from .direct import provider_day
        audit = settlement.compare(prices, bare, period)
        self.latest_prices = (period, provider_day(bare, period), _table(prices), dt_util.utcnow().timestamp())
        return audit

    async def _async_update_data(self):
        from .prices import retry_after_seconds
        from .results import NL, day_audit, provider_results

        if self.hass.loop.time() < self._retry_at:
            raise UpdateFailed("Waiting for provider")
        today = dt_util.utcnow().astimezone(NL).date()
        values = {}
        periods = [("month", today.strftime("%Y-%m")), ("year", str(today.year))]
        if not self.client.installation:
            return {}
        for interval, period in periods:
            try:
                payload = await self.client.async_results(interval, period)
                if payload is None:
                    continue
                if interval == "day":
                    values["provider_day"].update(day_audit(payload, period))
                    values["provider_day"].update(await self._compare_settlement(period))
                else:
                    values.update(provider_results(payload, interval, period, today))
                    if interval == "month":
                        from .results import metrics
                        self.closed_days = {r["date"]:metrics(r) for r in payload["series"]
                                            if r.get("status") == "complete"}
                    if interval == "month" and "provider_day" in values:
                        periods.append(("day", values["provider_day"]["period"]))
            except PriceError as error:
                if error.reason == "rate_limited":
                    self._retry_at = self.hass.loop.time() + retry_after_seconds(error.retry_after)
                    break
                if error.reason == "invalid_auth":
                    break
                _LOGGER.debug("Provider period unavailable")
            except (ClientError, OSError, TimeoutError, ValueError, TypeError, KeyError,
                    AttributeError, ArithmeticError):
                _LOGGER.debug("Unable to read provider period")
        return values


def _table(prices):
    return {str(int(dt.timestamp())): [float(buy), float(sell)]
            for dt, (buy, sell) in prices.items()}


class BatteryCoordinator(DataUpdateCoordinator):
    """Reuse the account session and a separate public session, never the meter feed for prices."""

    def __init__(self, hass, entry, scope, results):
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_battery",
                         update_interval=timedelta(minutes=3))
        from .measurements import RecorderMeasurements
        self.measurements = RecorderMeasurements(
            hass, entry, Store(hass, 1, f"{DOMAIN}.measurements.{scope}", private=True))
        self.results = results
        from .sharing import Sharing
        self.market = entry.runtime_data
        self.market.battery = self
        self.totals_store = Store(hass, 1, "balans_energie.totals." + scope, private=True)
        self.totals = None
        self.sharing = Sharing(hass, entry, scope)
        self.cache = None
        self.store = Store(hass, 1, f"{DOMAIN}.direct.{scope}", private=True)
        self._pause = {}

    async def _fetch(self, source, label):
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        from . import settlement
        from .direct import provider_day
        if source == "Balans":
            payload = await self.results.client.async_results("day", label, bare=True)
            return provider_day(payload, label)
        session = async_get_clientsession(self.hass)
        async with session.get(settlement.URL, params=settlement.query(label),
                               timeout=15, allow_redirects=False) as response:
            if response.status in (429, 503):
                raise PriceError("rate_limited", response.headers.get("Retry-After"))
            if response.status != 200:
                raise ValueError("No public table")
            html = await response.text()
        return _table(await self.hass.async_add_executor_job(settlement.parse, html, label, True))

    async def _sync(self, data, now):
        from .results import NL
        from .prices import retry_after_seconds

        if self.cache is None:
            self.cache = await self.store.async_load() or {}
        today = datetime.fromtimestamp(now, NL).date()
        start = datetime.fromtimestamp(min(map(int, data["rows"])), NL).date()
        anchor = datetime.fromtimestamp(data["anchor"], NL).date()
        if (today-start).days > 94 or start > today:
            raise ValueError("Invalid meter window")
        self.cache = {k:v for k,v in self.cache.items() if k >= start.isoformat()}
        changed = False
        for q, pair, quality in quarter_estimates(self.market._market, self.market._signals, now):
            date = datetime.fromtimestamp(q, NL).date()
            if date < anchor:
                continue
            day = self.cache.setdefault(date.isoformat(), {})
            quotes = day.setdefault("Tenergy", {})
            ranks = day.setdefault("Tenergy_quality", {})
            key = str(q)
            if quality >= ranks.get(key, []) and (quotes.get(key) != pair or ranks.get(key) != quality):
                quotes[key], ranks[key] = pair, quality
                changed = True
        latest = self.results.latest_prices
        if latest:
            label, provider, public, checked = latest
            day = self.cache.setdefault(label, {})
            for name, table in (("Balans",provider), ("TenneT",public)):
                if day.get(name+"_checked",0) < checked:
                    day.update({name:table, name+"_checked":checked, name+"_due":checked+7200})
        from .history import day_bounds
        requests = 0
        for age in range(0, (today-start).days+1):
            date = today-timedelta(days=age)
            label = date.isoformat()
            day = self.cache.setdefault(label, {})
            for source in ("TenneT", "Balans"):
                if source == "Balans":
                    if date < anchor or age == 0:
                        continue
                    if self.hass.loop.time() < max(self.results._retry_at, self.market._retry_at):
                        continue
                if now < max(day.get(source+"_due",0), self._pause.get(source,0)):
                    continue
                if requests >= 10:
                    break
                if requests:
                    await asyncio.sleep(1.5)
                requests += 1
                # Poll unpublished days without waiting for the two-hour month summary.
                retry = 900 if source == "TenneT" else 1800
                day[source+"_due"] = now + (retry if age <= 3 else 3600)
                try:
                    table = await self._fetch(source,label)
                except PriceError as exc:
                    if exc.reason == "rate_limited":
                        delay = retry_after_seconds(exc.retry_after)
                        self._pause[source] = now+max(900, delay)
                        if source == "Balans":
                            self.results._retry_at = self.hass.loop.time()+delay
                    elif exc.reason == "invalid_auth":
                        self._pause[source] = now+3600
                    elif age > 3:
                        day[source+"_due"] = now+21600
                except (ClientError, OSError, TimeoutError, ValueError, TypeError, KeyError,
                        AttributeError, ArithmeticError):
                    _LOGGER.debug("Direct %s quarter prices not available for %s", source, label)
                else:
                    if source == "TenneT":
                        table = {k:v for k,v in table.items() if int(k)+900 <= now}
                        day.setdefault(source, {}).update(table)
                        start_ts, end_ts = day_bounds(label)
                        if len(table) < (end_ts-start_ts)//900:
                            continue
                    day.update({source:table, source+"_checked":now,
                                source+"_due":now+(21600 if age <= 7 else 604800)})
        if requests or latest or changed:
            self.store.async_delay_save(lambda: self.cache, 5)

    async def _async_update_data(self):
        from .battery import priced_result
        try:
            now = dt_util.utcnow().timestamp()
            data = await self.measurements.read(now)
            await self._sync(data, now)
            if self.totals is None:
                self.totals = await self.totals_store.async_load() or {}
            totals = self.totals.copy()
            jobs = {} if self.sharing.mode in ("offline", "sync") else None
            result = await self.hass.async_add_executor_job(
                priced_result, data, now, self.cache, self.market._history or {}, jobs, totals,
                self.config_entry.options.get("contract_start"), self.results.closed_days)
            if totals != self.totals:
                self.totals = totals
                self.totals_store.async_delay_save(lambda: self.totals, 5)
            sharing = self.sharing
            result.update(sharing.prepare(jobs))
            if sharing.mode == "sync" and (not sharing.task or sharing.task.done()):
                sharing.task = self.config_entry.async_create_background_task(
                    self.hass, self._publish(), "Mijnbatterij sync", eager_start=False)
            return result
        except (ValueError, KeyError, TypeError, ArithmeticError, OSError, EOFError,
                AttributeError, IndexError):
            raise UpdateFailed("Direct battery prices or measurements incomplete") from None

    async def _publish(self):
        await self.sharing.run()
        if self.data:
            self.data.update(self.sharing.status)
            self.async_update_listeners()
