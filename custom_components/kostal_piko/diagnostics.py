"""Diagnostics support for Kostal PIKO."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict
import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import KostalPikoConfigEntry

TO_REDACT = {
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    "inverter_name",
    "name",
    "serial_number",
    "title",
}

_URL_RE = re.compile(
    r"https?://(?:\[[^\s\[\]'\"><)]+\][^\s'\"><)\]]*|[^\s'\"><)\]]+)",
    re.IGNORECASE,
)
_BRACKETED_IPV6_RE = re.compile(
    r"\[([0-9A-Fa-f:.]+(?:%[0-9A-Za-z_-]+(?:\.[0-9A-Za-z_-]+)*)?)\](?::(\d{1,5}))?"
)
_BARE_IPV6_RE = re.compile(
    r"(?<![0-9A-Za-z.])(?<![0-9A-Fa-f:]:)"
    r"([0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,8}"
    r"(?:\.\d{1,3}){0,3}(?:%[0-9A-Za-z_-]+(?:\.[0-9A-Za-z_-]+)*)?)"
    r"(?::(\d{1,5}))?"
    r"(?![0-9A-Za-z_-]|\.\d)"
)
_IPV4_RE = re.compile(
    r"(?<![0-9A-Za-z._-])(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?(?![0-9A-Za-z_-]|\.\d)"
)


def _is_valid_ip(candidate: str, *, version: int | None = None) -> bool:
    """Return True if candidate is a valid IPv4/IPv6 address."""
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return version is None or addr.version == version


def _redact_url(match: re.Match[str]) -> str:
    """Redact HTTP(S) URLs while preserving trailing sentence punctuation."""
    url = match.group(0)
    trimmed = url.rstrip(".,;:")
    suffix = url[len(trimmed) :]
    return f"{REDACTED}{suffix}"


def _redact_bracketed_ipv6(match: re.Match[str]) -> str:
    """Redact bracketed IPv6 literals (with optional valid port)."""
    if not _is_valid_ip(match.group(1), version=6):
        return match.group(0)
    port = match.group(2)
    if port is not None and int(port) > 65535:
        return f"{REDACTED}:{port}"
    return REDACTED


def _redact_bare_ipv6(match: re.Match[str]) -> str:
    """Redact bare IPv6 literals while preserving surrounding punctuation."""
    candidate = match.group(1)
    port = match.group(2)
    if _is_valid_ip(candidate, version=6):
        if port is not None and int(port) > 65535:
            return f"{REDACTED}:{port}"
        return REDACTED
    if port is None:
        if candidate.endswith(":") and _is_valid_ip(candidate[:-1], version=6):
            return f"{REDACTED}:"
        prefix, sep, suffix = candidate.rpartition(":")
        if (
            sep
            and suffix.isdigit()
            and int(suffix) <= 65535
            and _is_valid_ip(prefix, version=6)
        ):
            return REDACTED
    return match.group(0)


def _redact_ipv4(match: re.Match[str]) -> str:
    """Redact IPv4 literals (with optional valid port)."""
    if not _is_valid_ip(match.group(1), version=4):
        return match.group(0)
    port = match.group(2)
    if port is not None and int(port) > 65535:
        return f"{REDACTED}:{port}"
    return REDACTED


def _extract_host_values(raw_host: Any) -> list[str]:
    """Extract raw host/URL strings, netlocs, and parsed hostnames for error redaction."""
    if not isinstance(raw_host, str):
        return []
    cleaned = raw_host.strip()
    if not cleaned:
        return []
    values = [cleaned]
    if raw_host != cleaned:
        values.append(raw_host)
    if "://" in cleaned:
        candidate = cleaned
    elif _is_valid_ip(cleaned, version=6):
        candidate = f"http://[{cleaned}]"
    else:
        candidate = f"http://{cleaned}"
    port: int | None = None
    try:
        parsed = urlsplit(candidate)
        netloc = parsed.netloc
        hostname = parsed.hostname
    except ValueError:
        netloc = ""
        hostname = None
    else:
        try:
            port = parsed.port
        except ValueError:
            port = None
    if netloc:
        values.append(netloc)
    if hostname:
        values.append(hostname)
        try:
            addr = ipaddress.ip_address(hostname)
        except ValueError:
            addr = None
        if addr is not None:
            if isinstance(addr, ipaddress.IPv6Address):
                base = ipaddress.IPv6Address(int(addr))
                forms = [base.compressed, base.exploded]
                if addr.scope_id:
                    scope_ids = [addr.scope_id]
                    if addr.scope_id.startswith("25") and len(addr.scope_id) > 2:
                        scope_ids.append(addr.scope_id[2:])
                    for scope_id in scope_ids:
                        forms.append(f"{base.compressed}%{scope_id}")
                        forms.append(f"{base.exploded}%{scope_id}")
                for form in forms:
                    values.append(form)
                    values.append(f"[{form}]")
                    if port is not None:
                        values.append(f"[{form}]:{port}")
                        values.append(f"{form}:{port}")
            else:
                values.append(addr.compressed)
                values.append(addr.exploded)
                if port is not None:
                    values.append(f"{addr.compressed}:{port}")
    return values


def _sanitize_error(
    error: str | None, sensitive_values: Iterable[str]
) -> str | None:
    """Replace any sensitive host/URL/IP values inside an error message with REDACTED."""
    if error is None:
        return None
    sanitized = _URL_RE.sub(_redact_url, error)
    sanitized = _BRACKETED_IPV6_RE.sub(_redact_bracketed_ipv6, sanitized)
    sanitized = _BARE_IPV6_RE.sub(_redact_bare_ipv6, sanitized)
    sanitized = _IPV4_RE.sub(_redact_ipv4, sanitized)
    candidates = sorted(
        {value for value in sensitive_values if value},
        key=len,
        reverse=True,
    )
    if candidates:
        pattern = re.compile(
            "|".join(re.escape(value) for value in candidates),
            re.IGNORECASE,
        )
        sanitized = pattern.sub(lambda _: REDACTED, sanitized)
    return sanitized


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: KostalPikoConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a Kostal PIKO config entry."""
    coordinator = entry.runtime_data
    sensitive_values = [
        *_extract_host_values(coordinator.client.base_url),
        *_extract_host_values(entry.data.get(CONF_HOST)),
    ]

    peak_tracker = getattr(coordinator, "daily_peak_tracker", None)
    daily_peak_power = peak_tracker.peak_power if peak_tracker is not None else None
    daily_peak_time = (
        peak_tracker.peak_time.isoformat()
        if peak_tracker is not None and peak_tracker.peak_time is not None
        else None
    )

    return {
        "entry": async_redact_data(
            {
                "title": entry.title,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT,
        ),
        "device_info": async_redact_data(
            asdict(coordinator.device_info_meta), TO_REDACT
        ),
        "coordinator": {
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "consecutive_failures": coordinator.consecutive_failures,
            "last_error": _sanitize_error(coordinator.last_error, sensitive_values),
            "last_valid_total_energy": coordinator.energy_guard.last_valid_total_energy,
            "last_valid_daily_energy": coordinator.energy_guard.last_valid_daily_energy,
            "daily_peak_power": daily_peak_power,
            "daily_peak_time": daily_peak_time,
            "poll_ba": coordinator.poll_ba,
        },
        "data": (
            async_redact_data(asdict(coordinator.data), TO_REDACT)
            if coordinator.data is not None
            else None
        ),
    }
