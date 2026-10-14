"""F-Q-20 (production bug register PB-2): WordNet synonyms and highlight keywords must not depend on the process hash
seed (q1e3_prodbug_fix_plan.md §2.2-§2.4).

The shared golden `vision_sidecar/testdata/synonym_order_golden.json` was generated from
`wordnet.synsets(token)` order directly, independently of `Dealer.lookup`; the Go test reads the same file. The seed
tests run the vendored code in child interpreters under fixed `PYTHONHASHSEED` values, so a set-ordered mutant is
deterministic there. Lab runtime only (the vendored fork and the lab NLTK data)."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "testdata" / "synonym_order_golden.json"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
NLTK_DATA = "/lab-assets/ragflow_deps/nltk_data"
QUESTION = "give herbal treatment for sinus pain with herb tea"
_FORK = None

LOAD = r"""
import os, sys, json
sys.path.insert(0, %r)
cwd = os.getcwd()
import canonical_bootstrap as b
b.write_inert_config()
b.load_query_modules()
os.chdir(cwd)
""" % str(HERE)

SEARCH = r"""
import asyncio
from unittest import mock
from common import settings
from rag.nlp import search

class Store:
    def __init__(self):
        self.keywords = None
    def search(self, *args, **kwargs):
        return {"hits": {"total": {"value": 1, "relation": "eq", "scope": "exact"}, "hits": []}}
    def get_total(self, res):
        return 1
    def get_doc_ids(self, res):
        return []
    def get_highlight(self, res, keywords, field):
        self.keywords = list(keywords)
        return {}
    def get_aggregation(self, res, field):
        return []
    def get_fields(self, res, fields):
        return {}

def recorded_keywords(question):
    store = Store()
    dealer = search.Dealer(store)
    with mock.patch.object(settings, "DOC_ENGINE_QDRANT", False):
        asyncio.run(dealer.search({"question": question}, ["idx"], ["kb"], None, highlight=True))
    return store.keywords
"""


def fork():
    global _FORK
    if _FORK is None:
        os.environ.setdefault("NLTK_DATA", NLTK_DATA)
        namespace = {}
        exec(LOAD, namespace)
        from rag.nlp import synonym, search
        from rag.utils import qdrant_conn
        exec(SEARCH, namespace)
        _FORK = SimpleNamespace(synonym=synonym, search=search, qdrant_conn=qdrant_conn,
                                recorded_keywords=namespace["recorded_keywords"])
    return _FORK


def child(seed, body):
    """Runs body after loading the vendored fork in a fresh interpreter under PYTHONHASHSEED=seed; the last stdout
    line is its JSON result."""
    script = LOAD + SEARCH + body
    done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=900, cwd=str(HERE),
                          env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": str(seed), "NLTK_DATA": NLTK_DATA})
    if done.returncode != 0:
        raise AssertionError(done.stderr.decode(errors="replace")[-3000:])
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


def golden():
    return json.loads(GOLDEN.read_text())


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class SynonymOrderTests(unittest.TestCase):
    def test_s1_lookup_is_the_same_under_two_hash_seeds(self):
        body = "from rag.nlp import synonym\nprint(json.dumps(synonym.Dealer().lookup('give')))\n"
        one, two = child(1, body), child(2, body)
        self.assertEqual(one, golden()["tokens"]["give"])
        self.assertEqual(two, golden()["tokens"]["give"])

    def test_s2_lookup_equals_the_wordnet_order_golden(self):
        dealer = fork().synonym.Dealer()
        doc = golden()
        self.assertEqual(doc["topn"], 8)
        for token, want in doc["tokens"].items():
            with self.subTest(token=token):
                self.assertEqual(dealer.lookup(token), want)

    def test_s3_the_token_is_never_returned_and_dictionary_hits_keep_file_order(self):
        dealer = fork().synonym.Dealer()
        for token in golden()["tokens"]:
            self.assertNotIn(token, dealer.lookup(token, topn=50))
        self.assertIn("establish", dealer.lookup("give", topn=50))
        dealer.dictionary = {"zeta": ["omega", "alpha", "mu"]}
        self.assertEqual(dealer.lookup("zeta", topn=2), ["omega", "alpha"])

    def test_s4_highlight_keywords_are_the_same_under_two_hash_seeds(self):
        body = "print(json.dumps(recorded_keywords(%r)))\n" % QUESTION
        one, two = child(1, body), child(2, body)
        here = fork().recorded_keywords(QUESTION)
        self.assertEqual(one, two)
        self.assertEqual(one, here)
        self.assertIn("establish", here)
        self.assertLess(here.index("give"), here.index("yield"))

    def test_s5_highlight_marking_follows_keyword_order(self):
        conn = object.__new__(fork().qdrant_conn.QdrantConnection)
        res = {"hits": {"hits": [{"_id": "c1", "highlight": {"content_ltks": ["drink herb tea daily"]},
                                  "_source": {"content_with_weight": " drink herb tea daily "}}]}}
        self.assertIn("<em>herb tea</em>", conn.get_highlight(res, ["herb tea", "tea"], "content_with_weight")["c1"])
        self.assertIn("herb <em>tea</em>", conn.get_highlight(res, ["tea", "herb tea"], "content_with_weight")["c1"])


    def test_s6_the_recomputation_tool_reproduces_highlights_and_checks_the_seed(self):
        probe = child(7, 'print(json.dumps(hash("q1e-seed-probe")))\n')
        content = " give herb tea daily "
        job = {"seed": 7, "seed_probe": probe, "lab_tree": str(HERE), "prod_tree": str(HERE),
               "cases": {"k": {"question": QUESTION, "chunks": [
                   {"id": "c1", "content": content, "lab": "x herb tea", "prod": "x herb tea"},
                   # punctuation: the API highlight is remove_redundant_spaces(get_highlight(...)) (search.py:2731)
                   {"id": "c2", "content": ' Yin - herb tea : more ( tea ) " herb " [ tea ] ', "lab": "x herb tea",
                    "prod": "x herb tea"}]}}}
        tool = str(HERE / "harness" / "q1e_fq20_recompute.py")
        run = lambda doc: json.loads(subprocess.run(  # noqa: E731
            [sys.executable, "-B", tool], input=json.dumps(doc).encode(), capture_output=True, timeout=1800,
            check=True, env={"PATH": "/usr/bin:/bin"}).stdout)
        out = run(job)
        case = out["cases"]["k"]
        self.assertTrue(case["seed_probe_ok"])
        self.assertEqual(case["chunks"]["c1"]["lab"], case["chunks"]["c1"]["prod"])
        self.assertIn("<em>", case["chunks"]["c1"]["lab"])
        self.assertEqual(out["child_seed_probe"], probe)
        punctuated = case["chunks"]["c2"]["lab"]
        # get_highlight marks " Yin - <em>herb</em> <em>tea</em> : more ( <em>tea</em> ) ..."; the API applies
        # remove_redundant_spaces to it (search.py:2731), which keeps "[ " (not a left boundary there)
        self.assertEqual(punctuated, ' Yin-<em>herb</em> <em>tea</em>:more (<em>tea</em>) "<em>herb</em>"[ <em>tea</em>] ')
        self.assertEqual(punctuated, case["chunks"]["c2"]["prod"])
        self.assertFalse(run(dict(job, seed_probe=probe + 1))["cases"]["k"]["seed_probe_ok"])


if __name__ == "__main__":
    unittest.main()
