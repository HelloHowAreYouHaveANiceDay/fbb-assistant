"""Synthetic recommendation plans, in-memory DB, all ESPN boundaries mocked."""
import argparse
import contextlib
import copy
import datetime as dt
import io
import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fbb import claims as c, levers, streaming as s


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2027, 1, 5, 9, tzinfo=c.ET)


class ShadowRecommendations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.con = sqlite3.connect(':memory:')
        self.lv = {**levers.load(None), 'auto_protect_top_n': 1, 'auto_drop_max_owned': 40}
        self.ours = [s.Player(2, 'synthetic bench', [0], 20), s.Player(3, 'synthetic core', [0], 30)]
        self.pool = [s.Player(100, 'synthetic add', [0], 15), s.Player(101, 'synthetic backup', [0], 14)]
        self.x = {'lv': self.lv, 'active': self.ours, 'ir': [], 'pool': self.pool,
                  'window': ['2027-01-05'], 'm_dates': ['2027-01-05'], 'gp': 0, 'cap': 32,
                  'adds_used': 0, 'faab_left': 40, 'proc': Clock(2027, 1, 5, 12, tzinfo=c.ET),
                  'period': 80, 'matchup': 12, 'slots': {2: 12, 3: 12}, 'team_id': 1}
        self.rec = {'claims': [s.Claim(100, 2, 0, 10, [(101, 8)])], 'ir_moves': [], 'dropped': []}
        self.output = io.StringIO()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(self.con.close)
        self.addCleanup(self.tmp.cleanup)
        self.stack.enter_context(contextlib.redirect_stdout(self.output))
        for obj, name, value in [(c, 'build_inputs', self.x), (c.db, 'connect', self.con),
                                 (c.streaming, 'recommend', self.rec), (c, 'live_pending', [])]:
            self.stack.enter_context(patch.object(obj, name, return_value=value))
        self.stack.enter_context(patch.object(c.dt, 'datetime', Clock))
        self.stack.enter_context(patch.object(c.db, 'DB_PATH', pathlib.Path(self.tmp.name) / 'fbb.db'))
        self.submit = self.stack.enter_context(patch.object(c.espn, 'submit_claim', side_effect=AssertionError('ESPN write forbidden')))
        self.cancel = self.stack.enter_context(patch.object(c.espn, 'cancel_claim', side_effect=AssertionError('ESPN write forbidden')))
        self.lineup = self.stack.enter_context(patch.object(c.espn, 'set_lineup', side_effect=AssertionError('ESPN write forbidden')))
        self.file = self.stack.enter_context(patch.object(c, 'file_claims', side_effect=AssertionError('filing forbidden in shadow')))

    def run_plan(self):
        self.assertEqual(c.cmd_recommend(argparse.Namespace(quiet=False)), 0)
        for mock in (self.submit, self.cancel, self.lineup, self.file):
            mock.assert_not_called()
        return json.loads(self.con.execute('SELECT plan FROM claim_plan ORDER BY id DESC LIMIT 1').fetchone()[0])

    def test_tag_and_stored_decision_agree_without_mutating_human_backups(self):
        original = copy.deepcopy(self.rec)
        plan = self.run_plan()
        self.assertIn('[auto would FILE]', self.output.getvalue())
        self.assertEqual(plan['auto_shadow'][0]['decision'], 'FILE')
        self.assertEqual(plan['auto_shadow'][0]['guard'], 'G2')
        self.assertEqual(self.rec, original)
        self.assertEqual(plan['claims'][0]['alternates'], [[101, 8]])

    def test_injured_drop_prints_and_logs_reason(self):
        self.ours[0].injury = 'DAY_TO_DAY'
        row = self.run_plan()['auto_shadow'][0]
        self.assertEqual(row['decision'], 'HOLD')
        self.assertIn('DAY_TO_DAY', ' '.join(row['reasons']))
        self.assertIn('[auto would HOLD:', self.output.getvalue())

    def test_off_still_shadows(self):
        self.lv['auto_claims'] = 'off'
        self.assertEqual(self.run_plan()['auto_shadow'][0]['decision'], 'FILE')

    def test_pending_claim_blocks_shadow(self):
        with patch.object(c, 'live_pending', return_value=[{'id': 'synthetic pending'}]):
            self.assertEqual(self.run_plan()['auto_shadow'][0]['decision'], 'HOLD')
        self.assertIn('pending', self.output.getvalue())

    def test_unavailable_pending_read_is_not_a_file_prediction(self):
        with patch.object(c, 'live_pending', side_effect=RuntimeError('synthetic offline')):
            self.assertEqual(self.run_plan()['auto_shadow'][0]['decision'], 'HOLD')

    def test_pause_and_ir_dependency_are_held(self):
        (pathlib.Path(self.tmp.name) / 'PAUSE').touch()
        self.rec['ir_moves'] = [s.Move('to_ir', 3)]
        row = self.run_plan()['auto_shadow'][0]
        self.assertTrue(any('PAUSE' in r for r in row['reasons']))
        self.assertTrue(any('IR' in r for r in row['reasons']))

    def test_attempted_daily_ceiling_includes_previous_plans(self):
        self.con.execute(c.SCHEMA)
        self.con.execute('INSERT INTO claim_plan(process_date,submit_result) VALUES (?,?)',
                         (self.x['proc'].isoformat(), json.dumps([{'claim': 1, 'verified': True}, {'claim': 2, 'verified': True}])))
        self.con.commit()
        row = self.run_plan()['auto_shadow'][0]
        self.assertEqual(row['decision'], 'HOLD')
        self.assertIn('ceiling', ' '.join(row['reasons']))

    def test_guard_failed_backups_are_logged_not_removed_from_human_plan(self):
        self.pool[1].ros = float('nan')
        row = self.run_plan()['auto_shadow'][0]
        self.assertEqual(row['decision'], 'FILE')
        self.assertEqual(row['eligible_alternates'], [])
        self.assertEqual(self.rec['claims'][0].alternates, [(101, 8)])
