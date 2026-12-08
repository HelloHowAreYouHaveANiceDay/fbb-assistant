"""No network: every ESPN read and write is mocked; SQLite is in memory."""
import argparse
import contextlib
import io
import datetime as dt
import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fbb import claims as c, streaming as s


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2027, 1, 5, 9, tzinfo=c.ET)


class FilingSafety(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        output_guard = contextlib.redirect_stdout(self.output)
        output_guard.__enter__()
        self.addCleanup(output_guard.__exit__, None, None, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.con = sqlite3.connect(':memory:')
        self.con.execute(c.SCHEMA)
        self.plan = {'process': '2027-01-05T12:00:00-05:00', 'period': 80,
                     'claims': [{'add': 1, 'drop': 2, 'bid': 0, 'gain': 10, 'alternates': []},
                                {'add': 3, 'drop': 4, 'bid': 0, 'gain': 9, 'alternates': []}],
                     'ir_moves': [], 'dropped': []}
        self.con.execute('INSERT INTO claim_plan(id,process_date,plan) VALUES (1,?,?)',
                         (self.plan['process'], json.dumps(self.plan)))
        self.con.commit()
        self.fresh = {'team_id': 1, 'period': 80, 'adds_used': 0, 'faab_left': 40, 'ir': [], 'active': [s.Player(2,'drop',[0],10), s.Player(4,'drop2',[0],10)],
                      'pool': [s.Player(1,'add',[0],20), s.Player(3,'add2',[0],20)],
                      'slots': {2:12,4:12}, 'lv': {'auto_claims':'on','max_drops_per_day':2}}
        self.patches = [patch.object(c.dt,'datetime',Clock), patch.object(c.db,'DB_PATH',pathlib.Path(self.tmp.name)/'fbb.db'),
                        patch.object(c,'build_inputs',return_value=self.fresh),
                        patch.object(c,'live_pending',return_value=[]), patch.object(c.espn,'submit_claim',return_value=(200,'{}'))]
        self.mocks = [p.start() for p in self.patches]
        self.pending, self.submit = self.mocks[3:]

    def tearDown(self):
        for p in reversed(self.patches): p.stop()
        self.con.close(); self.tmp.cleanup()

    def pending_row(self, pid='claim1', add=1, drop=2):
        return {'id':pid,'teamId':1,'bidAmount':0,'type':'WAIVER','status':'PENDING','executionType':'EXECUTE',
                'items':[{'type':'ADD','playerId':add},{'type':'DROP','playerId':drop}]}

    def test_200_without_pending_is_not_verified(self):
        r = c.file_claims(self.con,1,{1},1)
        self.assertFalse(r[0]['verified'])

    def test_exact_pending_id_is_verified_and_journaled(self):
        self.pending.side_effect = [[],[self.pending_row()]]
        r = c.file_claims(self.con,1,{1},1)
        self.assertTrue(r[0]['verified'])
        self.assertEqual(c.recorded_results(self.con,1)[0]['pending_id'],'claim1')

    def test_wrong_pending_add_is_not_verified(self):
        self.pending.side_effect = [[],[self.pending_row(add=9)]]
        self.assertFalse(c.file_claims(self.con,1,{1},1)[0]['verified'])

    def test_transport_exception_preserves_intent_and_blocks_retry(self):
        self.submit.side_effect = RuntimeError('timeout')
        self.assertFalse(c.file_claims(self.con,1,{1},1)[0]['verified'])
        with self.assertRaisesRegex(RuntimeError,'already attempted'): c.file_claims(self.con,1,{1},1)
        self.assertEqual(self.submit.call_count,1)

    def test_non200_stops_before_other_line(self):
        self.submit.return_value = (409,'locked')
        r = c.file_claims(self.con,1,None,1)
        self.assertEqual(len(r),1); self.assertEqual(self.submit.call_count,1)

    def test_unrelated_pending_claims_block_topup(self):
        self.pending.return_value = [self.pending_row('manual')]
        with self.assertRaisesRegex(RuntimeError,'unrecognized'): c.file_claims(self.con,1,{2},1)
        self.submit.assert_not_called()

    def test_topup_keeps_own_pending_and_previous_results(self):
        prior = [{'claim':1,'verified':True,'pending_id':'claim1','status':200}]
        self.con.execute('UPDATE claim_plan SET submit_result=?',(json.dumps(prior),)); self.con.commit()
        self.pending.side_effect = [[self.pending_row()], [self.pending_row(),self.pending_row('claim2',3,4)]]
        r = c.file_claims(self.con,1,{2},1)
        self.assertTrue(r[0]['verified']); self.assertEqual(len(c.recorded_results(self.con,1)),2)

    def test_pause_blocks_manual_too(self):
        (pathlib.Path(self.tmp.name)/'PAUSE').touch()
        with self.assertRaisesRegex(RuntimeError,'PAUSE'): c.file_claims(self.con,1,{1},1)
        self.submit.assert_not_called()

    def test_ir_lock_blocks_file(self):
        self.fresh['ir'] = [s.Player(7,'healthy IR',[0],20)]
        with self.assertRaisesRegex(RuntimeError,'IR roster lock'): c.file_claims(self.con,1,{1},1)

    def test_changed_period_blocks(self):
        self.fresh['period'] = 81
        with self.assertRaisesRegex(RuntimeError,'scoring period'): c.file_claims(self.con,1,{1},1)

    def test_changed_budget_blocks(self):
        self.fresh['faab_left'] = -1
        with self.assertRaisesRegex(RuntimeError,'budget'): c.file_claims(self.con,1,{1},1)
        self.submit.assert_not_called()

    def test_exhausted_matchup_adds_block(self):
        self.fresh['adds_used'] = 7
        with self.assertRaisesRegex(RuntimeError,'acquisition'): c.file_claims(self.con,1,{1},1)
        self.submit.assert_not_called()

    def test_prior_unknown_outcome_blocks_new_auto_plan(self):
        self.con.execute('INSERT INTO claim_plan(id,process_date,submit_result) VALUES (2,?,?)',
                         (self.plan['process'], json.dumps([{'claim':1,'status':None}]))); self.con.commit()
        with self.assertRaisesRegex(RuntimeError,'unresolved'): c.file_claims(self.con,1,{1},1,auto=True)
        self.submit.assert_not_called()

    def test_empty_and_bad_selections_block(self):
        for only in (set(),{99}):
            with self.assertRaisesRegex(RuntimeError,'selection'): c.file_claims(self.con,1,only,1)

    def test_daily_limit_across_plans(self):
        old = [{'claim':1,'verified':True},{'claim':2,'verified':True}]
        self.con.execute('INSERT INTO claim_plan(id,process_date,submit_result) VALUES (2,?,?)',
                         (self.plan['process'],json.dumps(old))); self.con.commit()
        with self.assertRaisesRegex(RuntimeError,'daily'): c.file_claims(self.con,1,{1},1,auto=True)

    def test_fresh_guard_blocks_injured_drop(self):
        self.fresh['active'][0].injury = 'OUT'
        with self.assertRaisesRegex(RuntimeError,'guard'): c.file_claims(self.con,1,{1},1,auto=True)

    def test_fresh_g2_protected_rank_blocks_file(self):
        self.fresh['lv']['auto_protect_top_n'] = 2
        with self.assertRaisesRegex(RuntimeError, 'guard'):
            c.file_claims(self.con, 1, {1}, 1, auto=True)
        self.submit.assert_not_called()

    def test_auto_allows_healthy_noncore_ros_downgrade_with_exact_mock_readback(self):
        self.fresh['lv']['auto_protect_top_n'] = 0
        self.fresh['active'][0].ros = 25
        self.fresh['active'][0].espn_ros = 28
        self.fresh['pool'][0].espn_ros = 20
        self.pending.side_effect = [[], [self.pending_row()]]
        result = c.file_claims(self.con, 1, {1}, 1, auto=True)
        self.assertTrue(result[0]['verified'])
        self.assertEqual(self.submit.call_count, 1)

    def test_no_forced_ir_drops(self):
        self.plan['ir_moves'] = [{'kind':'drop','pid':2}]
        self.con.execute('UPDATE claim_plan SET plan=?',(json.dumps(self.plan),)); self.con.commit()
        with self.assertRaisesRegex(RuntimeError,'unexecuted IR'): c.file_claims(self.con,1,{1},1)

    def test_games_started_blocks(self):
        self.fresh['first_tip'] = Clock(2027,1,5,8,tzinfo=c.ET)
        with self.assertRaisesRegex(RuntimeError,'already started'): c.file_claims(self.con,1,{1},1)

    def test_cancel_only_plan_ids(self):
        self.con.execute('UPDATE claim_plan SET submit_result=?',(json.dumps([{'pending_id':'ours'}]),)); self.con.commit()
        self.pending.side_effect = [[self.pending_row('ours'),self.pending_row('manual')],[self.pending_row('manual')]]
        with patch.object(c.db,'connect',return_value=self.con), patch.object(c.espn,'league',return_value={'teams':[{'id':1,'owners':['swid']}],'scoringPeriodId':80}), patch.object(c.espn,'my_swid',return_value='swid'), patch.object(c.espn,'cancel_claim',return_value=(200,'')) as cancel:
            self.assertEqual(c.cmd_cancel(argparse.Namespace(plan_id=1)),0)
            self.assertEqual(cancel.call_count,1)
            self.assertEqual(cancel.call_args.args[-1]['id'],'ours')


class GuardMissingData(unittest.TestCase):
    def test_unknown_add_even_with_open_spot_is_held(self):
        self.assertTrue(s.auto_blockers(s.Claim(99,None,0,10),{}))

    def test_nan_ownership_is_held(self):
        ps = {1:s.Player(1,'a',[0],20),2:s.Player(2,'d',[0],10,owned=float('nan'))}
        self.assertTrue(s.auto_blockers(s.Claim(1,2,0,10),ps))


class PendingResolution(unittest.TestCase):
    def test_original_pending_is_resolved_by_related_process_or_cancel(self):
        original = {'id':'original','type':'WAIVER','teamId':1,'status':'PENDING','executionType':'EXECUTE'}
        for execution in ('CANCEL','PROCESS'):
            resolution = {**original,'id':'resolved','executionType':execution,'relatedTransactionId':'original'}
            with patch.object(c.espn,'league',return_value={'transactions':[original,resolution],'pendingTransactions':[]}):
                self.assertEqual(c.live_pending(1,5),[])

    def test_pending_view_detects_old_manual_claim(self):
        row = {'id':'manual','teamId':1,'type':'WAIVER'}
        with patch.object(c.espn,'league',side_effect=lambda *args,**kw: {'pendingTransactions':[row]} if args[2]==['mPendingTransactions'] else {'transactions':[]}):
            self.assertEqual(c.live_pending(1,80)[0]['id'],'manual')
