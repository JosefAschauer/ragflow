"""Q1-e3: labelled stores and the block index, the 82-case matrix, the filtered replay store F, F-Q-16 and its post-S25
drift, the evaluated deviation rows, the universe clause, the data gates, the evidence size rule, the criteria, the
probe picks and the time estimate (host stdlib; no docker, no production, no lab).
Plan: docs/develop/audits/go_query_seam_20261008/q1e3_plan.md + _v2.md + _v2_1.md + _v2_2.md."""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "harness"))
import q1e_common as qc  # noqa: E402
import q1e_data_gates as gates  # noqa: E402
import q1e_driver as drv  # noqa: E402
import q1e_prodbug as pb  # noqa: E402

TP = "/collections/ragflow_t/points/query"
VP = "/collections/ragflow_t_kb_vision/points/query"
S25 = "/collections/ragflow_t_kb_vision/points"
S17 = "/collections/ragflow_t/points"
SCROLL = "/collections/ragflow_t/points/scroll"
FILTER = {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}], "must_not": [{"key": "available_int",
                                                                              "range": {"lt": 1.0}}]}
TEXT = {"limit": 1024, "query": {"fusion": "rrf"}, "with_payload": True, "prefetch": [
    {"filter": FILTER, "limit": 1024, "query": [0.1, 0.2], "score_threshold": 0.2, "using": "dense"},
    {"filter": FILTER, "limit": 1024, "query": {"indices": [1], "values": [1.0]}, "using": "sparse"}]}
VISION_SPARSE = {"filter": FILTER, "limit": 24, "query": {"nearest": {"indices": [1], "values": [2.0]}},
                 "using": "sparse", "with_payload": True}


def entry(path, body, status=200, method="POST", response=None, source="upstream", klass="qdrant", seq=0):
    canonical = qc.canonical_body(json.dumps(body).encode()) if body is not None else ""
    return {"method": method, "path": path, "request": canonical, "status": status, "class": klass, "seq": seq,
            "key": qc.request_key("", method, path, "", canonical), "source": source, "occurrence": 1,
            "content_type": "application/json", "response": json.dumps(response) if response is not None else ""}


def points(*pairs):
    return {"result": {"points": [{"id": i, "score": s} for i, s in pairs]}, "status": "ok"}


def neighbours(*items, kb="kb"):
    """An S25 answer: (point id, doc_id) pairs."""
    return {"result": [{"id": i, "payload": {"doc_id": d, "kb_id": kb, "page_num_int": [1]}} for i, d in items],
            "status": "ok", "time": 0.001}


def labels(default="", **named):
    out = {k: default for k in drv.BLOCK_KINDS}
    out.update(named)
    return out


class Isolated(unittest.TestCase):
    """Every test runs against a private repository tree (fix round 2, finding 5): drv.REPO and the roots derived
    from it point at a mkdtemp, so no test writes into the live checkout and the suite runs with the sidecar mounted
    read-only."""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="q1e3-repo-")
        evidence = os.path.join(self.repo, "docs", "q1e3")
        self._isolation = [mock.patch.object(drv, name, value) for name, value in (
            ("REPO", self.repo), ("STORE_ROOT", os.path.join(self.repo, ".runtime", "q1e", "stores")),
            ("EVIDENCE_ROOT", evidence), ("INDEX_FILE", os.path.join(evidence, "blocks.json")),
            ("RETAIN_ROOT", os.path.join(self.repo, ".runtime", "q1e", "q1e3", "evidence")),
            ("WINDOW_EVIDENCE", os.path.join(evidence, "window")))]
        for patch in self._isolation:
            patch.start()

    def tearDown(self):
        for patch in reversed(self._isolation):
            patch.stop()
        shutil.rmtree(self.repo, ignore_errors=True)


def repo_tmp(prefix="q1e3-"):
    """A temporary directory inside the (patched, private) repository tree."""
    return tempfile.mkdtemp(prefix=prefix, dir=drv.REPO)


def rel(path):
    return os.path.relpath(path, drv.REPO) if os.path.isabs(path) else path


def index_of(blocks, runs, cases_file=None):
    cases_file = cases_file or {"path": "cases.json", "sha256": "0" * 64}
    return {"runs": {r: {"rundir": rel(d), "proof": "X"} for r, d in runs.items()},
            "blocks": {n: {"run": r, "cases": list(c), "labels": lab, "cases_file": dict(cases_file)}
                       for n, (r, c, lab) in blocks.items()}}


def passing_gates(rundir, datasets=()):
    """A data-gates record whose stop is empty, with a graph-row gate and a reference snapshot."""
    drv.write_json(os.path.join(rundir, "data_gates.json"),
                   {"stop": [], "graph_gate": {"datasets": list(datasets), "values": {}},
                    "snapshot": {"prod": {}, "lab": {}}, "has_id": {}})


CLEAN_GATE = {"before": [], "after": []}


def phase_results(rundir, label=""):
    """Every phase result of a block under one label (P1, P2, P3, derive-lf, the windowed P4, the probe), ok with
    clean data gates, as the phases write them."""
    suffix = "_" + label.lower() if label else ""
    for phase, name in drv.PHASE_RESULT_FILES.items():
        doc = {"ok": True, "problems": []} if phase == "lf" else {"ok": True, "aborted": None, "data_gate": CLEAN_GATE}
        drv.write_json(os.path.join(rundir, phase + suffix, name), doc)
    drv.write_json(os.path.join(rundir, "p4" + suffix, "result.p4.json"),
                   {"ok": True, "aborted": None, "data_gate": CLEAN_GATE, "lab": {"ok": True, "aborted": None},
                    "prod": {"ok": True, "aborted": None}})


def dialog(did, kb, top_n=8, rerank=True, rcc=64):
    return {"id": did, "kb_ids": [kb], "status": "1", "similarity_threshold": 0.2, "vector_similarity_weight": 0.3,
            "top_n": top_n, "top_k": 1024, "rerank_id": drv.RERANK_REF if rerank else None,
            "rerank_candidates_count": rcc, "meta_data_filter": {}}


def questions():
    out = {}
    for ds in ("music", "Psychology", "TCM"):
        out[ds] = [{"question": "%s question %d" % (ds, i), "source": "gold_set" if ds == "music" else "heading_rule"}
                   for i in range(1, 9)]
    return out


def matrix():
    dialogs = {"music": dialog("dm", drv.DATASETS["music"]), "Psychology": dialog("dp", drv.DATASETS["Psychology"],
                                                                                 top_n=20, rerank=False),
               "TCM": dialog("dt", drv.DATASETS["TCM"], top_n=50)}
    subsets = {ds: ["%s-a" % ds, "%s-b" % ds] for ds in dialogs}
    return drv.build_matrix(questions(), dialogs, dialog("ds8", drv.DATASETS["TCM"], top_n=8), subsets)


class TempDirs(Isolated):
    def setUp(self):
        super().setUp()
        self.tmp = repo_tmp()
        self.root = os.path.join(self.tmp, "stores")
        os.makedirs(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def store(self, name, case, entries, **extra):
        path = qc.store_path(self.root, name, case)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as stream:
            json.dump(dict({"store": name, "entries": entries}, **extra), stream)


# ================================================================================================ store names, blocks
class PhaseDirTests(Isolated):
    def test_a_control_log_line_creates_its_directory(self):      # smoke: P4's lab side logged before its dir existed
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "p4_smk", "lab", "control_calls.jsonl")
        drv.log_line(path, {"a": 1})
        with open(path) as stream:
            self.assertEqual(json.loads(stream.read()), {"a": 1})


class StoreNameTests(Isolated):
    def test_no_kind_is_a_prefix_of_another_and_names_parse_back(self):
        for a in drv.STORE_KINDS:
            for b in drv.STORE_KINDS:
                if a != b:
                    self.assertFalse(b.startswith(a), (a, b))
        for kind in drv.STORE_KINDS:
            for label in ("", "F", "FX1", "PSY", "A1"):
                self.assertEqual(drv.parse_store_name(drv.store_name(kind, label, "r1")), (kind, label, "r1"))

    def test_l_labelled_f_never_names_the_f_store(self):                      # R3
        self.assertNotEqual(drv.store_name("L", "F", "r"), drv.store_name("F", "", "r"))
        self.assertNotEqual(drv.store_name("L", "FX1", "r"), drv.store_name("F", "X1", "r"))
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        drv.preflight([], [("L", "F", "r"), ("F", "", "r")], root=root)          # distinct names, both writable
        with self.assertRaises(drv.DriverAbort) as err:                          # with a derived kind "LF" they alias
            drv.preflight([], [("L", "F", "r"), ("LF", "", "r")], root=root, kinds=drv.STORE_KINDS + ("LF",))
        self.assertIn("alias", str(err.exception))
        self.assertEqual(drv.parse_store_name("LF.r", drv.STORE_KINDS + ("LF",)), ("LF", "", "r"))   # longest first

    def test_preflight_refuses_an_existing_write_and_a_missing_read(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.makedirs(os.path.join(root, "PPSY.r"))
        with self.assertRaises(drv.DriverAbort) as err:
            drv.preflight([("M", "PSY", "r")], [("P", "PSY", "r")], root=root)
        self.assertIn("PPSY.r exists", str(err.exception))
        self.assertIn("MPSY.r is missing", str(err.exception))
        os.makedirs(os.path.join(root, "MPSY.r"))
        self.assertEqual(drv.preflight([("M", "PSY", "r")], [("R", "PSY", "r")], root=root),
                         {"reads": ["MPSY.r"], "writes": ["RPSY.r"]})


class BlockIndexTests(Isolated):
    def index(self):
        return index_of({"a": ("r1", ["k1", "k2"], labels("AA")), "b": ("r1", ["k3"], labels("BB")),
                         "c": ("r2", ["k4"], labels("CC"))}, {"r1": "x/r1", "r2": "x/r2"})

    def test_a_retried_p2_reads_p1s_m_under_its_own_entry(self):              # R4
        index = self.index()
        drv.index_relabel(index, "a", "p2", "AB")
        block = drv.block_of(index, "a")
        modes = drv.p2_modes(block)
        self.assertEqual(modes["host"]["embedding"]["read"], "MAA.r1")          # P1's M, not MAB
        self.assertEqual(modes["host"]["rerank"], {"mode": "record-on-miss", "read": "MAA.r1", "write": "RAB.r1"})
        self.assertEqual(modes["ro"]["qdrant"]["write"], "PAB.r1")
        self.assertEqual(drv.block_store(block, "Pstartup"), "PAB.r1")
        self.assertEqual(drv.phase_dir(block, "p2"), os.path.join(drv.REPO, "x/r1/p2_ab"))
        self.assertEqual(drv.phase_dir(block, "p1"), os.path.join(drv.REPO, "x/r1/p1_aa"))

    def test_p4_production_reads_f_and_the_startup_p_under_their_labels(self):
        index = self.index()
        drv.index_relabel(index, "a", "lf", "AF")
        drv.index_relabel(index, "a", "p4-prod", "AP")
        block = drv.block_of(index, "a")
        modes = drv.p4_modes(block)
        self.assertEqual(modes["prod"]["ro"]["qdrant"]["read"], "FAF.r1")
        self.assertEqual(modes["prod"]["ro"]["qdrant"]["write"], "T4PAP.r1")
        self.assertEqual(modes["prod"]["ro"]["qdrant"]["fallback"]["store"], "PAA.r1")
        self.assertEqual(modes["lab"]["proxy"]["qdrant"], {"mode": "replay", "read": "LAA.r1", "write": "T4LAA.r1"})
        self.assertEqual(drv.phase_dir(block, "p4-prod"), os.path.join(drv.REPO, "x/r1/p4_ap/prod"))
        self.assertEqual(drv.phase_dir(block, "p4-lab"), os.path.join(drv.REPO, "x/r1/p4_aa/lab"))

    def test_a_missing_block_or_a_duplicate_case_refuses(self):
        index = self.index()
        with self.assertRaises(drv.DriverAbort):
            drv.authoritative_blocks(index, ["a", "zz"])
        index["blocks"]["b"]["cases"].append("k1")
        with self.assertRaises(drv.DriverAbort) as err:
            drv.authoritative_blocks(index, ["a", "b"])
        self.assertIn("k1", str(err.exception))
        with self.assertRaises(drv.DriverAbort):
            drv.index_add_block(self.index(), "d", "r1", ["k2"], "DD", "x/r1")

    def test_a_block_of_another_run_refuses_the_phase(self):
        tmp = repo_tmp()
        self.addCleanup(shutil.rmtree, tmp, True)
        index = self.index()
        path = os.path.join(tmp, "blocks.json")
        drv.write_json(path, index)
        state = os.path.join(tmp, "state.json")
        log = [{"step": s, "started": "t", "done": "t"} for s in drv.ENTER_STEPS]
        drv.write_json(state, {"run": "r1", "entered": True, "log": log})
        cases = os.path.join(tmp, "cases.json")
        drv.write_json(cases, {"cases": [{"id": k, "rerank": False} for k in ("k1", "k2", "k3", "k4")]})
        for block in index["blocks"].values():
            block["cases_file"] = drv.cases_binding(cases)
        drv.write_json(path, index)
        passing_gates(os.path.join(drv.REPO, "x", "r2"))
        args = type("A", (), {"index": path, "block": "c", "cases": cases, "state": state})()
        with self.assertRaises(drv.DriverAbort) as err:
            drv.open_phase(args, "p1")
        self.assertIn("belongs to run r2", str(err.exception))

    def test_a_phase_refuses_another_cases_file_or_a_failed_data_gate(self):      # fix round 2, findings 2 and 3
        tmp = repo_tmp()
        index = self.index()
        cases = os.path.join(tmp, "cases.json")
        drv.write_json(cases, {"cases": [{"id": k, "rerank": False} for k in ("k1", "k2", "k3", "k4")]})
        other = os.path.join(tmp, "other.json")
        drv.write_json(other, {"cases": [{"id": k, "rerank": True} for k in ("k1", "k2", "k3", "k4")]})
        for block in index["blocks"].values():
            block["cases_file"] = drv.cases_binding(cases)
        path = os.path.join(tmp, "blocks.json")
        drv.write_json(path, index)
        args = type("A", (), {"index": path, "block": "c", "cases": other, "state": "/nonexistent"})()
        with self.assertRaises(drv.DriverAbort) as err:
            drv.open_phase(args, "lf", window=False)
        self.assertIn("was added with", str(err.exception))
        args.cases = cases
        with self.assertRaises(drv.DriverAbort) as err:                               # no data-gates record
            drv.open_phase(args, "lf", window=False)
        self.assertIn("no data-gates record", str(err.exception))
        rundir = os.path.join(drv.REPO, "x", "r2")
        drv.write_json(os.path.join(rundir, "data_gates.json"), {"stop": ["graph rows differ"]})
        with self.assertRaises(drv.DriverAbort) as err:
            drv.open_phase(args, "lf", window=False)
        self.assertIn("stopped the run", str(err.exception))


# ================================================================================================ the matrix
class MatrixTests(Isolated):
    def test_82_cases_in_the_planned_blocks(self):
        cases = matrix()
        self.assertEqual(len(cases), 82)
        counts = {}
        for c in cases:
            counts[c["block"]] = counts.get(c["block"], 0) + 1
        self.assertEqual(counts, {"base": 48, "highlight": 6, "page2": 6, "tcm_page_size_8": 2, "all3": 12,
                                  "document_ids": 8})
        ids = {c["id"] for c in cases}
        for k in ("psy-q8-r1", "mus-q1-hl", "tcm-q2-pg2", "tcm-q1-ps8", "all-musq2-r1", "mus-q1-doc-r0",
                  "tcm-q2-doc-r1"):
            self.assertIn(k, ids)
        self.assertNotIn("mus-q1-doc-r1", ids)

    def test_every_field_names_its_source(self):
        cases = {c["id"]: c for c in matrix()}
        tcm = cases["tcm-q1-r1"]["fields"]
        self.assertEqual(tcm["page_size"]["source"], {"dialog": "dt", "column": "top_n"})
        self.assertEqual(tcm["page_size"]["value"], 50)
        self.assertEqual(tcm["rerank_id"]["source"], {"dialog": "dt", "column": "rerank_id"})
        self.assertEqual(tcm["similarity_threshold"]["source"], {"dialog": "dt", "column": "similarity_threshold"})
        psy = cases["psy-q1-r1"]["fields"]
        self.assertEqual((psy["rerank_id"]["source"], psy["rerank_id"]["value"]), ("override", drv.RERANK_REF))
        self.assertEqual(psy["page_size"]["value"], 20)
        ps8 = cases["tcm-q1-ps8"]["fields"]
        self.assertEqual((ps8["page_size"]["value"], ps8["page_size"]["source"]), (8, "override"))
        self.assertIn("ds8", ps8["page_size"]["note"])
        self.assertEqual(ps8["rerank_id"]["source"], {"dialog": "dt", "column": "rerank_id"})
        all3 = cases["all-tcmq1-r1"]
        self.assertEqual(all3["fields"]["dataset_ids"]["source"], "override")
        self.assertEqual(sorted(all3["lab"]["dataset_ids"]), sorted(drv.DATASETS.values()))
        self.assertEqual(all3["fields"]["page_size"]["source"], {"dialog": "dm", "column": "top_n"})
        self.assertEqual(all3["group"], "all")
        doc = cases["tcm-q2-doc-r1"]
        self.assertEqual(doc["lab"]["document_ids"], ["TCM-a", "TCM-b"])
        self.assertEqual(doc["fields"]["document_ids"]["source"], "override")
        for c in cases.values():
            self.assertEqual(c["lab"], c["prod"])
            self.assertEqual(c["lab"], {k: v["value"] for k, v in c["fields"].items()})
            self.assertEqual(c["rerank"], "rerank_id" in c["lab"])

    def test_rerank_candidates_count_is_raised_to_the_page_window_as_an_override(self):
        cases = {c["id"]: c for c in matrix()}
        tcm = cases["tcm-q1-pg2"]["fields"]["rerank_candidates_count"]
        self.assertEqual((tcm["value"], tcm["source"]), (100, "override"))
        psy = cases["psy-q1-pg2"]["fields"]["rerank_candidates_count"]
        self.assertEqual((psy["value"], psy["source"]), (64, {"dialog": "dp", "column": "rerank_candidates_count"}))

    def test_a_dialog_with_another_rerank_ref_or_metadata_filter_refuses(self):
        bad = dialog("dx", "kb")
        bad["rerank_id"] = "98"
        with self.assertRaises(drv.DriverAbort):
            drv.matrix_case("x-q1-r1", "music", 1, {"question": "a", "source": "gold_set"}, bad, True)
        row = {"id": "d", "kb_ids": '["kb"]', "status": "1", "similarity_threshold": "0.2",
               "vector_similarity_weight": "0.3", "top_n": "8", "top_k": "1024", "rerank_id": "",
               "rerank_candidates_count": "64", "meta_data_filter": '{"method": "disabled", "manual": []}'}
        self.assertIsNone(drv.parse_dialog(row)["rerank_id"])
        with self.assertRaises(drv.DriverAbort):
            drv.parse_dialog(dict(row, meta_data_filter='{"method": "manual", "manual": [1]}'))

    def test_document_subsets_by_chunk_count_with_the_recorded_fallback(self):
        counts = {"a": 10, "b": 50, "c": 30, "d": 50, "e": 1}
        self.assertEqual(drv.doc_subsets(counts, ["a", "b", "c", "d", "e"]), [["b", "d"], ["c", "a"]])
        seen = []

        def check(subset):
            seen.append(subset)
            return subset == ["c", "a"], {"subset": subset}
        subset, attempts = drv.choose_subset(drv.doc_subsets(counts, list(counts)), check)
        self.assertEqual(subset, ["c", "a"])
        self.assertEqual([a["ok"] for a in attempts], [False, True])
        with self.assertRaises(drv.DriverAbort):
            drv.choose_subset([["b", "d"]], lambda s: (False, {}))

    def test_questions_take_gold_first_then_new_headings_and_never_invent(self):
        heads = [{"question": "g1", "doc_id": "d0", "point_id": "p0"}] + \
            [{"question": "h%d" % i, "doc_id": "d%d" % i, "point_id": "p%d" % i} for i in range(1, 8)]
        got = drv.pick_questions(["g1", "g2", "g3"], heads)
        self.assertEqual([q["question"] for q in got], ["g1", "g2", "g3", "h1", "h2", "h3", "h4", "h5"])
        self.assertEqual([q["source"] for q in got][2:4], ["gold_set", "heading_rule"])
        with self.assertRaises(drv.DriverAbort):
            drv.pick_questions(["g1"], heads[:3])

    def test_the_heading_rule_skips_points_without_a_document(self):
        pts = [{"id": "g", "doc_id": None, "page": [0], "top": [0], "content": "# Graph entity name here"},
               {"id": "a", "doc_id": "d1", "page": [1], "top": [0], "content": "## Real heading text"}]
        self.assertEqual([h["question"] for h in drv.heading_questions(pts)], ["Real heading text"])
        self.assertIn('"must_not": [{"key": "available_int", "range": {"lt": 1.0}}]', drv.HEADS_CLIENT)


# ================================================================================================ F (filtered replay)
DOCS_CASE = {"id": "k1", "rerank": False, "lab": {"dataset_ids": ["kb"], "document_ids": ["dA", "dB"]}}
PLAIN_CASE = {"id": "k2", "rerank": False, "lab": {"dataset_ids": ["kb"]}}


def l_entries():
    return [entry(TP, TEXT, response=points(("t1", 0.9)), seq=0),
            entry("/collections/ragflow_t_kb_vision/exists", None, method="GET", response={"result": {"exists": True}},
                  seq=1),
            entry(S25, {"ids": ["n1", "n2", "n3"], "with_payload": True, "with_vector": False},
                  response=neighbours(("n1", "dA"), ("n2", "dX"), ("n3", "dB")), seq=2),
            entry(S17, {"ids": ["p9"], "with_payload": True, "with_vector": ["dense"]},
                  response=neighbours(("p9", "dZ")), seq=3),
            entry(S25, {"ids": ["n4"], "with_payload": True, "with_vector": False}, status=404,
                  response=neighbours(("n4", "dY")), seq=4),
            dict(entry(SCROLL, {"filter": FILTER, "limit": 256}, seq=5),
                 response='{"result":  {"points": [] , "next_page_offset": null},"status":"ok"}')]


class FilteredReplayTests(Isolated):
    def test_s25_answers_keep_only_in_subset_points_and_x_is_the_rest(self):
        out, record = drv.derive_filtered(l_entries(), DOCS_CASE)
        self.assertEqual(record["x"], ["n2"])
        self.assertEqual(record["x_doc_ids"], ["dX"])
        self.assertEqual(record["problems"], [])
        kept = json.loads(out[2]["response"])["result"]
        self.assertEqual([p["id"] for p in kept], ["n1", "n3"])
        self.assertEqual(json.loads(out[2]["response"])["status"], "ok")
        for k in ("key", "seq", "occurrence", "status", "content_type", "request", "method", "path"):
            self.assertEqual(out[2][k], l_entries()[2][k])

    def test_every_other_entry_is_copied_byte_for_byte(self):                 # R11
        src = l_entries()
        out, _ = drv.derive_filtered(src, DOCS_CASE)
        self.assertEqual(len(out), len(src))
        for i in (0, 1, 3, 4, 5):                                              # S17, non-200 S25, scroll, GET, query
            self.assertEqual(json.dumps(out[i], sort_keys=True), json.dumps(src[i], sort_keys=True), i)
        plain, record = drv.derive_filtered(src, PLAIN_CASE)
        self.assertEqual(plain, src)
        self.assertEqual((record["document_ids"], record["x"]), (False, []))

    def test_a_point_without_a_string_doc_id_or_with_a_foreign_kb_fails_the_derivation(self):
        for point in ({"id": "q", "payload": {"kb_id": "kb"}}, {"id": "q", "payload": {"doc_id": 7, "kb_id": "kb"}},
                      {"id": "q", "payload": {"doc_id": "dA", "kb_id": "other"}},
                      {"id": "q", "payload": {"doc_id": "dA"}}):
            with self.subTest(point=point):
                src = l_entries()
                src[2]["response"] = json.dumps({"result": [point], "status": "ok"})
                _, record = drv.derive_filtered(src, DOCS_CASE)
                self.assertTrue(record["problems"])

    def test_f_is_valid_only_for_a_refusal_free_lab_case(self):
        clean = {"cases": {"k1": {"failures": [], "api": {"code": 0}}}}
        self.assertTrue(drv.lab_case_refusal_free(clean, "k1"))
        for p1 in ({"cases": {"k1": {"failures": [{"api": "x"}], "api": {"code": 0}}}},
                   {"cases": {"k1": {"failures": [], "api": {"code": 109}}}}, {"cases": {}}, None):
            self.assertFalse(drv.lab_case_refusal_free(p1, "k1"))


# ================================================================================================ compare: F-Q-16
class CompareBlockTests(TempDirs):
    """compare() over one block with a document_ids case (k1) and a plain case (k2)."""

    def build(self, prod_scroll_ids=("t1", "n2"), lab_leak=False, p4_prod_extra=None, p4_resp_differs=False):
        b = "b"
        rundir = os.path.join(self.tmp, "run")
        lab = l_entries()
        lab_scroll = entry(SCROLL, {"filter": {"must": [{"key": "id", "match": {"any": ["t1"]}}]}, "limit": 256},
                           response={"result": {"points": []}})
        prod_scroll = entry(SCROLL, {"filter": {"must": [{"key": "id", "match": {"any": list(prod_scroll_ids)}}]},
                                     "limit": 256}, response={"result": {"points": []}})
        self.store("L.r", "k1", lab[:3] + [lab_scroll])
        self.store("P.r", "k1", lab[:2] + [entry(S25, json.loads(lab[2]["request"]),
                                                 response=json.loads(lab[2]["response"])), prod_scroll])
        f_entries, _ = drv.derive_filtered(lab[:3] + [lab_scroll], DOCS_CASE)
        self.store("F.r", "k1", f_entries, derived_from="L.r")
        self.store("T4L.r", "k1", lab[:3] + [lab_scroll])
        self.store("T4P.r", "k1", lab[:3] + [lab_scroll] + (p4_prod_extra or []))
        for k in ("k2",):
            self.store("L.r", k, [lab[0]])
            self.store("P.r", k, [lab[0]])
            self.store("T4L.r", k, [lab[0]])
            self.store("T4P.r", k, [lab[0]])
        chunk = {"id": "c1", "document_id": "dX" if lab_leak else "dA", "similarity": 0.5, "vector_similarity": 0.4,
                 "term_similarity": 0.6}
        resp = {"http": 200, "body": {"code": 0, "data": {"chunks": [chunk], "total": 1,
                                                          "doc_aggs": [{"doc_id": chunk["document_id"], "count": 1}]}}}
        for k in ("k1", "k2"):
            drv.write_json(os.path.join(rundir, "p1", k, "response.json"), resp)
            drv.write_json(os.path.join(rundir, "p4", "lab", k, "response.json"), resp)
            other = copy.deepcopy(resp)
            if p4_resp_differs and k == "k1":
                other["body"]["data"]["total"] = 2
            drv.write_json(os.path.join(rundir, "p4", "prod", k, "response.json"), other)
            for side, server in drv.P4_REPLAY_ENDS:
                drv.write_json(os.path.join(rundir, "p4", side, k, "end.%s.json" % server), {"summary": {}})
        self.index = index_of({b: ("r", ["k1", "k2"], labels())}, {"r": rundir})
        self.cases = [DOCS_CASE, PLAIN_CASE]
        return drv.compare(self.index, self.cases, root=self.root)

    def test_a_dropped_out_of_subset_neighbour_with_a_full_p4_pass_is_asserted(self):
        doc = self.build()
        row = doc["fq16"][0]
        self.assertEqual((row["outcome"], row["x"]), ("asserted_deviation", ["n2"]))
        self.assertTrue(row["lf_gate"]["passed"])
        a = next(r for r in doc["gates"]["a_qdrant"] if r["case"] == "k1")
        self.assertEqual(a["outcome"], "passed")                     # the post-S25 scroll difference is not gated
        drift = doc["fq16_drift"]["k1"]
        self.assertEqual(len(drift), 1)
        self.assertEqual(drift[0]["x"], ["n2"])
        self.assertEqual(drift[0]["differing_values"]["prod"], ["n2"])
        self.assertEqual(doc["summary"]["fq16_drift"], {"cases": 1, "rows": 1})
        dev = {r["row"]: r for r in doc["deviations"]}["F-Q-16 (S25 answers under document_ids)"]
        self.assertEqual(dev["outcome"], "asserted_deviation")

    def test_each_case_is_read_from_its_own_blocks_stores(self):
        self.build()
        rundir = os.path.join(drv.REPO, self.index["runs"]["r"]["rundir"])
        lab = l_entries()
        for name in ("LCC.r", "PCC.r", "T4LCC.r", "T4PCC.r"):
            self.store(name, "k3", [lab[0]])
        resp = drv.read_json(os.path.join(rundir, "p1", "k2", "response.json"))
        for rel in ("p1_cc/k3", "p4_cc/lab/k3", "p4_cc/prod/k3"):
            drv.write_json(os.path.join(rundir, rel, "response.json"), resp)
        for side, server in drv.P4_REPLAY_ENDS:
            drv.write_json(os.path.join(rundir, "p4_cc", side, "k3", "end.%s.json" % server), {"summary": {}})
        self.index["blocks"]["c"] = {"run": "r", "cases": ["k3"], "labels": labels("CC")}
        doc = drv.compare(self.index, self.cases + [dict(PLAIN_CASE, id="k3")], root=self.root)
        rows = {r["case"]: r for r in doc["gates"]["a_qdrant"]}
        self.assertEqual((rows["k3"]["outcome"], rows["k3"]["block"]), ("passed", "c"))
        self.assertEqual({r["case"]: r["outcome"] for r in doc["gates"]["d"]}["k3"], "passed")

    def test_an_f_store_derived_from_another_l_fails_gate_d(self):                   # v2.3 finding 10
        self.build()
        doc = drv.load_store(self.root, "F.r", "k1")
        os.remove(qc.store_path(self.root, "F.r", "k1"))
        self.store("F.r", "k1", doc["entries"], derived_from="LOLD.r")
        row = [r for r in drv.compare(self.index, self.cases, root=self.root)["gates"]["d"] if r["case"] == "k1"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertEqual(row["diffs"][0]["field"], "F.derived_from")

    def test_fq16_drift_is_never_a_gate_outcome(self):
        doc = self.build()
        for name, rows in doc["gates"].items():
            self.assertFalse(any("x" in r and "differing_values" in r for r in rows), name)
        self.assertEqual(doc["summary"]["a_qdrant"]["passed"], 2)
        self.assertEqual(doc["summary"]["a_qdrant"]["exercised"], 2)

    def test_an_out_of_subset_document_in_the_lab_response_fails_the_row(self):
        row = self.build(lab_leak=True)["fq16"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertEqual(row["lab_out_of_subset"], ["dX"])

    def test_a_p4_f_gate_failure_fails_the_row(self):
        row = self.build(p4_resp_differs=True)["fq16"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertIn("d", row["lf_gate"]["failed"])
        extra = [entry(SCROLL, {"limit": 1}, response={"result": {"points": []}})]
        self.tearDown()
        self.setUp()
        row = self.build(p4_prod_extra=extra)["fq16"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertIn("a_qdrant_p4", row["lf_gate"]["failed"])

    def test_an_empty_x_is_unexercised(self):
        self.build()
        lab = drv.store_entries(self.root, "L.r", "k1")
        lab[2] = dict(lab[2], response=json.dumps(neighbours(("n1", "dA"))))
        os.remove(qc.store_path(self.root, "L.r", "k1"))
        self.store("L.r", "k1", lab)
        row = drv.compare(self.index, self.cases, root=self.root)["fq16"][0]
        self.assertEqual((row["outcome"], row["x"]), ("unexercised", []))

    def test_a_downstream_body_needs_a_p4_pass(self):                          # major 12
        self.build()
        rows = iter([{"outcome": "downstream"}, {"outcome": "failed"}, {"outcome": "passed"}, {"outcome": "passed"}])
        with mock.patch.object(drv, "gate_a_qdrant", side_effect=lambda lab, prod: dict(next(rows))):
            doc = drv.compare(self.index, self.cases, root=self.root)       # per case: the P2 row, then the P4 row
        row = next(r for r in doc["gates"]["a_qdrant"] if r["case"] == "k1")
        self.assertEqual(row["outcome"], "failed")
        self.assertIn("P4 a_qdrant_p4", row["reason"])
        rows = iter([{"outcome": "downstream"}, {"outcome": "passed"}, {"outcome": "passed"}, {"outcome": "passed"}])
        with mock.patch.object(drv, "gate_a_qdrant", side_effect=lambda lab, prod: dict(next(rows))):
            doc = drv.compare(self.index, self.cases, root=self.root)
        self.assertEqual(next(r for r in doc["gates"]["a_qdrant"] if r["case"] == "k1")["outcome"], "downstream")

    def test_v3_count_flags_are_labelled_from_the_evidence(self):
        legacy = "GET /collections/%s_vision/exists" % drv.TEXT_COLLECTION
        flags = [{"flag": "count", "call": legacy, "p1": 1, "p2": 0},
                 {"flag": "count", "call": "POST " + SCROLL, "p1": 1, "p2": 1},
                 {"flag": "count", "call": "POST /other", "p1": 1, "p2": 0}, {"flag": "slow", "call": "x"}]
        out = drv.v3_explained(DOCS_CASE, flags, ["n2"], {"differing_pairs": [{"path": SCROLL}]}, [])
        self.assertEqual([f["label"] for f in out], ["fq16_consequence", "body_difference", "unexplained",
                                                     "unexplained"])
        self.assertEqual(drv.v3_explained(DOCS_CASE, flags[:1], [], None, [])[0]["label"], "unexplained")


# ================================================================================================ deviation rows
class DeviationRowTests(Isolated):
    def merged(self):
        return {"deviations_index": [{"holds": True}], "gates": {"a_qdrant": [{"outcome": "passed",
                                                                               "per_route": {"query": True}}]},
                "fq16": [], "v3_labelled": {"k1": []}}

    def rows(self, cases=(), merged=None, usage=None, lab=None, pre=None, env=None, step0=None):
        return {r["row"].split(" (")[0]: r for r in drv.deviation_rows(list(cases), merged or self.merged(), usage,
                                                                         lab, pre, env, step0)}

    def test_every_row_is_computed_and_none_is_a_literal(self):
        rows = self.rows()
        self.assertEqual({r["outcome"] for r in rows.values()} - {"passed", "failed", "unexercised", "vacuous",
                                                                  "asserted_deviation"}, set())
        self.assertEqual(rows["legacy rerank_id refusal"]["outcome"], "unexercised")
        self.assertEqual(rows["usage writes"]["outcome"], "vacuous")
        self.assertEqual(rows["F-Q-16"]["outcome"], "unexercised")
        self.assertEqual(rows["reranker needs_key"]["outcome"], "unexercised")

    def test_a_legacy_ref_in_the_cases_fails_its_row_and_usage_is_zero_on_the_instance_path(self):
        rows = self.rows(cases=[{"id": "k", "lab": {"rerank_id": "98"}, "prod": {}}],
                         usage={"calls": 2, "sites": ["llm_service.py:313"]}, lab={"equal": True})
        self.assertEqual(rows["legacy rerank_id refusal"]["outcome"], "failed")
        self.assertEqual(rows["usage writes"]["outcome"], "failed")
        rows = self.rows(usage={"calls": 0, "sites": []}, lab={"equal": True},
                         pre={"deviation_needs_key": {"lab": False, "production": True}})
        self.assertEqual(rows["usage writes"]["outcome"], "passed")
        self.assertEqual(rows["reranker needs_key"]["outcome"], "asserted_deviation")

    def test_an_unexplained_v3_flag_fails_and_f_q_4_reads_the_models(self):
        merged = self.merged()
        merged["v3_labelled"] = {"k1": [{"flag": "count", "label": "unexplained"}]}
        self.assertEqual(self.rows(merged=merged)["Qdrant client timeout 10 s"]["outcome"], "failed")
        merged["v3_labelled"] = {"k1": [{"flag": "count", "label": "fq16_consequence"}]}
        self.assertEqual(self.rows(merged=merged)["Qdrant client timeout 10 s"]["outcome"], "asserted_deviation")
        one = {"structures": {"per_dataset": {"a": {"prod": {"vision_retrieval_id": "m"}},
                                              "b": {"prod": {"vision_retrieval_id": "m"}}}}}
        row = self.rows(step0=one, cases=[{"id": "x", "lab": {"dataset_ids": ["a", "b"]}, "prod": {}}])["F-Q-4"]
        self.assertEqual(row["outcome"], "unexercised")
        self.assertIn("one vision model", row["reason"])


# ================================================================================================ universe clause
def matches(point, f):
    """A small evaluator of the Qdrant filter subset the gates use (must, must_not, match value/any, is_empty,
    range lt, has_id)."""
    def cond(c):
        if "has_id" in c:
            return point["id"] in c["has_id"]
        if "is_empty" in c:
            v = point["payload"].get(c["is_empty"]["key"])
            return v is None or v == [] or v == ""
        v = point["payload"].get(c["key"])
        if "match" in c:
            m = c["match"]
            if "value" in m:
                return v == m["value"]
            if "any" in m:
                return v in m["any"]
            if "except" in m:
                return v is not None and v not in m["except"]
        if "range" in c:
            return isinstance(v, (int, float)) and v < c["range"]["lt"]
        raise AssertionError(c)
    return all(cond(c) for c in f.get("must", [])) and not any(cond(c) for c in f.get("must_not", []))


class UniverseTests(Isolated):
    PTS = [{"id": 1, "payload": {"kb_id": "kb", "doc_id": "d1", "available_int": 1}},
           {"id": 2, "payload": {"kb_id": "kb", "available_int": 1}},                 # no doc_id: reachable
           {"id": 3, "payload": {"kb_id": "kb", "doc_id": "", "available_int": 1}},
           {"id": 4, "payload": {"kb_id": "kb", "doc_id": "dz", "available_int": 1}},  # foreign
           {"id": 5, "payload": {"kb_id": "kb", "available_int": 0}},                  # a graph row: unreachable
           {"id": 6, "payload": {"kb_id": "other", "doc_id": "dz", "available_int": 1}}]

    def test_the_out_of_universe_filter_keeps_doc_id_less_empty_and_foreign_points(self):
        literal = gates.universe_filter("kb", ["d1"], False, False)
        reach = gates.universe_filter("kb", ["d1"], False, True)
        self.assertEqual([p["id"] for p in self.PTS if matches(p, literal)], [2, 3, 4, 5])
        self.assertEqual([p["id"] for p in self.PTS if matches(p, reach)], [2, 3, 4])
        vision = gates.universe_filter("kb", ["d1"], True, True)
        self.assertNotIn("must", vision)
        self.assertEqual([p["id"] for p in self.PTS if matches(p, vision)], [2, 3, 4, 6])

    def test_the_clause_is_appended_to_every_filter_bearing_node_and_never_replaces(self):    # R8
        body = {"prefetch": [{"filter": {"must": [1], "must_not": [{"key": "nav"}]}, "using": "vision_dense",
                              "prefetch": {"filter": {"must": [2]}, "using": "vision_global"}},
                             {"using": "x"}], "query": [0.1]}
        out, nodes = drv.add_has_id(body, ["7", "8"])
        self.assertEqual(out["prefetch"][0]["filter"]["must_not"], [{"key": "nav"}, {"has_id": ["7", "8"]}])
        self.assertEqual(out["prefetch"][0]["prefetch"]["filter"]["must_not"], [{"has_id": ["7", "8"]}])
        self.assertNotIn("filter", out["prefetch"][1])
        self.assertNotIn("filter", out)
        self.assertEqual(nodes, ["prefetch[0].filter", "prefetch[0].prefetch.filter"])
        self.assertEqual(body["prefetch"][0]["filter"]["must_not"], [{"key": "nav"}])     # the input is untouched
        self.assertEqual(drv.add_has_id({"query": [1]}, ["7"]), ({"query": [1]}, []))      # bare body: unclaused
        self.assertEqual(drv.add_has_id(body, []), (body, []))

    def test_stages_carry_the_clause_before_they_are_keyed(self):
        lab = [entry(VP, VISION_SPARSE, response=points(("v1", 2.0)))]
        plain = drv.case_stages(lab, {})
        clause = drv.case_stages(lab, {"ragflow_t_kb_vision": ["9"]})
        self.assertNotEqual(drv.stage_request_key(plain[0]), drv.stage_request_key(clause[0]))
        self.assertEqual(clause[0]["body"]["filter"]["must_not"][-1], {"has_id": ["9"]})
        self.assertEqual(drv.case_stages(lab, {"other": ["9"]})[0]["body"], plain[0]["body"])

    def test_compare_rebuilds_the_stages_with_the_p3_clause(self):
        tmp = repo_tmp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root, rundir = os.path.join(tmp, "s"), os.path.join(tmp, "run")
        lab = [entry(VP, VISION_SPARSE, response=points(("v1", 2.0)))]
        has_id = {"ragflow_t_kb_vision": ["9"]}
        stage = drv.case_stages(lab, has_id)[0]
        for name, entries in (("L.r", lab), ("XL.r", [entry(VP, stage["body"], response=points(("v1", 2.0)))]),
                              ("XP.r", [entry(VP, stage["body"], response=points(("v1", 2.0)))])):
            path = qc.store_path(root, name, "k1")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as stream:
                json.dump({"entries": entries}, stream)
        record = os.path.join(rundir, "data_gates.json")
        drv.write_json(record, {"has_id": has_id})
        drv.write_json(os.path.join(rundir, "p3", "result.p3.json"),
                       {"universe": {"record": os.path.relpath(record, drv.REPO)}})
        doc = drv.compare(index_of({"b": ("r", ["k1"], labels())}, {"r": rundir}), [PLAIN_CASE | {"id": "k1"}],
                          root=root)
        self.assertEqual([r["outcome"] for r in doc["gates"]["c"]], ["passed"])


# ================================================================================================ data gates
gates_manifest = gates.manifest       # the unpatched loader (the amendment pins patch gates.manifest)


def manifest_doc():
    return {"selection": {"datasets": [{"id": "kb", "name": "TCM", "doc_ids": ["d1", "d2"], "visual_graph": True}]},
            "snapshot_after": {"documents": {"d1": {"run": "3", "progress": "1", "chunk_num": "5", "update_time": "9"},
                                             "d2": {"run": "3", "progress": "1", "chunk_num": "2", "update_time": "8"}},
                               "datasets": {"kb": {"id": "h1", "name": "h2", "graphrag_task_id": "NULL"}},
                               "active_tasks": 0,
                               "dataset_tasks": {"t1": {"progress": "-1", "update_time": "5"}},
                               "visual_graph_sources": {"visual_graph/kb": gates.source_digest([("p1", ["d1"])])}}}


PB3_SID = "00000000-0000-5000-8000-000000000001"


def pb3_selection_bytes(kb="kb", sid=PB3_SID):
    """A one-row PB-3 selection file (fq21_remedy_b_plan.md Q6 schema)."""
    rows = [{"kb_id": kb, "doc_id": "d1", "id": "c1", "storage_id": sid, "evidence_sha256": "0" * 64}]
    return json.dumps({"collection": drv.TEXT_COLLECTION, "generated_at": "2026-10-17T00:00:00Z",
                       "predicate_source": {"path": "/w/string_utils.py", "sha256": "a" * 64}, "rows": rows,
                       "sha256": pb.selection_sha256(rows, "a" * 64)}).encode()


def pb3_inject(name="TCM", sid=PB3_SID):
    """data_gates' `pb3` injection agreeing with pb3_selection_bytes, and the snapshot counts that agree with it."""
    side = {"rows": {sid: {"kb_id": "kb", "doc_id": "d1", "id": "c1", "evidence_sha256": "0" * 64}},
            "bad_questions": [], "whitespace": 0, "blank_questions": 0}
    inject = {"selection": pb.pb3_selection_parse(pb3_selection_bytes()), "scan": {name: {"prod": side, "lab": side}},
              "n3": {"prod": [], "lab": []}, "predicate": {"digest": pb.PB3_PREDICATE_DIGEST, "equal": True}}
    counts = {"prod": {name: {"points": 7, "sel_dense": 1}},
              "lab": {name: {"points": 7, "without_dense": 1, "sel_dense": 0, "sel_sparse": 0, "sel_text_lexical": 0}}}
    return inject, counts


def fake_select(m, changes=None):
    changes = changes or {}

    def select(sql):
        if "FROM document" in sql:
            return [dict(v, id=k, token_num=changes.get("token_num", "10"))
                    for k, v in m["snapshot_after"]["documents"].items()]
        if "information_schema" in sql:
            return [{"COLUMN_NAME": c} for c in ("id", "name", "doc_num", "chunk_num", "token_num",
                                                  "graphrag_task_id")]
        if "SHA2" in sql:
            return [dict(m["snapshot_after"]["datasets"]["kb"])]
        if "SELECT doc_num" in sql:
            return [{"doc_num": "2", "chunk_num": "7", "token_num": "20", "graphrag_task_id": "t1"}]
        if "COUNT(*) AS n FROM task" in sql:
            return [{"n": changes.get("active", "0")}]
        if "FROM task WHERE id IN" in sql:
            return [{"id": "t1", "progress": "-1", "update_time": "5"}]
        raise AssertionError(sql)
    return select


class DataGateTests(Isolated):
    def test_production_matches_the_manifest_and_a_change_is_named(self):
        m = manifest_doc()
        snap = gates.prod_snapshot(m, select=fake_select(m), scroll=lambda kb, ids: [("p1", ["d1"])], now_ms=10 ** 13)
        self.assertEqual(gates.against_manifest(snap, m), [])
        moved = gates.prod_snapshot(m, select=fake_select(m, {"active": "1"}), scroll=lambda kb, ids: [("p1", ["d2"])],
                                    now_ms=10 ** 13)
        problems = gates.against_manifest(moved, m)
        self.assertTrue(any("in flight" in p for p in problems))
        self.assertTrue(any("visual-graph source" in p for p in problems))
        m3 = copy.deepcopy(m)
        m3["snapshot_after"]["documents"]["d1"]["chunk_num"] = "6"
        self.assertTrue(any(p.startswith("document d1") for p in gates.against_manifest(snap, m3)))
        m2 = copy.deepcopy(m)
        m2["snapshot_after"]["datasets"]["kb"]["name"] = "other"
        self.assertTrue(any("columns ['name']" in p for p in gates.against_manifest(snap, m2)))

    def test_before_and_after_each_phase_compares_both_sides(self):
        side = {"documents": {"d1": {"token_num": "10"}}, "counters": {"kb": {"doc_num": "2"}}, "universe": {"x": 0},
                "active_tasks": 0}
        before = {"prod": copy.deepcopy(side), "lab": copy.deepcopy(side)}
        self.assertEqual(gates.before_after(before, copy.deepcopy(before)), [])
        for side_name, path, value in (("prod", ("documents", "d1", "token_num"), "11"),
                                       ("lab", ("counters", "kb", "doc_num"), "3"), ("lab", ("universe", "x"), 1)):
            after = copy.deepcopy(before)
            node = after[side_name]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path):
                self.assertTrue(gates.before_after(before, after))
        busy = copy.deepcopy(before)
        busy["lab"]["active_tasks"] = 1
        self.assertTrue(gates.before_after(before, busy))

    def test_a_phase_snapshot_difference_stops_and_an_existing_snapshot_is_never_overwritten(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        m = manifest_doc()
        good = {"prod": gates.prod_snapshot(m, select=fake_select(m), scroll=lambda kb, ids: [("p1", ["d1"])],
                                            now_ms=10 ** 13),
                "lab": {"documents": {}, "counters": {}, "universe": {}, "active_tasks": 0}}
        no_ref = gates.phase_snapshot(tmp + "/r", "before", None, take=lambda m: copy.deepcopy(good), m=m)
        self.assertTrue(any("no reference" in p for p in no_ref["problems"]))
        before = gates.phase_snapshot(tmp, "before", None, take=lambda m: copy.deepcopy(good), m=m,
                                      references=[{"source": "ref", "doc": copy.deepcopy(good)}])
        self.assertEqual(before["problems"], [])
        drifted = copy.deepcopy(good)
        drifted["lab"]["counters"] = {"kb": {"doc_num": "3"}}                           # a change between phases
        self.assertTrue(gates.phase_snapshot(tmp + "/s", "before", None, take=lambda m: copy.deepcopy(good), m=m,
                                             references=[{"source": "ref", "doc": drifted}])["problems"])

        def boom(m):
            import subprocess
            raise subprocess.TimeoutExpired("docker", 1)
        failed = gates.phase_snapshot(tmp + "/t", "after", before, take=boom, m=m)
        self.assertTrue(failed["problems"][0].startswith("snapshot failed: TimeoutExpired"))
        changed = copy.deepcopy(good)
        changed["prod"]["documents"]["d1"]["token_num"] = "99"
        after = gates.phase_snapshot(tmp, "after", before, take=lambda m: changed, m=m)
        self.assertTrue(after["problems"])
        with self.assertRaises(drv.DriverAbort):
            gates.phase_snapshot(tmp, "after", before, take=lambda m: changed, m=m)
        result = drv.snapshotted(tmp + "/x", lambda: {"ok": True, "cases": {}, "run_failures": [], "aborted": None},
                                 snapshot=lambda out, tag, b, r: {"problems": ["moved"] if tag == "after" else []})
        self.assertFalse(result["ok"])
        self.assertEqual(result["data_gate"]["after"], ["moved"])
        ran = []
        result = drv.snapshotted(tmp + "/y", lambda: ran.append(1) or {"ok": True},
                                 snapshot=lambda out, tag, b, r: {"problems": ["before moved"]})
        self.assertEqual((result["ok"], ran), (False, []))
        tags = []

        def raises():
            raise drv.DriverAbort("harness did not start")
        result = drv.snapshotted(tmp + "/z", raises,
                                 snapshot=lambda out, tag, b, r: tags.append(tag) or {"problems": []})
        self.assertEqual(tags, ["before", "after"])                                    # v2.3 finding 5
        self.assertIn("harness did not start", result["aborted"])
        self.assertEqual((result["ok"], ran), (False, []))

    def gates_args(self, files_equal=True, lab=None, graph=None, sources=None):
        m = manifest_doc()
        prod_snap = gates.prod_snapshot(m, select=fake_select(m), scroll=lambda kb, ids: [("p1", ["d1"])],
                                        now_ms=10 ** 13, graph={"kb": {"prod": [5, "g"]}})
        inject, counts = pb3_inject()
        prod_snap["pb3"] = counts["prod"]
        lab = lab or {"documents": {"d1": {"kb_id": "kb", "chunk_num": "5", "progress": "1", "token_num": "7"},
                                    "d2": {"kb_id": "kb", "chunk_num": "2", "progress": "1", "token_num": "3"}},
                      "counters": {"kb": {"doc_num": "2", "chunk_num": "7", "token_num": "10"}},
                      "universe": {}, "active_tasks": 0, "graph": {"kb": graph or [5, "g"]}, "pb3": counts["lab"]}
        files = {"equal": files_equal, "splade": {"differ": []}, "rag_res": {"differ_or_missing": []}}
        return dict(m=m, sha="s", counts={}, ids={}, files=files, g0_record={"visual_graph_datasets": []},
                    take=lambda m: {"prod": prod_snap, "lab": lab}, pb3=inject,
                    lab_sources=sources if sources is not None else m["snapshot_after"]["visual_graph_sources"])

    def test_unequal_model_files_or_lab_counters_stop_the_run(self):
        self.assertEqual(gates.data_gates("/x", **self.gates_args())["stop"], [])
        self.assertTrue(gates.data_gates("/x", **self.gates_args(files_equal=False))["stop"])
        bad = self.gates_args()["take"](None)["lab"]
        bad = copy.deepcopy(bad)
        bad["counters"]["kb"]["token_num"] = "8"
        self.assertTrue(gates.data_gates("/x", **self.gates_args(lab=bad))["stop"])

    def test_the_graph_row_gate_and_the_manifest_anchor_stop_the_run(self):           # v2.3 ruling 1
        doc = gates.data_gates("/x", **self.gates_args())
        self.assertEqual(doc["graph_gate"]["datasets"], ["kb"])
        self.assertEqual(doc["graph_gate"]["values"], {"kb": {"prod": [5, "g"], "lab": [5, "g"]}})
        self.assertTrue(any("graph rows of kb differ" in p for p in
                            gates.data_gates("/x", **self.gates_args(graph=[5, "h"]))["stop"]))
        self.assertTrue(any("visual_graph_sources" in p for p in
                            gates.data_gates("/x", **self.gates_args(sources={"visual_graph/kb": "x"}))["stop"]))
        self.assertIn("S24 reads graph rows", doc["universe_rule"])

    def test_the_lab_selection_and_snapshot_after_are_checked(self):                  # v2.3 finding 4
        good = self.gates_args()["take"](None)["lab"]
        m = manifest_doc()
        self.assertEqual(gates.lab_selection_problems(good, m), [])
        missing = copy.deepcopy(good)
        del missing["documents"]["d2"]
        self.assertTrue(gates.lab_selection_problems(missing, m))
        empty = {"documents": {}, "counters": {}}
        self.assertTrue(gates.lab_selection_problems(empty, m))
        foreign = copy.deepcopy(good)
        foreign["documents"]["d2"]["kb_id"] = "other"
        self.assertTrue(gates.lab_selection_problems(foreign, m))
        moved = copy.deepcopy(good)
        moved["documents"]["d1"]["chunk_num"] = "6"
        self.assertTrue(any("chunk_num/progress" in p for p in gates.lab_selection_problems(moved, m)))

    def test_graph_digest_covers_every_gated_field(self):
        base = [("a", {"from_entity_kwd": "fig:d:1:x", "to_entity_kwd": "fig:e:2:y", "important_kwd": ["visually_similar"],
                       "weight_int": 3, "source_id": ["d"]})]
        n, digest = gates.graph_digest(base)
        self.assertEqual(n, 1)
        for field, value in (("from_entity_kwd", "fig:d:1:z"), ("to_entity_kwd", "fig:e:2:z"), ("weight_int", 4),
                             ("important_kwd", ["adjacent"]), ("source_id", ["e"])):
            changed = [("a", dict(base[0][1], **{field: value}))]
            self.assertNotEqual(gates.graph_digest(changed)[1], digest, field)
        self.assertEqual(gates.graph_digest(list(reversed(base + [("b", {})])))[1],
                         gates.graph_digest(base + [("b", {})])[1])
        f = gates.graph_filter("kb")
        self.assertEqual(len(f["must"]), 4)
        self.assertNotIn("must_not", f)                                                # no available_int clause

    def test_g0_records_each_sides_first_vision_config(self):
        def select(sql):
            if sql.startswith("DESCRIBE"):
                return [{"type": "range", "key": "PRIMARY", "Extra": "Using where"}]
            if sql.startswith("SELECT * "):
                return [{"id": "a"}, {"id": "t"}, {"id": "m"}]
            return [{"id": "a", "enable_vision_rag": "true", "visual_graph_enabled": "false",
                     "visual_graph_neighbor_k": "NULL"},
                    {"id": "t", "enable_vision_rag": "true", "visual_graph_enabled": "true",
                     "visual_graph_neighbor_k": "2"},
                    {"id": "m", "enable_vision_rag": "true", "visual_graph_enabled": "false",
                     "visual_graph_neighbor_k": "NULL"}]
        rec = gates.g0(["t", "a", "m"], select=select, sql=lambda q: select("x"))     # the lab sorts by id
        self.assertEqual((rec["sides"]["prod"]["dataset"], rec["sides"]["lab"]["dataset"]), ("a", "a"))
        self.assertFalse(rec["tcm_config_selectable"])
        self.assertEqual(rec["visual_graph_datasets"], [])

        def tcm_first(sql):
            if sql.startswith("SELECT * "):
                return [{"id": "t"}, {"id": "a"}, {"id": "m"}]
            return select(sql)
        rec = gates.g0(["a", "m", "t"], select=tcm_first, sql=lambda q: select("x"))
        self.assertTrue(rec["tcm_config_selectable"])
        self.assertEqual(rec["visual_graph_datasets"], ["a", "m", "t"])                # music joins the gate
        self.assertEqual(gates.gated_datasets(manifest_doc(), rec), ["a", "kb", "m", "t"])

    def test_model_files_compare_every_file_and_ignore_only_the_model_card(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        snap = os.path.join(tmp, "hub", gates.SPLADE, "snapshots", "c1")
        os.makedirs(snap)
        os.makedirs(os.path.join(tmp, "hub", gates.SPLADE, "refs"))
        with open(os.path.join(tmp, "hub", gates.SPLADE, "refs", "main"), "w") as stream:
            stream.write("c1\n")
        res = os.path.join(tmp, "res", "deepdoc")
        os.makedirs(res)
        for path, data in ((os.path.join(snap, "model.bin"), b"m"), (os.path.join(res, "README.md"), b"r"),
                           (os.path.join(tmp, "res", "synonym.json"), b"s")):
            with open(path, "wb") as stream:
                stream.write(data)
        import hashlib
        sha = {k: hashlib.sha256(v).hexdigest() for k, v in (("m", b"m"), ("s", b"s"))}

        def exec_(argv, timeout, stdin):
            if argv[0] == "cat":
                return 0, "c1\n"
            names = stdin.decode().splitlines()
            out = []
            for n in names:
                digest = {"model.bin": sha["m"], "synonym.json": answers.get(n, sha["s"])}.get(n)
                out.append("%s  %s" % (digest, n) if digest else "MISSING  %s" % n)
            return 0, "\n".join(out) + "\n"
        answers = {}
        got = gates.model_files(exec_, lab_hub=os.path.join(tmp, "hub"), lab_res=os.path.join(tmp, "res"))
        self.assertTrue(got["equal"], got)
        self.assertEqual(got["rag_res"]["differ_or_missing"], ["deepdoc/README.md"])
        answers["synonym.json"] = "0" * 64
        self.assertFalse(gates.model_files(exec_, lab_hub=os.path.join(tmp, "hub"),
                                           lab_res=os.path.join(tmp, "res"))["equal"])

    def test_the_source_digest_port_is_pinned(self):
        # the port reproduced the manifest's TCM digest over 314,126 production points (step0.json resnapshot)
        self.assertEqual(gates.source_digest([("b", ["d2"]), ("a", ["d1", "d<&>"]), ("c", None)]),
                         "1d210b103c19ff9678a67a17da9c85c70c9a4a56b62a67da01955d9e15ff92a8")
        with self.assertRaises(gates.GateFailure):
            gates.source_digest([("a", []), ("a", [])])

    # ---------------------------------------------------------------------------- manifest amendments (design §4)
    def amend(self, documents=None, sha="s", raw=None, amendments=None, **fields):
        """An amendment file in the private tree: one amendment over `documents` (default d1's update_time 9 -> 19)
        naming manifest `sha`; `fields` override the amendment's keys, `amendments` the list, `raw` the bytes."""
        path = os.path.join(repo_tmp("q1e3-amend-"), "manifest_amendments.json")
        one = dict({"id": "A-1", "date": "2026-10-18", "ruling": "operator", "reason": "re-stamp",
                    "documents": documents if documents is not None else {"d1": {"update_time": {"from": "9",
                                                                                                   "to": "19"}}}},
                   **fields)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write(raw if raw is not None else json.dumps({"manifest": {"path": "/m", "sha256": sha},
                                                                  "amendments": amendments or [one]}))
        return path

    def manifest_file(self):
        path = os.path.join(repo_tmp("q1e3-manifest-"), "manifest.json")
        drv.write_json(path, manifest_doc())
        return path, drv.file_sha256(path)

    def prod_at(self, m, **doc):
        snap = gates.prod_snapshot(m, select=fake_select(m), scroll=lambda kb, ids: [("p1", ["d1"])], now_ms=10 ** 13)
        snap["documents"]["d1"].update(doc)
        return snap

    def test_amendment_a1_no_file_leaves_the_manifest(self):
        path, sha = self.manifest_file()
        got_sha, m = gates.manifest(path, amendments=os.path.join(self.repo, "absent.json"))
        self.assertEqual((got_sha, m["amendments"]), (sha, None))
        self.assertEqual(m["snapshot_after"], manifest_doc()["snapshot_after"])

    def test_amendment_a2_a_valid_file_replaces_update_time(self):
        path, sha = self.manifest_file()
        apath = self.amend(sha=sha)
        got_sha, m = gates.manifest(path, amendments=apath)
        self.assertEqual(got_sha, sha)                                          # the raw manifest's sha
        self.assertEqual(m["snapshot_after"]["documents"]["d1"]["update_time"], "19")
        self.assertEqual(m["snapshot_after"]["documents"]["d2"], manifest_doc()["snapshot_after"]["documents"]["d2"])
        self.assertEqual(m["amendments"], {"path": rel(apath), "sha256": drv.file_sha256(apath), "ids": ["A-1"],
                                           "documents": ["d1"]})
        self.assertEqual(m["amendments"], gates.amendment_record(apath))
        self.assertEqual(gates.against_manifest(self.prod_at(manifest_doc(), update_time="19"), m), [])

    def assert_refused(self, path, m=None, sha="s"):
        m = m or manifest_doc()
        before = copy.deepcopy(m)
        with self.assertRaises(drv.DriverAbort):
            gates.apply_amendments(m, sha, path)
        self.assertEqual(m, before)                                             # nothing applied

    def test_amendment_a3_another_manifests_sha_refuses(self):
        self.assert_refused(self.amend(sha="other"))

    def test_amendment_a4_an_id_outside_snapshot_after_refuses(self):
        self.assert_refused(self.amend({"d9": {"update_time": {"from": "9", "to": "19"}}}))

    def test_amendment_a5_a_from_that_is_not_the_manifests_refuses(self):
        for change in ({"from": "8", "to": "19"}, "19", [1], 5):                 # a non-dict change refuses too
            with self.subTest(change=change):
                self.assert_refused(self.amend({"d1": {"update_time": change}}))

    def test_amendment_a12_a_document_naming_no_field_refuses(self):
        for fields in ({}, "x"):
            with self.subTest(fields=fields):
                self.assert_refused(self.amend({"d1": fields}))

    def test_amendment_a6_a_field_other_than_update_time_refuses(self):
        self.assert_refused(self.amend({"d1": {"chunk_num": {"from": "5", "to": "6"}}}))

    def test_amendment_a7_a_document_in_two_amendments_refuses(self):
        one = {"id": "A-1", "date": "d", "ruling": "r", "reason": "x",
               "documents": {"d1": {"update_time": {"from": "9", "to": "19"}}}}
        self.assert_refused(self.amend(amendments=[one, dict(one, id="A-2")]))

    def test_amendment_a8_a_missing_key_or_empty_documents_refuses(self):
        for key in ("id", "date", "ruling", "reason"):
            with self.subTest(key=key):
                self.assert_refused(self.amend(**{key: ""}))
        with self.subTest(key="documents"):
            self.assert_refused(self.amend({}))

    def test_amendment_a9_a_document_twice_in_one_amendment_refuses(self):
        raw = ('{"manifest": {"sha256": "s"}, "amendments": [{"id": "A-1", "date": "d", "ruling": "r", "reason": "x",'
               ' "documents": {"d1": {"update_time": {"from": "9", "to": "19"}},'
               ' "d1": {"update_time": {"from": "9", "to": "29"}}}}]}')
        self.assert_refused(self.amend(raw=raw))

    def test_amendment_a10_a_missing_non_string_or_unchanged_to_refuses(self):
        for change in ({"from": "9"}, {"from": "9", "to": 19}, {"from": "9", "to": "9"}):
            with self.subTest(change=change):
                self.assert_refused(self.amend({"d1": {"update_time": change}}))

    def test_amendment_a11_malformed_json_refuses(self):
        self.assert_refused(self.amend(raw='{"manifest": '))
        with self.assertRaises(drv.DriverAbort):
            gates.amendment_record(self.amend(raw='{"manifest": '))

    def amended(self):
        m = manifest_doc()
        gates.apply_amendments(m, "s", self.amend())
        return m

    def test_amendment_b1_an_amended_document_at_the_old_value_is_a_problem(self):
        problems = gates.against_manifest(self.prod_at(manifest_doc()), self.amended())
        self.assertEqual([p.split(":")[0] for p in problems], ["document d1"])

    def test_amendment_b2_an_amended_document_at_a_third_value_is_a_problem(self):
        problems = gates.against_manifest(self.prod_at(manifest_doc(), update_time="29"), self.amended())
        self.assertEqual([p.split(":")[0] for p in problems], ["document d1"])

    def test_amendment_b3_an_amended_documents_other_field_is_compared(self):
        problems = gates.against_manifest(self.prod_at(manifest_doc(), update_time="19", chunk_num="6"),
                                          self.amended())
        self.assertEqual([p.split(":")[0] for p in problems], ["document d1"])

    def test_amendment_b4_a_non_amended_documents_update_time_is_compared(self):
        snap = self.prod_at(manifest_doc(), update_time="19")
        snap["documents"]["d2"]["update_time"] = "19"
        problems = gates.against_manifest(snap, self.amended())
        self.assertEqual([p.split(":")[0] for p in problems], ["document d2"])

    def test_amendment_c1_the_data_gates_record_carries_the_amendment_record(self):
        args = self.gates_args()
        record = gates.apply_amendments(args["m"], "s", self.amend())
        args["m"]["amendments"] = record
        args["take"](None)["prod"]["documents"]["d1"]["update_time"] = "19"        # production at `to`
        doc = gates.data_gates("/x", **args)
        self.assertEqual(doc["stop"], [])
        self.assertEqual(doc["manifest"]["amendments"], record)
        self.assertIsNotNone(record)

    def test_amendment_c3_a_refused_amendment_fails_the_phase_snapshot(self):
        path, _ = self.manifest_file()
        bad = self.amend(sha="other")
        tmp = repo_tmp()
        with mock.patch.object(gates, "manifest", lambda: gates_manifest(path, amendments=bad)):
            doc = gates.phase_snapshot(tmp, "before", None, take=lambda m: self.fail("snapshot taken"))
        self.assertEqual(len(doc["problems"]), 1)
        self.assertTrue(doc["problems"][0].startswith("snapshot failed: DriverAbort: manifest amendments"))
        self.assertEqual(drv.read_json(os.path.join(tmp, "resnapshot_before.json"))["problems"], doc["problems"])

    def test_amendment_c4_a_refused_amendment_writes_no_data_gates_record(self):
        path, _ = self.manifest_file()
        bad = self.amend(sha="other")
        rundir = repo_tmp()
        args = mock.Mock(rundir=rundir, pb3_selection=None, pb3_derive_selection=None)
        with mock.patch.object(drv, "prod_idle", lambda out, label: (True, {"out": "idle"})), \
                mock.patch.object(gates, "manifest", lambda: gates_manifest(path, amendments=bad)), \
                mock.patch.object(gates, "g0", lambda kbs: self.fail("data gates went past the manifest")):
            with self.assertRaises(drv.DriverAbort):
                drv.cmd_data_gates(args)
        self.assertFalse(os.path.exists(os.path.join(rundir, "data_gates.json")))

    def test_amendment_d1_the_committed_file_amends_exactly_the_stopped_runs_documents(self):
        evidence = os.path.join(os.path.dirname(gates.AMENDMENTS), "r20261018t082302")
        stopped, probe = os.path.join(evidence, "data_gates.json"), os.path.join(evidence, "fset6_evidence.json")
        if not all(os.path.exists(p) for p in (drv.MANIFEST, gates.AMENDMENTS, stopped, probe)):
            self.skipTest("the manifest mount or the committed amendment evidence is absent")
        import ast
        with mock.patch.object(drv, "REPO", os.path.dirname(os.path.dirname(gates.AMENDMENTS))):
            _, raw = gates.manifest(amendments=None)
            _, m = gates.manifest(amendments=gates.AMENDMENTS)
        with open(gates.AMENDMENTS, encoding="utf-8") as stream:
            changes = {d: f["update_time"] for a in json.load(stream)["amendments"] for d, f in a["documents"].items()}
        with open(stopped, encoding="utf-8") as stream:
            stop = json.load(stream)["stop"]
        with open(probe, encoding="utf-8") as stream:
            found = json.load(stream)["documents"]
        stops = {}
        for line in stop:
            head, rest = line.split(": ", 1)
            have, want = rest.split(" != snapshot_after ")
            stops[head.split()[1]] = (ast.literal_eval(want)["update_time"], ast.literal_eval(have)["update_time"])
        self.assertEqual(len(stops), len(stop))
        self.assertEqual(sorted(changes), sorted(stops))
        self.assertEqual(m["amendments"]["documents"], sorted(stops))
        for doc_id, change in changes.items():
            self.assertEqual((change["from"], change["to"]), stops[doc_id])
            self.assertEqual((change["from"], change["to"]), (found[doc_id]["from"], found[doc_id]["to"]))
            self.assertEqual(raw["snapshot_after"]["documents"][doc_id]["update_time"], change["from"])
            self.assertEqual(m["snapshot_after"]["documents"][doc_id]["update_time"], change["to"])
        self.assertEqual({k: v for k, v in m["snapshot_after"]["documents"].items() if k not in changes},
                         {k: v for k, v in raw["snapshot_after"]["documents"].items() if k not in changes})


# ================================================================================================ evidence, criteria
class EvidenceTests(Isolated):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.patches = [mock.patch.object(drv, "EVIDENCE_ROOT", os.path.join(self.tmp, "q1e3")),
                        mock.patch.object(drv, "RETAIN_ROOT", os.path.join(self.tmp, "retained")),
                        mock.patch.object(drv, "EVIDENCE_LIMIT", 1000), mock.patch.object(drv, "COMPARE_LIMIT", 5000)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)
        super().tearDown()

    def test_a_large_evidence_file_is_retained_and_stubbed(self):
        big = {"x": "a" * 2000}
        path = os.path.join(self.tmp, "q1e3", "run", "p1_psy", "k1", "response.json")
        drv.write_json(path, big)
        with open(path) as stream:
            stub = json.load(stream)
        self.assertTrue(stub[drv.STUB_KEY])
        self.assertLess(os.path.getsize(path), 1000)
        self.assertEqual(drv.read_json(path), big)
        compare = os.path.join(self.tmp, "q1e3", "compare", "gate_d.json")
        drv.write_json(compare, big)                                            # under COMPARE_LIMIT: in full
        with open(compare) as stream:
            self.assertEqual(json.load(stream), big)
        outside = os.path.join(self.tmp, "elsewhere.json")
        drv.write_json(outside, big)
        with open(outside) as stream:
            self.assertEqual(json.load(stream), big)

    def test_a_stub_whose_retained_file_changed_aborts(self):
        path = os.path.join(self.tmp, "q1e3", "x.json")
        drv.write_json(path, {"x": "a" * 2000})
        with open(path) as stream:
            stub = json.load(stream)
        with open(os.path.join(drv.REPO, stub["path"]), "w") as stream:
            stream.write('{"x": "tampered"}')
        with self.assertRaises(drv.DriverAbort):
            drv.read_json(path)

    def test_criteria_are_registered_once(self):
        path = os.path.join(self.tmp, "criteria.json")
        args = type("A", (), {"out": path, "amends": None})()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(drv.cmd_criteria(args), 0)
            with self.assertRaises(SystemExit):
                drv.cmd_criteria(args)
        doc = drv.read_json(path)
        for key in ("a_qdrant", "b", "c", "d", "fq16", "rerank_transcript_d", "rerank_determinism", "acceptance",
                    "proof", "data_gates", "a_downstream_needs_p4"):
            self.assertIn(key, doc)
        self.assertIn("never passed", doc["fq16"]["fq16_drift"])


class PicksAndEstimateTests(TempDirs):
    def test_one_probe_pick_per_dataset_group_and_the_three_dataset_block(self):
        cases = [c for c in matrix() if c["rerank"]]
        for c in cases:
            self.store("M.r", c["id"], [{"class": "rerank", "path": "/score", "key": c["id"]}])
        picks = drv.probe_picks(self.root, "M.r", matrix())
        self.assertEqual([k for k, _ in picks], ["psy-q1-r1", "mus-q1-r1", "tcm-q1-r1", "all-psyq1-r1"])

    def test_the_estimate_decides_one_or_two_windows(self):
        step0 = {"summary": {"timings": {"resnapshot_prod_s": 65}}}
        small = drv.estimate([c for c in matrix() if c["id"] in ("psy-q1-r0", "psy-q1-r1")], step0)
        self.assertEqual((small["windows"], small["cases"]), (1, 2))
        full = drv.estimate(matrix(), step0)
        self.assertEqual(full["cases"], 82)
        self.assertEqual(full["windows"], 1 if full["total_s"] <= drv.WINDOW_LIMIT_S else 2)
        with mock.patch.object(drv, "WINDOW_LIMIT_S", 60):
            self.assertEqual(drv.estimate(matrix(), step0)["windows"], 2)


# ================================================================================================ fix round 1 (v2.3)
class CriteriaChainTests(Isolated):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.base = os.path.join(self.tmp, "criteria.json")
        drv.write_json(self.base, dict(drv.CRITERIA, registered="2026-10-13T10:00:00Z"))

    def tearDown(self):
        shutil.rmtree(self.tmp)
        super().tearDown()

    def amend(self):
        args = type("A", (), {"amends": self.base, "ruling": "2026-10-13 operator: ties as sets",
                              "set": ["gate_b.exact_tie_order=set"], "out": None})()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(drv.cmd_criteria(args), 0)
        return os.path.join(self.tmp, "criteria_2.json")

    def test_an_amendment_links_the_previous_hash_and_records_the_change(self):
        path = self.amend()
        doc = drv.read_json(path)
        self.assertEqual(doc["amends"], drv.file_sha256(self.base))
        self.assertEqual(doc["changed"], {"gate_b.exact_tie_order": ["exact", "set"]})
        self.assertEqual(doc["n"], 2)
        rules, chain = drv.criteria_chain([self.base, path])
        self.assertEqual(drv.criteria_value(rules, "gate_b.exact_tie_order", "exact"), "set")
        self.assertEqual([c["sha256"] for c in chain], [drv.file_sha256(self.base), drv.file_sha256(path)])
        with self.assertRaises(SystemExit):                                            # never overwritten
            self.amend()

    def test_a_broken_chain_or_an_unruled_late_amendment_refuses(self):
        path = self.amend()
        with open(self.base, "a") as stream:
            stream.write(" ")                                                          # the base changed after
        with self.assertRaises(drv.DriverAbort):
            drv.criteria_chain([self.base, path])
        late = os.path.join(self.tmp, "late.json")
        drv.write_json(late, {"amends": drv.file_sha256(self.base), "changed": {}, "registered": "2026-10-14T00:00:00Z"})
        block = {"labels": {"L": "SMK"}, "rundir": self.tmp}
        drv.write_json(os.path.join(self.tmp, "p1_smk", "x.json"), {})
        with open(os.path.join(self.tmp, "p1_smk", "prod_idle.jsonl"), "w") as stream:
            stream.write(json.dumps({"out": json.dumps({"at": "2026-10-13T11:00:00Z"})}) + "\n")
        with self.assertRaises(drv.DriverAbort):
            drv.criteria_chain([self.base, late], [block])
        drv.criteria_chain([self.base, late], [])                                      # no phase began yet
        with self.assertRaises(drv.DriverAbort):
            drv.amendment(self.base, "", ["gate_b.exact_tie_order=set"])


class TieRuleTests(Isolated):
    STAGE = {"stage": "text_dense", "gate": "b", "collection": "c", "path": TP, "body": {"a": 1}}

    def rows(self, a, b, tie_order):
        return drv.gate_bc([entry(TP, {"a": 1}, response=points(*a))], [entry(TP, {"a": 1}, response=points(*b))],
                           [self.STAGE], tie_order)[0]

    def test_a_swap_inside_an_exact_tie_passes_only_under_the_set_rule(self):
        a = [("x", 0.9), ("y", 0.5), ("z", 0.5), ("w", 0.1)]
        b = [("x", 0.9), ("z", 0.5), ("y", 0.5), ("w", 0.1)]
        self.assertEqual(self.rows(a, b, "exact")["outcome"], "failed")
        row = self.rows(a, b, "set")
        self.assertEqual((row["outcome"], row["tie_groups_reordered"]), ("passed", 1))

    def test_differing_members_scores_or_positions_still_fail(self):
        a = [("x", 0.9), ("y", 0.5), ("z", 0.5)]
        for b in ([("x", 0.9), ("y", 0.5), ("q", 0.5)],             # a tie group crossing the limit: other member
                  [("x", 0.9), ("z", 0.5), ("y", 0.50001)],         # not an exact tie
                  [("y", 0.5), ("x", 0.9), ("z", 0.5)]):            # a move across score runs
            with self.subTest(b=b):
                self.assertEqual(self.rows(a, b, "set")["outcome"], "failed")
        self.assertIsNone(drv.tie_order_equal([("a", 1.0)], [("a", 1.0), ("b", 1.0)]))


class TieRuleThroughCompareTests(TempDirs):
    def test_compare_reads_the_tie_rule_from_the_criteria(self):
        rundir = os.path.join(self.tmp, "run")
        lab = [entry(TP, TEXT, response=points(("t1", 0.9)))]
        stage = [st for st in drv.case_stages(lab, {}) if st["gate"] == "b"][0]
        self.store("L.r", "k2", lab)
        self.store("XL.r", "k2", [entry(TP, stage["body"], response=points(("a", 0.5), ("b", 0.5)))])
        self.store("XP.r", "k2", [entry(TP, stage["body"], response=points(("b", 0.5), ("a", 0.5)))])
        index = index_of({"b": ("r", ["k2"], labels())}, {"r": rundir})
        exact = drv.compare(index, [PLAIN_CASE], root=self.root)
        self.assertEqual(exact["gates"]["b"][0]["outcome"], "failed")
        amended = drv.compare(index, [PLAIN_CASE], root=self.root, rules={"gate_b.exact_tie_order": "set"})
        self.assertEqual((amended["gates"]["b"][0]["outcome"], amended["gate_b_tie_order"]), ("passed", "set"))


class CoverageAndRowOrderTests(TempDirs):
    def test_every_case_without_a_block_gets_an_unexercised_row_and_the_compare_is_partial(self):
        rundir = os.path.join(self.tmp, "run")
        lab = [entry(TP, TEXT, response=points(("t1", 0.9)))]
        for name in ("L.r", "P.r", "T4L.r", "T4P.r"):
            self.store(name, "k2", lab)
        index = index_of({"b": ("r", ["k2"], labels())}, {"r": rundir})
        cases = [PLAIN_CASE, dict(PLAIN_CASE, id="k9", rerank=True)]
        doc = drv.compare(index, cases, root=self.root, names=["b"])
        self.assertEqual(doc["coverage"], {"cases": 2, "compared": 1, "missing": ["k9"], "partial": True,
                                           "data_gates_pass": False, "phases_pass": False, "fq19_incomparable": [],
                                           "full_matrix_verdict": False})
        self.assertFalse(drv.compare(index, [PLAIN_CASE], root=self.root)["coverage"]["full_matrix_verdict"])
        phase_results(rundir)                                     # every phase result passes (fix round 3) ...
        self.assertFalse(drv.compare(index, [PLAIN_CASE], root=self.root)["coverage"]["full_matrix_verdict"])
        passing_gates(rundir)                                     # ... and the verdict needs the run's data gates row
        self.assertEqual(drv.compare(index, [PLAIN_CASE], root=self.root)["runs"]["r"]["data_gates"]["pass"], True)
        for name in ("a_qdrant", "d", "b", "c", "rerank_transcript_d"):
            row = [r for r in doc["gates"][name] if r["case"] == "k9"][0]
            self.assertEqual((row["outcome"], row["reason"]), ("unexercised", "no block"))
        self.assertTrue(drv.compare(index, [PLAIN_CASE], root=self.root)["coverage"]["full_matrix_verdict"])

    def test_a_failed_f_gate_fails_the_row_even_with_an_empty_x(self):                 # v2.3 finding 6
        row = drv.fq16_row(DOCS_CASE, [], [], {"passed": False, "failed": ["d"]})
        self.assertEqual(row["outcome"], "failed")
        self.assertEqual(drv.fq16_row(DOCS_CASE, [], [], {"passed": True, "failed": []})["outcome"], "unexercised")


class RundirAndProvenanceTests(TempDirs):
    def test_run_directories_are_relative_and_contained(self):
        index = {"runs": {}, "blocks": {}}
        cf = {"path": "cases.json", "sha256": "1" * 64}
        drv.index_add_block(index, "a", "r1", ["k1"], "AA", os.path.join(drv.REPO, "docs", "x"), cases_file=cf)
        self.assertEqual(index["runs"]["r1"]["rundir"], os.path.join("docs", "x"))
        self.assertEqual(drv.block_of(index, "a")["rundir"], os.path.realpath(os.path.join(drv.REPO, "docs", "x")))
        for path in ("/abs/path", os.path.join(drv.REPO, "docs"), "../outside"):    # absolute even inside the repo
            with self.subTest(bad=path), self.assertRaises(drv.DriverAbort):
                drv.resolve_rundir(path)
        with self.assertRaises(drv.DriverAbort):                                       # v2.3 finding 14
            drv.index_add_block(index, "b", "r1", ["k2"], "BB", os.path.join(drv.REPO, "docs", "x"), "OTHER", cf)
        drv.index_add_block(index, "c", "r1", ["k3"], "CC", os.path.join(drv.REPO, "docs", "x"), cases_file=cf)
        self.assertEqual(index["blocks"]["a"]["cases_file"], cf)
        with self.assertRaises(drv.DriverAbort):                                     # no binding, no block
            drv.index_add_block(index, "d", "r1", ["k4"], "DD", os.path.join(drv.REPO, "docs", "x"))

    def test_f_must_be_derived_from_the_current_l(self):                               # v2.3 finding 10
        block = {"run": "r", "labels": labels("AA", L="AB"), "rundir": self.tmp}
        self.store("FAA.r", "k1", [], derived_from="LAA.r")
        self.assertIn("k1", drv.f_provenance(block, ["k1"], self.root))
        self.store("FAA.r", "k2", [], derived_from="LAB.r")
        self.assertNotIn("k2", drv.f_provenance(block, ["k2"], self.root))


class SplitBoundaryTests(Isolated):
    def test_the_s25_fetch_itself_is_gated_and_the_last_one_splits(self):              # v2.3 finding 11
        s25a = entry(S25, {"ids": ["n1"], "with_payload": True, "with_vector": False}, response=neighbours(("n1", "dA")))
        s25b = entry(S25, {"ids": ["n2"], "with_payload": True, "with_vector": False}, response=neighbours(("n2", "dA")))
        tail = entry(SCROLL, {"limit": 1}, response={"result": {"points": []}})
        through, after = drv.split_at_s25([s25a, s25b, tail])
        self.assertEqual((through, after), ([s25a, s25b], [tail]))
        lab, prod = [entry(TP, TEXT), s25a], [entry(TP, TEXT), s25b]
        self.assertEqual(drv.gate_a_qdrant(drv.split_at_s25(lab)[0], drv.split_at_s25(prod)[0])["outcome"], "failed")


class RankingTests(Isolated):
    def fixture(self):
        e = lambda x, y: {"from_entity_kwd": "fig:%s:1:%s" % (x[0], x), "to_entity_kwd": "fig:%s:1:%s" % (y[0], y)}
        rel = [e("a1", "b1"), e("a1", "b2"), e("a2", "b1"), e("a2", "b2"), e("a3", "b3"),     # a-b: 5 (intra (a,b))
               e("a4", "c1"), e("b4", "d1"), e("c2", "d2"), e("c3", "d3"),
               e("a1", "a5"),                                                                # same document: never
               {"from_entity_kwd": "txt:c:1:t", "to_entity_kwd": "fig:d:1:d3"}]              # a text entity: never
        names = ["a1", "a2", "a3", "a4", "a5", "b1", "b2", "b3", "b4", "c1", "c2", "c3", "d1", "d2", "d3"]
        population = drv.figure_population([{"entity_kwd": "fig:%s:1:%s" % (n[0], n)} for n in names])
        return drv.pair_ranking(rel, ["d", "c", "b", "a"], population)

    def test_a_pair_scores_only_the_edges_that_leave_it(self):                          # v2.4
        ranking = self.fixture()
        by = {tuple(r["pair"]): r for r in ranking}
        self.assertEqual(len(ranking), 6)
        self.assertEqual({k: v["score"] for k, v in by.items()},
                         {("a", "b"): 2, ("a", "c"): 7, ("a", "d"): 9, ("b", "c"): 9, ("b", "d"): 7, ("c", "d"): 2})
        self.assertEqual(by[("a", "b")]["intra_pair_edges"], 5)
        self.assertEqual((ranking[0]["pair"], ranking[0]["score"]), (["b", "c"], 9))      # not the mutually linked a-b

    def test_ties_break_by_the_share_of_the_pairs_figures_then_the_ids(self):            # v2.4
        ranking = self.fixture()
        by = {tuple(r["pair"]): r for r in ranking}
        self.assertEqual((by[("b", "c")]["leaving_figures"], by[("b", "c")]["figures"], by[("b", "c")]["share"]),
                         (7, 7, 1.0))
        self.assertEqual((by[("a", "d")]["leaving_figures"], by[("a", "d")]["figures"], by[("a", "d")]["share"]),
                         (7, 8, 0.875))
        self.assertEqual([r["pair"] for r in ranking][:2], [["b", "c"], ["a", "d"]])
        same = drv.pair_ranking([], ["y", "x", "z"], {})
        self.assertEqual([r["pair"] for r in same], [["x", "y"], ["x", "z"], ["y", "z"]])   # then the doc ids

    def test_shares_closer_than_the_recorded_rounding_still_order_the_pairs(self):          # fix round 3, finding 4
        # (a, b): 1,000 of 2,001 figures leave (one of them twice: 1,001 edges); (c, d): 1,001 of 2,003 leave once
        # each. Both score 1,001; 1001/2003 > 1000/2001 by 2.5e-7, below the recorded 6-decimal rounding; the ids
        # alone would put (a, b) first.
        e = lambda x, y: {"from_entity_kwd": "fig:%s:1:%s" % (x[0], x), "to_entity_kwd": "fig:%s:1:%s" % (y[0], y)}
        figures = {"a": 1000, "b": 1001, "c": 1001, "d": 1002}
        names = ["%s%d" % (d, i) for d, n in figures.items() for i in range(n)]
        population = drv.figure_population([{"entity_kwd": "fig:%s:1:%s" % (n[0], n)} for n in names])
        rel = [e("a%d" % i, "z1") for i in range(1000)] + [e("a0", "z2")] + [e("c%d" % i, "z1") for i in range(1001)]
        ranking = drv.pair_ranking(rel, ["a", "b", "c", "d"], population)
        by = {tuple(r["pair"]): r for r in ranking}
        self.assertEqual((by[("a", "b")]["score"], by[("c", "d")]["score"]), (1001, 1001))
        self.assertEqual((by[("a", "b")]["share"], by[("c", "d")]["share"]), (0.49975, 0.49975))
        order = [tuple(r["pair"]) for r in ranking]
        self.assertLess(order.index(("c", "d")), order.index(("a", "b")))


class FixtureAndMatrixTests(Isolated):
    def test_the_tcm_subset_rule_is_recorded_on_the_field(self):
        dialogs = {"music": dialog("dm", drv.DATASETS["music"]), "Psychology": dialog("dp", drv.DATASETS["Psychology"]),
                   "TCM": dialog("dt", drv.DATASETS["TCM"], top_n=50)}
        subsets = {ds: ["%s-a" % ds, "%s-b" % ds] for ds in dialogs}
        cases = {c["id"]: c for c in drv.build_matrix(questions(), dialogs, dialog("ds8", drv.DATASETS["TCM"], top_n=8),
                                                      subsets, subset_rules={"TCM": drv.TCM_SUBSET_RULE})}
        self.assertEqual(cases["tcm-q1-doc-r1"]["fields"]["document_ids"]["note"], drv.TCM_SUBSET_RULE)
        self.assertNotEqual(cases["mus-q1-doc-r0"]["fields"]["document_ids"]["note"], drv.TCM_SUBSET_RULE)


# ================================================================================================ fix round 2
class ReferenceTests(TempDirs):
    @property
    def absent(self):
        """An amendment path that does not exist (the default, AMENDMENTS, is the committed file)."""
        return os.path.join(self.tmp, "no_amendments.json")

    def gates_doc(self, **fields):
        """A clean data-gates record with the reference snapshot and the PB-3 selection (a file in the tmp tree)."""
        path = os.path.join(self.tmp, "pb3_selection.json")
        with open(path, "wb") as stream:
            stream.write(pb3_selection_bytes())
        return dict({"stop": [], "snapshot": self.snap("1"), "graph_gate": {"datasets": ["kb"]},
                     "pb3": {"selection": {"path": rel(path), "sha256": drv.file_sha256(path)}}}, **fields)

    def snap(self, counter):
        return {"prod": {"documents": {}, "counters": {}, "universe": {}, "graph": {}},
                "lab": {"documents": {}, "counters": {"kb": counter}, "universe": {}, "graph": {}, "active_tasks": 0},
                "at": counter}

    def test_a_drifted_after_never_becomes_the_reference_and_a_retry_still_fails(self):     # finding 1
        rundir = os.path.join(self.tmp, "run")
        drv.write_json(os.path.join(rundir, "data_gates.json"), self.gates_doc())
        drv.write_json(os.path.join(rundir, "p1_aa", "resnapshot_after.json"),
                       {"problems": ["lab counters changed"], "doc": self.snap("2")})       # P1's after drifted
        found = gates_module().run_references(rundir, amendments=self.absent)
        refs, gated = found["references"], found["gated"]
        self.assertEqual(found["selection"]["ids"], [PB3_SID])
        self.assertEqual([r["doc"]["at"] for r in refs], ["1"])                              # the drifted after is out
        self.assertEqual(gated, ["kb"])
        m = {"snapshot_after": {"documents": {}, "datasets": {}, "dataset_tasks": {}, "visual_graph_sources": {}}}
        with mock.patch.object(gates_module(), "against_manifest", lambda snap, m: []):
            retry = gates_module().phase_snapshot(os.path.join(rundir, "p1_ab"), "before", None,
                                                  take=lambda m: self.snap("2"), m=m, references=refs)
        self.assertTrue(any("data_gates.json" in p for p in retry["problems"]))              # the retry fails
        drv.write_json(os.path.join(rundir, "p2_aa", "resnapshot_after.json"), {"problems": [], "doc": self.snap("1")})
        refs = gates_module().run_references(rundir, amendments=self.absent)["references"]
        self.assertEqual(len(refs), 2)                                                       # gates + clean after

    def test_a_prod_reruns_clean_after_is_a_reference(self):                                # fix round 3, finding 8
        rundir = os.path.join(self.tmp, "run")
        drv.write_json(os.path.join(rundir, "data_gates.json"), self.gates_doc())
        drv.write_json(os.path.join(rundir, "p4_bb", "prod", "resnapshot_after.json"),
                       {"problems": [], "doc": dict(self.snap("1"), at="3")})
        refs = gates_module().run_references(rundir, amendments=self.absent)["references"]
        self.assertEqual([r["doc"]["at"] for r in refs], ["1", "3"])
        self.assertTrue(refs[1]["source"].endswith("p4_bb/prod/resnapshot_after.json"))

    def test_the_gated_datasets_reach_the_snapshot(self):                                   # finding 8
        seen = []
        with mock.patch.object(gates_module(), "take_snapshot",
                               lambda m, gated=None, selection=None: seen.append(gated) or {}):
            gates_module().phase_snapshot(self.tmp, "after", {"doc": None}, m={}, gated=["kb", "music"])
        self.assertEqual(seen, [["kb", "music"]])

    def test_the_selection_reaches_the_snapshot(self):                                   # PB-3 step H
        seen = []
        with mock.patch.object(gates_module(), "take_snapshot",
                               lambda m, gated=None, selection=None: seen.append(selection) or {}):
            gates_module().phase_snapshot(self.tmp, "after", {"doc": None}, m={}, selection={"ids": ["s"]})
        self.assertEqual(seen, [{"ids": ["s"]}])

    def test_a_record_without_a_loadable_selection_stops_every_phase(self):              # PB-3 step H
        rundir = os.path.join(self.tmp, "run")
        doc = self.gates_doc()
        drv.write_json(os.path.join(rundir, "data_gates.json"), dict(doc, pb3=None))
        with self.assertRaises(drv.DriverAbort):
            gates_module().run_references(rundir, amendments=self.absent)
        os.remove(os.path.join(rundir, "data_gates.json"))
        drv.write_json(os.path.join(rundir, "data_gates.json"),
                       dict(doc, pb3={"selection": dict(doc["pb3"]["selection"], sha256="0" * 64)}))
        with self.assertRaises(drv.DriverAbort):
            gates_module().run_references(rundir, amendments=self.absent)

    def amendment_run(self, recorded):
        """A run whose data-gates record carries `recorded` as manifest.amendments ("absent": no manifest key)."""
        rundir = os.path.join(self.tmp, "run")
        doc = self.gates_doc()
        if recorded != "absent":
            doc["manifest"] = {"path": "/m", "sha256": "s", "amendments": recorded}
        drv.write_json(os.path.join(rundir, "data_gates.json"), doc)
        return rundir

    def amendment_path(self, to="19"):
        path = os.path.join(self.tmp, "manifest_amendments.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"manifest": {"sha256": "s"}, "amendments": [{"id": "A-1", "date": "d", "ruling": "r",
                       "reason": "x", "documents": {"d1": {"update_time": {"from": "9", "to": to}}}}]}, stream)
        return path

    def test_amendment_c2a_no_key_and_no_file_passes(self):
        found = gates_module().run_references(self.amendment_run("absent"), amendments=self.absent)
        self.assertEqual(len(found["references"]), 1)

    def test_amendment_c2b_no_key_and_a_file_refuses(self):
        with self.assertRaises(drv.DriverAbort):
            gates_module().run_references(self.amendment_run("absent"), amendments=self.amendment_path())

    def test_amendment_c2c_an_edited_file_refuses(self):
        path = self.amendment_path()
        rundir = self.amendment_run(gates_module().amendment_record(path))
        self.amendment_path(to="29")                                             # edited after the data gates
        with self.assertRaises(drv.DriverAbort):
            gates_module().run_references(rundir, amendments=path)

    def test_amendment_c2d_a_removed_file_refuses(self):
        path = self.amendment_path()
        rundir = self.amendment_run(gates_module().amendment_record(path))
        os.remove(path)
        with self.assertRaises(drv.DriverAbort):
            gates_module().run_references(rundir, amendments=path)

    def test_amendment_c2e_an_unchanged_file_returns_the_references(self):
        path = self.amendment_path()
        found = gates_module().run_references(self.amendment_run(gates_module().amendment_record(path)),
                                              amendments=path)
        self.assertEqual([r["doc"]["at"] for r in found["references"]], ["1"])


def gates_module():
    return gates


class CriteriaBaseAndCompareInputTests(TempDirs):
    def test_the_base_must_precede_every_first_phase(self):                                 # finding 4
        base = os.path.join(self.tmp, "criteria.json")
        drv.write_json(base, {"registered": "2026-10-13T12:00:00Z"})
        block = {"labels": {"L": "SMK"}, "rundir": self.tmp}
        os.makedirs(os.path.join(self.tmp, "p1_smk"))
        with open(os.path.join(self.tmp, "p1_smk", "prod_idle.jsonl"), "w") as stream:
            stream.write(json.dumps({"out": json.dumps({"at": "2026-10-13T11:00:00Z"})}) + "\n")
        with self.assertRaises(drv.DriverAbort):
            drv.criteria_chain([base], [block])
        drv.write_json(base, {"registered": "2026-10-13T10:00:00Z"})
        drv.criteria_chain([base], [block])

    def compare_args(self, cases, criteria=None, blocks=None):
        index = os.path.join(self.tmp, "blocks.json")
        return type("A", (), {"cases": cases, "index": index, "blocks": blocks, "out": os.path.join(self.tmp, "cmp"),
                              "gate_c_vectors": None, "criteria": criteria, "step0": None, "label": None})()

    def test_compare_binds_the_cases_file_and_needs_criteria_when_full(self):              # findings 3 and 4
        rundir = os.path.join(self.tmp, "run")
        cases = os.path.join(self.tmp, "cases.json")
        drv.write_json(cases, {"cases": [PLAIN_CASE]})
        other = os.path.join(self.tmp, "other.json")
        drv.write_json(other, {"cases": [dict(PLAIN_CASE, rerank=True)]})
        drv.write_json(os.path.join(self.tmp, "blocks.json"),
                       index_of({"b": ("r", ["k2"], labels())}, {"r": rundir}, drv.cases_binding(cases)))
        with self.assertRaises(drv.DriverAbort):
            drv.cmd_compare(self.compare_args(other, blocks="b"))
        with self.assertRaises(SystemExit):
            drv.cmd_compare(self.compare_args(cases))                                      # full, no --criteria
        with contextlib.redirect_stdout(io.StringIO()):
            drv.cmd_compare(self.compare_args(cases, blocks="b"))
        summary = drv.read_json(os.path.join(self.tmp, "cmp", "summary.json"))
        self.assertEqual(summary["cases_file"], drv.cases_binding(cases))


class ScopeAndPhasesTests(TempDirs):
    def scroll(self, kbs):
        return entry(SCROLL, {"filter": {"must": [{"key": "knowledge_graph_kwd", "match": {"any": ["relation"]}},
                                                  {"key": "kb_id", "match": {"any": kbs}}]}, "limit": 1024},
                     response={"result": {"points": []}})

    def test_a_relation_scroll_outside_the_gated_datasets_fails(self):                      # finding 7
        self.assertEqual(drv.s24_scope_row("k", [], [], ["t"])["outcome"], "unexercised")
        self.assertEqual(drv.s24_scope_row("k", [self.scroll(["t"])], [self.scroll(["t"])], ["t"])["outcome"],
                         "passed")
        row = drv.s24_scope_row("k", [self.scroll(["t"])], [self.scroll(["t", "music"])], ["t"])
        self.assertEqual((row["outcome"], row["outside"]), ("failed", ["music"]))
        self.assertEqual(drv.s24_scope_row("k", [self.scroll(["t"])], [], None)["outcome"], "failed")
        plain = entry(SCROLL, {"filter": {"must": [{"key": "id", "match": {"any": ["x"]}},
                                                   {"key": "kb_id", "match": {"any": ["music"]}}]}})
        self.assertEqual(drv.relation_scroll_kbs([plain]), [])

    def test_phases_ok_covers_p1(self):                                                     # finding 1
        block = {"rundir": self.tmp, "run": "r", "labels": labels("AA"), "name": "b"}
        drv.write_json(os.path.join(self.tmp, "p1_aa", "result.p1.json"), {"ok": False, "data_gate": CLEAN_GATE})
        rows = drv.block_phase_results(block)
        self.assertEqual((rows["p1"]["ok"], rows["p1"]["pass"]), (False, False))
        self.assertEqual(set(rows), {"p1", "p2", "p3", "lf", "p4", "probe"})
        self.assertFalse(drv.phases_pass(rows))


# ================================================================================================ fix round 3
class PhaseRouteTests(TempDirs):
    """review_q1e3_fix2.md findings 1-3: a phase that failed its data gate (or failed) fails the full-matrix verdict
    and the acceptance, end to end, the split-label P4 included; summary.json carries every phase result."""
    PHASES = ("p1", "p2", "p3", "lf", "p4", "probe")

    def run_dir(self, **named):
        lab = labels("AA", **named)
        rundir = os.path.join(self.tmp, "run")
        passing_gates(rundir)
        phase_results(rundir, "AA")
        for kind in ("L", "P", "T4L", "T4P"):
            self.store(drv.store_name(kind, lab[kind], "r"), "k2", [entry(TP, TEXT, response=points(("t1", 0.9)))])
        return rundir, index_of({"b": ("r", ["k2"], lab)}, {"r": rundir})

    def failed_after(self, **extra):
        return dict({"ok": False, "aborted": None, "data_gate": {"before": [], "after": ["lab counters changed"]}},
                    **extra)

    def test_a_failed_after_fails_the_verdict_and_the_acceptance(self):
        rundir, index = self.run_dir()
        clean = drv.compare(index, [PLAIN_CASE], root=self.root)
        self.assertTrue(clean["coverage"]["full_matrix_verdict"])
        self.assertEqual({k: v["pass"] for k, v in clean["blocks"]["b"]["phases"].items()},
                         dict.fromkeys(self.PHASES, True))
        rerank_case = dict(PLAIN_CASE, rerank=True)
        for phase, doc in (("p2", self.failed_after()),                                # the after drifted
                           ("p1", {"ok": False, "aborted": None, "data_gate": CLEAN_GATE}),  # failed on its own
                           ("p2", {"ok": True, "aborted": None}),                       # no data gate at all (M1)
                           ("p4", {"ok": False, "aborted": None, "data_gate": CLEAN_GATE,   # same label, prod failed
                                   "lab": {"ok": True, "aborted": None}, "prod": {"ok": False, "aborted": None}}),
                           ("probe", None)):                                            # never ran (rerank-on case)
            with self.subTest(phase=phase):
                rundir_, index_ = self.run_dir()
                path = os.path.join(rundir_, "%s_aa" % phase, drv.PHASE_RESULT_FILES.get(phase, "result.p4.json"))
                if doc is None:
                    os.remove(path)
                else:
                    drv.write_json(path, doc)
                out = drv.compare(index_, [rerank_case], root=self.root)
                self.assertEqual((out["coverage"]["full_matrix_verdict"], out["coverage"]["phases_pass"],
                                  out["blocks"]["b"]["phases_ok"]), (False, False, False))
                self.assertFalse(out["blocks"]["b"]["phases"][phase]["pass"])
                shutil.rmtree(rundir_)
        # the probe refuses a block without a rerank-on case: only there a missing probe result passes, vacuously
        rundir, index = self.run_dir()
        os.remove(os.path.join(rundir, "probe_aa", drv.PHASE_RESULT_FILES["probe"]))
        out = drv.compare(index, [PLAIN_CASE], root=self.root)
        self.assertEqual((out["blocks"]["b"]["phases"]["probe"]["pass"], out["coverage"]["full_matrix_verdict"]),
                         (True, True))
        self.assertIn("no rerank-on case", out["blocks"]["b"]["phases"]["probe"]["unexercised"])
        self.assertFalse(drv.block_phase_results(index_block(index, rundir))["probe"]["pass"])   # cases unknown
        shutil.rmtree(rundir)
        rundir, index = self.run_dir()
        drv.write_json(os.path.join(rundir, "p2_aa", "result.p2.json"), self.failed_after())
        out = drv.compare(index, [PLAIN_CASE], root=self.root)
        row = out["blocks"]["b"]["phases"]["p2"]
        self.assertEqual((row["ok"], row["pass"], row["data_gate_after"]), (False, False, ["lab counters changed"]))
        acc = out["blocks"]["b"]["acceptance"]
        self.assertFalse(acc["all_pass"])
        self.assertIn("phase ok is False", acc["usage_calls_zero"]["phases"]["p2"])
        self.assertIn("phase data gate after the phase: ['lab counters changed']",
                      acc["usage_calls_zero"]["phases"]["p2"])
        drv.write_json(os.path.join(rundir, "p2_aa", "result.p2.json"),
                       {"ok": True, "aborted": None, "data_gate": CLEAN_GATE})
        drv.write_json(os.path.join(rundir, "p3_aa", "result.p3.json"), self.failed_after())   # ro-only P3
        acc = drv.compare(index, [PLAIN_CASE], root=self.root)["blocks"]["b"]["acceptance"]
        self.assertIn("phase data gate after the phase: ['lab counters changed']",
                      acc["usage_calls_zero"]["phases"]["p3"])

    def test_a_split_label_p4_reads_the_windowed_result_too(self):                          # finding 1
        rundir, index = self.run_dir(T4P="BB", T4H="BB")
        drv.write_json(os.path.join(rundir, "p4_bb", "prod", "result.p4.json"),
                       {"ok": True, "aborted": None, "data_gate": CLEAN_GATE})               # the rerun is clean
        windowed = os.path.join(rundir, "p4_aa", "result.p4.json")
        drv.write_json(windowed, self.failed_after(lab={"ok": True, "aborted": None},
                                                   prod={"ok": False, "aborted": "harness exited 1"}))
        out = drv.compare(index, [PLAIN_CASE], root=self.root)
        phases = out["blocks"]["b"]["phases"]
        self.assertEqual(set(phases), {"p1", "p2", "p3", "lf", "probe", "p4_lab", "p4_prod"})
        self.assertTrue(phases["p4_prod"]["pass"])
        self.assertEqual((phases["p4_lab"]["ok"], phases["p4_lab"]["pass"], phases["p4_lab"]["data_gate_after"]),
                         (True, False, ["lab counters changed"]))
        self.assertFalse(out["coverage"]["full_matrix_verdict"])
        acc = out["blocks"]["b"]["acceptance"]
        self.assertFalse(acc["all_pass"])
        self.assertIn("windowed P4 (lab side) data gate after the phase: ['lab counters changed']",
                      acc["usage_calls_zero"]["phases"]["p4"])
        layout = drv.block_layout(index_block(index, rundir))
        self.assertEqual(layout["phases"]["p4"]["windowed"], windowed)
        # the windowed P4 whose production side alone failed keeps its lab side: the rerun completes the block
        drv.write_json(windowed, {"ok": False, "aborted": None, "data_gate": CLEAN_GATE,
                                  "lab": {"ok": True, "aborted": None}, "prod": {"ok": False, "aborted": "x"}})
        out = drv.compare(index, [PLAIN_CASE], root=self.root)
        self.assertTrue(out["blocks"]["b"]["phases"]["p4_lab"]["pass"])
        self.assertTrue(out["coverage"]["full_matrix_verdict"])
        self.assertNotIn("windowed P4 (lab side)",                     # the acceptance keeps the recovery path too
                         json.dumps(out["blocks"]["b"]["acceptance"]["usage_calls_zero"].get("phases") or {}))
        # a windowed P4 whose body raised (its production side) has no lab side: its own ok/aborted are read
        drv.write_json(windowed, {"ok": False, "aborted": "phase body raised: X", "cases": {}, "run_failures": [],
                                  "data_gate": CLEAN_GATE})
        row = drv.compare(index, [PLAIN_CASE], root=self.root)["blocks"]["b"]["phases"]["p4_lab"]
        self.assertEqual((row["pass"], row["ok"], row["aborted"]), (False, False, "phase body raised: X"))
        # a windowed P4 that aborted before its sides ran (a failed before) has no lab side: never a pass
        drv.write_json(windowed, {"ok": False, "aborted": "data gate before the phase: ['x']",
                                  "data_gate": {"before": ["x"]}})
        self.assertFalse(drv.compare(index, [PLAIN_CASE], root=self.root)["blocks"]["b"]["phases"]["p4_lab"]["pass"])

    def test_summary_json_carries_every_phase_result(self):
        rundir, index = self.run_dir()
        drv.write_json(os.path.join(rundir, "p2_aa", "result.p2.json"), self.failed_after())
        cases = os.path.join(self.tmp, "cases.json")
        drv.write_json(cases, {"cases": [PLAIN_CASE]})
        index["blocks"]["b"]["cases_file"] = drv.cases_binding(cases)
        drv.write_json(os.path.join(self.tmp, "blocks.json"), index)
        args = type("A", (), {"cases": cases, "index": os.path.join(self.tmp, "blocks.json"), "blocks": "b",
                              "out": os.path.join(self.tmp, "cmp"), "gate_c_vectors": None, "criteria": None,
                              "step0": None, "label": None})()
        with contextlib.redirect_stdout(io.StringIO()):
            drv.cmd_compare(args)
        summary = drv.read_json(os.path.join(self.tmp, "cmp", "summary.json"))
        self.assertEqual(set(summary["phases"]["b"]), set(self.PHASES))
        self.assertEqual((summary["phases"]["b"]["p2"]["pass"], summary["phases"]["b"]["p1"]["pass"]), (False, True))
        self.assertEqual(summary["phases_ok"], {"b": False})
        self.assertFalse(summary["coverage"]["phases_pass"])

    def test_a_relabelled_p1_keeps_the_original_first_start(self):                           # finding 3
        rundir = os.path.join(self.tmp, "run")
        for label, at in (("smk", "2026-10-13T10:00:00Z"), ("smk2", "2026-10-13T12:00:00Z")):
            os.makedirs(os.path.join(rundir, "p1_" + label))
            with open(os.path.join(rundir, "p1_" + label, "prod_idle.jsonl"), "w") as stream:
                stream.write(json.dumps({"out": json.dumps({"at": at})}) + "\n")
        block = {"labels": {"L": "SMK2"}, "rundir": rundir}                                 # P1 retried under SMK2
        self.assertEqual(drv.first_phase_start(block), "2026-10-13T10:00:00Z")
        base = os.path.join(self.tmp, "criteria.json")
        drv.write_json(base, {"registered": "2026-10-13T11:00:00Z"})                        # after the original P1
        with self.assertRaises(drv.DriverAbort):
            drv.criteria_chain([base], [block])
        amendment = os.path.join(self.tmp, "criteria_2.json")
        drv.write_json(base, {"registered": "2026-10-13T09:00:00Z"})
        drv.write_json(amendment, {"amends": drv.file_sha256(base), "registered": "2026-10-13T11:00:00Z",
                                   "changed": {"gate_b.exact_tie_order": [None, "set"]}})   # late, no ruling
        with self.assertRaises(drv.DriverAbort):
            drv.criteria_chain([base, amendment], [block])


def index_block(index, rundir):
    block = dict(index["blocks"]["b"], name="b", rundir=rundir)
    return block


class CasesBindingCommandTests(TempDirs):                                                    # finding 7
    def setUp(self):
        super().setUp()
        self.rundir = os.path.join(self.tmp, "run")
        self.cases = os.path.join(self.tmp, "cases.json")
        drv.write_json(self.cases, {"cases": [PLAIN_CASE]})
        self.other = os.path.join(self.tmp, "other.json")
        drv.write_json(self.other, {"cases": [dict(PLAIN_CASE, rerank=True)]})            # same ids, other content
        self.index = os.path.join(self.tmp, "blocks.json")
        drv.write_json(self.index, index_of({"b": ("r", ["k2"], labels())}, {"r": self.rundir},
                                            drv.cases_binding(self.cases)))

    def test_acceptance_refuses_another_cases_file(self):
        args = type("A", (), {"index": self.index, "block": "b", "cases": self.other, "phases": "p2,p3,p4",
                              "out": os.path.join(self.tmp, "acceptance.json")})()
        with self.assertRaises(drv.DriverAbort):
            drv.cmd_acceptance(args)
        self.assertFalse(os.path.exists(args.out))

    def test_gate_c_vectors_refuses_another_cases_file(self):
        args = type("A", (), {"index": self.index, "block": "b", "cases": self.other,
                              "out": os.path.join(self.tmp, "gate_c_vectors.json")})()
        with mock.patch.object(drv, "prod_idle", lambda out, phase: (True, {"out": "{}"})), \
                mock.patch.object(drv, "gate_c_vector_rows", lambda block, cases: ([], {"ids": 0, "equal": 0,
                                                                                        "empty": 0})):
            with self.assertRaises(drv.DriverAbort):
                drv.cmd_gate_c_vectors(args)
        self.assertFalse(os.path.exists(args.out))


class PrecheckRecordTests(Isolated):                                                         # finding 6
    def test_the_precheck_record_names_each_datasets_rule(self):
        record = drv.precheck_record({}, {"TCM": ["a", "b"], "music": ["c", "d"]})
        self.assertEqual(set(record["rule"]), {"TCM", "music"})
        self.assertTrue(record["rule"]["TCM"].startswith(drv.TCM_SUBSET_RULE))
        self.assertTrue(record["rule"]["music"].startswith(drv.CHUNK_SUBSET_RULE))
        self.assertNotEqual(record["rule"]["TCM"], record["rule"]["music"])


if __name__ == "__main__":
    unittest.main()
