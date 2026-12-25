"""Mutant study: witnesses, merging and random greedy fixtures for one set of queries.

For each gold query we generate mutants, find the smallest random database (witness)
that separates each mutant, and then measure, for B = 1, 2, 3 databases:
  rr_B*     naive merge: witnesses dealt round-robin into B databases and merged
  opt_B*    smart placement: 60 steps of local search over the witness placement
  m2_N*_B*  random greedy: the B best of 2,000 random databases with at most N rows

Run:  python -B merge_study.py               Spider dev   -> results/raw.json
      python -B merge_study.py --train       Spider train -> results/raw_train.json
      python -B merge_study.py --seed 7771   Spider dev, another seed -> results/raw_seed7771.json
      python -B merge_study.py --quick       first 8 Spider dev queries (smoke test)
Nested queries are run by tiny_db_study.py, and BIRD by bird_study.py.
"""
import sys, json, csv, random, sqlite3, pathlib, time, itertools
from multiprocessing import Pool
from sqlglot import exp
import mutate

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / 'results'
SEED = 20261224
if '--seed' in sys.argv:
    SEED = int(sys.argv[sys.argv.index('--seed') + 1])
WIT_SIZES = [1, 2, 3, 4, 6]          # max rows per table in witness search
WIT_PER_SIZE = 300
M2_BUDGETS = [10, 25, 50]            # max total rows per database
M2_POOL = 2000
BS = [1, 2, 3]
RANDOM_ASSIGN = 20
OPT_STEPS = 60


# ---------------------------------------------------------------- schema helpers

def query_tables(tree, schema):
    names = {t.name.lower() for t in tree.find_all(exp.Table)}
    return [t for t in schema['cols'] if t.lower() in names]


def topo(tables, fk):
    deps = {t: {pt for (ct, _), (pt, _) in fk if ct == t and pt in tables and pt != t} for t in tables}
    order, done = [], set()
    while len(order) < len(tables):
        ready = [t for t in tables if t not in done and deps[t] <= done]
        if not ready:                                   # cycle: break arbitrarily
            ready = [next(t for t in tables if t not in done)]
        for t in ready:
            order.append(t); done.add(t)
    return order


class Gen:
    """Random legal databases for one query's tables."""

    def __init__(self, tree, schema, rng):
        self.rng = rng
        self.null_fk, self.null_col = 0.05, 0.08          # set both to 0 for NULL-free databases
        self.schema = schema
        self.tables = query_tables(tree, schema)
        self.order = topo(self.tables, schema['fk'])
        self.dom = mutate.literal_domains(tree)
        self.fk = {(ct, cc): (pt, pc) for (ct, cc), (pt, pc) in schema['fk'] if ct in self.tables and pt in self.tables}

    def domain(self, col, typ):
        base = [0, 1, 2] if typ in ('number', 'boolean') else (['2010-01-01', '2015-06-01'] if typ == 'time' else ['a', 'b'])
        return sorted(self.dom.get(col.lower(), set()) | set(base), key=repr)

    def make(self, sizes):
        rows = {}
        for t in self.order:
            cols = self.schema['cols'][t]
            pk = self.schema['pk'][t]
            n = sizes[t]
            used, out = set(), []
            for _ in range(n * 4):
                if len(out) >= n:
                    break
                r = []
                for name, typ in cols:
                    ref = self.fk.get((t, name))
                    if ref and ref[0] != t:
                        pv = [row[[c for c, _ in self.schema['cols'][ref[0]]].index(ref[1])] for row in rows.get(ref[0], [])]
                        v = self.rng.choice(pv) if pv and self.rng.random() > self.null_fk else None
                    elif name in pk:
                        d = self.domain(name, typ)
                        v = self.rng.choice(d + list(range(3, 3 + n)) if typ == 'number' else d + [f'k{i}' for i in range(n)])
                    else:
                        v = None if self.rng.random() < self.null_col else self.rng.choice(self.domain(name, typ))
                    r.append(v)
                key = tuple(r[[c for c, _ in cols].index(p)] for p in pk) if pk else None
                if key is not None and (key in used or any(k is None for k in key)):
                    continue
                if key is not None:
                    used.add(key)
                out.append(tuple(r))
            rows[t] = out
        return rows

    def random_sizes(self, cap_per_table=None, total=None):
        if total is not None:
            k = len(self.tables)
            cuts = sorted(self.rng.randint(0, total) for _ in range(k - 1))
            parts = [b - a for a, b in zip([0] + cuts, cuts + [total])]
            return {t: self.rng.randint(0, p) if p else 0 for t, p in zip(self.tables, parts)}
        return {t: self.rng.randint(1, cap_per_table) for t in self.tables}


# ---------------------------------------------------------------- execution

def run_all(schema, tables, rows, sqls):
    con = sqlite3.connect(':memory:')
    for t in tables:
        cols = schema['cols'][t]
        con.execute(f'CREATE TABLE "{t}" (' + ', '.join(f'"{c}" {"NUMERIC" if ty in ("number", "boolean") else "TEXT"}' for c, ty in cols) + ')')
        if rows.get(t):
            con.executemany(f'INSERT INTO "{t}" VALUES (' + ','.join('?' * len(cols)) + ')', rows[t])
    res = []
    for s in sqls:
        try:
            out = con.execute(s).fetchall()
            res.append(tuple(sorted((tuple(round(v, 6) if isinstance(v, float) else v for v in r) for r in out), key=repr)))
        except Exception:
            res.append('ERROR')
    con.close()
    return res


def nrows(rows):
    return sum(len(v) for v in rows.values())


# ---------------------------------------------------------------- merging with re-keying

def rekey_merge(parts, gen, counter):
    """Union of witness databases, renaming primary keys that collide and following FKs."""
    schema = gen.schema
    merged = {t: [] for t in gen.tables}
    used = {t: set() for t in gen.tables}
    comps = []
    for rows in parts:
        mapping = {}
        comp = {t: [] for t in gen.tables}
        for t in gen.order:
            cols = [c for c, _ in schema['cols'][t]]
            types = dict(schema['cols'][t])
            pk = schema['pk'][t]
            for r in rows.get(t, []):
                r = list(r)
                for i, c in enumerate(cols):
                    ref = gen.fk.get((t, c))
                    if ref and r[i] is not None and (ref[0], ref[1], r[i]) in mapping:
                        r[i] = mapping[(ref[0], ref[1], r[i])]
                if pk:
                    key = tuple(r[cols.index(p)] for p in pk)
                    if key in used[t]:
                        p = pk[0]                      # rename the first key column
                        i = cols.index(p)
                        counter[0] += 1
                        new = 100000 + counter[0] if types[p] == 'number' else f'fresh{counter[0]}'
                        mapping[(t, p, r[i])] = new
                        r[i] = new
                        key = tuple(r[cols.index(p)] for p in pk)
                    used[t].add(key)
                merged[t].append(tuple(r))
                comp[t].append(tuple(r))
        comps.append(comp)
    return merged, comps


def suite_kills(gen, sqls, base_idx, witnesses, assign, B, counter):
    """Return (killed set over mutants, per-db merged rows and components)."""
    killed, dbs = set(), []
    for b in range(B):
        members = [w for w, a in zip(witnesses, assign) if a == b]
        if not members:
            dbs.append(({}, [], []))
            continue
        merged, comps = rekey_merge([w['rows'] for w in members], gen, counter)
        res = run_all(gen.schema, gen.tables, merged, sqls)
        for m in range(1, len(sqls)):
            if res[m] != 'ERROR' and res[m] != res[0]:
                killed.add(m)
        dbs.append((merged, comps, members, res))
    return killed, dbs


# ---------------------------------------------------------------- one query

def scalar(res):
    if isinstance(res, tuple) and len(res) == 1 and len(res[0]) == 1 and isinstance(res[0][0], (int, float)):
        return float(res[0][0])
    if isinstance(res, tuple) and len(res) == 1 and len(res[0]) == 1 and res[0][0] is None:
        return 0.0
    return None


def classify(gen, sqls, m, comps):
    """Why is mutant m masked in a merged db made of these components?"""
    diffs, scal = [], True
    for comp in comps:
        r = run_all(gen.schema, gen.tables, comp, [sqls[0], sqls[m]])
        a, b = scalar(r[0]), scalar(r[1])
        if a is None or b is None:
            scal = False
            break
        diffs.append(b - a)
    if not scal:
        return 'grouped_or_nonscalar'
    nz = [d for d in diffs if abs(d) > 1e-9]
    if len(nz) >= 2 and abs(sum(diffs)) < 1e-9:
        return 'additive_cancellation'
    return 'nonadditive_interaction'


def agg_kind(tree):
    kinds = set()
    for n in tree.walk():
        if isinstance(n, exp.Count):
            kinds.add('count_distinct' if isinstance(n.this, exp.Distinct) else 'count')
        elif isinstance(n, exp.Sum):
            kinds.add('sum')
        elif isinstance(n, exp.Avg):
            kinds.add('avg')
    return '+'.join(sorted(kinds))


def process(job):
    qi, q = job
    rng = random.Random(SEED + qi)
    tree = q['tree']
    gen = Gen(tree, q['schema'], rng)
    base = tree.sql(dialect='sqlite')
    muts = mutate.mutants(tree)
    sqls = [base] + [s for _, s in muts]
    ops = [None] + [o for o, _ in muts]
    counter = [0]

    # witness pool
    pool = []
    for cap in WIT_SIZES:
        for _ in range(WIT_PER_SIZE):
            rows = gen.make(gen.random_sizes(cap_per_table=cap))
            pool.append((rows, run_all(gen.schema, gen.tables, rows, sqls)))
    if all(r[0] == 'ERROR' for _, r in pool):
        return {'qid': q['qid'], 'error': 'original fails'}
    valid = [m for m in range(1, len(sqls)) if not all(r[m] == 'ERROR' for _, r in pool)]

    # random pools for the random greedy fixtures
    m2 = {}
    for N in M2_BUDGETS:
        p2 = []
        for _ in range(M2_POOL):
            rows = gen.make(gen.random_sizes(total=N))
            p2.append(run_all(gen.schema, gen.tables, rows, sqls))
        m2[N] = p2

    witness = {}
    for m in valid:
        best = None
        for rows, res in pool:
            if res[m] != 'ERROR' and res[0] != 'ERROR' and res[m] != res[0]:
                if best is None or nrows(rows) < nrows(best):
                    best = rows
        if best is not None:
            witness[m] = best
    killable = set(witness)
    for N in M2_BUDGETS:
        for res in m2[N]:
            killable |= {m for m in valid if res[m] != 'ERROR' and res[0] != 'ERROR' and res[m] != res[0]}
    witnessed = sorted(witness)

    wlist = [{'m': m, 'rows': witness[m]} for m in witnessed]

    per_mut = {m: {'op': ops[m], 'witness_rows': nrows(witness[m]) if m in witness else None,
                   'killable': m in killable} for m in valid}
    summary = {'qid': q['qid'], 'db': q['db'], 'sql': base, 'agg': agg_kind(tree),
               'n_mutants': len(valid), 'n_killable': len(killable), 'n_witnessed': len(witnessed),
               'n_equiv': len(valid) - len(killable), 'tables': len(gen.tables)}

    def evaluate(assign, B):
        killed, dbs = suite_kills(gen, sqls, 0, wlist, assign, B, counter)
        return killed, dbs

    for B in BS:
        if not wlist:
            continue
        # round robin
        rr = [i % B for i in range(len(wlist))]
        killed, dbs = evaluate(rr, B)
        masked = [w['m'] for w in wlist if w['m'] not in killed]
        reasons = {}
        for b, db in enumerate(dbs):
            if len(db) < 4:
                continue
            merged, comps, members, res = db
            for j, w in enumerate(members):
                if w['m'] in masked:
                    # own component alone after re-keying
                    alone = run_all(gen.schema, gen.tables, comps[j], [sqls[0], sqls[w['m']]])
                    if alone[0] == alone[1]:
                        reasons[w['m']] = 'rekey_artifact'
                    else:
                        reasons[w['m']] = classify(gen, sqls, w['m'], comps)
        for m in witnessed:
            per_mut[m][f'rr_B{B}'] = reasons.get(m, 'killed')
        summary[f'rr_B{B}_masked'] = sum(1 for m in masked if reasons.get(m) != 'rekey_artifact')
        summary[f'rr_B{B}_artifact'] = sum(1 for m in masked if reasons.get(m) == 'rekey_artifact')

        # random assignments
        rmask = []
        for _ in range(RANDOM_ASSIGN):
            a = [rng.randrange(B) for _ in wlist]
            k, _ = evaluate(a, B)
            rmask.append(sum(1 for w in wlist if w['m'] not in k))
        summary[f'rand_B{B}_masked_mean'] = sum(rmask) / len(rmask)

        # smart placement: local search over the witness placement
        # count only witnessed mutants, so masked = witnessed - killed is never negative
        wset = {w['m'] for w in wlist}
        best_a, best_k = rr, len(set(killed) & wset)
        for _ in range(OPT_STEPS if B > 1 else 0):
            a = list(best_a)
            a[rng.randrange(len(a))] = rng.randrange(B)
            k, _ = evaluate(a, B)
            if len(set(k) & wset) >= best_k:
                best_a, best_k = a, len(set(k) & wset)
        summary[f'opt_B{B}_masked'] = len(wlist) - best_k if B > 1 else summary[f'rr_B{B}_masked'] + summary[f'rr_B{B}_artifact']

        # random greedy fixtures
        for N in M2_BUDGETS:
            chosen, killedN = [], set()
            for _ in range(B):
                best, gain = None, -1
                for i, res in enumerate(m2[N]):
                    k = {m for m in valid if res[m] != 'ERROR' and res[0] != 'ERROR' and res[m] != res[0]}
                    g = len(k - killedN)
                    if g > gain:
                        best, gain, bk = i, g, k
                chosen.append(best); killedN |= bk
            summary[f'm2_N{N}_B{B}_killed'] = len(killedN & killable)
            for m in witnessed:
                per_mut[m][f'm2_N{N}_B{B}'] = m in killedN
    summary['per_mut'] = {str(m): v for m, v in per_mut.items()}
    return summary


def main():
    quick = '--quick' in sys.argv
    split = 'train' if '--train' in sys.argv else 'dev'
    kept, reasons = mutate.select_queries(split=split)
    jobs = list(enumerate(kept))
    if quick:
        jobs = jobs[:8]
    t0 = time.time()
    with Pool() as p:
        results = p.map(process, jobs, chunksize=1)
    OUT.mkdir(exist_ok=True)
    name = 'raw_quick.json' if quick else ('raw.json' if split == 'dev' else 'raw_train.json')
    if '--seed' in sys.argv:
        name = f'raw_seed{SEED}.json'
    (OUT / name).write_text(json.dumps({'selection': reasons, 'results': results, 'seconds': time.time() - t0,
        'config': {'seed': SEED, 'wit_sizes': WIT_SIZES, 'wit_per_size': WIT_PER_SIZE, 'm2_pool': M2_POOL, 'm2_budgets': M2_BUDGETS,
                   'random_assign': RANDOM_ASSIGN, 'opt_steps': OPT_STEPS}}, default=str, indent=0))
    print(f'{len(results)} queries in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
