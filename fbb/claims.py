"""Live claim recommendations and guarded, verified submission.

  python3 -m fbb.claims recommend [--quiet]     plan for the next Tue/Fri/Sun 12 PM ET process; posts + stores it
  python3 -m fbb.claims submit <plan_id> [--only 1,2]   file the stored claims (after libo confirms)

Glue only: ESPN reads + v1 projections in, fbb.streaming.recommend() decides (docs/streaming.md),
levers from fbb.levers (config/levers.json). `recommend` may submit only when auto_claims=on.
`cancel PLAN_ID` cancels only exact IDs verified as filed by that plan.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
import time
from zoneinfo import ZoneInfo

from . import db, espn, levers, streaming
from .cli import LEAGUE, SEASON
from .project_v1 import build_state, is_stale, load_model, project_v1

ET = ZoneInfo("America/New_York")
PROCESS_DOW = (1, 4, 6)          # Tue, Fri, Sun
POOL_N = 150
ROS_DAYS = 14

SCHEMA = """CREATE TABLE IF NOT EXISTS claim_plan (id INTEGER PRIMARY KEY, created_at TEXT, process_date TEXT,
  levers_hash TEXT, levers TEXT, plan TEXT, submitted_at TEXT, submit_result TEXT)"""


def next_process(now: dt.datetime) -> dt.datetime:
    d = now.astimezone(ET)
    for i in range(8):
        c = (d + dt.timedelta(days=i)).replace(hour=12, minute=0, second=0, microsecond=0)
        if c.weekday() in PROCESS_DOW and c > d:
            return c
    raise RuntimeError("no process day found")


def period_dates(sched: dict) -> dict:
    """scoring period -> ET date (from game dates; periods with no games are interpolated)."""
    known = {}
    for pt in sched["settings"]["proTeams"]:
        for sp, gs in (pt.get("proGamesByScoringPeriod") or {}).items():
            for g in gs:
                known.setdefault(int(sp), dt.datetime.fromtimestamp(g["date"] / 1000, ET).date())
    ref = min(known)
    base = known[ref] - dt.timedelta(days=ref)
    return {p: base + dt.timedelta(days=p) for p in range(1, max(known) + 1)}


def team_games(sched: dict) -> dict:
    """proTeamId -> {date_iso: (opp, home)}"""
    out = {}
    for pt in sched["settings"]["proTeams"]:
        for gs in (pt.get("proGamesByScoringPeriod") or {}).values():
            for g in gs:
                d = dt.datetime.fromtimestamp(g["date"] / 1000, ET).date().isoformat()
                home = g["homeProTeamId"] == pt["id"]
                out.setdefault(pt["id"], {})[d] = (g["awayProTeamId"] if home else g["homeProTeamId"], home)
    return out


def espn_projection(p: dict) -> float:
    """ESPN's season projection per game (statSourceId 1, split 0); 0.0 if ESPN has none."""
    for st in p.get("stats") or []:
        if st.get("seasonId") == SEASON and st.get("statSourceId") == 1 and st.get("statSplitTypeId") == 0:
            return float(st.get("appliedAverage") or 0.0)
    return 0.0


def build_inputs(now: dt.datetime | None = None, today_mode: bool = False) -> dict:
    """Inputs for the next claim process, or (today_mode) for today through the end of the current matchup."""
    now = now or dt.datetime.now(ET)
    lv = levers.load()
    if today_mode:
        proc = now.replace(hour=0, minute=0, second=0, microsecond=0)
        nxt = proc + dt.timedelta(days=1)
    else:
        proc = next_process(now)
        nxt = next_process(proc + dt.timedelta(minutes=1))
    lg = espn.league(SEASON, LEAGUE, ["mSettings", "mTeam", "mRoster", "mMatchupScore", "mScoreboard"])
    swid = espn.my_swid()
    me = next(t for t in lg["teams"] if swid in (t.get("owners") or []))
    sched = espn.pro_schedule(SEASON)
    pdates = period_dates(sched)
    by_date = {v.isoformat(): k for k, v in pdates.items()}
    tg = team_games(sched)

    proc_day = proc.date()
    proc_period = by_date.get(proc_day.isoformat())
    matchup = (proc_period + 7) // 7 if proc_period and proc_period >= 7 else 1   # m>=2 covers 7m-7..7m-1
    m_periods = [p for p in range(7 * matchup - 7, 7 * matchup)] if matchup >= 2 else list(range(1, 7))
    m_dates = [pdates[p].isoformat() for p in m_periods if p in pdates]
    window = [(proc_day + dt.timedelta(days=i)).isoformat() for i in range((nxt.date() - proc_day).days)]
    if lv["cap_planning"] or today_mode:
        window = sorted(set(window) | {d for d in m_dates if d >= proc_day.isoformat()})
    game_days = sum(1 for d in m_dates if any(d in g for g in tg.values()))
    cap = streaming.matchup_cap(game_days)

    gp_so_far, cur_m = 0, lg["status"]["currentMatchupPeriod"]
    if cur_m == matchup:
        for m in lg.get("schedule", []):
            if m["matchupPeriodId"] == cur_m:
                for side in ("home", "away"):
                    if m.get(side, {}).get("teamId") == me["id"]:
                        gp_so_far = int((((m[side].get("cumulativeScore") or {}).get("scoreByStat") or {}).get("42") or {}).get("score") or 0)
    tc = me.get("transactionCounter") or {}
    adds_used = int((tc.get("matchupAcquisitionTotals") or {}).get(str(matchup), 0))
    faab_left = int(lg["settings"]["acquisitionSettings"]["acquisitionBudget"]) - int(tc.get("acquisitionBudgetSpent") or 0)

    flt = {"players": {"filterStatus": {"value": ["FREEAGENT", "WAIVERS"]}, "limit": POOL_N,
                       "sortPercOwned": {"sortPriority": 1, "sortAsc": False}}}
    fa = espn.get(f"{espn.READS}/seasons/{SEASON}/segments/0/leagues/{LEAGUE}?view=kona_player_info",
                  headers={"x-fantasy-filter": json.dumps(flt)})["players"]
    proc_ms = proc.timestamp() * 1000
    fa = [p for p in fa if not p.get("waiverProcessDate") or p["waiverProcessDate"] <= proc_ms + 60_000]

    model = load_model()
    con = sqlite3.connect(f"file:{db.DB_PATH}?mode=ro", uri=True, timeout=120)
    builder, last = build_state(con, now.date().isoformat())
    if model is None or is_stale(last, now.date().isoformat()):
        raise RuntimeError("v1 unavailable (no model or box scores stale) -- refusing to plan claims on v0")

    after = [(dt.date.fromisoformat(window[-1]) + dt.timedelta(days=i)).isoformat() for i in range(1, 15)]
    # ROS asset value comes from a FIXED 14-day horizon, never from the claim window: a star with no game
    # in a 2-day window (or one sitting OUT) must keep his value, or he falls out of the protected core.
    ros_days = [(proc_day + dt.timedelta(days=i)).isoformat() for i in range(ROS_DAYS)]

    def player(p: dict, on_ir=False) -> streaming.Player:
        tid, inj = p.get("proTeamId"), p.get("injuryStatus")
        sched_t = tg.get(tid, {})
        vals, healthy = {}, []
        first = True
        for d in window:
            if d not in sched_t:
                continue
            opp, home = sched_t[d]
            r = project_v1(builder, model, p["id"], tid, opp, home, d, True, None)
            base = r[0] if r else 0.0
            healthy.append(base)
            # today's ESPN status applies to his FIRST game in the window; OUT is assumed to persist
            st = inj if (first or inj in streaming.IR_ELIGIBLE) else "ACTIVE"
            first = False
            vals[d] = base * streaming.availability(st, lv)
        ros_vals = []
        for d in ros_days:
            if d in sched_t:
                opp, home = sched_t[d]
                r = project_v1(builder, model, p["id"], tid, opp, home, d, True, None)
                ros_vals.append(r[0] if r else 0.0)
        ros = sum(ros_vals) / len(ros_vals) if ros_vals else (sum(healthy) / len(healthy) if healthy else 0.0)
        return streaming.Player(pid=p["id"], name=p["fullName"], elig=p.get("eligibleSlots") or [], ros=ros,
                                values=vals, games14=sum(1 for d in after if d in sched_t),
                                droppable=bool(p.get("droppable", True)), injury=inj, on_ir=on_ir,
                                owned=float((p.get("ownership") or {}).get("percentOwned", float("nan"))),
                                espn_ros=espn_projection(p))

    active, ir, slots = [], [], {}
    for e in me["roster"]["entries"]:
        pl = e["playerPoolEntry"]["player"]
        slots[pl["id"]] = e["lineupSlotId"]
        (ir if e["lineupSlotId"] == 13 else active).append(player(pl, e["lineupSlotId"] == 13))
    pool = [player(p["player"]) for p in fa]
    tips = [dt.datetime.fromtimestamp(g["date"] / 1000, ET)
            for pt in sched["settings"]["proTeams"]
            for gs in (pt.get("proGamesByScoringPeriod") or {}).values() for g in gs
            if dt.datetime.fromtimestamp(g["date"] / 1000, ET).date() == now.date()]
    return {"first_tip": min(tips) if tips else None, "lv": lv, "proc": proc, "window": window, "m_dates": m_dates, "matchup": matchup, "cap": cap,
            "gp": gp_so_far, "adds_used": adds_used, "faab_left": faab_left, "active": active, "ir": ir,
            "pool": pool, "slots": slots, "team_id": me["id"], "period": by_date.get(proc_day.isoformat())}


def auto_shadow(x: dict, rec: dict, con, paused: bool) -> list[dict]:
    """Read-only G2 decisions at planning time, not a promise of noon execution.

    Same filter is used by auto recommendation and rechecked by filing preflight.
    Shadow never changes the human recommendation or calls an ESPN write.
    """
    lv = x["lv"]
    ours = x["active"] + x["ir"]
    by_pid = {p.pid: p for p in ours + x["pool"]}
    common = []
    if paused:
        common.append("PAUSE exists")
    if rec["ir_moves"] or rec["dropped"] or streaming.ir_locked(x["ir"]):
        common.append("clear the proposed/live IR moves manually and re-plan before filing")
    now = dt.datetime.now(ET)
    if x["proc"] <= now or x["proc"].date() != now.date():
        common.append("file only on process day before noon; re-plan")
    if x.get("first_tip") and now >= x["first_tip"]:
        common.append("NBA games already started today")
    if rec["claims"]:
        try:
            pending = live_pending(x["team_id"], x["period"])
            if pending:
                common.append(f"{len(pending)} claim(s) already pending -- not stacking")
        except Exception:
            common.append("pending claims unavailable -- cannot verify filing safety")
    used = set()
    for plan_id, raw in con.execute("SELECT id,submit_result FROM claim_plan WHERE substr(process_date,1,10)=?",
                                    (x["proc"].date().isoformat(),)):
        attempts = json.loads(raw or "[]")
        if any(not r.get("verified") for r in attempts):
            common.append("unresolved earlier filing outcome -- reconcile ESPN manually")
        used.update((plan_id, r["claim"]) for r in attempts)
    accepted, open_adds, bids, rows = 0, 0, 0, []
    for i, claim in enumerate(rec["claims"], 1):
        why = streaming.auto_blockers(claim, by_pid, lv, our_players=ours) + common
        if len(used) + accepted >= lv["max_drops_per_day"]:
            why.append(f"over the {lv['max_drops_per_day']}-line daily attempted ceiling")
        if accepted >= streaming.MATCHUP_ADD_LIMIT - x["adds_used"]:
            why.append("matchup acquisition allowance exhausted")
        if bids + claim.bid > x["faab_left"]:
            why.append("FAAB budget exhausted")
        if claim.drop is not None and claim.drop not in {p.pid for p in x["active"]}:
            why.append("drop not on active roster / depends on unfiled prior line")
        if claim.drop is None and len(x["active"]) + open_adds >= streaming.ACTIVE_LIMIT:
            why.append("no open active roster spot")
        eligible = [(p, g) for p, g in claim.alternates
                    if not streaming.auto_blockers(streaming.Claim(p, claim.drop, claim.bid, g), by_pid, lv,
                                                   our_players=ours)]
        if not why:
            accepted += 1
            open_adds += int(claim.drop is None)
            bids += claim.bid
        rows.append({"claim": i, "guard": "G2", "decision": "HOLD" if why else "FILE",
                     "reasons": why, "eligible_alternates": eligible})
    return rows


def cmd_recommend(a) -> int:
    x = build_inputs()
    lv = x["lv"]
    rec = streaming.recommend(x["active"], x["ir"], x["pool"], x["window"], x["m_dates"], x["gp"], x["cap"],
                              x["adds_used"], levers=lv, faab_left=x["faab_left"])
    names = {p.pid: p.name for p in x["active"] + x["ir"] + x["pool"]}
    plan = {"process": x["proc"].isoformat(), "period": x["period"], "matchup": x["matchup"], "cap": x["cap"],
            "gp": x["gp"], "adds_used": x["adds_used"], "faab_left": x["faab_left"], "window": x["window"],
            "ir_moves": [m.__dict__ for m in rec["ir_moves"]], "dropped": rec["dropped"],
            "claims": [c.__dict__ for c in rec["claims"]], "drop_slots": {str(k): v for k, v in x["slots"].items()}}
    con = db.connect()
    con.execute(SCHEMA)
    paused = (db.DB_PATH.parent / "PAUSE").exists()
    shadow = auto_shadow(x, rec, con, paused)
    plan["auto_shadow"] = shadow
    cur = con.execute("INSERT INTO claim_plan(created_at,process_date,levers_hash,levers,plan) VALUES (?,?,?,?,?)",
                      (db.now(), x["proc"].isoformat(), levers.snapshot_hash(lv), json.dumps(lv), json.dumps(plan)))
    con.commit()
    pid = cur.lastrowid
    if not rec["claims"] and not rec["ir_moves"] and a.quiet:
        return 0
    when = x["proc"].strftime("%a %b %d 12 PM ET")
    auto = lv["auto_claims"] == "on" and not paused
    safe = [row["claim"] for row in shadow if row["decision"] == "FILE"]
    held = {row["claim"]: row["reasons"] for row in shadow if row["decision"] == "HOLD"}
    if auto:
        for row in shadow:
            if row["claim"] in safe:
                rec["claims"][row["claim"] - 1].alternates = row["eligible_alternates"]
    filed = None
    filing_error = None
    if auto and safe:
        live = live_pending(x["team_id"], x["period"])
        if live:
            held.update({i: [f"{len(live)} claim(s) already pending -- not stacking"] for i in safe})
            safe = []
        else:
            con.execute("UPDATE claim_plan SET plan=? WHERE id=?", (json.dumps({**plan, "claims": [c.__dict__ for c in rec["claims"]]}), pid))
            con.commit()
            try:
                filed = file_claims(con, pid, set(safe), x["team_id"], auto=True)
            except RuntimeError as exc:
                filing_error = str(exc)
                filed = recorded_results(con, pid)
                held.update({i: [str(exc)] for i in safe})
    mode = "AUTO" if auto else ("PAUSED -- recommend only" if paused and lv["auto_claims"] == "on" else "RECOMMEND ONLY -- reply to confirm")
    print(f"Barchskitball claim plan #{pid} for the {when} waiver process ({mode}).")
    print(f"  matchup {x['matchup']}: games {x['gp']}/{x['cap']}, adds used {x['adds_used']}/7, FAAB ${x['faab_left']} left; "
          f"window {x['window'][0]} .. {x['window'][-1]}")
    for m in rec["ir_moves"]:
        print(f"  IR first: {m.__dict__}")
    if not rec["claims"]:
        print("  No claim clears the minimum gain -- hold.")
    for i, c in enumerate(rec["claims"], 1):
        alts = ", ".join(f"{names.get(p, p)} ({g:+.1f})" for p, g in c.alternates) or "none"
        drop = names.get(c.drop, c.drop) if c.drop else "nobody (open spot)"
        if auto and filed is not None and i in safe:
            line = [r for r in filed if r["claim"] == i]
            expected = 1 + len(c.alternates)
            tag = "FILED" if len(line) == expected and all(r.get("verified") for r in line) else "FILE FAILED / NOT VERIFIED"
        elif auto:
            tag = "NEEDS YOUR OK"
        else:
            row = shadow[i - 1]
            tag = "[auto would FILE]" if row["decision"] == "FILE" else "[auto would HOLD: " + "; ".join(row["reasons"]) + "]"
        print(f"  {i}. {tag + ' ' if tag else ''}ADD {names.get(c.add, c.add)}  DROP {drop}  bid ${c.bid}  "
              f"(+{c.gain:.1f} projected pts)  backups: {alts}")
        for w in held.get(i, []):
            print(f"       held: {w}")
    if auto and filed:
        print(f"  Verified pending: {sum(bool(r.get('verified')) for r in filed)} of {len(filed)} attempted claim(s). Reply 'cancel #{pid}' before 9 AM PT to pull only this plan's claims.")
    if auto and held:
        print(f"  Reply 'approve #{pid} " + ",".join(str(i) for i in held) + "' to file the held line(s).")
    expected = sum(1 + len(c.alternates) for i, c in enumerate(rec["claims"], 1) if i in safe)
    return int(auto and filed is not None and bool(filing_error or len(filed) != expected
                                                  or any(not r.get("verified") for r in filed)))


def claim_signature(x):
    items = x.get("items", [])
    return (next((i["playerId"] for i in items if i["type"] == "ADD"), None),
            next((i["playerId"] for i in items if i["type"] == "DROP"), None), x.get("bidAmount", 0))


def recorded_results(con, plan_id):
    row = con.execute("SELECT submit_result FROM claim_plan WHERE id=?", (plan_id,)).fetchone()
    return json.loads(row[0] or "[]") if row else []


def file_claims(con, plan_id: int, only: set | None, team_id: int, auto=False) -> list[dict]:
    """Fail closed; durable intent before each POST, exact pending-ID readback afterward.

    Unknown outcomes are never retried automatically. A local flock in main serializes CLI writers;
    ESPN/app clients cannot share that lock, so recheck pending immediately before each POST.
    """
    plan = json.loads(con.execute("SELECT plan FROM claim_plan WHERE id=?", (plan_id,)).fetchone()[0])
    selected = {i for i in range(1, len(plan["claims"]) + 1) if only is None or i in only}
    if not selected or (only is not None and selected != only):
        raise RuntimeError("empty or invalid claim selection")
    previous = recorded_results(con, plan_id)
    if selected & {r["claim"] for r in previous}:
        raise RuntimeError("selected line was already attempted; inspect ESPN before replanning")
    if (db.DB_PATH.parent / "PAUSE").exists():
        raise RuntimeError("PAUSE exists -- no claims sent")
    now = dt.datetime.now(ET)
    process = dt.datetime.fromisoformat(plan["process"])
    if process <= now or process.date() != now.date():
        raise RuntimeError("file only on the plan's process day before noon; re-plan")
    fresh = build_inputs()
    if fresh["team_id"] != team_id or fresh["period"] != plan["period"]:
        raise RuntimeError("team/scoring period changed -- re-plan")
    if fresh.get("first_tip") and now >= fresh["first_tip"]:
        raise RuntimeError("NBA games already started today -- human review required")
    if streaming.ir_locked(fresh["ir"]):
        raise RuntimeError("live IR roster lock -- clear IR and re-plan")
    if plan.get("ir_moves") or plan.get("dropped"):
        raise RuntimeError("plan depends on unexecuted IR moves -- clear IR and re-plan")
    lv = fresh["lv"]
    chosen = [line for i, line in enumerate(plan["claims"], 1) if i in selected]
    if len(chosen) > streaming.MATCHUP_ADD_LIMIT - fresh["adds_used"]:
        raise RuntimeError("matchup acquisition allowance changed -- re-plan")
    if sum(line["bid"] for line in chosen) > fresh["faab_left"]:
        raise RuntimeError("FAAB budget changed -- re-plan")
    if any(line["drop"] is None for line in chosen) and len(fresh["active"]) >= streaming.ACTIVE_LIMIT:
        raise RuntimeError("no open active roster spot -- re-plan")
    if auto and lv["auto_claims"] != "on":
        raise RuntimeError("automatic claims are not enabled")
    if auto:
        used = set()
        for pid, raw in con.execute("SELECT id, submit_result FROM claim_plan WHERE substr(process_date,1,10)=?", (process.date().isoformat(),)):
            attempts = json.loads(raw or "[]")
            if any(not r.get("verified") for r in attempts):
                raise RuntimeError("unresolved earlier filing outcome -- reconcile ESPN manually")
            used.update((pid, r["claim"]) for r in attempts)
        if len(used) + len(selected) > lv["max_drops_per_day"]:
            raise RuntimeError("daily attempted-line ceiling reached")
    by_pid = {p.pid: p for p in fresh["active"] + fresh["ir"] + fresh["pool"]}
    active_ids = {p.pid for p in fresh["active"]}
    pool_ids = {p.pid for p in fresh["pool"]}
    allowed = {r["pending_id"] for r in previous if r.get("pending_id")}
    results = list(previous)
    new = []
    for i, c in enumerate(plan["claims"], 1):
        if i not in selected:
            continue
        if c["drop"] is not None and c["drop"] not in active_ids:
            raise RuntimeError("drop no longer on active roster")
        for add in [c["add"]] + [p for p, _ in c.get("alternates", [])]:
            if add not in pool_ids:
                raise RuntimeError("add no longer available -- re-plan")
            if auto and streaming.auto_blockers(streaming.Claim(add, c["drop"], c["bid"], c["gain"]), by_pid, lv,
                                                our_players=fresh["active"] + fresh["ir"]):
                raise RuntimeError("fresh safety guard failed -- re-plan")
            if (db.DB_PATH.parent / "PAUSE").exists() or dt.datetime.now(ET) >= process:
                raise RuntimeError("paused or process deadline reached")
            before = live_pending(team_id, plan["period"])
            if any(x["id"] not in allowed for x in before):
                raise RuntimeError("unrecognized pending claims -- not stacking")
            r = {"claim": i, "add": add, "drop": c["drop"], "status": None, "verified": False}
            results.append(r); new.append(r)
            def save():
                con.execute("UPDATE claim_plan SET submitted_at=?, submit_result=? WHERE id=?",
                            (db.now(), json.dumps(results), plan_id))
                con.commit()
            save()  # a crash/timeout after this point must not silently retry
            try:
                status, body = espn.submit_claim(SEASON, LEAGUE, team_id, plan["period"], add, c["drop"],
                                                fresh["slots"].get(c["drop"]), c["bid"])
                r.update(status=status, body=body[:300]); save()
                after = live_pending(team_id, plan["period"])
                matches = [x for x in after if x["id"] not in {b["id"] for b in before}
                           and claim_signature(x) == (add, c["drop"], c["bid"])]
                if status == 200 and len(matches) == 1:
                    r.update(verified=True, pending_id=matches[0]["id"])
                    allowed.add(matches[0]["id"])
                save()
            except Exception as exc:
                r["error"] = str(exc); save()
                break
            if not r["verified"]:
                break
        if new and not new[-1]["verified"]:
            break
    return new


def cmd_cancel(a) -> int:
    lg = espn.league(SEASON, LEAGUE, ["mTeam"])
    me = next(t for t in lg["teams"] if espn.my_swid() in (t.get("owners") or []))
    live = live_pending(me["id"], lg["scoringPeriodId"])
    con = db.connect()
    con.execute(SCHEMA)
    owned = {r["pending_id"] for r in recorded_results(con, a.plan_id) if r.get("pending_id")}
    live = [x for x in live if x["id"] in owned]
    bad = 0
    for x in live:
        st, _ = espn.cancel_claim(SEASON, LEAGUE, me["id"], lg["scoringPeriodId"], x)
        bad += st != 200
    left = [x for x in live_pending(me["id"], lg["scoringPeriodId"]) if x["id"] in owned]
    print(f"cancelled {len(live) - bad} of {len(live)} pending claim(s); {len(left)} still pending")
    return 0 if not left else 1


def cmd_cap_shadow(a) -> int:
    """SHADOW ONLY: what the games-cap DP would start today vs what the live job starts. Logged, never sent."""
    x = build_inputs(today_mode=True)
    days = [d for d in x["window"] if d in set(x["m_dates"])]
    curves = [streaming.lineup_curve([(p.values.get(d, 0.0), p.elig) for p in x["active"]]) for d in days]
    if not curves:
        return 0
    k_dp = streaming.todays_starts(curves, x["gp"], x["cap"])
    counted_dp, plan = streaming.plan_cap(curves, x["gp"], x["cap"])
    k_all = sum(1 for i in range(1, len(curves[0])) if curves[0][i] > curves[0][i - 1] + 1e-9)
    plan_all = [sum(1 for i in range(1, len(c)) if c[i] > c[i - 1] + 1e-9) for c in curves]
    counted_all, gp = 0.0, x["gp"]
    for c, k in zip(curves, plan_all):           # "start everyone with a game", scored with the crossing-day rule
        if gp >= x["cap"]:
            break
        counted_all += c[k]
        gp += k
    con = db.connect()
    con.execute("CREATE TABLE IF NOT EXISTS cap_shadow (at TEXT, date TEXT, gp INTEGER, cap INTEGER, k_dp INTEGER, "
                "k_all INTEGER, plan_dp TEXT, counted_dp REAL, counted_all REAL)")
    con.execute("INSERT INTO cap_shadow VALUES (?,?,?,?,?,?,?,?,?)", (db.now(), days[0], x["gp"], x["cap"], k_dp, k_all,
                json.dumps(plan), round(counted_dp, 1), round(counted_all, 1)))
    con.commit()
    if not a.quiet or (k_dp != k_all and alert_key(con, f"capdiff:{days[0]}")):
        print(f"cap shadow {days[0]}: games {x['gp']}/{x['cap']}; DP would start {k_dp} today (live starts {k_all}); "
              f"projected counted pts rest of matchup DP {counted_dp:.1f} vs start-all {counted_all:.1f}. Shadow only, nothing sent.")
    return 0


def alert_key(con, key: str) -> bool:
    con.execute("CREATE TABLE IF NOT EXISTS alert_sent (key TEXT PRIMARY KEY, at TEXT)")
    if con.execute("SELECT 1 FROM alert_sent WHERE key=?", (key,)).fetchone():
        return False
    con.execute("INSERT INTO alert_sent VALUES (?,?)", (key, db.now()))
    con.commit()
    return True


def live_pending(team_id: int, period: int) -> list[dict]:
    """Our WAIVER claims still waiting to process. ESPN leaves the original claim's status as PENDING forever;
    once cancelled (CANCEL) or processed (PROCESS: EXECUTED / FAILED_*) a new row points at it via
    relatedTransactionId."""
    rows = {}
    for sp in range(max(1, period - 3), period + 1):
        for x in espn.league(SEASON, LEAGUE, ["mTransactions2"], scoringPeriodId=sp).get("transactions", []):
            if x["teamId"] == team_id and x["type"] == "WAIVER":
                rows[x["id"]] = x
    pending = espn.league(SEASON, LEAGUE, ["mPendingTransactions"]).get("pendingTransactions", [])
    for x in pending:
        if x.get("teamId") == team_id and x.get("type") == "WAIVER":
            rows[x["id"]] = {**x, "status": "PENDING", "executionType": "EXECUTE"}
    canc = {x.get("relatedTransactionId") for x in rows.values() if x.get("executionType") in ("CANCEL", "PROCESS")}
    return [x for x in rows.values() if x["status"] == "PENDING" and x.get("executionType") == "EXECUTE"
            and x["id"] not in canc]


def cmd_submit(a) -> int:
    con = db.connect()
    con.execute(SCHEMA)
    row = con.execute("SELECT plan, submitted_at FROM claim_plan WHERE id=?", (a.plan_id,)).fetchone()
    if not row:
        print(f"no plan #{a.plan_id}")
        return 2
    if row[1] and not a.only:
        print(f"plan #{a.plan_id} already submitted at {row[1]}")
        return 2
    plan = json.loads(row[0])
    if dt.datetime.fromisoformat(plan["process"]) <= dt.datetime.now(ET):
        print("that process has already run -- re-plan")
        return 2
    lg = espn.league(SEASON, LEAGUE, ["mTeam"])
    me = next(t for t in lg["teams"] if espn.my_swid() in (t.get("owners") or []))
    live = live_pending(me["id"], plan["period"])
    if live and not a.replace and not (row[1] and a.only):   # topping up a plan we already partly filed is fine
        print(f"{len(live)} claim(s) of ours are already pending -- refusing to stack. Re-run with --replace to cancel them first.")
        return 2
    if a.replace:
        owned = {r["pending_id"] for r in recorded_results(con, a.plan_id) if r.get("pending_id")}
        if any(x["id"] not in owned for x in live):
            raise RuntimeError("refusing to replace manual/other-session claims")
        for x in live:
            st, body = espn.cancel_claim(SEASON, LEAGUE, me["id"], plan["period"], x)
            if st != 200:
                raise RuntimeError("cancel failed -- no new claims sent")
        if live_pending(me["id"], plan["period"]):
            raise RuntimeError("cancel not verified -- no new claims sent")
    only = {int(i) for i in a.only.split(",")} if a.only else None
    results = file_claims(con, a.plan_id, only, me["id"])
    for r in results:
        print(f"  claim {r['claim']}: add {r['add']} -> HTTP {r['status']}")
    return 0 if results and all(r.get("verified") for r in results) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fbb.claims")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recommend")
    r.add_argument("--quiet", action="store_true")
    cs = sub.add_parser("cap-shadow")
    cs.add_argument("--quiet", action="store_true")
    s = sub.add_parser("submit")
    s.add_argument("plan_id", type=int)
    s.add_argument("--only")
    s.add_argument("--replace", action="store_true", help="cancel our other pending claims first")
    c = sub.add_parser("cancel", help="cancel verified pending claims filed by this plan only")
    c.add_argument("plan_id", type=int)
    a = ap.parse_args(argv)
    try:
        import fcntl
        with open(db.DB_PATH.parent / "claims.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return {"recommend": cmd_recommend, "submit": cmd_submit, "cap-shadow": cmd_cap_shadow,
                "cancel": cmd_cancel}[a.cmd](a)
    except (RuntimeError, BlockingIOError) as e:
        print(f"fbb claims: stopped safely: {e}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
