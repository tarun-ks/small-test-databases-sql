"""All three studies on BIRD dev: mutants, one tiny database, and real errors.

Gold queries: the original BIRD dev release, which the published predictions answer.
Schemas: dev_tables.json. Predictions: ChatGPT with and without the knowledge hints,
released by the BIRD authors. BIRD mode (BIRD_MODE=1) also mutates conditions inside
CASE WHEN and IIF, and seeds a column's values from constants compared through
STRFTIME, CAST or SUBSTR of that column.

Run:  python -B bird_study.py              -> results/raw_bird.json, raw_bird_nested.json,
                                              raw_s1_bird.json, raw_realerr_bird.json
      python -B bird_study.py --gold2025   -> the same files with "bird25" in the name
      python -B bird_study.py --seed N     -> results/raw_realerr_bird_seedN.json (real errors
                                              only, with another seed, as a check)

--gold2025 uses the revised BIRD dev release (dev_20251106.json) as gold. The mutant
and tiny-database studies use every revised gold query. The real-error study keeps
only questions whose wording is unchanged, since the predictions answer the old
questions; for those, the revised SQL is the gold.
"""
import os
os.environ['BIRD_MODE'] = '1'          # inherited by worker processes
import sys
if '--seed' in sys.argv:               # read by real_errors in every worker process
    os.environ['REALERR_SEED'] = sys.argv[sys.argv.index('--seed') + 1]
import json, time, pathlib, collections
from multiprocessing import Pool
import mutate, merge_study, tiny_db_study, real_errors

HERE = pathlib.Path(__file__).resolve().parent
B = HERE / 'data' / 'bird'
OUT = HERE / 'results'
G25 = '--gold2025' in sys.argv


def load():
    dev = json.loads((B / 'dev.json').read_text())
    if G25:
        new = json.loads((B / 'dev_20251106.json').read_text())
        assert [x['question_id'] for x in dev] == [x['question_id'] for x in new]
        for x, y in zip(dev, new):
            y['same_question'] = x['question'].strip() == y['question'].strip()
        dev = new
    schemas = mutate.load_schemas(B / 'dev_tables.json')
    preds = {}
    for name, f in (('chatgpt', 'predict_chatgpt.json'), ('chatgpt_kg', 'predict_chatgpt_kg.json')):
        p = json.loads((B / f).read_text())
        lst = []
        for i in range(len(dev)):
            v = p[str(i)]
            v = v.split('\t----- bird -----\t')[0] if isinstance(v, str) else ''
            cut = v.upper().find('CREATE TABLE')          # 8 ChatGPT outputs echo the schema after the query
            lst.append(v[:cut].strip() if cut > 0 else v)
        preds[name] = lst
    return dev, schemas, preds


def select(dev, schemas, nested):
    kept, reasons, seen = [], collections.Counter(), set()
    for x in dev:
        try:
            t = mutate.parse(x['SQL'], schemas[x['db_id']])
        except Exception:
            reasons['parse error'] += 1; continue
        r = mutate.eligible(t, nested)
        key = (x['db_id'], t.sql(dialect='sqlite'))
        if r is None and key in seen:
            r = 'duplicate'
        reasons[r or 'kept'] += 1
        if r is None:
            seen.add(key)
            kept.append({'qid': 200000 + x['question_id'], 'db': x['db_id'], 'sql': x['SQL'], 'tree': t,
                         'schema': schemas[x['db_id']], 'difficulty': x['difficulty']})
    return kept, dict(reasons)


def select_real(dev, schemas, preds):
    groups, reasons = [], collections.Counter()
    for i, x in enumerate(dev):
        if not x.get('same_question', True):
            reasons['question rewritten in 2025'] += 1; continue
        try:
            t = mutate.parse(x['SQL'], schemas[x['db_id']])
        except Exception:
            reasons['parse error'] += 1; continue
        if any(isinstance(n, merge_study.exp.Limit) for n in t.walk()):
            reasons['limit'] += 1; continue
        reasons['kept'] += 1
        q = {'qid': 200000 + x['question_id'], 'db': x['db_id'], 'schema': schemas[x['db_id']], 'difficulty': x['difficulty']}
        ps = {f'{s}#{i}': preds[s][i] for s in preds if preds[s][i]}
        groups.append((q, x['SQL'], ps))
    return groups, dict(reasons)


def main():
    t0 = time.time()
    dev, schemas, preds = load()
    flat, r1 = select(dev, schemas, False)
    nested, r2 = select(dev, schemas, True)
    real, r3 = select_real(dev, schemas, preds)
    if '--seed' in sys.argv:
        with Pool() as p:
            re_ = p.map(real_errors.process, [(330000 + i, q, g, ps) for i, (q, g, ps) in enumerate(real)], chunksize=1)
        (OUT / f'raw_realerr_bird_seed{real_errors.SEED}.json').write_text(json.dumps(
            {'selection': r3, 'results': re_, 'config': {'note': 'BIRD dev (original gold), BIRD mode, seed check', 'seed': real_errors.SEED}}, default=str, indent=0))
        print(f'real errors, seed {real_errors.SEED}: {len(re_)} queries in {time.time() - t0:.0f}s')
        return
    print('flat', len(flat), r1, '\nnested', len(nested), r2, '\nreal', len(real), r3, flush=True)
    with Pool() as p:
        m1 = p.map(merge_study.process, [(300000 + i, q) for i, q in enumerate(flat)], chunksize=1)
        m1n = p.map(merge_study.process, [(310000 + i, q) for i, q in enumerate(nested)], chunksize=1)
        s1 = p.map(tiny_db_study.process_s1, [(320000 + i, q) for i, q in enumerate(flat + nested)], chunksize=1)
        re_ = p.map(real_errors.process, [(330000 + i, q, g, ps) for i, (q, g, ps) in enumerate(real)], chunksize=1)
    for r, q in zip(s1, flat + nested):
        r['set'] = 'flat' if q in flat else 'nested'
    cfg = {'note': 'BIRD dev (original gold), BIRD mode'}
    sfx = ''
    if G25:
        cfg = {'note': 'BIRD dev revised gold dev_20251106.json; real errors only on unchanged questions, BIRD mode'}
        sfx = '25'
    (OUT / ('raw_bird' + sfx + '.json')).write_text(json.dumps({'selection': r1, 'results': m1, 'config': cfg}, default=str, indent=0))
    (OUT / ('raw_bird' + sfx + '_nested.json')).write_text(json.dumps({'selection': r2, 'results': m1n, 'config': cfg}, default=str, indent=0))
    (OUT / ('raw_s1_bird' + sfx + '.json')).write_text(json.dumps({'results': s1, 'config': cfg}, default=str, indent=0))
    (OUT / ('raw_realerr_bird' + sfx + '.json')).write_text(json.dumps({'selection': r3, 'results': re_, 'config': cfg}, default=str, indent=0))
    print(f'done in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
