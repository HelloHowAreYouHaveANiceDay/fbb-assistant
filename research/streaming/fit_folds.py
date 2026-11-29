"""Rolling-origin v1 coefficients for the streaming backtest (no test-season data in the fit).

    uv run --with numpy python research/streaming/fit_folds.py [--dataset research/v1/out/dataset.jsonl]

Same design / ridge as research/v1/evaluate.py (C3 full). Writes research/streaming/out/coef_folds.json:
{"2025": coef fit on 2024, "2026": fit on 2024-2025, "2027": fit on 2024-2026}.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research" / "v1"))
from evaluate import evalset, fit  # noqa: E402

FOLDS = {2025: [2024], 2026: [2024, 2025], 2027: [2024, 2025, 2026]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(ROOT / "research" / "v1" / "out" / "dataset.jsonl"))
    a = ap.parse_args()
    feats = list(json.loads((ROOT / "data" / "model_v1.json").read_text())["coef"])
    rows = [json.loads(l) for l in open(a.dataset)]
    out = {}
    for test, train in FOLDS.items():
        tr = evalset(rows, train)
        out[str(test)] = fit(tr, feats)
        print(test, train, len(tr))
    p = ROOT / "research" / "streaming" / "out" / "coef_folds.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
