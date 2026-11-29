"""Tune on 2025, test on 2026 + 2027-to-date, and write the numbers (docs/streaming-prereg.md).

    python3 research/streaming/evaluate.py            # -> research/streaming/out/results.json + tables.md
"""
from __future__ import annotations

import json
import pathlib
import random
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sim  # noqa: E402
from fbb import streaming as st  # noqa: E402

TUNE, TESTS = 2025, [2026, 2027]
LAST_MATCHUP = {2027: 5}                    # 2027: completed matchups only (6 is in progress on 2026-11-29)
GRID = [(c, g) for c in (7, 8, 9, 10) for g in (0, 4, 8, 12)]
OUT = HERE / "out"


def totals(o):
    return {mp: m["pts"] for mp, m in o["matchups"].items()}


def boot(diffs, reps=2000, seed=7):
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(reps))
    return [round(means[int(0.025 * reps)], 1), round(means[int(0.975 * reps) - 1], 1)]


def record(C, pts_by_mp):
    w = l = t = 0
    for mp, p in pts_by_mp.items():
        o = C.ours[mp]
        if o["opp"] is None or o["opp_total"] is None:
            continue
        ours = p + ((15 if o["playoff"] else 10) if o["home"] else 0)
        if ours > o["opp_total"]:
            w += 1
        elif ours < o["opp_total"]:
            l += 1
        else:
            t += 1
    return f"{w}-{l}" + (f"-{t}" if t else "")


def summary(C, o, base):
    a, b = totals(o), totals(base)
    mps = sorted(a)
    diffs = [a[m] - b[m] for m in mps]
    mm = o["matchups"]
    return {"total": round(sum(a.values()), 1), "diff_total": round(sum(diffs), 1),
            "diff_per_matchup": round(sum(diffs) / len(diffs), 1), "ci95": boot(diffs),
            "matchups": len(mps), "won_matchups_vs_base": sum(1 for d in diffs if d > 0),
            "adds": sum(m["adds"] for m in mm.values()), "adds_per_matchup": round(sum(m["adds"] for m in mm.values()) / len(mps), 2),
            "failed_contested": sum(m["failed"] for m in mm.values()),
            "forced_drops": sum(m["forced_drops"] for m in mm.values()),
            "ir_locked_processes": sum(m["ir_locked_processes"] for m in mm.values()),
            "record": record(C, a), "per_matchup": {m: round(a[m], 1) for m in mps},
            "gp": {m: mm[m]["gp"] for m in mps}}


def main():
    t0 = time.time()
    res = {"grid": {}, "seasons": {}}
    ctx = {y: sim.Ctx(y, last_matchup=LAST_MATCHUP.get(y)) for y in [TUNE] + TESTS}
    # ---- tuning (2025 only) ----
    C = ctx[TUNE]
    chosen = {}
    for pol in ("S", "SC"):
        best = None
        for c, g in GRID:
            o = sim.run(C, pol, st.Params(core_n=c, min_gain=g))
            tot = round(sum(totals(o).values()), 1)
            res["grid"][f"{pol}|{c}|{g}"] = {"total": tot, "adds": o["season_adds"]}
            print(pol, c, g, tot, o["season_adds"], flush=True)
            key = (tot, c, g)
            if best is None or key > best:
                best = key
        chosen[pol] = {"core_n": best[1], "min_gain": best[2]}
    res["chosen"] = chosen
    print("chosen", chosen, flush=True)
    # ---- every season: all policies ----
    for y, C in ctx.items():
        runs = {"B": sim.run(C, "B"), "BC": sim.run(C, "BC"), "A": sim.run(C, "A")}
        for pol in ("S", "SC"):
            runs[pol] = sim.run(C, pol, st.Params(**chosen[pol]))
            # secondary: the season's own historical rules (min bid $1 -> at most 40 adds with $40)
            if y != 2027:
                runs[pol + "_40adds"] = sim.run(C, pol, st.Params(**chosen[pol]), season_add_cap=40)
        chk = sim.actual_lineup_check(C)
        actual = {mp: v["espn"] for mp, v in chk.items()}
        out = {"actual_espn": {"total": round(sum(actual.values()), 1), "record": record(C, actual),
                               "box_replay_total": round(sum(v["box"] for v in chk.values()), 1)}}
        for k, o in runs.items():
            out[k] = summary(C, o, runs["B"])
        out["logs"] = {k: runs[k]["log"] for k in ("S", "SC")}
        res["seasons"][y] = out
        print(y, {k: (v["total"], v.get("diff_per_matchup"), v.get("ci95"), v.get("record")) for k, v in out.items()
                  if k not in ("logs",)}, flush=True)
    # ---- pooled tests ----
    pooled = {}
    for k in ("BC", "A", "S", "SC"):
        diffs = []
        for y in TESTS:
            s = res["seasons"][y]
            diffs += [s[k]["per_matchup"][m] - s["B"]["per_matchup"][m] for m in s["B"]["per_matchup"]]
        pooled[k] = {"diff_per_matchup": round(sum(diffs) / len(diffs), 1), "ci95": boot(diffs), "n": len(diffs)}
    res["pooled_test"] = pooled
    print("pooled", pooled)
    res["secs"] = round(time.time() - t0, 1)
    (OUT / "results.json").write_text(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
