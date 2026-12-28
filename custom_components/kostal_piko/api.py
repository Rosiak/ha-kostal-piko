"""Async HTTP client for classic Kostal PIKO solar inverters."""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
from urllib.parse import urlsplit

import aiohttp

from .const import DEFAULT_PASSWORD, DEFAULT_TIMEOUT, DEFAULT_USERNAME
from .parser import (
    PikoBAData,
    PikoData,
    PikoDeviceInfo,
    parse_ba_html,
    parse_index_html,
    parse_info_html,
    parse_solar2_html,
)

_LOGGER = logging.getLogger(__name__)


class KostalPikoError(Exception):
    """Base exception for Kostal PIKO errors."""


class KostalPikoAuthError(KostalPikoError):
    """Raised when inverter credentials are rejected (HTTP 401/403)."""


class KostalPikoConnectionError(KostalPikoError):
    """Raised on network, timeout, or unexpected HTTP status errors."""


class KostalPikoParseError(KostalPikoError):
    """Raised when inverter HTML cannot be parsed."""


def normalize_host(host: str) -> str:
    """Normalize inverter host/URL into a clean http(s) origin (scheme + host[:port])."""
    cleaned = host.strip(" ")
    if not cleaned:
        raise ValueError("Host must not be empty")
    if any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\"
        for ch in cleaned
    ):
        raise ValueError("Invalid host")
    if "://" in cleaned:
        scheme, rest = cleaned.split("://", 1)
        scheme = scheme.lower()
        if scheme not in ("http", "https"):
            raise ValueError("Unsupported URL scheme")
        cleaned = f"{scheme}://{rest}"
    else:
        try:
            ipv6_addr = ipaddress.IPv6Address(cleaned)
        except ValueError:
            cleaned = f"http://{cleaned}"
        else:
            if ipv6_addr.scope_id is not None:
                base = ipaddress.IPv6Address(int(ipv6_addr))
                cleaned = f"http://[{base.compressed}%25{ipv6_addr.scope_id}]"
            else:
                cleaned = f"http://[{ipv6_addr.compressed}]"

    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        raise ValueError("Invalid host") from None
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded credentials in host URL are not allowed")

    hostname = parsed.hostname
    if not hostname or any(ch.isspace() for ch in hostname):
        raise ValueError("Invalid host")

    try:
        port = parsed.port
    except ValueError:
        raise ValueError("Invalid port") from None
    if port is not None and port < 1:
        raise ValueError("Invalid port")

    host_part = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        return f"{parsed.scheme}://{host_part}:{port}"
    return f"{parsed.scheme}://{host_part}"


def _encode_basic_auth(username: str, password: str) -> str:
    """Build an RFC 7617 HTTP Basic Authorization header value."""
    try:
        raw = f"{username}:{password}".encode("iso-8859-1")
    except UnicodeEncodeError:
        raise KostalPikoAuthError(
            "Credentials contain unsupported characters"
        ) from None
    token = base64.b64encode(raw).decode("ascii")
    return f"Basic {token}"


class KostalPikoClient:
    """Async client communicating with Kostal PIKO .fhtml web pages."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        username: str = DEFAULT_USERNAME,
        password: str = DEFAULT_PASSWORD,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self.base_url = normalize_host(host)
        self._session = session
        self._headers = {
            "Authorization": _encode_basic_auth(username, password),
            "Connection": "close",
        }
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def _async_get_text(
        self, path: str, *, allow_404: bool = False
    ) -> str | None:
        """Fetch an inverter .fhtml page and decode using response charset or ISO-8859-1."""
        url = f"{self.base_url}{path}"
        last_err: Exception | None = None

        for attempt in range(2):
            try:
                async with self._session.get(
                    url,
                    timeout=self._timeout,
                    headers=self._headers,
                ) as resp:
                    if resp.status in (401, 403):
                        raise KostalPikoAuthError(
                            f"Authentication failed ({resp.status}) on {path}"
                        )
                    if resp.status == 404 and allow_404:
                        return None
                    if resp.status != 200:
                        raise KostalPikoConnectionError(
                            f"Unexpected HTTP {resp.status} on {path}"
                        )
                    raw_bytes = await resp.read()
                    charset = getattr(resp, "charset", None) or "iso-8859-1"
                    try:
                        return raw_bytes.decode(charset, errors="replace")
                    except LookupError:
                        return raw_bytes.decode("iso-8859-1", errors="replace")
            except KostalPikoError:
                raise
            except (TimeoutError, aiohttp.ClientError) as err:
                last_err = err
                if attempt == 0:
                    await asyncio.sleep(0.5)
                    continue

        if isinstance(last_err, TimeoutError):
            raise KostalPikoConnectionError(
                f"Timeout fetching {path} from {self.base_url}"
            ) from last_err
        raise KostalPikoConnectionError(
            f"Connection error fetching {path} from {self.base_url}: {last_err}"
        ) from last_err

    async def async_get_device_info_and_data(self) -> tuple[PikoDeviceInfo, PikoData]:
        """Fetch static inverter metadata, detect topology & BA sensor, and return initial data."""
        index_html = await self._async_get_text("/index.fhtml")
        if index_html is None:
            raise KostalPikoConnectionError("Empty response for /index.fhtml")

        try:
            index_data = parse_index_html(index_html)
        except ValueError as err:
            raise KostalPikoParseError(str(err)) from err

        serial_number: str | None = None
        model: str | None = index_data.model
        sw_version: str | None = None
        hw_version: str | None = None
        model_id: str | None = None
        has_ba_sensor = False
        ba_data: PikoBAData | None = None

        solar2_html = await self._async_get_text("/Solar2.fhtml", allow_404=True)
        if solar2_html:
            s2 = parse_solar2_html(solar2_html)
            if s2.serial_number:
                serial_number = s2.serial_number
            if s2.model:
                model = s2.model
            if s2.sw_version:
                sw_version = s2.sw_version
            if s2.model_id:
                model_id = s2.model_id

        try:
            info_html = await self._async_get_text("/Info.fhtml", allow_404=True)
        except KostalPikoConnectionError as err:
            _LOGGER.debug("Optional /Info.fhtml fetch failed: %s", err)
            info_html = None
        if info_html:
            info_sw, info_hw = parse_info_html(info_html)
            if sw_version is None and info_sw:
                sw_version = info_sw
            if info_hw:
                hw_version = info_hw

        if index_data.ba_link_present is True:
            ba_html = await self._async_get_text("/BA.fhtml", allow_404=True)
            if ba_html:
                ba_data = parse_ba_html(ba_html)
                has_ba_sensor = ba_data is not None
        elif index_data.ba_link_present is None:
            try:
                ba_html = await self._async_get_text("/BA.fhtml", allow_404=True)
            except KostalPikoConnectionError as err:
                _LOGGER.debug("Optional /BA.fhtml probe failed: %s", err)
                ba_html = None
            if ba_html:
                ba_data = parse_ba_html(ba_html, require_non_zero=True)
                has_ba_sensor = ba_data is not None

        if has_ba_sensor:
            index_data.ba = ba_data

        device_info = PikoDeviceInfo(
            serial_number=serial_number,
            model=model,
            name=index_data.inverter_name,
            sw_version=sw_version,
            hw_version=hw_version,
            string_count=index_data.string_count,
            phase_count=index_data.phase_count,
            has_ba_sensor=has_ba_sensor,
            model_id=model_id,
        )
        return device_info, index_data

    async def async_get_device_info(self) -> PikoDeviceInfo:
        """Fetch static inverter metadata and detect topology & BA sensor."""
        device_info, _ = await self.async_get_device_info_and_data()
        return device_info

    async def async_fetch_data(self, *, include_ba: bool = False) -> PikoData:
        """Fetch live telemetry from /index.fhtml and optionally /BA.fhtml."""
        index_html = await self._async_get_text("/index.fhtml")
        if index_html is None:
            raise KostalPikoConnectionError("Empty response for /index.fhtml")

        try:
            data = parse_index_html(index_html)
        except ValueError as err:
            raise KostalPikoParseError(str(err)) from err

        if include_ba:
            ba_html = await self._async_get_text("/BA.fhtml", allow_404=True)
            if ba_html:
                data.ba = parse_ba_html(ba_html)

        return data
