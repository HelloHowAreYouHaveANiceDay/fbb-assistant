import datetime as dt
import unittest
from zoneinfo import ZoneInfo

from fbb.claims import next_process, period_dates

ET = ZoneInfo("America/New_York")


class ClaimGlueTests(unittest.TestCase):
    def test_next_process_is_tue_fri_sun_noon_et(self):
        sun_morning = dt.datetime(2026, 11, 29, 9, 0, tzinfo=ET)
        self.assertEqual(next_process(sun_morning), dt.datetime(2026, 11, 29, 12, 0, tzinfo=ET))
        sun_after = dt.datetime(2026, 11, 29, 12, 1, tzinfo=ET)
        self.assertEqual(next_process(sun_after), dt.datetime(2026, 12, 1, 12, 0, tzinfo=ET))
        wed = dt.datetime(2026, 12, 2, 8, 0, tzinfo=ET)
        self.assertEqual(next_process(wed).weekday(), 4)

    def test_period_dates_interpolates_gameless_days(self):
        ms = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=ET).timestamp() * 1000)
        sched = {"settings": {"proTeams": [{"id": 1, "proGamesByScoringPeriod": {
            "1": [{"date": ms("2026-10-20T19:30")}], "3": [{"date": ms("2026-10-22T19:30")}]}}]}}
        pd = period_dates(sched)
        self.assertEqual(pd[2].isoformat(), "2026-10-21")   # no game that day, still mapped


if __name__ == "__main__":
    unittest.main()
