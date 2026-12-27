"""Anchor dates for the calendar systems. Run: python3 -m unittest discover tests"""

import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import qt_support  # noqa: F401  (the tests' throwaway settings folder; must come first)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bluaos import calendars as C  # noqa: E402
from bluaos import regions, settings  # noqa: E402


def local(key: str, d: date) -> str:
    result = C.SYSTEMS[key].convert(d)
    return str(result) if result else "none"


class CalendarSystems(unittest.TestCase):
    def test_bengali_revised(self):
        self.assertEqual(local("bengali", date(2026, 4, 14)), "1 Boishakh 1433 BS")  # Pohela Boishakh
        self.assertEqual(local("bengali", date(2026, 4, 13)), "30 Choitro 1432 BS")
        self.assertEqual(local("bengali", date(2026, 2, 13)), "1 Falgun 1432 BS")    # Pohela Falgun
        self.assertEqual(local("bengali", date(2026, 1, 1)), "18 Poush 1432 BS")
        # Falgun gains a day in a leap year.
        self.assertEqual(local("bengali", date(2024, 3, 14)), "31 Falgun 1430 BS")
        self.assertEqual(local("bengali", date(2024, 3, 15)), "1 Choitro 1430 BS")

    def test_hijri_tabular(self):
        self.assertEqual(str(C._hijri_tabular(date(2025, 3, 1))), "1 Ramadan 1446 AH")
        self.assertEqual(str(C._hijri_tabular(date(2026, 5, 18))), "1 Dhu al-Hijjah 1447 AH")

    def test_solar_hijri(self):
        self.assertEqual(local("persian", date(2026, 3, 21)), "1 Farvardin 1405 SH")
        self.assertEqual(local("persian", date(2026, 3, 20)), "29 Esfand 1404 SH")
        self.assertEqual(local("afghan", date(2026, 3, 21)), "1 Hamal 1405 SH")

    def test_hebrew(self):
        self.assertEqual(local("hebrew", date(2026, 9, 12)), "1 Tishri 5787 AM")
        self.assertEqual(local("hebrew", date(2026, 9, 11)), "29 Elul 5786 AM")

    def test_ethiopian(self):
        self.assertEqual(local("ethiopian", date(2025, 9, 11)), "1 Meskerem 2018 EC")
        self.assertEqual(local("ethiopian", date(2023, 9, 11)), "6 Pagume 2015 EC")  # leap year
        self.assertEqual(local("ethiopian", date(2023, 9, 12)), "1 Meskerem 2016 EC")

    def test_saka(self):
        self.assertEqual(local("saka", date(2026, 3, 22)), "1 Chaitra 1948 SE")
        self.assertEqual(local("saka", date(2024, 3, 21)), "1 Chaitra 1946 SE")  # leap year

    def test_bikram_sambat(self):
        self.assertEqual(local("bikram", date(2026, 4, 14)), "1 Baisakh 2083 BS")
        self.assertEqual(local("bikram", date(1900, 1, 1)), "none")  # before the table

    def test_year_counted_systems(self):
        self.assertEqual(local("buddhist", date(2026, 5, 18)), "18 May 2569 BE")
        self.assertEqual(local("japanese", date(2019, 4, 30)), "30 April Heisei 31")
        self.assertEqual(local("japanese", date(2019, 5, 1)), "1 May Reiwa 1")
        self.assertEqual(local("minguo", date(2026, 5, 18)), "18 May 115 Minguo")

    def test_month_span(self):
        bengali = C.SYSTEMS["bengali"]
        self.assertEqual(C.month_span(bengali, date(2026, 5, 1), date(2026, 5, 31)), "Boishakh–Joishtho 1433 BS")
        self.assertEqual(C.month_span(bengali, date(2026, 4, 1), date(2026, 4, 30)), "Choitro 1432 BS – Boishakh 1433 BS")


class Regions(unittest.TestCase):
    def test_systems_follow_the_country(self):
        self.assertEqual([s.key for s in C.systems_for("BD")], ["bengali", "hijri"])
        self.assertEqual([s.key for s in C.systems_for("SA")], ["hijri"])
        self.assertEqual(C.systems_for("DE"), ())  # Gregorian only
        self.assertEqual(C.systems_for(""), ())

    def test_week_start(self):
        self.assertEqual(regions.week_start("IR"), 5)  # Saturday
        self.assertEqual(regions.week_start("BD"), 6)  # Sunday
        self.assertEqual(regions.week_start("DE"), 0)  # Monday

    def test_timezone_to_country(self):
        if not regions.zones()[1:]:
            self.skipTest("no zone.tab on this system")
        self.assertEqual(regions.country_of("Asia/Dhaka"), "BD")
        self.assertEqual(regions.country_of("Asia/Kathmandu"), "NP")
        self.assertEqual(regions.country_of("UTC"), "")


class TheMachinesOwnTimezone(unittest.TestCase):
    """A fresh Ubuntu Server is on "Etc/UTC". The list of timezones calls that zone "UTC", and a name the
    list does not have cannot be shown as the one chosen: first-boot setup's region box came up empty."""

    def test_a_zone_the_list_has_keeps_its_name(self):
        self.assertEqual(regions.listed("UTC"), "UTC")
        if regions.zone("Asia/Dhaka") is not None:
            self.assertEqual(regions.listed("Asia/Dhaka"), "Asia/Dhaka")

    def test_another_name_for_a_listed_zone_becomes_the_listed_one(self):
        if not regions.is_valid("Etc/UTC"):
            self.skipTest("this machine has no tz database")
        self.assertEqual(regions.listed("Etc/UTC"), "UTC")

    def test_a_zone_the_list_does_not_have_at_all_is_left_as_it_is(self):
        self.assertEqual(regions.listed("Nowhere/At_All"), "Nowhere/At_All")

    def test_the_machine_is_read_by_the_name_it_gives_and_then_given_the_listed_one(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        if not regions.is_valid("Etc/UTC"):
            self.skipTest("this machine has no tz database")
        with tempfile.TemporaryDirectory() as folder:
            named = Path(folder) / "timezone"
            named.write_text("Etc/UTC\n")
            self.assertEqual(regions.machine_timezone(named, Path(folder) / "missing"), "Etc/UTC")
            with mock.patch.object(regions, "machine_timezone", lambda: "Etc/UTC"):
                self.assertEqual(regions.system_timezone(), "UTC")
                self.assertIsNotNone(regions.zone(regions.system_timezone()))      # so it can be shown as chosen

    def test_a_machine_that_cannot_say_is_on_utc(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(regions.machine_timezone(Path(folder) / "no", Path(folder) / "no"), "UTC")

    def test_until_one_is_chosen_a_machine_on_utc_is_on_bangladesh_time(self):
        # Setup 02: the wizard offered UTC on an installed machine (which has no zone of its own).
        from unittest import mock
        with mock.patch.object(regions, "machine_timezone", lambda: "Etc/UTC"):
            self.assertEqual(regions.default_timezone(), "Asia/Dhaka")
        with mock.patch.object(regions, "machine_timezone", lambda: "Europe/London"):
            self.assertEqual(regions.default_timezone(), "Europe/London")      # a zone of its own is kept


class Settings(unittest.TestCase):
    def test_round_trip_and_corrupt_file(self):
        # The folder is put back as it was found, not taken away: every test after this one would
        # otherwise read and write the real ~/.config/bluaos.
        before = os.environ.get("BLUAOS_CONFIG_DIR")
        with tempfile.TemporaryDirectory() as directory:
            os.environ["BLUAOS_CONFIG_DIR"] = directory
            try:
                self.assertIsNone(settings.get("timezone"))
                self.assertTrue(settings.put("timezone", "Asia/Dhaka"))
                self.assertEqual(settings.get("timezone"), "Asia/Dhaka")
                settings.path().write_text("{broken")
                self.assertIsNone(settings.get("timezone"))  # no crash
            finally:
                os.environ["BLUAOS_CONFIG_DIR"] = before

    def test_the_tests_never_use_the_real_settings_folder(self):
        real = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "bluaos"
        self.assertTrue(os.environ.get("BLUAOS_CONFIG_DIR"))
        self.assertNotEqual(settings.path().parent.resolve(), real.resolve())


if __name__ == "__main__":
    unittest.main()
