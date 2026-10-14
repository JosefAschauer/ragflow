"""F-Q-20 seed-pinned recomputation of P4 highlights (plan docs/develop/audits/go_query_seam_20261008/
q1e3_prodbug_fix_plan.md §2.3, v3 V2-8). Runs in the lab image (the interpreter the production harness ran under:
string hashing depends on the seed and the Python version), --network none.

stdin: {"seed": int, "seed_probe": int, "lab_tree": path, "prod_tree": path,
        "cases": {case: {"question": str, "chunks": [{"id", "content", "lab", "prod"}]}}}
For each side a child interpreter loads that side's vendored fork (the lab's tree, fixed; production's oracle tree
under PYTHONHASHSEED=seed) and computes, through the unchanged Dealer.search keyword path and
QdrantConnection.get_highlight, the highlight of every listed chunk. The production child first reports
hash("q1e-seed-probe"); it must equal the P4 harness's ready-frame seed_probe.
stdout: {"cases": {case: {"seed_probe_ok": bool, "chunks": {id: {"lab": str, "prod": str}}, "diagnostics": {...}}}}

Limit: get_highlight reads the hit's engine highlight only to skip empty ones and to test English; the recorded
highlight stands in for it. A non-English recorded highlight is not recomputable and is reported (the row fails)."""
import json
import os
import subprocess
import sys

SEED_PROBE_TEXT = "q1e-seed-probe"
CHILD = r"""
import asyncio, json, os, sys
from unittest import mock
tree, side = sys.argv[1], sys.argv[2]     # read first: load_query_modules resets sys.argv
sys.path.insert(0, tree)
cwd = os.getcwd()
import canonical_bootstrap as b
b.write_inert_config()
b.load_query_modules()
os.chdir(cwd)
from common import settings
from rag.nlp import search, is_english
from rag.utils.qdrant_conn import QdrantConnection
from common.string_utils import remove_redundant_spaces
job = json.loads(sys.stdin.read())

class Store:
    keywords = None
    def search(self, *a, **k):
        return {"hits": {"total": {"value": 1, "relation": "eq", "scope": "exact"}, "hits": []}}
    def get_total(self, res): return 1
    def get_doc_ids(self, res): return []
    def get_highlight(self, res, keywords, field):
        Store.keywords = list(keywords)
        return {}
    def get_aggregation(self, res, field): return []
    def get_fields(self, res, fields): return {}

out = {"seed_probe": hash(%r), "cases": {}}
conn = object.__new__(QdrantConnection)
for case, spec in job["cases"].items():
    Store.keywords = None
    dealer = search.Dealer(Store())
    with mock.patch.object(settings, "DOC_ENGINE_QDRANT", False):
        asyncio.run(dealer.search({"question": spec["question"]}, ["idx"], ["kb"], None, highlight=True))
    hits = []
    for ch in spec["chunks"]:
        recorded = ch[side] or ""
        hits.append({"_id": ch["id"], "highlight": {"content_ltks": [recorded]} if recorded else {},
                     "_source": {"content_with_weight": ch["content"]}})
    marks = conn.get_highlight({"hits": {"hits": hits}}, Store.keywords, "content_with_weight")
    # search.py:2731: the API highlight is remove_redundant_spaces(get_highlight(...)) (fix round 1, R3)
    out["cases"][case] = {"keywords": Store.keywords,
                          "highlights": {h["_id"]: remove_redundant_spaces(marks[h["_id"]]) if h["_id"] in marks
                                         else None for h in hits},
                          "non_english": [ch["id"] for ch in spec["chunks"]
                                          if ch[side] and not is_english((ch[side] or "").split())]}
print(json.dumps(out))
""" % SEED_PROBE_TEXT


def run_side(tree, side, job, seed):
    env = {"PATH": "/usr/bin:/bin", "NLTK_DATA": "/lab-assets/ragflow_deps/nltk_data"}
    if seed is not None:
        env["PYTHONHASHSEED"] = str(seed)
    done = subprocess.run([sys.executable, "-B", "-c", CHILD, tree, side], input=json.dumps(job).encode(),
                          capture_output=True, timeout=1800, cwd="/tmp", env=env)
    if done.returncode != 0:
        raise SystemExit("%s child failed: %s" % (side, done.stderr.decode(errors="replace")[-3000:]))
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


def main():
    job = json.loads(sys.stdin.read())
    lab = run_side(job["lab_tree"], "lab", job, None)
    prod = run_side(job["prod_tree"], "prod", job, int(job["seed"]))
    probe_ok = prod["seed_probe"] == job["seed_probe"]
    out = {"seed": job["seed"], "seed_probe": job["seed_probe"], "child_seed_probe": prod["seed_probe"], "cases": {}}
    for case, spec in job["cases"].items():
        lc, pc = lab["cases"][case], prod["cases"][case]
        non_english = sorted(set(lc["non_english"]) | set(pc["non_english"]))
        out["cases"][case] = {
            "seed_probe_ok": probe_ok and not non_english,
            "chunks": {ch["id"]: {"lab": lc["highlights"].get(ch["id"]), "prod": pc["highlights"].get(ch["id"])}
                       for ch in spec["chunks"]},
            "diagnostics": {"lab_keywords": lc["keywords"], "prod_keywords": pc["keywords"],
                            "only_lab": sorted(set(lc["keywords"]) - set(pc["keywords"])),
                            "only_prod": sorted(set(pc["keywords"]) - set(lc["keywords"])),
                            "non_english": non_english}}
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
