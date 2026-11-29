# Streaming (automatic add/drop) + games-cap-aware lineups: rules, backtest, recommendation

**Result: neither streaming policy passes the pre-registered rule (`docs/streaming-prereg.md`).** On the test
seasons (2025-26 plus 2026-27 to date, 25 matchups) greedy streaming beats what we actually did by about
+12 to +15 points per matchup, but the 95% intervals are wide and include zero. Cap-aware lineup planning
gains +10/matchup [-2, +28]. That comes from 5 of 45 matchups, and 2 of the 5 lost a little, so it doesn't
pass either. **Recommendation: don't automate claims. Run `fbb.streaming.recommend` in recommend-only mode,
bid $0, and fix IR before any claim.** Details at the end.

Reproduce (the store is read-only except `pull*.py`, which only appends raw_snapshot rows):

    python3 research/streaming/pull.py --season 2025   # also 2026, 2027 --end N: per-day mTransactions2 + mBoxscore
    python3 research/streaming/pull_live.py --season 2027
    python3 research/streaming/reconstruct.py --season 2026         # roster reconstruction + validation
    uv run --with numpy python research/streaming/fit_folds.py --dataset <research/v1/out/dataset.jsonl>
    python3 research/streaming/precompute.py --season 2025 --coef-fold 2026   # 2026, 2027 with their own fold
    python3 research/streaming/evaluate.py                         # grid on 2025, tests, results.json
    python3 research/streaming/sensitivity.py                      # post-hoc lever sweep

## League rules, verified

Settings come from `mSettings`. The checks run against our league's own history (raw pulls: `raw_snapshot`
kinds `hist_transactions` and `hist_daily_rosters`, one row per scoring period, 2025, 2026 and 2027 to
period 40; `live_matchups` for 2027).

| rule | what we found | evidence |
|---|---|---|
| Games-played cap | `lineupSlotStatLimits {15: statId 42, 4.571/day}`. **Matchup cap = floor(32/7 x NBA game days in the matchup)**: 32 for a 7-game-day week, 27 for 6, 22 for 5, 36 for the 8-game-day All-Star matchup. The NBA Cup final doesn't count (no GP, no points, not a game day). | Replaying each team's real daily starters with box-score GP reproduces ESPN's `scoreByStat.42` AND `statBySlot.15.exceededOnScoringPeriod` in **233/240** team-matchups of 2025-26. A flat 32 matches 203, round(32/7 x calendar days) matches 213. The 7 misses are the Cup-final week (fixed by the Cup rule) and one box score missing from the store. |
| Crossing day | **A day that starts below the cap counts in full, even past the cap. From the first day that starts at or over the cap, nothing counts.** | ESPN Fan Support "Games Played Limit" (support.espn.com/hc/en-us/articles/360056369011). In our league: GP of 33-39 in 7-day weeks, and `pointsByScoringPeriod` is 0 on every day after `exceededOnScoringPeriod` (e.g. 2025 wk 2 team 13: GP 34, last day 0.0). |
| Noon claims play the same day | Yes. **292 of 296** executed claims (2025-2027) were on the adding team's ESPN roster for the process day. 124 were in a starting slot that day and 82 scored for the adder. No process day had a tip before noon ET. | `hist_daily_rosters` vs `WAIVER EXECUTED` |
| Process schedule | Tue/Fri/Sun 12:00 ET (16:00/17:00 UTC across DST). Every executed add in the three seasons falls on one of these. | `processDate` |
| 48 h waivers | A man dropped at a process can be claimed at the process 2 days later. 12 re-adds happened at 47.3-49 h (47.3 h = across the DST change). Modeled as >= 48 h nominal, i.e. the next-but-one process. | drop -> re-add gaps |
| Acquisition limit | `matchupAcquisitionLimit 1.0` with `matchupLimitPerScoringPeriod: true` = **7 per matchup** (the UI number). Teams executed up to 3 adds at one process. | per-team-per-process counts |
| FAAB | $40, continuous. **Minimum bid $0 in 2027, $1 in 2025 and 2026.** `waiverOrderReset` is false in 2027 and true before. 19 of 58 executed 2027 claims were $0 bids. 15 player-processes were contested in 2027 (30 in 2026). | settings, `bidAmount` |
| Failed claims | FAILED_INVALIDPLAYERSOURCE (someone else got him first): 41 / 50 / 24 per season. FAILED_ROSTERLIMIT and FAILED_PLAYERALREADYDROPPED are the other two. | statuses |
| IR roster lock | ON. While an IR man is no longer IR-eligible, claims fail until he comes off IR. Activating needs a free active spot. (Shape: one ROSTER/EXECUTE with `LINEUP 13->12` + `DROP`.) | user-reported setting. Modeled. |
| Undroppables | ON, but there's no historical list. `protect_top_n` keeps the top of the roster anyway. | limit |

Our own history: 10 adds / $10 (2025), 7 adds / $39 (2026), 17 adds / $5 (2027 so far).

## Roster reconstruction (draft + transactions)

Events: DRAFT, WAIVER EXECUTED (processDate), instant ROSTER drops (proposedDate), and trades
(TRADE_ACCEPT -> its TRADE_PROPOSAL items). A team's roster for day D is every event before D's first tip
(`FIRSTGAME_SCORINGPERIOD`). It's checked against ESPN's own point-in-time roster (mBoxscore
`rosterForCurrentScoringPeriod`) for every team-day:

| season | team-days | mismatched | rate | end-of-season (hist_rosters) symmetric diff |
|---|---|---|---|---|
| 2025 | 1,752 | 292 | 16.7% (1.3% of player-days) | 4 of 158 |
| 2026 | 1,752 | 0 | 0% | 0 of 162 |
| 2027 (to period 40) | 480 | 0 | 0% | n/a |

All 292 mismatches in 2025 come from ONE pre-season trade (team 2 <-> team 5, one player each way). ESPN
returns its TRADE_ACCEPT, but its proposal isn't in any period's feed. It moves no one into or out of the free-agent pool,
so it doesn't affect the sim. The FA pool at a process = players with ESPN eligibility and history, minus
every other team's reconstructed roster at noon, minus anyone dropped (by anyone) in the last 48 h, minus
ours.

## Method

- **Projections are point-in-time.** The production code (`fbb.features_v1.Builder`, fed day by day) runs
  with v1 coefficients refit rolling-origin (`fit_folds.py`). 2026 uses a fit on 2023-24..2024-25, 2027 a fit
  on 2023-24..2025-26. **Deviation:** the 2025 fold (fit on 2023-24 only) had no prior-season rows, and it
  projected Jalen Brunson at 14 on opening night. So the 2025 *tuning* season uses the 2026 fold, which is
  in-sample for 2025. The test seasons stay strictly out of sample.
- **Availability.** Today's lineup value is v1 x 0 (Out on that day's 5PM report) or x0.75
  (Questionable/Doubtful). At a noon process only the previous day's report is known. A future game is worth
  0 if he was Out on the latest report AND missed his team's last game. Two availability fixes were added
  during debugging on 2025, beyond the prereg: (1) a man who has played no game this season while his team
  has played >= 3 is worth 0 (unsigned or long-term out; otherwise the pool is full of injured men);
  (2) a man with no box-score history (rookie) can't be dropped before 5 games, and he's never a claim target
  until he has a projection.
- **IR** (policies A/S/SC): every day an Out man goes to a free IR slot, and an IR man who is no longer Out
  comes back. That takes a free spot, else a swap with an Out active man, else a drop of the lowest-ROS
  non-core man. At a process, IR is fixed first, so the IR lock never blocks a policy claim. IR eligibility
  is proxied by the official report (ESPN's historical injuryStatus isn't available). The proxy flags 73-78%
  of the real IR player-days as Out, so the sim forces some returns earlier than ESPN would.
- **Lineups.** B/A/S use `fbb.lineup.optimise` (production, start the best men every day). BC/SC use
  `fbb.streaming.plan_cap`: a DP over the rest of the matchup's days with state = GP counted. The crossing
  day counts in full, so the plan deliberately arrives just under the cap on the morning of a big slate.
  Today's k best starts are executed and the plan is redone tomorrow.
- **Scoring** is actual league points from box scores (no technicals/flagrants). Check: replaying our
  REAL ESPN lineups this way gives 14,565.5 vs ESPN's 14,536.5 for 2025-26 (+0.2%) and 10,608 vs 10,527 for
  2024-25.
- **Claims** (`fbb.streaming.recommend_claims`, the production function, called from the sim). At each
  process: for the top `candidate_n` FAs by own projected window points x every droppable man outside the
  top `protect_top_n` by ROS rate (or an empty spot), gain = projected counted points over the window
  (first playable day -> day before the next process; for SC also the rest of the matchup through the cap
  DP) minus `ros_weight` x max(0, ros_drop - ros_add) x drop's games in the next 14 days. Take the best
  claim if gain > `min_gain`. A claim FAILS if another team really added that man at that process (we
  assume we lose every contested claim with a $0 bid), and it then falls through to the next best.
  At most 7 adds per matchup.
- **Opponents' scores are their real ESPN totals.** Our H2H score = sim points + 10 home (+15 playoffs).
  Records cover all 20 matchups, including playoff/consolation weeks.

## Tuning (2025 only)

Grid `protect_top_n` {7..10} x `min_gain` {0,4,8,12}. The 2025 totals spread is S 14,978-15,456 and SC
15,743-16,277. **Chosen: S protect 9 / min_gain 0; SC protect 8 / min_gain 0** (`results.json` has the grid).

## Results

Points are counted points (after the cap) for our team. The diff is vs B, per matchup, with a bootstrap
95% interval over matchups. Adds are season total (per matchup). Failed = contested claims lost.
Forced = drops forced by IR returns.

| season | policy | points | diff total | diff / matchup [95% CI] | adds (per matchup) | failed | forced | H2H |
|---|---|---|---|---|---|---|---|---|
| 2025 | actual ESPN | 10,527.0 | | | | | | 3-17 |
| 2025 | B | 13,010.5 | | | 0 | | | 11-9 |
| 2025 | BC | 13,120.5 | +110.0 | +5.5 [+0.0, +16.5] | 0 | 0 | 0 | 11-9 |
| 2025 | A (hold draft) | 12,096.0 | -914.5 | -45.7 [-84.1, -9.6] | 0 | 0 | 0 | 6-14 |
| 2025 | S | 15,456.0 | +2,445.5 | +122.3 [+71.0, +166.2] | 132 (6.6) | 21 | 12 | 17-3 |
| 2025 | SC | 16,277.0 | +3,266.5 | +163.3 [+131.2, +195.3] | 126 (6.3) | 13 | 15 | 18-2 |
| 2025 | S, 40 adds max | 13,442.0 | +431.5 | +21.6 [-22.4, +63.9] | 40 (2.0) | 7 | 5 | 11-9 |
| 2025 | SC, 40 adds max | 14,561.0 | +1,550.5 | +77.5 [+36.6, +117.2] | 40 (2.0) | 4 | 8 | 11-9 |
| **2026** | actual ESPN | 14,536.5 | | | | | | 10-10 |
| 2026 | B | 15,150.5 | | | 0 | | | 11-9 |
| 2026 | BC | 15,259.5 | +109.0 | +5.5 [-2.6, +19.0] | 0 | 0 | 0 | 12-8 |
| 2026 | A | 14,675.0 | -475.5 | -23.8 [-53.9, +9.9] | 0 | 0 | 0 | 9-11 |
| 2026 | S | 15,509.5 | +359.0 | +17.9 [-33.0, +60.2] | 140 (7.0) | 8 | 4 | 13-7 |
| 2026 | SC | 15,441.5 | +291.0 | +14.6 [-33.2, +56.7] | 138 (6.9) | 8 | 4 | 13-7 |
| 2026 | S, 40 adds max | 13,913.5 | -1,237.0 | -61.9 [-96.5, -26.9] | 40 (2.0) | 3 | 2 | 8-12 |
| 2026 | SC, 40 adds max | 14,377.5 | -773.0 | -38.6 [-77.7, -2.1] | 40 (2.0) | 7 | 2 | 10-10 |
| **2027** (wk 1-5) | actual ESPN | 3,605.0 | | | | | | 2-3 |
| 2027 | B | 3,734.0 | | | 0 | | | 3-2 |
| 2027 | BC | 3,875.5 | +141.5 | +28.3 [-7.5, +92.4] | 0 | 0 | 0 | 4-1 |
| 2027 | A | 3,278.0 | -456.0 | -91.2 [-165.0, -12.0] | 0 | 0 | 0 | 3-2 |
| 2027 | S | 3,675.0 | -59.0 | -11.8 [-50.3, +31.3] | 35 (7.0) | 4 | 0 | 4-1 |
| 2027 | SC | 3,807.0 | +73.0 | +14.6 [-64.0, +105.9] | 33 (6.6) | 5 | 0 | 4-1 |

**Pooled test (2026 + 2027 wk 1-5, n = 25 matchups), per matchup vs B:**

| policy | diff / matchup [95% CI] |
|---|---|
| BC (cap-aware lineups) | +10.0 [-2.0, +28.1] |
| S (streaming) | +12.0 [-27.7, +47.1] |
| SC (streaming + cap-aware) | +14.6 [-26.6, +53.4] |
| A (hold the draft roster) | -37.3 [-68.6, -3.5] |

H2H change vs B (all matchups): 2026 S/SC 13-7 vs 11-9 (+2 wins), BC 12-8 (+1). 2027 S/SC/BC 4-1 vs 3-2
(+1). Our real ESPN records were 10-10 and 2-3, so B alone (actual rosters + the v1 lineup job) is worth +1
win in each.

How to read this:
- **2025 is not evidence.** It's the tuning season, our real management that year was poor (actual 10,527, 3-17,
  B with the v1 lineup job = 13,010), and its projections use an in-sample fold. The +122/+163 is mostly
  "anyone actively managing beats a neglected roster".
- **In 2025-26, when we actually managed the team** (7 adds, all FAAB spent), greedy streaming starting from the draft
  roster is roughly break-even. It loses big in some weeks (wk 1: -217/-268, wk 17: -231) and wins steadily in others.
  B also contains our real ROS pickups, which the policy has to rediscover.
- **Cap-aware lineups** change the lineup only when the cap binds (5 of 45 matchups: +110, +126.5, +154,
  -17.5, -12.5). When the cap isn't reached they do nothing, so the downside is small, but n is tiny.
- **The $1-minimum rules (2025/26)** cap the season at 40 adds, and there the greedy policy spends them early
  and loses in 2026 (-62/-39 per matchup). In a $1-minimum league the policy needs a budget lever. In 2027 ($0) it doesn't bind.
- **Counterfactual limits:** the other 11 managers do exactly what they did, so they never react to us, never
  claim the men we drop, and never lose men to us at earlier processes. We assume we lose every contested claim. The
  IR proxy is coarse, undroppables aren't modeled, and our real trades (none in these seasons) are not replayed.
  Treat the streaming numbers as an optimistic bound under "others unchanged".
- **Disclosed:** before tuning, a debugging smoke run of the untuned, still-buggy policies on 2026 printed
  season totals (S 14,052 / SC 13,282 vs B 15,150). The bugs found afterwards (availability, rookies, the 2025
  fold) were fixed on 2025 only, and the grid and every choice above use 2025 only. Still, 2026 was seen
  once. The pre-registered test numbers are the ones in the table.

## Lever sensitivity (post-hoc, one lever at a time around the chosen SC; NOT used for any choice)

Lever names follow the planner design (PR #3). `fbb.streaming.DEFAULT_LEVERS` takes them as one dict.

| lever variant | 2025 | 2026 | 2027 |
|---|---|---|---|
| chosen (protect_top_n 8, min_gain 0) | +163.3 | +14.6 [-33, +57] | +14.6 [-64, +106] |
| ros_weight 0 / 1 (default 0.5) | +152.4 / +147.1 | +29.1 / +32.1 | +10.6 / +15.2 |
| churn_cost 5 / 10 | +144.1 / +141.2 | **+43.8 [+11.5, +75.8]** / +27.7 [+1.7, +54.4] | +4.6 / +32.3 |
| reserve_adds 2 | +148.2 | +30.1 | -6.1 |
| candidate_n 10 (default 30) | +142.9 | **+56.4 [+17.4, +92.9]** | +10.7 |
| cap_safety_games 1 / 3 | +139.5 / +134.7 | +28.9 / +26.0 | -14.4 / -20.7 |
| readd_cooldown_days 7 | +153.2 | +17.6 | +15.5 |
| max_adds_per_window 1 / 2 | no change | no change | no change |

The backtest is sensitive to **protect_top_n and min_gain** (the 2025 grid spans ~500 points), to
**churn_cost, candidate_n and ros_weight** (each moves 2026 by 15-40 per matchup, in a path-dependent,
non-monotone way), and to **cap_safety_games** (it costs points: plan to the exact cap). It's insensitive to
`readd_cooldown_days`. `max_adds_per_window` is NOT exercised by the sim, which files one claim per call and
loops. Only the $1-minimum budget (40 adds) moves results by more than the noise. The test intervals are wide
enough that none of these post-hoc variants should be adopted without a fresh pre-registered test.
`p_play_*` were not swept: the sim uses the defaults (healthy 1, DTD 0.75, Out 0).

## Recommended production policy

1. **Keep the current lineup job** (`lineup --send`). Ship cap-aware planning (`plan_cap` /
   `todays_starts`) only as a logged shadow decision first. It's +10/matchup [-2, +28] and only acts when the
   cap binds. Promote it after a pre-registered live comparison (or more seasons) excludes zero.
2. **Claims: recommend-only, not automatic.** Every Tue/Fri/Sun before 12:00 ET, call
   `fbb.streaming.recommend(...)` with: today's roster (12 + IR), the FA pool (kona `WAIVERS` minus men we
   dropped < 48 h ago), v1 values for each day from the claim's first playable day (the same day for a noon
   claim) through the day before the next process, plus the rest of the matchup, GP used and this matchup's
   cap = floor(32/7 x game days), and adds used (of 7). Post the ranked claims (add/drop/bid, with 2 backups
   sharing the drop) for libo to confirm. This follows his standing rule that claims are placed only after he confirms.
3. **IR first:** with IR lock on, any IR man no longer OUT blocks every claim. Fix it in the same window
   (swap with an OUT active man, or one ROSTER/EXECUTE `LINEUP 13->12` + `DROP`), then file. Under the baseline
   the proxy found 2 / 1 / 0 lost process days per season (2025 / 2026 / 2027).
4. **FAAB: bid $0** (the 2027 minimum). Our claims lose only to same-process competitors: 8-13 contested
   losses per season in the sim, and $0 bids won 19 of 58 claims in 2027. Spend FAAB only on a contested
   high-ROS target (a role change / rookie breakout) that libo flags, and keep the leftover for those, in line
   with libo's "make it count". The backtest gives no evidence that bids above $0 pay for streamers.
5. **Levers** (defaults in `DEFAULT_LEVERS`): protect_top_n 8-9, min_gain 0-4, ros_weight 0.5,
   cap_planning on, cap_safety_games 0, readd_cooldown_days 2, faab_mode "min". Re-test churn_cost (5) and
   candidate_n (10) pre-registered on next season's data before changing them.
