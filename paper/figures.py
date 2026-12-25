"""Draw the paper's charts as TikZ files in figures/, straight from the result files.

Run: python -B paper/figures.py   -> paper/figures/*.tex
Colors (defined in main.tex): cA blue #257de0, cB orange #f47230, cC aqua #00b894
(first three slots of the validated reference palette; all pairs pass the CVD checks).
"""
import json, pathlib, collections

HERE = pathlib.Path(__file__).resolve().parent
R = HERE.parent / 'results'
F = HERE / 'figures'
F.mkdir(exist_ok=True)
S = json.loads((R / 'scaled_summary.json').read_text())
real = {k: json.loads((R / f'realerr_summary_{k}.json').read_text()) for k in ('all', 'bird')}
P = lambda x: 100 * x


def fmt(v, d=1):
    return f'{v:.{d}f}'


def yaxis(x0, x1, ymax, ystep, sy, unit='\\%', label=None):
    out = []
    for v in range(0, ymax + 1, ystep):
        y = v * sy
        out.append(f'\\draw[gridc] ({x0},{y:.3f}) -- ({x1},{y:.3f});')
        out.append(f'\\node[lab,left] at ({x0},{y:.3f}) {{{v}{unit}}};')
    out.append(f'\\draw[axisc] ({x0},0) -- ({x1},0);')
    if label:
        out.append(f'\\node[lab,rotate=90,anchor=south] at ({x0 - 0.75},{ymax * sy / 2:.3f}) {{{label}}};')
    return out


def bar(x, w, h, color):
    if h <= 0:
        return ''
    return f'\\fill[{color},rounded corners=0.6pt] ({x:.3f},0) rectangle ({x + w:.3f},{h:.3f}); \\fill[{color}] ({x:.3f},0) rectangle ({x + w:.3f},{min(h, 0.03):.3f});'


def whisker(x, lo, hi):
    return f'\\draw[whisk] ({x:.3f},{lo:.3f}) -- ({x:.3f},{hi:.3f}); \\draw[whisk] ({x - 0.04:.3f},{lo:.3f}) -- ({x + 0.04:.3f},{lo:.3f}); \\draw[whisk] ({x - 0.04:.3f},{hi:.3f}) -- ({x + 0.04:.3f},{hi:.3f});'


def legend(items, x, y, step=None):
    out, cx = [], x
    for name, color, kind in items:
        if kind == 'bar':
            out.append(f'\\fill[{color},rounded corners=0.5pt] ({cx:.3f},{y - 0.07:.3f}) rectangle ({cx + 0.22:.3f},{y + 0.07:.3f});')
            out.append(f'\\node[lab,right] at ({cx + 0.22:.3f},{y:.3f}) {{{name}}};')
        else:
            out.append(f'\\draw[{color},line width=1.1pt] ({cx:.3f},{y:.3f}) -- ({cx + 0.3:.3f},{y:.3f}); \\node[{kind},fill={color}] at ({cx + 0.15:.3f},{y:.3f}) {{}};')
            out.append(f'\\node[lab,right] at ({cx + 0.3:.3f},{y:.3f}) {{{name}}};')
        cx += step if step else 0.5 + 0.105 * len(name.replace('\\', ''))
    return out


def write(name, body):
    (F / f'{name}.tex').write_text('\\begin{tikzpicture}\n' + '\n'.join(b for b in body if b) + '\n\\end{tikzpicture}\n')


# ---------------------------------------------------------------- witness sizes (RQ1)
def wrows(files):
    c = collections.Counter()
    for f in files:
        for r in json.loads((R / f).read_text())['results']:
            if 'error' in r:
                continue
            for m in r['per_mut'].values():
                if m.get('witness_rows') is not None:
                    c[min(m['witness_rows'], 6)] += 1
    return c


def hist_real():
    c = collections.Counter()
    for k in real:
        for v, n in real[k]['wrong_witness_rows']['hist'].items():
            c[min(int(v), 6)] += n
    return c


series = [('Mutants, Spider train', 'cA', wrows(['raw_train.json', 'raw_nested_train.json'])),
          ('Mutants, BIRD', 'cB', wrows(['raw_bird.json', 'raw_bird_nested.json'])),
          ('Real errors, both', 'cC', hist_real())]
cats = list(range(7))
sy, gw, bw = 0.06, 1.05, 0.28
body = yaxis(0, 7 * gw, 50, 10, sy)
for si, (name, col, c) in enumerate(series):
    tot = sum(c.values())
    for ci_ in cats:
        x = ci_ * gw + 0.1 + si * (bw + 0.04)
        body.append(bar(x, bw, P(c[ci_] / tot) * sy, col))
for ci_ in cats:
    body.append(f'\\node[lab,below] at ({ci_ * gw + 0.1 + 1.5 * bw + 0.04:.3f},0) {{{ci_ if ci_ < 6 else "6+"}}};')
body.append(f'\\node[lab] at ({3.5 * gw:.3f},-0.6) {{Rows in the smallest database that exposes the bug}};')
body.append(f'\\node[lab,rotate=90] at (-0.85,{25 * sy:.3f}) {{Share of bugs}};')
body += legend([(n, c, 'bar') for n, c, _ in series], -0.2, 50 * sy + 0.35, step=2.55)
write('fig_witness', body)

# ---------------------------------------------------------------- merge hiding (RQ2)
sy = 0.125
body = []
for pi, (tag, title) in enumerate([('train_all', 'Spider train'), ('bird_all', 'BIRD')]):
    x0 = pi * 4.25
    v = S[tag]
    body += [l.replace('\\node[lab,left]', '\\node[lab,left]' if pi == 0 else '\\node[lab,left,opacity=0]') for l in yaxis(x0, x0 + 3.6, 20, 5, sy)]
    body.append(f'\\node[ttl] at ({x0 + 1.8:.3f},{20 * sy + 0.3:.3f}) {{{title}}};')
    for b in (1, 2, 3):
        cx = x0 + (b - 1) * 1.2 + 0.2
        blk = v[f'B{b}']
        for si, (key, col) in enumerate([('hidden_rate', 'cA'), ('smart_placement_hidden_rate', 'cB')]):
            x = cx + si * 0.42
            if key not in blk:
                body.append(f'\\node[lab,text=txt2] at ({x + 0.19:.3f},0.15) {{n/a}};')
                continue
            m, lo, hi = (P(t) for t in blk[key])
            body.append(bar(x, 0.38, m * sy, col))
            body.append(whisker(x + 0.19, lo * sy, hi * sy))
            body.append(f'\\node[val] at ({x + 0.19:.3f},{hi * sy + 0.13:.3f}) {{{fmt(m)}}};')
        body.append(f'\\node[lab,below] at ({cx + 0.4:.3f},0) {{$B={b}$}};')
body.append(f'\\node[lab,rotate=90] at (-0.85,{10 * sy:.3f}) {{Hidden mutants}};')
body += legend([('Naive merge', 'cA', 'bar'), ('Smart placement', 'cB', 'bar')], 1.9, 20 * sy + 0.75, step=2.4)
write('fig_merge', body)

# ---------------------------------------------------------------- causes (RQ3)
body = []
order = [('grouped_or_nonscalar', 'Multi-value output', 'cA', 'white'), ('nonadditive_interaction', 'Non-additive', 'cB', 'black'),
         ('additive_cancellation', 'Additive cancellation', 'cC', 'black')]
W = 6.6
for ri, (tag, title) in enumerate([('train_all', 'Spider train'), ('bird_all', 'BIRD')]):
    r = S[tag]['B1']['reasons']
    tot = sum(r.values())
    y = -ri * 0.75
    body.append(f'\\node[lab,left] at (0,{y:.3f}) {{{title}}};')
    body.append(f'\\node[lab,right,text=txt2] at ({W + 0.05:.3f},{y:.3f}) {{$n={tot}$}};')
    x = 0
    for key, _, col, tc in order:
        w = W * r.get(key, 0) / tot
        body.append(f'\\fill[{col}] ({x:.3f},{y - 0.24:.3f}) rectangle ({x + w - 0.04:.3f},{y + 0.24:.3f});')
        lab = f'{fmt(P(r.get(key, 0) / tot))}\\%'
        if w > 0.85:
            body.append(f'\\node[val,text={tc}] at ({x + w / 2:.3f},{y:.3f}) {{{lab}}};')
        else:
            body.append(f'\\node[val] at ({x + w / 2:.3f},{y + 0.38:.3f}) {{{lab}}};')
        x += w
body += legend([(n, c, 'bar') for _, n, c, _ in order], -1.2, 0.72, step=2.45)
write('fig_causes', body)

# ---------------------------------------------------------------- where hiding concentrates (RQ3)
rows = [('COUNT', 'by_aggregate', 'count'), ('COUNT(DISTINCT)', 'by_aggregate', 'count_distinct'),
        ('SUM', 'by_aggregate', 'sum'), ('AVG', 'by_aggregate', 'avg'), None,
        ('Constant $\\pm1$', 'by_operator', 'const'), ('DISTINCT toggle', 'by_operator', 'distinct'),
        ('Drop conjunct', 'by_operator', 'drop'), ('Comparison op.', 'by_operator', 'cmp'),
        ('Inner to left join', 'by_operator', 'join'), ('Negate predicate', 'by_operator', 'negate'),
        ('AND/OR swap', 'by_operator', 'and_or'), ('COUNT argument', 'by_operator', 'count'), None,
        ('Flat queries', 'flat', None), ('Nested queries', 'nested', None)]
sx, W = 0.095, 0.095 * 40
body, y = [], 0
for v in range(0, 41, 10):
    body.append(f'\\draw[gridc] ({v * sx:.3f},0.25) -- ({v * sx:.3f},-{0.3 * 17:.3f});')
    body.append(f'\\node[lab,above] at ({v * sx:.3f},0.2) {{{v}\\%}};')
for row in rows:
    if row is None:
        y -= 0.18
        body.append(f'\\draw[gridc] (-2.3,{y + 0.06:.3f}) -- ({W:.3f},{y + 0.06:.3f});')
        y -= 0.12
        continue
    label, kind, key = row
    vals, ns = [], []
    for tag in ('train', 'bird'):
        if kind in ('flat', 'nested'):
            blk = S[f'{tag}_{kind}']
            vals.append(P(blk['B1']['hidden_rate'][0])); ns.append(blk['witnessed'])
        else:
            blk = S[f'{tag}_all'][kind][key]
            vals.append(P(blk['hidden_B1'])); ns.append(blk['n'])
    body.append(f'\\node[lab,left] at (0,{y:.3f}) {{{label}}};')
    body.append(f'\\draw[gridc,line width=0.6pt] ({min(vals) * sx:.3f},{y:.3f}) -- ({max(vals) * sx:.3f},{y:.3f});')
    body.append(f'\\node[dotA] at ({vals[0] * sx:.3f},{y:.3f}) {{}};')
    body.append(f'\\node[dotB] at ({vals[1] * sx:.3f},{y:.3f}) {{}};')
    body.append(f'\\node[lab,right,text=txt2,font=\\tiny] at ({W + 0.1:.3f},{y:.3f}) {{{ns[0]:,} / {ns[1]:,}}};')
    y -= 0.3
body.append(f'\\node[lab,text=txt2,font=\\tiny,anchor=west] at ({W + 0.1:.3f},0.75) {{$n$ (Spider / BIRD)}};')
body += legend([('Spider train', 'cA', 'dotA'), ('BIRD', 'cB', 'dotB')], 0.2, 0.8, step=1.9)
write('fig_where', body)

# ---------------------------------------------------------------- one tiny database (RQ4)
sy = 0.09
body = []
for pi, (tag, title) in enumerate([('s1_train', 'Spider train'), ('s1_bird', 'BIRD')]):
    x0 = pi * 4.25
    v = S[tag]
    for t in range(0, 31, 10):
        body.append(f'\\draw[gridc] ({x0},{t * sy:.3f}) -- ({x0 + 3.5},{t * sy:.3f});')
        if pi == 0:
            body.append(f'\\node[lab,left] at ({x0},{t * sy:.3f}) {{{70 + t}\\%}};')
    body.append(f'\\draw[axisc] ({x0},0) -- ({x0 + 3.5},0);')
    body.append(f'\\node[ttl] at ({x0 + 1.75:.3f},{30 * sy + 0.3:.3f}) {{{title}}};')
    xs = {5: 0.4, 8: 1.6, 12: 3.2}
    for key, col, dot in (('random', 'cA', 'dotA'), ('optimiser', 'cB', 'dotB')):
        pts = [(xs[N], (P(v[f'N{N}'][key][0]) - 70) * sy) for N in (5, 8, 12)]
        body.append(f'\\draw[{col},line width=1.1pt] ' + ' -- '.join(f'({a:.3f},{b:.3f})' for a, b in [(x0 + a, b) for a, b in pts]) + ';')
        for (a, b), N in zip(pts, (5, 8, 12)):
            lo, hi = ((P(t) - 70) * sy for t in v[f'N{N}'][key][1:])
            body.append(whisker(x0 + a, lo, hi))
            body.append(f'\\node[{dot}] at ({x0 + a:.3f},{b:.3f}) {{}};')
    for N, a in xs.items():
        body.append(f'\\node[lab,below] at ({x0 + a:.3f},0) {{$N={N}$}};')
    g = P(v['N12']['gap_points'][0])
    top = (P(v['N12']['optimiser'][0]) - 70) * sy
    body.append(f'\\node[val,anchor=west] at ({x0 + 3.3:.3f},{top - 0.25:.3f}) {{+{fmt(g)}}};')
body.append(f'\\node[lab,rotate=90] at (-0.85,{15 * sy:.3f}) {{Catchable mutants caught}};')
body += legend([('Random greedy', 'cA', 'dotA'), ('Cancellation-aware optimiser', 'cB', 'dotB')], 0.6, -0.75, step=2.5)
write('fig_tiny', body)

# ---------------------------------------------------------------- real errors (RQ5)
fx = [('separate', 'Separate witnesses'), ('naive_B1', 'Naive merge, $B=1$'), ('naive_B2', 'Naive merge, $B=2$'),
      ('smart_B2', 'Smart placement, $B=2$'), ('random25_B1', 'Random, $B=1$'), ('random25_B2', 'Random, $B=2$'),
      ('random25_unselected_B2', 'Unselected random, $B=2$'), ('mixed_naive_B1_plus_random25_B1', 'Mixed: merge + random'),
      ('random25_plus_exact_B2', 'Random pair, exact size')]
x_lo, sx = 40, 0.125
W = (95 - x_lo) * sx
body = []
for v in range(40, 96, 10):
    body.append(f'\\draw[gridc] ({(v - x_lo) * sx:.3f},0.3) -- ({(v - x_lo) * sx:.3f},-{0.42 * len(fx):.3f});')
    body.append(f'\\node[lab,above] at ({(v - x_lo) * sx:.3f},0.36) {{{v}\\%}};')
for i, (k, label) in enumerate(fx):
    y = -i * 0.42
    body.append(f'\\node[lab,left] at (0,{y:.3f}) {{{label}}};')
    for tag, dot, dy in (('all', 'dotA', 0.09), ('bird', 'dotB', -0.09)):
        src = real[tag]['fixture_catch_rate_all_wrong'] if k in real[tag]['fixture_catch_rate_all_wrong'] else real[tag]['extra_baselines_all_wrong']
        m, lo, hi = (P(t) for t in src[k])
        yy = y + dy
        body.append(f'\\draw[whisk] ({(lo - x_lo) * sx:.3f},{yy:.3f}) -- ({(hi - x_lo) * sx:.3f},{yy:.3f});')
        body.append(f'\\node[{dot}] at ({(m - x_lo) * sx:.3f},{yy:.3f}) {{}};')
        if k in ('separate', 'random25_B2', 'mixed_naive_B1_plus_random25_B1'):
            if tag == 'all' and k == 'separate':
                body.append(f'\\node[val,anchor=south] at ({(m - x_lo) * sx:.3f},{yy + 0.05:.3f}) {{{fmt(m)}}};')
            elif tag == 'all':
                body.append(f'\\node[val,anchor=east] at ({(lo - x_lo) * sx - 0.04:.3f},{yy:.3f}) {{{fmt(m)}}};')
            else:
                body.append(f'\\node[val,anchor=west] at ({(hi - x_lo) * sx + 0.04:.3f},{yy:.3f}) {{{fmt(m)}}};')
ns = {t: f"{real[t]['fixture_catch_rate_all_wrong']['n_scored']:,}" for t in ('all', 'bird')}
body += legend([(f'Spider dev ({ns["all"]} scored)', 'cA', 'dotA'), (f'BIRD dev ({ns["bird"]} scored)', 'cB', 'dotB')], -1.2, 0.95, step=3.0)
write('fig_real', body)
# ---------------------------------------------------------------- random greedy vs N (RQ2)
sy = 0.09
body = []
for pi, B in enumerate((1, 2)):
    x0 = pi * 4.25
    for t in range(0, 31, 10):
        body.append(f'\\draw[gridc] ({x0},{t * sy:.3f}) -- ({x0 + 3.5},{t * sy:.3f});')
        if pi == 0:
            body.append(f'\\node[lab,left] at ({x0},{t * sy:.3f}) {{{70 + t}\\%}};')
    body.append(f'\\draw[axisc] ({x0},0) -- ({x0 + 3.5},0);')
    body.append(f'\\node[ttl] at ({x0 + 1.75:.3f},{30 * sy + 0.3:.3f}) {{$B={B}$ database{"s" if B > 1 else ""}}};')
    xs = {10: 0.4, 25: 1.75, 50: 3.2}
    for tag, col, dot in (('train_all', 'cA', 'dotA'), ('bird_all', 'cB', 'dotB')):
        blk = S[tag][f'B{B}']
        pts = [(x0 + xs[N], (P(blk[f'random_N{N}_catch'][0]) - 70) * sy) for N in (10, 25, 50)]
        body.append(f'\\draw[{col},line width=1.1pt] ' + ' -- '.join(f'({a:.3f},{b:.3f})' for a, b in pts) + ';')
        for (a, b), N in zip(pts, (10, 25, 50)):
            lo, hi = ((P(t) - 70) * sy for t in blk[f'random_N{N}_catch'][1:])
            body.append(whisker(a, lo, hi))
            body.append(f'\\node[{dot}] at ({a:.3f},{b:.3f}) {{}};')
        a, b = pts[0]
        body.append(f'\\node[val,anchor=north west] at ({a + 0.05:.3f},{b - 0.04:.3f}) {{{fmt(P(blk["random_N10_catch"][0]))}}};')
    for N, a in xs.items():
        body.append(f'\\node[lab,below] at ({x0 + a:.3f},0) {{$N\\le{N}$}};')
body.append(f'\\node[lab,rotate=90] at (-0.85,{15 * sy:.3f}) {{Catchable mutants caught}};')
body += legend([('Spider train', 'cA', 'dotA'), ('BIRD', 'cB', 'dotB')], 2.2, -0.75, step=2.0)
write('fig_random', body)
print('figures written:', sorted(p.name for p in F.glob('*.tex')))
