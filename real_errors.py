"""Real text-to-SQL errors on Spider dev: every gold query without LIMIT.

For each gold query, take the predictions of five published systems
(DAIL-SQL+GPT-4, Graphix-T5, DIN-SQL, GPT-4 few-shot, GPT-4 zero-shot).

  Text:      predictions are pooled and compared with gold as text, ignoring case and
             spacing outside string literals (literals must match exactly).
  Truth:     a prediction is WRONG if some generated database (using constants from
             gold and prediction) separates it from gold; ERROR if it fails in SQLite.
  Transfer:  build fixtures from gold + mutants only (no knowledge of predictions):
             separate mutant witnesses, naive merge (B=1,2), smart placement (B=2),
             random greedy suites at N=25 (B=1,2). Which wrong predictions do they catch?
  Merging:   for queries with several wrong predictions, merge their own witnesses
             into one database and count hidden predictions.

Run:  python -B real_errors.py   -> results/raw_realerr_all.json
      python -B real_errors.py --seed N   -> results/raw_realerr_all_seedN.json (seed check)
"""
import csv, json, os, random, re, sys, pathlib, time, itertools, collections
from multiprocessing import Pool
import mutate, merge_study
from merge_study import Gen, run_all, rekey_merge, nrows, topo

HERE = pathlib.Path(__file__).resolve().parent
D = HERE / 'data'
SEED = int(os.environ.get('REALERR_SEED', 20261226))   # --seed sets this for worker processes too
SYSTEMS = ['dail_gpt4', 'graphix', 'din_sql', 'gpt4_few', 'gpt4_zero']


def load_preds():
    out = {}
    for s in ('dail_gpt4', 'graphix'):
        L = (D / 'preds' / f'{s}.txt').read_text().split('\n')
        out[s] = L[:1034]
    for s in ('din_sql', 'gpt4_few', 'gpt4_zero'):
        out[s] = [r['PREDICTED SQL'] for r in csv.DictReader(open(D / 'preds' / f'{s}.csv'))]
    return out


LITERAL = re.compile(r"'(?:[^']|'')*'")


def norm(sql):
    """Key for comparing SQL text: case and spacing are ignored outside string literals,
    and kept exactly inside them."""
    out, pos = [], 0
    for m in LITERAL.finditer(sql):
        out += [' '.join(sql[pos:m.start()].lower().split()), m.group(0)]
        pos = m.end()
    out.append(' '.join(sql[pos:].lower().split()))
    return ' '.join(x for x in out if x)


def clean(sql, schema=None):
    sql = sql.strip().rstrip(';').strip()
    return mutate.fix_quotes(sql, schema)


def same(a, b):
    """Equal as multisets of rows, allowing any permutation of the columns of b."""
    if a == b:
        return True
    if not (isinstance(a, tuple) and isinstance(b, tuple)) or len(a) != len(b) or not a:
        return False
    w = len(a[0])
    if any(len(r) != w for r in b):
        return False
    key = lambda r: repr(r)
    sa = sorted(a, key=key)
    # column j of a can only come from a column of b with the same multiset of values
    col = lambda rows, j: sorted((r[j] for r in rows), key=repr)
    cand = [[k for k in range(w) if col(b, k) == col(a, j)] for j in range(w)]
    if any(not c for c in cand):
        return False
    def search(j, perm, taken):
        if j == w:
            return sorted((tuple(r[k] for k in perm) for r in b), key=key) == sa
        return any(search(j + 1, perm + [k], taken | {k}) for k in cand[j] if k not in taken)
    return search(0, [], frozenset())


def kills(schema, tables, rows, sqls, idx):
    res = run_all(schema, tables, rows, sqls)
    if res[0] == 'ERROR':
        return set(), res
    return {i for i in idx if res[i] != 'ERROR' and not same(res[0], res[i])}, res


def process(job):
    qi, q, gold_sql, preds = job
    rng = random.Random(SEED + qi)
    try:
        gtree = mutate.parse(gold_sql, q['schema'])
    except Exception:
        return {'qid': q['qid'], 'error': 'gold parse'}
    schema = q['schema']
    gold = gtree.sql(dialect='sqlite')
    muts = [s for _, s in mutate.mutants(gtree)]
    # distinct predictions
    plist, owners = [], {}
    for s, p in preds.items():
        c = clean(p, schema)
        key = norm(c)
        if key == norm(gold):
            owners.setdefault('__gold__', []).append(s); continue
        if key not in owners:
            owners[key] = []; plist.append(c)
        owners[key].append(s)
    # tables: union of gold and predictions
    ptables, pdom = set(), {}
    for p in plist:
        try:
            t = mutate.parse(p, schema)
            ptables |= {x.name.lower() for x in t.find_all(merge_study.exp.Table)}
            for k, v in mutate.literal_domains(t).items():
                pdom.setdefault(k, set()).update(v)
        except Exception:
            pass
    gfix = Gen(gtree, schema, rng)                                   # fixture generator: gold only
    all_tables = list(dict.fromkeys(gfix.tables + [t for t in schema['cols'] if t.lower() in ptables]))
    gtruth = Gen(gtree, schema, rng)                                 # truth generator: gold + predictions
    gtruth.tables = all_tables
    gtruth.order = topo(all_tables, schema['fk'])
    gtruth.fk = {(ct, cc): (pt, pc) for (ct, cc), (pt, pc) in schema['fk'] if ct in all_tables and pt in all_tables}
    for k, v in pdom.items():
        gtruth.dom.setdefault(k, set()).update(v)

    P = len(plist)
    sqls = [gold] + plist + muts                                    # indices: preds 1..P, mutants P+1..
    pidx = list(range(1, P + 1))
    midx = list(range(P + 1, len(sqls)))
    out = {'qid': q['qid'], 'db': q['db'], 'gold': gold, 'agg': merge_study.agg_kind(gtree),
           'n_preds_distinct': P, 'systems_matching_gold_text': owners.get('__gold__', []), 'n_mutants': len(midx)}

    # ---- truth
    pool = []
    for cap in (1, 2, 3, 4):
        for _ in range(300):
            rows = gtruth.make(gtruth.random_sizes(cap_per_table=cap))
            pool.append((rows, run_all(schema, all_tables, rows, sqls[:P + 1])))
    for _ in range(500):
        rows = gtruth.make(gtruth.random_sizes(total=25))
        pool.append((rows, run_all(schema, all_tables, rows, sqls[:P + 1])))
    if all(r[0] == 'ERROR' for _, r in pool):
        out['error'] = 'gold fails'; return out
    nn_pool = []
    gtruth.null_fk = gtruth.null_col = 0.0
    for cap in (1, 2, 3, 4):
        for _ in range(300):
            rows = gtruth.make(gtruth.random_sizes(cap_per_table=cap))
            nn_pool.append((rows, run_all(schema, all_tables, rows, sqls[:P + 1])))
    for _ in range(500):
        rows = gtruth.make(gtruth.random_sizes(total=25))
        nn_pool.append((rows, run_all(schema, all_tables, rows, sqls[:P + 1])))
    gtruth.null_fk, gtruth.null_col = 0.05, 0.08
    status, pwit, nonnull = {}, {}, {}
    for i in pidx:
        if all(r[i] == 'ERROR' for _, r in pool + nn_pool):
            status[i] = 'error'; continue
        # wrong if any database, with or without NULLs, separates the prediction from gold
        ws = [rows for rows, r in pool + nn_pool if r[0] != 'ERROR' and r[i] != 'ERROR' and not same(r[0], r[i])]
        nonnull[i] = any(r[0] != 'ERROR' and r[i] != 'ERROR' and not same(r[0], r[i]) for _, r in nn_pool)
        if ws:
            status[i] = 'wrong'; pwit[i] = min(ws, key=nrows)
        else:
            status[i] = 'possibly_correct'
    wrong = [i for i in pidx if status[i] == 'wrong']
    out['preds'] = [{'sql': plist[i - 1], 'systems': owners[norm(plist[i - 1])], 'status': status[i],
                     'witness_rows': nrows(pwit[i]) if i in pwit else None, 'wrong_without_nulls': nonnull.get(i)} for i in pidx]
    if not wrong:
        return out

    # ---- fixtures from gold + mutants only
    mpool = []
    for cap in (1, 2, 3, 4, 6):
        for _ in range(300):
            rows = gfix.make(gfix.random_sizes(cap_per_table=cap))
            mpool.append((rows, kills(schema, all_tables, rows, sqls, midx)[0]))
    mwit = {}
    for rows, k in mpool:
        for m in k:
            if m not in mwit or nrows(rows) < nrows(mwit[m]):
                mwit[m] = rows
    wl = [mwit[m] for m in sorted(mwit)]
    counter = [0]

    def caught(dbs):
        c = set()
        for rows in dbs:
            c |= kills(schema, all_tables, rows, sqls, wrong)[0]
        return c

    def mkills(dbs):
        c = set()
        for rows in dbs:
            c |= kills(schema, all_tables, rows, sqls, midx)[0]
        return c

    def place(assign, B):
        dbs = []
        for b in range(B):
            parts = [w for w, a in zip(wl, assign) if a == b]
            if parts:
                dbs.append(rekey_merge(parts, gfix, counter)[0])
        return dbs

    fx = {}
    if wl:
        fx['separate'] = caught(wl)
        for B in (1, 2):
            fx[f'naive_B{B}'] = caught(place([i % B for i in range(len(wl))], B))
        best_a = [i % 2 for i in range(len(wl))]
        best_k = len(mkills(place(best_a, 2)))
        for _ in range(60):
            a = list(best_a); a[rng.randrange(len(a))] = rng.randrange(2)
            k = len(mkills(place(a, 2)))
            if k >= best_k:
                best_a, best_k = a, k
        fx['smart_B2'] = caught(place(best_a, 2))
    m2 = []
    for _ in range(2000):
        rows = gfix.make(gfix.random_sizes(total=25))
        m2.append((rows, kills(schema, all_tables, rows, sqls, midx)[0]))
    for B in (1, 2):
        chosen, got = [], set()
        for _ in range(B):
            r, k = max(m2, key=lambda x: len(x[1] - got))
            chosen.append(r); got |= k
        fx[f'random25_B{B}'] = caught(chosen)
        if B == 1:
            first_pick, first_kills = chosen[0], got
        # unselected baseline: the first B databases of the pool
        fx[f'random25_unselected_B{B}'] = caught([rows for rows, _ in m2[:B]])
    # matched budget: next to the random database, a second random database with as many rows
    # as the one-database naive merge, picked greedily for mutants (compare with mixed)
    if wl:
        merged1 = rekey_merge(wl, gfix, [0])[0]       # own counter, so later merges are unchanged
        M = nrows(merged1)
        out['naive_B1_rows'] = M
        out['random25_B1_rows'] = nrows(first_pick)
        if M:
            pool_m = []
            for _ in range(2000):
                rows = gfix.make(gfix.random_sizes(total=M))
                pool_m.append((rows, kills(schema, all_tables, rows, sqls, midx)[0]))
            second = max(pool_m, key=lambda x: len(x[1] - first_kills))[0]
            fx['random25_plus_matched_B2'] = caught([first_pick, second])
            out['matched_rows'] = nrows(second)       # M is an upper bound; this is the realized size
            # exact match: random databases with the same number of rows in each table as the
            # merged database; keep those that reach all M rows, and pick greedily as above
            sizes = {t: len(v) for t, v in merged1.items()}
            pool_e = []
            for _ in range(2000):
                rows = gfix.make({t: sizes.get(t, 0) for t in gfix.order})
                pool_e.append((rows, kills(schema, all_tables, rows, sqls, midx)[0]))
            full = [x for x in pool_e if nrows(x[0]) == M] or pool_e
            second_e = max(full, key=lambda x: (len(x[1] - first_kills), nrows(x[0])))[0]
            fx['random25_plus_exact_B2'] = caught([first_pick, second_e])
            out['exact_rows'] = nrows(second_e)
    out['fixtures'] = {k: sorted(v) for k, v in fx.items()}
    out['wrong_idx'] = wrong
    out['mutants_witnessed'] = len(wl)

    # ---- merging real-error witnesses
    if len(wrong) >= 2:
        merged = rekey_merge([pwit[i] for i in wrong], gtruth, counter)[0]
        out['real_merge_B1_hidden'] = len(wrong) - len(caught([merged]))
    return out


def select_all(preds):
    """All Spider dev gold queries without LIMIT, grouped by (db, gold). Predictions for
    paraphrased questions with the same gold SQL are pooled."""
    gold = [l.rstrip('\n').split('\t') for l in open(D / 'gold_example.txt')]
    schemas = mutate.load_schemas()
    groups, reasons = {}, collections.Counter()
    for k, (g, db) in enumerate(gold):
        try:
            t = mutate.parse(g)
        except Exception:
            reasons['parse error'] += 1; continue
        if any(isinstance(n, merge_study.exp.Limit) for n in t.walk()) or t.args.get('limit'):
            reasons['limit'] += 1; continue
        key = (db, norm(t.sql(dialect='sqlite')))
        if key not in groups:
            groups[key] = {'qid': k + 1, 'db': db, 'schema': schemas[db], 'gold': g, 'preds': {}}
        else:
            reasons['paraphrase pooled'] += 1
        for sname in SYSTEMS:
            groups[key]['preds'][f'{sname}#{k + 1}'] = preds[sname][k]
    reasons['kept'] = len(groups)
    return list(groups.values()), dict(reasons)


def main():
    global SEED
    if '--seed' in sys.argv:                      # seed check: workers read the environment
        os.environ['REALERR_SEED'] = sys.argv[sys.argv.index('--seed') + 1]
        SEED = int(os.environ['REALERR_SEED'])
    preds = load_preds()
    groups, reasons = select_all(preds)
    print(reasons)
    jobs = [(i, q, q['gold'], q['preds']) for i, q in enumerate(groups)]
    t0 = time.time()
    with Pool() as p:
        res = p.map(process, jobs, chunksize=1)
    name = 'raw_realerr_all.json' if '--seed' not in sys.argv else f'raw_realerr_all_seed{SEED}.json'
    (HERE / 'results' / name).write_text(json.dumps({'results': res, 'seconds': time.time() - t0, 'seed': SEED}, indent=0, default=str))
    print(f'{len(res)} queries in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
