"""Offline, synthetic replay fixtures. Never open the household store or ESPN."""
import datetime as dt
import importlib.util
import pathlib
import sys
import unittest
from collections import defaultdict
from types import SimpleNamespace

HERE = pathlib.Path(__file__).resolve().parents[1] / 'research' / 'streaming'
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location('g2_eval_test', HERE / 'auto_v2_evaluate.py')
assert spec and spec.loader
v2 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v2)


class HistoricalGuardV2(unittest.TestCase):
    def test_future_schedule_does_not_count_as_observed_outcome(self):
        C = SimpleNamespace(S=SimpleNamespace(fp={(1, '2027-01-01'): 10}, game_days=['2027-02-01']))
        self.assertTrue(v2.observed_future(C, 1, '2027-01-01', 14)['censored'])

    def test_top9_diagnostic_is_not_ppg_regret_and_forced_drops_are_separate(self):
        day = '2027-01-01'
        stamp = v2.sim.noon_ms(day)
        C = SimpleNamespace(S=SimpleNamespace(fp={(2, day): 10, (100, day): 20, (9, '2027-02-10'): 1},
                                             game_days=['2027-02-10'], daily={40: {}}, sp=lambda d: 1),
                            R=SimpleNamespace(adds=lambda: [(stamp + 1, 2, 2, {})], at=lambda t: {}))
        row = {'date': day, 'drop': 2, 'add': 100, 'status': 'EXECUTED', 'roster': list(range(10)), 'blockers': ['synthetic hold']}
        forced = {**row, 'status': 'FORCED_IR_DROP', 'add': None}
        d = v2.diag(C, {'log': [row, forced]})
        self.assertEqual(d['regret_claim_drops'], 0)
        self.assertEqual(d['top9_regret'], 2)
        self.assertEqual(d['forced_ir_drops'], 1)
        self.assertEqual(d['false_holds_g2'], 1)
        self.assertEqual(d['good_swaps'], 1)

    def context(self):
        day = '2027-01-05'
        ids = list(range(1, 13))
        S = SimpleNamespace(names={i: f'synthetic {i}' for i in ids + [100]},
                            elig={i: [0] for i in ids + [100]}, team_games={},
                            fp={(100, day): 30}, date=lambda sp: day, first_tip={})
        P = {i: (20, 0, 7, {day: 0}) for i in ids}
        P[100] = (15, 0, 7, {day: 30})
        return SimpleNamespace(S=S, P={day: P}, R=SimpleNamespace(at=lambda ts: {}),
                               draft=ids, sps=[1], sp_mp={1: 1}, mdays={1: [1]}, caps={1: 32},
                               prev_players=set(ids), status=lambda *args: None,
                               n_played=lambda *args: 10, proxy_owned=lambda day: set(),
                               real_drops=defaultdict(list), real_adds={})

    def test_g2_policy_is_connected_to_replay_and_drops_only_outside_core(self):
        params = {'protect_top_n': 0, 'ros_weight': 0, 'auto_protect_top_n': 0}
        run = v2.sim.run(self.context(), 'G2', params)
        self.assertEqual(run['season_adds'], 1)
        self.assertEqual(run['log'][0]['status'], 'EXECUTED')
        held = v2.sim.run(self.context(), 'G2', {**params, 'auto_protect_top_n': 12})
        self.assertEqual(held['season_adds'], 0)
        self.assertEqual(held['log'][0]['status'], 'HELD')
        self.assertTrue(any('protected top' in reason for reason in held['log'][0]['reasons']))

    def test_legacy_g_still_blocks_ros_downgrade_but_g2_does_not(self):
        params = {'protect_top_n': 0, 'ros_weight': 0, 'auto_protect_top_n': 0, 'auto_drop_max_owned': 40}
        self.assertEqual(v2.sim.run(self.context(), 'G', params)['season_adds'], 0)
        self.assertEqual(v2.sim.run(self.context(), 'G2', params)['season_adds'], 1)
