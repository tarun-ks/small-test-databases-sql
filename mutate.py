"""Load Spider queries and schemas, select aggregate queries, and generate single-step mutants."""
import json, re, pathlib, os
import sqlglot
from sqlglot import exp

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / 'data'

CMP = [exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE]
AGG = (exp.Count, exp.Sum, exp.Avg)


def load_dev():
    text = (DATA / 'dev.sql').read_text()
    out = []
    for m in re.finditer(r'Question (\d+):\s*(.*?)\s*\|\|\|\s*(\S+)\s*\nSQL:\s*(.*)', text):
        out.append({'qid': int(m.group(1)), 'question': m.group(2), 'db': m.group(3), 'sql': m.group(4).strip()})
    return out


def load_train():
    d = json.loads((DATA / 'train_spider.json').read_text())
    return [{'qid': 100000 + i, 'question': x['question'], 'db': x['db_id'], 'sql': x['query'].strip()} for i, x in enumerate(d)]


TYPE_MAP = {'integer': 'number', 'real': 'number', 'numeric': 'number', 'date': 'time', 'datetime': 'time'}


def bird_mode():
    return os.environ.get('BIRD_MODE') == '1'


def load_schemas(path=None):
    schemas = {}
    for d in json.loads((path or (DATA / 'tables.json')).read_text()):
        d['column_types'] = [TYPE_MAP.get(t, t) for t in d['column_types']]
        tables = d['table_names_original']
        cols = {t: [] for t in tables}
        idx = {}
        for i, ((ti, name), typ) in enumerate(zip(d['column_names_original'], d['column_types'])):
            if ti < 0:
                continue
            cols[tables[ti]].append((name, typ))
            idx[i] = (tables[ti], name)
        pk = {t: [] for t in tables}
        for p in d['primary_keys']:
            for c in (p if isinstance(p, list) else [p]):
                t, n = idx[c]
                pk[t].append(n)
        fk = [(idx[a], idx[b]) for a, b in d['foreign_keys'] if a in idx and b in idx]
        schemas[d['db_id']] = {'cols': cols, 'pk': pk, 'fk': fk}
    return schemas


def fix_quotes(sql, schema=None):
    """Spider uses double quotes for string literals; make them standard. With a schema,
    a double-quoted table or column name stays an identifier, as in SQLite."""
    names = set()
    if schema:
        names = {t.lower() for t in schema['cols']} | {c.lower() for cols in schema['cols'].values() for c, _ in cols}
    def sub(m):
        if m.group(1).lower() in names:
            return m.group(0)
        return "'" + m.group(1).replace("'", "''") + "'"
    return re.sub(r'"([^"]*)"', sub, sql)


def parse(sql, schema=None):
    return sqlglot.parse_one(fix_quotes(sql, schema), read='sqlite')


def eligible(tree, nested=False):
    if not isinstance(tree, exp.Select):
        return 'not a plain select'
    if any(isinstance(n, (exp.Union, exp.Intersect, exp.Except)) for n in tree.walk()):
        return 'set operation'
    n_sel = sum(1 for n in tree.walk() if isinstance(n, exp.Select))
    if not nested and n_sel > 1:
        return 'nested query'
    if nested and n_sel == 1:
        return 'not nested'
    if any(isinstance(n, exp.Limit) for n in tree.walk()) or tree.args.get('limit'):
        return 'limit'
    if not any(isinstance(n, AGG) for n in tree.walk()):
        return 'no count/sum/avg'
    if not (tree.args.get('where') or tree.args.get('having')):
        return 'no where/having'
    return None


def in_filter(node):
    """Inside WHERE/HAVING (and, for BIRD, inside a CASE WHEN / IIF condition)."""
    child, p = node, node.parent
    while p is not None:
        if isinstance(p, (exp.Where, exp.Having)):
            return True
        if isinstance(p, exp.Join):
            return False
        if bird_mode() and isinstance(p, exp.If) and p.args.get('this') is child:
            return True
        child, p = p, p.parent
    return False


def _variant(tree, i, fn):
    c = tree.copy()
    node = list(c.walk())[i]
    new = fn(node)
    if new is None:
        return None
    if new is not node:
        node.replace(new)
    return c


def conjuncts(e):
    if isinstance(e, exp.Paren):
        return conjuncts(e.this)
    if isinstance(e, exp.And):
        return conjuncts(e.left) + conjuncts(e.right)
    return [e]


def mutants(tree):
    """Return a list of (operator, sql) single-step mutants."""
    out = []
    nodes = list(tree.walk())
    for i, n in enumerate(nodes):
        if type(n) in CMP and in_filter(n):
            for op in CMP:
                if op is not type(n):
                    v = _variant(tree, i, lambda x, op=op: op(this=x.this.copy(), expression=x.expression.copy()))
                    out.append(('cmp', v))
        if isinstance(n, exp.Literal) and n.is_number and in_filter(n):
            for dlt in (-1, 1):
                def f(x, dlt=dlt):
                    v = float(x.this) + dlt
                    return exp.Literal.number(int(v) if v.is_integer() else v)
                out.append(('const', _variant(tree, i, f)))
        if isinstance(n, (exp.And, exp.Or)) and in_filter(n):
            other = exp.Or if isinstance(n, exp.And) else exp.And
            out.append(('and_or', _variant(tree, i, lambda x, o=other: o(this=x.this.copy(), expression=x.expression.copy()))))
        if (type(n) in CMP or isinstance(n, (exp.Like, exp.In, exp.Between, exp.Is))) and in_filter(n):
            out.append(('negate', _variant(tree, i, lambda x: exp.Not(this=exp.Paren(this=x.copy())))))
        if isinstance(n, exp.Count):
            arg = n.this
            if isinstance(arg, exp.Star):
                col = next((c for c in tree.find_all(exp.Column) if in_filter(c)), None)
                if col is not None:
                    out.append(('count', _variant(tree, i, lambda x, c=col: exp.Count(this=exp.Distinct(expressions=[c.copy()])))))
                    out.append(('count', _variant(tree, i, lambda x, c=col: exp.Count(this=c.copy()))))
            elif isinstance(arg, exp.Distinct):
                out.append(('count', _variant(tree, i, lambda x: exp.Count(this=x.this.expressions[0].copy()))))
                out.append(('count', _variant(tree, i, lambda x: exp.Count(this=exp.Star()))))
            else:
                out.append(('count', _variant(tree, i, lambda x: exp.Count(this=exp.Distinct(expressions=[x.this.copy()])))))
                out.append(('count', _variant(tree, i, lambda x: exp.Count(this=exp.Star()))))
        if isinstance(n, (exp.Sum, exp.Avg)):
            arg = n.this
            cls = type(n)
            if isinstance(arg, exp.Distinct):
                out.append(('distinct', _variant(tree, i, lambda x, cls=cls: cls(this=x.this.expressions[0].copy()))))
            else:
                out.append(('distinct', _variant(tree, i, lambda x, cls=cls: cls(this=exp.Distinct(expressions=[x.this.copy()])))))
        if isinstance(n, exp.Join) and not n.args.get('side') and n.args.get('on') is not None:
            def lj(x):
                x.set('side', 'LEFT')
                x.set('kind', None)
                return x
            out.append(('join', _variant(tree, i, lj)))
    for clause in ('where', 'having'):
        node = tree.args.get(clause)
        if node is None:
            continue
        parts = conjuncts(node.this)
        if len(parts) == 1:
            c = tree.copy()
            c.set(clause, None)
            out.append(('drop', c))
        else:
            for j in range(len(parts)):
                c = tree.copy()
                keep = [p.copy() for k, p in enumerate(parts) if k != j]
                c.set(clause, exp.Where(this=exp.and_(*keep)) if clause == 'where' else exp.Having(this=exp.and_(*keep)))
                out.append(('drop', c))
    base = tree.sql(dialect='sqlite')
    seen, res = {base}, []
    for op, t in out:
        if t is None:
            continue
        s = t.sql(dialect='sqlite')
        if s not in seen:
            seen.add(s)
            res.append((op, s))
    return res


def literal_domains(tree):
    """Map lower-case column name -> literal values compared against it."""
    dom = {}
    for n in tree.walk():
        if isinstance(n, (exp.Binary, exp.Like)) and not isinstance(n, (exp.And, exp.Or)):
            l, r = n.args.get('this'), n.args.get('expression')
            pairs = [(l, r), (r, l)]
        elif isinstance(n, exp.In):
            pairs = [(n.this, e) for e in n.expressions]
        elif isinstance(n, exp.Between):
            pairs = [(n.this, n.args.get('low')), (n.this, n.args.get('high'))]
        else:
            continue
        for c, v in pairs:
            if bird_mode() and type(n) in CMP + [exp.Like] and c is not None and not isinstance(c, exp.Column) and isinstance(v, exp.Literal):
                cols = list(c.find_all(exp.Column)) if isinstance(c, exp.Expression) else []
                if len(cols) == 1:                     # e.g. STRFTIME('%Y', col) = '2012', CAST(col AS REAL) > 5
                    c = cols[0]
                    if v.is_string and re.fullmatch(r'\d{4}', v.this):
                        dom.setdefault(c.name.lower(), set()).update([v.this + '-06-15', v.this + '-01-01', str(int(v.this) + 1) + '-06-15'])
                    elif v.is_string and re.fullmatch(r'\d{4}-\d{2}', v.this):
                        dom.setdefault(c.name.lower(), set()).update([v.this + '-15', v.this + '-01'])
            if isinstance(c, exp.Column) and isinstance(v, exp.Literal):
                vals = dom.setdefault(c.name.lower(), set())
                if v.is_number:
                    x = float(v.this)
                    x = int(x) if x.is_integer() else x
                    vals.update([x, x - 1, x + 1])
                else:
                    s = v.this
                    if isinstance(n, exp.Like):
                        core = s.replace('%', '').replace('_', '')
                        vals.update([core, 'x' + core + 'y', 'zz'])
                    else:
                        vals.update([s, s + 'x'])
    return dom


def select_queries(nested=False, split='dev'):
    dev, schemas = (load_dev() if split == 'dev' else load_train()), load_schemas()
    kept, reasons, seen = [], {}, set()
    for q in dev:
        if q['db'] not in schemas:
            reasons['no schema'] = reasons.get('no schema', 0) + 1
            continue
        try:
            t = parse(q['sql'])
        except Exception:
            reasons['parse error'] = reasons.get('parse error', 0) + 1
            continue
        r = eligible(t, nested)
        key = (q['db'], t.sql(dialect='sqlite'))
        if r is None and key in seen:
            r = 'duplicate'
        reasons[r or 'kept'] = reasons.get(r or 'kept', 0) + 1
        if r is None:
            seen.add(key)
            kept.append(dict(q, tree=t, schema=schemas[q['db']]))
    return kept, reasons


if __name__ == '__main__':
    kept, reasons = select_queries()
    print(json.dumps(reasons, indent=1))
    ops = {}
    for q in kept:
        for op, _ in mutants(q['tree']):
            ops[op] = ops.get(op, 0) + 1
    print(len(kept), 'queries', sum(ops.values()), 'mutants', ops)
    for q in kept[:3]:
        print(q['sql'])
        for op, s in mutants(q['tree'])[:6]:
            print('  ', op, s)
