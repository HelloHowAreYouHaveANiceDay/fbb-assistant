"""Point-in-time projections for the streaming sim, precomputed once per season (stdlib, slow part).

    python3 research/streaming/precompute.py --season 2026

For every day D (Builder fed with games strictly before D, v1 coefficients of D's fold) and every
player with ESPN eligibility and history: v1 for each of his team's games on D..D+7 (real opponent,
state as of D), the neutral-context per-game rate (asset value) and games missed. Writes
research/streaming/out/proj_<season>.pkl.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import pickle
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from data import ROOT, Season, connect  # noqa: E402
from fbb.features_v1 import Builder, predict  # noqa: E402
from fbb.project_v1 import build_state  # noqa: E402

AHEAD = 8
NO_HISTORY_VALUE = 12.0   # per game, for a man with a game but no box-score history (rookie's first games)


def neutral(f: dict) -> dict:
    g = dict(f)
    g.update({"opp_fp_rel": 0.0, "opp_pace_rel": 0.0, "b2b": 0, "rest": 2, "home": 0})
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--max-date")
    ap.add_argument("--coef-fold", help="fold of coef_folds.json to use (default: the season)")
    a = ap.parse_args()
    con = connect()
    S = Season(con, a.season, a.max_date)
    coef = json.loads((HERE / "out" / "coef_folds.json").read_text())[a.coef_fold or str(a.season)]
    b, _ = build_state(con, S.opener.isoformat())   # production loader: last season's games (none yet this season)
    players = sorted(S.elig)
    last_team: dict[int, int] = {}
    prev = Season(con, a.season - 1)
    for (pid, d), t in sorted(prev.box_team.items(), key=lambda kv: kv[0][1]):
        last_team[pid] = t
    days = []
    d = S.opener
    end = dt.date.fromisoformat(max(S.game_days))
    while d <= end:
        days.append(d.isoformat())
        d += dt.timedelta(days=1)
    out = {}
    t0 = time.time()
    for D in days:
        today = {}
        Dd = dt.date.fromisoformat(D)
        ahead = [(Dd + dt.timedelta(days=i)).isoformat() for i in range(AHEAD)]
        for pid in players:
            team = S.box_team.get((pid, D)) or last_team.get(pid)
            if team is None:
                continue
            vals, rate, missed = {}, None, None
            for d2 in ahead:
                g = S.team_games.get(team, {}).get(d2)
                if not g:
                    continue
                f = b.features(pid, team, g[0], g[1], d2)
                if f is None:
                    vals[d2] = NO_HISTORY_VALUE
                    continue
                vals[d2] = predict(coef, f)
                if rate is None:
                    rate = predict(coef, neutral(f))
                    missed = f["missed"]
            if rate is None:
                f = b.features(pid, team, team, 0, D)
                if f is not None:
                    rate, missed = predict(coef, neutral(f)), f["missed"]
            if vals or rate is not None:
                today[pid] = (rate, missed, team, vals)
        out[D] = today
        for g in S.rows_by_date.get(D, []):
            for r in g["rows"]:
                last_team[r["player_id"]] = r["team_id"]
        b.add_day(D, S.rows_by_date.get(D, []))
    p = HERE / "out" / f"proj_{a.season}.pkl"
    p.write_bytes(pickle.dumps(out))
    print(a.season, len(days), "days", len(players), "players", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
