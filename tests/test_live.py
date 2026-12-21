import importlib.util
import json
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, AsyncMock

from custom_components.balans_energie.prices import PriceError

HAS_HA = importlib.util.find_spec("homeassistant") is not None
if HAS_HA:
    from custom_components.balans_energie.live import DashboardClient, LOGIN, PRICES


def response(status=200, text="", headers=None, mime="application/json"):
    result = MagicMock(status=status, headers=headers or {}, content_type=mime)
    result.text = AsyncMock(return_value=text)
    result.__aenter__.return_value = result
    return result


FORM = '<input name="csrfmiddlewaretoken" value="token">'
BODY = json.dumps({"prices": [{"start": 1797342300000, "end": 1797343200000,
                               "values": {"onbalans_import": -0.003}}]})


@unittest.skipUnless(HAS_HA, "Requires HA environment")
class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.post.return_value = response(302)
        self.client = DashboardClient(self.session, "a@example.org", "dummy")

    async def test_login_reuse_and_expiry(self):
        self.session.get.side_effect = [
            response(text=FORM), response(text=BODY), response(text=BODY),
            response(302, headers={"Location": "/accounts/login/?next=/customer/"}),
            response(text=FORM), response(text=BODY)]
        for _ in range(3):
            rows = await self.client.async_get_prices()
            self.assertEqual(rows[0].onbalans_import, Decimal("-0.003"))
        self.assertEqual(self.session.post.call_count, 2)
        self.assertEqual(self.session.post.call_args.args[0], LOGIN)
        self.assertEqual(self.session.post.call_args.kwargs["data"]["csrfmiddlewaretoken"], "token")
        self.assertEqual(self.session.get.call_args.args[0], PRICES)
        for call in self.session.get.call_args_list + self.session.post.call_args_list:
            self.assertFalse(call.kwargs["allow_redirects"])

    async def test_server_failure_and_recovery(self):
        self.session.get.side_effect = [
            response(text=FORM), response(text=BODY), response(500),
            response(429, headers={"Retry-After": "123"}), response(text=BODY)]
        await self.client.async_get_prices()
        with self.assertRaisesRegex(PriceError, "http_error"):
            await self.client.async_get_prices()
        with self.assertRaisesRegex(PriceError, "rate_limited") as error:
            await self.client.async_get_prices()
        self.assertEqual(error.exception.retry_after, "123")
        await self.client.async_get_prices()
        self.assertEqual(self.session.post.call_count, 1)

    async def test_no_retry_loop(self):
        self.session.get.side_effect = [response(text=FORM), response(401)]
        with self.assertRaisesRegex(PriceError, "invalid_auth"):
            await self.client.async_get_prices()
        self.assertEqual(self.session.post.call_count, 1)

    async def test_wrong_password(self):
        self.session.get.return_value = response(text=FORM)
        self.session.post.return_value = response(200)
        with self.assertRaisesRegex(PriceError, "invalid_auth"):
            await self.client.async_get_prices()
        self.assertEqual(self.session.get.call_count, 1)

    async def test_bad_snapshot(self):
        self.session.get.side_effect = [response(text=FORM), response(text='{"quarterUpdates":[]}')]
        with self.assertRaisesRegex(PriceError, "invalid_prices"):
            await self.client.async_get_prices()

    async def test_real_cookie_exchange_on_loopback(self):
        from unittest.mock import patch
        from aiohttp import web, ClientSession, CookieJar
        from aiohttp.test_utils import TestServer
        from custom_components.balans_energie import live

        async def login(request):
            if request.method == "GET":
                page = web.Response(text=FORM)
                page.set_cookie("csrftoken", "token")
                return page
            fields = await request.post()
            if fields.get("csrfmiddlewaretoken") != request.cookies.get("csrftoken"):
                raise web.HTTPForbidden()
            result = web.HTTPFound("/customer/")
            result.set_cookie("sessionid", "test-session")
            raise result

        async def prices(request):
            if request.cookies.get("sessionid") != "test-session":
                raise web.HTTPFound("/accounts/login/")
            return web.Response(text=BODY, content_type="application/json")

        app = web.Application()
        app.router.add_route("*", "/accounts/login/", login)
        app.router.add_get("/customer/current-prices/api/", prices)
        async with TestServer(app) as server, ClientSession(cookie_jar=CookieJar(unsafe=True)) as session:
            with patch.multiple(live, LOGIN=str(server.make_url("/accounts/login/")),
                                PRICES=str(server.make_url("/customer/current-prices/api/"))):
                client = DashboardClient(session, "test@example.org", "dummy")
                self.assertEqual(len(await client.async_get_prices()), 1)
                session.cookie_jar.clear()
                self.assertEqual(len(await client.async_get_prices()), 1)

    async def test_sync_comparison(self):
        import datetime
        row = json.loads(BODY)["prices"][0]
        self.session.get.side_effect = [
            response(text=FORM), response(text=BODY),
            response(text=json.dumps({"quarterUpdates": [{"start": row["start"], "price": row}]})),
            response(text='{"quarterUpdates":[]}')]
        snapshot = await self.client.async_get_prices()
        now = snapshot[0].start + datetime.timedelta(minutes=1)
        result = await self.client.async_compare(now, snapshot)
        self.assertEqual(result["snapshot"], result["update"])
        self.assertEqual(result["update"]["value"], "-0.003")
        self.assertIsNone((await self.client.async_compare(now, snapshot))["update"])

    async def test_sync_installation_and_http_error(self):
        self.session.post.return_value = response(302, headers={"Location":"/customer/example/"})
        self.session.get.side_effect = [response(text=FORM), response(text=BODY), response(500)]
        snapshot = await self.client.async_get_prices()
        result = await self.client.async_compare(snapshot[0].start, snapshot)
        self.assertEqual(result["status"], 500)
        self.assertEqual(self.session.get.call_args.kwargs["params"]["installation"], "example")
        self.assertNotIn("example", str(result))

    async def test_sync_uses_own_revision(self):
        self.session.get.side_effect = [
            response(text=FORM), response(text=BODY),
            response(text='{"prices":[],"priceRevision":"revision1"}'),
            response(text='{"quarterUpdates":[]}')]
        snapshot = await self.client.async_get_prices()
        result = await self.client.async_compare(snapshot[0].start, snapshot, "example")
        self.assertEqual(result["sync"], "quarterUpdates")
        self.assertEqual(self.session.get.call_args.kwargs["params"]["revision"], "revision1")
        self.assertIsNone(self.client.revision)

    async def test_saved_installation_survives_login_and_override(self):
        client = DashboardClient(self.session, "a@example.org", "dummy", "saved")
        self.session.post.return_value = response(302, headers={"Location":"/customer/detected/"})
        self.session.get.side_effect = [response(text=FORM), response(text=BODY),
                                        response(500), response(500)]
        rows = await client.async_get_prices()
        for override, expected in (("temporary", "temporary"), (None, "saved")):
            await client.async_compare(rows[0].start, rows, override)
            self.assertEqual(self.session.get.call_args.kwargs["params"]["installation"], expected)

    async def test_summary(self):
        self.assertEqual(await self.client.async_get_summary(), {})
        self.session.get.assert_not_called()
        self.client.installation = "saved"
        self.session.get.return_value = response(text=json.dumps({
            "averageImport": 0.13, "averageExport": 0.11, "matchedPrice": -0.01,
            "lowestImport": -0.01, "highestExport": None, "importKwh": 24.97,
            "exportKwh": 0, "matchedKwh": 0.05,
        }))
        values = await self.client.async_get_summary()
        self.assertEqual(len(values), 8)
        self.assertEqual(values["matched_price_24h"], Decimal("-0.01"))
        self.assertEqual(values["import_energy_24h"], Decimal("24.97"))
        self.assertEqual(values["export_energy_24h"], 0)
        self.assertIsNone(values["highest_export_24h"])
        call = self.session.get.call_args
        self.assertTrue(call.args[0].endswith("/customer/price-summary/api/"))
        self.assertEqual(call.kwargs["params"], {"installation": "saved"})
        self.assertFalse(call.kwargs["allow_redirects"])

    async def test_summary_discovery(self):
        self.client._authenticated = True
        links = '<a href="/customer/account/"></a><a href="/customer/test1234/"></a>'
        self.session.get.side_effect = [
            response(text=links + '<a href="/customer/other123/"></a>', mime="text/html"),
            response(text=links, mime="text/html"),
            response(text='{"importKwh":0}'),
        ]
        self.assertEqual(await self.client.async_get_summary(), {})
        self.assertIsNone(self.client.installation)
        self.assertEqual((await self.client.async_get_summary())["import_energy_24h"], 0)
        self.assertEqual(self.client.installation, "test1234")

    async def test_invalid_summary(self):
        self.client.installation = "saved"
        for body in ('{}', '[]', '{"importKwh":true}', '{"averageImport":NaN}'):
            self.session.get.return_value = response(text=body)
            with self.assertRaises(PriceError):
                await self.client.async_get_summary()
