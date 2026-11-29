"""Pull per-day league history for the streaming backtest (READS only) into raw_snapshot.

  python3 research/streaming/pull.py --season 2026 [--start 1] [--end N]

Per scoring period (one day) it stores:
  hist_transactions  view=mTransactions2 (raw; every transaction ESPN lists for that period)
  hist_daily_rosters view=mBoxscore, slimmed: for each fantasy team on that day the roster ESPN kept
                     (playerId, lineupSlotId, appliedStatTotal = league points that day, name, proTeamId,
                     eligibleSlots). This is ESPN's own point-in-time roster -> ground truth for validating
                     the draft + transactions reconstruction.
Idempotent: a (kind, season, period) already stored is skipped. Sequential, ~0.4 s between calls.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fbb import db, espn  # noqa: E402

LEAGUE = 211696


def slim_boxscore(b: dict) -> dict:
    teams = {}
    for m in b.get("schedule", []):
        for side in ("home", "away"):
            s = m.get(side) or {}
            r = s.get("rosterForCurrentScoringPeriod")
            if not r:
                continue
            teams[s["teamId"]] = {
                "matchupPeriodId": m.get("matchupPeriodId"), "side": side,
                "opp": (m.get("away" if side == "home" else "home") or {}).get("teamId"),
                "appliedStatTotal": r.get("appliedStatTotal"),
                "entries": [{"pid": e["playerId"], "slot": e["lineupSlotId"],
                             "pts": (e.get("playerPoolEntry") or {}).get("appliedStatTotal"),
                             "name": e["playerPoolEntry"]["player"].get("fullName"),
                             "pro": e["playerPoolEntry"]["player"].get("proTeamId"),
                             "elig": e["playerPoolEntry"]["player"].get("eligibleSlots")} for e in r["entries"]]}
    return {"scoringPeriodId": b.get("scoringPeriodId"), "teams": teams}


def last_period(con, season: int) -> int:
    row = con.execute("SELECT payload FROM raw_snapshot WHERE kind='hist_matchups' AND season=? ORDER BY id DESC",
                      (season,)).fetchone()
    if not row:
        return 0
    p = json.loads(row[0])
    return max(int(k) for m in p["schedule"] for side in ("home", "away") if m.get(side)
               for k in (m[side].get("pointsByScoringPeriod") or {}))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int)
    ap.add_argument("--kinds", default="hist_transactions,hist_daily_rosters")
    a = ap.parse_args(argv)
    con = db.connect()
    end = a.end or last_period(con, a.season)
    kinds = a.kinds.split(",")
    for sp in range(a.start, end + 1):
        for kind in kinds:
            if con.execute("SELECT 1 FROM raw_snapshot WHERE kind=? AND season=? AND scoring_period=?",
                           (kind, a.season, sp)).fetchone():
                continue
            view = "mTransactions2" if kind == "hist_transactions" else "mBoxscore"
            for attempt in range(3):
                try:
                    d = espn.league(a.season, LEAGUE, [view], scoringPeriodId=sp)
                    break
                except espn.NotLoggedIn:
                    raise
                except Exception as e:  # transient bro / network error
                    print(f"{a.season} {sp} {kind}: retry {attempt + 1}: {str(e)[:120]}", flush=True)
                    time.sleep(3)
            else:
                print(f"{a.season} {sp} {kind}: FAILED", flush=True)
                continue
            payload = d if kind == "hist_transactions" else slim_boxscore(d)
            if kind == "hist_transactions":
                payload = {"scoringPeriodId": d.get("scoringPeriodId"), "transactions": d.get("transactions", [])}
            for attempt in range(5):
                try:
                    db.snapshot(con, kind, payload, a.season, LEAGUE, sp)
                    break
                except sqlite3.OperationalError as e:
                    print(f"db busy: {e}", flush=True)
                    time.sleep(10)
            n = len(payload.get("transactions", payload.get("teams", [])))
            print(f"{a.season} {sp} {kind}: {n}", flush=True)
            time.sleep(0.4)


if __name__ == "__main__":
    main()
