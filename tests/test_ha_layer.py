"""Runtime unit tests for HA-layer modules using isolated stdlib stubs."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta, timezone
import json
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tests._loader import (
    ensure_aiohttp_stub,
    ensure_component_package,
    ha_module_context,
)

ensure_component_package()
ensure_aiohttp_stub()

from custom_components.kostal_piko.api import (  # noqa: E402
    KostalPikoAuthError,
    KostalPikoConnectionError,
    KostalPikoParseError,
)
from custom_components.kostal_piko.const import (  # noqa: E402
    DEFAULT_PASSWORD,
    DEFAULT_USERNAME,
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
    current_power: int | None = None,
) -> PikoData:
    resolved_power = (
        current_power if current_power is not None else (1200 if producing else 0)
    )
    return PikoData(
        current_power=resolved_power,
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
        self._listeners = {}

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
    flow.context = {}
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

            # 5. Ignored DHCP discovery entry at the target IP must not block reconfigure
            ignored_dhcp_entry = SimpleNamespace(
                entry_id="entry_ignored",
                unique_id="http://192.168.1.99",
                source=cf_mod.SOURCE_IGNORE,
                data={},
                options={},
            )
            flow_ignore = _make_config_flow(cf_mod)
            flow_ignore._get_reconfigure_entry = MagicMock(return_value=serial_entry)
            flow_ignore._async_current_entries = MagicMock(
                return_value=[serial_entry, ignored_dhcp_entry]
            )
            flow_ignore._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.99",
                    _make_device_info(serial_number="SN-111"),
                    {},
                )
            )
            flow_ignore.async_update_reload_and_abort = MagicMock(
                return_value={"type": "abort", "reason": "reconfigure_successful"}
            )
            res_ignore = await flow_ignore.async_step_reconfigure(user_input)
            self.assertEqual(res_ignore["reason"], "reconfigure_successful")
            flow_ignore._async_current_entries.assert_called_once_with(
                include_ignore=False
            )
            flow_ignore.async_update_reload_and_abort.assert_called_once_with(
                serial_entry,
                data_updates=expected_updates,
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


class TestConfigFlowDhcpDiscovery(unittest.IsolatedAsyncioTestCase):
    """Verify DHCP discovery flow, IP updates, auth prompts, and non-PIKO rejection."""

    async def test_dhcp_discovers_default_creds_inverter_and_confirms(self) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            flow = _make_config_flow(cf_mod)
            flow._async_current_entries = MagicMock(return_value=[])
            flow.async_set_unique_id = AsyncMock()
            flow._abort_if_unique_id_configured = MagicMock()
            flow._async_validate_connection = AsyncMock(
                return_value=_make_device_info(serial_number="SN-PIKO-55")
            )

            discovery = cf_mod.DhcpServiceInfo(
                ip="192.168.1.77",
                hostname="piko",
                macaddress="240bb1000001",
            )
            form_res = await flow.async_step_dhcp(discovery)
            self.assertEqual(form_res["type"], "form")
            self.assertEqual(form_res["step_id"], "dhcp_confirm")
            self.assertEqual(
                flow.context["title_placeholders"],
                {"name": "PIKO 5.5", "host": "192.168.1.77"},
            )
            self.assertEqual(
                form_res["description_placeholders"],
                {"name": "PIKO 5.5", "host": "192.168.1.77"},
            )
            flow.async_set_unique_id.assert_awaited_once_with("SN-PIKO-55")
            flow._abort_if_unique_id_configured.assert_called_once_with(
                updates={"host": "http://192.168.1.77"}
            )
            # Default credentials already succeeded -> confirmation only asks for optional name
            mapping = getattr(form_res["data_schema"], "schema", form_res["data_schema"])
            field_names = {getattr(k, "schema", getattr(k, "key", k)) for k in mapping}
            self.assertEqual(field_names, {"name"})

            create_res = await flow.async_step_dhcp_confirm({"name": "Roof Solar"})
            self.assertEqual(create_res["type"], "create_entry")
            self.assertEqual(create_res["title"], "Roof Solar")
            self.assertEqual(
                create_res["data"],
                {
                    "host": "http://192.168.1.77",
                    "username": DEFAULT_USERNAME,
                    "password": DEFAULT_PASSWORD,
                },
            )

    async def test_dhcp_skips_already_configured_host_without_network_probe(
        self,
    ) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            existing = SimpleNamespace(
                entry_id="entry_1",
                unique_id="SN-PIKO-55",
                data={"host": "http://192.168.1.50"},
            )
            flow = _make_config_flow(cf_mod)
            flow._async_current_entries = MagicMock(return_value=[existing])
            flow._async_validate_connection = AsyncMock()

            discovery = cf_mod.DhcpServiceInfo(
                ip="192.168.1.50",
                hostname="piko",
                macaddress="240bb1000001",
            )
            res = await flow.async_step_dhcp(discovery)
            self.assertEqual(res["type"], "abort")
            self.assertEqual(res["reason"], "already_configured")
            flow._async_validate_connection.assert_not_awaited()

    async def test_dhcp_prompts_for_credentials_on_auth_error_without_password_echo(
        self,
    ) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            flow = _make_config_flow(cf_mod)
            flow._async_current_entries = MagicMock(return_value=[])
            flow.async_set_unique_id = AsyncMock()
            flow._abort_if_unique_id_configured = MagicMock()
            flow._async_validate_connection = AsyncMock(
                side_effect=KostalPikoAuthError("401 Unauthorized")
            )

            discovery = cf_mod.DhcpServiceInfo(
                ip="192.168.1.88",
                hostname="piko",
                macaddress="f07f0c000002",
            )
            form_res = await flow.async_step_dhcp(discovery)
            self.assertEqual(form_res["type"], "form")
            self.assertEqual(form_res["step_id"], "dhcp_confirm")
            pw_key = _find_schema_key(form_res["data_schema"], "password")
            self.assertIsInstance(pw_key, cf_mod.vol.Required)
            self.assertIsNone(_get_schema_default(cf_mod, pw_key))

            # Failed credential submit must not echo password back in schema default
            flow._async_validate_input = AsyncMock(
                return_value=(None, None, {"base": "invalid_auth"})
            )
            retry_res = await flow.async_step_dhcp_confirm(
                {
                    "username": "pvserver",
                    "password": "wrong_secret_password",
                    "name": "",
                }
            )
            self.assertEqual(retry_res["type"], "form")
            self.assertEqual(retry_res["errors"], {"base": "invalid_auth"})
            retry_pw_key = _find_schema_key(retry_res["data_schema"], "password")
            self.assertIsNone(_get_schema_default(cf_mod, retry_pw_key))

            # Valid credentials update serial unique_id (and existing IP/creds if known)
            flow._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.88",
                    _make_device_info(serial_number="SN-AUTH-99"),
                    {},
                )
            )
            flow.async_set_unique_id.reset_mock()
            flow._abort_if_unique_id_configured.reset_mock()
            ok_res = await flow.async_step_dhcp_confirm(
                {
                    "username": "pvserver",
                    "password": "custom_password",
                    "name": "",
                }
            )
            self.assertEqual(ok_res["type"], "create_entry")
            self.assertEqual(ok_res["title"], "PIKO 5.5")
            flow.async_set_unique_id.assert_awaited_once_with("SN-AUTH-99")
            flow._abort_if_unique_id_configured.assert_called_once_with(
                updates={
                    "host": "http://192.168.1.88",
                    "username": "pvserver",
                    "password": "custom_password",
                }
            )

    async def test_dhcp_silently_aborts_non_piko_or_unreachable_devices(self) -> None:
        with ha_module_context("config_flow") as (cf_mod,):
            for side_effect in (
                KostalPikoConnectionError("HTTP 404"),
                KostalPikoParseError("Not classic PIKO HTML"),
            ):
                with self.subTest(side_effect=type(side_effect).__name__):
                    flow = _make_config_flow(cf_mod)
                    flow._async_current_entries = MagicMock(return_value=[])
                    flow._async_validate_connection = AsyncMock(side_effect=side_effect)
                    discovery = cf_mod.DhcpServiceInfo(
                        ip="192.168.1.90",
                        hostname="plenticore",
                        macaddress="240bb1000003",
                    )
                    res = await flow.async_step_dhcp(discovery)
                    self.assertEqual(res["type"], "abort")
                    self.assertEqual(res["reason"], "not_supported")

            # Malformed IP also aborts cleanly with not_supported
            flow_bad_ip = _make_config_flow(cf_mod)
            flow_bad_ip._async_current_entries = MagicMock(return_value=[])
            res_bad = await flow_bad_ip.async_step_dhcp(
                cf_mod.DhcpServiceInfo(
                    ip="not a valid ip\n",
                    hostname="unknown",
                    macaddress="240bb1000004",
                )
            )
            self.assertEqual(res_bad["type"], "abort")
            self.assertEqual(res_bad["reason"], "not_supported")

    async def test_dhcp_edge_cases_abort_propagation_ignore_serial_none_and_ipv6(
        self,
    ) -> None:
        with ha_module_context("config_flow") as (cf_mod,):

            class _FakeAbortFlow(Exception):
                def __init__(self, reason: str) -> None:
                    super().__init__(reason)
                    self.reason = reason

            # 1. Real HA AbortFlow from _abort_if_unique_id_configured propagates on IP update
            flow_abort = _make_config_flow(cf_mod)
            flow_abort._async_current_entries = MagicMock(return_value=[])
            flow_abort.async_set_unique_id = AsyncMock(
                return_value=SimpleNamespace(source="user")
            )
            flow_abort._abort_if_unique_id_configured = MagicMock(
                side_effect=_FakeAbortFlow("already_configured")
            )
            flow_abort._async_validate_connection = AsyncMock(
                return_value=_make_device_info(serial_number="SN-EXISTING")
            )
            with self.assertRaises(_FakeAbortFlow) as exc_ctx:
                await flow_abort.async_step_dhcp(
                    cf_mod.DhcpServiceInfo(
                        ip="192.168.1.91",
                        hostname="piko",
                        macaddress="240bb1000005",
                    )
                )
            self.assertEqual(exc_ctx.exception.reason, "already_configured")
            flow_abort._abort_if_unique_id_configured.assert_called_once_with(
                updates={"host": "http://192.168.1.91"}
            )

            # 2. SOURCE_IGNORE entry must NOT receive host/credential updates
            flow_ignored = _make_config_flow(cf_mod)
            flow_ignored._async_current_entries = MagicMock(return_value=[])
            flow_ignored.async_set_unique_id = AsyncMock(
                return_value=SimpleNamespace(source=cf_mod.SOURCE_IGNORE)
            )
            flow_ignored._abort_if_unique_id_configured = MagicMock(
                side_effect=_FakeAbortFlow("already_configured")
            )
            flow_ignored._async_validate_connection = AsyncMock(
                side_effect=KostalPikoAuthError("401")
            )
            # First step shows auth form (ignore stub not raised on host unique_id here)
            flow_ignored._abort_if_unique_id_configured.side_effect = None
            await flow_ignored.async_step_dhcp(
                cf_mod.DhcpServiceInfo(
                    ip="192.168.1.92",
                    hostname="piko",
                    macaddress="240bb1000006",
                )
            )
            flow_ignored._abort_if_unique_id_configured.reset_mock()
            flow_ignored._abort_if_unique_id_configured.side_effect = _FakeAbortFlow(
                "already_configured"
            )
            flow_ignored._async_validate_input = AsyncMock(
                return_value=(
                    "http://192.168.1.92",
                    _make_device_info(serial_number="SN-IGNORED"),
                    {},
                )
            )
            with self.assertRaises(_FakeAbortFlow):
                await flow_ignored.async_step_dhcp_confirm(
                    {
                        "username": "pvserver",
                        "password": "secret_not_persisted",
                        "name": "",
                    }
                )
            flow_ignored._abort_if_unique_id_configured.assert_called_once_with()

            # 3. serial_number=None + bare IPv6 discovery falls back to host unique_id
            flow_v6 = _make_config_flow(cf_mod)
            flow_v6._async_current_entries = MagicMock(return_value=[])
            flow_v6.async_set_unique_id = AsyncMock(return_value=None)
            flow_v6._abort_if_unique_id_configured = MagicMock()
            flow_v6._async_validate_connection = AsyncMock(
                return_value=_make_device_info(serial_number=None)
            )
            res_v6 = await flow_v6.async_step_dhcp(
                cf_mod.DhcpServiceInfo(
                    ip="2001:db8::1",
                    hostname="piko",
                    macaddress="240bb1000007",
                )
            )
            self.assertEqual(res_v6["type"], "form")
            flow_v6.async_set_unique_id.assert_awaited_once_with("http://[2001:db8::1]")

            # 4. Concurrent manual setup at same host aborts in dhcp_confirm
            flow_v6._async_current_entries = MagicMock(
                return_value=[
                    SimpleNamespace(
                        entry_id="entry_race",
                        unique_id="SN-RACE",
                        data={"host": "http://[2001:db8::1]"},
                    )
                ]
            )
            race_res = await flow_v6.async_step_dhcp_confirm({"name": ""})
            self.assertEqual(race_res["type"], "abort")
            self.assertEqual(race_res["reason"], "already_configured")


class TestCoordinatorAndSensorDailyPeak(unittest.IsolatedAsyncioTestCase):
    """Verify daily_peak_power and daily_peak_time tracking, reset, and restore."""

    async def test_peak_sensor_descriptions_and_coordinator_midnight_reset(
        self,
    ) -> None:
        tz = timezone(timedelta(hours=1))
        with ha_module_context("coordinator", "sensor") as (coord_mod, sensor_mod):
            power_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_peak_power"
            )
            time_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_peak_time"
            )
            self.assertEqual(power_desc.device_class, sensor_mod.SensorDeviceClass.POWER)
            self.assertEqual(
                power_desc.state_class, sensor_mod.SensorStateClass.MEASUREMENT
            )
            self.assertEqual(power_desc.native_unit_of_measurement, "W")
            self.assertEqual(
                time_desc.device_class, sensor_mod.SensorDeviceClass.TIMESTAMP
            )
            self.assertIsNone(time_desc.state_class)
            self.assertIsNone(time_desc.native_unit_of_measurement)

            client = SimpleNamespace(
                base_url="http://192.168.1.50",
                async_fetch_data=AsyncMock(),
            )
            meta = _make_device_info()
            entry = SimpleNamespace(
                unique_id="9050500000123",
                entry_id="entry_peak",
                title="PIKO 5.5",
                options={},
            )
            coord = _make_coordinator(coord_mod, entry=entry, client=client, meta=meta)
            entry.runtime_data = coord

            added: list[Any] = []
            await sensor_mod.async_setup_entry(None, entry, added.extend)
            peak_power = next(
                e for e in added if e.entity_description.key == "daily_peak_power"
            )
            peak_time = next(
                e for e in added if e.entity_description.key == "daily_peak_time"
            )
            self.assertIsInstance(peak_power, sensor_mod.KostalPikoDailyPeakSensor)
            self.assertIsInstance(peak_time, sensor_mod.KostalPikoDailyPeakSensor)

            # Day 1 morning -> noon peak -> afternoon dip -> Day 2 midnight reset
            t_noon = datetime(2026, 12, 26, 12, 20, tzinfo=tz)
            polls = [
                (
                    datetime(2026, 12, 26, 9, 0, tzinfo=tz),
                    _make_piko_data(daily_energy=0.5, producing=True, current_power=1100),
                ),
                (
                    t_noon,
                    _make_piko_data(daily_energy=4.2, producing=True, current_power=3650),
                ),
                (
                    datetime(2026, 12, 26, 15, 0, tzinfo=tz),
                    _make_piko_data(daily_energy=8.1, producing=True, current_power=900),
                ),
                (
                    datetime(2026, 12, 27, 0, 3, tzinfo=tz),
                    _make_piko_data(daily_energy=0.0, producing=False, current_power=0),
                ),
            ]
            for poll_time, payload in polls[:3]:
                client.async_fetch_data.return_value = payload
                with patch.object(coord_mod.dt_util, "now", return_value=poll_time):
                    coord.data = await coord._async_update_data()

            self.assertEqual(peak_power.native_value, 3650)
            self.assertEqual(peak_time.native_value, t_noon)

            # Midnight poll resets daily_peak_power to 0 and daily_peak_time to None
            client.async_fetch_data.return_value = polls[3][1]
            with patch.object(coord_mod.dt_util, "now", return_value=polls[3][0]):
                coord.data = await coord._async_update_data()

            self.assertEqual(peak_power.native_value, 0)
            self.assertIsNone(peak_time.native_value)

    async def test_daily_peak_extra_stored_data_and_restore_orders(self) -> None:
        tz = timezone(timedelta(hours=1))
        t_peak = datetime(2026, 12, 26, 12, 15, tzinfo=tz)
        t_restart = datetime(2026, 12, 26, 14, 0, tzinfo=tz)

        with ha_module_context("coordinator", "sensor") as (coord_mod, sensor_mod):
            extra_cls = sensor_mod.KostalPikoDailyPeakExtraStoredData
            power_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_peak_power"
            )
            time_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_peak_time"
            )
            entry = SimpleNamespace(
                unique_id="9050500000123",
                entry_id="entry_peak",
                title="PIKO 5.5",
                options={},
            )
            client = SimpleNamespace(base_url="http://192.168.1.50")
            meta = _make_device_info()

            # Extra stored data serializes cleanly to JSON for both power and datetime sensors
            coord_save = _make_coordinator(coord_mod, entry=entry, client=client, meta=meta)
            coord_save.daily_peak_tracker.update(3400, t_peak)
            save_power = sensor_mod.KostalPikoDailyPeakSensor(coord_save, power_desc)
            save_time = sensor_mod.KostalPikoDailyPeakSensor(coord_save, time_desc)

            power_dict = save_power.extra_restore_state_data.as_dict()
            time_dict = save_time.extra_restore_state_data.as_dict()
            json.dumps(power_dict)
            json.dumps(time_dict)

            parsed_time = extra_cls.from_dict(time_dict)
            self.assertIsNotNone(parsed_time)
            assert parsed_time is not None
            self.assertEqual(parsed_time.native_value, t_peak)
            self.assertEqual(parsed_time.peak_power, 3400)
            self.assertEqual(parsed_time.peak_date, "2026-12-26")

            # Bool / non-finite peak_power is ignored safely in from_dict
            bad_extra = extra_cls.from_dict(
                {
                    "native_value": 100,
                    "native_unit_of_measurement": "W",
                    "peak_date": 123,
                    "peak_power": True,
                    "peak_time": 456,
                }
            )
            self.assertIsNotNone(bad_extra)
            assert bad_extra is not None
            self.assertIsNone(bad_extra.peak_date)
            self.assertIsNone(bad_extra.peak_power)
            self.assertIsNone(bad_extra.peak_time)

            # Daytime restart: both restore orders recover 3400 W @ 12:15 over live 1800 W @ 14:00
            for order in (("power", "time"), ("time", "power")):
                with self.subTest(order=order):
                    coord = _make_coordinator(
                        coord_mod,
                        entry=entry,
                        client=client,
                        meta=meta,
                        data=_make_piko_data(producing=True, current_power=1800),
                    )
                    coord.daily_peak_tracker.update(1800, t_restart)
                    coord.async_update_listeners = MagicMock()

                    s_power = sensor_mod.KostalPikoDailyPeakSensor(coord, power_desc)
                    s_time = sensor_mod.KostalPikoDailyPeakSensor(coord, time_desc)
                    s_power.async_get_last_extra_data = AsyncMock(
                        return_value=SimpleNamespace(as_dict=power_dict.copy)
                    )
                    s_time.async_get_last_extra_data = AsyncMock(
                        return_value=SimpleNamespace(as_dict=time_dict.copy)
                    )

                    sensors = (
                        (s_power, s_time) if order[0] == "power" else (s_time, s_power)
                    )
                    with (
                        patch.object(
                            sensor_mod.KostalPikoSensor,
                            "async_added_to_hass",
                            new_callable=AsyncMock,
                        ),
                        patch.object(
                            coord_mod.dt_util, "now", return_value=t_restart
                        ),
                    ):
                        await sensors[0].async_added_to_hass()
                        # Even after only the first sensor restores, both values are recovered
                        self.assertEqual(s_power.native_value, 3400)
                        self.assertEqual(s_time.native_value, t_peak)
                        self.assertEqual(coord.async_update_listeners.call_count, 1)

                        await sensors[1].async_added_to_hass()
                        # Second sensor is an idempotent no-op
                        self.assertEqual(coord.async_update_listeners.call_count, 1)
                        self.assertEqual(s_power.native_value, 3400)
                        self.assertEqual(s_time.native_value, t_peak)

            # Daytime restart where live power beats stored peak keeps live peak + time
            coord_higher = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(producing=True, current_power=4100),
            )
            coord_higher.daily_peak_tracker.update(4100, t_restart)
            coord_higher.async_update_listeners = MagicMock()
            s_hi_power = sensor_mod.KostalPikoDailyPeakSensor(coord_higher, power_desc)
            s_hi_time = sensor_mod.KostalPikoDailyPeakSensor(coord_higher, time_desc)
            s_hi_power.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=power_dict.copy)
            )
            s_hi_time.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=time_dict.copy)
            )
            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    new_callable=AsyncMock,
                ),
                patch.object(coord_mod.dt_util, "now", return_value=t_restart),
            ):
                await s_hi_power.async_added_to_hass()
                await s_hi_time.async_added_to_hass()
            self.assertEqual(s_hi_power.native_value, 4100)
            self.assertEqual(s_hi_time.native_value, t_restart)
            coord_higher.async_update_listeners.assert_not_called()

            # Overnight restart on next day discards yesterday's peak cleanly
            t_next_morning = datetime(2026, 12, 27, 2, 0, tzinfo=tz)
            coord_next = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(producing=False, current_power=0),
            )
            coord_next.daily_peak_tracker.update(0, t_next_morning)
            s_next_power = sensor_mod.KostalPikoDailyPeakSensor(coord_next, power_desc)
            s_next_time = sensor_mod.KostalPikoDailyPeakSensor(coord_next, time_desc)
            s_next_power.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=power_dict.copy)
            )
            s_next_time.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=time_dict.copy)
            )
            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    new_callable=AsyncMock,
                ),
                patch.object(coord_mod.dt_util, "now", return_value=t_next_morning),
            ):
                await s_next_power.async_added_to_hass()
                await s_next_time.async_added_to_hass()
            self.assertEqual(s_next_power.native_value, 0)
            self.assertIsNone(s_next_time.native_value)

            # UTC-serialized peak_time crossing local midnight maps to local date cleanly
            coord_tz = _make_coordinator(coord_mod, entry=entry, client=client, meta=meta)
            utc_peak = datetime(2026, 12, 25, 23, 30, tzinfo=UTC)
            with patch.object(coord_mod.dt_util, "now", return_value=t_restart):
                self.assertTrue(
                    coord_tz.seed_daily_peak(1500, peak_date=None, peak_time=utc_peak)
                )
            self.assertEqual(coord_tz.daily_peak_power, 1500)
            self.assertEqual(coord_tz.daily_peak_time, utc_peak.astimezone(tz))

            # Fallback branches when peak_power or peak_time is missing in extra data
            coord_fb_power = _make_coordinator(
                coord_mod, entry=entry, client=client, meta=meta
            )
            s_fb_power = sensor_mod.KostalPikoDailyPeakSensor(coord_fb_power, power_desc)
            fb_power_payload = {
                "native_value": 2750,
                "native_unit_of_measurement": "W",
                "peak_date": "2026-12-26",
                "peak_power": None,
                "peak_time": t_peak.isoformat(),
            }
            s_fb_power.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=fb_power_payload.copy)
            )
            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    new_callable=AsyncMock,
                ),
                patch.object(coord_mod.dt_util, "now", return_value=t_restart),
            ):
                await s_fb_power.async_added_to_hass()
            self.assertEqual(coord_fb_power.daily_peak_power, 2750)
            self.assertEqual(coord_fb_power.daily_peak_time, t_peak)

            for raw_native_time in (t_peak, t_peak.isoformat()):
                with self.subTest(raw_native_time=type(raw_native_time).__name__):
                    coord_fb_time = _make_coordinator(
                        coord_mod, entry=entry, client=client, meta=meta
                    )
                    s_fb_time = sensor_mod.KostalPikoDailyPeakSensor(
                        coord_fb_time, time_desc
                    )
                    fb_time_payload = {
                        "native_value": raw_native_time,
                        "native_unit_of_measurement": None,
                        "peak_date": "2026-12-26",
                        "peak_power": 2800,
                        "peak_time": "not-a-timestamp",
                    }
                    s_fb_time.async_get_last_extra_data = AsyncMock(
                        return_value=SimpleNamespace(as_dict=fb_time_payload.copy)
                    )
                    with (
                        patch.object(
                            sensor_mod.KostalPikoSensor,
                            "async_added_to_hass",
                            new_callable=AsyncMock,
                        ),
                        patch.object(coord_mod.dt_util, "now", return_value=t_restart),
                    ):
                        await s_fb_time.async_added_to_hass()
                    self.assertEqual(coord_fb_time.daily_peak_power, 2800)
                    self.assertEqual(coord_fb_time.daily_peak_time, t_peak)

            # Seeding notifies already-registered sibling listener without self-notifying
            coord_live = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(producing=True, current_power=1800),
            )
            coord_live.daily_peak_tracker.update(1800, t_restart)
            sibling_notified = MagicMock()
            coord_live._listeners["sibling"] = (sibling_notified, None)
            s_notify = sensor_mod.KostalPikoDailyPeakSensor(coord_live, power_desc)
            s_notify._handle_coordinator_update = MagicMock()
            s_notify.async_get_last_extra_data = AsyncMock(
                return_value=SimpleNamespace(as_dict=power_dict.copy)
            )

            async def _subscribe_self() -> None:
                coord_live._listeners["self"] = (
                    s_notify._handle_coordinator_update,
                    None,
                )

            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    side_effect=_subscribe_self,
                ),
                patch.object(coord_mod.dt_util, "now", return_value=t_restart),
            ):
                await s_notify.async_added_to_hass()
            sibling_notified.assert_called_once()
            s_notify._handle_coordinator_update.assert_not_called()
            self.assertIn("self", coord_live._listeners)

            # Concurrent startup: daily_peak_power seeding must not fire RestoreSensor early
            daily_energy_desc = next(
                d for d in sensor_mod.SENSOR_DESCRIPTIONS if d.key == "daily_energy"
            )
            coord_race = _make_coordinator(
                coord_mod,
                entry=entry,
                client=client,
                meta=meta,
                data=_make_piko_data(
                    daily_energy=0.0, producing=True, current_power=1800
                ),
            )
            coord_race.daily_peak_tracker.update(1800, t_restart)

            s_energy = sensor_mod.KostalPikoRestoreSensor(coord_race, daily_energy_desc)
            s_peak = sensor_mod.KostalPikoDailyPeakSensor(coord_race, power_desc)
            energy_callbacks: list[Any] = []
            s_energy._handle_coordinator_update = MagicMock(
                side_effect=lambda: energy_callbacks.append(s_energy.native_value)
            )
            peak_done = asyncio.Event()

            async def _slow_energy_extra() -> Any:
                await peak_done.wait()
                return SimpleNamespace(
                    as_dict=lambda: {
                        "native_value": 12.5,
                        "native_unit_of_measurement": "kWh",
                        "last_daily_date": "2026-12-26",
                    }
                )

            async def _fast_peak_extra() -> Any:
                return SimpleNamespace(as_dict=power_dict.copy)

            s_energy.async_get_last_extra_data = _slow_energy_extra
            s_peak.async_get_last_extra_data = _fast_peak_extra

            async def _subscribe_entity(entity_self: Any) -> None:
                coord_race._listeners[entity_self.entity_description.key] = (
                    entity_self._handle_coordinator_update,
                    None,
                )
                if entity_self is s_peak:
                    peak_done.set()

            with (
                patch.object(
                    sensor_mod.KostalPikoSensor,
                    "async_added_to_hass",
                    autospec=True,
                    side_effect=_subscribe_entity,
                ),
                patch.object(coord_mod.dt_util, "now", return_value=t_restart),
            ):
                await asyncio.gather(
                    s_energy.async_added_to_hass(),
                    s_peak.async_added_to_hass(),
                )
            self.assertEqual(energy_callbacks, [])
            self.assertEqual(s_energy.native_value, 12.5)
            self.assertEqual(s_peak.native_value, 3400)
            self.assertIn("daily_energy", coord_race._listeners)
            self.assertIn("daily_peak_power", coord_race._listeners)
