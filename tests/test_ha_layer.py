"""Runtime unit tests for HA-layer modules using isolated stdlib stubs."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tests._loader import ensure_component_package, ha_module_context

ensure_component_package()

from custom_components.kostal_piko.const import (  # noqa: E402
    DEFAULT_PASSWORD,
    DOMAIN,
    STATUS_FEED_IN_MPP,
    STATUS_OFF,
)
from custom_components.kostal_piko.parser import PikoData, PikoDeviceInfo  # noqa: E402


def _make_piko_data(
    *,
    daily_energy: float | None = 0.0,
    total_energy: float | None = 50000.0,
    producing: bool = False,
) -> PikoData:
    return PikoData(
        current_power=1200 if producing else 0,
        total_energy=total_energy,
        daily_energy=daily_energy,
        status=STATUS_FEED_IN_MPP if producing else STATUS_OFF,
        raw_status="feed in (MPP)" if producing else "off",
        string_count=1,
        phase_count=1,
        string1_voltage=300 if producing else 0,
        string1_current=4.0 if producing else 0.0,
        string1_power=1200.0 if producing else 0.0,
        string2_voltage=None,
        string2_current=None,
        string2_power=None,
        string3_voltage=None,
        string3_current=None,
        string3_power=None,
        l1_voltage=230 if producing else None,
        l1_power=1200 if producing else 0,
        l1_current=5.22 if producing else 0.0,
        l2_voltage=None,
        l2_power=None,
        l2_current=None,
        l3_voltage=None,
        l3_power=None,
        l3_current=None,
        dc_power=1200.0 if producing else 0.0,
        efficiency=100.0 if producing else None,
        producing=producing,
        has_problem=False,
        model="PIKO 5.5",
        inverter_name="Namenlos (255)",
    )


def _make_device_info(*, serial_number: str | None = "9050500000123") -> PikoDeviceInfo:
    return PikoDeviceInfo(
        serial_number=serial_number,
        model="PIKO 5.5",
        name="Namenlos (255)",
        sw_version="5.44",
        hw_version="01.10",
        string_count=1,
        phase_count=1,
        has_ba_sensor=False,
        model_id="10107003",
    )


def _make_coordinator(
    coord_mod: Any,
    *,
    entry: Any,
    client: Any,
    meta: PikoDeviceInfo,
    data: PikoData | None = None,
) -> Any:
    """Instantiate KostalPikoCoordinator safely under both real and stubbed Home Assistant."""

    def _stub_base_init(
        self: Any,
        hass: Any,
        logger: Any,
        *,
        config_entry: Any = None,
        name: str = "",
        update_interval: Any = None,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.config_entry = config_entry
        self.name = name
        self.update_interval = update_interval
        self.data = None

    with patch.object(coord_mod.DataUpdateCoordinator, "__init__", _stub_base_init):
        coord = coord_mod.KostalPikoCoordinator(
            hass=None,
            config_entry=entry,
            client=client,
            device_info_meta=meta,
        )
    coord.data = data
    return coord


def _make_config_flow(cf_mod: Any) -> Any:
    """Create a KostalPikoConfigFlow safe for both real and stubbed Home Assistant."""
    flow = cf_mod.KostalPikoConfigFlow()
    flow.flow_id = "test_flow"
    flow.handler = DOMAIN
    return flow


def _find_schema_key(schema: Any, field_name: str) -> Any:
    """Return the voluptuous marker for field_name under real or stubbed voluptuous."""
    mapping = getattr(schema, "schema", schema)
    for key in mapping:
        name = getattr(key, "schema", getattr(key, "key", key))
        if name == field_name:
            return key
    raise AssertionError(f"Field {field_name!r} not found in schema")


def _get_schema_default(cf_mod: Any, key: Any) -> Any:
    """Return the default value for a voluptuous marker, or None if unset."""
    default = getattr(key, "default", None)
    undefined = getattr(cf_mod.vol, "UNDEFINED", None)
    if default is undefined:
        return None
    if callable(default):
        return default()
    return default


class TestEntityIdentifier(unittest.TestCase):
    """Verify KostalPikoEntity keeps stable identifiers across reloads."""

    def test_serial_and_host_unique_id_identifiers(self) -> None:
        with ha_module_context("entity") as (entity_mod,):
            desc = SimpleNamespace(key="current_power")

            # Serial-based entry uses entry.unique_id as identifier
            serial_coord = SimpleNamespace(
                device_info_meta=_make_device_info(serial_number="9050500000123"),
                config_entry=SimpleNamespace(
                    unique_id="9050500000123",
                    entry_id="entry_serial",
                    title="PIKO 5.5",
                ),
                client=SimpleNamespace(base_url="http://192.168.1.50"),
            )
            serial_entity = entity_mod.KostalPikoEntity(serial_coord, desc)
            self.assertEqual(serial_entity._attr_unique_id, "9050500000123_current_power")
            self.assertEqual(
                serial_entity._attr_device_info["identifiers"],
                {(DOMAIN, "9050500000123")},
            )
            self.assertEqual(
                serial_entity._attr_device_info["serial_number"], "9050500000123"
            )

            # Host-based entry keeps entry.entry_id even if serial_number is discovered later
            host_coord = SimpleNamespace(
                device_info_meta=_make_device_info(serial_number="9050500000123"),
                config_entry=SimpleNamespace(
                    unique_id="http://192.168.1.50",
                    entry_id="entry_host_abc",
                    title="PIKO 5.5",
                ),
                client=SimpleNamespace(base_url="http://192.168.1.50"),
            )
            host_entity = entity_mod.KostalPikoEntity(host_coord, desc)
            self.assertEqual(host_entity._attr_unique_id, "entry_host_abc_current_power")
            self.assertEqual(
                host_entity._attr_device_info["identifiers"],
                {(DOMAIN, "entry_host_abc")},
            )
            self.assertEqual(
                host_entity._attr_device_info["serial_number"], "9050500000123"
            )


class TestCoordinatorSeedDailyEnergy(unittest.TestCase):
    """Verify KostalPikoCoordinator.seed_daily_energy() rules."""

    def test_seed_daily_energy_idle_zero_prior_day_and_same_day_rules(self) -> None:
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)

        with ha_module_context("coordinator") as (coord_mod,):
            entry = SimpleNamespace(entry_id="e1", options={})
            client = SimpleNamespace(base_url="http://192.168.1.50")
            meta = _make_device_info()

            def _make_coord(data: PikoData | None) -> Any:
                return _make_coordinator(
                    coord_mod, entry=entry, client=client, meta=meta, data=data
                )

            with patch.object(
                coord_mod.dt_util, "now", return_value=datetime(2026, 12, 7, 9, 0, 0)
            ):
                # Rejects None, non-finite, and negative inputs
                coord_bad = _make_coord(_make_piko_data(daily_energy=None, producing=False))
                for bad in (None, float("nan"), float("inf"), float("-inf"), -0.5):
                    self.assertFalse(
                        coord_bad.seed_daily_energy(bad, restored_date=day2)
                    )
                self.assertIsNone(coord_bad.energy_guard.last_valid_daily_energy)

                # Idle already reset to 0.0 rejects positive restored value, accepts 0.0
                coord_idle = _make_coord(_make_piko_data(daily_energy=0.0, producing=False))
                self.assertFalse(
                    coord_idle.seed_daily_energy(12.5, restored_date=day1)
                )
                self.assertEqual(coord_idle.data.daily_energy, 0.0)
                self.assertIsNone(coord_idle.energy_guard.last_valid_daily_energy)

                self.assertTrue(
                    coord_idle.seed_daily_energy(0.0, restored_date=day2)
                )
                self.assertEqual(coord_idle.energy_guard.last_valid_daily_energy, 0.0)
                self.assertEqual(coord_idle.energy_guard.last_daily_date, day2)

                # Producing today rejects prior-day restored value
                coord_prod = _make_coord(_make_piko_data(daily_energy=0.4, producing=True))
                self.assertFalse(
                    coord_prod.seed_daily_energy(14.5, restored_date=day1)
                )
                self.assertEqual(coord_prod.data.daily_energy, 0.4)
                self.assertIsNone(coord_prod.energy_guard.last_valid_daily_energy)

                # Producing today accepts same-day higher restored value and raises data
                self.assertTrue(
                    coord_prod.seed_daily_energy(5.2, restored_date=day2)
                )
                self.assertEqual(coord_prod.data.daily_energy, 5.2)
                self.assertEqual(coord_prod.energy_guard.last_valid_daily_energy, 5.2)
                self.assertEqual(coord_prod.energy_guard.last_daily_date, day2)

                # Populates None daily_energy and forwards restored_date=None verbatim
                coord_none = _make_coord(
                    _make_piko_data(daily_energy=None, producing=False)
                )
                self.assertTrue(
                    coord_none.seed_daily_energy(11.4, restored_date=None)
                )
                self.assertEqual(coord_none.data.daily_energy, 11.4)
                self.assertEqual(coord_none.energy_guard.last_valid_daily_energy, 11.4)
                self.assertIsNone(coord_none.energy_guard.last_daily_date)


class TestSensorRestoreExtraStoredData(unittest.IsolatedAsyncioTestCase):
    """Verify KostalPikoRestoreExtraStoredData and KostalPikoRestoreSensor."""

    async def test_extra_stored_data_roundtrip_and_restore_date_handling(self) -> None:
        day1 = date(2026, 12, 6)

        with ha_module_context("coordinator", "sensor") as (coord_mod, sensor_mod):
            extra_cls = sensor_mod.KostalPikoRestoreExtraStoredData
            stored = extra_cls(14.25, "kWh", "2026-12-06")
            as_dict = stored.as_dict()
            self.assertEqual(
                as_dict,
                {
                    "native_value": 14.25,
                    "native_unit_of_measurement": "kWh",
                    "last_daily_date": "2026-12-06",
                },
            )
            restored = extra_cls.from_dict(as_dict)
            self.assertIsNotNone(restored)
            assert restored is not None
            self.assertEqual(restored.native_value, 14.25)
            self.assertEqual(restored.native_unit_of_measurement, "kWh")
            self.assertEqual(restored.last_daily_date, "2026-12-06")

            # Non-string last_daily_date becomes None; missing base keys returns None
            restored_bad_date = extra_cls.from_dict(
                {
                    "native_value": 14.25,
                    "native_unit_of_measurement": "kWh",
                    "last_daily_date": 12345,
                }
            )
            self.assertIsNotNone(restored_bad_date)
            assert restored_bad_date is not None
            self.assertIsNone(restored_bad_date.last_daily_date)
            self.assertIsNone(extra_cls.from_dict({"last_daily_date": "2026-12-06"}))

            daily_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_energy"
            )
            total_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "total_energy"
            )
            entry = SimpleNamespace(
                unique_id="9050500000123",
                entry_id="entry_1",
                title="PIKO 5.5",
                options={},
            )
            client = SimpleNamespace(base_url="http://192.168.1.50")
            meta = _make_device_info()

            # extra_restore_state_data persists last_daily_date only for daily_energy
            coord = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(daily_energy=8.5, producing=True),
            )
            coord.energy_guard.last_daily_date = day1

            daily_sensor = sensor_mod.KostalPikoRestoreSensor(coord, daily_desc)
            total_sensor = sensor_mod.KostalPikoRestoreSensor(coord, total_desc)
            self.assertEqual(
                daily_sensor.extra_restore_state_data.last_daily_date, "2026-12-06"
            )
            self.assertIsNone(total_sensor.extra_restore_state_data.last_daily_date)

            # async_added_to_hass restores persisted last_daily_date via fromisoformat
            coord2 = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(daily_energy=None, producing=False),
            )
            daily_restore = sensor_mod.KostalPikoRestoreSensor(coord2, daily_desc)
            stored_payload = {
                "native_value": 15.2,
                "native_unit_of_measurement": "kWh",
                "last_daily_date": "2026-12-06",
            }
            daily_restore.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=stored_payload.copy)
            )
            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    new_callable=AsyncMock,
                ),
                patch.object(
                    coord_mod.dt_util, "now", return_value=datetime(2026, 12, 7, 2, 0, 0)
                ),
            ):
                await daily_restore.async_added_to_hass()
            self.assertEqual(coord2.energy_guard.last_valid_daily_energy, 15.2)
            self.assertEqual(coord2.energy_guard.last_daily_date, day1)
            self.assertEqual(daily_restore.native_value, 15.2)

            # Missing or malformed last_daily_date passes None (never fabricates today)
            for raw_date in (None, "not-a-date"):
                with self.subTest(raw_date=raw_date):
                    coord_nodate = _make_coordinator(
                        coord_mod,
                        entry=entry,
                        client=client,
                        meta=meta,
                        data=_make_piko_data(daily_energy=None, producing=False),
                    )
                    sensor_nodate = sensor_mod.KostalPikoRestoreSensor(
                        coord_nodate, daily_desc
                    )
                    nodate_payload = {
                        "native_value": 9.1,
                        "native_unit_of_measurement": "kWh",
                        "last_daily_date": raw_date,
                    }
                    sensor_nodate.async_get_last_extra_data = AsyncMock(
                        return_value=SimpleNamespace(as_dict=nodate_payload.copy)
                    )
                    with (
                        patch.object(
                            sensor_mod.KostalPikoSensor,
                            "async_added_to_hass",
                            new_callable=AsyncMock,
                        ),
                        patch.object(
                            coord_mod.dt_util,
                            "now",
                            return_value=datetime(2026, 12, 7, 2, 0, 0),
                        ),
                    ):
                        await sensor_nodate.async_added_to_hass()
                    self.assertEqual(
                        coord_nodate.energy_guard.last_valid_daily_energy, 9.1
                    )
                    self.assertIsNone(coord_nodate.energy_guard.last_daily_date)


class TestConfigFlowReconfigureAndReauth(unittest.IsolatedAsyncioTestCase):
    """Verify reconfigure and reauth device-identity and collision guards."""

    async def test_reconfigure_wrong_device_and_collision_aborts(self) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            user_input = {
                "host": "192.168.1.99",
                "username": "pvserver",
                "password": "newpassword",
            }
            serial_entry = SimpleNamespace(
                entry_id="entry_1",
                unique_id="SN-111",
                data={"host": "http://192.168.1.50", "username": "pvserver"},
                options={},
            )

            # 1. Serial-based entry seeing mismatched serial or None aborts wrong_device
            for seen_serial in ("SN-222", None):
                with self.subTest(seen_serial=seen_serial):
                    flow = _make_config_flow(cf_mod)
                    flow._get_reconfigure_entry = MagicMock(return_value=serial_entry)
                    flow._async_current_entries = MagicMock(return_value=[serial_entry])
                    flow._async_validate_input = AsyncMock(
                        return_value=(
                            "http://192.168.1.99",
                            _make_device_info(serial_number=seen_serial),
                            {},
                        )
                    )
                    result = await flow.async_step_reconfigure(user_input)
                    self.assertEqual(result["type"], "abort")
                    self.assertEqual(result["reason"], "wrong_device")

            # 2. Host collision with another entry aborts already_configured
            other_host_entry = SimpleNamespace(
                entry_id="entry_2",
                unique_id="SN-999",
                data={"host": "http://192.168.1.99"},
                options={},
            )
            flow_host_dup = _make_config_flow(cf_mod)
            flow_host_dup._get_reconfigure_entry = MagicMock(return_value=serial_entry)
            flow_host_dup._async_current_entries = MagicMock(
                return_value=[serial_entry, other_host_entry]
            )
            flow_host_dup._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.99",
                    _make_device_info(serial_number="SN-111"),
                    {},
                )
            )
            res_host_dup = await flow_host_dup.async_step_reconfigure(user_input)
            self.assertEqual(res_host_dup["type"], "abort")
            self.assertEqual(res_host_dup["reason"], "already_configured")

            # 3. Host-based entry colliding with another entry's serial aborts already_configured
            host_entry = SimpleNamespace(
                entry_id="entry_host",
                unique_id="http://192.168.1.50",
                data={"host": "http://192.168.1.50"},
                options={},
            )
            other_serial_entry = SimpleNamespace(
                entry_id="entry_other",
                unique_id="SN-999",
                data={"host": "http://192.168.1.60"},
                options={},
            )
            flow_sn_dup = _make_config_flow(cf_mod)
            flow_sn_dup._get_reconfigure_entry = MagicMock(return_value=host_entry)
            flow_sn_dup._async_current_entries = MagicMock(
                return_value=[host_entry, other_serial_entry]
            )
            flow_sn_dup._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.99",
                    _make_device_info(serial_number="SN-999"),
                    {},
                )
            )
            res_sn_dup = await flow_sn_dup.async_step_reconfigure(user_input)
            self.assertEqual(res_sn_dup["type"], "abort")
            self.assertEqual(res_sn_dup["reason"], "already_configured")

            # 4. Valid reconfigure updates host-based unique_id and omits unique_id for serial
            expected_updates = {
                "host": "http://192.168.1.99",
                "username": "pvserver",
                "password": "newpassword",
            }
            flow_ok_host = _make_config_flow(cf_mod)
            flow_ok_host._get_reconfigure_entry = MagicMock(return_value=host_entry)
            flow_ok_host._async_current_entries = MagicMock(return_value=[host_entry])
            flow_ok_host._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.99",
                    _make_device_info(serial_number=None),
                    {},
                )
            )
            flow_ok_host.async_update_reload_and_abort = MagicMock(
                return_value={"type": "abort", "reason": "reconfigure_successful"}
            )
            res_ok_host = await flow_ok_host.async_step_reconfigure(user_input)
            self.assertEqual(res_ok_host["reason"], "reconfigure_successful")
            flow_ok_host.async_update_reload_and_abort.assert_called_once_with(
                host_entry,
                unique_id="http://192.168.1.99",
                data_updates=expected_updates,
            )

            flow_ok_serial = _make_config_flow(cf_mod)
            flow_ok_serial._get_reconfigure_entry = MagicMock(return_value=serial_entry)
            flow_ok_serial._async_current_entries = MagicMock(
                return_value=[serial_entry]
            )
            flow_ok_serial._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.99",
                    _make_device_info(serial_number="SN-111"),
                    {},
                )
            )
            flow_ok_serial.async_update_reload_and_abort = MagicMock(
                return_value={"type": "abort", "reason": "reconfigure_successful"}
            )
            res_ok_serial = await flow_ok_serial.async_step_reconfigure(user_input)
            self.assertEqual(res_ok_serial["reason"], "reconfigure_successful")
            flow_ok_serial.async_update_reload_and_abort.assert_called_once_with(
                serial_entry,
                data_updates=expected_updates,
            )
            self.assertNotIn(
                "unique_id",
                flow_ok_serial.async_update_reload_and_abort.call_args.kwargs,
            )

    async def test_reauth_confirm_verifies_serial_identity(self) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            user_input = {"username": "pvserver", "password": "updated_pw"}
            serial_entry = SimpleNamespace(
                entry_id="entry_1",
                unique_id="SN-111",
                data={"host": "http://192.168.1.50", "username": "pvserver"},
                options={},
            )

            # Serial mismatch or None aborts wrong_device
            for seen_serial in ("SN-222", None):
                with self.subTest(seen_serial=seen_serial):
                    flow = _make_config_flow(cf_mod)
                    flow._get_reauth_entry = MagicMock(return_value=serial_entry)
                    flow._async_validate_input = AsyncMock(
                        return_value=(
                            "http://192.168.1.50",
                            _make_device_info(serial_number=seen_serial),
                            {},
                        )
                    )
                    result = await flow.async_step_reauth_confirm(user_input)
                    self.assertEqual(result["type"], "abort")
                    self.assertEqual(result["reason"], "wrong_device")

            # Matching serial succeeds and updates credentials without touching unique_id
            flow_ok = _make_config_flow(cf_mod)
            flow_ok._get_reauth_entry = MagicMock(return_value=serial_entry)
            flow_ok._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.50",
                    _make_device_info(serial_number="SN-111"),
                    {},
                )
            )
            flow_ok.async_update_reload_and_abort = MagicMock(
                return_value={"type": "abort", "reason": "reauth_successful"}
            )
            res_ok = await flow_ok.async_step_reauth_confirm(user_input)
            self.assertEqual(res_ok["reason"], "reauth_successful")
            flow_ok.async_update_reload_and_abort.assert_called_once_with(
                serial_entry,
                data_updates={"username": "pvserver", "password": "updated_pw"},
            )
            self.assertNotIn(
                "unique_id", flow_ok.async_update_reload_and_abort.call_args.kwargs
            )

            # Host-based entry allows serial_number=None on reauth
            host_entry = SimpleNamespace(
                entry_id="entry_host",
                unique_id="http://192.168.1.50",
                data={"host": "http://192.168.1.50", "username": "pvserver"},
                options={},
            )
            flow_host = _make_config_flow(cf_mod)
            flow_host._get_reauth_entry = MagicMock(return_value=host_entry)
            flow_host._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.50",
                    _make_device_info(serial_number=None),
                    {},
                )
            )
            flow_host.async_update_reload_and_abort = MagicMock(
                return_value={"type": "abort", "reason": "reauth_successful"}
            )
            res_host = await flow_host.async_step_reauth_confirm(user_input)
            self.assertEqual(res_host["reason"], "reauth_successful")
            flow_host.async_update_reload_and_abort.assert_called_once_with(
                host_entry,
                data_updates={"username": "pvserver", "password": "updated_pw"},
            )
            self.assertNotIn(
                "unique_id", flow_host.async_update_reload_and_abort.call_args.kwargs
            )

    async def test_config_flow_password_not_echoed_and_logs_redact_bad_hosts(
        self,
    ) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            # Initial user form pre-fills factory default password
            flow_user = _make_config_flow(cf_mod)
            initial_user_res = await flow_user.async_step_user(None)
            self.assertEqual(initial_user_res["type"], "form")
            user_pw_key = _find_schema_key(initial_user_res["data_schema"], "password")
            self.assertIsInstance(user_pw_key, cf_mod.vol.Required)
            self.assertEqual(
                _get_schema_default(cf_mod, user_pw_key), DEFAULT_PASSWORD
            )

            # Retry on user validation error must NOT echo submitted password
            flow_user._async_validate_input = AsyncMock(
                return_value=(None, None, {"base": "invalid_auth"})
            )
            retry_user_res = await flow_user.async_step_user(
                {
                    "host": "192.168.1.50",
                    "username": "pvserver",
                    "password": "supersecret_user_pw",
                    "name": "",
                }
            )
            self.assertEqual(retry_user_res["type"], "form")
            self.assertEqual(retry_user_res["errors"], {"base": "invalid_auth"})
            retry_user_pw_key = _find_schema_key(
                retry_user_res["data_schema"], "password"
            )
            self.assertIsInstance(retry_user_pw_key, cf_mod.vol.Required)
            self.assertIsNone(_get_schema_default(cf_mod, retry_user_pw_key))

            # Reconfigure initial and retry forms must NOT echo password
            entry = SimpleNamespace(
                entry_id="entry_1",
                unique_id="SN-111",
                data={
                    "host": "http://192.168.1.50",
                    "username": "pvserver",
                    "password": "stored_secret_pw",
                },
                options={},
            )
            flow_reconf = _make_config_flow(cf_mod)
            flow_reconf._get_reconfigure_entry = MagicMock(return_value=entry)
            initial_reconf_res = await flow_reconf.async_step_reconfigure(None)
            reconf_pw_key = _find_schema_key(
                initial_reconf_res["data_schema"], "password"
            )
            self.assertIsInstance(reconf_pw_key, cf_mod.vol.Required)
            self.assertIsNone(_get_schema_default(cf_mod, reconf_pw_key))

            flow_reconf._async_validate_input = AsyncMock(
                return_value=(None, None, {"base": "invalid_auth"})
            )
            retry_reconf_res = await flow_reconf.async_step_reconfigure(
                {
                    "host": "192.168.1.50",
                    "username": "pvserver",
                    "password": "supersecret_reconf_pw",
                }
            )
            self.assertEqual(retry_reconf_res["type"], "form")
            self.assertEqual(retry_reconf_res["errors"], {"base": "invalid_auth"})
            retry_reconf_pw_key = _find_schema_key(
                retry_reconf_res["data_schema"], "password"
            )
            self.assertIsInstance(retry_reconf_pw_key, cf_mod.vol.Required)
            self.assertIsNone(_get_schema_default(cf_mod, retry_reconf_pw_key))

            # Malformed host inputs with embedded secrets must not leak into warning logs
            flow_log = _make_config_flow(cf_mod)
            for bad_host in (
                "http://user:supersecret@192.168.1.50\n",
                "pvserver:supersecret",
                "user:supersecret://192.168.1.50",
                "http:///user:supersecret@192.168.1.50",
            ):
                with self.subTest(bad_host=bad_host):
                    with self.assertLogs(cf_mod._LOGGER, level="WARNING") as logs:
                        normalized, info, errors = await flow_log._async_validate_input(
                            host=bad_host,
                            username="pvserver",
                            password="pw",
                            context="setup",
                        )
                    self.assertIsNone(normalized)
                    self.assertIsNone(info)
                    self.assertEqual(errors, {"base": "cannot_connect"})
                    joined_logs = "\n".join(logs.output)
                    self.assertNotIn("supersecret", joined_logs)
