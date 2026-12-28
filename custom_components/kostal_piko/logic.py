"""Pure-stdlib coordinator logic helpers for Kostal PIKO."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
import math

from .const import STATUS_OFF


@dataclass(slots=True)
class DailyPeakTracker:
    """Track daily peak AC power (W) and the timestamp when it was first reached."""

    peak_power: int | None = None
    peak_time: datetime | None = None
    peak_date: date | None = None

    def update(
        self, current_power: int | float | None, now: datetime
    ) -> tuple[int | None, datetime | None]:
        """Update daily peak from a live AC power reading and local timestamp."""
        today = now.date()
        if self.peak_date != today:
            self.peak_date = today
            self.peak_power = 0
            self.peak_time = None

        if (
            current_power is not None
            and not isinstance(current_power, bool)
            and math.isfinite(current_power)
            and current_power > 0
        ):
            power_w = int(round(current_power))
            if power_w > 0 and (
                self.peak_power is None or power_w > self.peak_power
            ):
                self.peak_power = power_w
                self.peak_time = now

        return self.peak_power, self.peak_time

    def seed(
        self,
        power: int | float | None,
        *,
        peak_date: date | None,
        peak_time: datetime | None,
        today: date,
    ) -> bool:
        """Seed same-day daily peak from restored entity state; return True if updated."""
        if peak_date is None or peak_date != today:
            return False
        if (
            power is None
            or isinstance(power, bool)
            or not math.isfinite(power)
            or power < 0
        ):
            return False

        if self.peak_date is not None and today < self.peak_date:
            return False

        rolled_over = self.peak_date != today
        if rolled_over:
            self.peak_date = today
            self.peak_power = 0
            self.peak_time = None

        valid_time: datetime | None = None
        if (
            peak_time is not None
            and peak_time.tzinfo is not None
            and peak_time.date() == today
        ):
            valid_time = peak_time

        power_w = int(round(power))
        if power_w == 0:
            if self.peak_power is None:
                self.peak_power = 0
                self.peak_time = None
                return True
            return rolled_over

        if self.peak_power is None or power_w > self.peak_power:
            self.peak_power = power_w
            self.peak_time = valid_time
            return True

        if (
            power_w == self.peak_power
            and valid_time is not None
            and (
                self.peak_time is None
                or (
                    self.peak_time.tzinfo is not None
                    and valid_time.astimezone(UTC)
                    < self.peak_time.astimezone(UTC)
                )
            )
        ):
            self.peak_time = valid_time
            return True

        return False


@dataclass(slots=True)
class EnergySpikeGuard:
    """Protect TOTAL_INCREASING energy sensors against zero/regression spikes."""

    last_valid_total_energy: float | None = None
    last_valid_daily_energy: float | None = None
    last_daily_date: date | None = None

    def seed(self, value: float | None) -> None:
        """Seed guard with a restored positive total energy reading."""
        if value is None or not math.isfinite(value) or value <= 0:
            return
        if (
            self.last_valid_total_energy is None
            or value > self.last_valid_total_energy
        ):
            self.last_valid_total_energy = value

    def seed_daily_energy(
        self, value: float | None, *, current_date: date | None = None
    ) -> None:
        """Seed guard with a restored non-negative daily energy reading."""
        if value is None or not math.isfinite(value) or value < 0:
            return

        if self.last_daily_date is not None:
            if current_date is None or current_date < self.last_daily_date:
                return
            if current_date == self.last_daily_date:
                if (
                    self.last_valid_daily_energy is None
                    or value > self.last_valid_daily_energy
                ):
                    self.last_valid_daily_energy = value
                return
            self.last_valid_daily_energy = value
            self.last_daily_date = current_date
            return

        if (
            self.last_valid_daily_energy is None
            or value > self.last_valid_daily_energy
        ):
            self.last_valid_daily_energy = value
        if current_date is not None:
            self.last_daily_date = current_date

    def filter_total_energy(
        self, incoming: float | None
    ) -> tuple[float | None, bool]:
        """Return (safe_value, was_rejected) for an incoming total_energy reading."""
        if incoming is None:
            return self.last_valid_total_energy, False

        if not math.isfinite(incoming) or incoming <= 0:
            return self.last_valid_total_energy, True

        if (
            self.last_valid_total_energy is not None
            and incoming < self.last_valid_total_energy
        ):
            return self.last_valid_total_energy, True

        self.last_valid_total_energy = incoming
        return incoming, False

    def filter_daily_energy(
        self,
        incoming: float | None,
        *,
        producing: bool,
        current_date: date | None = None,
    ) -> tuple[float | None, bool]:
        """Return (safe_value, was_rejected) for an incoming daily_energy reading."""
        if incoming is None:
            return self.last_valid_daily_energy, False

        if not math.isfinite(incoming) or incoming < 0:
            return self.last_valid_daily_energy, True

        prev = self.last_valid_daily_energy
        is_new_day = (
            current_date is not None and self.last_daily_date != current_date
        )

        if (
            not is_new_day
            and prev is not None
            and incoming < prev
            and (producing or incoming > 0)
        ):
            return prev, True

        self.last_valid_daily_energy = incoming
        if current_date is not None and (
            incoming == 0.0
            or (
                producing
                and not (
                    is_new_day
                    and prev is not None
                    and prev > 0
                    and incoming == prev
                )
            )
        ):
            self.last_daily_date = current_date
        return incoming, False


def select_scan_interval(
    status: str,
    day_interval: int,
    night_interval: int,
    adaptive: bool,
) -> int:
    """Choose polling interval in seconds based on inverter status."""
    if adaptive and status == STATUS_OFF:
        return night_interval
    return day_interval
