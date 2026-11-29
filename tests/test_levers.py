import json
import pathlib
import tempfile
import unittest

from fbb import levers


class LeverTests(unittest.TestCase):
    def _cfg(self, d):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(d, f)
        f.close()
        return pathlib.Path(f.name)

    def test_defaults_are_within_their_own_bounds(self):
        for k, lv in levers.LEVERS.items():
            levers._check(k, lv.default)

    def test_config_overrides_default_and_is_reported(self):
        p = self._cfg({"ros_weight": 2.5})
        self.assertEqual(levers.load(p)["ros_weight"], 2.5)
        self.assertEqual(levers.sources(p)["ros_weight"], "config")
        self.assertEqual(levers.sources(p)["min_gain"], "default")

    def test_unknown_lever_is_an_error_not_a_noop(self):
        with self.assertRaises(levers.LeverError):
            levers.load(self._cfg({"ros_wieght": 2.0}))

    def test_out_of_bounds_and_bad_choice_rejected(self):
        with self.assertRaises(levers.LeverError):
            levers.load(self._cfg({"ros_weight": 9}))
        with self.assertRaises(levers.LeverError):
            levers.load(self._cfg({"auto_claims": "yolo"}))

    def test_hash_changes_with_any_lever(self):
        a = levers.load(None)
        b = dict(a, churn_cost=0.01)
        self.assertNotEqual(levers.snapshot_hash(a), levers.snapshot_hash(b))

    def test_committed_config_loads(self):
        levers.load()  # config/levers.json must always be valid


if __name__ == "__main__":
    unittest.main()
