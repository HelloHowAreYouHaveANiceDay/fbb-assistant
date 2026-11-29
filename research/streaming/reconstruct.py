"""Reconstruct every fantasy team's roster from the draft + transaction history, and validate it.

    python3 research/streaming/reconstruct.py --season 2026

Events (from raw_snapshot hist_transactions, i.e. ESPN view=mTransactions2 per scoring period):
  DRAFT EXECUTED (items DRAFT), WAIVER EXECUTED (ADD [+DROP], at processDate = the noon process),
  ROSTER/FREEAGENT EXECUTED with DROP items (instant drops, at proposedDate), TRADE* EXECUTED/UPHELD items.
A team's roster for scoring period D = all events strictly before D's roster lock (first NBA tip of
the day, rosterLocktimeType FIRSTGAME_SCORINGPERIOD).
Validated against ESPN's own point-in-time roster for every team-day (hist_daily_rosters) and against the
end-of-season roster (hist_rosters).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import sys
from collections import defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from data import ET, Season, connect, et, latest  # noqa: E402

OK_STATUS = {"EXECUTED", "UPHELD"}


def events(S: Season) -> list[tuple]:
    """[(time_ms, kind, team, pid, extra)] kind in add/drop; sorted by time."""
    ev = []
    by_id = {t["id"]: t for t in S.tx}
    for t in S.tx:
        # an accepted trade: TRADE_ACCEPT (no items, status may be missing) -> its TRADE_PROPOSAL's items
        if t.get("type") == "TRADE_ACCEPT" and t.get("relatedTransactionId") in by_id:
            prop = by_id[t["relatedTransactionId"]]
            ts = t.get("proposedDate") or 0
            for i in prop.get("items") or []:
                if i["type"] == "TRADE":
                    ev.append((ts, "drop", i["fromTeamId"], i["playerId"], {"src": "TRADE"}))
                    ev.append((ts + 1, "add", i["toTeamId"], i["playerId"], {"src": "TRADE"}))
            continue
        if t.get("status") not in OK_STATUS:
            continue
        typ = t["type"]
        if typ == "DRAFT":
            for i in t.get("items") or []:
                ev.append((t.get("proposedDate") or 0, "add", i["toTeamId"], i["playerId"], {"src": "DRAFT"}))
        elif typ in ("WAIVER", "FREEAGENT", "ROSTER", "TRADE_ACCEPT", "TRADE_UPHOLD", "TRADE_PROPOSAL") or typ.startswith("TRADE"):
            ts = t.get("processDate") or t.get("proposedDate") or 0
            for i in t.get("items") or []:
                if i["type"] == "DROP":
                    ev.append((ts, "drop", i["fromTeamId"], i["playerId"], {"src": typ}))
                elif i["type"] == "ADD":
                    ev.append((ts + 1, "add", i["toTeamId"], i["playerId"], {"src": typ, "bid": t.get("bidAmount")}))
                elif i["type"] == "TRADE":
                    ev.append((ts, "drop", i["fromTeamId"], i["playerId"], {"src": typ}))
                    ev.append((ts + 1, "add", i["toTeamId"], i["playerId"], {"src": typ}))
    ev.sort(key=lambda e: (e[0], e[1] == "add"))
    return ev


def lock_ms(S: Season, sp: int) -> int:
    d = S.date(sp)
    t = S.first_tip.get(d)
    if t is None:
        t = dt.datetime.combine(dt.date.fromisoformat(d), dt.time(23, 59), ET)
    return int(t.timestamp() * 1000)


class Rosters:
    """Replays events; `at(ms)` -> {team: set(pid)} state strictly before ms."""

    def __init__(self, S: Season):
        self.ev = events(S)

    def at(self, ms: int) -> dict[int, set]:
        st = defaultdict(set)
        for ts, kind, team, pid, _ in self.ev:
            if ts >= ms:
                break
            if kind == "add":
                for t in st.values():
                    t.discard(pid)
                st[team].add(pid)
            else:
                st[team].discard(pid)
        return st

    def drops(self) -> list[tuple]:
        return [(ts, team, pid) for ts, kind, team, pid, x in self.ev if kind == "drop" and x["src"] != "DRAFT"]

    def adds(self) -> list[tuple]:
        return [(ts, team, pid, x) for ts, kind, team, pid, x in self.ev if kind == "add" and x["src"] != "DRAFT"]


def validate(S: Season) -> dict:
    R = Rosters(S)
    days = sorted(S.daily)
    n_td = n_bad = n_pl = n_pl_bad = 0
    bad_examples = []
    for sp in days:
        st = R.at(lock_ms(S, sp))
        for team, tm in S.daily[sp].items():
            truth = {e["pid"] for e in tm["entries"]}
            rec = st.get(team, set())
            n_td += 1
            n_pl += len(truth)
            diff = truth ^ rec
            if diff:
                n_bad += 1
                n_pl_bad += len(truth - rec)
                if len(bad_examples) < 15:
                    bad_examples.append({"sp": sp, "date": S.date(sp), "team": team, "missing": sorted(truth - rec),
                                         "extra": sorted(rec - truth)})
    out = {"season": S.season, "team_days": n_td, "team_days_mismatch": n_bad,
           "team_day_mismatch_rate": round(n_bad / n_td, 4) if n_td else None,
           "player_days": n_pl, "player_days_missing": n_pl_bad, "examples": bad_examples}
    end = latest(connect(), "hist_rosters", S.season)
    if end:
        st = R.at(10 ** 14)
        tot = bad = 0
        for t in end["teams"]:
            truth = {e["playerId"] for e in t["roster"]["entries"]}
            tot += len(truth)
            bad += len(truth ^ st.get(t["id"], set()))
        out["end_of_season_players"] = tot
        out["end_of_season_symdiff"] = bad
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, required=True)
    a = ap.parse_args()
    S = Season(connect(), a.season)
    print(json.dumps(validate(S), indent=1))


if __name__ == "__main__":
    main()
