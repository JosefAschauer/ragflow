"""parse_ft.py <forktest output>... -> JSON {"ids": {nodeid: outcome}, "summary": [...], "collection_failed": bool, "errors_collecting": [...]}

pytest -v prints '<nodeid> PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS [ n%]'. An id with a setup ERROR after a PASSED
call keeps both (the later outcome wins, 'ERROR' is kept as 'PASSED+ERROR')."""
import json, re, sys

LINE = re.compile(r"^(test/\S+?::\S.*?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?: \(.*\))?\s+\[\s*\d+%\]\s*$")
res = {"ids": {}, "summary": [], "collection_failed": False, "errors_collecting": [], "files": []}
for path in sys.argv[1:]:
    res["files"].append(path)
    for ln in open(path, errors="replace").read().splitlines():
        m = LINE.match(ln)
        if m:
            nid, o = m.group(1), m.group(2)
            prev = res["ids"].get(nid)
            res["ids"][nid] = f"{prev}+{o}" if prev and prev != o else o
        if re.match(r"^=+ .*(passed|failed|error|skipped).* in [\d.]+s", ln):
            res["summary"].append(f"{path.rsplit('/', 1)[-1]}: {ln.strip('= ')}")
        if ln.strip() == "collection failed" or ln.strip() == "a named file collected nothing":
            res["collection_failed"] = True
        m2 = re.match(r"^ERROR collecting (\S+)", ln) or re.match(r"^_+ ERROR collecting (\S+) _+$", ln)
        if m2:
            res["errors_collecting"].append(m2.group(1))
res["errors_collecting"] = sorted(set(res["errors_collecting"]))
json.dump(res, sys.stdout, indent=1, sort_keys=True)
