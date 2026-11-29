"""Connected-lever tests: moving a lever must move the decision input it claims to control."""
import unittest

from fbb.project import project


def player(avg=30.0):
    return {"stats": [{"seasonId": 2027, "scoringPeriodId": 0, "statSourceId": 1, "statSplitTypeId": 0,
                       "appliedAverage": avg, "stats": {"42": 10}}]}


class ConnectedLevers(unittest.TestCase):
    def test_p_play_dtd_moves_a_day_to_day_projection(self):
        lo, _, _ = project(player(), 2027, True, "DAY_TO_DAY", dtd=0.2)
        hi, _, _ = project(player(), 2027, True, "DAY_TO_DAY", dtd=0.9)
        self.assertAlmostEqual(lo, 6.0)
        self.assertAlmostEqual(hi, 27.0)

    def test_p_play_dtd_does_not_touch_healthy_players(self):
        a, _, _ = project(player(), 2027, True, "ACTIVE", dtd=0.2)
        b, _, _ = project(player(), 2027, True, "ACTIVE", dtd=0.9)
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
