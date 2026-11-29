"""Fit the CALIBRATED availability levers from data: P(plays | 5PM-ET report status).

  python3 -m research.calibrate_availability [--since 2023-10-01]
For each report row whose game is that same day, join to the box score by normalised name + date:
played = a player_game row with min > 0. Prints per-status rates with Wilson 95% intervals and the
suggested config/levers.json values (p_play_probable / questionable / doubtful). It does not write
the config; that goes through a PR, per docs/design-weekly-planner.md.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import sqlite3

from fbb.db import DB_PATH
from fbb.names import key


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (float("nan"),) * 3
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, c - h, c + h


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2023-10-01")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=120)
    played = collections.defaultdict(dict)   # date -> name key -> minutes
    for d, name, mn, dnp in con.execute(
            "SELECT g.game_date, p.name, p.min, p.dnp FROM player_game p JOIN game g USING(game_id) "
            "WHERE g.game_date >= ? AND g.season_type IN (2,3)", (a.since,)):
        played[d][key(name)] = (mn or 0) if not dnp else 0
    cnt = collections.Counter()
    hit = collections.Counter()
    unmatched = 0
    for rdate, gdate, player, status in con.execute(
            "SELECT report_date, game_date, player, status FROM injury_report WHERE report_date >= ?", (a.since,)):
        try:
            gd = dt.datetime.strptime(gdate, "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        if gd != rdate or gd not in played:
            continue
        k = key(player, from_report=True)
        if k not in played[gd]:
            unmatched += 1          # inactive men have no box-score row: they did NOT play
            m = 0
        else:
            m = played[gd][k]
        cnt[status] += 1
        hit[status] += int(m > 0)
    out = {}
    print(f"since {a.since}; report rows with no box-score row (counted as did-not-play): {unmatched}")
    for s in ("Available", "Probable", "Questionable", "Doubtful", "Out"):
        p, lo, hi = wilson(hit[s], cnt[s])
        print(f"  {s:12} n={cnt[s]:6}  played={p:.3f}  [{lo:.3f}, {hi:.3f}]")
        out[s] = round(p, 3)
    print("suggested levers:", json.dumps({"p_play_probable": out["Probable"], "p_play_questionable": out["Questionable"],
                                          "p_play_doubtful": out["Doubtful"]}))


if __name__ == "__main__":
    main()
