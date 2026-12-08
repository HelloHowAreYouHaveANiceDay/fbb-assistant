"""Offline G2 tuning and replay. No ESPN transport; store connections are read-only.

Run --tune first and commit selected tuning artifact before --test.
"""
import argparse
import datetime as dt
import json
from pathlib import Path

import sim
from auto_evaluate import audit, diagnostics, future
from evaluate import boot, summary, totals

ROOT = Path(__file__).resolve().parents[2]
TUNE = ROOT / 'docs/auto-claims-v2-tuning.json'
OUT = ROOT / 'docs/auto-claims-v2-results.json'
PARAMS = {'protect_top_n': 9, 'min_gain': 4.0, 'auto_drop_max_owned': 40.0}
ARMS = ('B', 'S', 'G', 'G2', 'H')


def observed_future(C, pid, day, n):
    value = future(C, pid, day, n)
    # Scheduled rows can extend beyond played box scores. Never call that observed.
    if not hasattr(C, '_last_observed_box'):
        C._last_observed_box = max(d for _, d in C.S.fp)
    end = (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()
    value['censored'] = end > C._last_observed_box
    return value


def diag(C, run):
    d = diagnostics(C, run, future_fn=observed_future)
    rows = d.pop('rows')
    claims = [r for r in rows if r['status'] == 'EXECUTED']
    regrets = [r for r in claims if r['regret14'] or r['regret28']]
    d['regret_claim_drops'] = len(regrets)
    d['regrets'] = regrets
    d['false_holds_g2'] = d.pop('good_swaps_held')
    d['held_s_swaps'] = sum(bool(r.get('blockers')) for r in claims)
    d['regret_union_including_top9_and_forced'] = d.pop('regret_union')
    return d


def contrast(a, b):
    diffs = [a[k] - b[k] for k in a]
    return {'n': len(diffs), 'mean': round(sum(diffs) / len(diffs), 2), 'ci95': boot(diffs)}


def tune():
    C = sim.Ctx(2025)
    S = sim.run(C, 'S', PARAMS)
    baseline = diag(C, S)['regret_claim_drops']
    rows = []
    for n in (7, 9, 11):
        for owned in (40.0, 100.0):
            p = {**PARAMS, 'auto_protect_top_n': n, 'auto_drop_max_owned': owned}
            run = sim.run(C, 'G2', p)
            d = diag(C, run)
            row = {'params': p, 'points': round(sum(totals(run).values()), 6),
                   'regrets': d['regret_claim_drops'], 'adds': run['season_adds'],
                   'drops': d['claim_drops'], 'qualifies': d['regret_claim_drops'] <= baseline / 2}
            rows.append(row)
            print('TUNING 2025', row, flush=True)
    qualified = [r for r in rows if r['qualifies']]
    def key(r):
        p = r['params']
        return (r['points'], -r['regrets'], p['auto_protect_top_n'], -p['auto_drop_max_owned'])
    chosen = max(qualified, key=key) if qualified else max(rows, key=lambda r: (-r['regrets'], *key(r)))
    d = {'season': 2025, 'baseline_S_regrets': baseline, 'rows': rows,
         'qualified_candidate_found': bool(qualified), 'chosen': chosen['params']}
    TUNE.write_text(json.dumps(d, indent=2) + '\n')
    print('SELECTED', d['chosen'], flush=True)


def test():
    tuning = json.loads(TUNE.read_text())
    params = tuning['chosen']
    result = {'prereg': 'bd7d3bf', 'reused_tests': True, 'params': params,
              'last_matchup': {'2027': 5}, 'audit': audit(), 'seasons': {}}
    pool = {a: {} for a in ARMS}
    for year in (2025, 2026, 2027):
        C = sim.Ctx(year, last_matchup=5 if year == 2027 else None)
        runs = {}
        for arm in ARMS:
            # Keep old G ownership default at 40 even if G2 chooses 100.
            p = params if arm in ('G2', 'S', 'H') else PARAMS
            runs[arm] = sim.run(C, arm, p)
            print('REPLAY', year, arm, runs[arm]['season_adds'], flush=True)
        season = {a: summary(C, r, runs['B']) for a, r in runs.items()}
        season['diagnostics'] = {a: diag(C, runs[a]) for a in ('S', 'G', 'G2', 'H')}
        season['contrasts'] = {'G2-' + b: contrast(totals(runs['G2']), totals(runs[b])) for b in ('B', 'S', 'H')}
        season['coverage'] = {'last_roster_date': C.S.date(max(C.S.daily)),
                              'last_scheduled_date': max(C.S.game_days),
                              'last_box_date': max(d for _, d in C.S.fp)}
        replay_dates = {C.S.date(sp) for sp in C.sps}
        def in_replay(ts):
            return dt.datetime.fromtimestamp(ts / 1000, sim.ET).date().isoformat() in replay_dates
        season['B']['historical_roster_removals'] = sum(team == sim.OUR_TEAM and in_replay(ts)
                                                       for ts, team, _ in C.R.drops())
        season['B']['historical_adds'] = sum(team == sim.OUR_TEAM and in_replay(ts)
                                           for ts, team, _, _ in C.R.adds())
        result['seasons'][str(year)] = season
        if year != 2025:
            for a in ARMS:
                pool[a].update({(year, m): v for m, v in totals(runs[a]).items()})
        OUT.write_text(json.dumps(result, indent=2) + '\n')
    result['pooled'] = {a: contrast(pool[a], pool['B']) for a in ARMS}
    result['pooled_contrasts'] = {'G2-' + b: contrast(pool['G2'], pool[b]) for b in ('S', 'H')}
    ds = {a: sum(result['seasons'][str(y)]['diagnostics'][a]['regret_claim_drops'] for y in (2026, 2027)) for a in ('S', 'G2')}
    result['gate'] = {'nonnegative_vs_B': result['pooled']['G2']['mean'] >= 0,
                      'noninferior_vs_S': result['pooled_contrasts']['G2-S']['ci95'][0] > -15,
                      'halved_regrets': ds['G2'] <= ds['S'] / 2, 'test_regrets': ds}
    result['passed'] = all(result['gate'][k] for k in ('nonnegative_vs_B', 'noninferior_vs_S', 'halved_regrets'))
    OUT.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'pooled': result['pooled'], 'contrasts': result['pooled_contrasts'], 'gate': result['gate'], 'passed': result['passed']}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=('tune', 'test'))
    args = parser.parse_args()
    (tune if args.stage == 'tune' else test)()
