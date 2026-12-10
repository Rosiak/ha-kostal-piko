"""Binary sensor platform for Kostal PIKO."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import KostalPikoConfigEntry
from .entity import KostalPikoEntity
from .parser import PikoData

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class KostalPikoBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe a Kostal PIKO binary sensor entity."""

    is_on_fn: Callable[[PikoData], bool]


BINARY_SENSOR_DESCRIPTIONS: tuple[KostalPikoBinarySensorEntityDescription, ...] = (
    KostalPikoBinarySensorEntityDescription(
        key="producing",
        translation_key="producing",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on_fn=lambda data: data.producing,
    ),
    KostalPikoBinarySensorEntityDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda data: data.has_problem,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KostalPikoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Kostal PIKO binary sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        KostalPikoBinarySensor(coordinator, description)
        for description in BINARY_SENSOR_DESCRIPTIONS
    )


class KostalPikoBinarySensor(KostalPikoEntity, BinarySensorEntity):
    """Representation of a Kostal PIKO binary sensor."""

    entity_description: KostalPikoBinarySensorEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor is on."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data)
