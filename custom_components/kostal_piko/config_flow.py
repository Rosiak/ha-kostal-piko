"""Config flow for Kostal PIKO integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    SOURCE_IGNORE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
import voluptuous as vol

from .api import (
    KostalPikoAuthError,
    KostalPikoClient,
    KostalPikoConnectionError,
    KostalPikoParseError,
    normalize_host,
)
from .const import (
    CONF_ADAPTIVE_NIGHT_POLLING,
    CONF_NIGHT_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    CONF_TIMEOUT,
    DEFAULT_ADAPTIVE_NIGHT_POLLING,
    DEFAULT_NAME,
    DEFAULT_NIGHT_SCAN_INTERVAL,
    DEFAULT_PASSWORD,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DEFAULT_USERNAME,
    DOMAIN,
    MAX_NIGHT_SCAN_INTERVAL,
    MAX_SCAN_INTERVAL,
    MAX_TIMEOUT,
    MIN_NIGHT_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MIN_TIMEOUT,
)
from .parser import PikoDeviceInfo

_LOGGER = logging.getLogger(__name__)

DHCP_DISCOVERY_TIMEOUT = 5


class KostalPikoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Kostal PIKO."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        super().__init__()
        self._discovered_host: str = ""
        self._discovered_ip: str = ""
        self._discovered_info: PikoDeviceInfo | None = None
        self._discovered_auth_required: bool = False

    async def _async_validate_connection(
        self,
        host: str,
        username: str,
        password: str,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> PikoDeviceInfo:
        """Validate credentials and connectivity to the inverter."""
        session = async_get_clientsession(self.hass)
        client = KostalPikoClient(
            session=session,
            host=host,
            username=username,
            password=password,
            timeout=timeout,
        )
        return await client.async_get_device_info()

    async def _async_validate_input(
        self,
        *,
        host: str,
        username: str,
        password: str,
        context: str,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> tuple[str | None, PikoDeviceInfo | None, dict[str, str]]:
        """Normalize host, validate connectivity, and map exceptions to form errors."""
        errors: dict[str, str] = {}
        normalized_host: str | None = None
        try:
            normalized_host = normalize_host(host)
            info = await self._async_validate_connection(
                host=normalized_host,
                username=username,
                password=password,
                timeout=timeout,
            )
        except (ValueError, KostalPikoConnectionError) as err:
            if normalized_host is not None:
                _LOGGER.warning(
                    "Kostal PIKO %s failed to connect to %s: %s",
                    context,
                    normalized_host,
                    err,
                )
            else:
                _LOGGER.warning("Kostal PIKO %s failed to connect: %s", context, err)
            errors["base"] = "cannot_connect"
        except KostalPikoAuthError as err:
            _LOGGER.warning(
                "Kostal PIKO %s authentication failed for %s: %s",
                context,
                normalized_host,
                err,
            )
            errors["base"] = "invalid_auth"
        except KostalPikoParseError as err:
            _LOGGER.warning(
                "Kostal PIKO %s failed to parse response from %s: %s",
                context,
                normalized_host,
                err,
            )
            errors["base"] = "parse_error"
        except Exception:
            _LOGGER.exception("Unexpected error during Kostal PIKO %s", context)
            errors["base"] = "unknown"
        else:
            return normalized_host, info, errors

        return None, None, errors

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial configuration step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            normalized_host, info, errors = await self._async_validate_input(
                host=user_input[CONF_HOST],
                username=user_input[CONF_USERNAME],
                password=user_input[CONF_PASSWORD],
                context="setup",
            )
            if not errors and normalized_host is not None and info is not None:
                unique_id = info.serial_number or normalized_host
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()

                custom_name = (user_input.get(CONF_NAME) or "").strip()
                title = (
                    custom_name
                    or info.model
                    or info.name
                    or DEFAULT_NAME
                )

                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_HOST: normalized_host,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        password_key = (
            vol.Required(CONF_PASSWORD, default=DEFAULT_PASSWORD)
            if user_input is None
            else vol.Required(CONF_PASSWORD)
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST,
                    default=(user_input or {}).get(CONF_HOST, ""),
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
                vol.Required(
                    CONF_USERNAME,
                    default=(user_input or {}).get(CONF_USERNAME, DEFAULT_USERNAME),
                ): str,
                password_key: TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(
                    CONF_NAME,
                    default=(user_input or {}).get(CONF_NAME, ""),
                ): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> ConfigFlowResult:
        """Handle DHCP discovery of a KOSTAL device on the local network."""
        try:
            normalized_host = normalize_host(discovery_info.ip)
        except ValueError:
            return self.async_abort(reason="not_supported")

        for existing_entry in self._async_current_entries():
            if (
                existing_entry.unique_id == normalized_host
                or existing_entry.data.get(CONF_HOST) == normalized_host
            ):
                return self.async_abort(reason="already_configured")

        try:
            info = await self._async_validate_connection(
                host=normalized_host,
                username=DEFAULT_USERNAME,
                password=DEFAULT_PASSWORD,
                timeout=DHCP_DISCOVERY_TIMEOUT,
            )
        except KostalPikoAuthError:
            await self.async_set_unique_id(normalized_host)
            self._abort_if_unique_id_configured()
            self._discovered_host = normalized_host
            self._discovered_ip = discovery_info.ip
            self._discovered_info = None
            self._discovered_auth_required = True
        except (KostalPikoConnectionError, KostalPikoParseError):
            # Ignore non-PIKO KOSTAL devices (e.g. Plenticore / PIKO IQ) silently.
            return self.async_abort(reason="not_supported")
        else:
            if info.serial_number:
                existing = await self.async_set_unique_id(info.serial_number)
                if (
                    existing is not None
                    and getattr(existing, "source", None) == SOURCE_IGNORE
                ):
                    self._abort_if_unique_id_configured()
                else:
                    self._abort_if_unique_id_configured(
                        updates={CONF_HOST: normalized_host}
                    )
            else:
                await self.async_set_unique_id(normalized_host)
                self._abort_if_unique_id_configured()
            self._discovered_host = normalized_host
            self._discovered_ip = discovery_info.ip
            self._discovered_info = info
            self._discovered_auth_required = False

        display_name = (
            (self._discovered_info.model or self._discovered_info.name)
            if self._discovered_info is not None
            else None
        ) or DEFAULT_NAME
        self.context["title_placeholders"] = {
            "name": display_name,
            "host": discovery_info.ip,
        }
        return await self.async_step_dhcp_confirm()

    async def async_step_dhcp_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a DHCP-discovered Kostal PIKO inverter."""
        errors: dict[str, str] = {}
        display_name = (
            (self._discovered_info.model or self._discovered_info.name)
            if self._discovered_info is not None
            else None
        ) or DEFAULT_NAME

        if user_input is not None:
            if not self._discovered_auth_required and self._discovered_info is not None:
                self._abort_if_unique_id_configured()
                for existing_entry in self._async_current_entries():
                    if (
                        existing_entry.unique_id == self._discovered_host
                        or existing_entry.data.get(CONF_HOST) == self._discovered_host
                    ):
                        return self.async_abort(reason="already_configured")

                custom_name = (user_input.get(CONF_NAME) or "").strip()
                title = (
                    custom_name
                    or self._discovered_info.model
                    or self._discovered_info.name
                    or DEFAULT_NAME
                )
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_HOST: self._discovered_host,
                        CONF_USERNAME: DEFAULT_USERNAME,
                        CONF_PASSWORD: DEFAULT_PASSWORD,
                    },
                )

            _, info, errors = await self._async_validate_input(
                host=self._discovered_host,
                username=user_input[CONF_USERNAME],
                password=user_input[CONF_PASSWORD],
                context="dhcp",
            )
            if not errors and info is not None:
                if info.serial_number:
                    existing = await self.async_set_unique_id(info.serial_number)
                    if (
                        existing is not None
                        and getattr(existing, "source", None) == SOURCE_IGNORE
                    ):
                        self._abort_if_unique_id_configured()
                    else:
                        self._abort_if_unique_id_configured(
                            updates={
                                CONF_HOST: self._discovered_host,
                                CONF_USERNAME: user_input[CONF_USERNAME],
                                CONF_PASSWORD: user_input[CONF_PASSWORD],
                            }
                        )
                else:
                    await self.async_set_unique_id(self._discovered_host)
                    self._abort_if_unique_id_configured()

                for existing_entry in self._async_current_entries():
                    if (
                        existing_entry.unique_id == self._discovered_host
                        or existing_entry.data.get(CONF_HOST) == self._discovered_host
                    ):
                        return self.async_abort(reason="already_configured")

                custom_name = (user_input.get(CONF_NAME) or "").strip()
                title = custom_name or info.model or info.name or DEFAULT_NAME
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_HOST: self._discovered_host,
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        if self._discovered_auth_required:
            schema = vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME,
                        default=(user_input or {}).get(
                            CONF_USERNAME, DEFAULT_USERNAME
                        ),
                    ): str,
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Optional(
                        CONF_NAME,
                        default=(user_input or {}).get(CONF_NAME, ""),
                    ): str,
                }
            )
        else:
            schema = vol.Schema(
                {
                    vol.Optional(
                        CONF_NAME,
                        default=(user_input or {}).get(CONF_NAME, ""),
                    ): str,
                }
            )

        return self.async_show_form(
            step_id="dhcp_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "name": display_name,
                "host": self._discovered_ip,
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of host or credentials."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()

        if user_input is not None:
            normalized_host, info, errors = await self._async_validate_input(
                host=user_input[CONF_HOST],
                username=user_input[CONF_USERNAME],
                password=user_input[CONF_PASSWORD],
                context="reconfigure",
                timeout=int(
                    reconfigure_entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)
                ),
            )
            if not errors and normalized_host is not None and info is not None:
                entry_unique_id = reconfigure_entry.unique_id
                is_host_unique_id = bool(
                    entry_unique_id
                    and entry_unique_id.startswith(("http://", "https://"))
                )
                if (
                    entry_unique_id
                    and not is_host_unique_id
                    and info.serial_number != entry_unique_id
                ):
                    return self.async_abort(reason="wrong_device")

                for existing_entry in self._async_current_entries(include_ignore=False):
                    if (
                        existing_entry.entry_id == reconfigure_entry.entry_id
                        or getattr(existing_entry, "source", None) == SOURCE_IGNORE
                    ):
                        continue
                    if (
                        existing_entry.unique_id == normalized_host
                        or existing_entry.data.get(CONF_HOST) == normalized_host
                        or (
                            info.serial_number is not None
                            and existing_entry.unique_id == info.serial_number
                        )
                    ):
                        return self.async_abort(reason="already_configured")

                data_updates = {
                    CONF_HOST: normalized_host,
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                if is_host_unique_id:
                    return self.async_update_reload_and_abort(
                        reconfigure_entry,
                        unique_id=normalized_host,
                        data_updates=data_updates,
                    )

                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data_updates=data_updates,
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST,
                    default=(user_input or {}).get(
                        CONF_HOST, reconfigure_entry.data.get(CONF_HOST, "")
                    ),
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT)),
                vol.Required(
                    CONF_USERNAME,
                    default=(user_input or {}).get(
                        CONF_USERNAME,
                        reconfigure_entry.data.get(CONF_USERNAME, DEFAULT_USERNAME),
                    ),
                ): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when credentials fail."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm updated credentials during reauthentication."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            _, info, errors = await self._async_validate_input(
                host=reauth_entry.data[CONF_HOST],
                username=user_input[CONF_USERNAME],
                password=user_input[CONF_PASSWORD],
                context="reauth",
                timeout=int(reauth_entry.options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)),
            )
            if not errors and info is not None:
                entry_unique_id = reauth_entry.unique_id
                is_host_unique_id = bool(
                    entry_unique_id
                    and entry_unique_id.startswith(("http://", "https://"))
                )
                if (
                    entry_unique_id
                    and not is_host_unique_id
                    and info.serial_number != entry_unique_id
                ):
                    return self.async_abort(reason="wrong_device")

                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={
                        CONF_USERNAME: user_input[CONF_USERNAME],
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_USERNAME,
                    default=(user_input or {}).get(
                        CONF_USERNAME,
                        reauth_entry.data.get(CONF_USERNAME, DEFAULT_USERNAME),
                    ),
                ): str,
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                CONF_HOST: reauth_entry.data.get(CONF_HOST, ""),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Return the options flow handler."""
        return KostalPikoOptionsFlow()


class KostalPikoOptionsFlow(OptionsFlowWithReload):
    """Handle Kostal PIKO options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling and timeout options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                    CONF_NIGHT_SCAN_INTERVAL: int(user_input[CONF_NIGHT_SCAN_INTERVAL]),
                    CONF_ADAPTIVE_NIGHT_POLLING: bool(
                        user_input[CONF_ADAPTIVE_NIGHT_POLLING]
                    ),
                    CONF_TIMEOUT: int(user_input[CONF_TIMEOUT]),
                },
            )

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=5,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Required(
                    CONF_ADAPTIVE_NIGHT_POLLING,
                    default=options.get(
                        CONF_ADAPTIVE_NIGHT_POLLING, DEFAULT_ADAPTIVE_NIGHT_POLLING
                    ),
                ): BooleanSelector(),
                vol.Required(
                    CONF_NIGHT_SCAN_INTERVAL,
                    default=options.get(
                        CONF_NIGHT_SCAN_INTERVAL, DEFAULT_NIGHT_SCAN_INTERVAL
                    ),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_NIGHT_SCAN_INTERVAL,
                        max=MAX_NIGHT_SCAN_INTERVAL,
                        step=30,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Required(
                    CONF_TIMEOUT,
                    default=options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_TIMEOUT,
                        max=MAX_TIMEOUT,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
