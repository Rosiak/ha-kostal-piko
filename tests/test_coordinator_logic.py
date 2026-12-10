"""Unit tests for EnergySpikeGuard and adaptive polling logic."""

from __future__ import annotations

from datetime import date
import unittest

from tests._loader import ensure_component_package

ensure_component_package()

from custom_components.kostal_piko.const import (  # noqa: E402
    STATUS_FEED_IN_MPP,
    STATUS_IDLE,
    STATUS_OFF,
)
from custom_components.kostal_piko.logic import (  # noqa: E402
    EnergySpikeGuard,
    select_scan_interval,
)


class TestEnergySpikeGuard(unittest.TestCase):
    """Verify total_energy protection for Home Assistant Energy Dashboard."""

    def test_rejects_zero_and_preserves_last_valid(self) -> None:
        guard = EnergySpikeGuard()

        val, rejected = guard.filter_total_energy(None)
        self.assertIsNone(val)
        self.assertFalse(rejected)

        val, rejected = guard.filter_total_energy(0.0)
        self.assertIsNone(val)
        self.assertTrue(rejected)

        val, rejected = guard.filter_total_energy(42100.0)
        self.assertEqual(val, 42100.0)
        self.assertFalse(rejected)

        # Night zero / None / negative spike must keep 42100.0
        val, rejected = guard.filter_total_energy(0.0)
        self.assertEqual(val, 42100.0)
        self.assertTrue(rejected)

        val, rejected = guard.filter_total_energy(-5.0)
        self.assertEqual(val, 42100.0)
        self.assertTrue(rejected)

        val, rejected = guard.filter_total_energy(None)
        self.assertEqual(val, 42100.0)
        self.assertFalse(rejected)

    def test_rejects_counter_regression_and_accepts_increase(self) -> None:
        guard = EnergySpikeGuard()
        guard.seed(50000.0)

        val, rejected = guard.filter_total_energy(49999.0)
        self.assertEqual(val, 50000.0)
        self.assertTrue(rejected)

        val, rejected = guard.filter_total_energy(50003.0)
        self.assertEqual(val, 50003.0)
        self.assertFalse(rejected)

    def test_seed_ignores_non_positive_and_lower_values(self) -> None:
        guard = EnergySpikeGuard()
        guard.seed(None)
        guard.seed(0.0)
        self.assertIsNone(guard.last_valid_total_energy)

        guard.seed(12345.0)
        guard.seed(10000.0)
        self.assertEqual(guard.last_valid_total_energy, 12345.0)

    def test_daily_energy_rejects_midday_zero_and_drop_while_producing(self) -> None:
        guard = EnergySpikeGuard()

        val, rejected = guard.filter_daily_energy(None, producing=True)
        self.assertIsNone(val)
        self.assertFalse(rejected)

        val, rejected = guard.filter_daily_energy(4.25, producing=True)
        self.assertEqual(val, 4.25)
        self.assertFalse(rejected)

        # Mid-day 0.0 glitch while producing must be rejected
        val, rejected = guard.filter_daily_energy(0.0, producing=True)
        self.assertEqual(val, 4.25)
        self.assertTrue(rejected)

        # Mid-day drop while producing must be rejected
        val, rejected = guard.filter_daily_energy(3.10, producing=True)
        self.assertEqual(val, 4.25)
        self.assertTrue(rejected)

        # Negative reading must be rejected
        val, rejected = guard.filter_daily_energy(-0.5, producing=True)
        self.assertEqual(val, 4.25)
        self.assertTrue(rejected)

        # Transient None preserves last valid without warning/rejection
        val, rejected = guard.filter_daily_energy(None, producing=True)
        self.assertEqual(val, 4.25)
        self.assertFalse(rejected)

        # Equal or increasing reading is accepted
        val, rejected = guard.filter_daily_energy(4.25, producing=True)
        self.assertEqual(val, 4.25)
        self.assertFalse(rejected)

        val, rejected = guard.filter_daily_energy(5.80, producing=True)
        self.assertEqual(val, 5.80)
        self.assertFalse(rejected)

    def test_daily_energy_allows_clean_reset_when_not_producing(self) -> None:
        guard = EnergySpikeGuard()
        guard.filter_daily_energy(18.42, producing=True)

        # Negative values are still rejected even when not producing
        val, rejected = guard.filter_daily_energy(-1.0, producing=False)
        self.assertEqual(val, 18.42)
        self.assertTrue(rejected)

        # Midnight / standby reset to 0.0 while not producing is accepted
        val, rejected = guard.filter_daily_energy(0.0, producing=False)
        self.assertEqual(val, 0.0)
        self.assertFalse(rejected)
        self.assertEqual(guard.last_valid_daily_energy, 0.0)

        # Next morning production climbs cleanly from 0.0
        val, rejected = guard.filter_daily_energy(0.15, producing=True)
        self.assertEqual(val, 0.15)
        self.assertFalse(rejected)

    def test_seed_daily_energy(self) -> None:
        guard = EnergySpikeGuard()
        guard.seed_daily_energy(None)
        guard.seed_daily_energy(-2.0)
        self.assertIsNone(guard.last_valid_daily_energy)

        guard.seed_daily_energy(0.0)
        self.assertEqual(guard.last_valid_daily_energy, 0.0)

        guard.seed_daily_energy(7.55)
        self.assertEqual(guard.last_valid_daily_energy, 7.55)

        # Lower restored value must not overwrite higher seeded value
        guard.seed_daily_energy(5.0)
        self.assertEqual(guard.last_valid_daily_energy, 7.55)

        # Seeded guard protects against mid-day 0.0 while producing
        val, rejected = guard.filter_daily_energy(0.0, producing=True)
        self.assertEqual(val, 7.55)
        self.assertTrue(rejected)

    def test_daily_energy_allows_sunrise_reset_after_overnight_carryover(self) -> None:
        guard = EnergySpikeGuard()
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)

        # Day 1 afternoon production finishes at 7.19 kWh
        val, rejected = guard.filter_daily_energy(
            7.19, producing=True, current_date=day1
        )
        self.assertEqual(val, 7.19)
        self.assertFalse(rejected)

        # Overnight (even past midnight on Day 2) Kostal still reports 7.19 while off
        val, rejected = guard.filter_daily_energy(
            7.19, producing=False, current_date=day2
        )
        self.assertEqual(val, 7.19)
        self.assertFalse(rejected)

        # Sunrise on Day 2 jumps directly from off (7.19) to producing (0.02)
        val, rejected = guard.filter_daily_energy(
            0.02, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.02)
        self.assertFalse(rejected)

        # Later on Day 2, a mid-day glitch drop to 0.0 while producing is still rejected
        val, rejected = guard.filter_daily_energy(
            0.0, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.02)
        self.assertTrue(rejected)

    def test_daily_energy_post_midnight_restart_fresh_guard_allows_sunrise_reset(
        self,
    ) -> None:
        guard = EnergySpikeGuard()
        day2 = date(2026, 12, 7)

        # Fresh guard (last_daily_date=None) observes yesterday's carryover at 02:00 while off
        val, rejected = guard.filter_daily_energy(
            7.19, producing=False, current_date=day2
        )
        self.assertEqual(val, 7.19)
        self.assertFalse(rejected)
        self.assertIsNone(guard.last_daily_date)

        # Sunrise on Day 2 jumps directly from off (7.19) to producing (0.02) -> accepted
        val, rejected = guard.filter_daily_energy(
            0.02, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.02)
        self.assertFalse(rejected)
        self.assertEqual(guard.last_daily_date, day2)

        # Subsequent Day 2 mid-day drop to 0.0 while producing -> rejected
        val, rejected = guard.filter_daily_energy(
            0.0, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.02)
        self.assertTrue(rejected)

    def test_daily_energy_seeded_with_yesterday_allows_day2_sunrise_reset(
        self,
    ) -> None:
        guard = EnergySpikeGuard()
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)

        guard.seed_daily_energy(14.5, current_date=day1)
        self.assertEqual(guard.last_valid_daily_energy, 14.5)
        self.assertEqual(guard.last_daily_date, day1)

        # Day 2 sunrise jumps directly to 0.05 while producing -> accepted
        val, rejected = guard.filter_daily_energy(
            0.05, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.05)
        self.assertFalse(rejected)
        self.assertEqual(guard.last_daily_date, day2)

        # Later on Day 2, mid-day drop to 0.0 while producing -> rejected
        val, rejected = guard.filter_daily_energy(
            0.0, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.05)
        self.assertTrue(rejected)

    def test_daily_energy_double_post_midnight_pre_sunrise_restart(self) -> None:
        guard = EnergySpikeGuard()
        day2 = date(2026, 12, 7)

        # Second post-midnight pre-sunrise restart restores yesterday's carryover with no date stamp
        guard.seed_daily_energy(15.2, current_date=None)
        self.assertEqual(guard.last_valid_daily_energy, 15.2)
        self.assertIsNone(guard.last_daily_date)

        # Pre-sunrise off poll still reporting carryover must not stamp day2
        val, rejected = guard.filter_daily_energy(
            15.2, producing=False, current_date=day2
        )
        self.assertEqual(val, 15.2)
        self.assertFalse(rejected)
        self.assertIsNone(guard.last_daily_date)

        # Sunrise on Day 2 jumps directly to 0.05 while producing -> accepted
        val, rejected = guard.filter_daily_energy(
            0.05, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.05)
        self.assertFalse(rejected)
        self.assertEqual(guard.last_daily_date, day2)

        # Subsequent Day 2 mid-day glitch drop to 0.0 while producing -> rejected
        val, rejected = guard.filter_daily_energy(
            0.0, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.05)
        self.assertTrue(rejected)

    def test_daily_energy_seeded_zero_on_day2_allows_sunrise_production(self) -> None:
        guard = EnergySpikeGuard()
        day2 = date(2026, 12, 7)

        guard.seed_daily_energy(0.0, current_date=day2)
        self.assertEqual(guard.last_valid_daily_energy, 0.0)
        self.assertEqual(guard.last_daily_date, day2)

        val, rejected = guard.filter_daily_energy(
            0.05, producing=True, current_date=day2
        )
        self.assertEqual(val, 0.05)
        self.assertFalse(rejected)
        self.assertEqual(guard.last_daily_date, day2)

    def test_non_finite_and_negative_inputs_rejected_without_poisoning_state(
        self,
    ) -> None:
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)
        bad_total = (float("nan"), float("inf"), float("-inf"), -5.0, 0.0)
        bad_daily = (float("nan"), float("inf"), float("-inf"), -1.0)

        # Fresh guard must reject without initializing state
        fresh = EnergySpikeGuard()
        for bad in bad_total:
            with self.subTest(stage="fresh_total", bad=bad):
                fresh.seed(bad)
                self.assertIsNone(fresh.last_valid_total_energy)
                val, rejected = fresh.filter_total_energy(bad)
                self.assertIsNone(val)
                self.assertTrue(rejected)
                self.assertIsNone(fresh.last_valid_total_energy)

        for bad in bad_daily:
            with self.subTest(stage="fresh_daily", bad=bad):
                fresh.seed_daily_energy(bad, current_date=day1)
                self.assertIsNone(fresh.last_valid_daily_energy)
                self.assertIsNone(fresh.last_daily_date)
                for producing in (True, False):
                    val, rejected = fresh.filter_daily_energy(
                        bad, producing=producing, current_date=day1
                    )
                    self.assertIsNone(val)
                    self.assertTrue(rejected)
                    self.assertIsNone(fresh.last_valid_daily_energy)
                    self.assertIsNone(fresh.last_daily_date)

        # Populated guard must preserve existing state untouched
        guard = EnergySpikeGuard()
        guard.seed(12345.0)
        guard.seed_daily_energy(7.25, current_date=day1)

        for bad in bad_total:
            with self.subTest(stage="populated_total", bad=bad):
                guard.seed(bad)
                self.assertEqual(guard.last_valid_total_energy, 12345.0)
                val, rejected = guard.filter_total_energy(bad)
                self.assertEqual(val, 12345.0)
                self.assertTrue(rejected)
                self.assertEqual(guard.last_valid_total_energy, 12345.0)

        for bad in bad_daily:
            with self.subTest(stage="populated_daily", bad=bad):
                guard.seed_daily_energy(bad, current_date=day2)
                self.assertEqual(guard.last_valid_daily_energy, 7.25)
                self.assertEqual(guard.last_daily_date, day1)
                for producing in (True, False):
                    val, rejected = guard.filter_daily_energy(
                        bad, producing=producing, current_date=day2
                    )
                    self.assertEqual(val, 7.25)
                    self.assertTrue(rejected)
                    self.assertEqual(guard.last_valid_daily_energy, 7.25)
                    self.assertEqual(guard.last_daily_date, day1)

        # Subsequent valid readings still work cleanly
        self.assertEqual(guard.filter_total_energy(12350.0), (12350.0, False))
        self.assertEqual(
            guard.filter_daily_energy(8.0, producing=True, current_date=day1),
            (8.0, False),
        )

    def test_seed_daily_energy_date_precedence(self) -> None:
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)
        day3 = date(2026, 12, 8)
        guard = EnergySpikeGuard()

        guard.seed_daily_energy(10.0, current_date=day2)
        self.assertEqual(guard.last_valid_daily_energy, 10.0)
        self.assertEqual(guard.last_daily_date, day2)

        # Existing date is never overwritten by None or an older date
        guard.seed_daily_energy(25.0, current_date=None)
        self.assertEqual(guard.last_valid_daily_energy, 10.0)
        self.assertEqual(guard.last_daily_date, day2)

        guard.seed_daily_energy(30.0, current_date=day1)
        self.assertEqual(guard.last_valid_daily_energy, 10.0)
        self.assertEqual(guard.last_daily_date, day2)

        # Same date: lower value ignored, higher value accepted
        guard.seed_daily_energy(8.0, current_date=day2)
        self.assertEqual(guard.last_valid_daily_energy, 10.0)
        self.assertEqual(guard.last_daily_date, day2)

        guard.seed_daily_energy(12.5, current_date=day2)
        self.assertEqual(guard.last_valid_daily_energy, 12.5)
        self.assertEqual(guard.last_daily_date, day2)

        # Newer date replaces both value and date even with lower value
        guard.seed_daily_energy(0.4, current_date=day3)
        self.assertEqual(guard.last_valid_daily_energy, 0.4)
        self.assertEqual(guard.last_daily_date, day3)

    def test_late_overnight_carryover_tick_does_not_stamp_day2(self) -> None:
        guard = EnergySpikeGuard()
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)

        self.assertEqual(
            guard.filter_daily_energy(15.10, producing=True, current_date=day1),
            (15.10, False),
        )
        self.assertEqual(guard.last_daily_date, day1)

        # Late overnight carryover tick on Day 2 while not producing must not stamp day2
        self.assertEqual(
            guard.filter_daily_energy(15.20, producing=False, current_date=day2),
            (15.20, False),
        )
        self.assertEqual(guard.last_daily_date, day1)

        # Day 2 sunrise reset to 0.02 is accepted and stamps day2
        self.assertEqual(
            guard.filter_daily_energy(0.02, producing=True, current_date=day2),
            (0.02, False),
        )
        self.assertEqual(guard.last_daily_date, day2)

        # Mid-day 0.0 glitch on Day 2 is still rejected
        self.assertEqual(
            guard.filter_daily_energy(0.0, producing=True, current_date=day2),
            (0.02, True),
        )

    def test_first_day2_producing_unchanged_carryover_does_not_stamp_day2(
        self,
    ) -> None:
        guard = EnergySpikeGuard()
        day1 = date(2026, 12, 6)
        day2 = date(2026, 12, 7)

        self.assertEqual(
            guard.filter_daily_energy(18.50, producing=True, current_date=day1),
            (18.50, False),
        )
        self.assertEqual(guard.last_daily_date, day1)

        # First Day 2 producing poll still holding unchanged carryover (18.50 == prev)
        self.assertEqual(
            guard.filter_daily_energy(18.50, producing=True, current_date=day2),
            (18.50, False),
        )
        self.assertEqual(guard.last_daily_date, day1)

        # Next poll reports actual Day 2 reset 0.02 -> accepted and stamps day2
        self.assertEqual(
            guard.filter_daily_energy(0.02, producing=True, current_date=day2),
            (0.02, False),
        )
        self.assertEqual(guard.last_daily_date, day2)

        # Subsequent mid-day 0.0 glitch on Day 2 is rejected
        self.assertEqual(
            guard.filter_daily_energy(0.0, producing=True, current_date=day2),
            (0.02, True),
        )

    def test_midday_idle_nonzero_regression_rejected_while_zero_reset_accepted(
        self,
    ) -> None:
        guard = EnergySpikeGuard()
        day1 = date(2026, 12, 6)

        self.assertEqual(
            guard.filter_daily_energy(14.20, producing=True, current_date=day1),
            (14.20, False),
        )
        self.assertEqual(guard.last_daily_date, day1)

        # Same-day non-zero regression while not producing is rejected
        self.assertEqual(
            guard.filter_daily_energy(10.0, producing=False, current_date=day1),
            (14.20, True),
        )
        self.assertEqual(guard.last_valid_daily_energy, 14.20)
        self.assertEqual(guard.last_daily_date, day1)

        # Same-day clean reset to 0.0 while not producing (e.g. 23:43) is accepted
        self.assertEqual(
            guard.filter_daily_energy(0.0, producing=False, current_date=day1),
            (0.0, False),
        )
        self.assertEqual(guard.last_valid_daily_energy, 0.0)
        self.assertEqual(guard.last_daily_date, day1)


class TestAdaptivePolling(unittest.TestCase):
    """Verify adaptive daytime/nighttime scan interval selection."""

    def test_select_scan_interval(self) -> None:
        self.assertEqual(select_scan_interval(STATUS_OFF, 30, 300, True), 300)
        self.assertEqual(select_scan_interval(STATUS_IDLE, 30, 300, True), 30)
        self.assertEqual(select_scan_interval(STATUS_FEED_IN_MPP, 30, 300, True), 30)
        self.assertEqual(select_scan_interval(STATUS_OFF, 30, 300, False), 30)
