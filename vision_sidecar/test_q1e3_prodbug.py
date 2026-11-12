"""The comparison rules for the three lab fixes after Gate Q1-e3 (q1e3_prodbug_fix_plan.md v3; production bug register
PB-1..PB-3): PB-3 remedy B (fq21_remedy_b_h_design.md pins N1-N9: gate (a) without normalisation, downstream_pb3_s16,
the PB-3 row, the data gates, gate (b) and its boundary rule, the production proxy's exclusion and its guards, the
selection identity and predicate); the F-Q-19 replay transform, P2 exemption and row; the F-Q-20 row; the production
oracle tree; the seed pin.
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
FILTER = {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}, {"key": "doc_id", "match": {"any": ["d1"]}}],
          "must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}
SEL_IDS = ["00000000-0000-5000-8000-00000000000a", "00000000-0000-5000-8000-00000000000b"]


def text(flt=FILTER, limit=1024):
    return {"limit": limit, "query": {"fusion": "rrf"}, "with_payload": True, "prefetch": [
        {"filter": flt, "limit": limit, "query": [0.1, 0.2], "score_threshold": 0.2, "using": "dense"},
        {"filter": flt, "limit": limit, "query": {"indices": [1], "values": [1.0]}, "using": "sparse"}]}


def dense_stage(flt=FILTER, limit=1024):
    """A promoted text_dense stage body, as P3 sends it."""
    return {"query": [0.1, 0.2], "using": "dense", "filter": copy.deepcopy(flt), "score_threshold": 0.2,
            "limit": limit, "with_payload": False, "with_vector": False}


def scroll(flt=FILTER):
    return {"filter": flt, "limit": 256, "with_payload": True, "with_vector": False}


def entry(path, body, response=None, status=200, seq=0):
    canonical = qc.canonical_body(json.dumps(body).encode())
    return {"method": "POST", "path": path, "request": canonical, "status": status, "seq": seq, "query": "",
            "key": qc.request_key("", "POST", path, "", canonical), "occurrence": 1, "class": "qdrant",
            "content_type": "application/json", "response": json.dumps(response) if response is not None else ""}


def answer(*payloads, ids=None):
    """A points/query answer; a payload of None is a point without payload."""
    points = []
    for i, p in enumerate(payloads):
        point = {"id": ids[i] if ids else "p%d" % i, "score": 0.5}
        if p is not None:
            point["payload"] = p
        points.append(point)
    return {"result": {"points": points}, "status": "ok"}


EMPTY = {"content_with_weight": "", "content_ltks": "", "kb_id": "kb", "doc_id": "d1"}
MARKUP = {"content_with_weight": "\n</td>\n</tr></table>", "content_ltks": "", "kb_id": "kb", "doc_id": "d1"}
NONCHUNK = {"content_with_weight": "", "kb_id": "kb", "doc_id": "d1"}          # no content_ltks: not a chunk row
TEXTY = {"content_with_weight": "real text", "content_ltks": "real text", "kb_id": "kb", "doc_id": "d1"}


def sent(path, body, ids=SEL_IDS, side="prod", tamper=None):
    """A P3 entry as the proxies record it: the untouched request, and the forwarded `transformed` body (production:
    the exclusion, then exact; the lab: exact only); `tamper` edits the forwarded body afterwards."""
    import q1e_qdrant_proxy as qp
    e = entry(path, body)
    out, nodes = pb.pb3_exclusion(path, body, ids) if side == "prod" else (body, [])
    out = qp.exact_body(out)
    if tamper:
        tamper(out)
    e["transformed"] = qc.canonical_body(json.dumps(out).encode())
    if side == "prod":
        e["pb3_exclusion"] = {"selection_sha256": "s", "nodes": nodes, "ids": len(ids)}
    return e


def selection_bytes(rows, predicate="a" * 64):
    return json.dumps({"collection": drv.TEXT_COLLECTION, "generated_at": "2026-10-17T00:00:00Z",
                       "predicate_source": {"path": "/w/string_utils.py", "sha256": predicate}, "rows": rows,
                       "sha256": pb.selection_sha256(rows, predicate)}).encode()


def selection_rows(kb_ids=("kb", "kb")):
    return [{"kb_id": kb, "doc_id": "d1", "id": "c%d" % i, "storage_id": sid,
             "evidence_sha256": pb.evidence_sha256(EMPTY)} for i, (sid, kb) in enumerate(zip(SEL_IDS, kb_ids))]


SELECTION = pb.pb3_selection_parse(selection_bytes(selection_rows()))
# the proxy's selection spans two datasets, so a kb-scoped exclusion would differ from the whole one (M80)
PROXY_SELECTION = pb.pb3_selection_parse(selection_bytes(selection_rows(("kb", "kb9"))))


# ================================================================================================ PB-3 (remedy B)
class Pb3GateATests(unittest.TestCase):
    def test_n1a_equal_bodies_pass_and_an_extra_must_not_member_fails(self):
        self.assertEqual(drv.gate_a_qdrant([entry(TP, text())], [entry(TP, text())])["outcome"], "passed")
        clause = {"key": "content_with_weight", "match": {"value": ""}}
        lab = text(dict(FILTER, must_not=FILTER["must_not"] + [clause]))
        row = drv.gate_a_qdrant([entry(TP, lab)], [entry(TP, text())])
        self.assertEqual(row["outcome"], "failed")
        self.assertTrue(row["differing_pairs"][0]["inputs_equal"])
        self.assertNotIn("fq21", row)

    def test_n1b_f_keeps_the_lab_keys(self):
        lab = [entry(TP, text(), answer(TEXTY)), entry(SCROLL, scroll(), seq=1)]
        out, record = drv.derive_filtered(lab, {"lab": {}})
        self.assertEqual([e["key"] for e in out], [e["key"] for e in lab])
        self.assertEqual([e["response"] for e in out], [e["response"] for e in lab])
        self.assertNotIn("fq21", record)


class S16Tests(unittest.TestCase):
    def sides(self, prod_payloads=(EMPTY, EMPTY), lab_points=(), s16_filter=FILTER, second=False, extra=None):
        lab = [entry(TP, text(), answer(*lab_points)), entry(SCROLL, scroll(s16_filter), answer(TEXTY), seq=1)]
        if second:
            lab.append(entry(SCROLL, scroll(s16_filter), answer(TEXTY), seq=2))
        prod = [entry(TP, text(), answer(*prod_payloads))]
        if extra:
            lab.append(entry(SCROLL, extra[0], seq=len(lab)))
            prod.append(entry(SCROLL, extra[1], seq=1))
        return lab, prod

    def test_n2a_a_bound_lab_only_document_scroll_is_downstream(self):
        row = drv.gate_a_qdrant(*self.sides())
        self.assertEqual(row["outcome"], "downstream")
        s16 = [p for p in row["differing_pairs"] if p["attribution"] == "downstream_pb3_s16"]
        self.assertEqual(len(s16), 1)
        self.assertEqual((s16[0]["trigger_lab_index"], s16[0]["prod_points"]), (0, 2))

    def test_n2a_a_markup_only_production_row_qualifies(self):
        self.assertEqual(drv.gate_a_qdrant(*self.sides(prod_payloads=(MARKUP, EMPTY)))["outcome"], "downstream")

    def test_n2b_variants_fail(self):
        narrower = dict(FILTER, must=[FILTER["must"][0], {"key": "doc_id", "match": {"any": ["d2"]}}])
        dropped = dict(FILTER, must_not=[])
        for name, kwargs in (("production answered a row with evidence text", {"prod_payloads": (EMPTY, TEXTY)}),
                             ("production answered a non-chunk row", {"prod_payloads": (EMPTY, NONCHUNK)}),
                             ("production answered a point without payload", {"prod_payloads": (EMPTY, None)}),
                             ("the lab answered points", {"lab_points": (TEXTY,)}),
                             ("a narrower document set", {"s16_filter": narrower}),
                             ("a dropped exclusion", {"s16_filter": dropped}),
                             ("a second scroll for one query", {"second": True}),
                             ("production answered nothing", {"prod_payloads": ()})):
            row = drv.gate_a_qdrant(*self.sides(**kwargs))
            self.assertEqual(row["outcome"], "failed", name)
        lab, prod = self.sides()
        self.assertEqual(drv.gate_a_qdrant(prod, lab)["outcome"], "failed")   # production-only S16

    def test_n2a_the_scroll_leaves_before_positional_pairing(self):
        # a second, downstream-different scroll: the S16 must not be paired with it (v3 V2-6)
        lab_extra = {"filter": {"must": [{"key": "id", "match": {"any": ["x-lab"]}}]}, "limit": 256}
        prod_extra = {"filter": {"must": [{"key": "id", "match": {"any": ["x-prod"]}}]}, "limit": 256}
        lab, prod = self.sides(extra=(lab_extra, prod_extra))
        pairs = drv.gate_a_qdrant(lab, prod)["differing_pairs"]
        self.assertEqual([p["attribution"] for p in pairs if p.get("lab_index") == 1], ["downstream_pb3_s16"])
        other = [p for p in pairs if p.get("lab_index") == 2]
        self.assertEqual((other[0]["prod_index"], other[0]["attribution"] != "downstream_pb3_s16"), (1, True))

    def test_n2a_aggregation_counts_the_s16_as_downstream(self):
        self.assertEqual(drv.gate_a_qdrant(*self.sides())["outcome"], "downstream")
        lab, prod = self.sides()
        a_row = drv.gate_a_qdrant(lab, prod)
        key = lab[1]["key"]
        flag = lambda p1, k=key: {"flag": "count", "call": "POST " + SCROLL, "p1": p1, "p2": 0, "key": k}  # noqa
        label = lambda f, row=a_row: drv.v3_explained({"id": "k"}, [f], [], row, [])[0]["label"]  # noqa
        self.assertEqual(label(flag(1)), "pb3_s16")
        self.assertEqual(label(flag(1), {"differing_pairs": []}), "unexplained")
        # another scroll on the same path, or more extra calls than attributed scrolls, stay unexplained; the
        # attributed S16 path never explains them as a body difference
        self.assertEqual(label(flag(1, "another-key")), "unexplained")
        self.assertEqual(label(flag(2)), "unexplained")

    def test_v3_counts_compare_the_keys_as_recorded(self):
        occ = lambda e: {"summary": {"occurrences": [{"key": e["key"], "source": "upstream", "method": "POST",  # noqa
                                                      "path": TP, "status": 200}]}}
        self.assertEqual(drv.v3_flags(occ(entry(TP, text())), occ(entry(TP, text()))), [])
        self.assertTrue(drv.v3_flags(occ(entry(TP, text(limit=5))), occ(entry(TP, text()))))


class Pb3RowTests(unittest.TestCase):
    def inputs(self, lab_payloads=(TEXTY,), lab_ids=None, prod_payloads=(TEXTY, EMPTY), t4l_body=None, xp=None,
               xl=None):
        p2 = pb.pb3_answers([entry(TP, text(), answer(*lab_payloads, ids=lab_ids))],
                            [entry(TP, text(), answer(*prod_payloads))], SEL_IDS)
        p4 = pb.pb3_answers([entry(TP, t4l_body or text(), answer(*lab_payloads, ids=lab_ids))],
                            [entry(TP, text(), answer(*lab_payloads, ids=lab_ids))], SEL_IDS)
        xl = xl if xl is not None else [sent(TP, dense_stage(), side="lab")]
        xp = xp if xp is not None else [sent(TP, dense_stage())]
        return p2, p4, pb.pb3_r4(xl, xp, SEL_IDS)

    def test_n3a_exercised_and_clean_is_an_asserted_deviation(self):
        p2, p4, r4 = self.inputs()
        self.assertEqual((p2["prod_unevidenced"], r4["excluded"], r4["problems"]), (1, 1, []))     # R3, R4
        self.assertEqual(pb.fq21_row("k", p2, p4, r4)["outcome"], "asserted_deviation")

    def test_n3_r1_different_p4_text_bodies_fail(self):
        self.assertEqual(pb.fq21_row("k", *self.inputs(t4l_body=text(limit=5)))["outcome"], "failed")

    def test_n3c_a_lab_answer_holding_such_a_row_fails(self):
        self.assertEqual(pb.fq21_row("k", *self.inputs(lab_payloads=(EMPTY,)))["outcome"], "failed")
        # a selected id answered without payload
        self.assertEqual(pb.fq21_row("k", *self.inputs(lab_payloads=(None,), lab_ids=[SEL_IDS[0]]))["outcome"],
                         "failed")
        # an older run: production was sent the lab's body without the exclusion
        self.assertEqual(pb.fq21_row("k", *self.inputs(xp=[sent(TP, dense_stage(), side="lab")]))["outcome"], "failed")

    def test_n3d_r4_recomputes_every_forwarded_body(self):
        other = lambda b: b["filter"]["must_not"][-1].update(has_id=SEL_IDS[:1])  # noqa: E731
        self.assertEqual(pb.fq21_row("k", *self.inputs(xp=[sent(TP, dense_stage(), tamper=other)]))["outcome"],
                         "failed")
        self.assertEqual(pb.fq21_row("k", *self.inputs(xl=[sent(TP, dense_stage())]))["outcome"], "failed")
        self.assertIn("no PB-3 selection", pb.pb3_r4([], [sent(TP, dense_stage())], None)["problems"][0])

    def test_n3g_a_correct_clause_plus_another_change_fails(self):
        def tamper(body):
            body["limit"] = 5
        row = pb.fq21_row("k", *self.inputs(xp=[sent(TP, dense_stage(), tamper=tamper)]))
        self.assertEqual(row["outcome"], "failed")
        self.assertIn("R4", row["reason"])

    def test_n3e_nothing_exercised_passes(self):
        sparse = {"query": {"indices": [1], "values": [1.0]}, "using": "sparse", "filter": FILTER, "limit": 9}
        p2, p4, r4 = self.inputs(prod_payloads=(TEXTY,), xp=[sent(TP, sparse)], xl=[sent(TP, sparse, side="lab")])
        self.assertEqual(pb.fq21_row("k", p2, p4, r4)["outcome"], "passed")

    def test_n3f_no_p4_text_query_is_unexercised(self):
        self.assertEqual(pb.fq21_row("k", None, None, None)["outcome"], "unexercised")
        none = {"text_queries": 0, "prod_text_queries": 0, "text_queries_equal": True, "lab_unevidenced": []}
        self.assertEqual(pb.fq21_row("k", None, none, {"problems": []})["outcome"], "unexercised")
        prod_only = dict(none, prod_text_queries=1, text_queries_equal=False)
        row = pb.fq21_row("k", None, prod_only, {"problems": []})
        self.assertEqual(row["outcome"], "failed")
        self.assertIn("R1", row["reason"])


def stage_entries(stage, pa, pb_, ids=SEL_IDS):
    """XL/XP entries answering one P3 stage with the given (id, score) lists."""
    resp = lambda pts: {"result": {"points": [{"id": i, "score": s} for i, s in pts]}, "status": "ok"}  # noqa
    xl = sent(stage["path"], stage["body"], side="lab")
    xp = sent(stage["path"], stage["body"], ids)
    xl["response"], xp["response"] = json.dumps(resp(pa)), json.dumps(resp(pb_))
    return [xl], [xp]


class Pb3GateBTests(unittest.TestCase):
    def stage(self, limit=4):
        stages = drv.extract_stages([entry(TP, text(limit=limit))])
        return next(s for s in stages if s["stage"] == "text_dense")

    def run_bc(self, pa, pb_, limit=4, tie="set", boundary="last_run_at_limit", gate=None):
        st = self.stage(limit)
        if gate:
            st = dict(st, gate=gate)
        xl, xp = stage_entries(st, pa, pb_)
        return drv.gate_bc(xl, xp, [st], tie, boundary)[0]

    def test_n5a_text_dense_needs_exact_ids_and_scores(self):
        same = [("a", 0.9), ("b", 0.8)]
        row = self.run_bc(same, same)
        self.assertEqual(row["outcome"], "passed")
        self.assertEqual(row["pb3_exclusion"]["nodes"], ["$"])
        self.assertEqual(self.run_bc(same, [("a", 0.9), ("c", 0.8)])["outcome"], "failed")
        self.assertEqual(self.run_bc(same, [("a", 0.9), ("b", 0.7)])["outcome"], "failed")

    def test_n5b_routing(self):
        self.assertEqual((drv.STAGE_GATES["text_dense"], drv.STAGE_GATES["text_sparse"]), ("b", "drift"))
        kinds = {s["stage"]: s["gate"] for s in drv.extract_stages([entry(TP, text())])}
        self.assertEqual(kinds, {"text_dense": "b", "text_sparse": "drift"})

    def test_n5c_s14_is_unclassified_drift(self):
        s14 = {"query": [0.1], "using": "dense", "filter": FILTER, "limit": 3, "with_payload": True}
        stages = drv.extract_stages([entry(TP, s14)])
        self.assertEqual([(s["stage"], s["gate"]) for s in stages], [("text_single[dense]", "unclassified")])

    def test_n5d_the_boundary_rule(self):
        head = [("a", 0.9), ("b", 0.8)]
        row = self.run_bc(head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.5), ("e", 0.5)])
        self.assertEqual(row["outcome"], "passed")
        self.assertEqual(row["boundary_tie_members"], {"score": 0.5, "only_lab": ["d"], "only_prod": ["e"]})
        for name, pa, pb_, kw in (
                ("fewer than limit points", head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.5), ("e", 0.5)],
                 {"limit": 5}),
                ("a different last-run score", head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.4), ("e", 0.4)], {}),
                ("a different last-run start", head + [("c", 0.5), ("d", 0.5)],
                 [("a", 0.9), ("b", 0.5), ("c", 0.5), ("e", 0.5)], {}),
                ("an earlier run differs too", [("a", 0.9), ("b", 0.9), ("c", 0.5), ("d", 0.5)],
                 [("a", 0.9), ("x", 0.9), ("c", 0.5), ("e", 0.5)], {}),
                ("the exact tie order", head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.5), ("e", 0.5)],
                 {"tie": "exact"}),
                ("no boundary ruling", head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.5), ("e", 0.5)],
                 {"boundary": None}),
                ("a gate (c) stage", head + [("c", 0.5), ("d", 0.5)], head + [("c", 0.5), ("e", 0.5)],
                 {"gate": "c"})):
            self.assertEqual(self.run_bc(pa, pb_, **kw)["outcome"], "failed", name)


class Pb3ProxyTests(ts.Harness):
    def setUp(self):
        super().setUp()
        self.start(qp_module().build_core(self.root, self.upstream.url, log=self.logs.append,
                                          pb3_selection=PROXY_SELECTION), [""])
        self.port = self.ports[""]

    def forward(self, path, body, cfg=None):
        self.mode({"qdrant": dict({"mode": "record", "write": "XP", "exact": True, "pb3": True}, **(cfg or {}))})
        self.begin("k")
        ts.call(self.port, "POST", path, body)
        self.end("k")
        stored = self.stored("XP", "k")["entries"][-1]
        os.remove(os.path.join(self.root, "XP", "k.json"))
        return json.loads(self.upstream.requests[-1][2]), stored

    def clauses(self, node):
        return [c for c in (node.get("filter") or {}).get("must_not") or [] if "has_id" in c]

    def test_n7a_the_clause_goes_into_the_leafs_own_must_not(self):
        r8 = dict(FILTER, must_not=FILTER["must_not"] + [{"has_id": ["u1"]}])
        out, _ = self.forward(TP, dense_stage(r8))
        self.assertEqual(out["filter"]["must_not"], r8["must_not"] + [{"has_id": SEL_IDS}])   # second member
        self.assertIs(out["params"]["exact"], True)
        out, _ = self.forward(TP, dense_stage(dict(FILTER, must_not=None)))
        self.assertEqual(out["filter"]["must_not"], [{"has_id": SEL_IDS}])
        bare = {k: v for k, v in dense_stage().items() if k != "filter"}
        self.assertEqual(self.forward(TP, bare)[0]["filter"], {"must_not": [{"has_id": SEL_IDS}]})

    def test_n7b_keys_stay_the_untouched_bodys(self):
        body = dense_stage()
        out, stored = self.forward(TP, body)
        self.assertEqual(stored["key"], drv.stage_request_key({"path": TP, "body": body}))
        self.assertEqual(stored["key"], entry(TP, body)["key"])
        self.assertEqual(json.loads(stored["request"]), body)
        self.assertEqual(json.loads(stored["transformed"]), out)
        self.assertEqual(stored["pb3_exclusion"]["nodes"], ["$"])
        # the same core without pb3 in the mode: the exact copy only
        out, stored = self.forward(TP, body, {"pb3": False})
        self.assertEqual(out, qp_module().exact_body(body))
        self.assertNotIn("pb3_exclusion", stored)

    def test_n7c_every_kb_scope_gets_the_whole_selection(self):
        scopes = {"one kb": {"must": [{"key": "kb_id", "match": {"any": ["kb"]}}]},
                  "three kbs": {"must": [{"key": "kb_id", "match": {"any": ["kb", "kb2", "kb3"]}}]},
                  "match.value": {"must": [{"key": "kb_id", "match": {"value": "kb2"}}]},
                  "no kb": {"must": [{"key": "doc_id", "match": {"any": ["d1"]}}]},
                  "a kb without selected rows": {"must": [{"key": "kb_id", "match": {"any": ["none"]}}]}}
        for name, flt in scopes.items():
            out, _ = self.forward(TP, dense_stage(flt))
            self.assertEqual(self.clauses(out), [{"has_id": SEL_IDS}], name)

    def test_n7e_a_fusion_body_touches_only_the_dense_prefetch_and_s14_gets_it(self):
        body = dict(text(), filter={"must": [{"key": "kb_id", "match": {"any": ["kb"]}}]})
        out, stored = self.forward(TP, body)
        self.assertEqual(self.clauses(out["prefetch"][0]), [{"has_id": SEL_IDS}])
        self.assertEqual(self.clauses(out["prefetch"][1]), [])
        self.assertEqual(out["filter"], body["filter"])
        self.assertEqual(stored["pb3_exclusion"]["nodes"], ["$.prefetch[0]"])
        s14 = {"query": [0.1], "using": "dense", "filter": FILTER, "limit": 3, "with_payload": True}
        self.assertEqual(self.clauses(self.forward(TP, s14)[0]), [{"has_id": SEL_IDS}])

    def test_n7g_other_bodies_are_untouched(self):
        exact = qp_module().exact_body
        for name, path, body in (
                ("sparse", TP, {"query": {"indices": [1], "values": [1.0]}, "using": "sparse", "filter": FILTER}),
                ("text_lexical", TP, {"query": {"indices": [1], "values": [1.0]}, "using": "text_lexical",
                                      "filter": FILTER}),
                ("vision", VP, dict(dense_stage(), using="vision_dense")),
                ("meta collection", "/collections/ragflow_doc_meta_t/points/query", dense_stage())):
            self.assertEqual(self.forward(path, body)[0], exact(body), name)
        self.mode({"qdrant": {"mode": "record", "write": "XP", "exact": True, "pb3": True}})
        self.begin("k")
        ts.call(self.port, "POST", SCROLL, scroll())
        ts.call(self.port, "POST", "/collections/ragflow_t/points", {"ids": ["x"]})
        self.end("k")
        self.assertEqual([json.loads(r[2]) for r in self.upstream.requests[-2:]], [scroll(), {"ids": ["x"]}])

    def test_n9b_pb3_is_only_for_qdrant_record_with_exact(self):
        for cfg in ({"mode": "record", "write": "XP", "exact": False, "pb3": True},
                    {"mode": "pass", "exact": True, "pb3": True},
                    {"mode": "replay", "read": "XP", "exact": True, "pb3": True}):
            status, _ = self.ctl("PUT", "/_q1e/mode", {"qdrant": cfg})
            self.assertEqual(status, 409, cfg)
        with self.assertRaises(ValueError):
            qc.validate_config({"rerank": {"mode": "record", "write": "X", "exact": True, "pb3": True}}, ("rerank",),
                               True)


class Pb3LabProxyTests(ts.Harness):
    def test_n9a_a_proxy_without_a_selection_refuses_pb3(self):
        self.start(qp_module().build_core(self.root, self.upstream.url, log=self.logs.append), [""])
        status, answer_ = self.ctl("PUT", "/_q1e/mode", {"qdrant": {"mode": "record", "write": "XL", "exact": True,
                                                                     "pb3": True}})
        self.assertEqual(status, 409, answer_)
        self.assertIn("selection", answer_["error"])

    def test_n9c_serve_refuses_a_selection_whose_sha256_differs(self):
        path = os.path.join(self.root, "sel.json")
        with open(path, "wb") as stream:
            stream.write(selection_bytes(selection_rows()))
        umask = os.umask(0o022)
        os.umask(umask)
        with mock.patch.object(qc, "serve", side_effect=AssertionError("must not serve")):
            try:
                rc = qp_module().main(["serve", "--listen", "127.0.0.1:0", "--upstream", self.upstream.url, "--control",
                                       "0", "--stores", self.root, "--pb3-selection", path, "--pb3-sha256", "0" * 64])
            finally:
                os.umask(umask)
        self.assertEqual(rc, 2)

    def test_n9d_p3_sets_pb3_only_on_production(self):
        block = {"labels": {"XL": "MX", "XP": "MX"}, "run": "r1"}
        lab, prod = drv.p3_modes(block)
        self.assertNotIn("pb3", lab["proxy"]["qdrant"])
        self.assertEqual((prod["ro"]["qdrant"]["pb3"], prod["ro"]["qdrant"]["exact"]), (True, True))


def qp_module():
    import q1e_qdrant_proxy as qp
    return qp


def go_constants(path):
    """The Go golden's string constants (raw strings joined by +) and its digest map."""
    import re
    source = open(path, encoding="utf-8").read()
    consts = {}
    for name in ("payloadC1", "payloadC2", "payloadC3", "testSelection"):
        m = re.search(r"\b%s\s*=\s*((?:`[^`]*`\s*\+?\s*)+)" % name, source)
        consts[name] = "".join(re.findall(r"`([^`]*)`", m.group(1)))
    digests = dict(re.findall(r"(payloadC\d): \"([0-9a-f]{64})\"", source))
    return consts, digests


class Pb3SelectionTests(unittest.TestCase):
    GO = os.path.join(os.path.dirname(HERE), "internal", "forkquery", "labdata", "textvectors_test.go")

    def test_n8a_the_digests_reproduce_the_go_golden(self):
        consts, digests = go_constants(self.GO)
        self.assertEqual(len(digests), 3)
        for name, want in digests.items():
            self.assertEqual(pb.evidence_sha256(json.loads(consts[name])), want, name)
        sel = pb.pb3_selection_parse(consts["testSelection"].encode())
        self.assertEqual(sel["doc"]["sha256"], "02064c4de6ffdd22b45364dac69cfd492f8895fd196f5ea5ae2856982134168f")

    def test_n8b_a_bad_selection_refuses(self):
        rows = selection_rows()
        good = json.loads(selection_bytes(rows))
        for name, doc in (("self-digest", dict(good, sha256="1" * 64)),
                          ("extra key", dict(good, by_kb={})),
                          ("descending ids", dict(good, rows=rows[::-1],
                                                  sha256=pb.selection_sha256(rows[::-1], "a" * 64))),
                          ("row field", dict(good, rows=[dict(rows[0], extra="x")]))):
            with self.assertRaises(pb.SelectionError, msg=name):
                pb.pb3_selection_parse(json.dumps(doc).encode())
        tmp = tempfile.mkdtemp(prefix="pb3-sel-")
        try:
            path = os.path.join(tmp, "s.json")
            with open(path, "wb") as stream:
                stream.write(selection_bytes(rows))
            self.assertEqual(pb.pb3_selection_load(path)["ids"], SEL_IDS)
            with self.assertRaises(pb.SelectionError):
                pb.pb3_selection_load(path, "0" * 64)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_n8c_the_predicate_digest_follows_the_predicate_only(self):
        self.assertEqual(pb.pb3_predicate_digest(), pb.PB3_PREDICATE_DIGEST)
        source = open(pb.STRING_UTILS, encoding="utf-8").read()
        tmp = tempfile.mkdtemp(prefix="pb3-pred-")
        try:
            def digest(text):
                path = os.path.join(tmp, "su.py")
                with open(path, "w", encoding="utf-8") as stream:
                    stream.write(text)
                return pb.pb3_predicate_digest(path)
            self.assertEqual(digest(source.replace("def remove_redundant_spaces(txt: str):",
                                                   "def remove_redundant_spaces(txt: str):  # unrelated")),
                             pb.PB3_PREDICATE_DIGEST)
            self.assertNotEqual(digest(source.replace('    return text if text.strip() else ""',
                                                      '    return text if text.strip() else "None"')),
                                pb.PB3_PREDICATE_DIGEST)
            self.assertNotEqual(digest(source.replace('_TAG_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9]*)\\b[^>]*>")',
                                                      '_TAG_RE = re.compile(r"</?([A-Za-z]+)\\b[^>]*>")')),
                                pb.PB3_PREDICATE_DIGEST)
            with self.assertRaises(ValueError):
                digest(source.replace("    return bool(chunk_embedding_text(questions, content, artifact_label))",
                                      "    return bool(chunk_embedding_text(questions, content, artifact_label)) "
                                      "and UNKNOWN_GLOBAL"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_n8d_a_derived_selection_is_the_q6_schema_with_its_causes(self):
        new_sid = "00000000-0000-5000-8000-00000000000c"
        lab = {SEL_IDS[0]: {"kb_id": "kb", "doc_id": "d1", "id": "c0", "evidence_sha256": "1" * 64},   # edited
               new_sid: {"kb_id": "kb", "doc_id": "d1", "id": "c9", "evidence_sha256": "2" * 64}}       # new
        scan = {"TCM": {"lab": {"rows": lab, "bad_questions": [], "whitespace": 0, "blank_questions": 0}}}
        n3 = {"lab": [{"storage_id": SEL_IDS[1], "problem": "missing"}], "prod": []}            # gone
        tmp = tempfile.mkdtemp(prefix="pb3-derive-")
        try:
            out = os.path.join(tmp, "new.json")
            rec = gates.pb3_derive(SELECTION, scan, n3, {"equal": True}, out, now="2026-10-17T00:00:00Z")
            with open(out, "rb") as stream:
                new = pb.pb3_selection_parse(stream.read())
            self.assertEqual(new["ids"], sorted([SEL_IDS[0], new_sid]))
            self.assertEqual(rec["selection_sha256"], new["doc"]["sha256"])
            self.assertEqual({c["storage_id"]: c["cause"] for c in rec["changes"]},
                             {SEL_IDS[0]: "edited", SEL_IDS[1]: "gone", new_sid: "new_row"})
            os.remove(out)
            rec = gates.pb3_derive(SELECTION, scan, n3, {"equal": False}, out, now="2026-10-17T00:00:00Z")
            self.assertEqual({c["cause"] for c in rec["changes"]}, {"predicate"})
            with self.assertRaises(drv.DriverAbort):
                gates.pb3_derive(SELECTION, scan, n3, {"equal": True}, out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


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
        # format 2 at mixed commits: rag/b.py sits at a later fork commit than the base (design pin 19)
        commits = {"rag/__init__.py": "1" * 40, "rag/a.py": "1" * 40, "rag/b.py": "2" * 40}
        manifest = {"format": 2, "source_head": "1" * 40,
                    "files": {n: {"sha256": vendor_tool.sha(b), "bytes": len(b), "commit": commits[n]}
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
        # design pin 19: the restored entry keeps its commit (mixed commits survive), no entry carries dirty
        self.assertEqual({n: e["commit"] for n, e in manifest["files"].items()},
                         {"rag/__init__.py": "1" * 40, "rag/a.py": "1" * 40, "rag/b.py": "2" * 40})
        self.assertFalse(any("dirty" in e for e in manifest["files"].values()))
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


class Pb3DataGateTests(unittest.TestCase):
    m = {"selection": {"datasets": [{"name": "TCM", "id": "kb", "doc_ids": []}]}}

    def side(self, rows=None, bad=()):
        rows = {sid: {"kb_id": "kb", "doc_id": "d1", "id": "c%d" % i, "evidence_sha256": pb.evidence_sha256(EMPTY)}
                for i, sid in enumerate(SEL_IDS)} if rows is None else rows
        return {"rows": rows, "bad_questions": list(bad), "whitespace": 0, "blank_questions": 0}

    def problems(self, prod=None, lab=None, n3=None, predicate=True):
        scan = {"TCM": {"prod": prod or self.side(), "lab": lab or self.side()}}
        return gates.pb3_problems(self.m, SELECTION, scan, n3 or {"prod": [], "lab": []},
                                  {"digest": "d", "equal": predicate})

    def counts(self, **lab):
        return {"TCM": {"prod": {"points": 9, "sel_dense": 2},
                        "lab": dict({"points": 9, "without_dense": 2, "sel_dense": 0, "sel_sparse": 0,
                                     "sel_text_lexical": 0}, **lab)}}

    def test_n4a_equal_sets_pass(self):
        self.assertEqual(self.problems(), [])
        self.assertEqual(gates.pb3_count_problems(self.counts(), self.m, SELECTION), [])

    def test_n4b_a_selected_row_with_a_vector_or_a_count_off_stops(self):
        for name in ("sel_dense", "sel_sparse", "sel_text_lexical"):
            self.assertTrue(gates.pb3_count_problems(self.counts(**{name: 1}), self.m, SELECTION), name)
        self.assertTrue(gates.pb3_count_problems(self.counts(without_dense=3), self.m, SELECTION))
        prod_lost = self.counts()
        prod_lost["TCM"]["prod"]["sel_dense"] = 1
        self.assertTrue(gates.pb3_count_problems(prod_lost, self.m, SELECTION))

    def test_n4c_set_differences_stop(self):
        extra = dict(self.side()["rows"], **{"00000000-0000-5000-8000-0000000000ff": {"kb_id": "kb"}})
        swapped = {"00000000-0000-5000-8000-0000000000ff" if k == SEL_IDS[0] else k: v
                   for k, v in self.side()["rows"].items()}
        one = {k: v for k, v in self.side()["rows"].items() if k == SEL_IDS[0]}
        for name, kw in (("a new row in the lab", {"lab": self.side(extra)}),
                         ("a new row on both sides", {"lab": self.side(extra), "prod": self.side(extra)}),
                         ("a selected row now with evidence", {"lab": self.side(one), "prod": self.side(one)}),
                         ("another row of the same count", {"prod": self.side(swapped)})):
            self.assertTrue(self.problems(**kw), name)
        self.assertTrue(any("predicate" in p for p in self.problems(predicate=False)))

    def test_n4d_n3_failures_stop(self):
        def found(change=None, drop=None):
            points = [{"id": sid, "payload": dict(EMPTY, id="c%d" % i)} for i, sid in enumerate(SEL_IDS) if sid != drop]
            if change:
                change(points[0]["payload"])
            return lambda bodies: [points]
        ok = gates.pb3_n3(SELECTION, prod_get=found(), lab_get=found())
        self.assertEqual(ok, {"prod": [], "lab": []})
        for name, getter in (("missing", found(drop=SEL_IDS[1])),
                             ("doc_id", found(change=lambda p: p.update(doc_id="d9"))),
                             ("evidence", found(change=lambda p: p.update(content_with_weight="now text")))):
            for side in ("prod", "lab"):
                n3 = gates.pb3_n3(SELECTION, **{"prod_get": getter if side == "prod" else found(),
                                                "lab_get": getter if side == "lab" else found()})
                self.assertEqual(len(n3[side]), 1, (name, side))
                self.assertTrue(self.problems(n3=n3), (name, side))

    def test_n4e_a_per_phase_change_is_reported(self):
        side = {"documents": {}, "counters": {}, "universe": {}, "graph": {}, "active_tasks": 0,
                "pb3": self.counts()["TCM"]}
        before = {"prod": side, "lab": side}
        after = {"prod": dict(side, pb3={"points": 10}), "lab": side}
        self.assertEqual(gates.before_after(before, before), [])
        self.assertTrue([p for p in gates.before_after(before, after) if "pb3" in p])

    def test_n4f_a_question_kwd_that_is_no_list_stops(self):
        cls = gates.pb3_classify([("x", dict(EMPTY, question_kwd="<b>")), ("y", dict(EMPTY, question_kwd=None))])
        self.assertEqual((cls["bad_questions"], sorted(cls["rows"])), (["x"], ["y"]))
        self.assertTrue(self.problems(lab=self.side(bad=["x"])))

    def test_the_scan_uses_the_vendored_predicate(self):
        points = [("p1", EMPTY), ("p2", MARKUP), ("p3", dict(EMPTY, content_with_weight="  \n")),
                  ("p4", dict(EMPTY, question_kwd=["q"])), ("p5", TEXTY), ("p6", dict(EMPTY, artifact_label="Fig")),
                  ("p7", NONCHUNK), ("p8", dict(EMPTY, question_kwd=["", "<td></td>"])),
                  ("p9", dict(TEXTY, question_kwd=[""]))]
        cls = gates.pb3_classify(points)
        self.assertEqual(sorted(cls["rows"]), ["p1", "p2", "p3", "p8"])
        self.assertEqual((cls["whitespace"], cls["blank_questions"]), (1, 2))
        self.assertEqual(cls["rows"]["p2"]["evidence_sha256"], pb.evidence_sha256(MARKUP))
        self.assertEqual(pb.unevidenced_row(MARKUP), not pb.string_utils()["row_has_evidence_text"](MARKUP))

    def test_pb4_the_s2_scan_reads_compile_kwd_so_a_compiled_row_is_not_selected(self):
        # PB-4: the scan's payload projection must carry every field the predicate reads. Both stores answer with
        # exactly the requested with_payload fields, as Qdrant does.
        stored = [("w1", dict(EMPTY, compile_kwd="wiki_page")), ("w2", dict(EMPTY, compile_kwd=["tree"])),
                  ("c1", EMPTY)]

        def project(body):
            return [(pid, {k: v for k, v in p.items() if k in body["with_payload"]}) for pid, p in stored]

        def prod_qdrant(method, path, body):
            return {"points": [{"id": pid, "payload": p} for pid, p in project(body)], "next_page_offset": None}

        def lab_qdrant(requests_):
            return [{"points": project(requests_[0]["body"])}]
        with mock.patch.object(gates, "prod_qdrant", prod_qdrant), mock.patch.object(gates, "lab_qdrant", lab_qdrant):
            scan = gates.pb3_scan(self.m)
        for side in ("prod", "lab"):
            self.assertEqual(sorted(scan["TCM"][side]["rows"]), ["c1"], side)

    def test_the_counts_query_both_sides(self):
        seen = {"prod": [], "lab": []}
        counts = gates.pb3_counts(self.m, SELECTION, prod_count=lambda b: seen["prod"].append(b) or 2,
                                  lab_counts=lambda bodies: seen["lab"].extend(bodies) or [0] * len(bodies))
        self.assertEqual(sorted(counts["TCM"]["lab"]), ["points", "sel_dense", "sel_sparse", "sel_text_lexical",
                                                        "without_dense"])
        self.assertIn({"has_id": SEL_IDS}, seen["prod"][-1]["filter"]["must"])
        self.assertIn({"has_vector": "sparse"}, [c for b in seen["lab"] for c in b["filter"].get("must", [])])


class Fq19BoundTests(unittest.TestCase):
    def test_the_bound_is_the_vendored_one(self):
        source = open(os.path.join(HERE, "vendor", "rag", "llm", "rerank_model.py")).read()
        self.assertIn("QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = %d\n" % qc.FQ19_BOUND, source)


if __name__ == "__main__":
    unittest.main()
