"""Unit tests for the async Kostal PIKO HTTP client."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from tests._loader import FIXTURES_DIR, ensure_aiohttp_stub, ensure_component_package

ensure_component_package()
ensure_aiohttp_stub()

import aiohttp  # noqa: E402

from custom_components.kostal_piko.api import (  # noqa: E402
    KostalPikoAuthError,
    KostalPikoClient,
    KostalPikoConnectionError,
    KostalPikoParseError,
    normalize_host,
)
from custom_components.kostal_piko.const import STATUS_ERROR  # noqa: E402


class _FakeResponse:
    def __init__(
        self,
        status: int,
        body: bytes = b"",
        *,
        charset: str | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.charset = charset

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeSession:
    def __init__(self, routes: dict[str, _FakeResponse | Exception]) -> None:
        self.routes = routes
        self.calls: list[str] = []
        self.call_kwargs: list[dict[str, object]] = []

    def get(self, url: str, **kwargs: object) -> _FakeResponse:
        self.calls.append(url)
        self.call_kwargs.append(dict(kwargs))
        for path, outcome in self.routes.items():
            if url.endswith(path):
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
        return _FakeResponse(404)


class TestKostalPikoClient(unittest.IsolatedAsyncioTestCase):
    """Test KostalPikoClient behavior against mocked HTTP responses."""

    def test_normalize_host(self) -> None:
        self.assertEqual(normalize_host("192.168.1.50"), "http://192.168.1.50")
        self.assertEqual(normalize_host(" http://192.168.1.50/ "), "http://192.168.1.50")
        self.assertEqual(
            normalize_host("http://192.168.1.50/index.fhtml"), "http://192.168.1.50"
        )
        self.assertEqual(
            normalize_host("http://192.168.1.50:8080/Solar2.fhtml?x=1"),
            "http://192.168.1.50:8080",
        )
        self.assertEqual(normalize_host("https://piko.local/"), "https://piko.local")
        self.assertEqual(normalize_host("HTTP://192.168.1.50"), "http://192.168.1.50")
        self.assertEqual(
            normalize_host("http://[::1]:8080/index.fhtml"), "http://[::1]:8080"
        )
        self.assertEqual(normalize_host("::1"), "http://[::1]")
        self.assertEqual(normalize_host("2001:0db8::0001"), "http://[2001:db8::1]")
        self.assertEqual(normalize_host("fe80::1%eth0"), "http://[fe80::1%25eth0]")
        for bad_host in (
            "   ",
            "ftp://192.168.1.50",
            "http://user:pass@192.168.1.50",
            "http://",
            "http://192.168.1.50:99999",
            "http://192.168.1.50:0",
            "192.168.1.50:0",
            "192.168.1.50\t",
            "\t192.168.1.50",
            "http://192.168.1.50\t:80",
            "http://192.168.1.50\r",
            "http://192.168.1.50\n",
            "http://192.168.1.50\r\n",
            "http://192.168.1.50/\x00",
            "192.168.1.50\x1f",
            "192.168.1.50\x7f",
            "http://192.168.1.50\\index.fhtml",
            "192.168.1.50\\evil",
        ):
            with self.subTest(bad_host=bad_host), self.assertRaises(ValueError):
                normalize_host(bad_host)

    def test_normalize_host_never_echoes_secrets_in_errors(self) -> None:
        cases = (
            ("   ", "Host must not be empty"),
            ("http://user:supersecret@192.168.1.50\n", "Invalid host"),
            ("http://user:my supersecret@192.168.1.50", "Invalid host"),
            ("http://user:super\\secret@192.168.1.50", "Invalid host"),
            ("pvserver:supersecret", "Invalid port"),
            ("user:supersecret://192.168.1.50", "Unsupported URL scheme"),
            ("http:///user:supersecret@192.168.1.50", "Invalid host"),
            (
                "http://user:supersecret@192.168.1.50",
                "Embedded credentials in host URL are not allowed",
            ),
            ("http://[user:supersecret", "Invalid host"),
        )
        for bad_host, expected_msg in cases:
            with self.subTest(bad_host=bad_host):
                with self.assertRaises(ValueError) as ctx:
                    normalize_host(bad_host)
                self.assertEqual(str(ctx.exception), expected_msg)
                self.assertNotIn("supersecret", str(ctx.exception))
                self.assertNotIn("secret", str(ctx.exception))
                self.assertIsNone(ctx.exception.__cause__)

    async def test_get_text_respects_utf8_charset_and_falls_back_on_unknown_charset(
        self,
    ) -> None:
        cells = "".join(
            f'<tr><td bgcolor="#FFFFFF">{val}</td></tr>'
            for val in ("0", "5000", "1.0", "0", "230", "0.0", "0")
        )
        html = (
            "<html><body><table>"
            f"{cells}"
            '<tr><td>Status</td><td colspan="4">Störung</td></tr>'
            "</table></body></html>"
        )

        # UTF-8 response charset decodes "Störung" cleanly without mojibake
        utf8_session = _FakeSession(
            {"/index.fhtml": _FakeResponse(200, html.encode("utf-8"), charset="utf-8")}
        )
        utf8_client = KostalPikoClient(utf8_session, "192.168.1.50")
        utf8_text = await utf8_client._async_get_text("/index.fhtml")
        assert utf8_text is not None
        self.assertIn("Störung", utf8_text)
        self.assertNotIn("StÃ¶rung", utf8_text)
        utf8_data = await utf8_client.async_fetch_data()
        self.assertEqual(utf8_data.raw_status, "Störung")
        self.assertEqual(utf8_data.status, STATUS_ERROR)
        self.assertTrue(utf8_data.has_problem)

        # Unknown charset falls back to iso-8859-1 instead of raising LookupError
        unknown_charset_session = _FakeSession(
            {
                "/index.fhtml": _FakeResponse(
                    200,
                    html.encode("iso-8859-1"),
                    charset="x-unknown-kostal-charset",
                )
            }
        )
        fallback_client = KostalPikoClient(unknown_charset_session, "192.168.1.50")
        fallback_text = await fallback_client._async_get_text("/index.fhtml")
        assert fallback_text is not None
        self.assertIn("Störung", fallback_text)
        fallback_data = await fallback_client.async_fetch_data()
        self.assertEqual(fallback_data.raw_status, "Störung")
        self.assertEqual(fallback_data.status, STATUS_ERROR)
        self.assertTrue(fallback_data.has_problem)

        # Missing charset defaults to iso-8859-1
        default_session = _FakeSession(
            {
                "/index.fhtml": _FakeResponse(
                    200, html.encode("iso-8859-1"), charset=None
                )
            }
        )
        default_client = KostalPikoClient(default_session, "192.168.1.50")
        default_text = await default_client._async_get_text("/index.fhtml")
        assert default_text is not None
        self.assertIn("Störung", default_text)

    async def test_device_info_and_fetch_with_ba(self) -> None:
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "index55_de.html").read_bytes()
            ),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2.html").read_bytes()
            ),
            "/Info.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "info.html").read_bytes()
            ),
            "/BA.fhtml": _FakeResponse(200, (FIXTURES_DIR / "ba.html").read_bytes()),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "192.168.1.50")

        info = await client.async_get_device_info()
        self.assertEqual(info.serial_number, "9050500000123")
        self.assertEqual(info.model, "PIKO 5.5")
        self.assertEqual(info.sw_version, "05.35 / 06.04")
        self.assertEqual(info.hw_version, "01.10")
        self.assertEqual(info.string_count, 3)
        self.assertEqual(info.phase_count, 3)
        self.assertTrue(info.has_ba_sensor)

        data = await client.async_fetch_data(include_ba=True)
        self.assertEqual(data.current_power, 112)
        self.assertIsNotNone(data.ba)
        assert data.ba is not None
        self.assertEqual(data.ba.consumption_total, 1235.0)
        self.assertTrue(session.call_kwargs)
        for kwargs in session.call_kwargs:
            headers = kwargs.get("headers")
            self.assertIsInstance(headers, dict)
            self.assertEqual(headers["Connection"], "close")
            self.assertEqual(headers["Authorization"], "Basic cHZzZXJ2ZXI6cHZ3cg==")
            self.assertNotIn("auth", kwargs)

    async def test_device_info_and_data_fetches_index_only_once(self) -> None:
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "index55_de.html").read_bytes()
            ),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2.html").read_bytes()
            ),
            "/Info.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "info.html").read_bytes()
            ),
            "/BA.fhtml": _FakeResponse(200, (FIXTURES_DIR / "ba.html").read_bytes()),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "192.168.1.50")

        info, data = await client.async_get_device_info_and_data()
        index_calls = [call for call in session.calls if call.endswith("/index.fhtml")]
        self.assertEqual(len(index_calls), 1)
        self.assertEqual(info.serial_number, "9050500000123")
        self.assertEqual(info.model, "PIKO 5.5")
        self.assertTrue(info.has_ba_sensor)
        self.assertEqual(data.current_power, 112)
        self.assertIsNotNone(data.ba)
        assert data.ba is not None
        self.assertEqual(data.ba.solar_generator_power, 3450.0)
        self.assertEqual(data.ba.battery_power, 1200.0)
        self.assertEqual(data.ba.grid_power, 100.0)
        for kwargs in session.call_kwargs:
            headers = kwargs.get("headers")
            self.assertIsInstance(headers, dict)
            self.assertEqual(headers["Connection"], "close")
            self.assertEqual(headers["Authorization"], "Basic cHZzZXJ2ZXI6cHZ3cg==")
            self.assertNotIn("auth", kwargs)

    async def test_ba_404_disables_ba_sensor(self) -> None:
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "index36_en.html").read_bytes()
            ),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2.html").read_bytes()
            ),
            "/Info.fhtml": _FakeResponse(404),
            "/BA.fhtml": _FakeResponse(404),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "http://piko.local")

        info = await client.async_get_device_info()
        self.assertFalse(info.has_ba_sensor)
        self.assertEqual(info.string_count, 2)
        self.assertEqual(info.phase_count, 1)

        data = await client.async_fetch_data(include_ba=False)
        self.assertIsNone(data.ba)
        self.assertFalse(any(call.endswith("/BA.fhtml") for call in session.calls[-1:]))

    async def test_live_piko_55_fixtures_skip_empty_ba(self) -> None:
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "index55_en_live.html").read_bytes()
            ),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2_live.html").read_bytes()
            ),
            "/Info.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "info_live.html").read_bytes()
            ),
            "/BA.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "ba_empty_live.html").read_bytes()
            ),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "192.168.1.50")

        info, initial_data = await client.async_get_device_info_and_data()
        self.assertEqual(info.serial_number, "90000XX000000")
        self.assertEqual(info.model, "PIKO 5.5")
        self.assertEqual(info.sw_version, "5.44")
        self.assertEqual(info.model_id, "10107003")
        self.assertIsNone(info.hw_version)
        self.assertEqual(info.string_count, 3)
        self.assertEqual(info.phase_count, 3)
        self.assertFalse(info.has_ba_sensor)
        self.assertEqual(initial_data.current_power, 194)
        self.assertIsNone(initial_data.ba)
        self.assertEqual(
            len([call for call in session.calls if call.endswith("/index.fhtml")]), 1
        )
        # Empty <a href="BA.fhtml"></a> means /BA.fhtml should not be fetched at all
        self.assertFalse(any(call.endswith("/BA.fhtml") for call in session.calls))

        data = await client.async_fetch_data(include_ba=info.has_ba_sensor)
        self.assertEqual(data.current_power, 194)
        self.assertIsNone(data.ba)
        self.assertFalse(any(call.endswith("/BA.fhtml") for call in session.calls))
        for kwargs in session.call_kwargs:
            headers = kwargs.get("headers")
            self.assertIsInstance(headers, dict)
            self.assertEqual(headers["Connection"], "close")
            self.assertEqual(headers["Authorization"], "Basic cHZzZXJ2ZXI6cHZ3cg==")
            self.assertNotIn("auth", kwargs)

    async def test_auth_error_raises(self) -> None:
        for status in (401, 403):
            with self.subTest(status=status):
                session = _FakeSession({"/index.fhtml": _FakeResponse(status)})
                client = KostalPikoClient(session, "192.168.1.50")
                with self.assertRaises(KostalPikoAuthError):
                    await client.async_fetch_data()

    async def test_non_iso_8859_1_password_raises_auth_error(self) -> None:
        session = _FakeSession({})
        with self.assertRaises(KostalPikoAuthError) as ctx:
            KostalPikoClient(session, "192.168.1.50", password="secret€")
        self.assertIsNone(ctx.exception.__cause__)
        self.assertTrue(ctx.exception.__suppress_context__)
        self.assertNotIn("secret€", str(ctx.exception))

    async def test_http_500_on_index_raises_connection_error_without_retry(
        self,
    ) -> None:
        session = _FakeSession({"/index.fhtml": _FakeResponse(500)})
        client = KostalPikoClient(session, "192.168.1.50")
        with self.assertRaises(KostalPikoConnectionError):
            await client.async_fetch_data()
        self.assertEqual(len(session.calls), 1)

    async def test_ba_link_present_true_with_all_zero_nighttime_ba_page(self) -> None:
        index_bytes = (
            (FIXTURES_DIR / "index55_en_live.html")
            .read_text(encoding="iso-8859-1")
            .replace('<a href="BA.fhtml"></a>', '<a href="BA.fhtml">BA sensor</a>')
            .encode("iso-8859-1")
        )
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(200, index_bytes),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2_live.html").read_bytes()
            ),
            "/Info.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "info_live.html").read_bytes()
            ),
            "/BA.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "ba_empty_live.html").read_bytes()
            ),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "192.168.1.50")

        info, data = await client.async_get_device_info_and_data()
        self.assertTrue(info.has_ba_sensor)
        self.assertIsNotNone(data.ba)
        assert data.ba is not None
        self.assertEqual(data.ba.battery_soc, 0.0)
        self.assertEqual(data.ba.consumption_total, 0.0)
        self.assertTrue(any(call.endswith("/BA.fhtml") for call in session.calls))

    async def test_transient_client_error_on_info_is_tolerated(self) -> None:
        routes: dict[str, _FakeResponse | Exception] = {
            "/index.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "index55_en_live.html").read_bytes()
            ),
            "/Solar2.fhtml": _FakeResponse(
                200, (FIXTURES_DIR / "solar2_live.html").read_bytes()
            ),
            "/Info.fhtml": aiohttp.ClientError("temporary reset"),
        }
        session = _FakeSession(routes)
        client = KostalPikoClient(session, "192.168.1.50")

        with patch(
            "custom_components.kostal_piko.api.asyncio.sleep", new_callable=AsyncMock
        ):
            info, data = await client.async_get_device_info_and_data()

        self.assertEqual(info.serial_number, "90000XX000000")
        self.assertEqual(info.sw_version, "5.44")
        self.assertIsNone(info.hw_version)
        self.assertEqual(data.current_power, 194)

    async def test_transient_error_on_speculative_ba_probe_is_tolerated(self) -> None:
        for ba_outcome in (
            aiohttp.ClientError("temporary reset"),
            _FakeResponse(500),
        ):
            with self.subTest(ba_outcome=type(ba_outcome).__name__):
                routes: dict[str, _FakeResponse | Exception] = {
                    "/index.fhtml": _FakeResponse(
                        200, (FIXTURES_DIR / "index36_en.html").read_bytes()
                    ),
                    "/Solar2.fhtml": _FakeResponse(
                        200, (FIXTURES_DIR / "solar2.html").read_bytes()
                    ),
                    "/Info.fhtml": _FakeResponse(404),
                    "/BA.fhtml": ba_outcome,
                }
                session = _FakeSession(routes)
                client = KostalPikoClient(session, "192.168.1.50")

                with patch(
                    "custom_components.kostal_piko.api.asyncio.sleep",
                    new_callable=AsyncMock,
                ):
                    info, data = await client.async_get_device_info_and_data()

                self.assertEqual(info.serial_number, "9050500000123")
                self.assertFalse(info.has_ba_sensor)
                self.assertIsNone(data.ba)
                self.assertEqual(data.current_power, 2336)
                self.assertTrue(any(call.endswith("/BA.fhtml") for call in session.calls))

    async def test_timeout_and_client_error_raise_connection_error(self) -> None:
        with patch(
            "custom_components.kostal_piko.api.asyncio.sleep", new_callable=AsyncMock
        ) as sleep_mock:
            timeout_session = _FakeSession({"/index.fhtml": TimeoutError()})
            client_t = KostalPikoClient(timeout_session, "192.168.1.50")
            with self.assertRaises(KostalPikoConnectionError):
                await client_t.async_fetch_data()
            self.assertEqual(len(timeout_session.calls), 2)
            sleep_mock.assert_awaited_once_with(0.5)

            sleep_mock.reset_mock()
            net_session = _FakeSession({"/index.fhtml": aiohttp.ClientError("refused")})
            client_n = KostalPikoClient(net_session, "192.168.1.50")
            with self.assertRaises(KostalPikoConnectionError):
                await client_n.async_fetch_data()
            self.assertEqual(len(net_session.calls), 2)
            sleep_mock.assert_awaited_once_with(0.5)

    async def test_bad_html_raises_parse_error(self) -> None:
        session = _FakeSession({"/index.fhtml": _FakeResponse(200, b"<html>bad</html>")})
        client = KostalPikoClient(session, "192.168.1.50")
        with self.assertRaises(KostalPikoParseError):
            await client.async_fetch_data()

    async def test_transient_error_retries_once_and_succeeds(self) -> None:
        outcomes: list[_FakeResponse | Exception] = [
            aiohttp.ClientError("reset"),
            _FakeResponse(200, (FIXTURES_DIR / "index55_de.html").read_bytes()),
        ]

        class _FlakySession:
            def __init__(self) -> None:
                self.calls = 0

            def get(self, url: str, **kwargs: object) -> _FakeResponse:
                self.calls += 1
                outcome = outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

        session = _FlakySession()
        client = KostalPikoClient(session, "192.168.1.50")
        with patch(
            "custom_components.kostal_piko.api.asyncio.sleep", new_callable=AsyncMock
        ) as sleep_mock:
            data = await client.async_fetch_data()
        self.assertEqual(session.calls, 2)
        sleep_mock.assert_awaited_once_with(0.5)
        self.assertEqual(data.current_power, 112)
