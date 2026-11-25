import ast, pathlib, sys
V = pathlib.Path("/home/jo/rf/ragflow_go/vision_sidecar")
def is_gather(n):
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr=="gather" and isinstance(n.func.value, ast.Name) and n.func.value.id=="asyncio"
def drains(nodes):
    for root in nodes:
        for n in ast.walk(root):
            if is_gather(n) and any(k.arg=="return_exceptions" and isinstance(k.value, ast.Constant) and k.value.value is True for k in n.keywords):
                return True
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr=="cancel":
                return True
    return False
for line in open(sys.argv[1]):
    if not line.strip(): continue
    loc = line.split()[-1] if False else line.strip()
    rel, ln = loc.rsplit(":",1); ln=int(ln)
    tree = ast.parse((V/rel).read_text(encoding="utf-8"))
    parents={}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p): parents[c]=p
    target=None
    for n in ast.walk(tree):
        if is_gather(n) and n.lineno==ln: target=n
    cur=target; status="NO_TRY"
    while cur in parents:
        cur=parents[cur]
        if isinstance(cur, ast.Try) and any(s is target or any(x is target for x in ast.walk(s)) for s in cur.body):
            status = "DRAINED_in_handler" if drains(cur.handlers) else ("TRY_NO_DRAIN" if cur.handlers or cur.finalbody else "TRY_NO_HANDLER")
            if status.startswith("TRY_NO") and cur.finalbody and drains([cur]): status="DRAINED_in_finally"
            break
    print(f"{status}\t{rel}:{ln}")
