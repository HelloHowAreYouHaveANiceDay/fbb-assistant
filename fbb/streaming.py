"""Streaming (automatic add/drop) recommendations for Barchskitball -- PURE functions, no I/O.

Not wired into cron and it sends nothing: callers get a list of recommended moves and decide.
Method and backtest: docs/streaming.md (research/streaming/ replays seasons through these same functions).

League rules encoded here (verified in docs/streaming.md):
- 8 starting slots per day (PG, SG, SF, PF, C, G, SG/SF, PF/C); 12 active + 2 IR.
- Games-played cap per matchup = floor(32/7 x NBA game days in the matchup). A day that STARTS below
  the cap counts in full (even past it); from the first day that starts at/over the cap nothing counts.
- Claims process Tue/Fri/Sun 12:00 ET and a noon add plays the same day (unless a game tipped before noon).
- At most 7 acquisitions per matchup; minimum bid $0 (2027).
- IR roster lock: while a man on IR is no longer IR-eligible (ESPN status not OUT) no roster move
  (claims included) goes through, so IR is fixed BEFORE any claim.
"""
from __future__ import annotations

import math

import math
from dataclasses import dataclass, field

START_SLOTS = (0, 1, 2, 3, 4, 5, 7, 9)
N_START = len(START_SLOTS)
GP_PER_DAY = 32 / 7
ACTIVE_LIMIT = 12
IR_SLOTS = 2
MATCHUP_ADD_LIMIT = 7
IR_ELIGIBLE = {"OUT", "INJURY_RESERVE", "SUSPENSION"}


@dataclass
class Player:
    pid: int
    name: str
    elig: list[int]
    ros: float                                   # healthy per-game projection (asset value)
    values: dict = field(default_factory=dict)   # date -> projected points (availability applied; 0/absent = no game)
    games14: int = 0                             # his team's games in the 14 days after the claim horizon
    droppable: bool = True                       # False for ESPN undroppables
    injury: str | None = None                    # ESPN injuryStatus (OUT, DAY_TO_DAY, ...)
    on_ir: bool = False
    owned: float = 0.0                           # ESPN % rostered across leagues (demand proxy)
    espn_ros: float = 0.0                        # ESPN's season projection, pts/game (second opinion; 0 = none)


# Tunables, named after the planner levers (design PR #3, fbb/levers.py -- not imported: it isn't on main).
# Every public function takes ONE `levers` dict; missing keys fall back to these defaults, so the dict
# from fbb.levers.load() can be passed straight in later.
DEFAULT_LEVERS = {
    "protect_top_n": 9,          # top-N of our roster by ROS rate are never dropped
    "min_gain": 4.0,             # projected points an add must net over its window
    "ros_weight": 0.5,           # asset cost of a drop = max(0, ros_drop - ros_add) x games14_drop x ros_weight
    "churn_cost": 0.0,           # flat projected-points cost charged per add
    "reserve_adds": 0,           # acquisitions of the matchup's 7 held back for later in the week
    "max_adds_per_window": 7,    # claims filed per waiver process
    "candidate_n": 30,           # FAs evaluated per process (by own projected window points)
    "readd_cooldown_days": 2,    # don't re-claim a man we dropped within N days (ESPN waiver = 48 h)
    "faab_mode": "min",          # "min": always bid the league minimum ($0 in 2027)
    "min_bid": 0,
    "auto_protect_top_n": 11,     # G2 automatic filter; tuned on 2025 only (independent of recommendation core)
    "auto_drop_max_owned": 100.0,  # auto-submit never drops a man rostered in more than this % of ESPN leagues
    "auto_max_ros_downgrade": 0.0,  # ...nor one projecting more pts/game (rest of season) than the add
    "cap_planning": True,        # value windows / plan lineups with the games-cap DP
    "cap_safety_games": 0,       # plan as if the cap were this many games lower
    "p_play_healthy": 1.0,       # availability multipliers by ESPN/NBA status for TODAY's value
    "p_play_dtd": 0.75,
    "p_play_out": 0.0,
    "backups": 2,                # alternates listed per claim (same drop; first that succeeds wins)
}


def levers_of(levers: dict | None) -> dict:
    out = dict(DEFAULT_LEVERS)
    out.update(levers or {})
    return out


def availability(status: str | None, levers: dict | None = None) -> float:
    lv = levers_of(levers)
    s = (status or "").upper()
    if s in ("OUT", "SUSPENSION", "INJURY_RESERVE"):
        return lv["p_play_out"]
    if s in ("DAY_TO_DAY", "QUESTIONABLE", "DOUBTFUL"):
        return lv["p_play_dtd"]
    return lv["p_play_healthy"]


def claimable(pid: int, our_drops_ms: dict, now_ms: int, levers: dict | None = None) -> bool:
    """False while a man we dropped is inside the re-add cooldown."""
    t = our_drops_ms.get(pid)
    return t is None or now_ms - t >= levers_of(levers)["readd_cooldown_days"] * 86400000


def bid_for(claim_gain: float, faab_left: int, levers: dict | None = None) -> int:
    lv = levers_of(levers)
    if lv["faab_mode"] == "min":
        return min(lv["min_bid"], faab_left)
    raise ValueError(f"unknown faab_mode {lv['faab_mode']}")


@dataclass
class Claim:
    add: int
    drop: int | None
    bid: int
    gain: float
    alternates: list = field(default_factory=list)   # [(add_pid, gain)] backups with the same drop


@dataclass
class Move:
    kind: str                  # "to_ir" | "from_ir" | "drop"
    pid: int
    reason: str = ""


# ---------------------------------------------------------------- lineups
def _mask(elig) -> int:
    m = 0
    for i, s in enumerate(START_SLOTS):
        if s in elig:
            m |= 1 << i
    return m


def lineup_curve(men: list[tuple[float, list[int]]]) -> list[float]:
    """best[k] = max projected total using at most k starters (k = 0..8), slot-legal."""
    best = {0: 0.0}
    for v, elig in sorted(men, key=lambda m: -m[0]):
        if v <= 0:
            continue
        em = _mask(elig)
        if not em:
            continue
        new = dict(best)
        for mask, val in best.items():
            free = em & ~mask
            nv = val + v
            while free:
                b = free & -free
                nm = mask | b
                if nv > new.get(nm, -1.0):
                    new[nm] = nv
                free ^= b
        best = new
    curve = [0.0] * (N_START + 1)
    for mask, val in best.items():
        k = bin(mask).count("1")
        if val > curve[k]:
            curve[k] = val
    for k in range(1, N_START + 1):
        curve[k] = max(curve[k], curve[k - 1])
    return curve


def best_k_lineup(men: list[tuple[int, float, list[int]]], k: int = N_START) -> tuple[float, dict]:
    """(total, {pid: slot}) using at most k starters. men = [(pid, value, elig)]."""
    order = [m for m in sorted(men, key=lambda m: -m[1]) if m[1] > 0 and _mask(m[2])]
    best = {0: (0.0, ())}
    for pid, v, elig in order:
        em = _mask(elig)
        new = dict(best)
        for mask, (val, picks) in best.items():
            if bin(mask).count("1") >= k:
                continue
            free = em & ~mask
            while free:
                b = free & -free
                nm = mask | b
                if val + v > new.get(nm, (-1.0,))[0]:
                    new[nm] = (val + v, picks + ((pid, b),))
                free ^= b
        best = new
    val, picks = max(best.values(), key=lambda t: t[0])
    return val, {pid: START_SLOTS[b.bit_length() - 1] for pid, b in picks}


# ---------------------------------------------------------------- games cap
def matchup_cap(n_game_days: int, per_day: float = GP_PER_DAY) -> int:
    return math.floor(per_day * n_game_days + 1e-9)


def plan_cap(curves: list[list[float]], gp_so_far: int, cap: int | None) -> tuple[float, list[int]]:
    """Choose k_d (starts used) per remaining day to maximise counted points.

    A day that starts below the cap counts in full; once the day starts at/over the cap, nothing counts.
    Starts are assumed to be games (a projected man plays). Returns (value, [k per day]).
    """
    if cap is None:
        return sum(c[-1] for c in curves), [len(c) - 1 for c in curves]
    memo: dict = {}

    def go(i: int, g: int):
        if i == len(curves) or g >= cap:
            return 0.0, ()
        key = (i, g)
        if key in memo:
            return memo[key]
        best = (-1.0, ())
        c = curves[i]
        for k in range(len(c)):
            if k > 0 and c[k] <= c[k - 1] + 1e-9:
                continue                     # an extra start that adds nothing only burns cap
            v, ks = go(i + 1, g + k)
            v += c[k]
            if v > best[0] + 1e-9:
                best = (v, (k,) + ks)
        memo[key] = best
        return best

    v, ks = go(0, gp_so_far)
    ks = list(ks) + [0] * (len(curves) - len(ks))
    return v, ks


def todays_starts(curves: list[list[float]], gp_so_far: int, cap: int | None) -> int:
    """How many of today's best starts to use (curves[0] = today, then the rest of the matchup)."""
    return plan_cap(curves, gp_so_far, cap)[1][0] if curves else N_START


# ---------------------------------------------------------------- IR management
def ir_moves(active: list[Player], ir: list[Player], levers: dict | None = None) -> list[Move]:
    """Moves that clear the IR roster lock and use free IR slots.

    1. Every IR man who is no longer IR-eligible must come back. He takes a free active spot, else swaps
       with an IR-eligible active man, else the lowest-ROS droppable non-core man (him included) is dropped.
    2. IR-eligible active men go to free IR slots (highest ROS first).
    """
    moves: list[Move] = []
    act = list(active)
    irl = list(ir)
    core = _core(act + irl, levers_of(levers)["protect_top_n"])
    for p in [p for p in irl if (p.injury or "") not in IR_ELIGIBLE]:
        irl.remove(p)
        if len(act) < ACTIVE_LIMIT:
            act.append(p)
            moves.append(Move("from_ir", p.pid, "no longer IR-eligible"))
            continue
        swap = sorted([q for q in act if (q.injury or "") in IR_ELIGIBLE], key=lambda q: -q.ros)
        if swap:
            q = swap[0]
            act.remove(q); irl.append(q); act.append(p)
            moves += [Move("to_ir", q.pid, "swap for returning IR man"), Move("from_ir", p.pid, "no longer IR-eligible")]
            continue
        cands = sorted([q for q in act + [p] if q.droppable and q.pid not in core], key=lambda q: asset(q))
        if not cands:
            cands = sorted([q for q in act + [p] if q.droppable], key=lambda q: asset(q))
        d = cands[0]
        if d is p:
            moves.append(Move("drop", p.pid, "returning IR man is the weakest asset"))
        else:
            act.remove(d); act.append(p)
            moves += [Move("drop", d.pid, "make room for returning IR man"), Move("from_ir", p.pid, "no longer IR-eligible")]
    for p in sorted([p for p in act if (p.injury or "") in IR_ELIGIBLE], key=lambda q: -q.ros):
        if len(irl) >= IR_SLOTS:
            break
        act.remove(p); irl.append(p)
        moves.append(Move("to_ir", p.pid, f"{p.injury}: free IR slot"))
    return moves


def apply_ir_moves(active: list[Player], ir: list[Player], moves: list[Move]) -> tuple[list[Player], list[Player], list[int]]:
    act, irl, dropped = list(active), list(ir), []
    by = {p.pid: p for p in act + irl}
    for m in moves:
        p = by[m.pid]
        if m.kind == "to_ir":
            act.remove(p); irl.append(p)
        elif m.kind == "from_ir":
            irl.remove(p); act.append(p)
        else:
            (act if p in act else irl).remove(p)
            dropped.append(p.pid)
    return act, irl, dropped


def ir_locked(ir: list[Player]) -> bool:
    return any((p.injury or "") not in IR_ELIGIBLE for p in ir)


# ---------------------------------------------------------------- claims
def asset(p: Player) -> float:
    """Value used to PROTECT a man from drops: the higher of our model and ESPN's projection, so a man our
    box-score model under-rates (few games this season, just back from injury) stays protected."""
    return max(p.ros, p.espn_ros)


def _core(players: list[Player], n: int) -> set:
    return {p.pid for p in sorted(players, key=lambda p: -asset(p))[:n]}


def window_value(active: list[Player], window: list[str], matchup_days: set, gp_so_far: int, cap: int | None) -> float:
    """Projected counted points over `window` dates. Days inside the current matchup go through the cap DP
    (when cap is not None); the others are summed uncapped."""
    curves_in, out = [], 0.0
    for d in window:
        c = lineup_curve([(p.values.get(d, 0.0), p.elig) for p in active])
        if cap is not None and d in matchup_days:
            curves_in.append(c)
        else:
            out += c[-1]
    if curves_in:
        out += plan_cap(curves_in, gp_so_far, cap)[0]
    return out


def recommend_claims(active: list[Player], ir: list[Player], pool: list[Player], window: list[str],
                     matchup_days: list[str] | set, gp_so_far: int, cap: int | None, adds_left: int,
                     levers: dict | None = None, max_claims: int | None = None, faab_left: int = 40) -> list[Claim]:
    """Ranked claims for the next waiver process.

    active / ir: our roster AFTER the IR moves (call ir_moves first: with the IR lock on, a claim filed
    while an ineligible man sits on IR fails). pool: claimable free agents. window: dates from the claim's
    first playable day; with cap_planning the rest of the current matchup is included so the cap DP sees it.
    Greedy: best (add, drop) by net gain; repeat on the updated roster while gain > min_gain.
    """
    lv = levers_of(levers)
    adds_left = min(adds_left - lv["reserve_adds"], lv["max_adds_per_window"])
    if ir_locked(ir) or adds_left <= 0:
        return []
    mdays = set(matchup_days)
    cap_eff = None if (cap is None or not lv["cap_planning"]) else max(0, cap - lv["cap_safety_games"])
    roster = list(active)
    taken: set = set()
    claims: list[Claim] = []
    limit = min(adds_left, max_claims if max_claims is not None else adds_left)
    while len(claims) < limit:
        base = window_value(roster, window, mdays, gp_so_far, cap_eff)
        core = _core(roster + ir, lv["protect_top_n"])
        drops: list = [p for p in roster if p.droppable and p.pid not in core]
        if len(roster) < ACTIVE_LIMIT:
            drops = [None] + drops
        cands = [x for x in pool if x.pid not in taken]
        cands.sort(key=lambda x: -sum(x.values.get(d, 0.0) for d in window))
        cands = cands[:lv["candidate_n"]]
        scored = []
        for x in cands:
            own = sum(x.values.get(d, 0.0) for d in window)
            if own <= lv["min_gain"]:
                break
            for y in drops:
                rest = roster if y is None else [p for p in roster if p.pid != y.pid]
                gain = window_value(rest + [x], window, mdays, gp_so_far, cap_eff) - base - lv["churn_cost"]
                if y is not None:
                    gain -= max(0.0, y.ros - x.ros) * y.games14 * lv["ros_weight"]
                scored.append((gain, x, y))
        if not scored:
            break
        # ties (common: the drop candidates are all bench men) -> drop the weakest asset, add the best one
        scored.sort(key=lambda t: (-round(t[0], 6), asset(t[2]) if t[2] is not None else -1.0, -t[1].ros))
        gain, x, y = scored[0]
        if gain <= lv["min_gain"]:
            break
        alts = [(x2.pid, round(g2, 2)) for g2, x2, y2 in scored[1:]
                if (y2 is y or (y2 and y and y2.pid == y.pid)) and x2.pid != x.pid and g2 > lv["min_gain"]][:lv["backups"]]
        claims.append(Claim(add=x.pid, drop=None if y is None else y.pid, bid=bid_for(gain, faab_left, lv),
                            gain=round(gain, 2), alternates=alts))
        taken.add(x.pid)
        roster = [p for p in roster if y is None or p.pid != y.pid] + [x]
    return claims


def legacy_auto_blockers(claim: "Claim", roster: dict, levers: dict | None = None) -> list[str]:
    """Why this claim must NOT be auto-submitted (empty list = safe). roster: pid -> Player (ours + pool).
    Guards the failure libo named: dropping a strong man who is briefly out or idle, whom another team
    claims the moment he clears waivers."""
    lv = levers_of(levers)
    why = []
    y = roster.get(claim.drop) if claim.drop else None
    x = roster.get(claim.add)
    if x is None or not math.isfinite(x.ros) or not math.isfinite(x.espn_ros) or x.ros < 0.01:
        why.append("add missing a valid rest-of-season projection")
    if y is None:
        return why if claim.drop is None else why + ["drop not on our roster"]
    if not y.droppable:
        why.append("drop is undroppable")
    if not all(math.isfinite(v) for v in (y.ros, y.owned, y.espn_ros)):
        why.append("drop has missing/non-finite safety data")
    if y.owned > lv["auto_drop_max_owned"]:
        why.append(f"{y.name} is {y.owned:.0f}% rostered across ESPN (> {lv['auto_drop_max_owned']}%)")
    if (y.injury or "ACTIVE") not in ("ACTIVE", "NORMAL", ""):
        why.append(f"{y.name} is {y.injury} -- injured men get a human look")
    if x is not None and y.ros > x.ros + lv["auto_max_ros_downgrade"]:
        why.append(f"{y.name} projects {y.ros:.1f}/g vs {x.name} {x.ros:.1f}/g rest of season")
    if x is not None and y.espn_ros > x.espn_ros + lv["auto_max_ros_downgrade"]:
        why.append(f"ESPN projects {y.name} {y.espn_ros:.1f}/g vs {x.name} {x.espn_ros:.1f}/g")
    if x is not None and x.ros < 0.01:
        why.append(f"{x.name} has no rest-of-season projection")
    return why


def auto_blockers(claim: Claim, roster: dict, levers: dict | None = None,
                  *, our_players: list[Player] | None = None) -> list[str]:
    """G2 bad-drop filter. Explicit OUR roster is required, never rank the FA pool.

    No ROS downgrade rule: streaming can exchange a slightly stronger bench asset
    for games. Top-N, ownership, health and fail-closed input checks protect drops.
    """
    lv = levers_of(levers)
    why = []
    x = roster.get(claim.add)
    if x is None or not all(math.isfinite(v) for v in (x.ros, x.espn_ros)) or x.ros < 0.01:
        why.append("add missing a valid rest-of-season projection")
    if claim.drop is None:
        return why
    if our_players is None:
        return why + ["our roster missing for protected-rank check"]
    ours = {p.pid: p for p in our_players}
    y = ours.get(claim.drop)
    if y is None:
        return why + ["drop not on our roster"]
    if not y.droppable:
        why.append("drop is undroppable")
    if not all(math.isfinite(v) for v in (y.ros, y.owned, y.espn_ros)) or not 0 <= y.owned <= 100:
        why.append("drop has missing/non-finite safety data")
    if any(not all(math.isfinite(v) for v in (p.ros, p.espn_ros)) for p in our_players):
        why.append("our roster has missing/non-finite asset data")
    elif y.pid in _core(our_players, lv["auto_protect_top_n"]):
        why.append(f"{y.name} is protected top {lv['auto_protect_top_n']} by asset")
    if y.owned > lv["auto_drop_max_owned"]:
        why.append(f"{y.name} is {y.owned:.0f}% rostered across ESPN (> {lv['auto_drop_max_owned']}%)")
    if (y.injury or "ACTIVE") not in ("ACTIVE", "NORMAL", ""):
        why.append(f"{y.name} is {y.injury} -- injured men get a human look")
    return why


def recommend(active: list[Player], ir: list[Player], pool: list[Player], window: list[str], matchup_days,
              gp_so_far: int, cap: int | None, adds_used: int, levers: dict | None = None, faab_left: int = 40) -> dict:
    """One call for production: IR moves first (clears the lock), then ranked claims on the fixed roster.
    Returns {"ir_moves": [Move], "dropped": [pid], "claims": [Claim]}. Pure: nothing is sent."""
    mv = ir_moves(active, ir, levers)
    act, irl, dropped = apply_ir_moves(active, ir, mv)
    claims = recommend_claims(act, irl, pool, window, matchup_days, gp_so_far, cap,
                              MATCHUP_ADD_LIMIT - adds_used, levers, faab_left=faab_left)
    return {"ir_moves": mv, "dropped": dropped, "claims": claims}
