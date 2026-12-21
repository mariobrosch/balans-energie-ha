"""No external connections. Transport replaced even for enabled sync."""
from datetime import datetime, timedelta
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, MagicMock, patch
from importlib.util import find_spec

if find_spec("homeassistant"):
    from custom_components.balans_energie.sharing import Sharing, NL, DAILY, LIVE
    from custom_components.balans_energie.config_flow import SharingOptions


@skipUnless(find_spec("homeassistant"), "HA runtime")
class SharingTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = []
        self.entry = MagicMock()
        self.entry.data = {"installation":"one"}
        self.label = (datetime.now(NL).date()-timedelta(days=1)).isoformat()
        self.body = {"test":True, "invalid":True, "date":self.label, "batteryResult":"1.00",
                     "batterySavings":"0.40", "chargedToday":"2.000", "dischargedToday":"1.000"}
        self.jobs = {self.label:(DAILY,self.body,1,2,False)}

    def make(self, mode=None):
        self.entry.options = {} if mode is None else dict(mb_mode=mode, automatic=True,
            corrections=True, mb_since=self.label, mb_installation="one", api_key="dummy")
        with patch("custom_components.balans_energie.sharing.Store"):
            obj = Sharing(self.hass, self.entry, "example")
        obj.store.async_load = AsyncMock(return_value=None)
        obj.store.async_save = AsyncMock()
        obj.request = AsyncMock(return_value=None)
        obj.prepare(self.jobs)
        return obj

    async def test_default_and_local_never_call_transport(self):
        for mode in (None, "offline"):
            obj = self.make(mode)
            await obj.run()
            result = await obj.run(self.label)
            if mode:
                self.assertEqual(obj.status["simulated"], 1)
                self.assertFalse((await obj.run(self.label, result["token"]))["uploaded"])
            else:
                self.assertEqual(result["status"], "off")
            obj.request.assert_not_called()

    async def test_own_corrections_only(self):
        obj = self.make("sync")
        await obj.run()
        self.assertEqual(obj.request.await_count, 2)
        posted = obj.request.await_args.args[1]
        self.assertNotIn("test", posted)
        self.assertFalse(posted["invalid"])
        saved = obj.state
        obj = self.make("sync")
        obj.store.async_load.return_value = saved
        await obj.run()
        obj.request.assert_not_called()
        self.body["batteryResult"] = "2.00"
        self.jobs[self.label] = (DAILY,self.body,1,1,False)
        obj.request.return_value = {"note":"another writer"}
        await obj.run()
        self.assertEqual(obj.status["sync_status"], "protected")
        obj.request.return_value = posted
        await obj.run()
        self.assertEqual(obj.request.await_count, 3)
        self.jobs[self.label] = (DAILY,self.body,1,5,False)
        await obj.run()
        self.assertEqual(obj.request.await_count, 3)

    async def test_manual(self):
        obj = self.make("sync")
        preview = await obj.run(self.label)
        self.assertEqual(obj.request.await_count, 1)
        self.assertEqual((await obj.run(self.label,preview["token"]))["status"],"sent")
        self.assertEqual((await obj.run(self.label,preview["token"]))["status"],"changed")
        self.assertEqual(obj.request.await_count, 3)

    async def test_live_and_block(self):
        now = datetime.now(NL)
        obj = self.make("sync")
        obj.prepare({now.date().isoformat():(LIVE,dict(self.body,timestamp=now.isoformat()),1,0,False)})
        await obj.run()
        await obj.run()
        obj.request.assert_awaited_once()
        self.entry.options = {}
        self.assertEqual((await obj.run())["status"],"blocked")

    async def test_low_quality(self):
        obj = self.make("sync")
        for coverage,reference in ((.8,False),(1,True)):
            self.jobs[self.label] = (DAILY,self.body,coverage,0,reference)
            await obj.run()
        obj.request.assert_not_called()

    async def test_retry_after(self):
        obj = self.make("sync")
        del obj.request
        with patch("homeassistant.helpers.aiohttp_client.async_get_clientsession") as session:
            response = session.return_value.request.return_value.__aenter__.return_value
            response.status = 429
            response.headers = {"Retry-After":"1200"}
            self.assertEqual((await obj.run())["status"],"rate_limited")
            self.assertEqual((await obj.run())["status"],"waiting")
            session.return_value.request.assert_called_once()
            self.assertFalse(session.return_value.request.call_args.kwargs["allow_redirects"])

    async def test_offline_key_retention(self):
        from unittest.mock import PropertyMock
        self.entry.options = {}
        with patch.object(SharingOptions, "config_entry", new_callable=PropertyMock, return_value=self.entry):
            flow = SharingOptions()
            flow.hass = self.hass
            data = dict(mb_mode="offline", contract_start="2026-12-17", automatic=False,
                        corrections=False, confirm=False)
            saved = (await flow.async_step_init(dict(data, api_key="dummy")))["data"]
            self.entry.options = saved
            form = await flow.async_step_init()
            self.assertEqual(form["description_placeholders"]["key_status"], "✓")
            self.assertNotIn("api_key", form["data_schema"]({}))
            self.assertEqual((await flow.async_step_init(data))["data"]["api_key"], "dummy")
            cleared = await flow.async_step_init(dict(data, remove_key=True))
            self.assertNotIn("api_key", cleared["data"])
