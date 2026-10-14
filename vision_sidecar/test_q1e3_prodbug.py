"""The comparison rules for the three lab fixes after Gate Q1-e3 (q1e3_prodbug_fix_plan.md v3; production bug register
PB-1..PB-3): the F-Q-21 normaliser, its S16 attribution, aggregation, V3 label and F re-key (N1-N10); the F-Q-19 replay
transform, P2 exemption and row; the F-Q-20 row; the production oracle tree; the F-Q-21 data gates; the seed pin.
Host tests (system python3), no network: every store and process is a temporary fake."""
import base64
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "harness"))
sys.path.insert(0, HERE)
import q1e_common as qc  # noqa: E402
import q1e_data_gates as gates  # noqa: E402
import q1e_driver as drv  # noqa: E402
import q1e_model_server as ms  # noqa: E402
import q1e_prodbug as pb  # noqa: E402
import test_q1e_servers as ts  # noqa: E402
import vendor_tool  # noqa: E402

TP = "/collections/ragflow_t/points/query"
VP = "/collections/ragflow_t_kb_vision/points/query"
SCROLL = "/collections/ragflow_t/points/scroll"
CLAUSE = pb.FQ21_CLAUSE
FILTER = {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}, {"key": "doc_id", "match": {"any": ["d1"]}}],
          "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}


def with_clause(flt, n=1, clause=None):
    out = copy.deepcopy(flt)
    out["must_not"] = out["must_not"] + [copy.deepcopy(clause or CLAUSE)] * n
    return out


def text(flt=FILTER, limit=1024):
    return {"limit": limit, "query": {"fusion": "rrf"}, "with_payload": True, "prefetch": [
        {"filter": flt, "limit": limit, "query": [0.1, 0.2], "score_threshold": 0.2, "using": "dense"},
        {"filter": flt, "limit": limit, "query": {"indices": [1], "values": [1.0]}, "using": "sparse"}]}


def lab_text(n=1, clause=None, limit=1024):
    return text(with_clause(FILTER, n, clause), limit)


def scroll(flt=FILTER):
    return {"filter": flt, "limit": 256, "with_payload": True, "with_vector": False}


def entry(path, body, response=None, status=200, seq=0):
    canonical = qc.canonical_body(json.dumps(body).encode())
    return {"method": "POST", "path": path, "request": canonical, "status": status, "seq": seq, "query": "",
            "key": qc.request_key("", "POST", path, "", canonical), "occurrence": 1, "class": "qdrant",
            "content_type": "application/json", "response": json.dumps(response) if response is not None else ""}


def answer(*payloads):
    return {"result": {"points": [{"id": "p%d" % i, "score": 0.5, "payload": p} for i, p in enumerate(payloads)]},
            "status": "ok"}


EMPTY = {"content_with_weight": "", "kb_id": "kb", "doc_id": "d1"}
TEXTY = {"content_with_weight": "real text", "kb_id": "kb", "doc_id": "d1"}


class NormaliserTests(unittest.TestCase):
    def test_n1_p4_bodies_with_the_clause_pass_after_normalisation(self):
        row = drv.gate_a_qdrant([entry(TP, lab_text())], [entry(TP, text())])
        self.assertEqual(row["outcome"], "passed")
        self.assertEqual(row["fq21"]["stripped"], 2)
        self.assertEqual((row["fq21"]["missing"], row["fq21"]["unexpected"], row["fq21"]["prod_unexpected"]),
                         ([], [], []))

    def test_n2_one_more_differing_byte_still_fails(self):
        row = drv.gate_a_qdrant([entry(TP, lab_text(limit=1023))], [entry(TP, text())])
        self.assertEqual(row["outcome"], "failed")

    def test_n3_a_second_clause_in_a_leaf_is_not_stripped(self):
        normalised, record = pb.fq21_normalise([entry(TP, lab_text(n=2))])
        self.assertEqual(record["stripped"], 0)
        self.assertEqual(record["unexpected"], [0])
        self.assertEqual(normalised[0]["request"], entry(TP, lab_text(n=2))["request"])
        self.assertEqual(drv.gate_a_qdrant([entry(TP, lab_text(n=2))], [entry(TP, text())])["outcome"], "failed")

    def test_n4_a_different_clause_is_not_stripped(self):
        flat = {"key": "content_with_weight", "match": {"value": ""}}
        changed = copy.deepcopy(CLAUSE)
        changed["must"][0]["match"]["value"] = " "
        for clause in (flat, changed):
            normalised, record = pb.fq21_normalise([entry(TP, lab_text(clause=clause))])
            self.assertEqual(record["stripped"], 0, clause)
            self.assertTrue(record["unexpected"], clause)
            self.assertEqual(drv.gate_a_qdrant([entry(TP, lab_text(clause=clause))], [entry(TP, text())])["outcome"],
                             "failed")

    def test_n5_a_clause_on_production_or_outside_a_text_query_is_unexpected(self):
        self.assertEqual(pb.fq21_normalise([entry(TP, lab_text())], "prod")[1]["unexpected"], [0])
        self.assertEqual(drv.gate_a_qdrant([entry(TP, lab_text())], [entry(TP, lab_text())])["fq21"]["prod_unexpected"],
                         [0])
        self.assertEqual(pb.fq21_normalise([entry(SCROLL, scroll(with_clause(FILTER)))])[1]["unexpected"], [0])
        vision = text(with_clause(FILTER))
        self.assertEqual(pb.fq21_normalise([entry(VP, vision)])[1]["unexpected"], [0])
        # a lab text body without the clause is missing (the F-Q-21 row fails it)
        self.assertEqual(pb.fq21_normalise([entry(TP, text())])[1]["missing"], [0])

    def test_n6_inputs_are_compared_normalised(self):
        lab = [entry(TP, lab_text(), answer(TEXTY)), entry(SCROLL, scroll(), seq=1)]
        prod = [entry(TP, text(), answer(TEXTY)), entry(SCROLL, scroll(dict(FILTER, must=FILTER["must"][:1])), seq=1)]
        row = drv.gate_a_qdrant(lab, prod)
        self.assertEqual(row["outcome"], "failed")
        self.assertTrue(row["differing_pairs"][0]["inputs_equal"])
        self.assertEqual(drv.gate_a_qdrant(lab, [prod[0], entry(SCROLL, scroll(), seq=1)])["outcome"], "passed")


class S16Tests(unittest.TestCase):
    def sides(self, prod_payloads=(EMPTY, EMPTY), lab_points=(), s16_filter=FILTER, second=False, extra=None):
        lab = [entry(TP, lab_text(), answer(*lab_points)), entry(SCROLL, scroll(s16_filter), answer(TEXTY), seq=1)]
        if second:
            lab.append(entry(SCROLL, scroll(s16_filter), answer(TEXTY), seq=2))
        prod = [entry(TP, text(), answer(*prod_payloads))]
        if extra:
            lab.append(entry(SCROLL, extra[0], seq=len(lab)))
            prod.append(entry(SCROLL, extra[1], seq=1))
        return lab, prod

    def test_n7_a_bound_lab_only_document_scroll_is_downstream(self):
        row = drv.gate_a_qdrant(*self.sides())
        self.assertEqual(row["outcome"], "downstream")
        s16 = [p for p in row["differing_pairs"] if p["attribution"] == "downstream_fq21_s16"]
        self.assertEqual(len(s16), 1)
        self.assertEqual((s16[0]["trigger_lab_index"], s16[0]["prod_points"]), (0, 2))

    def test_n7_variants_fail(self):
        narrower = dict(FILTER, must=[FILTER["must"][0], {"key": "doc_id", "match": {"any": ["d2"]}}])
        dropped = dict(FILTER, must_not=[])
        for name, kwargs in (("production answered a non-clause row", {"prod_payloads": (EMPTY, TEXTY)}),
                             ("the lab answered points", {"lab_points": (TEXTY,)}),
                             ("a narrower document set", {"s16_filter": narrower}),
                             ("a dropped exclusion", {"s16_filter": dropped}),
                             ("a second scroll for one query", {"second": True}),
                             ("production answered nothing", {"prod_payloads": ()})):
            row = drv.gate_a_qdrant(*self.sides(**kwargs))
            self.assertEqual(row["outcome"], "failed", name)
        lab, prod = self.sides()
        self.assertEqual(drv.gate_a_qdrant(prod, lab)["outcome"], "failed")   # production-only S16

    def test_n7_the_scroll_leaves_before_positional_pairing(self):
        # a second, downstream-different scroll: the S16 must not be paired with it (v3 V2-6)
        lab_extra = {"filter": {"must": [{"key": "id", "match": {"any": ["x-lab"]}}]}, "limit": 256}
        prod_extra = {"filter": {"must": [{"key": "id", "match": {"any": ["x-prod"]}}]}, "limit": 256}
        lab, prod = self.sides(extra=(lab_extra, prod_extra))
        pairs = drv.gate_a_qdrant(lab, prod)["differing_pairs"]
        self.assertEqual([p["attribution"] for p in pairs if p.get("lab_index") == 1], ["downstream_fq21_s16"])
        other = [p for p in pairs if p.get("lab_index") == 2]
        self.assertEqual((other[0]["prod_index"], other[0]["attribution"] != "downstream_fq21_s16"), (1, True))

    def test_aggregation_counts_the_s16_as_downstream(self):
        self.assertEqual(drv.gate_a_qdrant(*self.sides())["outcome"], "downstream")
        lab, prod = self.sides()
        a_row = drv.gate_a_qdrant(lab, prod)
        key = lab[1]["key"]
        flag = lambda p1, k=key: {"flag": "count", "call": "POST " + SCROLL, "p1": p1, "p2": 0, "key": k}  # noqa
        label = lambda f, row=a_row: drv.v3_explained({"id": "k"}, [f], [], row, [])[0]["label"]  # noqa
        self.assertEqual(label(flag(1)), "fq21_s16")   # N8
        self.assertEqual(label(flag(1), {"differing_pairs": []}), "unexplained")
        # fix round 1 (R6) and re-review F2: another scroll on the same path, or more extra calls than attributed
        # scrolls, stay unexplained; the attributed S16 path never explains them as a body difference
        self.assertEqual(label(flag(1, "another-key")), "unexplained")
        self.assertEqual(label(flag(2)), "unexplained")


class RekeyAndRowTests(unittest.TestCase):
    def test_n9_f_entries_are_keyed_by_productions_body(self):
        lab = [entry(TP, lab_text(), answer(TEXTY)), entry(SCROLL, scroll(), seq=1)]
        out, record = drv.derive_filtered(lab, {"lab": {}})
        self.assertEqual(out[0]["key"], entry(TP, text())["key"])
        self.assertEqual(out[0]["fq21_from_key"], lab[0]["key"])
        self.assertEqual(out[0]["response"], lab[0]["response"])
        self.assertEqual(out[1]["key"], lab[1]["key"])
        self.assertEqual(record["fq21"], {"rekeyed": 1, "missing": [], "unexpected": []})

    def test_n10_the_row_records_the_stripped_count(self):
        good = {"stripped": 2, "bodies": 1, "missing": [], "unexpected": [], "prod_unexpected": []}
        self.assertEqual(pb.fq21_row("k", good, good)["outcome"], "asserted_deviation")
        self.assertEqual(pb.fq21_row("k", dict(good, missing=[3]), good)["outcome"], "failed")
        self.assertEqual(pb.fq21_row("k", good, dict(good, unexpected=[1]))["outcome"], "failed")
        self.assertEqual(pb.fq21_row("k", None, None)["outcome"], "unexercised")

    def test_v3_counts_rekey_the_labs_text_calls(self):
        lab = entry(TP, lab_text())
        prod = entry(TP, text())
        occ = lambda e: {"summary": {"occurrences": [{"key": e["key"], "source": "upstream", "method": "POST",  # noqa
                                                      "path": TP, "status": 200}]}}
        self.assertTrue(drv.v3_flags(occ(lab), occ(prod)))
        self.assertEqual(drv.v3_flags(occ(lab), occ(prod), pb.fq21_key_map([lab])), [])


def jpeg(width, height):
    return (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            b"\xff\xc0\x00\x11\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") +
            b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9")


def image(width, height):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,"
                                                      + base64.b64encode(jpeg(width, height)).decode()}}


def score_body(*docs):
    return {"model": "jinaai/jina-reranker-m0", "text_1": "q",
            "text_2": [{"content": ([image(*d[0])] if d[0] else []) + [{"type": "text", "text": d[1]}]} for d in docs]}


def raw(body):
    return json.dumps(body, separators=(",", ":")).encode()


class Fq19TransformTests(unittest.TestCase):
    def test_image_sizes_come_from_the_header(self):
        self.assertEqual(qc.image_size(jpeg(1, 213)), (1, 213))
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (23).to_bytes(4, "big") + (411).to_bytes(4, "big")
        self.assertEqual(qc.image_size(png), (23, 411))
        self.assertIsNone(qc.image_size(b"GIF89a"))
        try:
            from io import BytesIO
            from PIL import Image
        except ImportError:
            return
        buf = BytesIO()
        Image.new("RGB", (266, 1)).save(buf, format="JPEG", quality=75)
        self.assertEqual(qc.image_size(buf.getvalue()), (266, 1))

    def test_only_images_over_the_bound_are_removed(self):
        body = score_body(((100, 100), "a"), ((1, 213), "b"), ((23, 411), "c"), (None, "d"), ((201, 1), "e"))
        out, record = qc.fq19_strip(raw(body))
        self.assertEqual([r["index"] for r in record["removed"]], [1, 4])
        self.assertEqual(record["index_map"], [0, 1, 2, 3, 4])
        docs = json.loads(out)["text_2"]
        self.assertEqual([len(d["content"]) for d in docs], [2, 1, 2, 1, 1])
        self.assertEqual(docs[1]["content"], [{"type": "text", "text": "b"}])
        same, record = qc.fq19_strip(raw(score_body(((1, 200), "a"))))
        self.assertEqual((same, record["removed"]), (raw(score_body(((1, 200), "a"))), []))

    def test_a_refused_image_without_text_drops_the_document_and_maps_indices(self):
        out, record = qc.fq19_strip(raw(score_body(((10, 10), "a"), ((1, 266), ""), (None, "c"))))
        self.assertEqual(record["dropped_by_lab"], [1])
        self.assertEqual(record["index_map"], [0, None, 1])
        self.assertEqual(len(json.loads(out)["text_2"]), 2)

    def test_fq19_is_only_for_rerank_replay(self):
        self.assertTrue(qc.validate_config({"rerank": {"mode": "replay", "read": "M", "fq19": True}},
                                           ms.CLASSES)["rerank"]["fq19"])
        for cfg in ({"embedding": {"mode": "replay", "read": "M", "fq19": True}},
                    {"rerank": {"mode": "record", "write": "M", "fq19": True}}):
            with self.assertRaises(ValueError):
                qc.validate_config(cfg, ms.CLASSES)


class Fq19ReplayTests(ts.Harness):
    def setUp(self):
        super().setUp()
        self.start(ms.build_core(self.root, None, None, log=self.logs.append), ["embed", "rerank"])

    def store_m(self, case, body, response):
        canonical = qc.canonical_body(raw(body))
        doc = {"case": case, "entries": [{"key": qc.request_key("rerank", "POST", "/score", "", canonical),
                                          "method": "POST", "path": "/score", "status": 200,
                                          "content_type": "application/json", "response": json.dumps(response),
                                          "class": "rerank", "seq": 0}]}
        os.makedirs(os.path.join(self.root, "M"), exist_ok=True)
        with open(os.path.join(self.root, "M", case + ".json"), "w", encoding="utf-8") as stream:
            json.dump(doc, stream)

    def test_the_transformed_body_is_the_key_and_the_audit_is_served(self):
        prod = score_body(((50, 60), "a"), ((1, 213), "b"))
        lab = score_body(((50, 60), "a"), (None, "b"))
        scores = {"data": [{"index": 0, "score": 0.9}, {"index": 1, "score": 0.1}]}
        self.store_m("k", lab, scores)
        self.mode({"rerank": {"mode": "replay", "read": "M", "write": "T4H", "fq19": True}})
        self.begin("k")
        status, _, body = ts.call(self.ports["rerank"], "POST", "/score", raw=raw(prod))
        self.end("k")
        self.assertEqual((status, json.loads(body)), (200, scores))
        served = self.stored("T4H", "k")["entries"][0]
        self.assertEqual([r["index"] for r in served["fq19"]["removed"]], [1])
        self.assertEqual(served["key"], served["fq19"]["transformed_key"])
        self.assertNotEqual(served["fq19"]["untouched_key"], served["fq19"]["transformed_key"])
        self.assertEqual(json.loads(served["request_raw"]), prod)

    def test_without_the_flag_or_an_over_bound_image_nothing_is_transformed(self):
        prod = score_body(((50, 60), "a"), ((1, 213), "b"))
        self.store_m("k", score_body(((50, 60), "a"), (None, "b")), {"data": []})
        self.mode({"rerank": {"mode": "replay", "read": "M", "write": "T4H"}})
        self.begin("k")
        status, _, _ = ts.call(self.ports["rerank"], "POST", "/score", raw=raw(prod))
        self.end("k")
        self.assertEqual(status, 500)
        plain = score_body(((50, 60), "a"))
        self.store_m("k2", plain, {"data": []})
        self.mode({"rerank": {"mode": "replay", "read": "M", "write": "T4H", "fq19": True}})
        self.begin("k2")
        status, _, _ = ts.call(self.ports["rerank"], "POST", "/score", raw=raw(plain))
        self.end("k2")
        self.assertEqual(status, 200)
        self.assertNotIn("fq19", self.stored("T4H", "k2")["entries"][0])


def r_entry(body, status=400, text="Failed to apply Qwen2VLProcessor on data={'images': ...}"):
    return {"class": "rerank", "method": "POST", "path": "/score", "status": status, "key": "k",
            "request_raw": raw(body).decode(), "response": text}


class Fq19RowTests(unittest.TestCase):
    def test_the_p2_exemption_is_judged_on_r_alone(self):
        bad = score_body(((10, 10), "a"), ((1, 213), "b"))
        self.assertTrue(pb.fq19_exempt(r_entry(bad)))
        self.assertFalse(pb.fq19_exempt(r_entry(score_body(((10, 10), "a")))))
        self.assertFalse(pb.fq19_exempt(r_entry(bad, text="model mismatch")))
        self.assertFalse(pb.fq19_exempt(r_entry(bad, status=500)))

    def test_apply_exemption_discounts_one_occurrence_per_qualifying_entry(self):
        root = tempfile.mkdtemp(prefix="fq19-")
        self.addCleanup(shutil.rmtree, root, True)
        block = {"labels": {"R": "X"}, "run": "r"}
        path = qc.store_path(root, drv.block_store(block, "R"), "k")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as stream:
            json.dump({"entries": [r_entry(score_body(((1, 213), "b")))]}, stream)
        acceptance = {"k": {"occurrence_non2xx": ["host occurrence POST /score answered 400"] * 2}}
        exempted = drv.apply_fq19_exemption(block, [{"id": "k"}], acceptance, root)
        self.assertEqual(len(exempted["k"]), 1)
        self.assertEqual(acceptance["k"]["occurrence_non2xx"], ["host occurrence POST /score answered 400"])

    def audit(self, removed, dropped=(), index_map=(0, 1)):
        return {"class": "rerank", "status": 200, "source": "replay:M", "key": "t",
                "request_raw": raw(score_body(((10, 10), "a"), ((1, 213), "b"))).decode(),
                "fq19": {"removed": [{"index": i, "width": 1, "height": 213, "ratio": 213.0} for i in removed],
                         "dropped_by_lab": list(dropped), "index_map": list(index_map), "untouched_key": "u",
                         "transformed_key": "t"}}

    def test_rows(self):
        lab = {"class": "rerank", "key": "t", "request_raw": raw(score_body(((10, 10), "a"), (None, "b"))).decode()}
        passed = {"outcome": "passed"}
        self.assertEqual(pb.fq19_row("k", [self.audit([1])], [lab], passed, passed)["outcome"], "asserted_deviation")
        self.assertEqual(pb.fq19_row("k", [self.audit([1])], [lab], {"outcome": "failed"}, passed)["outcome"],
                         "failed")
        still = dict(lab, request_raw=raw(score_body(((10, 10), "a"), ((1, 213), "b"))).decode())
        self.assertEqual(pb.fq19_row("k", [self.audit([1])], [still], passed, passed)["outcome"], "failed")
        self.assertEqual(pb.fq19_row("k", [self.audit([1], dropped=[1], index_map=(0, None))], [lab], passed,
                                     passed)["outcome"], "incomparable")
        self.assertEqual(pb.fq19_row("k", [], [lab], passed, passed)["outcome"], "unexercised")
        self.assertEqual(pb.fq19_row("k", [dict(self.audit([1]), source="upstream")], [lab], passed, passed)["outcome"],
                         "failed")

    def test_an_incomparable_case_counts_against_the_verdict(self):
        rows = [{"case": "k", "outcome": "incomparable"}, {"case": "j", "outcome": "asserted_deviation"}]
        self.assertEqual(drv.prodbug_deviation_row("F-Q-19", rows)["outcome"], "incomparable")
        self.assertEqual(drv.prodbug_deviation_row("F-Q-19", rows[1:])["outcome"], "asserted_deviation")
        self.assertEqual(drv.prodbug_deviation_row("F-Q-19", [])["outcome"], "unexercised")


def resp(*chunks):
    return {"http": 200, "body": {"code": 0, "data": {"chunks": list(chunks)}}}


class Fq20RowTests(unittest.TestCase):
    lab = resp({"id": "c1", "content_with_weight": " give tea ", "highlight": "<em>give</em> tea"})
    prod = resp({"id": "c1", "content_with_weight": " give tea ", "highlight": "give tea"})
    d_row = {"outcome": "failed", "diffs": [{"field": "chunks[0].highlight"}]}

    def recompute(self, ok=True, lab="<em>give</em> tea", prod="give tea"):
        return {"seed_probe_ok": ok, "chunks": {"c1": {"lab": lab, "prod": prod}}, "diagnostics": {"only_lab": []}}

    def test_f20_1_a_reproduced_difference_is_reclassified(self):
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, self.prod, self.recompute())["outcome"],
                         "asserted_deviation")

    def test_f20_2_an_unexplained_difference_fails(self):
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, self.prod, self.recompute(lab="give tea"))["outcome"],
                         "failed")

    def test_f20_3_a_content_difference_fails(self):
        other = resp(dict(self.prod["body"]["data"]["chunks"][0], content_with_weight=" give tea! "))
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, other, self.recompute())["outcome"], "failed")

    def test_f20_4_a_seed_probe_mismatch_fails(self):
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, self.prod, self.recompute(ok=False))["outcome"],
                         "failed")

    def test_f20_5_a_non_highlight_difference_fails(self):
        row = dict(self.d_row, diffs=[{"field": "chunks[0].highlight"}, {"field": "chunk ids"}])
        self.assertEqual(pb.fq20_row("k", row, self.lab, self.prod, self.recompute())["outcome"], "failed")

    def test_f20_6_diagnostics_alone_never_pass(self):
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, self.prod, {"diagnostics": {"only_lab": ["give"]},
                                                                            "seed_probe_ok": True})["outcome"],
                         "failed")
        self.assertEqual(pb.fq20_row("k", self.d_row, self.lab, self.prod, None)["outcome"], "failed")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t"] + list(args), check=True,
                          capture_output=True).stdout


class OracleTests(unittest.TestCase):
    def make_repo(self):
        repo = tempfile.mkdtemp(prefix="oracle-repo-")
        self.addCleanup(shutil.rmtree, repo, True)
        side = os.path.join(repo, "vision_sidecar")
        vendor = os.path.join(side, "vendor")
        os.makedirs(os.path.join(vendor, "rag"))
        os.makedirs(os.path.join(side, "harness"))
        files = {"rag/__init__.py": b"", "rag/a.py": b"X = 1\n", "rag/b.py": b"from rag import a\n"}
        for name, blob in files.items():
            with open(os.path.join(vendor, name), "wb") as stream:
                stream.write(blob)
        with open(os.path.join(side, "harness", "h.py"), "w") as stream:
            stream.write("OLD = 1\n")
        manifest = {"files": {n: {"sha256": vendor_tool.sha(b), "bytes": len(b), "dirty": False}
                              for n, b in files.items()},
                    "dependencies": vendor_tool.dependencies(vendor_tool.Path(vendor), sorted(files))}
        with open(os.path.join(side, "manifest.json"), "w") as stream:
            stream.write(vendor_tool.render_manifest(manifest))
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "fork")
        with open(os.path.join(vendor, "rag", "a.py"), "wb") as stream:
            stream.write(b"X = 2  # lab fix\n")
        new = vendor_tool.record_lab_changes(vendor_tool.Path(vendor), manifest,
                                             {"rag/a.py": {"reason": "r", "register": ["PB-0"], "plan": "p"}})
        with open(os.path.join(side, "manifest.json"), "w") as stream:
            stream.write(vendor_tool.render_manifest(new))
        with open(os.path.join(side, "harness", "h.py"), "w") as stream:
            stream.write("NEW = 1\n")
        os.makedirs(os.path.join(vendor, "rag", "__pycache__"))
        with open(os.path.join(vendor, "rag", "__pycache__", "a.cpython-310.pyc"), "wb") as stream:
            stream.write(b"ignored")
        return repo

    def test_the_oracle_is_the_current_tree_with_the_fork_blobs(self):
        repo = self.make_repo()
        out = tempfile.mkdtemp(prefix="oracle-out-")
        self.addCleanup(shutil.rmtree, out, True)
        tree, record = pb.materialise_oracle(repo, out)
        self.assertEqual(record["restored"], ["rag/a.py"])
        live = os.path.join(repo, "vision_sidecar")
        differ = []
        for rel in pb.tracked_files(repo, "vision_sidecar"):
            rel = rel[len("vision_sidecar/"):]
            with open(os.path.join(live, rel), "rb") as a, open(os.path.join(tree, rel), "rb") as b:
                if a.read() != b.read():
                    differ.append(rel)
        self.assertEqual(sorted(differ), ["manifest.json", "vendor/rag/a.py"])
        with open(os.path.join(tree, "vendor", "rag", "a.py"), "rb") as stream:
            self.assertEqual(stream.read(), b"X = 1\n")
        with open(os.path.join(tree, "harness", "h.py")) as stream:
            self.assertEqual(stream.read(), "NEW = 1\n")
        self.assertFalse(os.path.exists(os.path.join(tree, "vendor", "rag", "__pycache__")))
        manifest = json.load(open(os.path.join(tree, "manifest.json")))
        self.assertFalse(any(e.get("lab_change") for e in manifest["files"].values()))
        self.assertTrue(vendor_tool.verify(vendor_tool.Path(os.path.join(tree, "vendor")), manifest)["verified"])

    def test_a_later_edit_of_any_copied_file_is_never_served_stale(self):
        repo = self.make_repo()
        out = tempfile.mkdtemp(prefix="oracle-out-")
        self.addCleanup(shutil.rmtree, out, True)
        tree1, rec1 = pb.materialise_oracle(repo, out)
        with open(os.path.join(repo, "vision_sidecar", "harness", "h.py"), "w") as stream:
            stream.write("NEWER = 1\n")
        tree2, rec2 = pb.materialise_oracle(repo, out)
        self.assertNotEqual(rec1["tree_sha256"], rec2["tree_sha256"])
        self.assertNotEqual(tree1, tree2)
        with open(os.path.join(tree2, "harness", "h.py")) as stream:
            self.assertEqual(stream.read(), "NEWER = 1\n")
        # an altered tree under the same key is rebuilt, never mounted as it is
        with open(os.path.join(tree2, "harness", "h.py"), "w") as stream:
            stream.write("TAMPERED = 1\n")
        tree3, rec3 = pb.materialise_oracle(repo, out)
        self.assertEqual((tree3, rec3["tree_sha256"]), (tree2, rec2["tree_sha256"]))
        with open(os.path.join(tree3, "harness", "h.py")) as stream:
            self.assertEqual(stream.read(), "NEWER = 1\n")

    def test_a_manifest_metadata_change_is_never_served_stale(self):
        # re-review F1: a change of the manifest's other fields alone (source_head) yields another tree, and an
        # oracle manifest altered under the same key is rebuilt
        repo = self.make_repo()
        out = tempfile.mkdtemp(prefix="oracle-out-")
        self.addCleanup(shutil.rmtree, out, True)
        tree1, rec1 = pb.materialise_oracle(repo, out)
        path = os.path.join(repo, "vision_sidecar", "manifest.json")
        manifest = json.load(open(path))
        manifest["source_head"] = "f" * 40
        with open(path, "w") as stream:
            stream.write(vendor_tool.render_manifest(manifest))
        tree2, rec2 = pb.materialise_oracle(repo, out)
        self.assertNotEqual((tree1, rec1["tree_sha256"]), (tree2, rec2["tree_sha256"]))
        self.assertEqual(json.load(open(os.path.join(tree2, "manifest.json")))["source_head"], "f" * 40)
        stale = json.load(open(os.path.join(tree2, "manifest.json")))
        stale["source_head"] = "0" * 40
        with open(os.path.join(tree2, "manifest.json"), "w") as stream:
            stream.write(vendor_tool.render_manifest(stale))
        tree3, rec3 = pb.materialise_oracle(repo, out)
        self.assertEqual(tree3, tree2)
        self.assertEqual(json.load(open(os.path.join(tree3, "manifest.json")))["source_head"], "f" * 40)

    def test_a_missing_fork_blob_refuses(self):
        repo = self.make_repo()
        path = os.path.join(repo, "vision_sidecar", "manifest.json")
        manifest = json.load(open(path))
        manifest["files"]["rag/a.py"]["lab_change"]["fork_sha256"] = "0" * 64
        with open(path, "w") as stream:
            stream.write(vendor_tool.render_manifest(manifest))
        out = tempfile.mkdtemp(prefix="oracle-out-")
        self.addCleanup(shutil.rmtree, out, True)
        with self.assertRaisesRegex(ValueError, "no committed blob"):
            pb.materialise_oracle(repo, out)

    def test_the_production_harness_mounts_the_oracle_with_the_seed(self):
        h = drv.Harness("n", "/tmp", {}, {})
        h.sidecar, h.hash_seed = "/oracle/tree", 1234
        cmd = h.command()
        mounts = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-v"]
        self.assertIn("/oracle/tree:/sidecar:ro", mounts)
        self.assertIn("/oracle/tree/vendor/rag/prompts:/lab-assets/rag/prompts:ro", mounts)
        self.assertIn("/oracle/tree/vendor/conf:/lab-assets/conf:ro", mounts)
        self.assertFalse([m for m in mounts if m.startswith(drv.SIDECAR_DIR + ":")])
        self.assertEqual(cmd[cmd.index("-e") + 1], "PYTHONHASHSEED=1234")


class SeedTests(unittest.TestCase):
    def test_the_startup_record_carries_the_seed_probe(self):
        class Ro:
            def mode(self, m):
                pass

            def begin(self, case):
                return {}

            def end(self, case):
                return {"summary": {}, "process": {}}

        class FakeHarness:
            def start(self):
                return {"ready": True, "seed_probe": 77, "counters": {}}
        out = tempfile.mkdtemp(prefix="seed-")
        self.addCleanup(shutil.rmtree, out, True)
        self.assertEqual(drv.run_startup(Ro(), {}, FakeHarness(), out)["seed_probe"], 77)

    def test_the_harness_ready_frame_reports_the_seed_probe(self):
        source = open(os.path.join(HERE, "harness", "q1e_prod_retrieval.py")).read()
        self.assertIn('"seed_probe": hash(SEED_PROBE_TEXT)', source)
        self.assertIn('SEED_PROBE_TEXT = "q1e-seed-probe"', source)


class P4ResultTests(unittest.TestCase):
    def block(self, t4l, t4p):
        rundir = tempfile.mkdtemp(prefix="p4-")
        self.addCleanup(shutil.rmtree, rundir, True)
        labels = {k: "" for k in drv.BLOCK_KINDS}
        labels.update(T4L=t4l, T4P=t4p)
        block = {"labels": labels, "rundir": rundir, "name": "b", "run": "r", "cases": []}
        windowed = os.path.join(rundir, "p4_%s" % t4l.lower(), "result.p4.json")
        os.makedirs(os.path.dirname(windowed), exist_ok=True)
        with open(windowed, "w") as stream:
            json.dump({"prod": {"hash_seed": 1, "seed_probe": 10, "oracle": {"path": "/oracle/w"}}}, stream)
        rerun = os.path.join(rundir, "p4_%s" % t4p.lower(), "prod", "result.p4.json")
        os.makedirs(os.path.dirname(rerun), exist_ok=True)
        with open(rerun, "w") as stream:
            json.dump({"hash_seed": 2, "seed_probe": 20, "oracle": {"path": "/oracle/r"}}, stream)
        return block

    def test_a_split_label_reads_the_prod_rerun(self):
        job = drv.fq20_job(self.block("A", "B"), [])
        self.assertEqual((job["seed"], job["seed_probe"], job["prod_tree_host"]), (2, 20, "/oracle/r"))
        self.assertTrue(job["p4_result"].endswith(os.path.join("p4_b", "prod", "result.p4.json")))

    def test_one_label_reads_the_windowed_prod_side(self):
        job = drv.fq20_job(self.block("A", "A"), [])
        self.assertEqual((job["seed"], job["seed_probe"], job["prod_tree_host"]), (1, 10, "/oracle/w"))


class DataGateTests(unittest.TestCase):
    m = {"selection": {"datasets": [{"name": "TCM", "id": "kb1", "doc_ids": []}]}}

    def test_counts_use_the_clause_on_both_sides(self):
        seen = []
        counts = gates.fq21_counts(self.m, prod_count=lambda f: seen.append(f) or 7, lab_counts=lambda r: [7])
        self.assertEqual(counts, {"TCM": {"prod": 7, "lab": 7}})
        self.assertIn(CLAUSE, seen[0]["must"])

    def test_classify_finds_what_the_clause_misses(self):
        points = [("p1", {"content_with_weight": ""}), ("p2", {"content_with_weight": "\n</td>\n</tr></table>"}),
                  ("p3", {"content_with_weight": "  \n"}), ("p4", {"content_with_weight": "", "question_kwd": ["q"]}),
                  ("p5", {"content_with_weight": "text"}), ("p6", {"content_with_weight": "", "artifact_label": "Fig"})]
        self.assertEqual(gates.fq21_classify(points), {"none_unmatched": ["p2", "p3"], "whitespace": 1,
                                                      "empty_with_text_inputs": 2})

    def test_a_changed_count_between_phases_is_reported(self):
        side = {"documents": {}, "counters": {}, "universe": {}, "graph": {}, "active_tasks": 0, "fq21": {"TCM": 7}}
        before = {"prod": side, "lab": side}
        after = {"prod": dict(side, fq21={"TCM": 8}), "lab": side}
        self.assertEqual(gates.before_after(before, before), [])
        self.assertTrue([p for p in gates.before_after(before, after) if "fq21" in p])

    def test_the_none_test_is_the_vendored_chunk_embedding_text(self):
        # questions-else-content: [""] joins to "" and falls back to the content (fix round 1, R5)
        self.assertFalse(gates.embeds_as_none({"question_kwd": [""], "content_with_weight": "text"}))
        self.assertTrue(gates.embeds_as_none({"question_kwd": [""], "content_with_weight": ""}))
        # a markup-only label strips to nothing: the row embeds as "None"
        self.assertTrue(gates.embeds_as_none({"artifact_label": "</td>", "content_with_weight": ""}))
        self.assertFalse(gates.embeds_as_none({"artifact_label": "Figure 1", "content_with_weight": ""}))

    def test_a_new_missed_row_stops_the_run_even_when_both_sides_agree(self):
        known = {"TCM": ["330c12bd"]}
        same = lambda ids: {"TCM": {"prod": {"none_unmatched": ids}, "lab": {"none_unmatched": ids}}}  # noqa: E731
        self.assertEqual(gates.fq21_problems({}, same(["330c12bd"]), known), [])
        problems = gates.fq21_problems({}, same(["330c12bd", "new-id"]), known)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("new-id" in p and "for review" in p for p in problems))
        recorded = gates.fq21_baseline()
        self.assertEqual(recorded["TCM"], ["330c12bd-3870-5bf2-bd61-415bb38584fb"])
        self.assertEqual((recorded["music"], recorded["Psychology"]), ([], []))

    def test_unequal_sides_stop_the_run(self):
        self.assertEqual(gates.fq21_problems({"TCM": {"prod": 1, "lab": 1}}, {"TCM": {"prod": {"a": 1},
                                                                               "lab": {"a": 1}}}, {}), [])
        self.assertTrue(gates.fq21_problems({"TCM": {"prod": 2, "lab": 1}}))
        # the inequality alone (x is in the baseline, so only prod != lab can report it)
        self.assertTrue(gates.fq21_problems({}, {"TCM": {"prod": {"none_unmatched": ["x"]},
                                                         "lab": {"none_unmatched": []}}}, {"TCM": ["x"]}))


class ClauseFixtureTests(unittest.TestCase):
    def test_the_harness_clause_is_the_shared_fixture_and_the_bound_is_the_vendored_one(self):
        with open(os.path.join(HERE, "testdata", "fq21_unembedded_clause.json")) as stream:
            self.assertEqual(json.loads(stream.read()), CLAUSE)
        source = open(os.path.join(HERE, "vendor", "rag", "llm", "rerank_model.py")).read()
        self.assertIn("QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = %d\n" % qc.FQ19_BOUND, source)


if __name__ == "__main__":
    unittest.main()
