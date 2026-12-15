from datetime import date

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from freezegun import freeze_time

from ..models import Holiday
from ..utils import get_holiday_by_date, is_holiday, is_today_holiday


@freeze_time("2026-06-10 12:00")
class HolidayUtilsTests(TestCase):
    def setUp(self):
        self.repeating = Holiday.objects.create(name="Labour Day", date=date(2026, 5, 1), repeats_annually=True)
        self.single = Holiday.objects.create(name="Christmas", date=date(2024, 12, 25), repeats_annually=False)

    def test_repeating_holiday_applies_every_year(self):
        for year in (2025, 2026, 2027):
            self.assertEqual(get_holiday_by_date(date(year, 5, 1)), self.repeating, year)

    def test_single_holiday_applies_in_its_year_only(self):
        self.assertEqual(get_holiday_by_date(date(2024, 12, 25)), self.single)
        self.assertIsNone(get_holiday_by_date(date(2025, 12, 25)))

    def test_other_days_are_no_holidays(self):
        # Same day of another month, same month, and the day after.
        for day in (date(2026, 6, 1), date(2026, 5, 2), date(2024, 12, 26)):
            self.assertIsNone(get_holiday_by_date(day), day)

    def test_is_holiday(self):
        self.assertTrue(is_holiday(date(2026, 5, 1)))
        self.assertFalse(is_holiday(date(2026, 5, 2)))

    def test_is_today_holiday(self):
        self.assertFalse(is_today_holiday(ignore_cache=True))
        Holiday.objects.create(name="Today's Holiday", date=date(2026, 6, 10))
        self.assertTrue(is_today_holiday(ignore_cache=True))


class IsTodayHolidayCacheTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_answer_is_cached_until_invalidated(self):
        self.assertFalse(is_today_holiday())
        # Created without the signal that clears the cache: the cached answer stays.
        Holiday.objects.bulk_create([Holiday(name="Today", date=timezone.localdate())])
        self.assertFalse(is_today_holiday())
        self.assertTrue(is_today_holiday(ignore_cache=True))
        self.assertTrue(is_today_holiday())

    def test_saving_a_holiday_clears_the_cache(self):
        self.assertFalse(is_today_holiday())
        Holiday.objects.create(name="Today", date=timezone.localdate())
        self.assertTrue(is_today_holiday())

    def test_deleting_a_holiday_clears_the_cache(self):
        holiday = Holiday.objects.create(name="Today", date=timezone.localdate())
        self.assertTrue(is_today_holiday())
        holiday.delete()
        self.assertFalse(is_today_holiday())
