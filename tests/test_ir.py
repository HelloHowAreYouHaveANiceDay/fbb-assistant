import unittest

from fbb.cli import plan_ir
from fbb.lineup import Man


def m(pid, slot, inj, value=10.0, locked=False):
    return Man(pid=pid, name=f"p{pid}", slot=slot, eligible=[0, 5, 12, 13], locked=locked, value=value,
               extra={"inj": inj, "inputs": {}})


class PlanIRTests(unittest.TestCase):
    def test_healthy_ir_swaps_with_out_active(self):
        moves, stuck = plan_ir([m(1, 13, "ACTIVE", 30), m(2, 12, "OUT"), m(3, 0, "ACTIVE")], 2)
        self.assertEqual(stuck, [])
        self.assertIn({"playerId": 1, "fromLineupSlotId": 13, "toLineupSlotId": 12}, moves)
        self.assertIn({"playerId": 2, "fromLineupSlotId": 12, "toLineupSlotId": 13}, moves)

    def test_healthy_ir_without_out_active_needs_drop(self):
        moves, stuck = plan_ir([m(1, 13, "ACTIVE", 30), m(3, 0, "ACTIVE")], 2)
        self.assertEqual(moves, [])
        self.assertEqual([s.pid for s in stuck], [1])

    def test_out_active_goes_to_free_ir_slot(self):
        moves, stuck = plan_ir([m(2, 12, "OUT"), m(4, 13, "OUT")], 2)
        self.assertEqual(moves, [{"playerId": 2, "fromLineupSlotId": 12, "toLineupSlotId": 13}])

    def test_no_free_ir_slot_no_move(self):
        moves, _ = plan_ir([m(2, 12, "OUT"), m(4, 13, "OUT"), m(5, 13, "OUT")], 2)
        self.assertEqual(moves, [])

    def test_locked_and_dtd_left_alone(self):
        moves, stuck = plan_ir([m(1, 13, "DAY_TO_DAY", locked=True), m(2, 12, "OUT", locked=True)], 2)
        self.assertEqual((moves, stuck), ([], []))


if __name__ == "__main__":
    unittest.main()
