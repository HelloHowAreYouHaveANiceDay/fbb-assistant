import importlib.util
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fbb import espn

HERE = pathlib.Path(__file__).resolve().parents[1] / 'research' / 'streaming'
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location('auto_sim_test_module', HERE / 'sim.py')
assert spec is not None and spec.loader is not None
sim = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sim)


class HistoricalAssets(unittest.TestCase):
    def test_idle_window_does_not_zero_ros(self):
        C = SimpleNamespace(P={'2026-01-01': {1: (40.0,0,7,{'2026-01-05':42.0})}},
            S=SimpleNamespace(elig={1:[0]}, team_games={7:{}},fp={},names={1:'star'}),
            status=lambda *args: 'Out',n_played=lambda *args: 20,prev_players={1},proxy_owned=lambda d:{1})
        for days in (['2026-01-01'],['2026-01-05']):
            p = sim.make_player(C,1,'2026-01-01',days,'2025-12-31')
            self.assertEqual(p.ros,40.0)
            self.assertEqual(p.injury,'OUT')

    def test_proxy_ownership_uses_only_prior_games(self):
        C = object.__new__(sim.Ctx)
        C.S = SimpleNamespace(fp={(1,'2026-01-01'):10,(2,'2026-01-01'):20,(3,'2026-01-01'):30,
                                 (1,'2026-01-02'):1000})
        self.assertEqual(C.proxy_owned('2026-01-02'),{3})
        self.assertEqual(C.proxy_owned('2026-01-03'),{1})


class TransportValidation(unittest.TestCase):
    def test_cancel_rejects_other_team_and_roster_write(self):
        with patch.object(espn,'_fetch') as post:
            for claim in ({'teamId':2,'type':'WAIVER'},{'teamId':1,'type':'ROSTER'}):
                with self.assertRaises(ValueError): espn.cancel_claim(2027,211696,1,80,claim)
            post.assert_not_called()

    def test_invalid_bid_or_same_add_drop_rejected(self):
        with patch.object(espn,'_fetch') as post:
            for add,drop,bid in ((1,1,0),(1,2,-1),(1,2,0.5)):
                with self.assertRaises(ValueError): espn.submit_claim(2027,211696,1,80,add,drop,12,bid)
            post.assert_not_called()
