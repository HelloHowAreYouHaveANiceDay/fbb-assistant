# Auto-claims G2 pre-registration

This document is committed before tuning or computing any G2 test result. PR #7 already exposed 2026 and 2027 matchups 1–5: these are reused tests, not a fresh holdout. A pass is weaker evidence and does not authorize enabling automation. `auto_claims` stays `recommend`.

## Frozen policy and tuning

Keep the existing recommendation policy (protect_top_n=9, min_gain=4, ROS opportunity cost), lineup policy, historical input proxies, and filing safeguards. Change only the automatic filter: block undroppables, missing/non-finite inputs, any non-healthy injury status, top N of OUR active+IR roster by max(model healthy ROS, ESPN ROS), and ESPN ownership above a ceiling. Remove both model and ESPN ROS-downgrade comparisons. No extra asset-gap cap in this experiment. At most two attempted lines per process; never force IR-return drops; keep journal, lock, preflight, backup guards, plan-scoped cancel and readback.

On 2025 ONLY run the six combinations of auto_protect_top_n in {7,9,11} and auto_drop_max_owned in {40,100}. The binary historical ownership proxy means 40 enforces the proxy and 100 disables it; intermediate percentages are not identifiable. Prefer candidates with regret count <= half of S's 2025 claim-drop regrets. Within that subset maximize season points, then fewer regrets, then larger N, then lower ownership ceiling. If none qualifies choose fewest regrets, then most points, then larger N, then lower ceiling; disclose failure to find a qualifying tuning candidate. Save all six tuning rows and the selected defaults before running tests. No thresholds change after test results. Protect N and ownership are safety levers; this PR proposes defaults for libo's review, not autonomous future retuning.

## Data cutoff and arms

Read the store only, URI mode=ro and timeout=120. Audit raw_snapshot coverage before results. Current audit: 2027 hist_daily_rosters and hist_transactions stop at scoring period 40; live_matchups is period 41. Consequently complete coverage is only matchups 1–5, not 6–7. Newer our-team roster snapshots alone cannot extend the other-team/transaction replay. Do not pull new data for this experiment: completing daily all-team rosters, transactions and matchup outcomes is not a single cheap read. Report excluded matchups explicitly.

2025 is tuning/descriptive; 2026 full season and 2027 completed covered matchups 1–5 are tests. B = historical rosters + v1 lineup job; S = unguarded streaming; G = exact old auto guards for reference; G2 = new auto filter; H = recommend-only alternating process attendance, first attended (~50%). G and G2 never force IR drops; S/H retain incumbent human IR housekeeping. Primary replay retains PR #7's non-cap-aware claim valuation for comparability; live uses cap-aware valuation. No claim of exact live-policy value.

Use PR #7 historical inputs: ownership 100% for top 40% of prior-only season-to-date PPG players, 0% otherwise; ESPN ROS proxy equals the prior-only healthy v1 rate. Retrospectively fetched historical projections are not point-in-time. These proxies cannot validate true ownership thresholds or independent ESPN protection. Injury reports, eligibility, contested claims and historical opponent-demand limitations remain those in docs/streaming.md and docs/auto-claims-backtest.md.

## Outputs and fixed decision rule

Per season and pooled tests, report each arm's paired points/matchup vs B and 95% percentile matchup-bootstrap CIs (2,000 replicates, seed 7), H2H vs real unchanged opponents including home bonus, G2 minus S and G2 minus H, adds and drops per season. Pooled tests weight matchups equally. Keep unrounded points for paired differences. Include B's [0,0] interval.

A claim-drop regret is observed other-team acquisition within 96h AND drop PPG > add PPG over either next 14 or 28 calendar days, requiring >=1 game each and uncensored outcome/ownership horizon. This is the bad-drop definition in the request. Separately report PR #7's broader top-nine diagnostic, not union it into this count. List EVERY G2 regret. Forced IR drops are counted separately, not claim-drop regrets. Report horizon censoring; missing outcomes are not proof of safety. False holds are measured on S's executed decision states: uncensored next-14-day sum(add points)-sum(drop points)>0, and the G2 filter holds the swap. Report numerator/denominator, all held swaps and censoring.

Numerical gate: pooled G2 minus B mean >=0 AND lower 95% bound of G2 minus S > -15 points/matchup AND G2 claim-drop regrets <= half of S's test claim-drop regrets. Passing means this numerical screen only; incomplete historical guard inputs and reused tests preclude certification of live safety or switching auto on. Shadow labels and plan JSON logging ship regardless of outcome, with unit tests mocking every ESPN boundary. No ESPN writes, no live checkout edits, no cron/scripts/skills edits. Full `python3 -m unittest discover -s tests` must pass.
