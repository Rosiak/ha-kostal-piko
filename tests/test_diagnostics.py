"""Runtime tests for Kostal PIKO diagnostics redaction and error sanitization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import sys
from types import SimpleNamespace
import unittest

from tests._loader import (
    ensure_component_package,
    ha_module_context,
    has_homeassistant,
)

ensure_component_package()

from custom_components.kostal_piko.const import STATUS_FEED_IN_MPP  # noqa: E402
from custom_components.kostal_piko.logic import (  # noqa: E402
    DailyPeakTracker,
    EnergySpikeGuard,
)
from custom_components.kostal_piko.parser import PikoData, PikoDeviceInfo  # noqa: E402


def _make_sample_piko_data(*, inverter_name: str | None) -> PikoData:
    return PikoData(
        current_power=2450,
        total_energy=42000.0,
        daily_energy=7.16,
        status=STATUS_FEED_IN_MPP,
        raw_status="feed in (MPP)",
        string_count=3,
        phase_count=3,
        string1_voltage=330,
        string1_current=4.0,
        string1_power=1320.0,
        string2_voltage=325,
        string2_current=4.0,
        string2_power=1300.0,
        string3_voltage=0,
        string3_current=0.0,
        string3_power=0.0,
        l1_voltage=230,
        l1_power=820,
        l1_current=3.57,
        l2_voltage=231,
        l2_power=815,
        l2_current=3.53,
        l3_voltage=229,
        l3_power=815,
        l3_current=3.56,
        dc_power=2620.0,
        efficiency=93.5,
        producing=True,
        has_problem=False,
        model="PIKO 5.5",
        inverter_name=inverter_name,
        ba_link_present=False,
    )


class TestDiagnosticsRuntime(unittest.IsolatedAsyncioTestCase):
    """Verify diagnostics redacts credentials, identifiers, names, and error hosts."""

    async def test_diagnostics_redacts_all_sensitive_fields_and_error_hosts(
        self,
    ) -> None:
        guard = EnergySpikeGuard(
            last_valid_total_energy=42000.0,
            last_valid_daily_energy=7.16,
        )
        peak_time = datetime(2026, 12, 26, 12, 15, tzinfo=timezone(timedelta(hours=1)))
        peak_tracker = DailyPeakTracker()
        peak_tracker.update(3420, peak_time)
        device_info = PikoDeviceInfo(
            serial_number="9050500000123",
            model="PIKO 5.5",
            name="Roof Inverter Private",
            sw_version="5.44",
            hw_version="01.10",
            string_count=3,
            phase_count=3,
            has_ba_sensor=False,
            model_id="10107003",
        )
        coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://192.168.1.50:8080"),
            device_info_meta=device_info,
            update_interval=timedelta(seconds=30),
            consecutive_failures=2,
            last_error=(
                "Connection error fetching /index.fhtml from "
                "http://192.168.1.50:8080 (netloc 192.168.1.50:8080, "
                "peer 192.168.1.50) reset"
            ),
            energy_guard=guard,
            daily_peak_tracker=peak_tracker,
            poll_ba=False,
            data=_make_sample_piko_data(inverter_name="Namenlos Private (255)"),
        )
        entry = SimpleNamespace(
            title="Private Home Solar",
            data={
                "host": "http://192.168.1.50:8080",
                "username": "pvserver_secret",
                "password": "pvwr_secret_pw",
            },
            options={"scan_interval": 30},
            runtime_data=coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            result = await diag_mod.async_get_config_entry_diagnostics(None, entry)
            redacted = diag_mod.REDACTED

        dumped = json.dumps(result)
        for secret in (
            "192.168.1.50",
            "192.168.1.50:8080",
            "http://192.168.1.50:8080",
            ":8080",
            "pvserver_secret",
            "pvwr_secret_pw",
            "9050500000123",
            "Private Home Solar",
            "Roof Inverter Private",
            "Namenlos Private (255)",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, dumped)

        self.assertEqual(result["entry"]["title"], redacted)
        self.assertEqual(result["entry"]["data"]["host"], redacted)
        self.assertEqual(result["entry"]["data"]["username"], redacted)
        self.assertEqual(result["entry"]["data"]["password"], redacted)
        self.assertEqual(result["entry"]["options"], {"scan_interval": 30})
        self.assertEqual(result["device_info"]["serial_number"], redacted)
        self.assertEqual(result["device_info"]["name"], redacted)
        self.assertEqual(result["data"]["inverter_name"], redacted)
        self.assertEqual(
            result["coordinator"]["last_error"],
            (
                f"Connection error fetching /index.fhtml from {redacted} "
                f"(netloc {redacted}, peer {redacted}) reset"
            ),
        )

        # Non-sensitive diagnostics metadata remains intact
        self.assertEqual(result["device_info"]["model"], "PIKO 5.5")
        self.assertEqual(result["coordinator"]["update_interval_seconds"], 30.0)
        self.assertEqual(result["coordinator"]["consecutive_failures"], 2)
        self.assertEqual(result["coordinator"]["daily_peak_power"], 3420)
        self.assertEqual(result["coordinator"]["daily_peak_time"], peak_time.isoformat())
        self.assertEqual(result["data"]["current_power"], 2450)
        self.assertEqual(result["data"]["total_energy"], 42000.0)

        # Stubs must not leak into sys.modules when real Home Assistant is absent
        if not has_homeassistant():
            self.assertNotIn("homeassistant", sys.modules)
            self.assertNotIn("homeassistant.components.diagnostics", sys.modules)
            self.assertNotIn("custom_components.kostal_piko.diagnostics", sys.modules)

    async def test_diagnostics_handles_none_data_none_error_and_bare_host(
        self,
    ) -> None:
        coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://piko.lan"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-PRIVATE-99",
                model="PIKO 3.6",
                name="Garage PIKO",
                sw_version=None,
                hw_version=None,
                string_count=2,
                phase_count=1,
                has_ba_sensor=False,
            ),
            update_interval=None,
            consecutive_failures=1,
            last_error="Timeout fetching /index.fhtml from http://piko.lan (piko.lan)",
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        entry = SimpleNamespace(
            title="PIKO 3.6",
            data={
                "host": " piko.lan ",
                "username": "user1",
                "password": "pw1",
            },
            options={},
            runtime_data=coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            result = await diag_mod.async_get_config_entry_diagnostics(None, entry)
            redacted = diag_mod.REDACTED

            coordinator.last_error = None
            result_no_err = await diag_mod.async_get_config_entry_diagnostics(
                None, entry
            )

        dumped = json.dumps(result)
        for secret in ("piko.lan", "user1", "pw1", "SN-PRIVATE-99", "Garage PIKO"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, dumped)

        self.assertEqual(
            result["coordinator"]["last_error"],
            f"Timeout fetching /index.fhtml from {redacted} ({redacted})",
        )
        self.assertIsNone(result["coordinator"]["update_interval_seconds"])
        self.assertIsNone(result["data"])
        self.assertIsNone(result_no_err["coordinator"]["last_error"])

    async def test_diagnostics_redacts_ipv6_netloc_and_title(self) -> None:
        coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://[2001:db8::1]:8080"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-IPV6-01",
                model="PIKO 5.5",
                name="North Array",
                sw_version="5.44",
                hw_version=None,
                string_count=2,
                phase_count=3,
                has_ba_sensor=False,
            ),
            update_interval=timedelta(seconds=30),
            consecutive_failures=1,
            last_error=(
                "Cannot connect to host [2001:db8::1]:8080 "
                "(2001:db8::1) via http://[2001:db8::1]:8080"
            ),
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        entry = SimpleNamespace(
            title="IPv6 Roof Inverter",
            data={
                "host": "http://[2001:db8::1]:8080",
                "username": "user_ipv6",
                "password": "pw_ipv6",
            },
            options={},
            runtime_data=coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            result = await diag_mod.async_get_config_entry_diagnostics(None, entry)
            redacted = diag_mod.REDACTED

        dumped = json.dumps(result)
        for secret in (
            "2001:db8::1",
            "[2001:db8::1]:8080",
            ":8080",
            "IPv6 Roof Inverter",
            "North Array",
            "SN-IPV6-01",
            "user_ipv6",
            "pw_ipv6",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, dumped)

        self.assertEqual(result["entry"]["title"], redacted)
        self.assertEqual(
            result["coordinator"]["last_error"],
            f"Cannot connect to host {redacted} ({redacted}) via {redacted}",
        )

    async def test_diagnostics_redacts_resolved_ip_case_mismatch_and_redirect_url(
        self,
    ) -> None:
        coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://piko.lan"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-DNS-01",
                model="PIKO 5.5",
                name="South Roof",
                sw_version="5.44",
                hw_version=None,
                string_count=2,
                phase_count=3,
                has_ba_sensor=False,
            ),
            update_interval=timedelta(seconds=30),
            consecutive_failures=3,
            last_error=(
                "Connection error fetching /index.fhtml from PIKO.LAN at 12:34:56: "
                "Connect call failed ('198.51.100.42', 80); "
                "redirected to https://other.example.local/login "
                "(HTTP 502, version 1.2.3, status 404)"
            ),
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        entry = SimpleNamespace(
            title="PIKO DNS Entry",
            data={
                "host": "http://piko.lan",
                "username": "dns_user",
                "password": "dns_password",
            },
            options={},
            runtime_data=coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            result = await diag_mod.async_get_config_entry_diagnostics(None, entry)
            redacted = diag_mod.REDACTED

        dumped = json.dumps(result)
        for secret in (
            "piko.lan",
            "PIKO.LAN",
            "198.51.100.42",
            "other.example.local",
            "https://other.example.local/login",
            "dns_user",
            "dns_password",
            "SN-DNS-01",
            "South Roof",
            "PIKO DNS Entry",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, dumped)

        self.assertEqual(
            result["coordinator"]["last_error"],
            (
                f"Connection error fetching /index.fhtml from {redacted} at 12:34:56: "
                f"Connect call failed ('{redacted}', 80); "
                f"redirected to {redacted} "
                "(HTTP 502, version 1.2.3, status 404)"
            ),
        )

    async def test_diagnostics_redacts_non_canonical_ipv6_and_preserves_normal_text(
        self,
    ) -> None:
        coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://[2001:0db8::0001]:8080"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-IPV6-02",
                model="PIKO 5.5",
                name="West Roof",
                sw_version="5.44",
                hw_version=None,
                string_count=2,
                phase_count=3,
                has_ba_sensor=False,
            ),
            update_interval=timedelta(seconds=30),
            consecutive_failures=1,
            last_error=(
                "Connect call failed ('2001:db8::1', 8080) and "
                "peer [2001:db8::1]:8080 / [2001:db8::2]:9090 / "
                "fe80::1: connection refused / ::ffff:198.51.100.42 / "
                "198.51.100.99:8443; "
                "meta 12:34:56 fw 05.35/06.04 oid 1.3.6.1.4.1 "
                "badip 999.1.2.3 mac de:ad:be:ef:00:11 ns foo::bar HTTP 500"
            ),
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        entry = SimpleNamespace(
            title="Non-Canonical IPv6",
            data={
                "host": "http://[2001:0db8::0001]:8080",
                "username": "v6_user",
                "password": "v6_password",
            },
            options={},
            runtime_data=coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            result = await diag_mod.async_get_config_entry_diagnostics(None, entry)
            redacted = diag_mod.REDACTED
            fallback_only = diag_mod._sanitize_error(
                "Error from 198.51.100.42:8080 via https://other.example.local/login",
                [],
            )

        dumped = json.dumps(result)
        for secret in (
            "2001:db8::1",
            "2001:0db8::0001",
            "2001:db8::2",
            ":9090",
            "fe80::1",
            "198.51.100.42",
            "198.51.100.99",
            ":8443",
            "v6_user",
            "v6_password",
            "SN-IPV6-02",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, dumped)

        self.assertEqual(
            result["coordinator"]["last_error"],
            (
                f"Connect call failed ('{redacted}', 8080) and "
                f"peer {redacted} / {redacted} / "
                f"{redacted}: connection refused / {redacted} / "
                f"{redacted}; "
                "meta 12:34:56 fw 05.35/06.04 oid 1.3.6.1.4.1 "
                "badip 999.1.2.3 mac de:ad:be:ef:00:11 ns foo::bar HTTP 500"
            ),
        )
        self.assertEqual(
            fallback_only,
            f"Error from {redacted} via {redacted}",
        )

    async def test_diagnostics_handles_scoped_ipv6_bare_ipv6_and_prefix_collisions(
        self,
    ) -> None:
        # 1. Scoped IPv6 in entry/client must not crash and must redact zone forms
        scoped_coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://[fe80::1%25eth0]:8080"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-SCOPE-01",
                model="PIKO 5.5",
                name="Scoped Array",
                sw_version="5.44",
                hw_version=None,
                string_count=2,
                phase_count=3,
                has_ba_sensor=False,
            ),
            update_interval=timedelta(seconds=30),
            consecutive_failures=1,
            last_error=(
                "Failed fetching http://[fe80::1%25eth0]:8080/index.fhtml: "
                "Cannot connect to [fe80::1%25eth0]:8080 "
                "('fe80::1%eth0', 8080) or fe80::1%eth0:8080"
            ),
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        scoped_entry = SimpleNamespace(
            title="Scoped IPv6 Entry",
            data={
                "host": "http://[fe80::1%25eth0]:8080",
                "username": "scope_user",
                "password": "scope_password",
            },
            options={},
            runtime_data=scoped_coordinator,
        )

        # 2. Bare unbracketed IPv6 host must not extract "2001" or mangle text
        bare_coordinator = SimpleNamespace(
            client=SimpleNamespace(base_url="http://[2001:0db8::0001]"),
            device_info_meta=PikoDeviceInfo(
                serial_number="SN-BARE-01",
                model="PIKO 5.5",
                name="Bare IPv6 Array",
                sw_version="5.44",
                hw_version=None,
                string_count=2,
                phase_count=3,
                has_ba_sensor=False,
            ),
            update_interval=timedelta(seconds=30),
            consecutive_failures=1,
            last_error="Code 2001 timeout connecting to 2001:db8::1 (2001:0db8::0001)",
            energy_guard=EnergySpikeGuard(),
            poll_ba=False,
            data=None,
        )
        bare_entry = SimpleNamespace(
            title="Bare IPv6 Entry",
            data={
                "host": "2001:0db8::0001",
                "username": "bare_user",
                "password": "bare_password",
            },
            options={},
            runtime_data=bare_coordinator,
        )

        with ha_module_context("diagnostics") as (diag_mod,):
            redacted = diag_mod.REDACTED
            scoped_result = await diag_mod.async_get_config_entry_diagnostics(
                None, scoped_entry
            )
            bare_values = diag_mod._extract_host_values("2001:0db8::0001")
            bare_result = await diag_mod.async_get_config_entry_diagnostics(
                None, bare_entry
            )

            # 3. Prefix-collision checks (URLs and IPs redacted before literal host match)
            prefix_cases = (
                (
                    "http://piko.lan",
                    "Redirected to http://piko.lan.internal.corp/login",
                    f"Redirected to {redacted}",
                    ("piko.lan", "internal.corp", "/login"),
                ),
                (
                    "http://192.168.1.5",
                    (
                        "Connect call failed ('192.168.1.50', 80) "
                        "via http://192.168.1.50:8080/login"
                    ),
                    f"Connect call failed ('{redacted}', 80) via {redacted}",
                    ("192.168.1.5", "192.168.1.50", ":8080", "/login"),
                ),
                (
                    "http://[2001:db8::1]",
                    "Connect call failed ('2001:db8::1234', 80)",
                    f"Connect call failed ('{redacted}', 80)",
                    ("2001:db8::1", "1234"),
                ),
                (
                    "http://192.168.1.50",
                    "Error 192.168.1.50:8080",
                    f"Error {redacted}",
                    ("192.168.1.50", ":8080"),
                ),
            )
            for raw_host, raw_error, expected, forbidden in prefix_cases:
                with self.subTest(raw_host=raw_host, raw_error=raw_error):
                    sanitized = diag_mod._sanitize_error(
                        raw_error, diag_mod._extract_host_values(raw_host)
                    )
                    self.assertEqual(sanitized, expected)
                    assert sanitized is not None
                    for token in forbidden:
                        self.assertNotIn(token, sanitized)

        scoped_dumped = json.dumps(scoped_result)
        for secret in ("fe80::1", "eth0", "25eth0", "scope_user", "scope_password"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, scoped_dumped)
        self.assertEqual(
            scoped_result["coordinator"]["last_error"],
            (
                f"Failed fetching {redacted}: "
                f"Cannot connect to {redacted} ('{redacted}', 8080) or {redacted}"
            ),
        )

        self.assertNotIn("2001", bare_values)
        self.assertIn("2001:db8::1", bare_values)
        self.assertEqual(
            bare_result["coordinator"]["last_error"],
            f"Code 2001 timeout connecting to {redacted} ({redacted})",
        )
