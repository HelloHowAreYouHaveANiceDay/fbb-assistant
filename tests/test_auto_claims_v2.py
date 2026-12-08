"""Synthetic fixtures only; pure guards and mocked recommendation I/O."""
import unittest
from fbb import streaming as s


class GuardV2(unittest.TestCase):
    def setUp(self):
        self.add = s.Player(100, 'synthetic add', [0], 15, espn_ros=14)
        self.drop = s.Player(2, 'synthetic drop', [0], 20, espn_ros=22, owned=5)
        self.core = s.Player(3, 'synthetic core', [0], 30)
        self.by = {p.pid: p for p in [self.add, self.drop, self.core]}
        self.ours = [self.drop, self.core]
        self.claim = s.Claim(100, 2, 0, 10)
        self.lv = {'auto_protect_top_n': 1, 'auto_drop_max_owned': 40}

    def guard(self):
        return s.auto_blockers(self.claim, self.by, self.lv, our_players=self.ours)

    def test_ros_downgrade_alone_is_not_a_hold(self):
        self.assertEqual(self.guard(), [])

    def test_top_n_uses_our_roster_and_max_asset_not_pool(self):
        self.drop.espn_ros = 40
        self.by[999] = s.Player(999, 'synthetic FA star', [0], 100)
        self.assertTrue(any('protected top' in w for w in self.guard()))

    def test_missing_our_roster_fails_closed(self):
        self.assertTrue(s.auto_blockers(self.claim, self.by, self.lv))

    def test_unknown_drop_cannot_masquerade_as_pool_player(self):
        self.ours = [self.core]
        self.assertTrue(self.guard())

    def test_only_fully_healthy_drops_pass(self):
        for status in ('OUT', 'DAY_TO_DAY', 'Probable', 'QUESTIONABLE', 'unknown'):
            self.drop.injury = status
            self.assertTrue(self.guard(), status)
        for status in (None, '', 'ACTIVE', 'NORMAL'):
            self.drop.injury = status
            self.assertEqual(self.guard(), [], status)

    def test_missing_any_our_asset_fails_closed_for_rank(self):
        self.core.ros = float('nan')
        self.assertTrue(self.guard())

    def test_ownership_boundary_and_missing_inputs(self):
        self.drop.owned = 40
        self.assertEqual(self.guard(), [])
        self.drop.owned = 40.01
        self.assertTrue(self.guard())
        self.drop.owned = float('nan')
        self.assertTrue(self.guard())

    def test_open_spot_still_needs_valid_add(self):
        self.claim.drop = None
        self.assertEqual(self.guard(), [])
        self.add.ros = float('nan')
        self.assertTrue(self.guard())
