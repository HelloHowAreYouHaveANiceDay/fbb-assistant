# Prior art: optimising a season-long H2H-points fantasy basketball team

## TL;DR

Nothing published solves our exact problem. That problem is weekly H2H points under three
constraints: a 32-game cap with ESPN's crossing-day rule, waiver-only FAAB acquisitions at fixed
process times, and IR roster lock. Every piece of it does have a well-studied counterpart.

The practical formulation is a **rolling-horizon (model-predictive) weekly plan**, re-solved on
every run. It's an exact small dynamic program over days and games used, with adds enumerated at
the three claim windows. The objective is **P(win this matchup)** rather than expected points, and
a rest-of-season asset value term stops churn.

## Our problem, stated precisely

Each run we choose:
- the day's lineup,
- IR moves,
- claims (add, drop, FAAB bid) for the next Tue/Fri/Sun 12 PM ET process.

The constraints:
- 8 slots with positional eligibility.
- A 32-game cap.
- At most 7 adds per matchup.
- 12 roster spots plus 2 IR.
- A healthy man on IR blocks every claim.
- A dropped man sits on waivers for 48h.
- Undroppables can't be cut.

Uncertainty comes from minutes, injuries and other managers' claims. The payoff is a weekly H2H
win (home +10) and, ultimately, playoff odds.

## The cap rule (verified)

ESPN: "If a team starts a day below the limit, all stats from that day count, even if the day's
games push the team over the limit. Once a team starts a day at or over the limit, no further
stats count for the rest of the matchup." [1]

So the crossing day counts in full, and the best week arrives at the morning of a big slate just
under the limit, then crosses on it. Benching weak starters the day before can raise the total. [2]

## Relevant work, and what we take from each

1. **MIP for season-long fantasy draft + weekly lineups.** Becker & Sun build a mixed-integer
   model over the whole fantasy-football season, for the draft and weekly lineups together. They
   use predicted player performance and the true objective of winning the season. [3]
   - Take: one optimisation model with the season objective, not myopic daily greedy.
2. **Rolling-horizon transfer planning.** Fantasy Premier League work formulates squad selection
   as deterministic and robust MILPs. It extends this to multi-week rolling-horizon transfer
   planning. [4]
   - Take: FPL transfers are our adds, with a budget and limit. Plan several days ahead, execute
     only today's decision, then re-solve.
3. **Rolling-horizon policies for multistage stochastic programs.** These are the standard
   tractable approximation when the full stochastic problem is intractable; the paper gives
   guidance on how many stages to look ahead. [5]
   - Take: our horizon is short and natural (the rest of the matchup, plus a ROS value term).
4. **Integer programming for daily fantasy sports.** Hunter, Vielma & Zaman show that for
   top-heavy payoffs you should maximise expected score subject to a variance floor and a
   correlation cap, not expected score alone. [6]
   - Take: the objective must match the payoff. Ours is a binary H2H win, not total points.
5. **Strategic play and opponent modelling.** Haugh & Singal formulate DFS exactly for a
   risk-neutral player and relate it to mean-variance optimisation. They model opponents' team
   selections explicitly with a Dirichlet-multinomial process. [7]
   - Take: model rival managers' claim behaviour, estimated from 9 seasons of league history, to
     price contested pickups.
6. **Underdog variance.** Skinner shows that an underdog must accept higher-variance strategies
   and gives a method for how much mean to trade for variance. [8]
   - Take: when we trail late in the week, prefer high-variance starts and streams. When we lead,
     prefer the safe ones. That's P(win), not E[points].
7. **H2H fantasy basketball valuation.** Rosenof's H-scoring work optimises team construction for
   head-to-head formats, because the objective is computable once performance distributions are
   known. [9]
   - Take: the same "compute P(win) from distributions" approach, applied to points.
8. **Practitioner tools.**
   - HoopStreamLab's ESPN streaming planner checks every add/drop combination against all 30
     team schedules. It returns the plan with the most games played for your open spots and
     moves left. [10]
   - An open-source Yahoo 9-cat project pairs a deterministic optimiser (exact position-aware
     slot assignment, streaming ranker) with Claude Code agents that drive the browser. [11]
     That's the same architecture as ours.
   - Take: games-maximising enumeration is the baseline to beat. Ours adds projected points, the
     cap's crossing-day rule, waiver timing, IR lock and P(win).
9. **FAAB as budget-constrained first-price auctions.** There's theory on sequential auctions
   with budget-constrained bidders [12] and on first-price auctions with budget constraints [13].
   - Take: with a $0 minimum and rolling priority, priority is the main currency and dollars are
     a reserve. Bid above $0 only when a claim is contested and its value beats the option value
     of keeping the money. Contested-ness can be estimated from the league's own failed-claim
     history.

## The algorithm we propose (to backtest)

The weekly plan is a small exact DP, solved on every run (MPC).
- **State:** day d, games used g, adds used a, and the roster. The roster changes only at
  Tue/Fri/Sun claim windows.
- **Per day, per roster:** compute the best-k lineup value V_d(k) for k = 0..8 with the existing
  assignment optimiser.
- **Cap transition:** if g < 32 at the start of day d, all k games count. Otherwise nothing
  counts.
- **Adds:** at each window, enumerate the top-N free agents by marginal games×points in our open
  slots, crossed with droppable men ranked by ROS value. That's small (N≈20, drops≈4).
- **Objective:** P(our total + home bonus > opponent's projected total). Use normal
  approximations from per-player mean/variance, plus the opponent's own optimal-lineup
  projection.
- **Season term:** λ·ΔROS(asset value) penalises dropping real assets, with λ tuned on 2024-25.
- **FAAB:** bid $0 by default. Bid b > 0 only if P(contested) × value > the shadow price of b,
  with the shadow price set from the remaining budget and the remaining weeks.
- **IR:** handled first in each run (already live).

The gate is the same as for v1/v2: pre-register the plan, tune on 2024-25, test on 2025-26,
pair by matchup and report intervals. The streaming backtest in progress (branch
`research/streaming`) supplies the simulator this needs.

## Sources
1. https://support.espn.com/hc/en-us/articles/360056369011-Games-Played-Limit
2. https://fantasyhoopshq.com/blog/espn-fantasy-basketball-games-limit/
3. https://www.degruyterbrill.com/document/doi/10.1515/jqas-2013-0009/html
4. https://arxiv.org/html/2505.02170
5. https://arxiv.org/html/2102.04874v1
6. https://ar5iv.labs.arxiv.org/html/1604.01455
7. https://spiral.imperial.ac.uk/server/api/core/bitstreams/a1aef748-a483-485e-b81c-59f06cdfc50c/content
8. https://ar5iv.arxiv.org/html/1111.0693
9. https://arxiv.org/pdf/2501.00933
10. https://hoopstreamlab.com/
11. https://github.com/hmku/nba
12. https://arxiv.org/html/1209.1698v1
13. https://onlinelibrary.wiley.com/doi/abs/10.3982/TE2982
