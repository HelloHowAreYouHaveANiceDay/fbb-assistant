"""Store the CURRENT season's matchups/schedule (view mMatchup+mMatchupScore) as raw_snapshot kind
'live_matchups' (fbb.history's hist_* kinds are end-of-season, stored once). READ only.

    python3 research/streaming/pull_live.py --season 2027
"""
import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fbb import db, espn  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--season", type=int, default=2027)
a = ap.parse_args()
d = espn.league(a.season, 211696, ["mMatchup", "mMatchupScore", "mSettings"])
sid = db.snapshot(db.connect(), "live_matchups", d, a.season, 211696, d.get("scoringPeriodId"))
print(sid, d.get("scoringPeriodId"), len(d.get("schedule", [])))
