# Guarded automatic claims: review and backtest

## Decision

**Do not turn on now.** The preregistered points gate fails; observed safety events are too sparse and historical guard data are incomplete. This branch changes `config/levers.json` from `auto_claims=on` back to `recommend`. No other lever is changed. Main, cron, scripts, skills, and the live store were not edited; no ESPN write was executed.

Pre-registration: `docs/auto-claims-prereg.md`, commit `aa4c40a`, before dataset construction or policy runs. No test-season parameter search. Primary settings: protect 9, min gain 4, ownership ceiling 40%, no ROS downgrade, at most two guarded claim lines per process. Two automatic lines is a limit on attempts, including backups sharing each drop; failure stops the batch.

## Method and interpretation

- 2025 is tuning/descriptive only; 2026 and 2027 completed matchups 1–5 are test. Cached 2027 roster history ends in matchup 6, so newer box scores alone do not extend the test. Each full season has 20 matchups; pooled test has 25.
- B is historical rosters plus the v1 lineup job. S is unguarded streaming at the fixed production min_gain=4. H is S with alternating process-window attendance, first attended (50%, motivated by two missed windows out of four). H is one deterministic attendance scenario, not an estimated causal effect of human behavior.
- G uses the same `streaming.recommend_claims` and `auto_blockers` as live: build the complete ranked plan, filter held lines and unsafe backups, take at most two auto lines; skip dependencies on an unfiled prior add. Gcap is a declared implementation-parity sensitivity with live cap-aware claim valuation, but the ordinary v1 lineup job (not a cap-DP lineup job). S0 additionally replays the prior study settings (protect 9, min gain 0), without retuning.
- **The simulator did NOT have the window-only ROS bug.** `precompute.py` stores an availability-independent neutral-context model rate, including a fallback when there is no upcoming game; `sim.make_player` passes that rate directly as ROS. Live glue formerly averaged only the short window; PR #7 fixes it with a healthy 14-day average. Neutral-context ROS vs live contextual 14-day ROS remains an explicit input approximation, not the same bug.
- Coefficients rebuilt by the existing rolling-origin fit: 2025 trained on 2024, 2026 on 2024–25, 2027 on 2024–26. Features precede each decision date. Injury inputs use the preceding day report for claims; actual games score outcomes. Games-cap crossing-day rule and real opponent totals/home bonuses are unchanged. Eligibility, undroppables and injuries retain the existing simulator limitations described in `docs/streaming.md`.
- S/H retain the incumbent simulator's daily forced IR-return drops. G/Gcap never auto-drop for IR housekeeping; unresolved healthy IR can block claims until a person intervenes. Therefore the G-vs-H result also includes **lack of human IR resolution**, not solely waiver attendance. H is optimistic about IR care. The G-only arm is intentionally unattended, and is not G plus reliable human approvals. G+late was not run.
- Point differences are paired by matchup, with 2,000 bootstrap replicates, seed 7, percentile 95% intervals. Intervals do not include projection-fit or attendance uncertainty. H2H is against unchanged real opponents, including consolation/playoff matchups; it is not a replay of opponents reacting to our roster.
- Primary replay transports the current $0 regime to past seasons. The historical-budget sensitivity limits 2025/26 to 40 successful additions ($1 minimum / $40 budget); it assumes minimum bids win uncontested, not actual historical bid competition.

## Data availability audit

Historical percentOwned is not point-in-time recoverable from the stored 2025/26 snapshots. Season projections **do exist** (433/600 2025 players and 394/600 in 2026), but the snapshots were fetched in November 2026, after those seasons. They cannot establish which projection was available at each old claim window. A read-only past-season kona probe (2026, scoringPeriodId=1, two players) returned ownership with `date=null` and season projections matching the stored values (Jokic 50.304/g); requesting an old scoring period does not prove point-in-time ownership or forecast vintages.

Accordingly G uses the preregistered explicit proxies: top 40% by season-to-date realized PPG among players with prior games => ownership=100, everyone else=0; the same neutral v1 rate proxies ESPN ROS. These are not a calibrated mapping to ESPN 40%-owned and not an independent forecast. No future statistics feed the proxies. Current-season snapshots start November 23, too late to cover the evaluated opening five matchups. This backtest **cannot certify the real live ownership/ESPN guards**, even if observed regrets are zero.

| Snapshot | Season | Count | Players | Ownership fields | Projection fields | First fetched |
|---|---:|---:|---:|---:|---:|---|
| hist_players | 2025 | 1 | 600 | 0 | 433 | 2026-11-23T22:09:57-0800 |
| hist_players | 2026 | 1 | 600 | 0 | 394 | 2026-11-23T22:10:03-0800 |
| players_top | 2027 | 16 | 500 | 500 | 348 | 2026-11-23T22:06:29-0800 |

## Points and real-opponent records

| Season | Arm | Points/matchup vs B [95% CI] | H2H | Adds | Forced IR drops | IR-locked windows |
|---|---|---|---|---:|---:|---:|
| 2025 | B | +0.0 [0.0, 0.0] | 11-9 | 0 | 0 | 2 |
| 2025 | S | +57.3 [19.9, 94.7] | 13-7 | 120 | 12 | 0 |
| 2025 | S0 | +54.0 [14.3, 92.9] | 12-8 | 129 | 12 | 0 |
| 2025 | G | +49.9 [3.6, 96.8] | 11-9 | 13 | 0 | 10 |
| 2025 | H | +80.9 [21.1, 139.1] | 15-5 | 78 | 9 | 0 |
| 2025 | Gcap | -2.7 [-52.5, 45.7] | 10-10 | 14 | 0 | 15 |
| 2026 | B | +0.0 [0.0, 0.0] | 11-9 | 0 | 0 | 1 |
| 2026 | S | +14.9 [-17.7, 43.8] | 11-9 | 137 | 4 | 0 |
| 2026 | S0 | +17.9 [-33.0, 60.2] | 13-7 | 140 | 4 | 0 |
| 2026 | G | -56.1 [-83.8, -27.6] | 10-10 | 4 | 0 | 1 |
| 2026 | H | +4.8 [-46.9, 49.8] | 11-9 | 89 | 4 | 0 |
| 2026 | Gcap | -56.1 [-83.8, -27.6] | 10-10 | 4 | 0 | 1 |
| 2027 | B | +0.0 [0.0, 0.0] | 3-2 | 0 | 0 | 0 |
| 2027 | S | +0.8 [-29.2, 33.4] | 4-1 | 35 | 0 | 0 |
| 2027 | S0 | -11.8 [-50.3, 31.3] | 4-1 | 35 | 0 | 0 |
| 2027 | G | -13.9 [-76.0, 48.2] | 4-1 | 5 | 0 | 0 |
| 2027 | H | -9.3 [-76.3, 57.7] | 4-1 | 25 | 0 | 0 |
| 2027 | Gcap | -17.7 [-83.0, 55.9] | 4-1 | 6 | 0 | 0 |

### Pooled test contrasts

| Contrast | Points/matchup | 95% CI | N |
|---|---:|---|---:|
| S-B | +12.06 | [-14.6, 36.4] | 25 |
| G-B | -47.66 | [-73.6, -20.9] | 25 |
| H-B | +2.02 | [-43.9, 43.2] | 25 |
| G-S | -59.72 | [-89.9, -30.4] | 25 |
| G-H | -49.68 | [-96.0, -1.2] | 25 |
| Gcap-B | -48.42 | [-75.2, -20.0] | 25 |
| S0-B | +12.00 | [-27.7, 47.1] | 25 |
| G-S0 | -59.66 | [-99.8, -17.6] | 25 |

**Gate:** G−S must be at least −5 points/matchup and G−H positive. Both fail. Zero observed G regrets is not enough to pass: the sample of drops is small, the proxies are not the live guards, and unattended IR locks are material. Gcap does not rescue the points result. Do not loosen guards based on test results.

### Historical $1 / $40 budget sensitivity

| Season | Arm | Points/matchup vs B [95% CI] | H2H | Adds |
|---|---|---|---|---:|
| 2025 | S | -50.7 [-93.2, -6.5] | 7-13 | 40 |
| 2025 | G | +49.9 [3.6, 96.8] | 11-9 | 13 |
| 2025 | H | -12.0 [-54.6, 32.9] | 9-11 | 40 |
| 2026 | S | -31.3 [-61.5, -2.5] | 12-8 | 40 |
| 2026 | G | -56.1 [-83.8, -27.6] | 10-10 | 4 |
| 2026 | H | -25.2 [-71.8, 18.4] | 10-10 | 40 |

## Regret drops and false holds

A reclaim is an **executed historical other-team acquisition** in [drop noon, +96h], including trades. Already owned by another real team on the synthetic drop date is reported separately, and is NOT treated as a new reclaim. Historical demand is observational: opponents cannot actually claim a counterfactual dropped man. We cannot measure the causal probability someone would take him. Forced IR drops are included separately; with no associated waiver add their PPG comparison is undefined, but the top-nine diagnostic still applies.

Regret14/28 requires a reclaim, uncensored horizon, at least one actual game for each player, and greater dropped-player realized PPG. Top9 requires reclaim and dropped-player 14-day total at least ninth on the post-swap simulated roster (ties included). Union deduplicates all three. Future windows include drop day and exclude day+n. Late ownership windows are censored using the end of roster/transaction coverage; missing future outcomes are never counted as safe. Technical/flagrant penalties are unavailable in historical box scores.

| Season | Arm | Claim / forced drops | Reclaimed 96h | Already other-owned | Regret14 | Regret28 | Top9 | Union | Censored ownership / 14d / 28d |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| 2025 | S | 106 / 12 | 5 | 9 | 2 | 3 | 4 | 4 | 5 / 0 / 0 |
| 2025 | G | 11 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 2025 | H | 67 / 9 | 2 | 6 | 2 | 2 | 2 | 2 | 3 / 0 / 0 |
| 2025 | Gcap | 12 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 2026 | S | 131 / 4 | 10 | 8 | 6 | 4 | 8 | 8 | 2 / 0 / 0 |
| 2026 | G | 2 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 2026 | H | 83 / 4 | 4 | 12 | 1 | 1 | 3 | 3 | 3 / 0 / 0 |
| 2026 | Gcap | 2 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 2027 | S | 32 / 0 | 2 | 0 | 2 | 1 | 2 | 2 | 0 / 0 / 12 |
| 2027 | G | 2 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| 2027 | H | 22 / 0 | 2 | 3 | 1 | 1 | 2 | 2 | 0 / 0 / 8 |
| 2027 | Gcap | 3 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |

### Worst observed S regrets

| Season | Drop date | Drop | Add | Drop minus add 14d PPG | Regret14 / 28 / top9 |
|---|---|---|---|---:|---|
| 2025 | 2024-11-01 | Cameron Johnson | Al Horford | +3.821 | True / True / True |
| 2025 | 2024-11-12 | Tari Eason | Shaedon Sharpe | +2.143 | True / True / True |
| 2025 | 2025-01-10 | Toumani Camara | Kelly Oubre Jr. | -1.762 | False / False / True |
| 2025 | 2025-03-11 | Zach Edey | Kyshawn George | -4.703 | False / True / True |
| 2026 | 2025-11-21 | Zach Edey | Bilal Coulibaly | +19.333 | True / True / True |
| 2026 | 2025-12-05 | Jaden McDaniels | Ryan Nembhard | +5.600 | True / True / True |
| 2026 | 2026-01-02 | John Collins | Tre Jones | +3.536 | True / False / True |
| 2026 | 2026-01-20 | Naji Marshall | Ayo Dosunmu | +1.500 | True / True / True |
| 2026 | 2025-11-16 | Moussa Diabate | Jeremiah Fears | +1.312 | True / False / True |
| 2027 | 2026-11-10 | Saddiq Bey | Kyle Kuzma | +5.964 | True / True / True |
| 2027 | 2026-11-03 | Tari Eason | De'Anthony Melton | +2.250 | True / False / True |

### False-hold diagnostic on S decision states

A good executed S claim has positive next-14-day realized **total add minus total drop**, before lineup/cap effects. This is not a causal gain and not necessarily an error by a safety guard. Guard reasons are evaluated on S's own roster state; G has a different trajectory.

| Season | Good S claims | Guard-held good claims | False-hold fraction |
|---|---:|---:|---:|
| 2025 | 60 | 54 | 90.0% |
| 2026 | 84 | 80 | 95.2% |
| 2027 | 21 | 17 | 81.0% |

## Live-path review

| Issue | Severity | Disposition |
|---|---|---|
| Top-up used to cancel every pending claim even without --replace; cancel also erased manual app claims | Critical | Fixed: top-up never cancels implicitly; cancel requires PLAN_ID and touches only exact verified IDs; --replace refuses unknown IDs and verifies cancellations |
| HTTP 200 or empty all() labeled unverified/unsent lines FILED | High | Fixed: exact new pending ADD/DROP/bid match plus HTTP 200; expected primary+backup count must match for FILED; summary counts verified only |
| Partial failure/timeout lost earlier POST outcomes, enabling unsafe retries | High | Fixed: commit intent before each POST, journal each result, stop batch on failure/unknown; no automatic retries of attempted lines; prior unverified outcomes block subsequent auto plans |
| Repeat recommend / concurrent local CLI writers / daily ceiling reset per process | High | Fixed locally: nonblocking flock, fresh pending checks before each POST, cumulative daily attempted-line count over all plans. External app/other code cannot share this lock (residual below) |
| Future/stale process, changed roster/period/FAAB/adds allowance, or already-played men | High | Fixed conservatively: same process day before noon only; fresh inputs and guards; exact period/team check; current active/pool membership and slots; budget/add allowance; refuse after first NBA tip that day |
| Healthy IR lock and recommendations depending on simulated but unexecuted IR moves | High | Fixed: reject locked live IR or any plan requiring IR housekeeping; no automatic forced IR drop; clear IR and re-plan |
| PAUSE only affected recommend; manual submit could bypass | High | Fixed: file-time PAUSE check for automatic and manual filing, rechecked before each POST; cancel remains available to reduce exposure |
| Missing add/open-spot ROS, nonfinite guard inputs, missing ownership defaulted to 0 | High | Fixed: missing/invalid add projection and unknown drop ownership fail closed, undroppables held; backup guards rerun on fresh inputs |
| Pending transactions older than the three-day scan were missed | High | Fixed: merge mPendingTransactions with transaction history; related CANCEL/PROCESS rows resolve originals; pending manual/app claims block stacking |
| Drop tie-break used model ROS, not protected max(model, ESPN) asset | Medium | Fixed: use asset() in the drop tie-break as well as core protection |
| Authentication or stale v1 box scores | High | Existing 401 and stale-state refusal retained; filing re-runs the input freshness gate; uncertain POST outcome is journaled and never silently retried |
| External client races and state changes between morning filing and noon | High residual | Not atomically preventable with these endpoints. ESPN may reject source/roster changes; local checks cannot guarantee noon state or prevent a manual client racing the POST. No integration writes were permitted/executed. Remains a reason not to assert production readiness |
| Historical ownership/ESPN forecast vintage unavailable and IR-report proxy imperfect | High evidence gap | Explicit proxies and censoring reported; no claim of zero real-world risk; recommend-only retained |

`submit_claim` and `cancel_claim` payload shapes remain WAIVER/EXECUTE and WAIVER/CANCEL. Added validation rejects negative/fractional bids, identical add/drop, wrong-team/non-waiver cancellation and unexpected item types. There is no automatic lineup/IR write in this research. Mock tests exercise the write interfaces; they do not establish ESPN acceptance of all real payloads.

## Verification and next step

`python3 -m unittest discover -s tests`: **87 tests, PASS**. Added offline tests for partial failure, uncertain outcomes, HTTP-200-without-pending, exact ID readback, top-up preservation, foreign pending claims, plan-scoped cancellation, PAUSE, fresh injury guard, IR lock, changed scoring period, exhausted adds/FAAB, daily ceiling, started games, missing inputs, resolved pending rows, transport validation, idle-window ROS preservation and prior-only ownership proxies. `git diff --check` passes. Added-line security scan found no hardcoded secrets, shell=True, os.system, added pickle loads or interpolated SQL. No independent reviewer agent or ESPN-write integration test was run.

Before reconsidering enablement: preserve daily point-in-time ownership/ESPN forecasts, shadow the exact live cap-aware policy, and specify reliable human IR/held-line handling. Re-register a new policy on tuning data rather than relaxing the current guards on these test seasons. This review changes only autonomy to recommend; no thresholds are retuned.

## Reproduction

```sh
python3 research/v1/build.py
uv run --with numpy python research/streaming/fit_folds.py
python3 research/streaming/precompute.py --season 2025
python3 research/streaming/precompute.py --season 2026
python3 research/streaming/precompute.py --season 2027
python3 research/streaming/auto_evaluate.py
python3 research/streaming/auto_report.py
python3 -m unittest discover -s tests
```

All data connections in the research scripts use `mode=ro`, URI and timeout=120. No new pulls are needed. `out/auto_results.json` contains full drop rows; `docs/auto-claims-results.json` preserves summaries, per-matchup points, audit and worst examples without the bulky raw row arrays. Rebuilt coefficients/current corrected box scores and the fixed min_gain=4 primary comparison mean these numbers need not reproduce the older PR #5 table exactly.
