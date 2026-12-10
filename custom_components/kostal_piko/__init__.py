"""The Kostal PIKO integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    KostalPikoAuthError,
    KostalPikoClient,
    KostalPikoError,
)
from .const import (
    CONF_TIMEOUT,
    DEFAULT_PASSWORD,
    DEFAULT_TIMEOUT,
    DEFAULT_USERNAME,
)
from .coordinator import KostalPikoCoordinator

type KostalPikoConfigEntry = ConfigEntry[KostalPikoCoordinator]

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: KostalPikoConfigEntry) -> bool:
    """Set up Kostal PIKO from a config entry."""
    session = async_get_clientsession(hass)
    timeout = int(entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT))
    client = KostalPikoClient(
        session=session,
        host=entry.data[CONF_HOST],
        username=entry.data.get(CONF_USERNAME, DEFAULT_USERNAME),
        password=entry.data.get(CONF_PASSWORD, DEFAULT_PASSWORD),
        timeout=timeout,
    )

    try:
        device_info_meta, initial_data = await client.async_get_device_info_and_data()
    except KostalPikoAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except KostalPikoError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = KostalPikoCoordinator(
        hass=hass,
        config_entry=entry,
        client=client,
        device_info_meta=device_info_meta,
        initial_data=initial_data,
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: KostalPikoConfigEntry
) -> bool:
    """Unload a Kostal PIKO config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
