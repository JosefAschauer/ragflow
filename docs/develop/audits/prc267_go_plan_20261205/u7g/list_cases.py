"""U7-G G5: a full per-case listing of a regenerated fork-settings golden against the committed one.

Usage: python3 -I -B list_cases.py <committed.json> <new.json>

Every helper, every case, one status line each: EQUAL, DIFFERS, MISSING (in the committed golden only), NEW (in the new
golden only). The compared value is the new case's `output` / `exception` (no lab rule) against the committed case's
`lab_output` when it has one, else its `output` / `exception`; a new case's own `lab_output` is listed as well.

A DIFFERS case is listed in full: the input change (if any), every call of both records with its arguments, and four
flags over an output with `calls`:
  effectful_equal  the calls without `get_parser_config`, in order, are equal
  gpc_multiset     the `get_parser_config` records are equal as a multiset
  return_equal     `return` is equal
  stored_equal     `stored_after` is equal
plus the structural differences of the other output keys. Nothing is truncated.
"""
import collections
import json
import sys


# U7-G renames (lead ruling at stop (a)): (helper, committed name) -> new name, so the pair is listed as one case.
RENAMED = {
    ("update_dataset vision guard block", "provider part change only, with chunks: allowed"):
        "provider part change only, with chunks: refused (full id)",
    ("update_chunk_method", "method change with parser_config: reset only"):
        "method change with parser_config: the reset carries the write",
}


def compared(case, committed):
    if committed and "lab_output" in case:
        return {"output": case["lab_output"]}
    return {k: case[k] for k in ("output", "exception") if k in case}


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def leaves(a, b, path=""):
    """Every differing leaf (path, committed, new)."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            p = "%s.%s" % (path, k)
            if k not in a:
                yield p, "<absent>", b[k]
            elif k not in b:
                yield p, a[k], "<absent>"
            elif a[k] != b[k]:
                yield from leaves(a[k], b[k], p)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                yield from leaves(x, y, "%s[%d]" % (path, i))
    else:
        yield path, a, b


def is_gpc(call):
    return isinstance(call, dict) and call.get("call") == "get_parser_config"


def calls_flags(a, b):
    ca, cb = a.get("calls", []), b.get("calls", [])
    eff_a, eff_b = [c for c in ca if not is_gpc(c)], [c for c in cb if not is_gpc(c)]
    gpc_a = collections.Counter(dump(c) for c in ca if is_gpc(c))
    gpc_b = collections.Counter(dump(c) for c in cb if is_gpc(c))
    return {"effectful_equal": eff_a == eff_b, "gpc_multiset": gpc_a == gpc_b,
            "return_equal": a.get("return") == b.get("return"),
            "stored_equal": a.get("stored_after") == b.get("stored_after")}


def main():
    old = json.load(open(sys.argv[1]))["helpers"]
    new = json.load(open(sys.argv[2]))["helpers"]
    totals = collections.Counter()
    out = []
    for helper in list(old) + [h for h in new if h not in old]:
        ocases = {RENAMED.get((helper, c["name"]), c["name"]): c for c in old.get(helper, {}).get("cases", [])}
        ncases = {c["name"]: c for c in new.get(helper, {}).get("cases", [])}
        counts = collections.Counter()
        lines = []
        for name in list(ocases) + [n for n in ncases if n not in ocases]:
            oc, nc = ocases.get(name), ncases.get(name)
            if nc is None:
                counts["MISSING"] += 1
                lines.append("  MISSING  %s" % name)
                continue
            if oc is None:
                counts["NEW"] += 1
                lines.append("  NEW      %s" % name)
                lines.append("           input:  %s" % dump(nc["input"]))
                lines.append("           result: %s" % dump(compared(nc, False)))
                if "lab_output" in nc:
                    lines.append("           lab_output (%s): %s" % (nc.get("deviation"), dump(nc["lab_output"])))
                continue
            a, b = compared(oc, True), compared(nc, False)
            input_changed = oc["input"] != nc["input"]
            marks = []
            if oc["name"] != name:
                marks.append("renamed from %r" % oc["name"])
            if input_changed:
                marks.append("input changed")
            if "deviation" in oc:
                marks.append("committed deviation %s" % oc["deviation"])
            if "deviation" in nc:
                marks.append("new deviation %s" % nc["deviation"])
            if a == b and "lab_output" not in nc:
                counts["EQUAL"] += 1
                lines.append("  EQUAL    %s%s" % (name, " [%s]" % "; ".join(marks) if marks else ""))
                continue
            counts["DIFFERS"] += 1
            lines.append("  DIFFERS  %s%s" % (name, " [%s]" % "; ".join(marks) if marks else ""))
            if input_changed:
                for path, x, y in leaves(oc["input"], nc["input"], "input"):
                    lines.append("           %s: %s -> %s" % (path, dump(x), dump(y)))
            if "lab_output" in nc:
                lines.append("           new lab_output: %s" % dump(nc["lab_output"]))
            ao, bo = a.get("output"), b.get("output")
            if isinstance(ao, dict) and isinstance(bo, dict) and ("calls" in ao or "calls" in bo):
                lines.append("           flags: %s" % dump(calls_flags(ao, bo)))
                lines.append("           committed calls:")
                lines.extend("             %s" % dump(c) for c in ao.get("calls", []))
                lines.append("           new calls:")
                lines.extend("             %s" % dump(c) for c in bo.get("calls", []))
                rest_a = {k: v for k, v in ao.items() if k != "calls"}
                rest_b = {k: v for k, v in bo.items() if k != "calls"}
                for path, x, y in leaves(rest_a, rest_b, "output"):
                    lines.append("           %s: %s -> %s" % (path, dump(x), dump(y)))
            else:
                for path, x, y in leaves(a, b, ""):
                    lines.append("           %s: %s -> %s" % (path, dump(x), dump(y)))
        totals.update(counts)
        out.append("== %s: %s" % (helper, ", ".join("%s %d" % (k, counts[k])
                                                    for k in ("EQUAL", "DIFFERS", "MISSING", "NEW") if counts[k])))
        out.extend(lines)
    print("TOTAL: %s" % ", ".join("%s %d" % (k, totals[k]) for k in ("EQUAL", "DIFFERS", "MISSING", "NEW")))
    print("\n".join(out))


if __name__ == "__main__":
    main()
