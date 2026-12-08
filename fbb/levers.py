"""Every tunable of the weekly planner, in one place (docs/design-weekly-planner.md).

Precedence is exactly two layers, and `show()` prints which one each value came from:
    code DEFAULTS below  <  config/levers.json (committed, reviewed by PR)
Nothing else overrides a lever. No DB-stored levers: that is the ff-assistant trap where a stale
stored value silently beat the code default.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
from dataclasses import dataclass

CONFIG = pathlib.Path(__file__).resolve().parent.parent / "config" / "levers.json"

C, P, S, X = "calibrated", "policy", "safety", "compute"


@dataclass(frozen=True)
class Lever:
    default: object
    kind: str
    lo: float | None = None
    hi: float | None = None
    choices: tuple | None = None
    help: str = ""


LEVERS: dict[str, Lever] = {
    # objective
    "objective": Lever("p_win", P, choices=("p_win", "expected"), help="what the planner maximises this week"),
    "sd_scale": Lever(1.0, C, 0.5, 2.0, help="multiplier on per-player game sd (calibrates P(win))"),
    "opp_lineup_model": Lever("optimal", P, choices=("optimal", "historical"), help="opponent future starts model"),
    # season vs week
    "ros_weight": Lever(0.5, P, 0.0, 5.0, help="drop cost = max(0, ros_drop - ros_add) x games14_drop x ros_weight (pts); anti-churn"),
    "protect_top_n": Lever(9, S, 0, 12, help="top-N by ROS value are never dropped"),
    "ros_horizon_days": Lever(28, P, 7, 120, help="ROS look-ahead"),
    "playoff_weight": Lever(1.0, P, 1.0, 3.0, help="multiplier on ROS value in playoff weeks"),
    # pickups
    "min_gain": Lever(4.0, P, 0.0, 20.0, help="minimum projected points a claim must net over its window"),
    "churn_cost": Lever(0.0, P, 0.0, 10.0, help="projected-points cost charged per add"),
    "reserve_adds": Lever(0, P, 0, 3, help="adds held back for injuries until the matchup's last window"),
    "max_adds_per_window": Lever(7, P, 1, 7, help="cap per Tue/Fri/Sun process"),
    "candidate_n": Lever(30, X, 5, 100, help="free agents searched per window"),
    "readd_cooldown_days": Lever(2, P, 0, 30, help="don't re-claim a man we dropped within N days (ESPN waiver = 48 h)"),
    # (claim levers above are in projected POINTS: the live claim path is fbb/streaming.py, backtested in docs/streaming.md
    #  with exactly these values as policy S; the P(win)-objective planner will rescale them when it lands)
    # FAAB
    "faab_mode": Lever("min", P, choices=("min",), help="always bid the league minimum ($0 in 2027); 'contested' not built yet"),
    "faab_shadow_price": Lever(1.0, P, 0.0, 5.0, help="value of $1 kept (dU x100), scaled by weeks left"),
    "faab_max_frac": Lever(0.25, S, 0.0, 1.0, help="max share of remaining budget on one claim"),
    # games cap
    "cap_planning": Lever(True, P, choices=(True, False), help="cap DP with ESPN's crossing-day rule"),
    "cap_safety_games": Lever(0, P, 0, 3, help="plan against 32-n as a late-scratch hedge"),
    # availability
    "p_play_probable": Lever(0.95, C, 0.0, 1.0, help="P(plays | Probable at 5PM ET)"),
    "p_play_questionable": Lever(0.6, C, 0.0, 1.0, help="P(plays | Questionable)"),
    "p_play_doubtful": Lever(0.15, C, 0.0, 1.0, help="P(plays | Doubtful)"),
    "p_play_dtd": Lever(0.75, C, 0.0, 1.0, help="P(plays | ESPN DAY_TO_DAY, no report yet)"),
    "rerun_before_tip_min": Lever(45, P, 15, 120, help="extra run this long before each tip window"),
    # autonomy / safety
    "auto_lineup": Lever(True, S, choices=(True, False), help="send lineup moves"),
    "auto_ir": Lever(True, S, choices=(True, False), help="send IR swaps/parks (never drops)"),
    "auto_claims": Lever("recommend", S, choices=("off", "recommend", "on"), help="claims: post plan only, or submit"),
    "max_drops_per_day": Lever(2, S, 0, 4, help="hard ceiling on drops per day"),
    "auto_protect_top_n": Lever(11, S, 0, 14, help="G2: never automatically drop top N of our active+IR roster by max(model ROS, ESPN ROS); 2025-tuned"),
    "auto_drop_max_owned": Lever(100.0, S, 0.0, 100.0, help="G2: hold drops rostered above this ESPN percentage; 100 disables ownership veto (2025 proxy-tuned)"),
}


class LeverError(ValueError):
    pass


def _check(name: str, v):
    lv = LEVERS[name]
    if lv.choices is not None:
        if v not in lv.choices:
            raise LeverError(f"{name}={v!r} not in {lv.choices}")
        return v
    if isinstance(lv.default, bool) or not isinstance(v, (int, float)) or isinstance(v, bool):
        raise LeverError(f"{name}={v!r}: expected a number")
    if not math.isfinite(v):
        raise LeverError(f"{name}={v}: expected a finite number")
    if name == "auto_protect_top_n" and not float(v).is_integer():
        raise LeverError(f"{name}={v}: expected an integer roster count")
    if (lv.lo is not None and v < lv.lo) or (lv.hi is not None and v > lv.hi):
        raise LeverError(f"{name}={v} outside [{lv.lo}, {lv.hi}]")
    return type(lv.default)(v) if isinstance(lv.default, int) and float(v).is_integer() else v


def load(path: pathlib.Path | str | None = CONFIG) -> dict:
    """Effective levers. Unknown keys in the file are an ERROR (a typo must not silently do nothing)."""
    over = {}
    p = pathlib.Path(path) if path else None
    if p and p.exists():
        over = json.loads(p.read_text() or "{}")
        over.pop("_comment", None)
    unknown = sorted(set(over) - set(LEVERS))
    if unknown:
        raise LeverError(f"unknown lever(s) in {p}: {unknown}")
    eff = {k: lv.default for k, lv in LEVERS.items()}
    for k, v in over.items():
        eff[k] = _check(k, v)
    return eff


def sources(path: pathlib.Path | str | None = CONFIG) -> dict:
    p = pathlib.Path(path) if path else None
    over = json.loads(p.read_text() or "{}") if p and p.exists() else {}
    return {k: ("config" if k in over else "default") for k in LEVERS}


def snapshot_hash(eff: dict) -> str:
    return hashlib.sha256(json.dumps(eff, sort_keys=True).encode()).hexdigest()[:12]


def show(path: pathlib.Path | str | None = CONFIG) -> str:
    eff, src = load(path), sources(path)
    lines = [f"levers {snapshot_hash(eff)} ({path})"]
    for k, lv in LEVERS.items():
        lines.append(f"  {k:22} = {eff[k]!r:12} [{src[k]:7}] ({lv.kind}) {lv.help}")
    return "\n".join(lines)
