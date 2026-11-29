# Design: the weekly planner and its levers

Status: proposed (design/weekly-planner). Read with docs/prior-art.md and the streaming backtest
(branch research/streaming).

## TL;DR

One planner makes every decision from one objective. It's re-solved on every hourly run, but
only today's actions are executed. The decisions it makes:
- the day's lineup,
- IR moves,
- claims (add, drop, bid) for the next Tue/Fri/Sun 12 PM ET process.

Everything we expect to tune lives in ONE lever set (`fbb/levers.py` defaults +
`config/levers.json` overrides). Every lever has:
- a meaning,
- a default,
- hard bounds,
- an owner kind (CALIBRATED from data, or POLICY tuned by backtest),
- a test proving it is connected.

Every decision row stores the lever snapshot it was made with. That makes any season result
attributable to the levers that produced it.

## Lessons carried over from ff-assistant (each cost real time there)

1. **Precedence must be explicit and printed.** In ff, stored levers silently deep-merged over
   code defaults, so a stale stored value won without anyone seeing it. Here:
   - the effective value = the code default, overridden by `config/levers.json`, nothing else;
   - `fbb levers show` prints each lever with its source;
   - the cron output's first line names the levers file hash.
2. **Prove a lever is connected before believing its null.** Every lever gets a fixture test.
   Moving the lever across its range must change the decision (or the logged objective) in a
   case built to be sensitive to it. A lever that can't move anything is a bug, not a finding.
3. **Measure against the baseline you will ship.** Retunes compare against the live lever set
   on the same backtest, paired by matchup, with intervals. They don't compare against a
   remembered number.
4. **Pre-register.** For each retune, the candidate grid and the decision rule are committed
   before any test-season number is seen.

## The decision problem (what the levers steer)

The state at a run:
- the date/time, and the matchup's days left;
- games used toward the 32-game cap;
- adds used out of 7;
- the roster with eligibility, IR, and the 48h waiver flags on our drops;
- FAAB left;
- the opponent's banked points and roster;
- the projections (mean, sd, and P(plays)).

The core computation for a candidate roster plan:
1. For each day, compute the best-k lineup value for k = 0..8 (assignment optimiser).
2. Run a cap DP over days with ESPN's crossing-day rule. That gives the week's distribution of
   our points.
3. Score: `U = P(win matchup) + ros_weight * ΔROS_value / ROS_SCALE - churn_cost * n_moves`.
   - Under `objective = "expected"`, P(win) is replaced by expected margin / MARGIN_SCALE.
   - ROS_SCALE and MARGIN_SCALE are fixed normalisers, not levers.

Candidate plans are enumerated at each claim window: top-N free agents × droppable men, up to
the adds left. The plan with the highest U wins, and its first-day actions are executed.

## The levers

Kind C = CALIBRATED: fitted to data, never tuned on win/loss. Kind P = POLICY: tuned by
backtest, then watched in-season. Kind S = SAFETY: a human decision, never auto-tuned.

### Objective

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `objective` | P | `p_win` | p_win, expected | what the planner maximises this week |
| `sd_scale` | C | 1.0 | 0.5-2.0 | multiplier on per-player game sd; fitted so predicted P(win) is calibrated on past matchups |
| `opp_lineup_model` | P | `optimal` | optimal, historical | the opponent's future starts: our optimiser on their roster, or their own historical start rate |

### Season vs. this week

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `ros_weight` | P | 1.0 | 0-5 | value of rest-of-season asset change relative to this week's win probability. The main anti-churn lever |
| `protect_top_n` | S | 6 | 0-12 | our top-N players by ROS value are never dropped |
| `ros_horizon_days` | P | 28 | 7-120 | how far ahead ROS value looks |
| `playoff_weight` | P | 1.0 | 1-3 | multiplier on ROS value accrued in playoff weeks (games then count more) |

### Pickups

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `min_gain` | P | 0.02 | 0-0.2 | minimum ΔU to make a claim. Below this, do nothing |
| `churn_cost` | P | 0.005 | 0-0.05 | U cost per add/drop. Discourages marginal flips |
| `reserve_adds` | P | 1 | 0-3 | adds held back for injury replacement until the last window of the matchup |
| `max_adds_per_window` | P | 3 | 1-7 | cap per Tue/Fri/Sun process |
| `candidate_n` | (compute) | 25 | 5-100 | free agents considered per window (search breadth, not strategy) |
| `readd_cooldown_days` | P | 7 | 0-30 | don't re-claim a man we dropped within this many days |

### FAAB ($40 season, $0 minimum, rolling priority)

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `faab_mode` | P | `zero` | zero, contested | `zero`: always bid $0. `contested`: bid when P(contested) × value beats the shadow price |
| `faab_shadow_price` | P | 1.0 | 0-5 | value of $1 kept, in ΔU units × 100. Scaled by weeks left |
| `faab_max_frac` | S | 0.25 | 0-1 | maximum share of remaining budget on one claim |
| `p_contested_model` | C | history | history | P(another team claims him at this window), fitted on 9 seasons of league claims |

### Games-played cap

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `cap_planning` | P | on | on, off | use the cap DP (crossing-day rule). Off = start everyone with a game |
| `cap_safety_games` | P | 0 | 0-3 | treat the cap as 32 - n when planning, as a hedge against late scratches skewing the crossing day |

### Availability (all calibrated from the 5PM injury reports vs. who actually played)

| lever | kind | default | bounds | meaning |
|---|---|---|---|---|
| `p_play_by_status` | C | fitted | per status 0-1 | P(plays) for Probable / Questionable / Doubtful / Out at decision time |
| `rerun_before_tip_min` | P | 45 | 15-120 | extra lineup run this many minutes before each tip window, after the latest report |

### Autonomy and safety (human decisions)

| lever | kind | default | meaning |
|---|---|---|---|
| `auto_lineup` | S | on | send lineup moves |
| `auto_ir` | S | on | send IR swaps and parks (no drops) |
| `auto_claims` | S | **recommend** | `recommend`: post the plan and wait for an OK. `on`: submit claims |
| `max_drops_per_day` | S | 2 | hard ceiling on drops in one day |
| `pause_file` | S | `data/PAUSE` | if present, the planner computes and posts but sends nothing |

## How we tune these into the season

1. **Calibration levers (C)** are refit weekly from new data, by script: `sd_scale`,
   `p_play_by_status`, `p_contested_model`. A refit changes `config/levers.json` through a PR
   that shows the calibration plot or table. These are never chosen by which value wins more.
2. **Policy levers (P)** are set by the backtest. The tuning season is 2024-25 and the check
   season is 2025-26, paired by matchup with intervals.
3. **Shadow mode in-season.** Each run evaluates 2-3 alternative lever sets beside the live one
   (e.g. `ros_weight` 0.5 / 1 / 2) and logs what each would have done. After the matchup, the
   simulator scores each alternative's decisions with actual box scores.
   - This is counterfactual: other managers' reactions are not modelled, and the writeup says so.
   - The weekly report shows the live set vs. the alternatives, cumulative, with intervals.
   - A lever changes only when the shadow evidence and the backtest agree, via a PR that
     records why.
4. **Safety levers (S)** change only when libo says so.

## Data contract

- `lineup_decision` and a new `plan_decision` table store:
  - the levers file hash and the full effective lever snapshot (JSON),
  - P(win) before and after the plan, and ΔROS,
  - the chosen actions and the top-3 rejected alternatives with their U.
- `shadow_decision` holds the same fields for each alternative lever set.
- These rows are what the weekly report and every retune read. Nothing is tuned from memory.

## Build order

1. `fbb/levers.py` (defaults, bounds, kinds, precedence, snapshot, hash) +
   `config/levers.json` + `fbb levers show`, with connected-lever tests (this PR).
2. Wire the existing lineup/IR job to log the lever snapshot.
3. Take `fbb/streaming.py` from research/streaming, and have it read its parameters from levers.
4. Build the P(win) objective, the cap DP and the claim enumerator behind `auto_claims=recommend`.
   It posts the plan at each claim window.
5. Add shadow mode and the weekly report.
6. Flip `auto_claims` to `on` only on libo's word, after a week of recommendations he agrees with.
