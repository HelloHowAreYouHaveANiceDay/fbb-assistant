# Guarded auto-claims pre-registration

Committed before computing results. No tuning on 2026 or 2027. 2025 is descriptive/tuning only; retain protect_top_n=9 and min_gain=4, no new tuning search.

## Arms
B: historical rosters plus v1 lineup job. S: existing unguarded greedy streaming. G: same recommendation functions, auto_blockers on every primary and backup, maximum two successful lines per process. H: recommend-only, deterministic 50% window attendance (alternating process windows, first attended). G+late optional, not a ship criterion. Primary replay uses existing non-cap-aware S valuation for comparability; this differs from live cap-aware defaults and must be disclosed. Historical $1 bids additionally limit 2025/2026 to 40 successful adds; report as sensitivity if resources permit.

Use 2025, 2026, and completed 2027 matchups available in the cached data; freeze cutoff before runs. Paired matchup differences vs B and G vs S/H; 2,000 seeded matchup-bootstrap draws, percentile 95% intervals. Real opponent scores and home bonus for H2H. Pooled test weights each completed matchup equally.

## Safety outcomes
For each executed claim drop, inspect historical other-team acquisition/ownership within 96h. This is an observed historical demand proxy, not a simulated opponent reaction. Compare realized fantasy points/game over following 14 and 28 calendar days (minimum one played game for both players); mark regret if reclaimed and drop exceeds add at either horizon. Also report reclaimed drop ranking in the top nine of the simulated roster by 14-day realized points. Mark censored horizons and do not treat missing future data as no regret. Log forced IR drops separately; guarded auto must not execute automatic forced IR drops.

Historical ESPN percentOwned and season projections may not exist point-in-time. Audit stored snapshots and past-season API feasibility. If missing, use explicit proxies: season-to-date per-game production percentile for ownership (top 40% of players with prior games -> 100%, others -> 0%), v1 healthy rate as second-opinion proxy; no future statistics in decisions. These are NOT validation of the actual ESPN ownership/projection guards. Report missingness and inability to certify live risk.

False holds: on S's decision states, guard-held executed swaps whose next-14-day realized points contribution (sum add minus sum drop) is positive; report numerator/denominator, censored separately. This diagnostic is not causal lineup value.

## Decision rule (fixed)
Recommend enabling only if pooled test G minus S mean >= -5 points/matchup, G has ZERO uncensored regret drops (including the top-nine diagnostic), and pooled G minus H mean > 0, with no unresolved critical/high live write-path issue. Report confidence intervals; a lower 95% bound >0 vs H is supporting evidence, not an additional gate. Missing historical guard inputs or heavily censored outcomes prevent claiming the safety gate passed. Never enable based on test-driven threshold changes. No ESPN writes during research; live checkout untouched.
