import ast, pathlib, sys
root = pathlib.Path("/home/jo/rf/ragflow_go/vision_sidecar/vendor")
for p in sorted(root.rglob("*.py")):
    rel = p.relative_to(root.parent).as_posix()
    if "/test/" in "/"+rel or "/tests/" in rel or "api/apps/" in rel:
        continue
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except Exception as e:
        print("PARSE_FAIL", rel, e); continue
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == "gather" and isinstance(f.value, ast.Name) and f.value.id == "asyncio":
                kw = {k.arg: k.value for k in node.keywords}
                re_ = kw.get("return_exceptions")
                if re_ is None:
                    state = "DEFAULT"
                elif isinstance(re_, ast.Constant) and re_.value is True:
                    state = "TRUE"
                elif isinstance(re_, ast.Constant) and re_.value is False:
                    state = "FALSE"
                else:
                    state = "DYN"
                print(f"{state}\t{rel}:{node.lineno}")
