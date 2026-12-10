"""Base entity for Kostal PIKO."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import KostalPikoCoordinator


class KostalPikoEntity(CoordinatorEntity[KostalPikoCoordinator]):
    """Shared base entity for Kostal PIKO sensors and binary sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: KostalPikoCoordinator,
        description: EntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description

        meta = coordinator.device_info_meta
        entry = coordinator.config_entry
        entry_unique_id = entry.unique_id
        stable_unique_id = (
            entry_unique_id
            if entry_unique_id
            and not entry_unique_id.startswith(("http://", "https://"))
            else None
        )
        identifier = stable_unique_id or entry.entry_id

        self._attr_unique_id = f"{identifier}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier)},
            manufacturer="Kostal",
            model=meta.model or "PIKO",
            model_id=meta.model_id,
            name=entry.title,
            serial_number=meta.serial_number,
            sw_version=meta.sw_version,
            hw_version=meta.hw_version,
            configuration_url=coordinator.client.base_url,
        )
