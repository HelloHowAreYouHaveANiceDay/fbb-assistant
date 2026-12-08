"""Replay a season for OUR team under a roster policy + lineup policy (stdlib).

    python3 research/streaming/sim.py --season 2025 --policy S --core-n 9 --min-gain 4

Policies (docs/streaming-prereg.md): B (actual rosters), BC (actual rosters, cap-aware lineups), A (draft roster,
hold), S (greedy streaming), SC (streaming + cap-aware lineups and claim valuation).
The claim/IR/lineup decisions are made by fbb.streaming (the production functions); this file only feeds
them point-in-time inputs and scores the outcome with actual box-score points under ESPN's games-cap rule.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import pickle
import sys
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from data import ET, OUR_TEAM, SLOT_COUNTS, Season, connect  # noqa: E402
from reconstruct import Rosters  # noqa: E402
from fbb import streaming as st  # noqa: E402
from fbb.lineup import Man, optimise  # noqa: E402

PROCESS_WEEKDAYS = {1, 4, 6}     # Tue, Fri, Sun (Mon = 0)
WAIVER_MS = 48 * 3600 * 1000
NO_SHOW_TEAM_GAMES = 3     # his team has played >= 3 games and he none: not available (unsigned / long-term out)
PROTECT_NEW_GAMES = 5      # a man with no projection (no box-score history) can't be dropped before 5 games
BENCH, IR = 12, 13


class Ctx:
    """Season data shared by every policy run."""

    def __init__(self, season: int, max_date: str | None = None, last_matchup: int | None = None):
        con = connect()
        self.S = S = Season(con, season, max_date)
        self.P = pickle.loads((HERE / "out" / f"proj_{season}.pkl").read_bytes())
        self.R = Rosters(S)
        self.prev_players = set(Season(con, season - 1).names)   # had a box-score row last season
        self.season = season
        md = S.matchup_days()
        ours = {}
        for m in S.matchups["schedule"]:
            for side, other in (("home", "away"), ("away", "home")):
                s, o = m.get(side), m.get(other)
                if s and s["teamId"] == OUR_TEAM:
                    ours[m["matchupPeriodId"]] = {
                        "home": side == "home", "playoff": m.get("playoffTierType", "NONE") != "NONE",
                        "opp": o["teamId"] if o else None, "opp_total": o.get("totalPoints") if o else None,
                        "our_total": s.get("totalPoints"), "winner": m.get("winner"), "side": side}
        if last_matchup:
            ours = {k: v for k, v in ours.items() if k <= last_matchup}
        self.ours = ours
        self.mdays = {mp: md[mp] for mp in ours}
        self.sp_mp = {sp: mp for mp, sps in self.mdays.items() for sp in sps}
        self.caps = {mp: st.matchup_cap(sum(1 for sp in sps if S.date(sp) in S.first_tip)) for mp, sps in self.mdays.items()}
        self.sps = sorted(self.sp_mp)
        self.draft = [i["playerId"] for t in S.tx if t.get("type") == "DRAFT" and t.get("status") == "EXECUTED"
                      for i in t["items"] if i["toTeamId"] == OUR_TEAM]
        # reality: who added whom at each process (for contested claims) and every drop time
        self.real_adds = defaultdict(set)          # process date -> pids added by OTHER teams
        for ts, team, pid, x in self.R.adds():
            if team != OUR_TEAM and x["src"] in ("WAIVER", "FREEAGENT"):
                self.real_adds[dt.datetime.fromtimestamp(ts / 1000, ET).date().isoformat()].add(pid)
        self.real_drops = defaultdict(list)        # pid -> [ms]
        for ts, team, pid in self.R.drops():
            self.real_drops[pid].append(ts)
        self._status_cache = {}
        self._played = defaultdict(list)
        for (pid, d) in S.fp:
            self._played[pid].append(d)
        for v in self._played.values():
            v.sort()

    def proxy_owned(self, date):
        if not hasattr(self, "_ownership"):
            self._ownership = {}
        if date not in self._ownership:
            sums, counts = defaultdict(float), defaultdict(int)
            for (pid, d), fp in self.S.fp.items():
                if d < date:
                    sums[pid] += fp
                    counts[pid] += 1
            ranked = sorted(counts, key=lambda pid: (-sums[pid] / counts[pid], pid))
            self._ownership[date] = set(ranked[:int(len(ranked) * 0.4)])
        return self._ownership[date]

    def n_played(self, pid: int, date: str) -> int:
        import bisect
        return bisect.bisect_left(self._played.get(pid, []), date)

    # ---- injury status, point-in-time ----
    def status(self, pid: int, team: int | None, date: str) -> str | None:
        """Latest 5PM-report status for him from the report of `date` back over his team's last game day."""
        key = (pid, team, date)
        if key in self._status_cache:
            return self._status_cache[key]
        S, out = self.S, None
        d = dt.date.fromisoformat(date)
        for back in range(0, 6):
            ds = (d - dt.timedelta(days=back)).isoformat()
            s = S.inj.get(ds, {}).get(pid)
            if s:
                out = s
                break
            if team is not None and ds in S.team_games.get(team, {}):
                break                               # his team played that day and he wasn't listed
        self._status_cache[key] = out
        return out

    def ir_eligible(self, pid, team, date) -> bool:
        return self.status(pid, team, date) == "Out"


def noon_ms(date: str) -> int:
    return int(dt.datetime.combine(dt.date.fromisoformat(date), dt.time(12, 0), ET).timestamp() * 1000)


def make_player(C: Ctx, pid: int, D: str, days: list[str], report_date: str, today_report: bool = False) -> st.Player | None:
    rec = C.P.get(D, {}).get(pid)
    elig = C.S.elig.get(pid)
    if not elig:
        return None
    rate, missed, team, vals = rec if rec else (None, 0, None, {})
    status = C.status(pid, team, report_date)
    # did he miss his team's last game before D? / has he not played at all this season yet?
    tg = sorted(x for x in C.S.team_games.get(team, {}) if x < D) if team is not None else []
    missed_last = bool(tg) and (pid, tg[-1]) not in C.S.fp
    n_played = C.n_played(pid, D)
    no_show = len(tg) >= NO_SHOW_TEAM_GAMES and n_played == 0
    out = {}
    for d in days:
        v = vals.get(d)
        if v is None:
            continue
        if today_report and d == D:
            v = v * st.availability(status)
        elif status == "Out" and missed_last:
            v = 0.0
        if no_show and not (today_report and d == D and status not in ("Out",) and status is not None):
            v = 0.0
        out[d] = v
    return st.Player(pid=pid, name=C.S.names.get(pid, str(pid)), elig=elig, ros=rate if rate is not None else 0.0,
                     values=out, injury="OUT" if status == "Out" else (status if status not in (None, "Available") else None),
                     owned=100.0 if pid in C.proxy_owned(D) else 0.0, espn_ros=rate or 0.0,
                     droppable=pid in C.prev_players or n_played >= PROTECT_NEW_GAMES)


def games_in(C: Ctx, team, start: dt.date, n: int) -> int:
    if team is None:
        return 0
    g = C.S.team_games.get(team, {})
    return sum(1 for i in range(n) if (start + dt.timedelta(days=i)).isoformat() in g)


def run(C: Ctx, policy: str, levers: dict | None = None, season_add_cap: int | None = None) -> dict:
    S = C.S
    streams = policy in ("S", "SC", "G", "Gcap", "G2", "H")
    guarded = policy in ("G", "Gcap", "G2")
    process_number = 0
    cap_lineup = policy in ("BC", "SC")
    params = st.levers_of(levers)
    params["cap_planning"] = policy in ("SC", "Gcap")
    active, ir = list(C.draft), []
    our_drops: dict[int, int] = {}
    res = {mp: {"pts": 0.0, "gp": 0, "adds": 0, "failed": 0, "forced_drops": 0, "ir_locked_processes": 0}
           for mp in C.mdays}
    log = []
    season_adds = 0
    for sp in C.sps:
        D = S.date(sp)
        Dd = dt.date.fromisoformat(D)
        mp = C.sp_mp[sp]
        r = res[mp]
        cap = C.caps[mp]
        mdates = [S.date(x) for x in C.mdays[mp] if x >= sp]
        if policy in ("B", "BC"):
            ents = S.daily.get(sp, {}).get(OUR_TEAM, {}).get("entries", [])
            active = [e["pid"] for e in ents if e["slot"] != IR]
            ir = [e["pid"] for e in ents if e["slot"] == IR]
            # IR roster lock under the actual roster: at a process, an IR man who isn't IR-eligible blocks claims
            if Dd.weekday() in PROCESS_WEEKDAYS:
                prev = S.daily.get(sp - 1, {}).get(OUR_TEAM, {}).get("entries", [])
                prev_d = S.date(sp - 1)
                if any(not C.ir_eligible(e["pid"], (C.P.get(D, {}).get(e["pid"]) or (0, 0, None))[2], prev_d)
                       for e in prev if e["slot"] == IR):
                    r["ir_locked_processes"] += 1
        else:
            # ---- noon process ----
            if streams and Dd.weekday() in PROCESS_WEEKDAYS and (season_add_cap is None or season_adds < season_add_cap):
                process_number += 1
                if policy == "H" and process_number % 2 == 0:
                    continue_process = True
                else:
                    continue_process = False
                rep = (Dd - dt.timedelta(days=1)).isoformat()
                t_noon = noon_ms(D)
                tip = S.first_tip.get(D)
                start = Dd if (tip is None or tip.hour >= 12) else Dd + dt.timedelta(days=1)
                nxt = Dd + dt.timedelta(days=1)
                while nxt.weekday() not in PROCESS_WEEKDAYS:
                    nxt += dt.timedelta(days=1)
                horizon = [(start + dt.timedelta(days=i)).isoformat() for i in range((nxt - start).days)]
                window = sorted(set(horizon) | ({d for d in mdates if d >= start.isoformat()} if params["cap_planning"] else set()))
                mk = lambda pid: make_player(C, pid, D, window, rep)  # noqa: E731
                A = [p for p in map(mk, active) if p]
                I = [p for p in map(mk, ir) if p]
                mv = st.ir_moves(A, I, params)
                if guarded and any(m.kind == "drop" for m in mv):
                    mv = []
                A, I, dropped = st.apply_ir_moves(A, I, mv)
                for pid in dropped:
                    our_drops[pid] = t_noon
                    r["forced_drops"] += 1
                    log.append({"date": D, "drop": pid, "drop_name": S.names.get(pid),
                                "add": None, "add_name": "IR housekeeping (no waiver add)",
                                "status": "FORCED_IR_DROP", "roster": [p.pid for p in A + I]})
                others = C.R.at(t_noon)
                taken = set().union(*[v for k, v in others.items() if k != OUR_TEAM]) if others else set()
                mine = {p.pid for p in A + I}
                excluded: set = set()
                if st.ir_locked(I):
                    r["ir_locked_processes"] += 1
                queue = None
                auto_lines = 0
                for _ in range(12):
                    if continue_process:
                        break
                    if r["adds"] >= st.MATCHUP_ADD_LIMIT or (season_add_cap is not None and season_adds >= season_add_cap):
                        break
                    pool = []
                    for pid in C.P.get(D, {}):
                        if pid in taken or pid in mine or pid in excluded:
                            continue
                        if any(t_noon - WAIVER_MS < ts <= t_noon for ts in C.real_drops.get(pid, ())):
                            continue
                        if not st.claimable(pid, our_drops, t_noon, params):
                            continue
                        if (C.P[D][pid][0]) is None:
                            continue                         # no projection: not a claim target
                        p = mk(pid)
                        if p and any(v > 0 for v in p.values.values()):
                            pool.append(p)
                    after = start + dt.timedelta(days=len(horizon))
                    for p in A:
                        p.games14 = games_in(C, (C.P.get(D, {}).get(p.pid) or (0, 0, None))[2], after, 14)
                    gp_so_far = r["gp"]
                    if guarded:
                        if queue is None:
                            queue = st.recommend_claims(A, I, pool, window, mdates, gp_so_far, cap,
                                                       st.MATCHUP_ADD_LIMIT - r["adds"], params)
                        claims = queue
                    else:
                        claims = st.recommend_claims(A, I, pool, window, mdates, gp_so_far, cap,
                                                     st.MATCHUP_ADD_LIMIT - r["adds"], params, max_claims=1)
                    if not claims:
                        break
                    c = claims.pop(0)
                    by_pid = {p.pid: p for p in A + I + pool}
                    guard = (lambda c: st.legacy_auto_blockers(c, by_pid, params)) if policy in ("G", "Gcap") or params.get("legacy_diagnostics") else (lambda c: st.auto_blockers(c, by_pid, params, our_players=A + I))
                    why = guard(c)
                    if guarded and c.drop is not None and c.drop not in {p.pid for p in A}:
                        why.append("depends on unfiled prior line")
                    if guarded and auto_lines >= params.get("max_drops_per_day", 2):
                        break
                    if guarded and why:
                        log.append({"date": D, "add": c.add, "drop": c.drop, "status": "HELD", "reasons": why})
                        continue
                    if guarded:
                        auto_lines += 1
                    if guarded and c.add in C.real_adds.get(D, ()):
                        backups = [pid for pid, gain in c.alternates if pid not in C.real_adds.get(D, ())
                                   and not guard(st.Claim(pid, c.drop, c.bid, gain))]
                        if backups:
                            c.add = backups[0]
                    if c.add in C.real_adds.get(D, ()):
                        r["failed"] += 1
                        excluded.add(c.add)
                        log.append({"date": D, "add": c.add, "drop": c.drop, "status": "FAILED_CONTESTED", "gain": c.gain})
                        continue
                    x = next(p for p in pool if p.pid == c.add)
                    if c.drop is not None:
                        A = [p for p in A if p.pid != c.drop]
                        our_drops[c.drop] = t_noon
                    A.append(x)
                    mine.add(x.pid)
                    r["adds"] += 1
                    season_adds += 1
                    log.append({"date": D, "add": c.add, "add_name": x.name, "drop": c.drop,
                                "drop_name": S.names.get(c.drop), "status": "EXECUTED", "gain": c.gain,
                                "blockers": why, "roster": [p.pid for p in A + I]})
                active, ir = [p.pid for p in A], [p.pid for p in I]
            # ---- daily IR management with today's 5PM report ----
            if policy != "B":
                A = [p for p in (make_player(C, pid, D, [D], D, True) for pid in active) if p]
                I = [p for p in (make_player(C, pid, D, [D], D, True) for pid in ir) if p]
                mv = st.ir_moves(A, I, params)
                if guarded and any(m.kind == "drop" for m in mv):
                    mv = []
                A, I, dropped = st.apply_ir_moves(A, I, mv)
                for pid in dropped:
                    our_drops[pid] = noon_ms(D)
                    r["forced_drops"] += 1
                    log.append({"date": D, "drop": pid, "drop_name": S.names.get(pid),
                                "add": None, "add_name": "IR housekeeping (no waiver add)",
                                "status": "FORCED_IR_DROP", "roster": [p.pid for p in A + I]})
                active, ir = [p.pid for p in A], [p.pid for p in I]
        # ---- lineup ----
        if r["gp"] >= cap:
            continue                                 # the day starts at/over the cap: nothing counts
        if cap_lineup:
            days = mdates
            men = [make_player(C, pid, D, days, D, True) for pid in active]
            men = [m for m in men if m]
            curves = [st.lineup_curve([(m.values.get(d, 0.0), m.elig) for m in men]) for d in days]
            k = st.todays_starts(curves, r["gp"], cap)
            _, assign = st.best_k_lineup([(m.pid, m.values.get(D, 0.0), m.elig) for m in men], k)
            starters = set(assign)
        else:
            men = []
            for pid in active:
                m = make_player(C, pid, D, [D], D, True)
                if m:
                    men.append(Man(pid=pid, name=m.name, slot=BENCH, eligible=m.elig, locked=False,
                                   value=max(m.values.get(D, 0.0), 0.0)))
            tgt = optimise(men, SLOT_COUNTS)
            starters = {pid for pid, s in tgt.items() if s not in (BENCH, IR)}
        played = [S.fp[(pid, D)] for pid in starters if (pid, D) in S.fp]
        r["pts"] += sum(played)
        r["gp"] += len(played)
    return {"policy": policy, "matchups": res, "log": log, "season_adds": season_adds}


def actual_lineup_check(C: Ctx) -> dict:
    """Score our REAL ESPN lineups (daily truth slots) with box scores + the cap rule, vs ESPN's totals."""
    S = C.S
    out = {}
    for mp, sps in C.mdays.items():
        gp, pts = 0, 0.0
        for sp in sps:
            if gp >= C.caps[mp]:
                continue
            ents = S.daily.get(sp, {}).get(OUR_TEAM, {}).get("entries", [])
            pl = [S.fp[(e["pid"], S.date(sp))] for e in ents if e["slot"] not in (BENCH, IR) and (e["pid"], S.date(sp)) in S.fp]
            pts += sum(pl)
            gp += len(pl)
        o = C.ours[mp]
        bonus = (15 if o["playoff"] else 10) if o["home"] else 0
        out[mp] = {"box": round(pts, 1), "espn": (o["our_total"] or 0) - bonus, "gp": gp}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--policy", default="B")
    ap.add_argument("--core-n", type=int, default=9)
    ap.add_argument("--min-gain", type=float, default=4.0)
    ap.add_argument("--max-date")
    ap.add_argument("--last-matchup", type=int)
    a = ap.parse_args()
    C = Ctx(a.season, a.max_date, a.last_matchup)
    out = run(C, a.policy, {"protect_top_n": a.core_n, "min_gain": a.min_gain})
    tot = sum(m["pts"] for m in out["matchups"].values())
    print(json.dumps({"total": round(tot, 1), "adds": out["season_adds"],
                      "failed": sum(m["failed"] for m in out["matchups"].values())}))


if __name__ == "__main__":
    main()
