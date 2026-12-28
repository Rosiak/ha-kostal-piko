"""DataUpdateCoordinator for Kostal PIKO."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import math
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    KostalPikoAuthError,
    KostalPikoClient,
    KostalPikoConnectionError,
    KostalPikoParseError,
)
from .const import (
    CONF_ADAPTIVE_NIGHT_POLLING,
    CONF_NIGHT_SCAN_INTERVAL,
    CONF_SCAN_INTERVAL,
    DEFAULT_ADAPTIVE_NIGHT_POLLING,
    DEFAULT_FAILURE_TOLERANCE,
    DEFAULT_NIGHT_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .logic import DailyPeakTracker, EnergySpikeGuard, select_scan_interval
from .parser import PikoData, PikoDeviceInfo

if TYPE_CHECKING:
    from . import KostalPikoConfigEntry

_LOGGER = logging.getLogger(__name__)


class KostalPikoCoordinator(DataUpdateCoordinator[PikoData]):
    """Coordinate local polling of a Kostal PIKO inverter."""

    config_entry: KostalPikoConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: KostalPikoConfigEntry,
        client: KostalPikoClient,
        device_info_meta: PikoDeviceInfo,
        initial_data: PikoData | None = None,
    ) -> None:
        self.client = client
        self.device_info_meta = device_info_meta
        self._initial_data: PikoData | None = initial_data
        self.energy_guard = EnergySpikeGuard()
        self.daily_peak_tracker = DailyPeakTracker()
        self.consecutive_failures = 0
        self.last_error: str | None = None
        self.poll_ba = device_info_meta.has_ba_sensor

        options = config_entry.options
        self.day_scan_interval = int(
            options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        self.night_scan_interval = int(
            options.get(CONF_NIGHT_SCAN_INTERVAL, DEFAULT_NIGHT_SCAN_INTERVAL)
        )
        self.adaptive_night_polling = bool(
            options.get(CONF_ADAPTIVE_NIGHT_POLLING, DEFAULT_ADAPTIVE_NIGHT_POLLING)
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{config_entry.entry_id}",
            update_interval=timedelta(seconds=self.day_scan_interval),
        )

    @property
    def daily_peak_power(self) -> int | None:
        """Return today's peak AC power in watts."""
        return self.daily_peak_tracker.peak_power

    @property
    def daily_peak_time(self) -> datetime | None:
        """Return the local timestamp when today's peak AC power was reached."""
        return self.daily_peak_tracker.peak_time

    def seed_daily_peak(
        self,
        power: int | float | None,
        *,
        peak_date: date | None = None,
        peak_time: datetime | None = None,
    ) -> bool:
        """Seed today's peak AC power and time from restored entity state."""
        now = dt_util.now()
        today = now.date()
        local_peak_time: datetime | None = None
        if peak_time is not None and peak_time.tzinfo is not None:
            local_peak_time = (
                peak_time.astimezone(now.tzinfo)
                if now.tzinfo is not None
                else dt_util.as_local(peak_time)
            )
            if peak_date is None:
                peak_date = local_peak_time.date()
        updated = self.daily_peak_tracker.seed(
            power,
            peak_date=peak_date,
            peak_time=local_peak_time,
            today=today,
        )
        if updated:
            self.async_update_listeners()
        return updated

    def seed_total_energy(self, value: float | None) -> None:
        """Seed total energy spike guard from restored entity state."""
        self.energy_guard.seed(value)
        seeded = self.energy_guard.last_valid_total_energy
        if (
            seeded is not None
            and self.data is not None
            and (self.data.total_energy is None or self.data.total_energy < seeded)
        ):
            self.data.total_energy = seeded

    def seed_daily_energy(
        self, value: float | None, *, restored_date: date | None = None
    ) -> bool:
        """Seed daily energy spike guard from restored entity state."""
        if value is None or not math.isfinite(value) or value < 0:
            return False

        today = dt_util.now().date()
        if (
            self.data is not None
            and not self.data.producing
            and self.data.daily_energy == 0.0
            and value > 0
        ):
            return False
        if (
            self.data is not None
            and self.data.producing
            and restored_date is not None
            and restored_date != today
        ):
            return False

        self.energy_guard.seed_daily_energy(value, current_date=restored_date)
        if self.data is not None and (
            self.data.daily_energy is None
            or (
                self.data.producing
                and restored_date == today
                and self.data.daily_energy < value
            )
        ):
            self.data.daily_energy = value
        return True

    async def _async_update_data(self) -> PikoData:
        """Fetch latest data from the Kostal PIKO inverter."""
        if self._initial_data is not None:
            data = self._initial_data
            self._initial_data = None
        else:
            try:
                data = await self.client.async_fetch_data(include_ba=self.poll_ba)
            except KostalPikoAuthError as err:
                self.last_error = str(err)
                raise ConfigEntryAuthFailed(str(err)) from err
            except (KostalPikoConnectionError, KostalPikoParseError) as err:
                self.consecutive_failures += 1
                self.last_error = str(err)
                if (
                    self.data is not None
                    and self.consecutive_failures < DEFAULT_FAILURE_TOLERANCE
                ):
                    _LOGGER.debug(
                        "Transient error polling Kostal PIKO (%s/%s): %s",
                        self.consecutive_failures,
                        DEFAULT_FAILURE_TOLERANCE,
                        err,
                    )
                    return self.data

                self.update_interval = timedelta(seconds=self.day_scan_interval)
                raise UpdateFailed(str(err)) from err

        self.consecutive_failures = 0
        self.last_error = None

        safe_total, total_rejected = self.energy_guard.filter_total_energy(
            data.total_energy
        )
        if total_rejected:
            _LOGGER.warning(
                "Ignored anomalous total_energy reading (%s) to protect Energy Dashboard; "
                "keeping %s",
                data.total_energy,
                safe_total,
            )
        data.total_energy = safe_total

        now = dt_util.now()

        safe_daily, daily_rejected = self.energy_guard.filter_daily_energy(
            data.daily_energy,
            producing=data.producing,
            current_date=now.date(),
        )
        if daily_rejected:
            _LOGGER.warning(
                "Ignored anomalous daily_energy reading (%s); keeping %s",
                data.daily_energy,
                safe_daily,
            )
        data.daily_energy = safe_daily

        self.daily_peak_tracker.update(data.current_power, now)

        next_interval = select_scan_interval(
            data.status,
            self.day_scan_interval,
            self.night_scan_interval,
            self.adaptive_night_polling,
        )
        target_delta = timedelta(seconds=next_interval)
        if self.update_interval != target_delta:
            _LOGGER.debug(
                "Adjusting Kostal PIKO polling interval to %ss (status=%s)",
                next_interval,
                data.status,
            )
            self.update_interval = target_delta

        return data
