"""Read-only, preregistered guarded-claims evaluation. No ESPN calls or store writes.

Run after build.py, fit_folds.py, precompute.py for 2025/26/27. Results and complete
claim/drop diagnostics persist after every season, so interrupted runs lose no seasons.
"""
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

import sim
from evaluate import boot, summary, totals

OUT = Path(__file__).resolve().parent / 'out'
PARAMS = {'protect_top_n': 9, 'min_gain': 4.0, 'auto_drop_max_owned': 40.0, 'legacy_diagnostics': True}
LAST = {2027: 5}  # freeze: cached daily truth ends during matchup 6


def future(C, pid, day, n):
    end = (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()
    vals = [v for (p, d), v in C.S.fp.items() if p == pid and day <= d < end]
    return {'total': round(sum(vals), 2), 'gp': len(vals),
            'ppg': round(sum(vals) / len(vals), 3) if vals else None,
            'censored': end > max(C.S.game_days)}


def diagnostics(C, run, future_fn=future):
    rows = []
    for x in run['log']:
        if x['status'] not in ('EXECUTED', 'FORCED_IR_DROP') or x['drop'] is None:
            continue
        day, pid = x['date'], x['drop']
        ts = sim.noon_ms(day)
        owners = {team for acquired, team, player, _ in C.R.adds()
                  if player == pid and team != sim.OUR_TEAM and ts <= acquired - 1 <= ts + 96 * 3600000}
        already = any(pid in roster for team, roster in C.R.at(ts).items() if team != sim.OUR_TEAM)
        d = {**x, 'already_other_owned': already, 'other_teams_96h': sorted(owners), 'reclaimed': bool(owners),
             'ownership_censored': C.S.sp(day) + 4 > max(C.S.daily)}
        for n in (14, 28):
            drop, add = future_fn(C, pid, day, n), future_fn(C, x['add'], day, n)
            d[str(n)] = {'drop': drop, 'add': add}
            d['regret' + str(n)] = (bool(owners) and not d['ownership_censored']
                and not drop['censored'] and not add['censored']
                and drop['ppg'] is not None and add['ppg'] is not None and drop['ppg'] > add['ppg'])
        ds = d['14']['drop']
        roster_scores = sorted([future_fn(C, p, day, 14)['total'] for p in x.get('roster', [])], reverse=True)
        d['top9_regret'] = (bool(owners) and not d['ownership_censored'] and not ds['censored']
                            and len(roster_scores) >= 9 and ds['total'] >= roster_scores[8])
        d['regret'] = d['regret14'] or d['regret28'] or d['top9_regret']
        d['ppg_loss14'] = round((ds['ppg'] or 0) - (d['14']['add']['ppg'] or 0), 3)
        rows.append(d)
    good = [d for d in rows if d['status'] == 'EXECUTED' and not d['14']['drop']['censored'] and not d['14']['add']['censored']
            and d['14']['add']['total'] > d['14']['drop']['total']]
    held_good = [d for d in good if d.get('blockers')]
    return {'drops': len(rows), 'claim_drops': sum(d['status'] == 'EXECUTED' for d in rows),
            'forced_ir_drops': sum(d['status'] == 'FORCED_IR_DROP' for d in rows),
            'already_other_owned': sum(d['already_other_owned'] for d in rows),
            'newly_other_owned96h': sum(d['reclaimed'] and not d['already_other_owned'] for d in rows),
            'reclaimed96h': sum(d['reclaimed'] for d in rows),
            'regret14': sum(d['regret14'] for d in rows), 'regret28': sum(d['regret28'] for d in rows),
            'top9_regret': sum(d['top9_regret'] for d in rows), 'regret_union': sum(d['regret'] for d in rows),
            'ownership_censored': sum(d['ownership_censored'] for d in rows),
            'outcome_censored14': sum(d['14']['drop']['censored'] for d in rows),
            'outcome_censored28': sum(d['28']['drop']['censored'] for d in rows),
            'good_swaps': len(good), 'good_swaps_held': len(held_good),
            'worst': sorted([d for d in rows if d['regret']], key=lambda d: -d['ppg_loss14'])[:5],
            'rows': rows}


def audit():
    con = sim.connect()
    out = []
    for kind, year, n, lo, hi in con.execute("SELECT kind,season,count(*),min(fetched_at),max(fetched_at) FROM raw_snapshot WHERE kind IN ('hist_players','players_top') AND season>=2025 GROUP BY kind,season"):
        pl = json.loads(con.execute('SELECT payload FROM raw_snapshot WHERE kind=? AND season=? LIMIT 1', (kind, year)).fetchone()[0])
        out.append({'kind': kind, 'season': year, 'snapshots': n, 'fetched_from': lo, 'fetched_to': hi,
                    'players': len(pl), 'with_ownership': sum('own' in p or 'ownership' in p for p in pl),
                    'with_projection': sum(any(s.get('statSourceId') == 1 for s in p.get('stats', [])) for p in pl)})
    return out


def main():
    result = {'params': PARAMS, 'last_matchup': LAST, 'audit': audit(), 'seasons': {}}
    pooled = defaultdict(list)
    for year in (2025, 2026, 2027):
        C = sim.Ctx(year, last_matchup=LAST.get(year))
        runs = {}
        for policy in ('B', 'S', 'G', 'H', 'Gcap'):
            runs[policy] = sim.run(C, policy, PARAMS)
            print(year, policy, runs[policy]['season_adds'], flush=True)
        runs['S0'] = sim.run(C, 'S', {**PARAMS, 'min_gain': 0.0})
        print(year, 'S0 (prior study settings)', runs['S0']['season_adds'], flush=True)
        res = {p: summary(C, run, runs['B']) for p, run in runs.items()}
        res['diagnostics'] = {p: diagnostics(C, runs[p]) for p in ('S', 'G', 'H', 'Gcap')}
        res['last_roster_date'] = C.S.date(max(C.S.daily))
        res['last_box_date'] = max(C.S.game_days)
        # Historical $1 FAAB / $40 season-budget sensitivity; no optimization.
        if year != 2027:
            res['historical_budget'] = {p: summary(C, sim.run(C, p, PARAMS, season_add_cap=40), runs['B'])
                                        for p in ('S', 'G', 'H')}
        result['seasons'][year] = res
        (OUT / 'auto_results.json').write_text(json.dumps(result, indent=1))
        if year != 2025:
            for a, b in (('S', 'B'), ('S0', 'B'), ('G', 'B'), ('H', 'B'), ('G', 'S'), ('G', 'S0'), ('G', 'H'), ('Gcap', 'B')):
                aa, bb = totals(runs[a]), totals(runs[b])
                pooled[a + '-' + b].extend(aa[k] - bb[k] for k in aa)
    result['pooled_tests'] = {key: {'n': len(v), 'mean': round(sum(v) / len(v), 2), 'ci95': boot(v)} for key, v in pooled.items()}
    (OUT / 'auto_results.json').write_text(json.dumps(result, indent=1))
    print(json.dumps(result['pooled_tests']))


if __name__ == '__main__':
    main()
