"""Summarise the mutant and tiny-database results, with 95% bootstrap intervals
that resample whole queries (2,000 resamples).

Run:  python -B summarize_mutants.py   -> results/scaled_summary.json and a printed table
"""
import json, random, pathlib, collections

R = pathlib.Path(__file__).resolve().parent / 'results'
rng = random.Random(1)
rng_extra = random.Random(5)                # separate draws for the unselected baseline
BOOT = 2000


def load(name):
    p = R / name
    return [r for r in json.loads(p.read_text())['results'] if 'error' not in r] if p.exists() else []


def ci(groups, num, den, gen=None):
    """Ratio sum(num)/sum(den) with a 95% bootstrap CI resampling queries."""
    vals = [(num(g), den(g)) for g in groups]
    vals = [v for v in vals if v[1] > 0] or [(0, 1)]
    point = sum(n for n, _ in vals) / sum(d for _, d in vals)
    bs = []
    for _ in range(BOOT):
        s = [vals[(gen or rng).randrange(len(vals))] for _ in vals]
        bs.append(sum(n for n, _ in s) / max(1e-12, sum(d for _, d in s)))
    bs.sort()
    return [round(point, 4), round(bs[int(0.025 * BOOT)], 4), round(bs[int(0.975 * BOOT)], 4)]


def mut_rows(res):
    out = []
    for r in res:
        for m, v in r['per_mut'].items():
            if v['witness_rows'] is not None:
                out.append(dict(qid=r['qid'], agg=r['agg'], tables=r['tables'], grouped='GROUP BY' in r['sql'], **v))
    return out


def merge_block(res):
    rows = mut_rows(res)
    byq = collections.defaultdict(list)
    for x in rows:
        byq[x['qid']].append(x)
    Q = list(byq.values())
    ok = lambda x, B: x[f'rr_B{B}'] != 'rekey_artifact'
    hid = lambda x, B: x[f'rr_B{B}'] not in ('killed', 'rekey_artifact')
    out = {'queries': len(res), 'mutants': sum(r['n_mutants'] for r in res),
           'catchable': sum(r['n_killable'] for r in res), 'witnessed': len(rows),
           'witness_rows_median': sorted(x['witness_rows'] for x in rows)[len(rows) // 2] if rows else None}
    for B in (1, 2, 3):
        out[f'B{B}'] = {
            'hidden_rate': ci(Q, lambda g: sum(hid(x, B) for x in g), lambda g: sum(ok(x, B) for x in g)),
            'query_share': ci(Q, lambda g: int(any(hid(x, B) for x in g)), lambda g: 1),
            'recovered_by_random_N25': ci(Q, lambda g: sum(hid(x, B) and x[f'm2_N25_B{B}'] for x in g), lambda g: sum(hid(x, B) for x in g)),
            'random_N10_catch': ci(res, lambda r: r.get(f'm2_N10_B{B}_killed', 0), lambda r: r['n_killable'] if f'm2_N10_B{B}_killed' in r else 0),
            'random_N25_catch': ci(res, lambda r: r.get(f'm2_N25_B{B}_killed', 0), lambda r: r['n_killable'] if f'm2_N25_B{B}_killed' in r else 0),
            'random_N50_catch': ci(res, lambda r: r.get(f'm2_N50_B{B}_killed', 0), lambda r: r['n_killable'] if f'm2_N50_B{B}_killed' in r else 0),
            'reasons': dict(collections.Counter(x[f'rr_B{B}'] for x in rows if hid(x, B))),
        }
        if B > 1:
            out[f'B{B}']['smart_placement_hidden_rate'] = ci(res, lambda r: r.get(f'opt_B{B}_masked', 0), lambda r: r['n_witnessed'] - r.get(f'opt_B{B}_artifact', 0) if f'opt_B{B}_masked' in r else 0)
        for N in (10, 25, 50):
            out[f'B{B}'][f'unselected_random_N{N}_catch'] = ci(res, lambda r: r.get(f'rand_N{N}_B{B}_killed', 0), lambda r: r['n_killable'] if f'rand_N{N}_B{B}_killed' in r else 0, gen=rng_extra)
    def brk(key):
        d = {}
        for k in sorted({str(x[key]) for x in rows}):
            g = [x for x in rows if str(x[key]) == k]
            d[k] = {'n': len(g), 'hidden_B1': round(sum(hid(x, 1) for x in g) / max(1, sum(ok(x, 1) for x in g)), 3),
                    'hidden_B2': round(sum(hid(x, 2) for x in g) / max(1, sum(ok(x, 2) for x in g)), 3)}
        return d
    out['by_aggregate'] = brk('agg')
    out['by_operator'] = brk('op')
    out['by_tables'] = brk('tables')
    out['by_grouped'] = brk('grouped')
    return out


def s1_block(res):
    res = [r for r in res if r.get('catchable')]
    out = {'queries': len(res)}
    for N in (5, 8, 12):
        out[f'N{N}'] = {
            'random': ci(res, lambda r: r[f'm2_N{N}'], lambda r: r['catchable']),
            'optimiser': ci(res, lambda r: r[f'cao_N{N}'], lambda r: r['catchable']),
            'gap_points': ci(res, lambda r: r[f'cao_N{N}'] - r[f'm2_N{N}'], lambda r: r['catchable']),
            'queries_gaining': ci(res, lambda r: int(r[f'cao_N{N}'] > r[f'm2_N{N}']), lambda r: 1),
        }
        if all(f'rand_N{N}' in r for r in res):
            out[f'N{N}']['unselected_random'] = ci(res, lambda r: r[f'rand_N{N}'], lambda r: r['catchable'], gen=rng_extra)
    return out


summary = {}
for tag, f in [('dev_flat', 'raw.json'), ('dev_nested', 'raw_nested.json'), ('train_flat', 'raw_train.json'), ('train_nested', 'raw_nested_train.json'),
               ('bird_flat', 'raw_bird.json'), ('bird_nested', 'raw_bird_nested.json')]:
    res = load(f)
    if res:
        summary[tag] = merge_block(res)
both = load('raw_train.json') + load('raw_nested_train.json')
if both:
    summary['train_all'] = merge_block(both)
bb = load('raw_bird.json') + load('raw_bird_nested.json')
if bb:
    summary['bird_all'] = merge_block(bb)
for tag, f in [('dev', 'raw_s1.json'), ('train', 'raw_s1_train.json'), ('bird', 'raw_s1_bird.json')]:
    res = load(f)
    if res:
        summary['s1_' + tag] = s1_block(res)
        for st in ('flat', 'nested'):
            summary[f's1_{tag}_{st}'] = s1_block([r for r in res if r.get('set') == st])
# check on the revised BIRD gold (kept last, so the bootstrap draws above do not depend on it)
b25 = load('raw_bird25.json') + load('raw_bird25_nested.json')
if b25:
    summary['bird25_all'] = merge_block(b25)
    res = load('raw_s1_bird25.json')
    if res:
        summary['s1_bird25'] = s1_block(res)
(R / 'scaled_summary.json').write_text(json.dumps(summary, indent=1))

for tag in ('train_all', 'train_flat', 'train_nested', 'dev_flat', 'bird_all', 'bird_flat', 'bird_nested', 'bird25_all'):
    s = summary.get(tag)
    if not s:
        continue
    print(f"\n{tag}: {s['queries']} queries, {s['mutants']} mutants, {s['catchable']} catchable, witness median {s['witness_rows_median']} rows")
    for B in (1, 2, 3):
        b = s[f'B{B}']
        print(f"  B={B} hidden {b['hidden_rate']} queries {b['query_share']} recovered {b['recovered_by_random_N25']} "
              f"rand10 {b['random_N10_catch']} rand25 {b['random_N25_catch']} smart {b.get('smart_placement_hidden_rate')}")
for tag in ('s1_train', 's1_train_flat', 's1_train_nested', 's1_dev', 's1_bird', 's1_bird25'):
    s = summary.get(tag)
    if s:
        print(f"\n{tag}: {s['queries']} queries")
        for N in (5, 8, 12):
            b = s[f'N{N}']
            print(f"  N={N} random {b['random']} optimiser {b['optimiser']} gap {b['gap_points']} gaining {b['queries_gaining']}")
