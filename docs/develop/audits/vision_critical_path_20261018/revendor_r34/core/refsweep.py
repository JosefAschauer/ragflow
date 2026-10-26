"""Read-only sweep: which vendored symbols does lab Python outside vendor/ reference,
and did each symbol's source change between the current vendor and the target (sim) vendor."""
import ast, json, os, re, sys, glob

LAB = sys.argv[1]            # .../vision_sidecar
CUR = os.path.join(LAB, 'vendor')
TGT = sys.argv[2]            # sim/vendor
OUT = sys.argv[3]

def mod_file(root, mod):
    p = os.path.join(root, *mod.split('.'))
    for c in (p + '.py', os.path.join(p, '__init__.py')):
        if os.path.isfile(c):
            return c
    return None

_cache = {}
def defs(path):
    if path in _cache:
        return _cache[path]
    if path is None or not os.path.isfile(path):
        _cache[path] = None
        return None
    src = open(path, encoding='utf-8').read()
    tree = ast.parse(src)
    out = {}
    for n in tree.body:
        names = []
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [n.name]
        elif isinstance(n, ast.Assign):
            names = [t.id for t in n.targets if isinstance(t, ast.Name)]
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            names = [n.target.id]
        for nm in names:
            seg = ast.get_source_segment(src, n)
            out[nm] = seg
            if isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out[nm + '.' + m.name] = ast.get_source_segment(src, m)
    _cache[path] = (out, src)
    return _cache[path]

def vendored(mod):
    return mod_file(CUR, mod) or mod_file(TGT, mod)

MODRE = re.compile(r'^(api|rag|common|deepdoc|agent|admin|graphrag|memory|test)(\.[A-Za-z_][A-Za-z0-9_]*)+$')

def lab_files():
    fs = sorted(glob.glob(os.path.join(LAB, '*.py')) + glob.glob(os.path.join(LAB, 'harness', '*.py')))
    return fs

refs = {}   # (mod, attr) -> set of lab file:line
def add(mod, attr, f, line):
    refs.setdefault((mod, attr), set()).add(f'{os.path.relpath(f, os.path.dirname(LAB))}:{line}')

for f in lab_files():
    src = open(f, encoding='utf-8').read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        print('SKIP', f, e, file=sys.stderr); continue
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            if vendored(n.module):
                for a in n.names:
                    sub = n.module + '.' + a.name
                    if vendored(sub):
                        alias[a.asname or a.name] = sub
                        add(sub, '*', f, n.lineno)
                    else:
                        add(n.module, a.name, f, n.lineno)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if vendored(a.name):
                    alias[a.asname or a.name.split('.')[0]] = a.name if a.asname else a.name.split('.')[0]
                    add(a.name, '*', f, n.lineno)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            s = n.value
            if MODRE.match(s):
                parts = s.split('.')
                for i in range(len(parts), 0, -1):
                    m = '.'.join(parts[:i])
                    if vendored(m):
                        rest = parts[i:]
                        add(m, '.'.join(rest[:2]) if rest else '*', f, n.lineno)
                        break
    # module-attribute chains via aliases (also covers import_module results assigned to names: heuristic)
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
            fn = n.value.func
            fname = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else '')
            if fname in ('import_module',) and n.value.args and isinstance(n.value.args[0], ast.Constant):
                m = n.value.args[0].value
                if isinstance(m, str) and vendored(m):
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            alias[t.id] = m
                        elif isinstance(t, ast.Attribute):
                            alias[t.attr] = m
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute):
            chain = []
            cur = n
            while isinstance(cur, ast.Attribute):
                chain.append(cur.attr); cur = cur.value
            if isinstance(cur, ast.Name) and cur.id in alias:
                chain.reverse()
                m = alias[cur.id]
                # descend submodules
                i = 0
                while i < len(chain) and vendored(m + '.' + chain[i]):
                    m = m + '.' + chain[i]; i += 1
                if i < len(chain):
                    add(m, '.'.join(chain[i:i+2]), f, n.lineno)

rows = []
for (mod, attr), sites in sorted(refs.items()):
    cp, tp = mod_file(CUR, mod), mod_file(TGT, mod)
    cd, td = defs(cp), defs(tp)
    if attr == '*':
        status = 'module-same' if (cd and td and cd[1] == td[1]) else ('module-new' if not cd else ('module-gone' if not td else 'module-changed'))
    else:
        a = attr
        cs = cd[0].get(a) if cd else None
        ts = td[0].get(a) if td else None
        if cs is None and '.' in a:
            a = a.split('.')[0]
            cs = cd[0].get(a) if cd else None
            ts = td[0].get(a) if td else None
        if cs is None and ts is None:
            status = 'not-top-level'
        elif cs == ts:
            status = 'same'
        elif cs is None:
            status = 'new-at-target'
        elif ts is None:
            status = 'GONE-at-target'
        else:
            status = 'CHANGED'
        attr = a if a == attr else attr + ' (as ' + a + ')'
    rows.append({'module': mod, 'attr': attr, 'status': status, 'sites': sorted(sites)})

json.dump(rows, open(OUT, 'w'), indent=1)
from collections import Counter
print(Counter(r['status'] for r in rows))
for r in rows:
    if r['status'] not in ('same', 'module-same'):
        print(r['status'], r['module'], r['attr'], len(r['sites']), r['sites'][:4])
