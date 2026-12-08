"""Connected-lever tests: moving a lever must move the decision input it claims to control."""
import unittest

from fbb.project import project


def player(avg=30.0):
    return {"stats": [{"seasonId": 2027, "scoringPeriodId": 0, "statSourceId": 1, "statSplitTypeId": 0,
                       "appliedAverage": avg, "stats": {"42": 10}}]}


class ConnectedLevers(unittest.TestCase):
    def test_g2_protected_n_moves_guard_not_the_fa_rank(self):
        from fbb import streaming as s
        add = s.Player(100, 'synthetic add', [0], 10)
        drop = s.Player(2, 'synthetic drop', [0], 20)
        core = s.Player(3, 'synthetic core', [0], 30)
        ps = {p.pid: p for p in [add, drop, core]}
        claim = s.Claim(100, 2, 0, 10)
        self.assertEqual(s.auto_blockers(claim, ps, {'auto_protect_top_n': 1}, our_players=[drop, core]), [])
        self.assertTrue(s.auto_blockers(claim, ps, {'auto_protect_top_n': 2}, our_players=[drop, core]))

    def test_g2_owned_ceiling_moves_guard(self):
        from fbb import streaming as s
        add = s.Player(100, 'synthetic add', [0], 10)
        drop = s.Player(2, 'synthetic drop', [0], 20, owned=60)
        ps = {p.pid: p for p in [add, drop]}
        claim = s.Claim(100, 2, 0, 10)
        self.assertTrue(s.auto_blockers(claim, ps, {'auto_protect_top_n': 0, 'auto_drop_max_owned': 40}, our_players=[drop]))
        self.assertEqual(s.auto_blockers(claim, ps, {'auto_protect_top_n': 0, 'auto_drop_max_owned': 100}, our_players=[drop]), [])

    def test_g2_defaults_and_bounds(self):
        from fbb import levers, streaming as s
        import json
        import pathlib
        import tempfile
        defaults = levers.load(None)
        for key in ('auto_protect_top_n', 'auto_drop_max_owned'):
            self.assertEqual(defaults[key], s.DEFAULT_LEVERS[key])
            self.assertEqual(levers.LEVERS[key].kind, 'safety')
            with tempfile.TemporaryDirectory() as tmp:
                p = pathlib.Path(tmp) / 'levers.json'
                hi = levers.LEVERS[key].hi
                assert hi is not None
                for invalid in (hi + 1, -1, float('nan'), float('inf')):
                    p.write_text(json.dumps({key: invalid}))
                    with self.assertRaises(levers.LeverError):
                        levers.load(p)
                if key == 'auto_protect_top_n':
                    p.write_text(json.dumps({key: 1.5}))
                    with self.assertRaises(levers.LeverError):
                        levers.load(p)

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
