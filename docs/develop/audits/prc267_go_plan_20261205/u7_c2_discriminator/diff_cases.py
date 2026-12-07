"""Compare a regenerated fork-settings golden against the committed one, per helper and case.

Usage: python3 -I -B diff_cases.py <committed.json> <new.json>

The compared value: the new case's `output` / `exception` against the committed case's `lab_output` /
`lab_exception` when present, else its `output` / `exception`.
"""
import json
import sys


def value(case, lab):
    if lab and ("lab_output" in case or "lab_exception" in case):
        return {"output": case["lab_output"]} if "lab_output" in case else {"exception": case["lab_exception"]}
    return {k: case[k] for k in ("output", "exception") if k in case}


def sdiff(a, b, path="", out=None, limit=12):
    """Minimal structural diff: list of (path, committed, new) leaves."""
    if out is None:
        out = []
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            p = "%s.%s" % (path, k)
            if k not in a:
                out.append((p, "<absent>", b[k]))
            elif k not in b:
                out.append((p, a[k], "<absent>"))
            elif a[k] != b[k]:
                sdiff(a[k], b[k], p, out, limit)
    elif isinstance(a, list) and isinstance(b, list):
        if path.endswith(".calls") or path.endswith("calls"):
            na = [c.get("call") if isinstance(c, dict) else c for c in a]
            nb = [c.get("call") if isinstance(c, dict) else c for c in b]
            if na != nb:
                out.append((path + "[call names]", na, nb))
                return out
        if len(a) != len(b):
            out.append((path + "[len]", len(a), len(b)))
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                sdiff(x, y, "%s[%d]" % (path, i), out, limit)
    else:
        out.append((path, a, b))
    return out


def short(v, n=220):
    s = json.dumps(v, sort_keys=True)
    return s if len(s) <= n else s[:n] + "...(%d chars)" % len(s)


def main():
    old = json.load(open(sys.argv[1]))["helpers"]
    new = json.load(open(sys.argv[2]))["helpers"]
    rows, details, listed, input_changed = [], [], [], []
    marked = {"differing": 0, "equal": 0}
    unmarked = {"differing": 0, "equal": 0}
    for helper in list(old) + [h for h in new if h not in old]:
        ocases = {c["name"]: c for c in old.get(helper, {}).get("cases", [])}
        ncases = {c["name"]: c for c in new.get(helper, {}).get("cases", [])}
        eq = diff = missing = inchg = 0
        diffs, missing_names = [], []
        for name, oc in ocases.items():
            if name not in ncases:
                missing += 1
                missing_names.append(name)
                continue
            nc = ncases[name]
            if oc["input"] != nc["input"]:
                inchg += 1
                input_changed.append((helper, name))
            a, b = value(oc, True), value(nc, False)
            bucket = marked if "RC-120" in oc.get("deviation", "") else unmarked
            if a == b:
                eq += 1
                bucket["equal"] += 1
            else:
                diff += 1
                bucket["differing"] += 1
                diffs.append((name, sdiff(a, b)))
        newc = [n for n in ncases if n not in ocases]
        if helper not in new:
            note = " (helper MISSING)"
        elif helper not in old:
            note = " (helper NEW)"
        else:
            note = ""
        rows.append((helper + note, len(ocases), eq, diff, missing, len(newc)))
        if missing_names or newc:
            listed.append((helper, missing_names, newc))
        if diffs:
            details.append((helper, diffs))
    w = max(len(r[0]) for r in rows)
    print("%-*s %6s %6s %6s %7s %4s" % (w, "helper", "total", "equal", "differ", "missing", "new"))
    for r in rows:
        print("%-*s %6d %6d %6d %7d %4d" % ((w,) + r))
    tot = [sum(r[i] for r in rows) for i in range(1, 6)]
    print("%-*s %6d %6d %6d %7d %4d" % ((w, "TOTAL") + tuple(tot)))
    print()
    print("committed RC-120-marked cases: differing %(differing)d, equal %(equal)d" % marked)
    print("committed unmarked cases:      differing %(differing)d, equal %(equal)d" % unmarked)
    print("cases whose input changed (compared anyway): %d %s" % (len(input_changed), input_changed))
    for helper, missing_names, newc in listed:
        print("\n-- %s: MISSING %d %s" % (helper, len(missing_names), missing_names))
        print("-- %s: NEW %d %s" % (helper, len(newc), newc))
    for helper, diffs in details:
        print("\n== %s: %d differing" % (helper, len(diffs)))
        for name, d in diffs[:3]:
            print("  - %s" % name)
            for path, a, b in d:
                print("      %s\n        committed: %s\n        new:       %s" % (path, short(a), short(b)))


if __name__ == "__main__":
    main()
