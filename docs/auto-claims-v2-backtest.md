# Auto-claims G2: backtest and shadow delivery

## Decision: FAIL — leave recommend-only

The numerical pre-registration gate fails. G2 improves on the old guards but does not retain enough of unguarded streaming’s points. No enablement or merge is requested. `config/levers.json` is unchanged (`auto_claims=recommend`).

Pre-registration was committed first at `bd7d3bf`; the 2025 selection and policy implementation were committed at `b01f718`, before any G2 test result. **2026 and 2027 matchups 1–5 had already been viewed in PR #7.** A pass would have been weaker evidence, not a clean holdout or a live-safety certificate.

## Frozen method and coverage

- 2025 is tuning/descriptive only. Test = 2026’s 20 matchups and 2027 matchups 1–5 (25 equally weighted matchup pairs). The cached all-team daily rosters and transactions end at 2027 scoring period 40; the matchup snapshot is period 41. Matchups 6–7 cannot be replayed completely. Newer our-team snapshots do not replace missing all-team truth; no new ESPN data were pulled.
- B = historical rosters plus v1 lineup job; S = unguarded streaming; G = the original guards, including both ROS comparisons and 40% ownership ceiling; G2 = the tuned bad-drop filter; H = alternating claim-window attendance, first attended (~50%). All keep recommendation protect_top_n=9 and min_gain=4. G/G2 reject forced IR-return drops; S/H retain incumbent human IR housekeeping. The unattended G2–H comparison therefore includes different IR resolution, not just attendance.
- Primary claim valuation is non-cap-aware, exactly as in PR #7. Live recommendations remain cap-aware. Projection/eligibility/injury/contested-claim approximations and the real-opponent/no-reaction assumption are inherited from docs/streaming.md and docs/auto-claims-backtest.md. Bootstrap: paired matchups, 2,000 draws, seed 7, percentile 95% intervals; no fit/attendance uncertainty. Real opponents and home bonuses determine H2H.
- Historical ownership is binary: 100% for the top 40% of prior-only season-to-date PPG players, 0% otherwise. ESPN ROS is proxied by healthy v1 ROS, not an independent forecast. Historical ESPN forecasts were fetched retrospectively. Actual percentOwned and independent forecast safety are NOT validated. The chosen 100% ceiling disables the ownership veto; it is not evidence that dropping highly owned players is safe.
- Regret here is the requested acquired-within-96h AND worse add PPG at either 14/28-day horizon, with >=1 played game for each and uncensored acquisition/outcome windows. PR #7’s additional top-nine diagnostic is separate. Scheduled game dates are not evidence of played box scores: G2 outcome censoring uses the last observed box-score date, a conservative correction to the legacy helper. This diagnostic correction does not change policy decisions, tuning selection or point results.
- Observed other-team demand is not a counterfactual response to our simulated drops. Historical double ownership can occur when our policy diverges from reality; counts below expose it. Minimum bids are assumed uncontested except observed other-team adds. Historical $1/40-budget sensitivity was not rerun; primary transports today’s $0 regime to old seasons.

## 2025-only selection

| Protected N | Ownership ceiling | Season points | Claim-drop regrets | Adds | Claim drops |
|---:|---:|---:|---:|---:|---:|
| 7 | 40% | 13428.0 | 0 | 18 | 16 |
| 7 | 100% | 14296.0 | 0 | 62 | 60 |
| 9 | 40% | 13428.0 | 0 | 18 | 16 |
| 9 | 100% | 14225.0 | 0 | 63 | 61 |
| 11 | 40% | 13003.5 | 0 | 11 | 9 |
| 11 | 100% | 14366.0 | 0 | 49 | 47 |

S had 3 tuning claim-drop regrets. All six candidates qualified at <= half that count. The pre-registered points-first tie-break selected **auto_protect_top_n=11, auto_drop_max_owned=100%** (14,366 season points). There is no gap cap. The recommendation’s existing top-nine protection and soft ROS opportunity cost remain; only the automatic ROS vetoes are removed. Safety-lever bounds: integer N in [0,14], ownership in [0,100]. Both are kind=safety with help text and connected-lever tests. Existing max_drops_per_day=2 is unchanged (conservatively counts attempted claim lines, including open-slot adds). No threshold was changed after tests.

## Points per matchup versus B

Each cell is mean [95% CI]. Pooled excludes 2025.

| Arm | 2025 tuning (20) | 2026 test (20) | 2027 test (5) | Pooled test (25) |
|---|---:|---:|---:|---:|
| B | +0.00 [+0.0, +0.0] | +0.00 [+0.0, +0.0] | +0.00 [+0.0, +0.0] | +0.00 [+0.0, +0.0] |
| S | +57.30 [+19.9, +94.7] | +14.90 [-17.7, +43.8] | +0.80 [-29.2, +33.4] | +12.06 [-14.6, +36.4] |
| G | +49.90 [+3.6, +96.8] | -56.10 [-83.8, -27.6] | -13.90 [-76.0, +48.2] | -47.66 [-73.6, -20.9] |
| G2 | +69.00 [+32.6, +106.5] | -32.20 [-60.6, -3.4] | +37.70 [+6.1, +70.5] | -18.22 [-45.9, +7.5] |
| H | +80.90 [+21.1, +139.1] | +4.80 [-46.9, +49.8] | -9.30 [-76.3, +57.7] | +2.02 [-43.9, +43.2] |

| Contrast | 2025 | 2026 | 2027 | Pooled test |
|---|---:|---:|---:|---:|
| G2-S | +11.70 [-16.9, +39.5] | -47.08 [-76.2, -14.1] | +36.90 [-6.7, +77.5] | -30.28 [-60.5, -0.9] |
| G2-H | -11.90 [-57.1, +31.7] | -37.05 [-86.6, +16.6] | +47.00 [-22.9, +119.6] | -20.24 [-64.1, +26.6] |

| Gate component | Actual | Pass? |
|---|---:|---|
| G2–B point estimate >= 0 | -18.22 | No |
| G2–S lower bound > -15 | -60.5 | No |
| G2 regrets <= half S | 4 <= 8/2 | Yes |

## H2H, adds and drops

B uses observed historical adds/removals in the covered calendar interval (removals include trades), not simulated acquisition counters. Other arms show successful adds and claim drops plus forced IR drops.

| Season | Arm | H2H W–L–T | Adds | Claim drops / B removals | Forced IR drops |
|---|---|---:|---:|---:|---:|
| 2025 | B | 11-9 | 10 | 10 | — |
| 2025 | S | 13-7 | 120 | 106 | 12 |
| 2025 | G | 11-9 | 13 | 11 | 0 |
| 2025 | G2 | 13-7 | 49 | 47 | 0 |
| 2025 | H | 15-5 | 78 | 67 | 9 |
| 2026 | B | 11-9 | 7 | 7 | — |
| 2026 | S | 11-9 | 137 | 131 | 4 |
| 2026 | G | 10-10 | 4 | 2 | 0 |
| 2026 | G2 | 11-8-1 | 56 | 54 | 0 |
| 2026 | H | 11-9 | 89 | 83 | 4 |
| 2027 | B | 3-2 | 16 | 14 | — |
| 2027 | S | 4-1 | 35 | 32 | 0 |
| 2027 | G | 4-1 | 5 | 2 | 0 |
| 2027 | G2 | 3-2 | 27 | 24 | 0 |
| 2027 | H | 4-1 | 25 | 22 | 0 |
| Pooled test | B | 14-11-0 | — | — | — |
| Pooled test | S | 15-10-0 | — | — | — |
| Pooled test | G | 14-11-0 | — | — | — |
| Pooled test | G2 | 14-10-1 | — | — | — |
| Pooled test | H | 15-10-0 | — | — | — |

## Regrets, holds and censoring

| Season | S PPG regrets | G PPG regrets | G2 PPG regrets | H PPG regrets | Good S swaps G2 holds / good S swaps | All held S swaps / S claim drops |
|---|---:|---:|---:|---:|---:|---:|
| 2025 | 3 | 0 | 0 | 2 | 32/60 | 52/106 |
| 2026 | 6 | 0 | 4 | 1 | 35/84 | 46/131 |
| 2027 | 2 | 0 | 0 | 1 | 7/21 | 9/32 |
| Pooled test | 8 | 0 | 4 | 2 | 42/105 | 55/163 |

The old headline S count of 10 includes the top-nine diagnostic, not just worse add PPG. Under the explicitly registered PPG-only definition S has 8 and G2 has 4; the broader union is 10 versus 5. These definitions are not interchangeable. G2 avoids the named Edey-for-Coulibaly regret but still has the four events below. False holds are a diagnostic on S’s states, not causal lineup value; every 14-day S outcome here is uncensored.

| Season | Arm | Claim+forced drops | Already other-owned | Ownership-censored | 14d outcome-censored | 28d outcome-censored | Top-nine diagnostic |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | S | 118 | 9 | 5 | 0 | 0 | 4 |
| 2025 | G | 11 | 0 | 0 | 0 | 0 | 0 |
| 2025 | G2 | 47 | 7 | 2 | 0 | 0 | 0 |
| 2025 | H | 76 | 6 | 3 | 0 | 0 | 2 |
| 2026 | S | 135 | 8 | 2 | 0 | 0 | 8 |
| 2026 | G | 2 | 0 | 0 | 0 | 0 | 0 |
| 2026 | G2 | 54 | 10 | 4 | 0 | 0 | 4 |
| 2026 | H | 87 | 12 | 3 | 0 | 0 | 3 |
| 2027 | S | 32 | 0 | 0 | 0 | 14 | 2 |
| 2027 | G | 2 | 0 | 0 | 0 | 0 | 0 |
| 2027 | G2 | 24 | 2 | 0 | 0 | 10 | 1 |
| 2027 | H | 22 | 3 | 0 | 0 | 8 | 2 |

### Every G2 PPG regret

| Season | Drop date | Dropped → added | 14d drop/add PPG | 28d drop/add PPG | Acquiring team |
|---|---|---|---:|---:|---|
| 2026 | 2025-12-07 | Jaylon Tyson → Ayo Dosunmu | 20.250/10.500 | 18.364/15.150 | 17 |
| 2026 | 2025-12-07 | Jabari Smith Jr. → Jeremiah Fears | 23.250/13.600 | 22.182/13.167 | 17 |
| 2026 | 2026-01-20 | Naji Marshall → Ayo Dosunmu | 23.375/21.875 | 22.944/22.042 | 3 |
| 2026 | 2026-03-01 | Jerami Grant → Derrick Jones Jr. | 19.583/18.444 | 19.000/16.812 | 13 |

A separate top-nine-only G2 event occurred on **2026-10-27 (season 2027): Ajay Mitchell → player ID 4914336** (unmapped box-score name). Mitchell scored 22.750/19.125 PPG at 14/28 days; the add recorded **zero games at both horizons**, so PPG is undefined and this event is excluded from the registered PPG count, not declared harmless. Team 2 acquired Mitchell within 96h. This is why the broader union (G2=5) is shown alongside the numerical gate (G2=4).

## Shadow mode and verification

- Every non-on recommendation line prints `[auto would FILE]` or `[auto would HOLD: reason; ...]`. `claim_plan.plan.auto_shadow` stores the line number, guard=`G2`, decision, reasons and eligible backups; the existing row stores the full lever snapshot/hash. Human recommendations and their backups are not mutated by shadow filtering.
- Shadow uses the same pure filter as auto recommendation and filing preflight, plus planning-time PAUSE, existing pending claims (one merged read), daily attempted-line budget, acquisition/FAAB limits, IR dependency and process/tip checks. A failed pending read becomes HOLD. FILE is a current prediction, not a promise of ESPN acceptance: fresh preflight, journal, flock, deadline and exact pending readback remain in the write path. No shadow function calls a write.
- `python3 -m unittest discover -s tests`: **112 tests PASS**, offline. Tests cover healthy ROS downgrades, protected max-asset ranking over only our active+IR roster, ownership bounds, unknown/NaN data, injury statuses, live filing rechecks, exact mocked readback, shadow text/JSON agreement, pending/PAUSE/daily ceilings and unchanged human backups. Legacy synthetic cancel output is captured rather than printed as if live. `git diff --check` passes.
- Test-first shadow checks failed on missing tags/JSON before implementation. Initial guard tests first failed on the missing roster-context interface; semantic mutation probes additionally demonstrate that restoring the legacy ROS filter breaks the downgrade-allowance regression. No independent peer review or ESPN-write integration test was run; passing local tests is not production acceptance.
- All household-store access was read-only (`mode=ro`, URI, timeout=120), in an isolated worktree. No claims CLI was run against the live DB; no ESPN calls were made during this work. The DB symlink was removed before committing. No live checkout, cron, scripts, skills or autonomy config edits. The worktree is removed after PR delivery.

## Reproduce

```sh
# Reuse the existing research/v1/out/dataset.jsonl, or rebuild with research/v1/build.py.
uv run --with numpy python research/streaming/fit_folds.py
python3 research/streaming/precompute.py --season 2025
python3 research/streaming/precompute.py --season 2026
python3 research/streaming/precompute.py --season 2027
# Tuning artifact was committed before any G2 tests:
python3 research/streaming/auto_v2_evaluate.py tune
python3 research/streaming/auto_v2_evaluate.py test
python3 research/streaming/auto_v2_report.py
python3 -m unittest discover -s tests
```

Full numeric summaries, per-matchup totals, guard input audit, every G2 regret and censor counts are committed in docs/auto-claims-v2-results.json. The six tuning rows are in docs/auto-claims-v2-tuning.json. New live evidence starts only after libo reviews/merges this PR; auto-enable remains a separate decision.
