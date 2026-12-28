"""Test module loader allowing pure-stdlib modules to be imported without Home Assistant installed."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
import importlib
import importlib.util
from pathlib import Path
import sys
import types
from typing import Any
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
COMPONENT_DIR = ROOT_DIR / "custom_components" / "kostal_piko"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def has_homeassistant() -> bool:
    """Return True if real Home Assistant is importable in the current environment."""
    try:
        return importlib.util.find_spec("homeassistant.config_entries") is not None
    except ModuleNotFoundError:
        return False


def ensure_component_package() -> None:
    """Register custom_components.kostal_piko package without executing HA-dependent __init__.py."""
    if has_homeassistant():
        return

    if "custom_components" not in sys.modules:
        cc_pkg = types.ModuleType("custom_components")
        cc_pkg.__path__ = [str(ROOT_DIR / "custom_components")]
        sys.modules["custom_components"] = cc_pkg

    if "custom_components.kostal_piko" not in sys.modules:
        kp_pkg = types.ModuleType("custom_components.kostal_piko")
        kp_pkg.__path__ = [str(COMPONENT_DIR)]
        sys.modules["custom_components.kostal_piko"] = kp_pkg


def ensure_aiohttp_stub() -> None:
    """Provide a minimal aiohttp stub when aiohttp is not installed in the test environment."""
    if "aiohttp" in sys.modules:
        return
    if importlib.util.find_spec("aiohttp") is not None:
        return

    aiohttp_stub = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class BasicAuth:
        def __init__(self, login: str, password: str = "") -> None:
            self.login = login
            self.password = password

    class ClientTimeout:
        def __init__(self, total: float | None = None) -> None:
            self.total = total

    class ClientSession:
        pass

    aiohttp_stub.ClientError = ClientError
    aiohttp_stub.BasicAuth = BasicAuth
    aiohttp_stub.ClientTimeout = ClientTimeout
    aiohttp_stub.ClientSession = ClientSession
    sys.modules["aiohttp"] = aiohttp_stub


def _build_ha_stubs() -> dict[str, types.ModuleType]:
    """Build lightweight stdlib-only Home Assistant module stubs for isolated tests."""
    stubs: dict[str, types.ModuleType] = {}

    def _make_module(name: str, *, is_pkg: bool = False) -> types.ModuleType:
        mod = types.ModuleType(name)
        if is_pkg:
            mod.__path__ = []
        stubs[name] = mod
        if "." in name:
            parent_name, child_name = name.rsplit(".", 1)
            parent = stubs.get(parent_name)
            if parent is not None:
                setattr(parent, child_name, mod)
        return mod

    _make_module("homeassistant", is_pkg=True)
    _make_module("homeassistant.components", is_pkg=True)
    _make_module("homeassistant.helpers", is_pkg=True)
    _make_module("homeassistant.util", is_pkg=True)

    # homeassistant.const
    const_mod = _make_module("homeassistant.const")
    const_mod.CONF_HOST = "host"
    const_mod.CONF_NAME = "name"
    const_mod.CONF_PASSWORD = "password"
    const_mod.CONF_USERNAME = "username"
    const_mod.PERCENTAGE = "%"

    class EntityCategory:
        DIAGNOSTIC = "diagnostic"

    class UnitOfElectricCurrent:
        AMPERE = "A"

    class UnitOfElectricPotential:
        VOLT = "V"

    class UnitOfEnergy:
        KILO_WATT_HOUR = "kWh"

    class UnitOfPower:
        WATT = "W"

    class UnitOfTemperature:
        CELSIUS = "°C"

    const_mod.EntityCategory = EntityCategory
    const_mod.UnitOfElectricCurrent = UnitOfElectricCurrent
    const_mod.UnitOfElectricPotential = UnitOfElectricPotential
    const_mod.UnitOfEnergy = UnitOfEnergy
    const_mod.UnitOfPower = UnitOfPower
    const_mod.UnitOfTemperature = UnitOfTemperature

    # homeassistant.core
    core_mod = _make_module("homeassistant.core")

    class HomeAssistant:
        pass

    def callback(func: Any) -> Any:
        return func

    core_mod.HomeAssistant = HomeAssistant
    core_mod.callback = callback

    # homeassistant.exceptions
    exc_mod = _make_module("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    class ConfigEntryNotReady(Exception):
        pass

    exc_mod.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    exc_mod.ConfigEntryNotReady = ConfigEntryNotReady

    # homeassistant.components.diagnostics
    diag_mod = _make_module("homeassistant.components.diagnostics")
    redacted_marker = "**REDACTED**"

    def async_redact_data(data: Any, to_redact: Iterable[Any]) -> Any:
        redact_keys = set(to_redact)
        if isinstance(data, Mapping):
            redacted: dict[Any, Any] = {}
            for key, value in data.items():
                if value is None or (isinstance(value, str) and not value):
                    redacted[key] = value
                elif key in redact_keys:
                    redacted[key] = redacted_marker
                elif isinstance(value, Mapping):
                    redacted[key] = async_redact_data(value, redact_keys)
                elif isinstance(value, list):
                    redacted[key] = [
                        async_redact_data(item, redact_keys) for item in value
                    ]
                else:
                    redacted[key] = value
            return redacted
        if isinstance(data, list):
            return [async_redact_data(item, redact_keys) for item in data]
        return data

    diag_mod.REDACTED = redacted_marker
    diag_mod.async_redact_data = async_redact_data

    # homeassistant.helpers.device_registry
    devreg_mod = _make_module("homeassistant.helpers.device_registry")

    def DeviceInfo(**kwargs: Any) -> dict[str, Any]:
        return dict(kwargs)

    devreg_mod.DeviceInfo = DeviceInfo

    # homeassistant.helpers.entity
    entity_mod = _make_module("homeassistant.helpers.entity")

    @dataclass(frozen=True, kw_only=True)
    class EntityDescription:
        key: str
        translation_key: str | None = None
        entity_category: Any = None
        entity_registry_enabled_default: bool = True
        icon: str | None = None

    entity_mod.EntityDescription = EntityDescription

    # homeassistant.helpers.entity_platform
    ep_mod = _make_module("homeassistant.helpers.entity_platform")
    ep_mod.AddEntitiesCallback = Any

    # homeassistant.helpers.typing
    typing_mod = _make_module("homeassistant.helpers.typing")
    typing_mod.StateType = Any

    # homeassistant.helpers.update_coordinator
    uc_mod = _make_module("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class DataUpdateCoordinator[T]:
        def __init__(
            self,
            hass: Any,
            logger: Any,
            *,
            name: str,
            config_entry: Any = None,
            update_interval: Any = None,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.config_entry = config_entry
            self.update_interval = update_interval
            self.data: T | None = None
            self._listeners: dict[Any, tuple[Any, Any]] = {}

        def async_add_listener(
            self, update_callback: Any, context: Any = None
        ) -> Any:
            key = object()
            self._listeners[key] = (update_callback, context)
            return lambda: self._listeners.pop(key, None)

        def async_update_listeners(self) -> None:
            for update_callback, _ in list(self._listeners.values()):
                update_callback()

    class CoordinatorEntity[T]:
        def __init__(self, coordinator: T) -> None:
            self.coordinator = coordinator

        async def async_added_to_hass(self) -> None:
            if hasattr(self.coordinator, "async_add_listener"):
                self.coordinator.async_add_listener(self._handle_coordinator_update)

        def _handle_coordinator_update(self) -> None:
            return None

    uc_mod.UpdateFailed = UpdateFailed
    uc_mod.DataUpdateCoordinator = DataUpdateCoordinator
    uc_mod.CoordinatorEntity = CoordinatorEntity

    # homeassistant.components.sensor
    sensor_mod = _make_module("homeassistant.components.sensor")

    class SensorDeviceClass:
        POWER = "power"
        VOLTAGE = "voltage"
        CURRENT = "current"
        ENERGY = "energy"
        ENUM = "enum"
        BATTERY = "battery"
        TEMPERATURE = "temperature"
        TIMESTAMP = "timestamp"

    class SensorStateClass:
        MEASUREMENT = "measurement"
        TOTAL_INCREASING = "total_increasing"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription(EntityDescription):
        device_class: Any = None
        native_unit_of_measurement: str | None = None
        options: list[str] | None = None
        state_class: Any = None
        suggested_display_precision: int | None = None

    @dataclass
    class SensorExtraStoredData:
        native_value: Any
        native_unit_of_measurement: str | None

        def as_dict(self) -> dict[str, Any]:
            native_value: Any = self.native_value
            if isinstance(native_value, datetime):
                native_value = {
                    "__type": str(type(native_value)),
                    "isoformat": native_value.isoformat(),
                }
            return {
                "native_value": native_value,
                "native_unit_of_measurement": self.native_unit_of_measurement,
            }

        @classmethod
        def from_dict(cls, restored: dict[str, Any]) -> SensorExtraStoredData | None:
            try:
                native_value = restored["native_value"]
                native_unit = restored["native_unit_of_measurement"]
            except KeyError:
                return None
            if (
                isinstance(native_value, dict)
                and native_value.get("__type") == str(datetime)
                and isinstance(native_value.get("isoformat"), str)
            ):
                try:
                    native_value = datetime.fromisoformat(native_value["isoformat"])
                except ValueError:
                    return None
            return cls(native_value, native_unit)

    class SensorEntity:
        entity_description: Any

        @property
        def native_unit_of_measurement(self) -> str | None:
            return getattr(self.entity_description, "native_unit_of_measurement", None)

    class RestoreSensor(SensorEntity):
        async def async_get_last_extra_data(self) -> Any:
            return None

    sensor_mod.SensorDeviceClass = SensorDeviceClass
    sensor_mod.SensorStateClass = SensorStateClass
    sensor_mod.SensorEntityDescription = SensorEntityDescription
    sensor_mod.SensorExtraStoredData = SensorExtraStoredData
    sensor_mod.SensorEntity = SensorEntity
    sensor_mod.RestoreSensor = RestoreSensor

    # homeassistant.util.dt
    dt_mod = _make_module("homeassistant.util.dt")

    def _dt_now() -> datetime:
        return datetime.now(UTC)

    def _dt_as_local(value: datetime) -> datetime:
        tz = dt_mod.now().tzinfo
        return value.astimezone(tz) if tz is not None else value

    def _dt_parse_datetime(dt_str: str) -> datetime | None:
        try:
            return datetime.fromisoformat(dt_str)
        except (TypeError, ValueError):
            return None

    dt_mod.now = _dt_now
    dt_mod.as_local = _dt_as_local
    dt_mod.parse_datetime = _dt_parse_datetime

    # homeassistant.config_entries
    ce_mod = _make_module("homeassistant.config_entries")
    undefined_sentinel = object()

    class ConfigEntry[T]:
        pass

    class ConfigFlow:
        flow_id: str = "test_flow"
        handler: str = "kostal_piko"

        def __init_subclass__(cls, *, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        async def async_set_unique_id(
            self, unique_id: str | None = None, *, raise_on_progress: bool = True
        ) -> Any:
            self._unique_id = unique_id
            return None

        def _abort_if_unique_id_configured(
            self,
            updates: dict[str, Any] | None = None,
            reload_on_update: bool = True,
        ) -> None:
            return None

        def async_abort(self, *, reason: str) -> dict[str, Any]:
            return {"type": "abort", "reason": reason}

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders,
            }

        def async_create_entry(
            self, *, title: str = "", data: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data or {}}

        def async_update_reload_and_abort(
            self,
            entry: Any,
            *,
            unique_id: Any = undefined_sentinel,
            data_updates: dict[str, Any] | None = None,
            reason: str = "reconfigure_successful",
        ) -> dict[str, Any]:
            result: dict[str, Any] = {
                "type": "abort",
                "reason": reason,
                "entry": entry,
                "data_updates": data_updates,
            }
            if unique_id is not undefined_sentinel:
                result["unique_id"] = unique_id
            return result

    class OptionsFlowWithReload:
        pass

    ce_mod.SOURCE_IGNORE = "ignore"
    ce_mod.ConfigEntry = ConfigEntry
    ce_mod.ConfigFlow = ConfigFlow
    ce_mod.ConfigFlowResult = dict[str, Any]
    ce_mod.OptionsFlowWithReload = OptionsFlowWithReload

    # homeassistant.helpers.aiohttp_client
    http_mod = _make_module("homeassistant.helpers.aiohttp_client")

    def async_get_clientsession(hass: Any) -> Any:
        return None

    http_mod.async_get_clientsession = async_get_clientsession

    # homeassistant.helpers.selector
    sel_mod = _make_module("homeassistant.helpers.selector")

    class _StubSelector:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = args
            self.kwargs = kwargs

    class NumberSelectorMode:
        BOX = "box"

    class TextSelectorType:
        TEXT = "text"
        PASSWORD = "password"

    sel_mod.BooleanSelector = _StubSelector
    sel_mod.NumberSelector = _StubSelector
    sel_mod.NumberSelectorConfig = _StubSelector
    sel_mod.NumberSelectorMode = NumberSelectorMode
    sel_mod.TextSelector = _StubSelector
    sel_mod.TextSelectorConfig = _StubSelector
    sel_mod.TextSelectorType = TextSelectorType

    # homeassistant.helpers.service_info.dhcp
    _make_module("homeassistant.helpers.service_info", is_pkg=True)
    dhcp_si_mod = _make_module("homeassistant.helpers.service_info.dhcp")

    @dataclass
    class DhcpServiceInfo:
        ip: str
        hostname: str
        macaddress: str

    dhcp_si_mod.DhcpServiceInfo = DhcpServiceInfo

    # voluptuous (if absent)
    if (
        "voluptuous" not in sys.modules
        and importlib.util.find_spec("voluptuous") is None
    ):
        vol_mod = _make_module("voluptuous")

        class _VolKey:
            def __init__(self, key: str, default: Any = None) -> None:
                self.key = key
                self.default = default

        def _schema(schema: Any) -> Any:
            return schema

        vol_mod.Schema = _schema
        vol_mod.Required = _VolKey
        vol_mod.Optional = _VolKey

    return stubs


@contextmanager
def ha_module_context(*module_names: str) -> Iterator[tuple[types.ModuleType, ...]]:
    """Temporarily load HA-dependent integration modules without polluting sys.modules."""
    if has_homeassistant():
        loaded = tuple(
            importlib.import_module(f"custom_components.kostal_piko.{name}")
            for name in module_names
        )
        yield loaded
        return

    ensure_component_package()
    ensure_aiohttp_stub()
    stubs = _build_ha_stubs()

    pkg = types.ModuleType("custom_components.kostal_piko")
    pkg.__path__ = [str(COMPONENT_DIR)]
    pkg.KostalPikoConfigEntry = Any
    existing_pkg = sys.modules.get("custom_components.kostal_piko")
    for sub in ("const", "parser", "logic", "api"):
        full_name = f"custom_components.kostal_piko.{sub}"
        if full_name in sys.modules:
            setattr(pkg, sub, sys.modules[full_name])
        elif existing_pkg is not None and hasattr(existing_pkg, sub):
            setattr(pkg, sub, getattr(existing_pkg, sub))
    stubs["custom_components.kostal_piko"] = pkg

    with patch.dict(sys.modules, stubs):
        loaded = tuple(
            importlib.import_module(f"custom_components.kostal_piko.{name}")
            for name in module_names
        )
        yield loaded
