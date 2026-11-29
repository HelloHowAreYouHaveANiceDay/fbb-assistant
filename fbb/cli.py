"""fbb -- fantasy basketball co-manager CLI.

  python -m fbb.cli lineup [--period N] [--send] [--quiet]
      Pull roster + schedule, project today in league scoring, optimise, and (with --send) write the
      lineup to ESPN, then re-read to verify. --quiet prints nothing when no move was needed
      (cron mode: empty stdout = no Slack post).
  python -m fbb.cli backup
      Snapshot data/fbb.db (see fbb/backup.py).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
import time

from . import db, espn, levers
from .consts import BENCH, IR, SLOTS
from .lineup import Man, describe, moves_for, optimise, total
from .project import project
from .project_v1 import build_state, is_stale, load_model, project_v1

SEASON = 2027
LEAGUE = 211696
# "v1" = fitted box-score model (docs/model-v1.md), falling back to v0 per man when it has no features;
# "v0" = the ESPN/last-15/season blend. FBB_MODEL=v0 forces the old projector.
MODEL = os.environ.get("FBB_MODEL", "v1")


def load_day(period: int | None):
    lg = espn.league(SEASON, LEAGUE, ["mSettings", "mTeam", "mRoster"], **({"scoringPeriodId": period} if period else {}))
    period = period or lg["scoringPeriodId"]
    swid = espn.my_swid()
    team = next(t for t in lg["teams"] if swid in (t.get("owners") or []))
    sched = espn.pro_schedule(SEASON)
    games = {}
    for pt in sched["settings"]["proTeams"]:
        for g in (pt.get("proGamesByScoringPeriod") or {}).get(str(period), []):
            games[pt["id"]] = g
    return lg, team, games, period


def game_date_et(games: dict, now_ms: int) -> str:
    """US (Eastern) calendar date of the scoring period's games."""
    from zoneinfo import ZoneInfo
    ms = next((g["date"] for g in games.values() if g.get("date")), now_ms)
    return dt.datetime.fromtimestamp(ms / 1000, ZoneInfo("America/New_York")).date().isoformat()


def v1_context(games: dict, now_ms: int):
    """(builder, model, date) for v1, or (None, None, date) when v1 can't run (no model / stale store)."""
    date = game_date_et(games, now_ms)
    if MODEL != "v1":
        return None, None, date
    model = load_model()
    if model is None:
        return None, None, date
    try:
        con = sqlite3.connect(f"file:{db.DB_PATH}?mode=ro", uri=True, timeout=120)
        builder, last = build_state(con, date)
    except sqlite3.Error:
        return None, None, date
    if is_stale(last, date):
        return None, None, date
    return builder, model, date


def build_men(team, games, now_ms: int, v1=None, lv: dict | None = None) -> list[Man]:
    builder, model, date = v1 or (None, None, None)
    dtd = (lv or levers.load())["p_play_dtd"]
    men = []
    for e in team["roster"]["entries"]:
        ppe = e["playerPoolEntry"]
        p = ppe["player"]
        g = games.get(p.get("proTeamId"))
        started = bool(g and g.get("date", 0) <= now_ms)
        inj = p.get("injuryStatus") or e.get("injuryStatus")
        res = None
        if builder is not None and g is not None:
            tid = p.get("proTeamId")
            home = g.get("homeProTeamId") == tid
            opp = g.get("awayProTeamId") if home else g.get("homeProTeamId")
            res = project_v1(builder, model, p["id"], tid, opp, home, date, True, inj, dtd=dtd)
        if res is not None:
            val, note, inputs = res
            inputs["model"] = "v1"
        else:
            val, note, inputs = project(p, SEASON, g is not None, inj, dtd=dtd)
            inputs["model"] = "v0"
        men.append(Man(pid=p["id"], name=p["fullName"], slot=e["lineupSlotId"], eligible=p.get("eligibleSlots") or [],
                       locked=bool(ppe.get("lineupLocked")) or started, value=round(val, 2), has_game=g is not None,
                       note=note, extra={"inj": inj, "inputs": inputs}))
    return men


IR_OK = {"OUT", "INJURY_RESERVE"}       # ESPN lets only these sit in an IR slot


def plan_ir(men: list[Man], ir_slots: int) -> tuple[list[dict], list[Man]]:
    """IR housekeeping (league has IR roster lock ON: a healthy man on IR blocks every claim).
    Returns (LINEUP moves, healthy IR men that still need a DROP to come off IR).
    - healthy IR man + an OUT active man -> swap them (no drop needed)
    - free IR slot + an OUT active man   -> move him to IR (frees a bench spot)"""
    on_ir = [m for m in men if m.slot == IR]
    healthy = [m for m in on_ir if (m.extra.get("inj") or "ACTIVE") not in IR_OK and not m.locked]
    out_active = sorted([m for m in men if m.slot != IR and (m.extra.get("inj") or "") in IR_OK and not m.locked
                         and IR in m.eligible], key=lambda m: m.value)
    moves, stuck = [], []
    for h in healthy:
        if out_active:
            o = out_active.pop(0)
            moves += [{"playerId": h.pid, "fromLineupSlotId": IR, "toLineupSlotId": BENCH},
                      {"playerId": o.pid, "fromLineupSlotId": o.slot, "toLineupSlotId": IR}]
        else:
            stuck.append(h)
    free = ir_slots - len(on_ir)
    for o in out_active[:max(free, 0)]:
        moves.append({"playerId": o.pid, "fromLineupSlotId": o.slot, "toLineupSlotId": IR})
    return moves, stuck


def alert_once(con, key: str) -> bool:
    con.execute("CREATE TABLE IF NOT EXISTS alert_sent (key TEXT PRIMARY KEY, at TEXT)")
    if con.execute("SELECT 1 FROM alert_sent WHERE key=?", (key,)).fetchone():
        return False
    con.execute("INSERT INTO alert_sent VALUES (?,?)", (key, db.now()))
    con.commit()
    return True


def cmd_lineup(a) -> int:
    con = db.connect()
    lg, team, games, period = load_day(a.period)
    db.snapshot(con, "league_roster", {"settings": lg["settings"]["rosterSettings"], "team": team}, SEASON, LEAGUE, period)
    counts = lg["settings"]["rosterSettings"]["lineupSlotCounts"]
    now_ms = int(time.time() * 1000)
    lv = levers.load()
    lv_hash = levers.snapshot_hash(lv)
    paused = (db.DB_PATH.parent / "PAUSE").exists()
    send_lineup = a.send and lv["auto_lineup"] and not paused
    send_ir = a.send and lv["auto_ir"] and not paused
    v1 = v1_context(games, now_ms)
    men = build_men(team, games, now_ms, v1, lv)
    ir_moves, ir_stuck = plan_ir(men, int(counts.get(str(IR), 0)))
    ir_lines = []
    if ir_moves and a.send and not send_ir:
        ir_lines.append(f"  IR moves NOT sent ({'PAUSE file' if paused else 'auto_ir off'}): {len(ir_moves)} planned")
    if ir_moves and send_ir:
        st, body = espn.set_lineup(SEASON, LEAGUE, team["id"], period, ir_moves)
        by0 = {m.pid: m for m in men}
        ir_lines = [f"  IR: {by0[mv['playerId']].name}: {SLOTS.get(mv['fromLineupSlotId'])} -> {SLOTS.get(mv['toLineupSlotId'])}"
                    for mv in ir_moves] + ([] if st == 200 else [f"  IR move FAILED: HTTP {st} {body[:200]}"])
        _, team, games, _ = load_day(period)
        men = build_men(team, games, now_ms, v1, lv)
    for h in ir_stuck:
        if alert_once(con, f"ir-stuck:{period}:{h.pid}"):
            ir_lines.append(f"  ACTION NEEDED: {h.name} is healthy on IR ({h.extra.get('inj')}, proj {h.value:.1f}) and no active "
                            f"player is OUT -- activating him needs a DROP. IR roster lock blocks every claim until then.")
    model = "v1" if any(m.extra["inputs"].get("model") == "v1" for m in men) else "v0-blend"
    target = optimise(men, counts)
    moves = moves_for(men, target)
    before = {m.pid: m.slot for m in men}
    t0, t1 = total(men, before), total(men, target)
    status, resp, verified = None, None, None
    if moves and a.send and not send_lineup:
        resp = f"not sent: {'PAUSE file' if paused else 'auto_lineup off'}"
    if moves and send_lineup:
        status, resp = espn.set_lineup(SEASON, LEAGUE, team["id"], period, moves)
        _, team2, _, _ = load_day(period)
        now_slots = {e["playerPoolEntry"]["player"]["id"]: e["lineupSlotId"] for e in team2["roster"]["entries"]}
        verified = all(now_slots.get(pid) == s for pid, s in target.items())
    cur = con.execute(
        "INSERT INTO lineup_decision(decided_at,season,league_id,team_id,scoring_period,model,projected_before,projected_after,moves,sent,status,response,detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (db.now(), SEASON, LEAGUE, team["id"], period, model, t0, t1, json.dumps(moves), int(bool(moves and send_lineup)),
         status, (resp or "")[:4000], json.dumps({"verified": verified, "levers_hash": lv_hash, "levers": lv})))
    did = cur.lastrowid
    con.executemany("INSERT INTO player_day_projection VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    [(did, m.pid, m.name, period, int(m.has_game), m.extra["inj"], m.value, json.dumps(m.extra["inputs"]),
                      m.slot, target.get(m.pid, m.slot), int(m.locked)) for m in men])
    con.commit()

    if not moves and a.quiet and not ir_lines:
        return 0
    if a.quiet and moves and a.send and not send_lineup and not ir_lines \
            and not alert_once(con, f"unsent:{period}:{json.dumps(moves, sort_keys=True)}"):
        return 0   # paused/off: say it once per distinct plan per day, not every hour
    n_games = sum(1 for m in men if m.has_game and m.slot != IR)
    print(f"Barchskitball lineup, scoring period {period}: {n_games} of our men play today. "
          f"Projected {t0:.1f} -> {t1:.1f} pts ({model}).")
    for l in ir_lines:
        print(l)
    by = {m.pid: m for m in men}
    for mv in moves:
        m = by[mv["playerId"]]
        print(f"  {m.name}: {SLOTS.get(mv['fromLineupSlotId'])} -> {SLOTS.get(mv['toLineupSlotId'])} ({m.value:.1f}{', ' + m.note if m.note else ''})")
    if not moves:
        print("  ESPN already has the best lineup -- no moves.")
    if moves and not a.send:
        print("  DRY RUN -- nothing sent (pass --send).")
    if a.send and moves and not send_lineup:
        print(f"  NOT SENT: {resp}.")
    elif a.send and moves:
        ok = status == 200 and verified
        print(f"  ESPN: HTTP {status}; re-read {'matches' if verified else 'DOES NOT match'} the target." + ("" if ok else f" {str(resp)[:300]}"))
        if not ok:
            return 1
    if a.verbose:
        print("\n".join(describe(men, target)))
    return 0


def cmd_snapshot_players(a) -> int:
    """Point-in-time ESPN view of the top-N players (season projection + actual splits, ownership).
    One row per day is the ESPN baseline any model of ours is measured against."""
    con = db.connect()
    flt = {"players": {"limit": a.limit, "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
                       "filterStatsForTopScoringPeriodIds": {"value": 2, "additionalValue": [
                           f"00{SEASON}", f"10{SEASON}", f"01{SEASON}", f"02{SEASON}", f"03{SEASON}"]}}}
    lg = espn.league(SEASON, LEAGUE, ["mSettings"])
    period = lg["scoringPeriodId"]
    d = espn.get(f"{espn.READS}/seasons/{SEASON}/segments/0/leagues/{LEAGUE}?view=kona_player_info&scoringPeriodId={period}",
                 headers={"x-fantasy-filter": json.dumps(flt)})
    slim = [{"id": p["player"]["id"], "name": p["player"]["fullName"], "proTeamId": p["player"].get("proTeamId"),
             "onTeamId": p.get("onTeamId"), "status": p.get("status"), "injury": p["player"].get("injuryStatus"),
             "eligible": p["player"].get("eligibleSlots"), "own": (p["player"].get("ownership") or {}).get("percentOwned"),
             "stats": [{k: s.get(k) for k in ("id", "statSourceId", "statSplitTypeId", "scoringPeriodId", "appliedTotal",
                                                "appliedAverage", "stats")} for s in p["player"].get("stats") or []]}
            for p in d["players"]]
    sid = db.snapshot(con, "players_top", slim, SEASON, LEAGUE, period)
    if not a.quiet:
        print(f"snapshot {sid}: {len(slim)} players, period {period}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fbb")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("snapshot-players")
    sp.add_argument("--limit", type=int, default=500)
    sp.add_argument("--quiet", action="store_true")
    p = sub.add_parser("lineup")
    p.add_argument("--period", type=int)
    p.add_argument("--send", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--verbose", "-v", action="store_true")
    sub.add_parser("backup")
    sub.add_parser("levers")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "lineup":
            return cmd_lineup(a)
        if a.cmd == "snapshot-players":
            return cmd_snapshot_players(a)
        if a.cmd == "levers":
            print(levers.show())
            return 0
        if a.cmd == "backup":
            from .backup import backup
            print(backup())
            return 0
    except espn.NotLoggedIn as e:
        print(f"fbb: {e}")
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
