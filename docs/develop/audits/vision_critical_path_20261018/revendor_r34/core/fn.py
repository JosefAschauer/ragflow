import ast,sys
def seg(p,name):
    src=open(p).read(); t=ast.parse(src)
    parts=name.split('.')
    for n in ast.walk(t):
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and n.name==parts[-1]:
            return n.lineno, n.end_lineno, ast.get_source_segment(src,n)
    return None
p,name=sys.argv[1],sys.argv[2]
r=seg(p,name)
if r is None: print('NOTFOUND'); sys.exit()
print(f'# {p}:{r[0]}-{r[1]}')
for i,l in enumerate(r[2].splitlines()): print(r[0]+i, l)
