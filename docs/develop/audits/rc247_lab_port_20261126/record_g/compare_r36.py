"""RC-247 U-G: the fake gateway change must leave every earlier recorded sequence unchanged. Compares two outputs of
the r36 recorder (revendor_r36/record/record_run.sh over test_canonical_query): one with the worktree's base fake
(HEAD's vision_sidecar), one with the changed fake. StagesThreeTests is new and only in the second.
Usage: python3 -B compare_r36.py <base.json> <changed.json>"""
import json
import sys

base, changed = (json.load(open(path, encoding="utf-8")) for path in sys.argv[1:3])
NEW = "test_canonical_query.StagesThreeTests."
kept = [s for s in changed if not s["test"].startswith(NEW)]
new = [s for s in changed if s["test"].startswith(NEW)]
print("base sequences %d, changed %d (new StagesThreeTests %d)" % (len(base), len(changed), len(new)))
if [s["test"] for s in base] != [s["test"] for s in kept]:
    raise SystemExit("the test order or sequence count differs")
differ = [s["test"] for s, t in zip(base, kept) if s["requests"] != t["requests"]]
print("sequences differing: %d %s" % (len(differ), differ))
raise SystemExit(1 if differ else 0)
