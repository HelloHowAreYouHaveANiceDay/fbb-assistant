"""Load one season of league + NBA data for the streaming backtest (read-only store).

Everything here is plain dicts/sets so the simulator stays stdlib.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import sqlite3
import sys
from collections import defaultdict
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fbb.features_v1 import fantasy_points, played  # noqa: E402
from fbb.names import key  # noqa: E402

ET = ZoneInfo("America/New_York")
LEAGUE = 211696
OUR_TEAM = 1
COLS = ["game_id", "player_id", "name", "team_id", "opp_team_id", "home", "starter", "dnp", "min", "pts", "fgm",
        "fga", "tpm", "tpa", "ftm", "fta", "oreb", "dreb", "reb", "ast", "stl", "blk", "tov"]
START_SLOTS = [0, 1, 2, 3, 4, 5, 7, 9]
# NBA Cup championship games: regular-season game rows in the store, but they don't count for ESPN
# fantasy (no GP, no points, and the day doesn't scale the games cap -- verified on 2026 week 9).
CUP_FINALS = {401734908, 401809839}
SLOT_COUNTS = {'0': 1, '1': 1, '2': 1, '3': 1, '4': 1, '5': 1, '7': 1, '9': 1, '12': 4, '13': 2}


def connect():
    return sqlite3.connect(f"file:{ROOT / 'data' / 'fbb.db'}?mode=ro", uri=True, timeout=120)


def et(ms: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, ET)


def latest(con, kind, season):
    r = con.execute("SELECT payload FROM raw_snapshot WHERE kind=? AND season=? ORDER BY id DESC", (kind, season)).fetchone()
    return json.loads(r[0]) if r else None


class Season:
    def __init__(self, con, season: int, max_date: str | None = None):
        self.season = season
        lo, hi = f"{season - 1}-08-01", f"{season}-07-31"
        # ---- NBA games (regular season, no All-Star) ----
        self.games = [g for g in con.execute(
            "SELECT game_id, game_date, start_utc, home_team_id, away_team_id FROM game WHERE season_type=2 AND "
            "game_date BETWEEN ? AND ? AND home_team_id<=30 AND away_team_id<=30 ORDER BY game_date, game_id",
            (lo, max_date or hi)).fetchall() if g[0] not in CUP_FINALS]
        self.opener = dt.date.fromisoformat(self.games[0][1])
        self.team_games = defaultdict(dict)        # tid -> date -> (opp, home)
        self.first_tip = {}                        # date -> earliest start (ET datetime)
        for gid, d, st, h, a in self.games:
            self.team_games[h][d] = (a, 1)
            self.team_games[a][d] = (h, 0)
            if st:
                t = dt.datetime.fromisoformat(st.replace("Z", "+00:00")).astimezone(ET)
                if d not in self.first_tip or t < self.first_tip[d]:
                    self.first_tip[d] = t
        self.game_days = sorted({g[1] for g in self.games})
        # ---- box scores: actual league points / played ----
        self.fp = {}                               # (pid, date) -> fp (played only)
        self.box_team = {}                         # (pid, date) -> team (any row incl. DNP)
        self.names = {}
        self.rows_by_date = defaultdict(list)      # date -> [game dict for Builder]
        rows = defaultdict(list)
        q = (f"SELECT g.game_date,{','.join('pg.' + c for c in COLS)} FROM player_game pg JOIN game g USING(game_id) "
             "WHERE g.season_type=2 AND g.game_date BETWEEN ? AND ? AND g.home_team_id<=30 AND g.away_team_id<=30")
        for r in con.execute(q, (lo, max_date or hi)):
            d = dict(zip(COLS, r[1:]))
            if d["game_id"] in CUP_FINALS:
                continue
            rows[d["game_id"]].append(d)
            self.names[d["player_id"]] = d["name"]
            self.box_team[(d["player_id"], r[0])] = d["team_id"]
            if played(d):
                self.fp[(d["player_id"], r[0])] = fantasy_points(d)
        for gid, d, st, h, a in self.games:
            if rows.get(gid):
                self.rows_by_date[d].append({"home": h, "away": a, "rows": rows[gid]})
        # ---- league history ----
        self.daily = {}                            # sp -> team -> {entries,...}
        for sp, pl in con.execute("SELECT scoring_period, payload FROM raw_snapshot WHERE kind='hist_daily_rosters' "
                                  "AND season=? ORDER BY id", (season,)):
            self.daily[sp] = {int(k): v for k, v in json.loads(pl)["teams"].items()}
        self.tx = []
        seen = set()
        for sp, pl in con.execute("SELECT scoring_period, payload FROM raw_snapshot WHERE kind='hist_transactions' "
                                  "AND season=? ORDER BY scoring_period, id", (season,)):
            for t in json.loads(pl)["transactions"]:
                if t["id"] in seen:
                    continue
                seen.add(t["id"])
                t["_sp"] = sp
                self.tx.append(t)
        self.matchups = latest(con, "hist_matchups", season) or latest(con, "live_matchups", season)
        self.elig = {}
        for sp in sorted(self.daily):
            for tm in self.daily[sp].values():
                for e in tm["entries"]:
                    if e.get("elig"):
                        self.elig[e["pid"]] = e["elig"]
        for kind in ("hist_players", "players_top"):
            for (pl,) in con.execute("SELECT payload FROM raw_snapshot WHERE kind=? AND season IN (?,?) ORDER BY id",
                                     (kind, season, season + 1)):
                for p in json.loads(pl):
                    if p.get("eligible") and p["id"] not in self.elig:
                        self.elig[p["id"]] = p["eligible"]
        # ---- 5PM injury report: date -> {pid: status} ----
        name_pids = defaultdict(set)
        for pid, nm in self.names.items():
            name_pids[key(nm)].add(pid)
        for tm_days in self.daily.values():
            for tm in tm_days.values():
                for e in tm["entries"]:
                    if e.get("name"):
                        name_pids[key(e["name"])].add(e["pid"])
        self.inj = defaultdict(dict)
        for gdate, player, status in con.execute(
                "SELECT game_date, player, status FROM injury_report WHERE report_hour='05PM' AND report_date BETWEEN ? AND ?",
                (lo, max_date or hi)):
            m, d_, y = gdate.split("/")
            date = f"{y}-{m}-{d_}"
            for pid in name_pids.get(key(player, from_report=True), ()):
                self.inj[date][pid] = status

    # ---- calendar ----
    def date(self, sp: int) -> str:
        return (self.opener + dt.timedelta(days=sp - 1)).isoformat()

    def sp(self, date: str) -> int:
        return (dt.date.fromisoformat(date) - self.opener).days + 1

    def matchup_days(self) -> dict[int, list[int]]:
        """matchupPeriodId -> contiguous scoring periods, from the schedule's pointsByScoringPeriod keys."""
        out = defaultdict(set)
        for m in self.matchups["schedule"]:
            for side in ("home", "away"):
                s = m.get(side)
                if s:
                    out[m["matchupPeriodId"]] |= {int(k) for k in (s.get("pointsByScoringPeriod") or {})}
        return {mp: list(range(min(v), max(v) + 1)) for mp, v in sorted(out.items()) if v}

    def team_of(self, pid: int, date: str, builder=None) -> int | None:
        """NBA team on/before date: box-score row today, else his latest played team (Builder state)."""
        t = self.box_team.get((pid, date))
        if t:
            return t
        if builder is not None and builder.pl.get(pid):
            return builder.pl[pid][-1][5]
        return None
