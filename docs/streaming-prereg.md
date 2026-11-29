# Streaming backtest: pre-registration

Written and committed BEFORE any policy result exists for a test season. The only thing tuned is the
small parameter grid below, and it is tuned on 2025 (NBA 2024-25) only.

## Question

Does automatic add/drop (streaming), with or without games-played-cap-aware lineups, score more for
our team (Barchskitball 211696, team 1) than what we actually did? If so, what should production
claim, when, and with what FAAB bid?

## Seasons

- Tuning: ESPN 2025 (NBA 2024-25).
- Test: ESPN 2026 (NBA 2025-26), and ESPN 2027 (2026-27) to date, completed matchups only.
- All matchups our team played (regular season and playoffs; playoff home bonus +15).

## Rules simulated (the 2027 live settings, primary)

- 8 starters/day (PG, SG, SF, PF, C, G, SG/SF, PF/C), 4 bench, 2 IR. Daily lineups.
- Games-played cap: limitValue 32/7 per day. The matchup cap is scaled by matchup length (exact
  scaling verified against `statBySlot.15` in our league's history before the sim runs, see
  docs/streaming.md). ESPN's rule (Fan Support "Games Played Limit"): a day that STARTS below the cap
  counts in full, even past the cap; from the first day that starts at or over the cap nothing counts.
  A game counts when the man is in a starting slot and plays (minutes > 0).
- Claims are processed only Tue/Fri/Sun 12:00 ET. Whether a noon claim plays the same day is
  verified from history (added man in the adding team's ESPN roster that day, in a starting slot,
  scoring) and the sim uses what the data shows. If the day's first NBA game starts before the
  process, the add plays from the next day.
- At most 7 acquisitions per matchup; no season limit; FAAB $40, our sim bids $0 (2027 minimum).
- A man dropped (by anyone) is claimable only at a process >= 48 h after the drop.
- A claim FAILS if, in reality, another team added the same man at the same process (we assume we
  lose every contested claim: we bid $0 and our rolling priority is unknown). Men another team
  added earlier are simply not in the pool. Claims are filed as a ranked list; a failed claim
  falls through to the next one. Each failure is counted.
- Roster 12 active + 2 IR. A man may sit on IR on a day he is listed Out on the official 5PM
  report, or sits in an IR slot on any real roster that day. When he is no longer eligible he comes
  back; if that makes 13 active, the lowest rest-of-season (ROS) non-core man is dropped.
- Undroppables: ESPN's historical list is not available; the core protection below never drops the
  top of the roster, which covers it. Stated as a limit.
- Other managers do exactly what they did in reality (they don't react to our claims).
- Trades we actually made are not replayed in the policies that start from the draft roster.

Secondary (sensitivity): the season's own historical rules, which differ in one way that binds:
minimum bid $1, i.e. at most 40 adds per season with the $40 budget.

## Projections (point-in-time)

- v1 features (`fbb.features_v1.Builder`, fed day by day, only games before the day) and v1
  coefficients refit rolling-origin as in research/v1 (2025 test: fit on 2023-24; 2026: on
  2023-24..2024-25; 2027: on 2023-24..2025-26). No test-season data in the coefficients.
- Today's lineup value: v1 with today's opponent; 0 when listed Out on that day's 5PM report,
  x0.75 for Questionable/Doubtful; 0 with no game.
- At a noon process on day D only the report of D-1 is known. Future-day value = v1 with that day's
  real opponent, using state as of D, times availability (0 if Out on the latest known report AND
  he missed his team's last game; else 1).
- ROS rate = v1 per-game prediction with neutral context as of D (same availability rule).
- Scoring is always ACTUAL league points from box scores (PTS 1, REB 1, AST 1.5, STL 2, BLK 2.5,
  TO -1, FGM 1, FGA -1, FTM 1, FTA -1, 3PM 0.5; no technicals/flagrants in box scores).

## Policies

- **B (baseline)**: our ACTUAL daily roster (ESPN's own point-in-time roster, incl. IR), lineups
  from `fbb.lineup.optimise` on v1 values each day (production behaviour: start the best men every
  day, no cap planning).
- **BC**: B's rosters, cap-aware lineups (below). Isolates the lineup-planning value.
- **A (hold)**: draft roster, no claims (forced IR-return drops only).
- **S (greedy streaming)**: start from the draft roster. At each process: for every FA x in the pool
  and every droppable y (not among our top `core_n` by ROS rate), gain = projected lineup points
  of (roster - y + x) minus roster, over the horizon from the add's first playable day to the day
  before the next process, minus the asset cost max(0, ros(y) - ros(x)) x games(y, next 14 days
  after the horizon) x 0.5. Claim the best (x, y) with gain > `min_gain`, re-evaluate and repeat
  (up to the matchup limit), ranked chain with fall-through on failures. Lineups as B.
- **SC**: S plus cap-aware lineups AND cap-aware claim valuation (horizon value computed with the
  same cap DP for the days inside the current matchup).

Cap-aware lineup (BC, SC): each day, for the rest of the matchup, a DP over days with state = games
counted so far; on each day choose k = how many of the day's best projected starts to use (best-k
of the optimiser's starters). A day that starts below the cap counts in full (so the plan uses the
overflow day on purpose). Execute today's k, re-plan tomorrow with updated actual GP.

## Tuning grid (2025 only)

`core_n` in {7, 8, 9, 10} x `min_gain` in {0, 4, 8, 12} projected points; separately for S and SC.
Chosen = highest 2025 total points. Ties -> larger core_n, larger min_gain (fewer moves).

## Metrics (per season; test seasons pooled where stated)

- Total counted points per policy vs B; per-matchup paired difference, mean and 95% bootstrap
  interval (2,000 resamples of matchups).
- Adds per matchup, claims that would have failed (contested), FAAB spent.
- H2H record vs the real opponents' actual ESPN scores, with our home bonus (+10, +15 playoffs).
- Reference: what we actually scored on ESPN, and B's scoring check against it.

## Decision rule

- Recommend automatic streaming (the better of S/SC on 2025) only if its pooled test per-matchup
  gain over B has a 95% interval excluding zero. Otherwise recommend recommend-only claims.
- Recommend cap-aware lineups if BC - B pooled test interval excludes zero (or is >= 0 with no
  losing matchups attributable to it); otherwise keep the current lineup job.
- A counterfactual cannot show how the other 11 managers would react to our claims; the result is an
  upper-ish bound on streaming value under "others unchanged", and that is said with every number.
