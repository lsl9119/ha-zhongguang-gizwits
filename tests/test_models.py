"""Offline protocol tests. Run with python -m unittest discover -s tests."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.zhongguang_gizwits import binary_sensor, sensor
from custom_components.zhongguang_gizwits.const import (
    CTRL_TEMPLATE, DOMAIN, SCATTER_PRODUCT_KEYS, VERIFIED_PRODUCT_KEYS,
)
from custom_components.zhongguang_gizwits.coordinator import ZGCoordinator


class Models(IsolatedAsyncioTestCase):
    def make(self, pk=""):
        c = ZGCoordinator(MagicMock(), dict(app_id="app", token="test", did="device", product_key=pk))
        c._store = MagicMock()
        c._giz = AsyncMock()
        c.async_set_updated_data = MagicMock()
        return c

    async def test_packed(self):
        c = self.make(next(iter(VERIFIED_PRODUCT_KEYS)))
        c._giz.side_effect = [{"attr": {"Ctrl_Set": CTRL_TEMPLATE, "Slv1_Tao": 10}}, {"is_online": True}, {}]
        c.data = await c._async_update_data()
        self.assertFalse(c.is_scatter)
        self.assertEqual(c.data["mode"], "heat")
        self.assertEqual(c.data["heat_target"], 22)
        await c.async_set_ctrl(heat_target=30)
        c._giz.assert_awaited_with("POST", "/app/control/device", {"attrs": {"Ctrl_Set": "050000080064012c1122000000640000"}})

    async def test_cached_template_is_not_permission(self):
        c = self.make()
        c._store.async_load = AsyncMock(return_value={"ctrl_hex": CTRL_TEMPLATE})
        await c.async_load_stored()
        with self.assertRaises(HomeAssistantError):
            await c.async_set_ctrl(power=True)
        c._giz.assert_not_awaited()

    async def test_scatter_read_only(self):
        c = self.make(next(iter(SCATTER_PRODUCT_KEYS)))
        c._ctrl_known = True
        for kw in [dict(power=True), dict(mode="heat"), dict(heat_target=30)]:
            with self.assertRaises(HomeAssistantError):
                await c.async_set_ctrl(**kw)
        c._giz.assert_not_awaited()

    async def test_scatter_entities(self):
        c = self.make()
        c.attrs = dict(Slv1_Tao=0, Slv1_C1_Td=55, Slv1_Pd_t=42.5, Slv1_CompRunFreq=30,
                       Slv2_Tao=0, Slv3_Tao=-500, Slv4_Tao=-50, Slv5_Tao="nan",
                       Slv6_Tao="bad", Slv7_Tao="inf", Slv8_Tao=4, Para_ColdSetTemp=-15)
        c._refresh_scatter_detection()
        c.data = c._parse()
        self.assertEqual(c.active_slaves, {1, 8})
        self.assertTrue(c.data["compressor_running"])
        self.assertEqual(c.data["sensors"]["discharge_superheat"]["value"], 12.5)
        self.assertNotIn("cool_setpoint", c.data["sensors"])
        entities = []
        for platform in [sensor, binary_sensor]:
            await platform.async_setup_entry(SimpleNamespace(data={DOMAIN: {"e": c}}),
                                             SimpleNamespace(entry_id="e"), entities.extend)
        ids = {e.unique_id for e in entities}
        self.assertEqual(len(ids), len(entities))
        self.assertIn("e_outdoor_temp_s8", ids)
        self.assertNotIn("e_compressor_running_s2", ids)
        self.assertNotIn("e_outdoor_temp_s3", ids)

    async def test_error_redaction(self):
        c = self.make()
        c._giz.side_effect = TimeoutError("private-marker")
        with self.assertRaises(UpdateFailed) as exc:
            await c._async_update_data()
        self.assertNotIn("private-marker", str(exc.exception))
