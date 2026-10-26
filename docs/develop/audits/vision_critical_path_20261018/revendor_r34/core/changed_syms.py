"""List every top-level function/class/method/assignment whose source differs between the current
vendor and the target sim vendor, for the non-test python paths of the update set."""
import ast, json, os, sys
CUR, TGT, PATHS, OUT = sys.argv[1:5]
paths = json.load(open(PATHS))['paths']

def syms(path):
    if not os.path.isfile(path):
        return {}
    src = open(path, encoding='utf-8').read()
    tree = ast.parse(src)
    out = {}
    def walk(body, prefix):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out[prefix + n.name] = (ast.get_source_segment(src, n), n.lineno, n.end_lineno)
                if isinstance(n, ast.ClassDef):
                    walk(n.body, prefix + n.name + '.')
            elif isinstance(n, (ast.Assign, ast.AnnAssign)) and not prefix:
                ts = n.targets if isinstance(n, ast.Assign) else [n.target]
                for t in ts:
                    if isinstance(t, ast.Name):
                        out[t.id] = (ast.get_source_segment(src, n), n.lineno, n.end_lineno)
    walk(tree.body, '')
    return out

rows = []
for p in paths:
    if not p.endswith('.py') or p.startswith('test/') or '/test_' in p or p.endswith('conftest.py'):
        continue
    c, t = syms(os.path.join(CUR, p)), syms(os.path.join(TGT, p))
    for k in sorted(set(c) | set(t)):
        cs, ts = c.get(k), t.get(k)
        if cs and ts and cs[0] == ts[0]:
            continue
        st = 'new' if not cs else ('gone' if not ts else 'changed')
        rows.append({'path': p, 'sym': k, 'status': st,
                     'cur': cs[1:] if cs else None, 'tgt': ts[1:] if ts else None})
json.dump(rows, open(OUT, 'w'), indent=1)
for r in rows:
    print(r['status'], r['path'], r['sym'], r['cur'], r['tgt'])
