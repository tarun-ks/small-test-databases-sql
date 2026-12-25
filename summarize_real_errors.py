"""Summarise one real-error result file, with 95% bootstrap intervals that resample
queries (2,000 resamples).

Run:  python -B summarize_real_errors.py raw_realerr_all.json [--agg | --nonagg]
      -> results/realerr_summary_all[_agg | _nonagg].json
"""
import json, random, collections, pathlib

import sys, re
from mutate import fix_quotes
R = pathlib.Path(__file__).resolve().parent / 'results'
SRC = sys.argv[1] if len(sys.argv) > 1 else 'raw_realerr_all.json'
SUF = SRC.replace('raw_realerr', '').replace('.json', '')
d = [r for r in json.loads((R / SRC).read_text())['results'] if 'error' not in r]
if '--agg' in sys.argv:
    d = [r for r in d if r['agg']]
    SUF += '_agg'
if '--nonagg' in sys.argv:
    d = [r for r in d if not r['agg']]
    SUF += '_nonagg'
base = lambda s: s.split('#')[0]
rng = random.Random(3)
FIX = ['separate', 'naive_B1', 'naive_B2', 'smart_B2', 'random25_B1', 'random25_B2']


def ci(groups, num, den, B=2000):
    v = [(num(g), den(g)) for g in groups]
    v = [x for x in v if x[1] > 0]
    pt = sum(a for a, _ in v) / sum(b for _, b in v)
    bs = sorted(sum(a for a, _ in s) / max(1e-12, sum(b for _, b in s)) for s in
                ([v[rng.randrange(len(v))] for _ in v] for _ in range(B)))
    return [round(pt, 3), round(bs[int(.025 * B)], 3), round(bs[int(.975 * B)], 3)]


out = {'queries': len(d)}
out['prediction_status'] = dict(collections.Counter(p['status'] for r in d for p in r['preds']))
per_sys = collections.defaultdict(collections.Counter)
for r in d:
    for s in r['systems_matching_gold_text']:
        per_sys[base(s)]['same_text_as_gold'] += 1
    for p in r['preds']:
        for s in p['systems']:
            per_sys[base(s)][p['status']] += 1
out['per_system'] = {s: dict(c) for s, c in per_sys.items()}
w = sorted(p['witness_rows'] for r in d for p in r['preds'] if p['status'] == 'wrong')
out['wrong_distinct'] = len(w)
out['wrong_witness_rows'] = {'median': w[len(w) // 2], 'p90': w[int(.9 * len(w))], 'max': w[-1], 'hist': dict(sorted(collections.Counter(w).items()))}
out['wrong_without_nulls'] = sum(1 for r in d for p in r['preds'] if p['status'] == 'wrong' and p['wrong_without_nulls'])

qw = [r for r in d if r.get('wrong_idx')]
out['queries_with_wrong'] = len(qw)
# string constants, after turning double-quoted strings into single-quoted ones (as the runs do)
lit = lambda s: sorted(m.replace("''", "'") for m in re.findall(r"'((?:[^']|'')*)'", fix_quotes(s)))
def caseonly(r, i):
    a, b = lit(r['gold']), lit(r['preds'][i - 1]['sql'])
    return a != b and [x.lower() for x in a] == [x.lower() for x in b]
out['queries_without_mutant_witness'] = sum(1 for r in qw if 'separate' not in r['fixtures'])
for subset in ('all_wrong', 'wrong_without_nulls', 'strict'):
    def ids(r):
        return [i for i in r['wrong_idx'] if subset == 'all_wrong'
                or (r['preds'][i - 1]['wrong_without_nulls'] and (subset != 'strict' or not caseonly(r, i)))]
    blk = {}
    for k in FIX:
        g = [r for r in qw if 'separate' in r['fixtures']]   # same queries for every fixture type
        blk[k] = ci(g, lambda r: sum(1 for i in ids(r) if i in r['fixtures'][k]), lambda r: len(ids(r)))
    blk['n'] = sum(len(ids(r)) for r in qw)
    blk['n_scored'] = sum(len(ids(r)) for r in qw if 'separate' in r['fixtures'])
    blk['queries_scored'] = sum(1 for r in qw if 'separate' in r['fixtures'])
    out['fixture_catch_rate_' + subset] = blk
# baselines added later get their own bootstrap draws, so the intervals above do not move
rng = random.Random(7)
NEW = {'random25_unselected_B1': 'random25_unselected_B1', 'random25_unselected_B2': 'random25_unselected_B2',
       'random25_plus_matched_B2': 'random25_plus_matched_B2'}
g = [r for r in qw if 'separate' in r['fixtures']]
fxs = lambda r, k: set(r['fixtures'].get(k, r['fixtures'].get('random25_B1', [])))
blk = {k: ci(g, lambda r: sum(1 for i in r['wrong_idx'] if i in fxs(r, k)), lambda r: len(r['wrong_idx'])) for k in NEW}
blk['mixed_naive_B1_plus_random25_B1'] = ci(g, lambda r: len(set(r['wrong_idx']) & (fxs(r, 'naive_B1') | fxs(r, 'random25_B1'))), lambda r: len(r['wrong_idx']))
rows_m = sorted(r['naive_B1_rows'] for r in g if 'naive_B1_rows' in r)
blk['naive_B1_rows'] = {'median': rows_m[len(rows_m) // 2], 'p90': rows_m[int(.9 * len(rows_m))]} if rows_m else None
# a second random database with exactly the merged database's rows per table
blk['random25_plus_exact_B2'] = ci(g, lambda r: sum(1 for i in r['wrong_idx'] if i in fxs(r, 'random25_plus_exact_B2')), lambda r: len(r['wrong_idx']))
# realized sizes of the second database: merged, matched (upper bound M) and exact
sz = [r for r in g if 'exact_rows' in r]
blk['second_db_rows_total'] = {'merged': sum(r['naive_B1_rows'] for r in sz), 'matched': sum(r['matched_rows'] for r in sz),
                               'exact': sum(r['exact_rows'] for r in sz), 'queries': len(sz),
                               'exact_short': sum(1 for r in sz if r['exact_rows'] < r['naive_B1_rows'])}
out['extra_baselines_all_wrong'] = blk
m = [r for r in qw if 'real_merge_B1_hidden' in r]
out['real_witness_merge_B1'] = {'queries': len(m), 'hidden': sum(r['real_merge_B1_hidden'] for r in m),
                                'of': sum(len(r['wrong_idx']) for r in m)}
(R / f'realerr_summary{SUF}.json').write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
