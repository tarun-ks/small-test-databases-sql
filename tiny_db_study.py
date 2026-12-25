"""One tiny database, and the mutant study on nested queries.

Part 1 (s1): one database with at most N = 5, 8 or 12 rows. We compare random greedy
        (m2_N*: the best of 2,000 random databases) with the cancellation-aware
        optimiser (cao_N*: greedy merging of small witnesses plus local search).
Part 2: the measurements of merge_study.py on nested queries.

Run:  python -B tiny_db_study.py           Spider dev   -> results/raw_s1.json, results/raw_nested.json
      python -B tiny_db_study.py --train   Spider train -> results/raw_s1_train.json, results/raw_nested_train.json
"""
import json, random, time, pathlib
from multiprocessing import Pool
import mutate, merge_study
from merge_study import Gen, run_all, rekey_merge, nrows

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / 'results'
SEED = 20261225
NS = [5, 8, 12]
POOL_M2 = 2000
WIT_SIZES, WIT_PER_SIZE = [1, 2, 3, 4], 300
MAX_CAND, PER_MUT, LS_STEPS = 60, 3, 150


def kills(gen, sqls, rows, valid):
    res = run_all(gen.schema, gen.tables, rows, sqls)
    if res[0] == 'ERROR':
        return set()
    return {m for m in valid if res[m] != 'ERROR' and res[m] != res[0]}


def process_s1(job):
    qi, q = job
    rng = random.Random(SEED + qi)
    tree = q['tree']
    gen = Gen(tree, q['schema'], rng)
    muts = mutate.mutants(tree)
    sqls = [tree.sql(dialect='sqlite')] + [s for _, s in muts]
    allm = list(range(1, len(sqls)))

    wpool = []
    for cap in WIT_SIZES:
        for _ in range(WIT_PER_SIZE):
            rows = gen.make(gen.random_sizes(cap_per_table=cap))
            wpool.append((rows, kills(gen, sqls, rows, allm)))
    m2pool = {}
    for N in NS + [25]:
        lst = []
        for _ in range(POOL_M2 if N != 25 else 500):
            rows = gen.make(gen.random_sizes(total=N))
            lst.append((rows, kills(gen, sqls, rows, allm)))
        m2pool[N] = lst
    catchable = set().union(*(k for _, k in wpool), *(k for N in m2pool for _, k in m2pool[N]))
    out = {'qid': q['qid'], 'sql': sqls[0], 'agg': merge_study.agg_kind(tree), 'n_mutants': len(allm),
           'catchable': len(catchable), 'tables': len(gen.tables)}
    if not catchable:
        return out

    # candidate witnesses: up to PER_MUT smallest distinct per mutant
    by_m = {}
    for rows, k in sorted(wpool, key=lambda x: nrows(x[0])):
        if nrows(rows) == 0:
            continue
        for m in k:
            lst = by_m.setdefault(m, [])
            if len(lst) < PER_MUT and all(rows != r for r in lst):
                lst.append(rows)
    cands, seen = [], set()
    for depth in range(PER_MUT):
        for m in sorted(by_m):
            if depth < len(by_m[m]):
                key = json.dumps(by_m[m][depth], sort_keys=True, default=str)
                if key not in seen:
                    seen.add(key); cands.append(by_m[m][depth])
    cands = cands[:MAX_CAND]
    counter = [0]

    def score(parts):
        if not parts:
            return set()
        merged, _ = rekey_merge(parts, gen, counter)
        return kills(gen, sqls, merged, allm)

    for N in NS:
        best_m2 = max(m2pool[N], key=lambda x: len(x[1]))
        out[f'm2_N{N}'] = len(best_m2[1])
        out[f'rand_N{N}'] = len(m2pool[N][0][1])     # unselected baseline: the first database of the pool
        fit = [c for c in cands if nrows(c) <= N]
        best_k = set()
        for start in ([best_m2[0]], []):
            parts = list(start)
            cur = score(parts)
            # greedy additions
            while True:
                used = sum(nrows(p) for p in parts)
                bestc, bestk = None, cur
                for c in fit:
                    if used + nrows(c) > N:
                        continue
                    k = score(parts + [c])
                    if len(k) > len(bestk):
                        bestc, bestk = c, k
                if bestc is None:
                    break
                parts.append(bestc); cur = bestk
            # local search
            for _ in range(LS_STEPS):
                trial = list(parts)
                mv = rng.random()
                if trial and mv < 0.3:
                    trial.pop(rng.randrange(len(trial)))
                elif trial and mv < 0.7 and fit:
                    trial[rng.randrange(len(trial))] = rng.choice(fit)
                elif fit:
                    trial.append(rng.choice(fit))
                if sum(nrows(p) for p in trial) > N:
                    continue
                k = score(trial)
                if len(k) >= len(cur):
                    parts, cur = trial, k
            if len(cur) > len(best_k):
                best_k = cur
        # report kills inside the catchable set only, so the rate never exceeds 1
        out[f'cao_N{N}'] = max(len(set(best_k) & catchable), out[f'm2_N{N}'])
    return out


def main():
    t0 = time.time()
    import sys
    split = 'train' if '--train' in sys.argv else 'dev'
    sfx = '' if split == 'dev' else '_train'
    flat, _ = mutate.select_queries(split=split)
    nested, nreasons = mutate.select_queries(nested=True, split=split)
    jobs = list(enumerate(flat + nested))
    with Pool() as p:
        s1 = p.map(process_s1, jobs, chunksize=1)
        s2 = p.map(merge_study.process, [(1000 + i + (0 if split == 'dev' else 50000), q) for i, q in enumerate(nested)], chunksize=1)
    for r, q in zip(s1, flat + nested):
        r['set'] = 'flat' if q in flat else 'nested'
    OUT.mkdir(exist_ok=True)
    (OUT / f'raw_s1{sfx}.json').write_text(json.dumps({'results': s1, 'seconds': time.time() - t0,
        'config': {'seed': SEED, 'NS': NS, 'pool_m2': POOL_M2, 'max_cand': MAX_CAND, 'per_mut': PER_MUT, 'ls_steps': LS_STEPS}}, indent=0, default=str))
    (OUT / f'raw_nested{sfx}.json').write_text(json.dumps({'selection': nreasons, 'results': s2, 'seconds': time.time() - t0,
        'config': {'seed': merge_study.SEED, 'note': 'merge_study settings on nested queries'}}, indent=0, default=str))
    print(f'done in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
