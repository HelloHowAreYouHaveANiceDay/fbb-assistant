import unittest

from fbb.streaming import Claim, Player, legacy_auto_blockers as auto_blockers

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


class EspnSecondOpinion(unittest.TestCase):
    def test_espn_rates_the_drop_higher_is_held(self):   # plan #8: Joe for Porter Jr. (ESPN 13.6 vs 23.0)
        r = {1: Player(1, "Isaiah Joe", [0], ros=19.0, owned=10, espn_ros=13.6),
             2: Player(2, "Kevin Porter Jr.", [0], ros=17.2, owned=33, espn_ros=23.0)}
        why = auto_blockers(Claim(add=1, drop=2, bid=0, gain=22), r, LV)
        self.assertTrue(any("ESPN" in w for w in why))

    def test_espn_value_protects_an_underrated_man(self):
        from fbb.streaming import _core
        ps = [Player(i, f"p{i}", [0], ros=20.0 - i) for i in range(10)] + [Player(99, "back from injury", [0], ros=5.0, espn_ros=25.0)]
        self.assertIn(99, _core(ps, 9))


if __name__ == "__main__":
    unittest.main()
