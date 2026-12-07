"""Class (b) test for the C2 discriminator (advisor ruling 2026-12-07).

A differing case is (b) when, with each carried write expanded into a separate
DocumentService.update_parser_config call right after its reset:
  1. the effectful calls (all but get_parser_config) are identical in order and arguments;
  2. only one reset carries a write, and it is the last successful reset;
  3. the get_parser_config calls are the same multiset (same arguments), only moved;
  4. return and stored_after are equal.
The committed write call records no arguments, so the write is compared by its
effect (stored_after); the reset stub applies prod's anchored merge.

Usage: python3 -I -B check_b.py <committed golden> <new golden>
"""
import json
import sys
from collections import Counter

PURE = "get_parser_config"
WRITE = "DocumentService.update_parser_config"
RESET = "reset_document_for_reparse"


def expand(calls):
    out = []
    for c in calls:
        if c["call"] == RESET and ("parser_config" in c or "remove_keys" in c):
            out.append({k: v for k, v in c.items() if k not in ("parser_config", "remove_keys")})
            if not c.get("refused"):  # a refused reset writes nothing
                out.append({"call": WRITE})
        else:
            out.append(c)
    return out


def check(a, b):
    reasons = []
    for key in sorted(set(a) | set(b)):
        if key != "calls" and a.get(key) != b.get(key):
            reasons.append("field %s differs" % key)
    ca, cb = a["calls"], b["calls"]
    carrying = [i for i, c in enumerate(cb) if c["call"] == RESET and ("parser_config" in c or "remove_keys" in c)
                and not c.get("refused")]
    ok_resets = [i for i, c in enumerate(cb) if c["call"] == RESET and not c.get("refused")]
    if len(carrying) > 1:
        reasons.append("more than one carrying reset")
    if carrying and (not ok_resets or carrying[-1] != ok_resets[-1]):
        reasons.append("the carrying reset is not the last successful reset")
    eff_a = [c for c in ca if c["call"] != PURE]
    eff_b = [c for c in expand(cb) if c["call"] != PURE]
    if eff_a != eff_b:
        reasons.append("effectful calls differ: %s != %s" % ([c["call"] for c in eff_a], [c["call"] for c in eff_b]))
    pure = lambda calls: Counter(json.dumps(c, sort_keys=True) for c in calls if c["call"] == PURE)
    if pure(ca) != pure(cb):
        reasons.append("get_parser_config calls differ")
    return reasons


def main():
    old = json.load(open(sys.argv[1]))["helpers"]
    new = json.load(open(sys.argv[2]))["helpers"]
    for helper in old:
        if helper not in new:
            continue
        cases = {c["name"]: c for c in new[helper]["cases"]}
        passed, failed = [], []
        for o in old[helper]["cases"]:
            if o["name"] not in cases:
                continue
            a = o.get("lab_output", o.get("lab_exception", o.get("output", o.get("exception"))))
            n = cases[o["name"]]
            b = n.get("output", n.get("exception"))
            if a == b:
                continue
            if not (isinstance(a, dict) and isinstance(b, dict) and "calls" in a and "calls" in b):
                failed.append((o["name"], ["non-call output"]))
                continue
            reasons = check(a, b)
            (failed.append((o["name"], reasons)) if reasons else passed.append(o["name"]))
        if passed or failed:
            print("== %s: (b) %d, not (b) %d" % (helper, len(passed), len(failed)))
            for name, reasons in failed:
                print("   NOT (b): %s: %s" % (name, "; ".join(reasons)))


if __name__ == "__main__":
    main()
