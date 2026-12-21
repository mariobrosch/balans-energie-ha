"""Read-only dashboard client with a private, in-memory cookie jar."""
import json
import re
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from aiohttp import ClientTimeout

from .const import REQUEST_TIMEOUT
from .dashboard import parse_snapshot, parse_quarter_updates
from .prices import PriceError
from .market import observations

ORIGIN = "https://dashboard.balansenergie.nl"
LOGIN = ORIGIN + "/accounts/login/"
PRICES = ORIGIN + "/customer/current-prices/api/"
TIMEOUT = ClientTimeout(total=REQUEST_TIMEOUT)


class LoginForm(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and fields.get("name") == "csrfmiddlewaretoken":
            self.token = fields.get("value")


class InstallationLinks(HTMLParser):
    """Recognize only direct dashboard links in the customer index."""

    def __init__(self):
        super().__init__()
        self.candidates = set()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            match = re.fullmatch(r"/customer/([a-zA-Z0-9_-]+)/?", dict(attrs).get("href") or "")
            if match and match[1] != "account":
                self.candidates.add(match[1])


def check_status(response):
    if response.status == 429 or (response.status == 503 and "Retry-After" in response.headers):
        raise PriceError("rate_limited", response.headers.get("Retry-After"))
    if response.status in (401, 403):
        raise PriceError("invalid_auth")
    if response.status != 200:
        raise PriceError("http_error")


class DashboardClient:
    def __init__(self, session, email, password, installation=None):
        self.session = session
        self.email = email
        self._password = password
        self._authenticated = False
        self.revision = None
        self.market_snapshot = (None, {})
        self._configured_installation = installation
        self.installation = installation

    async def _login(self):
        self.session.cookie_jar.clear()
        async with self.session.get(LOGIN, timeout=TIMEOUT, allow_redirects=False) as response:
            check_status(response)
            form = LoginForm()
            form.feed(await response.text())
            if not form.token:
                raise PriceError("invalid_form")
        async with self.session.post(
            LOGIN, timeout=TIMEOUT, allow_redirects=False,
            headers={"Origin": ORIGIN, "Referer": LOGIN},
            data={"username": self.email, "password": self._password,
                  "csrfmiddlewaretoken": form.token},
        ) as response:
            if response.status not in (302, 303):
                check_status(response)
                raise PriceError("invalid_auth")

            path = urlsplit(response.headers.get("Location", "")).path
            match = re.fullmatch(r"/customer/([a-zA-Z0-9_-]+)/?", path)
            self.installation = self._configured_installation or (match[1] if match else None)

    async def _snapshot(self):
        async with self.session.get(PRICES, timeout=TIMEOUT, allow_redirects=False) as response:
            if response.status in (302, 303):
                target = urlsplit(urljoin(PRICES, response.headers.get("Location", "")))
                if target._replace(query="", fragment="").geturl() == LOGIN:
                    return None
            if response.status == 401:
                return None
            check_status(response)
            if response.content_type == "text/html":
                form = LoginForm()
                form.feed(await response.text())
                if form.token:
                    return None
            if response.content_type != "application/json":
                raise PriceError("invalid_prices")
            try:
                payload = json.loads(await response.text(), parse_float=Decimal)
                if not isinstance(payload, dict) or "prices" not in payload:
                    raise ValueError
                rows = parse_snapshot(payload)
                self.market_snapshot = observations(payload)
                self.revision = payload.get("priceRevision")
                return rows
            except (ValueError, ArithmeticError):
                raise PriceError("invalid_prices") from None

    async def async_get_prices(self):
        if self._authenticated:
            rows = await self._snapshot()
            if rows is not None:
                return rows
        self._authenticated = False
        await self._login()
        rows = await self._snapshot()
        if rows is None:
            raise PriceError("invalid_auth")
        self._authenticated = True
        return rows

    async def async_compare(self, now, snapshot, installation=None):
        """One read-only sync request. Never apply partial data to the snapshot."""
        params = {"start": str(int(now.timestamp() - 86400) * 1000), "sync": "1"}
        installation = installation or self.installation
        if installation:
            params["installation"] = installation
        if isinstance(self.revision, str) and self.revision:
            params["revision"] = self.revision
        for attempt in range(2):
            async with self.session.get(PRICES, params=params.copy(), timeout=TIMEOUT,
                                        allow_redirects=False) as response:
                if response.status != 200 and response.status not in (429, 503):
                    return {"sync": "http_error", "status": response.status,
                            "installation_sent": "installation" in params}
                check_status(response)
                if response.content_type != "application/json":
                    raise PriceError("invalid_prices")
                body = await response.text()
                data = json.loads(body, parse_float=Decimal)
            if not isinstance(data, dict):
                raise PriceError("invalid_prices")
            if "quarterUpdates" in data:
                updates = parse_quarter_updates(body)
                break
            if "prices" not in data:
                return {"sync": "unknown"}
            revision = data.get("priceRevision")
            if not isinstance(revision, str) or not revision or attempt:
                return {"sync": "snapshot", "revision_available": bool(revision)}
            params["revision"] = revision
        delta = next((p for p in updates if p.start <= now < p.end), None)
        current = next((p for p in snapshot if p.start <= now < p.end), None)
        result = {"sync": "quarterUpdates", "rows": len(updates),
                  "revision_sent": "revision" in params}
        for name, row in (("snapshot", current), ("update", delta)):
            result[name] = None if row is None else {
                "start": row.start.isoformat(),
                "value": str(row.onbalans_import) if row.onbalans_import is not None else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        return result

    async def async_results(self, interval, period, *, bare=False):
        """Read a single provider period with the existing authenticated session."""
        if not self.installation or not re.fullmatch(r"[a-zA-Z0-9_-]+", self.installation):
            return None
        include = "0" if bare else "1"
        async with self.session.get(
            ORIGIN + f"/customer/{self.installation}/results-v2-api/",
            params={"interval": interval, "period": period, "include_vat": include,
                    "include_delivery_cost": include},
            timeout=TIMEOUT, allow_redirects=False,
        ) as response:
            check_status(response)
            if response.content_type != "application/json":
                raise PriceError("invalid_results")
            return json.loads(await response.text(), parse_float=Decimal)

    async def async_get_summary(self):
        """Read the rolling summary with the dashboard's authenticated session."""
        if not self.installation and self._authenticated:
            async with self.session.get(
                ORIGIN + "/customer/", timeout=TIMEOUT, allow_redirects=False,
            ) as response:
                check_status(response)
                if response.content_type == "text/html":
                    links = InstallationLinks()
                    links.feed(await response.text())
                    if len(links.candidates) == 1:
                        self.installation = links.candidates.pop()
        if not self.installation:
            return {}
        async with self.session.get(
            ORIGIN + "/customer/price-summary/api/",
            params={"installation": self.installation}, timeout=TIMEOUT,
            allow_redirects=False,
        ) as response:
            check_status(response)
            if response.content_type != "application/json":
                raise PriceError("invalid_summary")
            payload = json.loads(await response.text(), parse_float=Decimal)
        if not isinstance(payload, dict) or not SUMMARY_FIELDS.keys() & payload.keys():
            raise PriceError("invalid_summary")
        result = {}
        for field, key in SUMMARY_FIELDS.items():
            value = payload.get(field)
            if value is not None and (
                type(value) not in (int, Decimal) or not Decimal(value).is_finite()
            ):
                raise PriceError("invalid_summary")
            result[key] = value
        return result


SUMMARY_FIELDS = {
    "averageImport": "average_import_24h",
    "averageExport": "average_export_24h",
    "matchedPrice": "matched_price_24h",
    "highestExport": "highest_export_24h",
    "lowestImport": "lowest_import_24h",
    "importKwh": "import_energy_24h",
    "exportKwh": "export_energy_24h",
    "matchedKwh": "matched_energy_24h",
}
