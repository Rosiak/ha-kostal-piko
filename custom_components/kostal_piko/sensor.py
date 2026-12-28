"""Sensor platform for Kostal PIKO."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
import math
from operator import attrgetter
from typing import TYPE_CHECKING, Any, Self

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from . import KostalPikoConfigEntry
from .const import STATUS_OPTIONS
from .entity import KostalPikoEntity
from .parser import PikoData

if TYPE_CHECKING:
    from .coordinator import KostalPikoCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class KostalPikoSensorEntityDescription(SensorEntityDescription):
    """Describe a Kostal PIKO sensor entity."""

    value_fn: Callable[[PikoData], StateType] | None = None
    coord_value_fn: Callable[[KostalPikoCoordinator], StateType | datetime] | None = (
        None
    )
    required_strings: int = 0
    required_phases: int = 0
    requires_ba: bool = False
    restore_state: bool = False
    restore_daily_peak: bool = False
    extra_attrs_fn: Callable[[PikoData], dict[str, Any]] | None = None


def _build_string_descriptions(
    index: int,
) -> tuple[KostalPikoSensorEntityDescription, ...]:
    """Build power, voltage, and current sensor descriptions for a DC string."""
    prefix = f"string{index}"
    return (
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_power",
            translation_key=f"{prefix}_power",
            native_unit_of_measurement=UnitOfPower.WATT,
            device_class=SensorDeviceClass.POWER,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
            required_strings=index,
            value_fn=attrgetter(f"{prefix}_power"),
        ),
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_voltage",
            translation_key=f"{prefix}_voltage",
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
            required_strings=index,
            value_fn=attrgetter(f"{prefix}_voltage"),
        ),
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_current",
            translation_key=f"{prefix}_current",
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=2,
            entity_category=EntityCategory.DIAGNOSTIC,
            required_strings=index,
            value_fn=attrgetter(f"{prefix}_current"),
        ),
    )


def _build_phase_descriptions(
    index: int,
) -> tuple[KostalPikoSensorEntityDescription, ...]:
    """Build voltage, power, and current sensor descriptions for an AC phase."""
    prefix = f"l{index}"
    return (
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_voltage",
            translation_key=f"{prefix}_voltage",
            native_unit_of_measurement=UnitOfElectricPotential.VOLT,
            device_class=SensorDeviceClass.VOLTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
            required_phases=index,
            value_fn=attrgetter(f"{prefix}_voltage"),
        ),
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_power",
            translation_key=f"{prefix}_power",
            native_unit_of_measurement=UnitOfPower.WATT,
            device_class=SensorDeviceClass.POWER,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
            entity_category=EntityCategory.DIAGNOSTIC,
            required_phases=index,
            value_fn=attrgetter(f"{prefix}_power"),
        ),
        KostalPikoSensorEntityDescription(
            key=f"{prefix}_current",
            translation_key=f"{prefix}_current",
            native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
            device_class=SensorDeviceClass.CURRENT,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=2,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=False,
            required_phases=index,
            value_fn=attrgetter(f"{prefix}_current"),
        ),
    )


def _ba_attr(attr: str) -> Callable[[PikoData], StateType]:
    """Return a value getter for an optional PikoBAData attribute."""

    def _get(data: PikoData) -> StateType:
        return getattr(data.ba, attr) if data.ba is not None else None

    return _get


SENSOR_DESCRIPTIONS: tuple[KostalPikoSensorEntityDescription, ...] = (
    KostalPikoSensorEntityDescription(
        key="current_power",
        translation_key="current_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: data.current_power,
    ),
    KostalPikoSensorEntityDescription(
        key="dc_power",
        translation_key="dc_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: data.dc_power,
    ),
    KostalPikoSensorEntityDescription(
        key="daily_peak_power",
        translation_key="daily_peak_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        restore_daily_peak=True,
        coord_value_fn=lambda coord: coord.daily_peak_power,
    ),
    KostalPikoSensorEntityDescription(
        key="daily_peak_time",
        translation_key="daily_peak_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        restore_daily_peak=True,
        coord_value_fn=lambda coord: coord.daily_peak_time,
    ),
    KostalPikoSensorEntityDescription(
        key="daily_energy",
        translation_key="daily_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=2,
        restore_state=True,
        value_fn=lambda data: data.daily_energy,
    ),
    KostalPikoSensorEntityDescription(
        key="total_energy",
        translation_key="total_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=0,
        restore_state=True,
        value_fn=lambda data: data.total_energy,
    ),
    KostalPikoSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=STATUS_OPTIONS,
        value_fn=lambda data: data.status,
        extra_attrs_fn=lambda data: {"raw_status": data.raw_status},
    ),
    KostalPikoSensorEntityDescription(
        key="efficiency",
        translation_key="efficiency",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.efficiency,
    ),
    # DC Strings 1..3 and AC Phases L1..3
    *(desc for idx in (1, 2, 3) for desc in _build_string_descriptions(idx)),
    *(desc for idx in (1, 2, 3) for desc in _build_phase_descriptions(idx)),
    # Optional BA sensor readings
    KostalPikoSensorEntityDescription(
        key="solar_generator_power",
        translation_key="solar_generator_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        requires_ba=True,
        value_fn=_ba_attr("solar_generator_power"),
    ),
    KostalPikoSensorEntityDescription(
        key="grid_power",
        translation_key="grid_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        requires_ba=True,
        value_fn=_ba_attr("grid_power"),
    ),
    KostalPikoSensorEntityDescription(
        key="consumption_total",
        translation_key="consumption_total",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        requires_ba=True,
        value_fn=_ba_attr("consumption_total"),
    ),
    KostalPikoSensorEntityDescription(
        key="consumption_phase_1",
        translation_key="consumption_phase_1",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("consumption_phase_1"),
    ),
    KostalPikoSensorEntityDescription(
        key="consumption_phase_2",
        translation_key="consumption_phase_2",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("consumption_phase_2"),
    ),
    KostalPikoSensorEntityDescription(
        key="consumption_phase_3",
        translation_key="consumption_phase_3",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("consumption_phase_3"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_soc",
        translation_key="battery_soc",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        requires_ba=True,
        value_fn=_ba_attr("battery_soc"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_power",
        translation_key="battery_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        requires_ba=True,
        value_fn=_ba_attr("battery_power"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("battery_voltage"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_current",
        translation_key="battery_current",
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("battery_current"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_temperature",
        translation_key="battery_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("battery_temperature"),
    ),
    KostalPikoSensorEntityDescription(
        key="battery_cycles",
        translation_key="battery_cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_ba=True,
        value_fn=_ba_attr("battery_cycles"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: KostalPikoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Kostal PIKO sensor entities based on detected topology."""
    coordinator = entry.runtime_data
    meta = coordinator.device_info_meta

    entities: list[SensorEntity] = []
    for description in SENSOR_DESCRIPTIONS:
        if description.required_strings > meta.string_count:
            continue
        if description.required_phases > meta.phase_count:
            continue
        if description.requires_ba and not coordinator.poll_ba:
            continue

        if description.restore_daily_peak:
            entities.append(KostalPikoDailyPeakSensor(coordinator, description))
        elif description.restore_state:
            entities.append(KostalPikoRestoreSensor(coordinator, description))
        else:
            entities.append(KostalPikoSensor(coordinator, description))

    async_add_entities(entities)


class KostalPikoSensor(KostalPikoEntity, SensorEntity):
    """Representation of a Kostal PIKO sensor."""

    entity_description: KostalPikoSensorEntityDescription

    @property
    def native_value(self) -> StateType | datetime:
        """Return the current sensor value."""
        if self.entity_description.coord_value_fn is not None:
            return self.entity_description.coord_value_fn(self.coordinator)
        if self.coordinator.data is None or self.entity_description.value_fn is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes."""
        if (
            self.coordinator.data is None
            or self.entity_description.extra_attrs_fn is None
        ):
            return None
        return self.entity_description.extra_attrs_fn(self.coordinator.data)


@dataclass
class KostalPikoRestoreExtraStoredData(SensorExtraStoredData):
    """Object to hold extra stored data for Kostal PIKO energy sensors."""

    last_daily_date: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a dict representation of the sensor data."""
        data = super().as_dict()
        data["last_daily_date"] = self.last_daily_date
        return data

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> Self | None:
        """Initialize a stored sensor state from a dict."""
        base = SensorExtraStoredData.from_dict(restored)
        if base is None:
            return None
        raw_date = restored.get("last_daily_date")
        last_daily_date = raw_date if isinstance(raw_date, str) else None
        return cls(
            base.native_value,
            base.native_unit_of_measurement,
            last_daily_date,
        )


class KostalPikoRestoreSensor(KostalPikoSensor, RestoreSensor):
    """Sensor that preserves energy state across restarts (e.g. at night)."""

    _restored_value: float | None = None

    @property
    def extra_restore_state_data(self) -> KostalPikoRestoreExtraStoredData:
        """Return sensor specific state data to be restored."""
        last_daily_date: str | None = None
        if (
            self.entity_description.key == "daily_energy"
            and self.coordinator.energy_guard.last_daily_date is not None
        ):
            last_daily_date = self.coordinator.energy_guard.last_daily_date.isoformat()
        return KostalPikoRestoreExtraStoredData(
            self.native_value,
            self.native_unit_of_measurement,
            last_daily_date,
        )

    async def async_get_last_sensor_data(
        self,
    ) -> KostalPikoRestoreExtraStoredData | None:
        """Restore Kostal PIKO sensor extra stored data."""
        if (
            restored_last_extra_data := await self.async_get_last_extra_data()
        ) is None:
            return None
        return KostalPikoRestoreExtraStoredData.from_dict(
            restored_last_extra_data.as_dict()
        )

    async def async_added_to_hass(self) -> None:
        """Restore previous state and seed energy spike guard."""
        last_data = await self.async_get_last_sensor_data()
        if last_data is not None and last_data.native_value is not None:
            try:
                restored = float(last_data.native_value)
            except (TypeError, ValueError):
                restored = None
            if restored is not None and math.isfinite(restored):
                if self.entity_description.key == "total_energy" and restored > 0:
                    self._restored_value = restored
                    self.coordinator.seed_total_energy(restored)
                elif self.entity_description.key == "daily_energy" and restored >= 0:
                    raw_date: Any = None
                    if isinstance(last_data, KostalPikoRestoreExtraStoredData):
                        raw_date = last_data.last_daily_date
                    else:
                        last_extra_data = await self.async_get_last_extra_data()
                        if last_extra_data is not None:
                            raw_date = last_extra_data.as_dict().get("last_daily_date")
                    restored_date: date | None = None
                    if raw_date is not None:
                        try:
                            restored_date = date.fromisoformat(raw_date)
                        except (TypeError, ValueError):
                            restored_date = None
                    if self.coordinator.seed_daily_energy(
                        restored, restored_date=restored_date
                    ):
                        self._restored_value = restored

        live_value = super().native_value
        if live_value is not None and not isinstance(live_value, datetime):
            try:
                self._restored_value = float(live_value)
            except (TypeError, ValueError):
                pass

        await super().async_added_to_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update cached restored value when live coordinator data is available."""
        live_value = super().native_value
        if live_value is not None and not isinstance(live_value, datetime):
            try:
                self._restored_value = float(live_value)
            except (TypeError, ValueError):
                pass
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> StateType:
        """Return live value when available, otherwise restored energy value."""
        live_value = super().native_value
        if live_value is not None and not isinstance(live_value, datetime):
            return live_value
        return self._restored_value


@dataclass
class KostalPikoDailyPeakExtraStoredData(SensorExtraStoredData):
    """Extra stored data for Kostal PIKO daily peak sensors."""

    peak_date: str | None = None
    peak_power: int | None = None
    peak_time: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a dict representation of the daily peak sensor data."""
        data = super().as_dict()
        data["peak_date"] = self.peak_date
        data["peak_power"] = self.peak_power
        data["peak_time"] = self.peak_time
        return data

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> Self | None:
        """Initialize stored daily peak sensor state from a dict."""
        base = SensorExtraStoredData.from_dict(restored)
        if base is None:
            return None
        raw_date = restored.get("peak_date")
        peak_date = raw_date if isinstance(raw_date, str) else None
        raw_power = restored.get("peak_power")
        peak_power: int | None = None
        if (
            isinstance(raw_power, int | float)
            and not isinstance(raw_power, bool)
            and math.isfinite(raw_power)
        ):
            peak_power = int(round(raw_power))
        raw_time = restored.get("peak_time")
        peak_time = raw_time if isinstance(raw_time, str) else None
        return cls(
            base.native_value,
            base.native_unit_of_measurement,
            peak_date,
            peak_power,
            peak_time,
        )


class KostalPikoDailyPeakSensor(KostalPikoSensor, RestoreSensor):
    """Sensor that preserves same-day peak AC power and timestamp across restarts."""

    @property
    def extra_restore_state_data(self) -> KostalPikoDailyPeakExtraStoredData:
        """Return daily peak state data to be persisted."""
        tracker = self.coordinator.daily_peak_tracker
        return KostalPikoDailyPeakExtraStoredData(
            self.native_value,
            self.native_unit_of_measurement,
            tracker.peak_date.isoformat() if tracker.peak_date is not None else None,
            tracker.peak_power,
            tracker.peak_time.isoformat() if tracker.peak_time is not None else None,
        )

    async def async_get_last_sensor_data(
        self,
    ) -> KostalPikoDailyPeakExtraStoredData | None:
        """Restore Kostal PIKO daily peak extra stored data."""
        if (
            restored_last_extra_data := await self.async_get_last_extra_data()
        ) is None:
            return None
        return KostalPikoDailyPeakExtraStoredData.from_dict(
            restored_last_extra_data.as_dict()
        )

    async def async_added_to_hass(self) -> None:
        """Restore same-day peak AC power and timestamp into coordinator."""
        last_data = await self.async_get_last_sensor_data()
        if last_data is not None:
            restored_date: date | None = None
            if last_data.peak_date is not None:
                try:
                    restored_date = date.fromisoformat(last_data.peak_date)
                except ValueError:
                    restored_date = None

            restored_power: float | None = last_data.peak_power
            if (
                restored_power is None
                and self.entity_description.key == "daily_peak_power"
                and last_data.native_value is not None
                and not isinstance(last_data.native_value, bool)
            ):
                try:
                    restored_power = float(last_data.native_value)
                except (TypeError, ValueError):
                    restored_power = None

            restored_time: datetime | None = None
            if last_data.peak_time is not None:
                restored_time = dt_util.parse_datetime(last_data.peak_time)
            if (
                restored_time is None
                and self.entity_description.key == "daily_peak_time"
            ):
                if isinstance(last_data.native_value, datetime):
                    restored_time = last_data.native_value
                elif isinstance(last_data.native_value, str):
                    restored_time = dt_util.parse_datetime(last_data.native_value)

            self.coordinator.seed_daily_peak(
                restored_power,
                peak_date=restored_date,
                peak_time=restored_time,
            )

        await super().async_added_to_hass()
