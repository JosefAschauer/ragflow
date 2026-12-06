"""parse_suite.py <suite dir> -> JSON {module: {"ran": N, "summary": str, "ids": {id: outcome}, "fail_headers": [...]}}

Per id: the outcome on the unittest -v '... <outcome>' line. Cross-check: the ids counted must equal 'Ran N'
(minus nothing: subtests do not add to Ran); fails hard on a mismatch."""
import json, os, re, sys

d = sys.argv[1]
ID = re.compile(r"^(test\w*) \(([\w.]+)\)")
OUT = re.compile(r"\.\.\. (ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$")
BARE = re.compile(r"^(ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$")
HDR = re.compile(r"^(FAIL|ERROR): (\S+) \(([\w.]+)\)(.*)$")
res = {}
bad = []
for f in sorted(os.listdir(d)):
    if not f.endswith(".log"):
        continue
    m = f[:-4]
    lines = open(os.path.join(d, f), errors="replace").read().splitlines()
    ids, pending, heads = {}, None, []
    for ln in lines:
        mi = ID.match(ln)
        if mi:
            pending = mi.group(2)
        mo = OUT.search(ln) or (BARE.match(ln) if pending else None)
        if mo and pending:
            o = mo.group(1)
            o = "skipped" if o.startswith("skipped") else o
            ids[pending] = o
            pending = None
        mh = HDR.match(ln)
        if mh:
            heads.append(f"{mh.group(1)} {mh.group(3)}{mh.group(4)}")
    ran = [int(x) for x in re.findall(r"^Ran (\d+) test", "\n".join(lines), re.M)]
    summ = [ln for ln in lines if re.match(r"^(OK|FAILED)", ln)]
    entry = {"ran": ran[-1] if ran else None, "summary": summ[-1] if summ else "NO SUMMARY", "ids": ids, "fail_headers": heads}
    # setUpClass / module errors have no '...' line; they appear as ERROR headers only
    if entry["ran"] is not None and entry["ran"] != len(ids):
        bad.append(f"{m}: Ran {entry['ran']} but {len(ids)} ids parsed")
    res[m] = entry
json.dump(res, sys.stdout, indent=1, sort_keys=True)
if bad:
    print("\nPARSE MISMATCH:\n" + "\n".join(bad), file=sys.stderr)
    sys.exit(1)
