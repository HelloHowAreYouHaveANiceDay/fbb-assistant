import unittest

from fbb.streaming import Claim, Player, auto_blockers

LV = {"auto_drop_max_owned": 40.0, "auto_max_ros_downgrade": 0.0}


def P(pid, name, ros, owned=5.0, injury="ACTIVE"):
    return Player(pid=pid, name=name, elig=[0], ros=ros, owned=owned, injury=injury)


class AutoBlockers(unittest.TestCase):
    def setUp(self):
        self.r = {1: P(1, "Streamer", 22.0), 2: P(2, "Bench big", 18.0),
                  3: P(3, "Jalen Johnson", 40.0, owned=99.6), 4: P(4, "Reaves", 35.0, owned=98.8, injury="OUT"),
                  5: P(5, "Hurt scrub", 10.0, injury="DAY_TO_DAY")}

    def test_plain_stream_is_safe(self):
        self.assertEqual(auto_blockers(Claim(add=1, drop=2, bid=0, gain=10), self.r, LV), [])

    def test_star_with_no_game_in_window_is_held(self):   # plan #7: JJ had no game Dec 6-7
        why = auto_blockers(Claim(add=1, drop=3, bid=0, gain=27), self.r, LV)
        self.assertTrue(any("rostered" in w for w in why))

    def test_injured_star_is_held(self):                   # the Reaves case
        why = auto_blockers(Claim(add=1, drop=4, bid=0, gain=27), self.r, LV)
        self.assertTrue(any("OUT" in w for w in why) and any("rostered" in w for w in why))

    def test_any_injured_drop_is_held(self):
        self.assertTrue(auto_blockers(Claim(add=1, drop=5, bid=0, gain=5), self.r, LV))

    def test_ros_downgrade_is_held(self):
        self.assertTrue(auto_blockers(Claim(add=2, drop=1, bid=0, gain=5), self.r, LV))

    def test_owned_lever_moves_the_decision(self):
        r = dict(self.r); r[2] = P(2, "Bench big", 18.0, owned=50.0)
        self.assertTrue(auto_blockers(Claim(add=1, drop=2, bid=0, gain=5), r, LV))
        self.assertEqual(auto_blockers(Claim(add=1, drop=2, bid=0, gain=5), r, {**LV, "auto_drop_max_owned": 60.0}), [])


if __name__ == "__main__":
    unittest.main()
