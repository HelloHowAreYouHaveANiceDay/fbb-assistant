import unittest

from fbb import streaming as st
from fbb.lineup import Man, optimise

G, F, C = [0, 1, 5, 7], [2, 3, 7, 9], [4, 9]
SLOT_COUNTS = {'0': 1, '1': 1, '2': 1, '3': 1, '4': 1, '5': 1, '7': 1, '9': 1, '12': 4, '13': 2}


def P(pid, ros, values=None, elig=None, **kw):
    return st.Player(pid=pid, name=f"p{pid}", elig=elig or [0, 1, 2, 3, 4, 5, 7, 9], ros=ros, values=values or {}, **kw)


class LineupCurve(unittest.TestCase):
    def test_matches_optimiser(self):
        men = [(30, G), (25, G), (20, F), (18, C), (15, F), (12, G), (10, C), (9, F), (8, G), (5, C)]
        curve = st.lineup_curve(men)
        mm = [Man(pid=i, name=str(i), slot=12, eligible=e, locked=False, value=v) for i, (v, e) in enumerate(men)]
        tgt = optimise(mm, SLOT_COUNTS)
        best = sum(m.value for m in mm if tgt[m.pid] not in (12, 13))
        self.assertAlmostEqual(curve[-1], best)
        self.assertAlmostEqual(curve[1], 30)
        self.assertEqual(curve, sorted(curve))

    def test_slot_limits(self):
        # three centres: only C and PF/C can hold them
        self.assertAlmostEqual(st.lineup_curve([(10, [4]), (10, [4]), (10, [4, 9])])[-1], 20)

    def test_best_k(self):
        men = [(1, 30, G), (2, 20, C), (3, 10, F)]
        v, a = st.best_k_lineup(men, 2)
        self.assertEqual(v, 50)
        self.assertEqual(set(a), {1, 2})
        self.assertIn(a[2], (4, 9))


class Cap(unittest.TestCase):
    def test_matchup_cap(self):
        self.assertEqual(st.matchup_cap(7), 32)
        self.assertEqual(st.matchup_cap(6), 27)
        self.assertEqual(st.matchup_cap(5), 22)
        self.assertEqual(st.matchup_cap(8), 36)

    def test_crossing_day_counts_in_full(self):
        # 30 used; today 3 weak starts, tomorrow 8 strong ones. Best: sit today (stay below 32), cross tomorrow.
        today = st.lineup_curve([(5, G)] * 3)
        tomorrow = st.lineup_curve([(30, [s]) for s in st.START_SLOTS])
        v, ks = st.plan_cap([today, tomorrow], 30, 32)
        self.assertEqual(ks[0], 1)                 # one start keeps him at 31 < 32: tomorrow still counts
        self.assertAlmostEqual(v, 5 + 240)
        self.assertEqual(st.todays_starts([today, tomorrow], 30, 32), 1)

    def test_no_cap_pressure_starts_everyone(self):
        c = st.lineup_curve([(10, [s]) for s in st.START_SLOTS])
        v, ks = st.plan_cap([c, c], 0, 32)
        self.assertEqual(ks, [8, 8])
        self.assertAlmostEqual(v, 160)

    def test_at_cap_nothing_counts(self):
        c = st.lineup_curve([(10, G)])
        self.assertEqual(st.plan_cap([c], 32, 32)[0], 0)


class IR(unittest.TestCase):
    def test_out_player_goes_to_free_ir(self):
        a = [P(i, 20 - i) for i in range(12)]
        a[3].injury = "OUT"
        mv = st.ir_moves(a, [], {})
        self.assertEqual([(m.kind, m.pid) for m in mv], [("to_ir", 3)])

    def test_healthy_ir_returns_with_drop_when_full(self):
        a = [P(i, 20 - i) for i in range(12)]
        ir = [P(99, 25)]                           # healthy again -> lock until he comes off IR
        self.assertTrue(st.ir_locked(ir))
        mv = st.ir_moves(a, ir, {"protect_top_n": 9})
        kinds = [(m.kind, m.pid) for m in mv]
        self.assertIn(("from_ir", 99), kinds)
        self.assertIn(("drop", 11), kinds)         # weakest non-core
        act, irl, dropped = st.apply_ir_moves(a, ir, mv)
        self.assertEqual(len(act), 12)
        self.assertEqual(dropped, [11])
        self.assertFalse(st.ir_locked(irl))

    def test_swap_with_out_active(self):
        a = [P(i, 20 - i) for i in range(12)]
        a[5].injury = "OUT"
        mv = st.ir_moves(a, [P(99, 25)], {})
        self.assertEqual([(m.kind, m.pid) for m in mv][:2], [("to_ir", 5), ("from_ir", 99)])

    def test_locked_ir_blocks_claims(self):
        a = [P(i, 20 - i) for i in range(12)]
        pool = [P(50, 10, {"d1": 40.0})]
        self.assertEqual(st.recommend_claims(a, [P(99, 25)], pool, ["d1"], [], 0, None, 7), [])
        rec = st.recommend(a, [P(99, 25)], pool, ["d1"], [], 0, None, 0)
        self.assertTrue(rec["ir_moves"])


class Claims(unittest.TestCase):
    def roster(self):
        # 12 men; nobody plays on d1, so an FA with a d1 game fills an empty slot
        return [P(i, 30 - i, {"d2": 30 - i}) for i in range(12)]

    def test_adds_streamer_drops_weakest(self):
        pool = [P(50, 12, {"d1": 25.0}), P(51, 12, {"d1": 10.0})]
        cl = st.recommend_claims(self.roster(), [], pool, ["d1", "d2"], [], 0, None, 7, {"protect_top_n": 9, "min_gain": 4})
        self.assertEqual(cl[0].add, 50)
        self.assertEqual(cl[0].drop, 11)
        self.assertEqual(cl[0].bid, 0)

    def test_core_never_dropped(self):
        r = [P(i, 30, {"d2": 30}) for i in range(12)]
        pool = [P(50, 5, {"d1": 40.0})]
        self.assertEqual(st.recommend_claims(r, [], pool, ["d1", "d2"], [], 0, None, 7, {"protect_top_n": 12}), [])

    def test_asset_cost_blocks_churning_a_good_player(self):
        r = self.roster()
        r[11] = P(11, 28, {"d2": 0}, games14=7)     # good asset, just no game in the window
        pool = [P(50, 10, {"d1": 25.0})]
        # gain 25 - (28 - 10) * 7 * 0.5 < 0
        self.assertEqual([c for c in st.recommend_claims(r, [], pool, ["d1"], [], 0, None, 7, {"protect_top_n": 11})
                          if c.drop == 11], [])

    def test_matchup_limit_and_open_spot(self):
        r = self.roster()[:11]
        pool = [P(50 + i, 12, {"d1": 25.0 - i}) for i in range(5)]
        cl = st.recommend_claims(r, [], pool, ["d1"], [], 0, None, 1, {"protect_top_n": 9})
        self.assertEqual(len(cl), 1)
        self.assertIsNone(cl[0].drop)
        self.assertEqual(st.recommend_claims(r, [], pool, ["d1"], [], 0, None, 0), [])

    def test_cap_aware_values_nothing_after_cap(self):
        pool = [P(50, 12, {"d1": 25.0})]
        cl = st.recommend_claims(self.roster(), [], pool, ["d1"], ["d1"], 32, 32, 7, {"cap_planning": True})
        self.assertEqual(cl, [])

    def test_backups_share_the_drop(self):
        pool = [P(50, 12, {"d1": 25.0}), P(51, 12, {"d1": 20.0})]
        cl = st.recommend_claims(self.roster(), [], pool, ["d1", "d2"], [], 0, None, 7, {"protect_top_n": 9})
        self.assertEqual(cl[0].alternates[0][0], 51)


class Levers(unittest.TestCase):
    def roster(self):
        return [P(i, 30 - i, {"d2": 30 - i}) for i in range(12)]

    def test_defaults_merge(self):
        lv = st.levers_of({"min_gain": 1})
        self.assertEqual(lv["min_gain"], 1)
        self.assertEqual(lv["protect_top_n"], st.DEFAULT_LEVERS["protect_top_n"])

    def test_churn_cost_and_reserve(self):
        pool = [P(50, 12, {"d1": 25.0})]
        args = (self.roster(), [], pool, ["d1", "d2"], [], 0, None)
        self.assertTrue(st.recommend_claims(*args, 7, {"churn_cost": 10}))
        self.assertEqual(st.recommend_claims(*args, 7, {"churn_cost": 30}), [])
        self.assertEqual(st.recommend_claims(*args, 2, {"reserve_adds": 2}), [])
        self.assertEqual(len(st.recommend_claims(*args, 7, {"max_adds_per_window": 1})), 1)

    def test_cap_safety(self):
        pool = [P(50, 12, {"d1": 25.0})]
        args = (self.roster(), [], pool, ["d1"], ["d1"], 30, 32, 7)
        self.assertTrue(st.recommend_claims(*args, {"cap_planning": True}))
        self.assertEqual(st.recommend_claims(*args, {"cap_planning": True, "cap_safety_games": 2}), [])

    def test_availability_and_cooldown(self):
        self.assertEqual(st.availability("OUT"), 0.0)
        self.assertEqual(st.availability("Questionable"), 0.75)
        self.assertEqual(st.availability(None, {"p_play_healthy": 0.9}), 0.9)
        self.assertFalse(st.claimable(1, {1: 0}, 47 * 3600 * 1000))
        self.assertTrue(st.claimable(1, {1: 0}, 48 * 3600 * 1000))
        self.assertTrue(st.claimable(2, {1: 0}, 0))

    def test_bid(self):
        self.assertEqual(st.bid_for(50, 40), 0)
        self.assertEqual(st.bid_for(50, 40, {"min_bid": 1}), 1)


if __name__ == "__main__":
    unittest.main()
