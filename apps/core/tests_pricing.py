from datetime import datetime, timedelta, timezone as dt_tz
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.pricing.services import calculate_fee

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=dt_tz.utc)


def fee(minutes, **kw):
    args = dict(hourly_rate="10000", daily_rate="100000", grace_period_minutes=15, minimum_fee="0")
    args.update(kw)
    return calculate_fee(T0, T0 + timedelta(minutes=minutes), **args)


class PricingServiceTests(SimpleTestCase):
    def test_spec_cases(self):
        expected = {10: 0, 15: 0, 16: 10000, 30: 10000, 60: 10000, 61: 20000, 120: 20000, 121: 30000, 180: 30000}
        for minutes, value in expected.items():
            with self.subTest(minutes=minutes):
                self.assertEqual(fee(minutes), Decimal(value))

    def test_seconds_round_up(self):
        self.assertEqual(calculate_fee(T0, T0 + timedelta(minutes=15, seconds=1), 10000, 100000, 15), Decimal("10000.00"))

    def test_daily_cap_and_blocks(self):
        self.assertEqual(fee(12 * 60), Decimal("100000"))          # 120000 hourly -> capped at daily
        self.assertEqual(fee(24 * 60), Decimal("100000"))
        self.assertEqual(fee(24 * 60 + 30), Decimal("110000"))
        self.assertEqual(fee(48 * 60 + 61), Decimal("220000"))

    def test_minimum_fee_only_when_charged(self):
        self.assertEqual(fee(10, minimum_fee="15000"), Decimal(0))
        self.assertEqual(fee(30, minimum_fee="15000"), Decimal("15000"))

    def test_midnight_crossing(self):
        a = datetime(2026, 3, 1, 23, 50, tzinfo=dt_tz.utc)
        b = datetime(2026, 3, 2, 0, 20, tzinfo=dt_tz.utc)
        self.assertEqual(calculate_fee(a, b, 10000, 100000, 15), Decimal("10000.00"))

    def test_exit_before_entry_rejected(self):
        with self.assertRaises(ValidationError):
            calculate_fee(T0, T0 - timedelta(minutes=1), 10000, 100000, 15)

    def test_returns_decimal(self):
        self.assertIsInstance(fee(90), Decimal)
