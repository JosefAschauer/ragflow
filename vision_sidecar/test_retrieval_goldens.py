"""Gate Q1 route goldens (slice Q1-a2): testdata/q1_retrieval_goldens.json is what the vendored
`POST /api/v1/retrieval` answers. A vendor bump that changes the route, its decorators, the request
decoding, the model resolvers or the error handlers fails here; the Go route shell is pinned against the same file.

CommittedGoldenTests read only JSON and run anywhere. RetrievalGoldenTests regenerate the file in child
interpreters, as the other fork-oracle fixtures do (TocOracleFixtureTests): the generator installs process-wide state
that cannot be undone inside this test process (the bootstrap's audit hook, alarm and resource limits, socket and
ORM guards, ~1,000 rewrapped service methods)."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "q1_retrieval_goldens.json"
FIXTURES = HERE / "testdata" / "q1_retrieval_fixtures"
PROBE_FIXTURES = HERE.parent / "docs" / "develop" / "audits" / "go_query_seam_20261008" / "q1a" / "fixtures"
GENERATOR = HERE / "harness" / "gen_retrieval_goldens.py"
OTHER_SEEDS = ("4", "8")  # the seeds that moved the tenant-order cases before F-Q-10 (seeds 1-14 surveyed)
# The highlight cases are exact since F-Q-20 (PB-2): synonyms and highlight keywords no longer follow the hash seed.
NOT_EXACT = set()  # F-Q-10 (fork inv-180): the tenant order is the request's, so no case follows the hash seed
# One case per LookupError site of api/db/joint_services/tenant_model_service.py reachable through the route.
LOOKUP_ERROR_SITES = {
    ":52 legacy id not found": "embedding id unknown (legacy lookup not found)",
    ":67 legacy id of another tenant": "embedding legacy tenant_llm id of another tenant",
    ":630 legacy type mismatch": "embedding legacy tenant_llm id of type chat",
    ":633 disabled": "embedding model disabled",
    ":635 unsupported": "embedding model unsupported",
    ":637 wrong type": "embedding model not of type embedding",
    ":641 provider missing": "embedding model provider missing",
    ":648 provider of a tenant not joined": "embedding model on a provider of a tenant not joined",
    ":652 instance missing": "embedding model instance missing",
    ":546 provider name not found": "embedding by name, provider missing",
    ":497 instance name not found": "embedding by name, instance unknown",
    ":512 default instance not found": "embedding by name, default instance renamed and inactive",
    ":572 disabled by name": "embedding by name, model disabled",
    ":574 unsupported by name": "embedding by name, model unsupported",
    ":608 not found by type": "embedding by name, model not of type embedding",
    ":146 rerank (earlier sites masked)": "rerank model disabled",
    ":121 default chat, before the try": "meta_data_filter auto, default chat model disabled",
    ":121 default chat, inside the try": "keyword, default chat model disabled",
}


def load(path):
    return json.loads(Path(path).read_bytes())


class CommittedGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.committed = load(GOLDEN)
        cls.by_name = {c["name"]: c for c in cls.committed["cases"]}

    def answer(self, name):
        c = self.by_name[name]
        return c["response"]["http_status"], c["response"]["json"].get("code"), c["response"]["json"].get("message")

    def test_case_names_are_unique(self):
        self.assertEqual(len(self.by_name), len(self.committed["cases"]))

    def test_committed_goldens_cover_the_required_rows(self):
        status = {name: self.answer(name)[:2] for name in self.by_name}
        self.assertEqual(status["unauthenticated (no user; session path)"], (401, 401))
        self.assertEqual(status["page_size 101 (ValueError before the try)"], (200, 100))
        self.assertEqual(status["page_size string 101 (ValueError before the try)"], (200, 100))
        self.assertEqual(status["in-try not_found"], (200, 102))
        self.assertEqual(status["in-try exception with code 401"], (401, 401))
        self.assertEqual(status["T1 text, one dataset"], (200, 0))  # the auth fixture ran: an owner request succeeds
        self.assertEqual(status["team dataset, membership disabled (status 0)"], (200, 102))
        self.assertEqual(status["team dataset, membership role invite"], (200, 102))
        self.assertEqual(status["team dataset, tenant disabled"], (200, 102))
        self.assertEqual(status["T2 text, two datasets in two tenants (team)"], (200, 0))
        # inv-206: sized page points take the exact patch layout (the box rule's TypeError is gone).
        self.assertEqual(status["V4 vision points with image_width/height (grounding gate, F-Q-8)"], (200, 0))
        self.assertEqual(status["vision model disabled (text-only fallback)"], (200, 0))
        # inv-177: only a structured 401 is a session failure; a message naming 401 or Unauthorized is code 100
        # (api_utils.py:138-155).
        self.assertEqual(status["embedding id containing 401 unknown"], (200, 100))
        self.assertEqual(status["in-try exception mentioning Unauthorized"], (200, 100))

    def test_empty_question_answers_before_later_checks(self):
        for name in ("question empty, document_ids a string", "question whitespace, similarity_threshold not a number",
                     "question empty, meta_data_filter a string", "question empty, document of a dataset not requested",
                     "question empty, knn_top_k -1 and highlight invalid", "question empty, rerank_id unknown"):
            with self.subTest(case=name):
                c = self.by_name[name]["response"]
                self.assertEqual((c["http_status"], c["json"]["code"]), (200, 0))
                self.assertEqual(c["json"]["data"], {"total": 0, "chunks": [], "doc_aggs": {}})

    def test_dataset_rows_are_listed_in_primary_key_order(self):
        message = self.answer("mixed embedding models, request order reversed")[2]
        self.assertEqual(message, self.answer("mixed embedding models")[2])
        self.assertEqual(message, self.answer("mixed embedding models, a dataset id twice")[2])
        self.assertIn("['jina-embeddings-v4@default@HuggingFace', 'bge-m3@default@BAAI']", message)

    def test_vision_settings_are_the_primary_key_first_datasets(self):
        # KBV3 shares KBV's vision model and sparse settings but has its own vision_topk/vision_sparse_topk: in
        # both request orders the fork uses KBV's (the first row in primary-key order), i.e. V1's answer.
        forward = self.by_name["two vision datasets, one vision model, other per-dataset settings"]["response"]
        reverse = self.by_name["two vision datasets, one vision model, other per-dataset settings, request order "
                               "reversed"]["response"]
        self.assertEqual(forward, reverse)
        self.assertEqual(forward, self.by_name["V1 vision"]["response"])

    def test_visual_graph_goldens_pin_the_expansion_and_the_document_scope(self):
        # Q1-vg (q1vg_plan.md): the neighbours' source chunks are answered; with document_ids the fork drops the
        # cross-document neighbour (F-Q-16, search.py:724-738); the master gate sends nothing.
        chunks = lambda name: self.by_name[name]["response"]["json"]["data"]["chunks"]  # noqa: E731
        vg1 = chunks("VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)")
        self.assertLessEqual({"vc4", "vc5", "vcb1"}, {ch["id"] for ch in vg1})
        vg2 = chunks("VG2 visual-graph neighbours with document_ids [DV] (the fork appends the cross-document neighbour)")
        self.assertEqual({ch["document_id"] for ch in vg2}, {"<DV>"})
        self.assertNotIn("vcb1", {ch["id"] for ch in vg2})
        vg0 = chunks("VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)")
        self.assertFalse({"vc4", "vc5", "vcb1"} & {ch["id"] for ch in vg0 if ch.get("vision_hit")})

    def test_list_vision_retrieval_id_answers_text_only(self):
        # F-Q-4 (search.py:472): a list id is one member of the id set; its lookup fails inside the swallow.
        self.assertEqual(self.answer("in-try vision_retrieval_id unhashable"), (200, 0, None))
        self.assertEqual(self.answer("two vision datasets with different vision settings (F-Q-4)")[:2], (200, 100))

    def test_every_reachable_lookup_error_site_is_pinned(self):
        for site, name in LOOKUP_ERROR_SITES.items():
            with self.subTest(site=site):
                http_status, code, message = self.answer(name)
                self.assertEqual((http_status, code), (200, 100), name)
                self.assertTrue(message.startswith("LookupError("), message)

    def test_exact_flags_and_notes(self):
        self.assertEqual({c["name"] for c in self.committed["cases"] if not c["exact"]}, NOT_EXACT)
        for c in self.committed["cases"]:
            if not c["exact"]:
                self.assertTrue(c.get("note"), c["name"])

    def test_no_unmapped_crossing(self):
        for c in self.committed["cases"]:
            self.assertNotIn("unmapped", c, c["name"])

    def test_fixture_copies_match_their_provenance(self):
        provenance = load(FIXTURES / "provenance.json")
        recorded = provenance["files"]
        self.assertEqual({p.name for p in FIXTURES.glob("*.json")} - {"provenance.json"}, set(recorded))
        for name, entry in recorded.items():
            with self.subTest(file=name):
                self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), entry["sha256"])

    @unittest.skipUnless(PROBE_FIXTURES.is_dir(), "the audit directory is outside this checkout (lab mount)")
    def test_fixture_copies_equal_the_inventory_probe_copies(self):
        self.assertEqual({p.name for p in PROBE_FIXTURES.glob("*.json")},
                         {p.name for p in FIXTURES.glob("*.json")} - {"provenance.json"})
        for probe in PROBE_FIXTURES.glob("*.json"):
            with self.subTest(file=probe.name):
                self.assertEqual(probe.read_bytes(), (FIXTURES / probe.name).read_bytes())


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class RetrievalGoldenTests(unittest.TestCase):
    """Forward (seed 0, byte-equal), reversed (byte-equal: no case depends on another) and two other hash seeds
    (every exact=true case equal; the exact=false cases are exactly the ones that move), run concurrently."""

    def test_goldens_are_what_the_vendored_route_answers(self):
        runs = {"forward": ("0", []), "reverse": ("0", ["--reverse"])}
        runs.update({"seed " + seed: (seed, ["--hash-seed", seed]) for seed in OTHER_SEEDS})
        procs = {}
        for label, (seed, args) in runs.items():
            out, err = tempfile.TemporaryFile(), tempfile.TemporaryFile()
            self.addCleanup(out.close)
            self.addCleanup(err.close)
            env = dict(os.environ, PYTHONHASHSEED=seed)
            proc = subprocess.Popen([sys.executable, "-B", str(GENERATOR)] + args, stdout=out, stderr=err, env=env)
            self.addCleanup(proc.kill)  # no-op once it has exited; stops the others when one fails
            procs[label] = (proc, out, err)
        fresh = {}
        for label, (proc, out, err) in procs.items():
            proc.wait(timeout=900)
            out.seek(0)
            err.seek(0)
            self.assertEqual(proc.returncode, 0, "%s: %s" % (label, err.read().decode(errors="replace")[-3000:]))
            fresh[label] = json.loads(out.read())
        committed = load(GOLDEN)
        names = [c["name"] for c in committed["cases"]]
        forward = fresh["forward"]
        self.assertEqual([c["name"] for c in forward["cases"]], names)
        for new, old in zip(forward["cases"], committed["cases"]):
            with self.subTest(case=old["name"]):
                self.assertEqual(new, old)
        self.assertEqual(forward, committed)
        self.assertEqual(fresh["reverse"], committed)
        moved = set()
        for seed in OTHER_SEEDS:
            other = fresh["seed " + seed]
            self.assertEqual(other["hash_seed"], int(seed))
            self.assertEqual([c["name"] for c in other["cases"]], names)
            for new, old in zip(other["cases"], committed["cases"]):
                if old["exact"]:
                    with self.subTest(seed=seed, case=old["name"]):
                        self.assertEqual(new, old)
                elif new != old:
                    moved.add(old["name"])
        self.assertEqual(moved, NOT_EXACT)


if __name__ == "__main__":
    unittest.main()
