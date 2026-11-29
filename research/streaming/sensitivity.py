"""One-lever-at-a-time sensitivity around the chosen SC policy (POST-HOC: run after the pre-registered test).

    python3 research/streaming/sensitivity.py     # -> research/streaming/out/sensitivity.json

Reports total points vs B per season for each variant. Nothing here was used to choose the policy.
"""
from __future__ import annotations

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sim  # noqa: E402
from evaluate import LAST_MATCHUP, boot, totals  # noqa: E402

VARIANTS = {
    "chosen": {},
    "ros_weight=0": {"ros_weight": 0.0}, "ros_weight=1": {"ros_weight": 1.0},
    "churn_cost=5": {"churn_cost": 5.0}, "churn_cost=10": {"churn_cost": 10.0},
    "reserve_adds=2": {"reserve_adds": 2},
    "max_adds_per_window=1": {"max_adds_per_window": 1}, "max_adds_per_window=2": {"max_adds_per_window": 2},
    "candidate_n=10": {"candidate_n": 10},
    "cap_safety_games=1": {"cap_safety_games": 1}, "cap_safety_games=3": {"cap_safety_games": 3},
    "readd_cooldown_days=7": {"readd_cooldown_days": 7},
}


def main():
    res = json.loads((HERE / "out" / "results.json").read_text())
    chosen = res["chosen"]["SC"]
    out = {}
    for y in (2025, 2026, 2027):
        C = sim.Ctx(y, last_matchup=LAST_MATCHUP.get(y))
        b = totals(sim.run(C, "B"))
        for name, v in VARIANTS.items():
            o = sim.run(C, "SC", {**chosen, **v})
            t = totals(o)
            diffs = [t[m] - b[m] for m in sorted(b)]
            out.setdefault(name, {})[y] = {"diff_per_matchup": round(sum(diffs) / len(diffs), 1), "ci95": boot(diffs),
                                           "adds": o["season_adds"]}
            print(y, name, out[name][y], flush=True)
    (HERE / "out" / "sensitivity.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
