"""Query mode (Gate Q1 slice Q1-b). Frame and request validation run anywhere; the worker tests need the lab
runtime (the pinned image with /lab-python and /lab-assets): each starts `canonical_query.main()` as a child
through a launcher that replaces only model construction with the golden generator's deterministic stubs (no
model is called), against an in-process fake read gateway on loopback (harness/q1_fake_gateway.py). Answers are
diffed against testdata/q1_retrieval_goldens.json (the vendored route's answers in the same world), request bodies
against the shapes of the Q1-a inventory (docs/develop/audits/go_query_seam_20261008/q1a/inventory.md S1-S23) and
the scroll continuation of q1a/continuation.md."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as bootstrap
import canonical_index as ci
import canonical_query as cq
from harness import q1_fake_gateway as fg

HERE = Path(__file__).resolve().parent
VG2_NAME = "VG2 visual-graph neighbours with document_ids [DV] (the fork appends the cross-document neighbour)"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "q1_retrieval_goldens.json"
# RC-247: the stages-3 request sequences, recorded from StagesThreeTests and admitted by the Go gateway's tests (the
# lab-runtime suite mounts internal/forkquery/testdata beside /sidecar).
STAGES3_GOLDEN = HERE.parent / "internal" / "forkquery" / "testdata" / "rc247_stages3_requests.json"
# RC-21: the worker's result frame for a rerank that fell back; Go's strict decoder admits the same file.
RERANK_FALLBACK_RESULT = HERE / "testdata" / "q1_rerank_fallback_result.json"
KEY_MAPPING = {"chunk_id": "id", "content_with_weight": "content", "doc_id": "document_id",
               "important_kwd": "important_keywords", "question_kwd": "questions", "docnm_kwd": "document_keyword",
               "kb_id": "dataset_id"}  # chunk_api.py:586-594 (applied by the Go shell)
DEFAULT_PARAMS = {"question": fg.QUESTION, "page": 1, "size": 30, "similarity_threshold": 0.2,
                  "vector_similarity_weight": 0.3, "doc_ids": None, "knn_top_k": 1024, "knn_num_candidates": 2048,
                  "highlight": False, "rerank_candidates_count": None, "include_knowledge_compilation": True}
TOKEN_A = "token-a-0123456789abcdef"
TOKEN_B = "token-b-0123456789abcdef"
SPLADE = {"mode": "sentence_transformers", "model_id": "naver/splade-v3-distilbert"}
TCM_VISION_REF = "jinaai/jina-embeddings-v4@default@HuggingFace"

# The inventory's request shapes (inventory.md appendix), as query_shape digests. The ranked text leaves carry the
# structure-row exclusion `must_not knowledge_graph_kwd any [entity, relation]` (fork inv-229, r36); the vision leaves
# never do.
FILTER_BASE = ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"]
FILTER = FILTER_BASE + ["knowledge_graph_kwd"]
FILTER_DOC = ["available_int", "doc_id", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id",
              "knowledge_graph_kwd"]
FILTER_VISION = FILTER_BASE + ["vision_context_only_b"]


def hybrid(filter_keys, threshold=0.2):
    return {"limit": 1024, "query": "fusion:rrf", "prefetch": [
        {"filter": filter_keys, "limit": 1024, "query": "dense2048", "score_threshold": threshold, "using": "dense"},
        {"filter": filter_keys, "limit": 1024, "query": "indices+values", "using": "sparse"}]}


SHAPES = {
    "S2": ("query", "text", hybrid(FILTER)),
    "S10": ("query", "text", hybrid(FILTER_DOC)),
    "S13": ("query", "text", hybrid(sorted(FILTER + ["is_empty:compile_kwd"]))),
    "S14": ("query", "text", {"filter": FILTER, "limit": 1024, "query": "nearest:dense2048", "score_threshold": 0.2,
                              "using": "dense"}),
    "S15": ("query", "text", hybrid(FILTER, 0.17)),
    "S16": ("scroll", "text", {"filter": FILTER_DOC, "limit": 256, "query": "none"}),
    "S18": ("scroll", "text", {"filter": ["doc_id", "id", "kb_id"], "limit": 256, "query": "none"}),
    "S19": ("query", "vision", {"limit": 20, "query": "nearest:multivector", "using": "vision_late", "prefetch": [
        {"filter": FILTER_VISION, "limit": 128, "query": "multivector", "using": "vision_dense"}]}),
    "S20": ("query", "vision", {"filter": FILTER_VISION, "limit": 24, "query": "nearest:sparse", "using": "sparse"}),
    "S19/doc": ("query", "vision", {"limit": 20, "query": "nearest:multivector", "using": "vision_late", "prefetch": [
        {"filter": sorted(FILTER_VISION + ["doc_id"]), "limit": 128, "query": "multivector", "using": "vision_dense"}]}),
    "S20/doc": ("query", "vision", {"filter": sorted(FILTER_VISION + ["doc_id"]), "limit": 24, "query": "nearest:sparse",
                                    "using": "sparse"}),
    # RC-247 (invariant 262): a stages-3 query on a collection with vision_global splits stage 1 by has_vector,
    # the global cascade beside a plain vision_dense prefetch (the Go gateway's S23s).
    "S23s": ("query", "vision", {"limit": 20, "query": "nearest:multivector", "using": "vision_late", "prefetch": [
        {"limit": 128, "query": "multivector", "using": "vision_dense", "prefetch": [
            {"filter": sorted(FILTER_VISION + ["has_vector:vision_global"]), "limit": 512, "query": "dense128",
             "using": "vision_global"}]},
        {"filter": sorted(FILTER_VISION + ["has_vector:vision_global"]), "limit": 128, "query": "multivector",
         "using": "vision_dense"}]}),
    "S21": ("scroll", "text", {"filter": ["available_int", "id", "kb_id"], "limit": 256, "query": "none"}),
    "S22": ("scroll", "vision", {"filter": ["doc_id", "id", "kb_id"], "limit": 256, "query": "none"}),
    # Q1-vg (q1vg_plan.md): the visual-graph relation scrolls (no availability exclusion) and the by-id fetch.
    "S24/from": ("scroll", "text", {"filter": ["from_entity_kwd", "important_kwd", "kb_id", "knowledge_graph_kwd",
                                               "visual_graph_kwd"], "limit": 256, "query": "none"}),
    "S24/to": ("scroll", "text", {"filter": ["important_kwd", "kb_id", "knowledge_graph_kwd", "to_entity_kwd",
                                             "visual_graph_kwd"], "limit": 256, "query": "none"}),
}


def sparse_terms_any(digest):
    """The token-sparse leg's term count follows the question (S2 vs S7 in the inventory); the shape does not."""
    if str(digest.get("query", "")).startswith("indices+values:"):
        digest["query"] = "indices+values"
    for prefetch in digest.get("prefetch", []):
        sparse_terms_any(prefetch)
    return digest


def sparse_query_indices(records):
    """The token-sparse leg's indices of the first hybrid text query (S2's sparse prefetch)."""
    for record in records:
        if record["kind"] != "query" or fg.collection_kind(record["collection"]) != "text":
            continue
        for prefetch in record["body"].get("prefetch") or []:
            if prefetch.get("using") == "sparse":
                return set(prefetch["query"]["indices"])
    return None


def token_sparse_index(token):
    """TokenSparseEmbeddingModel._token_to_index in production's 2**32 space (canonical_bootstrap.QDRANT_TEXT_SPARSE)."""
    return int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big") % 2 ** 32


# Gate SV-a (N3, F-Q-14): ASCII German words whose German stems differ from the English ones.
GERMAN_QUESTION = "Kinder spielten"
ENGLISH_STEMS, GERMAN_STEMS = ("kinder", "spielten"), ("kind", "spielt")


def german_dataset_question(port, rid):
    frame = retrieve(port, rid, [fg.KB1], question=GERMAN_QUESTION)
    frame["kbs"][0]["language"] = "German"
    return frame


def shape_of(record):
    """The inventory shape id of a recorded gateway request; exists/info GETs are omitted as in the inventory."""
    kind, coll_kind = record["kind"], fg.collection_kind(record["collection"]).replace("legacy_vision", "vision")
    if kind in ("exists", "info"):
        return None
    if kind == "WRITE:create-payload-index":
        return "S1"
    if kind == "retrieve":
        body = record["body"]
        with_vector = body.get("with_vector", body.get("with_vectors"))
        if "filter" not in body and coll_kind == "text" and with_vector == ["dense"] and len(body.get("ids", [])) == 1:
            return "S17"
        if "filter" not in body and coll_kind == "vision" and with_vector is False and body.get("ids"):
            return "S25"
        return "unrecorded retrieve %r" % body
    if kind in ("documents-exists", "object-get"):
        return kind
    digest = sparse_terms_any(fg.query_shape(record["body"]))
    digest.pop("offset", None)  # a continuation is its chain's first request plus offset (continuation.md)
    for name, (want_kind, want_coll, want) in SHAPES.items():
        if (kind, coll_kind) == (want_kind, want_coll) and digest == want:
            return name
    return "unrecorded %s %s %r" % (kind, coll_kind, digest)


def embedding_config(port):
    return {"llm_factory": "HuggingFace", "llm_name": "jina-embeddings-v4", "model_type": "embedding",
            "api_base": "http://127.0.0.1:%d" % port, "max_tokens": 8192, "runtime_model_name": "jina-embeddings-v4",
            "profile": None, "is_tools": False}


def vision_config(port):
    return {"ref": TCM_VISION_REF, "llm_factory": "HuggingFace", "llm_name": "jinaai/jina-embeddings-v4",
            "model_type": "vision_retrieval", "api_base": "http://127.0.0.1:%d" % port, "max_tokens": 8192,
            "profile": None, "runtime_model_name": "jinaai/jina-embeddings-v4"}


def rerank_config(port):
    return {"llm_factory": "Jina", "llm_name": "jina-reranker-m0", "model_type": "rerank",
            "api_base": "http://127.0.0.1:%d" % port, "max_tokens": 8192, "runtime_model_name": "jina-reranker-m0",
            "profile": None, "is_tools": False, "needs_key": False}


def retrieve(port, rid, kbs, token=TOKEN_A, documents=None, vision=False, rerank=False, cfg=None, **params):
    rows = [fg.kb_row(kb, cfg or {}) for kb in kbs]
    p = dict(DEFAULT_PARAMS, **params)
    p["doc_ids"] = documents
    return {"type": "retrieve", "request_id": rid, "token": token,
            "tenant_ids": list(dict.fromkeys(row["tenant_id"] for row in sorted(rows, key=lambda row: row["id"]))),
            "kbs": rows, "documents": documents,
            "models": {"embedding": embedding_config(port), "vision": vision_config(port) if vision else None,
                       "sparse": dict(SPLADE) if vision else None, "rerank": rerank_config(port) if rerank else None},
            "params": p}


CHECK_REF = "jina-embeddings-v4@jina-runtime@HuggingFace"


def check_sample(chunk_id, content, vector, **over):
    """A sample dict as Go builds it (route.EmbeddingCheckSample, dataset_api_service.py:1906-1919)."""
    sample = {"chunk_id": chunk_id, "kb_id": fg.KB1, "doc_id": "doc-1", "doc_name": "Doc",
              "vector_field": "q_%d_vec" % len(vector) if vector else None, "vector_dim": len(vector), "vector": vector,
              "page_num_int": [1], "position_int": [[1, 0, 10, 0, 10]], "top_int": [0], "content_with_weight": content,
              "question_kwd": []}
    sample.update(over)
    return sample


def check_frame(port, rid, samples, **changes):
    """An embedding_check frame (QUERY.md) for KB1 with the stub embedding model."""
    frame = {"type": "embedding_check", "request_id": rid, "kb": {"id": fg.KB1, "tenant_id": fg.TA}, "embd_id": CHECK_REF,
             "model": embedding_config(port), "samples": samples}
    frame.update(changes)
    return frame


def start_frame(port, **changes):
    frame = {"type": "start", "gateway_url": "http://127.0.0.1:%d" % port, "allow": [["127.0.0.1", port]],
             "settings": {"qdrant": dict(bootstrap.QDRANT_TEXT_SPARSE)}}
    frame.update(changes)
    return frame


class FakeGatewaySplitTests(unittest.TestCase):
    """The fake evaluates RC-247's split stage 1 as Qdrant does (runs anywhere): has_vector on the point's vectors,
    each stage-1 branch with its own filter, the branches' union; the vision_global schema only under its flag."""
    PER_DATASET = "ragflow_%s_%s_vision" % (fg.TA, fg.KBV)

    def test_branches_by_has_vector_and_their_union(self):
        sequence = json.loads(STAGES3_GOLDEN.read_text(encoding="utf-8"))["cases"]["with_global"]
        body = next(r["body"] for r in sequence if r["path"].endswith(self.PER_DATASET + "/points/query"))
        points = fg.World({"vision": True, "vision_global": True}).store[self.PER_DATASET]

        def ids(node):
            return [p["payload"]["id"] for p in points if p["searchable"] and fg.body_ok(p, node)]
        cascade, plain = body["prefetch"]
        self.assertEqual(ids(cascade), ["vp1pk", "vr1pk"])
        self.assertEqual(ids(plain), ["vp2pk"])
        self.assertEqual(ids(body), ["vp1pk", "vr1pk", "vp2pk"])

    def test_global_schema_and_vectors_only_under_the_flag(self):
        for cfg, want in (({"vision": True}, False), ({"vision": True, "vision_global": True}, True)):
            vectors = fg.coll_info(self.PER_DATASET, cfg)["config"]["params"]["vectors"]
            self.assertEqual("vision_global" in vectors, want)
            self.assertFalse("vision_global" in fg.coll_info("ragflow_%s_vision" % fg.TA, cfg)["config"]["params"]["vectors"])
            store = fg.World(cfg).store[self.PER_DATASET]
            self.assertEqual([p["payload"]["id"] for p in store if "vision_global" in p["vector"]],
                             ["vp1pk", "vr1pk", "vctxpk", "vg1", "vforg"] if want else [])


class FrameTests(unittest.TestCase):
    def roundtrip(self, blob):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, blob)
        os.close(write_fd)
        try:
            return cq.read_frame(read_fd)
        finally:
            os.close(read_fd)

    def test_frame_roundtrip_and_eof(self):
        value = {"type": "ready", "n": 1, "text": "ä"}
        self.assertEqual(self.roundtrip(cq.encode_frame(value)), value)
        self.assertIsNone(self.roundtrip(b""))
        self.assertEqual(cq.encode_frame({"a": 1})[:4], (7).to_bytes(4, "big"))

    def test_frame_refusals(self):
        duplicate = b'{"a":1,"a":2}'
        for blob, code in ((b"\x00\x00", "frame_truncated"), ((10).to_bytes(4, "big") + b"{}", "frame_truncated"),
                           ((0).to_bytes(4, "big"), "frame_limit"),
                           ((cq.MAX_FRAME + 1).to_bytes(4, "big"), "frame_limit"),
                           ((2).to_bytes(4, "big") + b"[]", "frame_type"),
                           ((3).to_bytes(4, "big") + b"{x}", "invalid_json"),
                           (len(duplicate).to_bytes(4, "big") + duplicate, "duplicate_json_key"),
                           ((9).to_bytes(4, "big") + b'{"a":NaN}', "json_number")):
            with self.subTest(blob=blob[:16]), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                self.roundtrip(blob)

    def test_output_is_finite_json(self):
        with self.assertRaisesRegex(c.BoundaryError, "^output_nonfinite$"):
            cq.encode_frame({"x": float("nan")})
        with self.assertRaisesRegex(c.BoundaryError, "^output_type$"):
            cq.encode_frame({"x": object()})
        # A lone surrogate (json.loads admits "\ud800") has no UTF-8 form.
        for value in ({"x": "\ud800"}, {"\udfff": 1}, {"x": ["a", {"y": "b\ud800"}]}):
            with self.subTest(value=ascii(value)), self.assertRaisesRegex(c.BoundaryError, "^output_encoding$"):
                cq.encode_frame(value)
        # Query mode answers it by name (an error repr echoing a surrogate from a stored chunk, say).
        base = {"type": "result", "request_id": "r-1"}
        answer = dict(base, ok=False, error={"type": "builtins.KeyError", "repr": "KeyError('\ud800')", "str": "",
                                             "code": None})
        fallback = [{"kind": "multimodal", "error": "down"}]
        self.assertEqual(self.roundtrip(cq.Worker.encode(base, answer, fallback)),
                         dict(base, ok=False, boundary="output_encoding", rerank_fallback=[]))
        # RC-21: the frame carries the request's rerank fallbacks; records that do not encode never cost the
        # answer: it goes out without them.
        self.assertEqual(self.roundtrip(cq.Worker.encode(base, dict(base, ok=True, ranks={}), fallback)),
                         dict(base, ok=True, ranks={}, rerank_fallback=fallback))
        self.assertEqual(self.roundtrip(cq.Worker.encode(base, dict(base, ok=True, ranks={}),
                                                         [{"kind": "cross_encoder", "error": "\ud800"}])),
                         dict(base, ok=True, ranks={}, rerank_fallback=[]))
        self.assertEqual(self.roundtrip(cq.Worker.encode(base, dict(base, ok=True, ranks={}),
                                                         [{"kind": "cross_encoder", "error": "x" * c.MAX_OUTPUT}])),
                         dict(base, ok=True, ranks={}, rerank_fallback=[]))


class StartFrameTests(unittest.TestCase):
    def test_valid(self):
        start = cq.read_start(start_frame(9384, allow=[["127.0.0.1", 9384], ["jina-egress", 8080]]))
        self.assertEqual(start, {"gateway_url": "http://127.0.0.1:9384", "allow": [("127.0.0.1", 9384), ("jina-egress", 8080)],
                                 "qdrant": bootstrap.QDRANT_TEXT_SPARSE})

    def test_refusals(self):
        cases = [
            (dict(type="retrieve"), "start_frame"),
            (dict(gateway_url="https://127.0.0.1:9384"), "gateway_url"),
            (dict(gateway_url="http://127.0.0.1:9384/qdrant"), "gateway_url"),
            (dict(gateway_url="http://u:p@127.0.0.1:9384"), "gateway_url"),
            (dict(allow=[]), "allow"),
            (dict(allow=[["127.0.0.1", 9384], ["127.0.0.1", 9384]]), "allow"),
            (dict(allow=[["127.0.0.1", "9384"]]), "allow"),
            (dict(allow=[["bad host", 1]]), "allow"),
            (dict(allow=[["127.0.0.1", 1]]), "gateway_endpoint"),
            (dict(settings={}), "envelope_fields"),
            (dict(settings={"qdrant": {}}), "qdrant_settings"),
            (dict(settings={"qdrant": dict(bootstrap.QDRANT_TEXT_SPARSE, sparse_model="bm25")}), "qdrant_settings"),
            (dict(settings={"qdrant": dict(bootstrap.QDRANT_TEXT_SPARSE, sparse_vocab_size=float(2 ** 32))}), "qdrant_settings"),
            (dict(settings={"qdrant": dict(bootstrap.QDRANT_TEXT_SPARSE, extra=1)}), "qdrant_settings"),
        ]
        for changes, code in cases:
            with self.subTest(changes=changes), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                cq.read_start(start_frame(9384, **changes))
        with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
            cq.read_start(dict(start_frame(9384), extra=1))


class RequestTests(unittest.TestCase):
    ALLOW = {("127.0.0.1", 9384)}

    def frame(self, **changes):
        frame = retrieve(9384, "r1", [fg.KB1])
        frame.update(changes)
        return frame

    def test_valid_text_and_vision(self):
        self.assertIs(cq.read_request(self.frame(), self.ALLOW)["params"]["doc_ids"], None)
        # F-Q-10: tenant B's kb sorts first by id, so tenant B comes first in either kb order.
        for kbs in ([fg.KBA2, fg.KB2], [fg.KB2, fg.KBA2]):
            frame = self.frame(tenant_ids=[fg.TB, fg.TA], kbs=[fg.kb_row(kb, {}) for kb in kbs])
            self.assertEqual(cq.read_request(frame, self.ALLOW)["tenant_ids"], [fg.TB, fg.TA])
        vision = retrieve(9384, "r2", [fg.KBV], vision=True, rerank=True, documents=[fg.DV])
        self.assertEqual(cq.read_request(vision, self.ALLOW)["documents"], [fg.DV])
        vision["models"]["vision"] = {"lookup_error": "TenantModel id=7 is disabled."}
        cq.read_request(vision, self.ALLOW)

    def test_refusals(self):
        def with_model(role, **changes):
            frame = retrieve(9384, "r", [fg.KBV], vision=True, rerank=True)
            frame["models"][role] = dict(frame["models"][role], **changes)
            return frame

        def with_kb(**changes):
            frame = self.frame()
            frame["kbs"][0].update(changes)
            return frame

        def with_params(**changes):
            frame = self.frame()
            frame["params"].update(changes)
            return frame
        cases = [
            (self.frame(token="short"), "token"),
            (self.frame(tenant_ids=[fg.TB, fg.TA], kbs=[fg.kb_row(fg.KB2, {}), fg.kb_row(fg.KB1, {})]), "tenant_order"),
            (self.frame(tenant_ids=[fg.TA, fg.TB], kbs=[fg.kb_row(fg.KB2, {}), fg.kb_row(fg.KBA2, {})]), "tenant_order"),
            (self.frame(tenant_ids=[fg.TA, fg.TA]), "tenant_order"),
            (self.frame(tenant_ids=[fg.TA, fg.TB]), "tenant_ids"),
            (self.frame(kbs=[fg.kb_row(fg.KB1, {}), fg.kb_row(fg.KB1, {})]), "kbs"),
            (with_kb(status="0"), "kb_status"),
            (with_kb(tenant_id=fg.TB), "kb_tenant"),
            (self.frame(kbs=[fg.kb_row(fg.KB1, {"tags": True})]), "tag_kb_ids"),
            (with_kb(extra=1), "envelope_fields"),
            # P-RC267 U4 (Q12): the row's vision generation, absent or bad, refused by name.
            (self.frame(kbs=[{k: v for k, v in fg.kb_row(fg.KB1, {}).items() if k != "vision_generation"}]),
             "vision_generation"),
            (self.frame(kbs=[dict({k: v for k, v in fg.kb_row(fg.KB1, {}).items() if k != "vision_generation"},
                                  extra=1)]), "vision_generation"),
            (with_kb(vision_generation=True), "vision_generation"),
            (with_kb(vision_generation=-1), "vision_generation"),
            (with_kb(vision_generation=2 ** 31), "vision_generation"),
            (with_kb(vision_generation="0"), "vision_generation"),
            (with_kb(vision_generation=0.0), "vision_generation"),
            (with_kb(vision_generation=None), "vision_generation"),
            # A bad value with a wrong key set: the set first (D-U4-6, sol r1 F1).
            (with_kb(vision_generation=-1, extra=1), "envelope_fields"),
            (with_kb(pagerank=float("inf")), "kbs"),
            (self.frame(documents=[]), "documents"),
            (with_params(doc_ids=[fg.D1]), "doc_ids"),
            (with_model("embedding", api_key="k"), "embedding_model_config_credential"),
            (with_model("embedding", id=7), "embedding_model_config_id"),
            (with_model("embedding", model_type="rerank"), "embedding_model_config_type"),
            (with_model("embedding", api_base="http://127.0.0.1:1"), "model_endpoint"),
            (with_model("rerank", api_base="https://127.0.0.1:9384"), "model_endpoint"),
            (with_model("rerank", id=7), "rerank_model_config_id"),
            (with_model("rerank", needs_key="yes"), "rerank_model_config"),
            (with_model("rerank", needs_key=None), "rerank_model_config"),
            (with_model("vision", id=7), "vision_legacy_model"),
            (with_model("vision", ref="jina-v4"), "vision_legacy_model"),
            (with_model("vision", api_key="k"), "vision_model_credential"),
            (with_model("sparse", mode="bm25"), "vision_sparse_refused"),
            (with_params(question=" padded "), "question"),
            (with_params(question=""), "question"),
            (with_params(size=101), "size"),
            (with_params(page=0), "page"),
            (with_params(page=True), "page"),
            (with_params(similarity_threshold="0.2"), "similarity_threshold"),
            (with_params(knn_top_k=0), "knn_top_k"),
            (with_params(knn_num_candidates=10, knn_top_k=20), "knn_num_candidates"),
            (with_params(highlight="true"), "highlight"),
            (with_params(rerank_candidates_count=0), "rerank_candidates_count"),
            (with_params(top=1024), "envelope_fields"),
        ]
        for frame, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                cq.read_request(frame, self.ALLOW)

    def test_vision_models_must_match_the_forks_decision(self):
        vision_rag = SimpleNamespace(
            is_vision_enabled=lambda cfg: bool(cfg.get("enable_vision_rag")),
            vision_sparse_mode=lambda cfg: cfg.get("vision_sparse_mode") or "off",
            vision_sparse_model_id=lambda cfg: cfg.get("vision_sparse_model_id"))
        ok = retrieve(9384, "r", [fg.KBV], vision=True)
        cq.check_vision_models(ok, vision_rag)
        cq.check_vision_models(retrieve(9384, "r", [fg.KB1]), vision_rag)
        # F-Q-4: two vision datasets with different vision models -> the fork answers text-only.
        cq.check_vision_models(retrieve(9384, "r", [fg.KBV, fg.KBV2]), vision_rag)
        # The rows in primary-key order, as KnowledgebaseService.get_by_ids answers: the first vision dataset is
        # KBV (it carries the model ref) although the request names KBV3 first, whose legacy id names the same
        # model (one member of the fork's id set, search.py:472).
        by_key = retrieve(9384, "r", [fg.KBV3, fg.KBV], vision=True)
        legacy = by_key["kbs"][0]["parser_config"]
        legacy["tenant_vision_retrieval_id"] = legacy.pop("vision_retrieval_id")
        cq.check_vision_models(by_key, vision_rag)

        def rows(first, second, vision=False):
            # KBV and KBV3 (one vision model) with the two rows' ids replaced: None removes the key.
            frame = retrieve(9384, "r", [fg.KBV, fg.KBV3], vision=vision)
            for kb, ids in zip(frame["kbs"], (first, second)):
                for key, value in zip(("vision_retrieval_id", "tenant_vision_retrieval_id"), ids):
                    kb["parser_config"].pop(key, None)
                    if value is not None:
                        kb["parser_config"][key] = value
            return frame

        ref = by_key["kbs"][1]["parser_config"]["vision_retrieval_id"]
        lookup = {"lookup_error": "'list' object has no attribute 'rsplit'"}
        # The fork's conflicts (VisionSettingsConflict, code 100 in the run): no models.
        for name, first, second in (("modern + legacy-different", (ref, None), (None, "7")),
                                    ("modern + missing id", (ref, None), (None, None)),
                                    ("an empty list id", ([], None), ([], None)),
                                    ("a zero id", (0, None), (0, None))):
            with self.subTest(name):
                cq.check_vision_models(rows(first, second), vision_rag)
                with self.assertRaisesRegex(c.BoundaryError, "^vision_models_unexpected$"):
                    cq.check_vision_models(rows(first, second, vision=True), vision_rag)
        # One id: vision with the first row's model (a list or numeric id: Go's lookup error, text-only).
        cq.check_vision_models(rows((ref, None), (None, ref), vision=True), vision_rag)
        for name, value in (("a list id", [ref]), ("a numeric id", 5)):
            with self.subTest(name):
                frame = rows((value, None), (value, None), vision=True)
                frame["models"]["vision"] = dict(lookup)
                cq.check_vision_models(frame, vision_rag)
        cases = [
            (retrieve(9384, "r", [fg.KBV]), "vision_model_missing"),
            (retrieve(9384, "r", [fg.KB1], vision=True), "vision_models_unexpected"),
            (retrieve(9384, "r", [fg.KBV, fg.KBV2], vision=True), "vision_models_unexpected"),
            (rows(([ref], None), ([ref], None)), "vision_model_missing"),
            (dict(ok, models=dict(ok["models"], sparse=None)), "vision_sparse_mismatch"),
            (dict(ok, models=dict(ok["models"], vision=dict(ok["models"]["vision"], ref="other@default@X"))),
             "vision_model_ref"),
        ]
        for frame, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                cq.check_vision_models(frame, vision_rag)


class CheckFrameTests(unittest.TestCase):
    """P3: the embedding_check frame's own validator (F-SET-4 v2 §2)."""
    ALLOW = {("127.0.0.1", 9384)}

    def frame(self, samples=None, **changes):
        return check_frame(9384, "c1", [check_sample("c1", "text", [0.5, 1, 0.25])] if samples is None else samples,
                           **changes)

    def test_valid(self):
        self.assertEqual(cq.read_check(self.frame(), self.ALLOW)["embd_id"], CHECK_REF)
        self.assertEqual(cq.read_check(self.frame(samples=[]), self.ALLOW)["samples"], [])
        # The fork's .get() leaves absent payload keys as null; an absent point is {} (no vector, no text).
        nulls = check_sample("c2", "", [], doc_id=None, doc_name=None, page_num_int=None, position_int=None, top_int=None)
        self.assertIsNone(cq.read_check(self.frame(samples=[nulls]), self.ALLOW)["samples"][0]["doc_id"])
        # The fork's sampler draws at most 1000 (random.sample over range(min(total, 1000))).
        self.assertEqual(len(cq.read_check(self.frame(samples=[check_sample("c", "t", [1])] * 1000),
                                           self.ALLOW)["samples"]), 1000)

    def test_refusals(self):
        def with_sample(**changes):
            return self.frame(samples=[dict(check_sample("c1", "text", [0.5, 1, 0.25]), **changes)])

        def with_model(**changes):
            return self.frame(model=dict(embedding_config(9384), **changes))
        missing = check_sample("c1", "text", [1.0])
        del missing["top_int"]
        cases = [
            (dict(self.frame(), token="t" * 20), "envelope_fields"),
            ({k: v for k, v in self.frame().items() if k != "samples"}, "envelope_fields"),
            (self.frame(kb={"id": fg.KB1}), "envelope_fields"),
            (self.frame(kb={"id": "bad id", "tenant_id": fg.TA}), "identifier"),
            (self.frame(request_id=""), "identifier"),
            (self.frame(embd_id=""), "embd_id"),
            (self.frame(embd_id=7), "embd_id"),
            (with_model(api_key="k"), "embedding_model_config_credential"),
            (with_model(model_type="rerank"), "embedding_model_config_type"),
            (with_model(api_base="http://127.0.0.1:1"), "model_endpoint"),
            (self.frame(samples={}), "embedding_check_samples"),
            (self.frame(samples=[check_sample("c", "t", [1])] * 1001), "embedding_check_samples"),
            (self.frame(samples=[missing]), "embedding_check_samples"),
            (with_sample(extra=1), "embedding_check_samples"),
            (with_sample(kb_id="other"), "embedding_check_samples"),
            (with_sample(chunk_id=""), "embedding_check_samples"),
            (with_sample(doc_id=5), "embedding_check_samples"),
            (with_sample(vector=[0.5, "1"]), "embedding_check_samples"),
            (with_sample(vector=[0.5, True, 1]), "embedding_check_samples"),
            (with_sample(vector_dim=2), "embedding_check_samples"),
            (with_sample(content_with_weight=None), "embedding_check_samples"),
            (with_sample(question_kwd="q"), "embedding_check_samples"),
            (with_sample(question_kwd=[1]), "embedding_check_samples"),
        ]
        for frame, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                cq.read_check(frame, self.ALLOW)

    def test_a_non_finite_vector_never_reaches_the_validator(self):
        # Go's json.Marshal refuses NaN/Inf before any frame exists; a frame carrying one is refused at the
        # protocol layer (decode_frame), which ends the worker like any malformed frame.
        for literal in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(literal=literal), self.assertRaises(c.BoundaryError):
                cq.decode_frame(('{"type":"embedding_check","vector":[%s]}' % literal).encode())


class KeyTests(unittest.TestCase):
    """The model keys: read once at start, each only for its own models (findings 2 and 4 of review_q1b.md)."""

    def secrets(self, **files):
        root = tempfile.mkdtemp(prefix="q1-keys-")
        self.addCleanup(shutil.rmtree, root)
        paths = {"model": os.path.join(root, "model-api-key"), "rerank": os.path.join(root, "rerank-model-api-key")}
        for name, value in files.items():
            if value is IsADirectoryError:
                os.mkdir(paths[name])  # exists, cannot be read
            else:
                Path(paths[name]).write_text(value + "\n", encoding="utf-8")
        return paths

    def read(self, paths):
        with patch.object(ci, "MODEL_KEY_FILE", paths["model"]), patch.object(cq, "RERANK_KEY_FILE", paths["rerank"]):
            return cq.read_model_keys()

    def test_each_key_from_its_own_file_and_absent_means_empty(self):
        self.assertEqual(self.read(self.secrets()), {"model": "", "rerank": ""})
        self.assertEqual(self.read(self.secrets(model="embed")), {"model": "embed", "rerank": ""})
        self.assertEqual(self.read(self.secrets(rerank="rr")), {"model": "", "rerank": "rr"})
        self.assertEqual(self.read(self.secrets(model="embed", rerank="rr")), {"model": "embed", "rerank": "rr"})

    def test_an_unreadable_key_is_a_named_failure(self):
        for files, code in (({"model": IsADirectoryError}, "model_key"), ({"rerank": IsADirectoryError}, "rerank_model_key")):
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                self.read(self.secrets(**files))

    def test_a_keyed_reranker_needs_the_rerank_key(self):
        frame = retrieve(9384, "r", [fg.KB1], rerank=True)
        cq.check_keys(frame, {"model": "embed", "rerank": ""})
        frame["models"]["rerank"]["needs_key"] = True
        cq.check_keys(frame, {"model": "", "rerank": "rr"})
        with self.assertRaisesRegex(c.BoundaryError, "^rerank_model_key$"):
            cq.check_keys(frame, {"model": "embed", "rerank": ""})
        cq.check_keys(retrieve(9384, "r", [fg.KB1]), {"model": "", "rerank": ""})

    def test_audit_hook_admits_the_rerank_key_in_query_mode_only(self):
        self.assertIn(Path(cq.RERANK_KEY_FILE), bootstrap.QUERY_READS)
        with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
            bootstrap.audit("open", (cq.RERANK_KEY_FILE, "r", 0))
        with patch.object(bootstrap, "_MODE_READS", bootstrap.QUERY_READS):
            bootstrap.audit("open", (cq.RERANK_KEY_FILE, "r", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_write_denied$"):
                bootstrap.audit("open", (cq.RERANK_KEY_FILE, "w", 0))
            with self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                bootstrap.audit("open", ("/run/secrets/other", "r", 0))


class ErrorFrameTests(unittest.TestCase):
    def test_code_travels_typed(self):
        class Coded(Exception):
            pass
        for code, wire in ((401, 401), ("401", "401"), (None, None), (401.0, 401.0), (True, True)):
            error = Coded("x")
            error.code = code
            self.assertEqual(cq.error_frame(error)["code"], wire)
        frame = cq.error_frame(RuntimeError("boom"))
        self.assertEqual(frame, {"type": "builtins.RuntimeError", "repr": "RuntimeError('boom')", "str": "boom", "code": None})

    def test_gateway_refused_cannot_be_swallowed(self):
        self.assertTrue(issubclass(cq.GatewayRefused, BaseException))
        self.assertFalse(issubclass(cq.GatewayRefused, Exception))

    def test_configure_sets_the_settings_contract(self):
        settings = SimpleNamespace(DOC_ENGINE_QDRANT=False, QDRANT={}, retriever=None, STORAGE_IMPL=None,
                                   kg_retriever="stale", docStoreConn=None)
        search = SimpleNamespace(Dealer=lambda conn: ("Dealer", conn))
        storage = object()
        cq.configure(settings, search, "conn", storage, bootstrap.QDRANT_TEXT_SPARSE)
        self.assertIs(settings.DOC_ENGINE_QDRANT, True)
        self.assertEqual(settings.QDRANT, {"sparse_model": "token", "sparse_vocab_size": 4294967296,
                                           "text_index_tokenizer": "multilingual"})
        self.assertEqual(settings.retriever, ("Dealer", "conn"))
        self.assertIs(settings.STORAGE_IMPL, storage)
        self.assertIsNone(settings.kg_retriever)
        with self.assertRaises(c.SideEffectDenied):
            settings.docStoreConn.search()


class AdapterTests(unittest.TestCase):
    """The adapters on stand-in fork classes: what the admitted path never asks is denied by name."""

    def setUp(self):
        def wrapped(cls, config, lang="Chinese", **kwargs):
            return ("model", config["model_type"])

        def db_wrapper(cls, config, lang="Chinese", **kwargs):
            raise AssertionError("the DB.connection_context wrapper ran")
        db_wrapper.__wrapped__ = wrapped
        self.modules = {
            "knowledgebase_service": SimpleNamespace(KnowledgebaseService=type("KnowledgebaseService", (), {})),
            "document_service": SimpleNamespace(DocumentService=type("DocumentService", (), {})),
            "tenant_llm_service": SimpleNamespace(
                TenantLLMService=type("TenantLLMService", (), {"model_instance": classmethod(db_wrapper)}),
                TenantLangfuseService=type("TenantLangfuseService", (), {})),
            "tenant_model_service": SimpleNamespace(),
            "vision_sparse": SimpleNamespace(get_vision_sparse_model=lambda mode, model_name=None: ("splade", model_name)),
            "search": SimpleNamespace(),
        }
        self.reads = SimpleNamespace(existing=lambda ids: [i for i in ids if i == fg.D1],
                                     get_object=lambda bucket, key: b"png")
        cq.install_adapters(self.modules, self.reads, {"model": "embed-key", "rerank": "rerank-key"})
        self.addCleanup(cq._BOUND.update, current=None)

    def bind(self, kbs=(fg.KBV,), **kwargs):
        cq._BOUND["current"] = cq.Binding(retrieve(9384, "r", list(kbs), **kwargs))

    def test_everything_denies_without_a_bound_request(self):
        kb = self.modules["knowledgebase_service"].KnowledgebaseService
        for call in (lambda: kb.get_by_ids([fg.KBV]), lambda: kb.get_vision_generations([fg.KBV]),
                     lambda: cq.ObjectReader(self.reads).get(fg.KBV, "k.png"),
                     lambda: self.modules["document_service"].DocumentService.get_by_ids([fg.D1])):
            with self.assertRaisesRegex(c.SideEffectDenied, "^query_unbound$"):
                call()

    def test_vision_generations_are_the_frame_rows(self):
        # P-RC267 U4 (Q13): KnowledgebaseService.get_vision_generations' contract (knowledgebase_service.py:495-500)
        # over the bound frame's rows, two datasets at different generations: empty ids dropped, an id without a row
        # omitted (no raise), no ids {}.
        self.bind(kbs=(fg.KBV, fg.KBV3), cfg={"vision_generations": {fg.KBV3: 17}})
        kb = self.modules["knowledgebase_service"].KnowledgebaseService
        self.assertEqual(kb.get_vision_generations([fg.KBV3, "", fg.KBV, fg.KB1, fg.KBV3]), {fg.KBV3: 17, fg.KBV: 0})
        for ids in ([], None, [""], [fg.KB1]):
            with self.subTest(ids=ids):
                self.assertEqual(kb.get_vision_generations(ids), {})

    def test_rows_documents_objects_are_scoped(self):
        self.bind(vision=True)
        kb = self.modules["knowledgebase_service"].KnowledgebaseService
        rows = kb.get_by_ids([fg.KBV, fg.KBV])
        self.assertEqual([row.id for row in rows], [fg.KBV])
        self.assertEqual(kb.get_by_id(fg.KBV)[1].tenant_id, fg.TA)
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_scope$"):
            kb.get_by_ids([fg.KBV, fg.KB1])
        # Primary-key order whatever the request order (production MySQL: range scan on PRIMARY).
        self.bind(kbs=(fg.KBV3, fg.KB1, fg.KBV))
        self.assertEqual([row.id for row in kb.get_by_ids([fg.KBV3, fg.KBV, fg.KB1, fg.KBV3])], [fg.KB1, fg.KBV, fg.KBV3])
        self.bind(vision=True)
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_scope$"):
            kb.get_by_id(fg.KB1)
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_field$"):
            rows[0].created_by
        with self.assertRaisesRegex(c.SideEffectDenied, "^kb_write$"):
            rows[0].parser_config = {}
        docs = self.modules["document_service"].DocumentService.get_by_ids([fg.D1, fg.D2, fg.D1])
        self.assertEqual(docs.dicts(), [{"id": fg.D1}])
        reader = cq.ObjectReader(self.reads)
        self.assertEqual(reader.get(bucket=fg.KBV, fnm="page-1.png"), b"png")
        with self.assertRaisesRegex(c.SideEffectDenied, "^object_scope$"):
            reader.get(bucket=fg.KB1, fnm="page-1.png")
        with self.assertRaisesRegex(c.SideEffectDenied, "^object_key$"):
            reader.get(bucket=fg.KBV, fnm="../x")
        with self.assertRaises(c.SideEffectDenied):
            reader.put(bucket=fg.KBV, fnm="x", binary=b"")

    def test_models(self):
        self.bind(vision=True)
        service = self.modules["tenant_llm_service"].TenantLLMService
        self.assertEqual(service.model_instance({"model_type": "embedding"}), ("model", "embedding"))
        self.assertIsNone(self.modules["tenant_llm_service"].TenantLangfuseService.filter_by_tenant(tenant_id=fg.TA))
        with self.assertRaisesRegex(c.SideEffectDenied, "^usage_accounting$"):
            service.increase_usage_by_id(7, 10)
        lookups = self.modules["tenant_model_service"]
        config = lookups.get_vision_model_config_by_name(fg.TA, "vision_retrieval", TCM_VISION_REF)
        self.assertEqual((config["model_type"], "ref" in config, "id" in config), ("vision_retrieval", False, False))
        self.assertEqual(config["api_key"], "embed-key")  # the key read at start, never the rerank key
        for args, code in (((fg.TB, "vision_retrieval", TCM_VISION_REF), "tenant_scope"),
                           ((fg.TA, "embedding", TCM_VISION_REF), "vision_model_type"),
                           ((fg.TA, "vision_retrieval", "other@a@b"), "vision_model_ref")):
            with self.subTest(code=code), self.assertRaisesRegex(c.SideEffectDenied, "^%s$" % code):
                lookups.get_vision_model_config_by_name(*args)
        for name in cq.DENIED_LOOKUPS:
            with self.subTest(name=name), self.assertRaises(c.SideEffectDenied):
                getattr(lookups, name)(fg.TA, "embedding", "x")
        sparse = self.modules["search"].get_vision_sparse_model
        self.assertEqual(sparse("sentence_transformers", SPLADE["model_id"]), ("splade", SPLADE["model_id"]))
        self.assertIsNone(sparse("off"))
        for args in (("bm25", None), ("sentence_transformers", "other/model")):
            with self.assertRaisesRegex(c.SideEffectDenied, "^vision_sparse_refused$"):
                sparse(*args)
        cq._BOUND["current"].models["vision"] = {"lookup_error": "TenantModel id=7 is disabled."}
        with self.assertRaisesRegex(LookupError, "^TenantModel id=7 is disabled.$"):
            lookups.get_vision_model_config_by_name(fg.TA, "vision_retrieval", TCM_VISION_REF)


LAUNCHER = r"""
import sys
sys.path.insert(0, "/sidecar")
import canonical_query as cq
FLAGS = set(sys.argv[1:])
install = cq.install_adapters
# keys:<dir>: the key files are <dir>/model-api-key and <dir>/rerank-model-api-key (instead of /run/secrets), and
# every constructed model's key is logged to <dir>/seen.jsonl.
KEYS = next((flag[len("keys:"):] for flag in FLAGS if flag.startswith("keys:")), None)
if KEYS:
    import canonical_index as ci
    ci.MODEL_KEY_FILE = KEYS + "/model-api-key"
    cq.RERANK_KEY_FILE = KEYS + "/rerank-model-api-key"


def install_with_stubs(modules, reads, keys):
    # Test launcher: the worker's own adapters, then model construction replaced by the golden generator's
    # stubs (no model is ever called). Everything else is the worker as Go starts it.
    install(modules, reads, keys)
    import numpy as np
    from canonical import SideEffectDenied
    from rag.llm.embedding_model import Base as EmbeddingBase
    from rag.utils.sparse_vector import SparseVector
    from harness.q1_fake_gateway import model_stubs
    stubs = model_stubs(EmbeddingBase, SparseVector, np, SideEffectDenied)
    service = modules["tenant_llm_service"].TenantLLMService
    real = service.model_instance

    def model_instance(cls, config, lang="Chinese", **kwargs):
        kind = getattr(config["model_type"], "value", config["model_type"])
        assert "id" not in config and "api_key_payload" not in config and "needs_key" not in config, sorted(config)
        if KEYS:
            import json
            with open(KEYS + "/seen.jsonl", "a", encoding="utf-8") as log:
                log.write(json.dumps({"kind": kind, "api_key": config["api_key"]}) + "\n")
        else:
            assert config["api_key"] == "", "no key is mounted"
        if config["llm_name"].startswith("real-"):
            return real(config, lang=lang, **kwargs)
        return stubs[kind]()
    service.model_instance = classmethod(model_instance)
    if "real-splade" not in FLAGS:
        def splade(mode, model_name=None):
            return None if (mode or "off").strip().lower() == "off" else stubs["splade"]()
        modules["vision_sparse"].get_vision_sparse_model = splade


cq.install_adapters = install_with_stubs
configure = cq.configure


def configure_with_mutation(settings, search, conn, storage, qdrant):
    configure(settings, search, conn, storage, qdrant)
    if "mutate:engine" in FLAGS:
        settings.DOC_ENGINE_QDRANT = False
    if "mutate:qdrant" in FLAGS:
        settings.QDRANT = {}
    if "mutate:storage" in FLAGS:
        settings.STORAGE_IMPL = None
    if "mutate:retriever" in FLAGS:
        settings.retriever = None
    if "mutate:language" in FLAGS:
        from rag.nlp import rag_tokenizer
        rag_tokenizer.tokenizer.set_language("German")


cq.configure = configure_with_mutation
raise SystemExit(cq.main())
"""


class WorkerProcess:
    """The worker as a child process, driven by frames."""

    def __init__(self, gateway, *flags):
        self.gateway = gateway
        self.process = subprocess.Popen([sys.executable, "-B", "-c", LAUNCHER, *flags], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(HERE),
                                        env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
        self.out = self.process.stdout.fileno()

    def send_raw(self, blob):
        self.process.stdin.write(blob)
        self.process.stdin.flush()

    def send(self, value):
        self.send_raw(cq.encode_frame(value))

    def _read(self, size, deadline):
        data = b""
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.out], [], [], remaining)[0]:
                raise TimeoutError("no frame from the worker")
            chunk = os.read(self.out, size - len(data))
            if not chunk:
                raise EOFError("worker closed its output")
            data += chunk
        return data

    def recv(self, timeout=300):
        deadline = time.monotonic() + timeout
        size = int.from_bytes(self._read(4, deadline), "big")
        return json.loads(self._read(size, deadline))

    def start(self, **changes):
        self.send(start_frame(self.gateway.port, **changes))
        return self.recv(timeout=600)

    def ask(self, frame, token=TOKEN_A, injections=(), **cfg):
        self.gateway.configure(token, injections, **cfg)
        self.send(frame)
        return self.recv()

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        else:
            self.process.stdin.close()
        stderr = self.process.stderr.read().decode(errors="replace")
        self.process.stdout.close()
        self.process.stderr.close()
        return self.process.returncode, stderr


def golden_cases():
    golden = json.loads(GOLDEN.read_bytes())
    return {case["name"]: case for case in golden["cases"]}, golden["id_map"]


def named(value, id_map):
    text = json.dumps(value, sort_keys=True)
    for name, raw in sorted(id_map.items(), key=lambda kv: -len(kv[1])):
        text = text.replace(raw, "<%s>" % name)
    return json.loads(text)


def route_body(ranks):
    """What the fork's route answers for these ranks (key mapping + get_result envelope)."""
    data = dict(ranks)
    data["chunks"] = [{KEY_MAPPING.get(key, key): value for key, value in chunk.items()} for chunk in ranks["chunks"]]
    return {"code": 0, "data": data}


@unittest.skipUnless(LAB_RUNTIME, "the query worker imports the vendored fork only in the lab runtime")
class QueryWorkerTests(unittest.TestCase):
    """One long-lived worker for the class: every test is also a reuse test of the same process."""
    gateway: fg.FakeGateway
    worker: WorkerProcess
    ready: dict

    @classmethod
    def setUpClass(cls):
        cls.goldens, cls.id_map = golden_cases()
        cls.gateway = fg.FakeGateway()
        cls.worker = WorkerProcess(cls.gateway)
        cls.ready = cls.worker.start()
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        cls.gateway.close()
        if code != 0:
            raise AssertionError("worker exit %s: %s" % (code, stderr[-2000:]))

    def rid(self):
        type(self).counter += 1
        return "req-%d" % type(self).counter

    def ask(self, kbs, token=TOKEN_A, injections=(), cfg=None, **kwargs):
        cfg = dict(cfg or {})
        frame = retrieve(self.gateway.port, self.rid(), kbs, token=token, cfg=cfg, **kwargs)
        answer = self.worker.ask(frame, token=token, injections=injections, **cfg)
        self.assertEqual(answer["request_id"], frame["request_id"])
        self.assertEqual(answer["type"], "result")
        # Every request the worker sent is a recorded inventory shape and carries this request's token.
        self.assertEqual([s for s in (shape_of(r) for r in self.gateway.recorded()) if s and s.startswith("unrecorded")], [])
        self.assertLessEqual({r["token"] for r in self.gateway.recorded()}, {token})
        return answer

    def assert_golden(self, name, answer):
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(named(route_body(answer["ranks"]), self.id_map), self.goldens[name]["response"]["json"])

    def shapes(self):
        """Store shapes in request order; existence reads are left out (the long-lived Dealer caches them
        across requests for 120 s, as in the fork)."""
        return [s for s in (shape_of(r) for r in self.gateway.recorded()) if s not in (None, "documents-exists")]

    def fresh_document(self):
        type(self).counter += 1
        return "d0c1%028x" % type(self).counter

    def assert_scoped(self, token=TOKEN_A):
        tokens = {r["token"] for r in self.gateway.recorded()}
        self.assertEqual(tokens, {token})

    def check(self, samples, **changes):
        frame = check_frame(self.gateway.port, self.rid(), samples, **changes)
        answer = self.worker.ask(frame)
        self.assertEqual((answer["type"], answer["request_id"]), ("result", frame["request_id"]))
        return answer

    def test_w1_embedding_check_through_the_copied_verdict(self):
        # The stub encoder answers vec(text) (harness/q1_fake_gateway.model_stubs), so a stored vector equal to
        # vec(content) reproduces; LLMBundle.encode tokenizes every input with cl100k first (TIKTOKEN_CACHE_DIR).
        texts = ("alpha chunk", ("beta chunk " * 400).strip())
        samples = [check_sample("c%d" % i, text, fg.vec(text, 2048)) for i, text in enumerate(texts)]
        samples.append(check_sample("c-none", "", []))
        answer = self.check(samples)
        self.assertEqual(sorted(answer), ["check", "ok", "request_id", "rerank_fallback", "type"])
        self.assertEqual((answer["ok"], answer["rerank_fallback"], answer["check"]["status"]), (True, [], True))
        import numpy as np
        sys.path.insert(0, str(HERE / "vendor"))
        import fork_embedding_check as copy

        class Stub:
            def encode(self, inputs):
                return np.array([np.array(fg.vec(t, 2048)) for t in inputs]), 5 * len(inputs)
        status, result = copy.check(fg.KB1, CHECK_REF, Stub(), samples)
        self.assertEqual(answer["check"], {"status": status, "result": json.loads(json.dumps(result))})
        summary = answer["check"]["result"]["summary"]
        self.assertEqual((summary["kb_id"], summary["model"], summary["sampled"], summary["valid"]), (fg.KB1, CHECK_REF, 3, 2))
        self.assertEqual(answer["check"]["result"]["results"][2], {"chunk_id": "c-none", "reason": "no_text"})
        # The check reads no store.
        self.assertEqual(self.gateway.recorded(), [])

    def test_embedding_check_verdicts_and_reuse(self):
        answer = self.check([])
        self.assertEqual(answer["check"], {"status": False, "result": "No embedded chunks are available to compare."})
        answer = self.check([check_sample("c1", "alpha", fg.vec("other", 2048))])
        self.assertEqual((answer["check"]["status"], answer["check"]["result"]["code"]), ("not_effective", 10))
        answer = self.check([check_sample("c1", "alpha", [0.5, 1.0])])
        self.assertEqual(answer["check"], {"status": False, "result": "Embedding failure. The dimension (2048) of "
                                                                      "given embedding model is different from the original (2)"})
        # P3: a frame the validator refuses is a boundary answer; the worker serves the next request.
        bad = check_sample("c1", "alpha", [1.0], kb_id="other")
        self.assertEqual(self.check([bad]), {"type": "result", "request_id": "req-%d" % self.counter, "ok": False,
                                             "boundary": "embedding_check_samples", "rerank_fallback": []})
        self.assertEqual(self.check([], model=dict(embedding_config(1), api_base="http://127.0.0.1:1"))["boundary"],
                         "model_endpoint")
        self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    def test_ready_frame_reports_start_up(self):
        ready = self.ready
        self.assertEqual((ready["type"], ready["protocol"]), ("ready", cq.PROTOCOL))
        self.assertGreater(ready["import_seconds"], 0)
        self.assertGreater(ready["rss_bytes"], 100 << 20)
        self.assertGreaterEqual(ready["max_rss_bytes"], ready["rss_bytes"])
        self.assertEqual(set(ready["provenance"]), {"fork_commit", "manifest_sha256"})
        sys.stderr.write("\n[query worker ready] import_seconds=%s rss_mib=%d max_rss_mib=%d executed=%s\n" % (
            ready["import_seconds"], ready["rss_bytes"] >> 20, ready["max_rss_bytes"] >> 20, ready["executed"]))

    def test_t1_text_equals_the_routes_golden(self):
        answer = self.ask([fg.KB1])
        self.assert_golden("T1 text, one dataset", answer)
        self.assertEqual(self.shapes(), ["S1", "S2"])
        self.assert_scoped()

    def test_rank_feature_is_what_label_question_returns_without_tag_kbs(self):
        # The route passes label_question(...) = None, not Dealer.retrieval's default {pagerank_fea: 10}: a
        # chunk carrying pagerank_fea keeps the golden's order and scores (the default would add 50 to c3).
        answer = self.ask([fg.KB1], cfg={"pagerank": True})
        golden = self.goldens["T1 text, one dataset"]["response"]["json"]["data"]["chunks"]
        self.assertEqual([(ch["chunk_id"], ch["similarity"]) for ch in answer["ranks"]["chunks"]],
                         [(ch["id"], ch["similarity"]) for ch in golden])

    def test_t2_two_tenants(self):
        answer = self.ask([fg.KB1, fg.KB2])
        self.assert_golden("T2 text, two datasets in two tenants (team)", answer)
        queries = [r for r in self.gateway.recorded() if r["kind"] == "query"]
        self.assertEqual(sorted(r["collection"] for r in queries), ["ragflow_" + fg.TA, "ragflow_" + fg.TB])
        for record in queries:  # every tenant collection receives the full dataset list (inventory T2)
            for prefetch in record["body"]["prefetch"]:
                kb = next(m for m in prefetch["filter"]["must"] if m.get("key") == "kb_id")
                self.assertEqual(kb["match"]["any"], [fg.KB1, fg.KB2])
        self.assert_golden("T2 order reversed", self.ask([fg.KB2, fg.KB1]))

    def test_t2_tenant_order_follows_the_dataset_ids(self):
        # F-Q-10: KB2 (tenant B) sorts before KBA2 (tenant A), so tenant B's equal-score hit comes first.
        cfg = {"tie_scores": True, "tenant_a2": True}
        self.assert_golden("T2 equal scores, tenant B's dataset id first (F-Q-10)", self.ask([fg.KBA2, fg.KB2], cfg=cfg))
        self.assert_golden("T2 equal scores, tenant B's dataset id first, request order reversed",
                           self.ask([fg.KB2, fg.KBA2], cfg=cfg))

    def test_t3_document_ids(self):
        answer = self.ask([fg.KB1], documents=[fg.D1])
        self.assert_golden("T3 document_ids", answer)
        self.assertEqual(self.shapes(), ["S1", "S10"])

    def test_t4_rerank_and_t6_paging(self):
        self.assert_golden("T4 rerank", self.ask([fg.KB1], rerank=True))
        self.assert_golden("T6 page 2, page_size 2", self.ask([fg.KB1], page=2, size=2))

    def test_the_query_tokenises_in_the_datasets_language(self):
        # Fork F-Q-15 (Dealer._set_query_language, search.py:856-868): the query is stemmed in the selected
        # datasets' language; datasets of different languages keep the English default.
        for languages, stems, other in ((("German",), GERMAN_STEMS, ENGLISH_STEMS),
                                        (("German", "English"), ENGLISH_STEMS, GERMAN_STEMS)):
            with self.subTest(languages=languages):
                frame = retrieve(self.gateway.port, self.rid(), [fg.KB1, fg.KB2][:len(languages)],
                                 question=GERMAN_QUESTION)
                for kb, language in zip(frame["kbs"], languages):
                    kb["language"] = language
                answer = self.worker.ask(frame, TOKEN_A, ())
                self.assertEqual((answer["type"], answer["request_id"]), ("result", frame["request_id"]))
                indices = sparse_query_indices(self.gateway.recorded())
                self.assertIsNotNone(indices)
                self.assertLessEqual({token_sparse_index(t) for t in stems}, indices)
                self.assertFalse({token_sparse_index(t) for t in other} & indices)

    def test_t7_zero_hit_retry(self):
        answer = self.ask([fg.KB1], cfg={"zero_text": 99})
        self.assert_golden("T7 zero hits (retry)", answer)
        self.assertEqual(self.shapes(), ["S1", "S2", "S1", "S15"])

    def test_t7d_zero_hits_with_documents_scrolls_them(self):
        answer = self.ask([fg.KB1], documents=[fg.D1], cfg={"zero_text": 99})
        self.assert_golden("T7d zero hits with document_ids (filter-only scroll)", answer)
        self.assertEqual(self.shapes(), ["S1", "S10", "S16"])

    def test_p1_scroll_continuation_is_the_first_request_plus_offset(self):
        answer = self.ask([fg.KB1], documents=[fg.D1], cfg={"zero_text": 99, "big_doc": 300, "paginate": True})
        self.assertTrue(answer["ok"], answer)
        scrolls = [r["body"] for r in self.gateway.recorded() if r["kind"] == "scroll"]
        # continuation.md, P1 (KB1/D1 as raw ids): the recorded first request and its continuation.
        first = {"filter": {"must": [{"key": "kb_id", "match": {"any": [fg.KB1]}},
                                     {"key": "doc_id", "match": {"any": [fg.D1]}},
                                     {"is_empty": {"key": "artifact_group_kind"}},
                                     {"is_empty": {"key": "navigation_kind_kwd"}}],
                            "must_not": [{"key": "available_int", "range": {"lt": 1.0}},
                                         {"key": "knowledge_graph_kwd", "match": {"any": ["entity", "relation"]}}]},
                 "limit": 256, "with_payload": True, "with_vector": False}
        self.assertEqual(scrolls, [first, dict(first, offset="d88d9602-9c73-5321-b114-d955c6a48d5a")])
        self.assertEqual(len(answer["ranks"]["chunks"]), 30)
        self.assertEqual({ch["doc_id"] for ch in answer["ranks"]["chunks"]}, {fg.D1})

    def test_t8_children_t9_groups_t13_stop_characters(self):
        self.assert_golden("T8 children (retrieval_by_children)", self.ask([fg.KB1], cfg={"children": True}))
        self.assertEqual(self.shapes(), ["S1", "S2", "S17"])
        self.assert_golden("T9 group members (group display)", self.ask([fg.KB1], cfg={"groups": True}))
        self.assertIn("S18", self.shapes())
        self.assert_golden("T13 question of stop characters", self.ask([fg.KB1], question="? ? ?"))
        self.assertIn("S14", self.shapes())

    def test_include_knowledge_compilation_false(self):
        answer = self.ask([fg.KB1], include_knowledge_compilation=False)
        self.assert_golden("include_knowledge_compilation false", answer)
        self.assertIn("S13", self.shapes())

    def test_team_and_children_looks_parents_up_in_every_tenant(self):
        # Fork F-Q-10 (_get_parent_chunk, search.py:3050-3094): the parents are looked up in every tenant's
        # collection, so each tenant's parent replaces its children; the answer is the golden's.
        answer = self.ask([fg.KB1, fg.KB2], cfg={"children": True, "children_b": True})
        self.assert_golden("team + children (F-Q-10)", answer)
        retrieves = [r for r in self.gateway.recorded() if r["kind"] == "retrieve"]
        self.assertEqual({r["collection"] for r in retrieves}, {"ragflow_" + fg.TA, "ragflow_" + fg.TB})

    def test_v1_vision(self):
        answer = self.ask([fg.KBV], vision=True, cfg={"vision": True})
        self.assert_golden("V1 vision", answer)
        shapes = self.shapes()
        self.assertEqual(sorted(set(shapes)), ["S1", "S18", "S19", "S2", "S20", "S21", "S22"])
        self.assertEqual((shapes.count("S19"), shapes.count("S20")), (2, 2))  # per-dataset and legacy collection
        self.assert_golden("V1 vision page 2", self.ask([fg.KBV], vision=True, cfg={"vision": True}, page=2, size=2))
        self.assert_scoped()

    def test_v2_vision_rerank_reads_images_through_the_gateway(self):
        answer = self.ask([fg.KBV], vision=True, rerank=True, cfg={"vision": True})
        self.assert_golden("V2 vision + rerank", answer)
        objects = [r["path"] for r in self.gateway.recorded() if r["kind"] == "object-get"]
        self.assertEqual(len(objects), 4)
        self.assertTrue(all("bucket=%s" % fg.KBV in path for path in objects), objects)
        self.assert_scoped()

    VG = {"vision": True, "visual_graph": True}

    def test_vg1_visual_graph_neighbours_equal_the_golden(self):
        answer = self.ask([fg.KBV], vision=True, cfg=self.VG)
        self.assert_golden("VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)", answer)
        shapes = self.shapes()
        self.assertEqual((shapes.count("S24/from"), shapes.count("S24/to"), shapes.count("S25")), (1, 1, 1), shapes)
        # The relation scrolls carry the request's datasets and the retrieved figures' names, no availability
        # exclusion (the rows are stored available_int 0); the fetch names the per-dataset collection, payload only.
        scrolls = [r["body"] for r in self.gateway.recorded() if shape_of(r) in ("S24/from", "S24/to")]
        # The candidates' figure names: the region point of the legacy collection keeps its own candidate key
        # (img_id), the page points collapse on (doc, page).
        names = [fg.World.figure_name(fg.DV, 1, "vp1pk"), fg.World.figure_name(fg.DV, 1, "vr1pk"),
                 fg.World.figure_name(fg.DV, 1, "vr1lg"), fg.World.figure_name(fg.DV, 2, "vp2pk")]
        for body, field in zip(scrolls, ("from_entity_kwd", "to_entity_kwd")):
            must = {m["key"]: m["match"]["any"] for m in body["filter"]["must"]}
            self.assertEqual(must, {"knowledge_graph_kwd": ["relation"], field: names, "important_kwd": ["visually_similar"],
                                    "visual_graph_kwd": ["vg1"], "kb_id": [fg.KBV]})
            self.assertNotIn("must_not", body["filter"])
            self.assertEqual({k: v for k, v in body.items() if k != "filter"}, {"limit": 256, "with_payload": True, "with_vector": False})
        fetch = [r for r in self.gateway.recorded() if shape_of(r) == "S25"][0]
        self.assertEqual(fetch["collection"], "ragflow_%s_%s_vision" % (fg.TA, fg.KBV))
        self.assertEqual(fetch["body"], {"ids": [fg.qid(p) for p in ("vctxpk", "vnb", "vn1", "vn2")],
                                         "with_payload": True, "with_vector": False})
        # The neighbours' source chunks are answered (vnb: the cross-document neighbour, admitted unrestricted).
        self.assertLessEqual({"vc4", "vc5", "vcb1"}, {ch["chunk_id"] for ch in answer["ranks"]["chunks"]})
        self.assert_scoped()

    def test_vg2_cross_document_neighbour_under_document_ids_is_dropped(self):
        # Fork F-Q-16 (search.py:724-738, 757-759): the expansion drops a neighbour outside the request's
        # documents, so the answer is the golden's, without the cross-document neighbour; the lab's gateway drops
        # the by-id answer's points of other documents as a second line.
        answer = self.ask([fg.KBV], vision=True, documents=[fg.DV], cfg=dict(self.VG, scope_documents=[fg.DV]))
        self.assert_golden(VG2_NAME, answer)
        chunks = answer["ranks"]["chunks"]
        self.assertEqual({ch["doc_id"] for ch in chunks}, {fg.DV}, chunks)
        # The fork drops the out-of-scope neighbour before its fetch: no S25 read asks for it.
        fetches = [r for r in self.gateway.recorded() if shape_of(r) == "S25"]
        self.assertGreaterEqual(len(fetches), 1)
        self.assertFalse([f for f in fetches if fg.qid("vnb") in f["body"]["ids"]], fetches)
        self.assert_scoped()

    def test_vg0_master_gate_sends_no_relation_scroll(self):
        answer = self.ask([fg.KBV], vision=True, cfg=dict(self.VG, visual_graph_enabled=False))
        self.assert_golden("VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)", answer)
        self.assertFalse([s for s in self.shapes() if s.startswith("S24") or s == "S25"], self.shapes())

    def test_vg_relation_scroll_continues_by_the_chain_rule(self):
        answer = self.ask([fg.KBV], vision=True, cfg=dict(self.VG, vg_many=300, paginate=True))
        self.assertTrue(answer["ok"], answer)
        scrolls = [r["body"] for r in self.gateway.recorded() if shape_of(r) == "S24/from"]
        self.assertEqual(len(scrolls), 2)
        self.assertEqual(scrolls[1], dict(scrolls[0], offset=scrolls[1]["offset"]))
        self.assertIsInstance(scrolls[1]["offset"], str)
        # The 300 weight-1 edges never win a neighbor_k slot: the fetch is VG1's.
        fetch = [r for r in self.gateway.recorded() if shape_of(r) == "S25"][0]
        self.assertEqual(fetch["body"]["ids"], [fg.qid(p) for p in ("vctxpk", "vnb", "vn1", "vn2")])

    def test_f_q_4_inconsistent_vision_settings_answer_code_100(self):
        # Fork F-Q-4 (search.py:472-485): datasets whose vision settings differ raise VisionSettingsConflict in
        # the route's try (code 100 with the repr, the golden); Go plans no vision model (vision.go decideVision).
        answer = self.ask([fg.KBV, fg.KBV2], cfg={"vision": True})
        golden = self.goldens["two vision datasets with different vision settings (F-Q-4)"]["response"]["json"]
        self.assertEqual((golden["code"], answer["ok"], answer["error"]["type"], answer["error"]["repr"]),
                         (100, False, "rag.nlp.search.VisionSettingsConflict", golden["message"]), answer)
        self.assertNotIn("S19", self.shapes())

    def test_vision_settings_are_the_primary_key_first_datasets(self):
        # KBV3 shares KBV's vision model and sparse settings but has vision_topk 1 and vision_sparse_topk 3: the
        # fork takes the first row of KnowledgebaseService.get_by_ids (primary-key order: KBV) in both request
        # orders, so S19/S20 keep KBV's limits (20 and 24; the SHAPES digests) and the answer is the golden's.
        for name, kbs in (("two vision datasets, one vision model, other per-dataset settings", [fg.KBV, fg.KBV3]),
                          ("two vision datasets, one vision model, other per-dataset settings, request order reversed",
                           [fg.KBV3, fg.KBV])):
            with self.subTest(case=name):
                answer = self.ask(kbs, vision=True, cfg={"vision": True})
                self.assert_golden(name, answer)
                shapes = self.shapes()
                self.assertEqual((shapes.count("S19"), shapes.count("S20")), (2, 2), shapes)

    def test_request_content_never_ends_the_worker(self):
        # A list vision_retrieval_id: one member of the fork's id set (its str()); its name lookup raises inside
        # the swallow (search.py:494-503), so the fork answers text-only with code 0 (golden). Go sends the lookup
        # failure (vision.go decideVision); the worker answers the golden and stays.
        frame = retrieve(self.gateway.port, self.rid(), [fg.KBV], vision=True, cfg={"vision_id_list": True})
        frame["models"]["vision"] = {"lookup_error": "'list' object has no attribute 'rsplit'"}
        self.assert_golden("in-try vision_retrieval_id unhashable",
                           self.worker.ask(frame, TOKEN_A, (), vision=True, vision_id_list=True))
        # A value the validation does not name (an api_base port out of range): refused, not fatal.
        frame = retrieve(self.gateway.port, self.rid(), [fg.KB1])
        frame["models"]["embedding"]["api_base"] = "http://127.0.0.1:99999"
        self.assertEqual(self.worker.ask(frame), {"type": "result", "request_id": frame["request_id"], "ok": False,
                                                  "boundary": "request_invalid", "rerank_fallback": []})
        self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    def test_unresolvable_vision_model_answers_text_only_as_the_fork(self):
        frame = retrieve(self.gateway.port, self.rid(), [fg.KBV], vision=True)
        frame["models"]["vision"] = {"lookup_error": "TenantModel id=7 is disabled."}
        answer = self.worker.ask(frame, TOKEN_A, (), vision=True)
        self.assertTrue(answer["ok"], answer)
        self.assertFalse(any(ch.get("vision_hit") for ch in answer["ranks"]["chunks"]))
        self.assertFalse([r for r in self.gateway.recorded() if fg.collection_kind(r["collection"]).endswith("vision")])

    def test_error_frames(self):
        for question, code in (("raise:x", None), ("raise:401", 401), ("raise:str401", "401")):
            answer = self.ask([fg.KB1], question=question)
            self.assertEqual(answer["ok"], False)
            self.assertEqual(answer["error"], {"type": "harness.q1_fake_gateway.StubError",
                                               "repr": "StubError('stub failure %s')" % question,
                                               "str": "stub failure " + question, "code": code})
        answer = self.ask([fg.KB1], injections=[{"kind": "documents-exists", "status": 500}],
                          cfg={"extra_doc": self.fresh_document()})
        self.assertEqual(answer["error"], {"type": "builtins.RuntimeError", "code": None,
                                           "repr": "RuntimeError('document existence read failed: HTTP 500')",
                                           "str": "document existence read failed: HTTP 500"})
        self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    def test_rerank_fallback_on_every_result(self):
        # RC-21: the fork's post-fusion fallback WARNING travels on the result frame, and only on its request's.
        frame = retrieve(self.gateway.port, "rerank-fallback-1", [fg.KB1], rerank=True, question="fail: rerank",
                         size=3)
        produced = self.worker.ask(frame)
        if not RERANK_FALLBACK_RESULT.exists() or json.loads(RERANK_FALLBACK_RESULT.read_text()) != produced:
            self.fail("testdata/q1_rerank_fallback_result.json is not the worker's frame:\n"
                      + json.dumps(produced, indent=1, sort_keys=True))
        self.assertEqual((produced["ok"], produced["rerank_fallback"]),
                         (True, [{"kind": "multimodal", "error": "stub rerank failure"}]))
        answer = self.ask([fg.KB1], rerank=True)
        self.assertEqual((answer["ok"], answer["rerank_fallback"]), (True, []))
        # A request refused after its rerank fell back (the group display lookup, S18) still carries the records.
        answer = self.ask([fg.KB1], rerank=True, question="fail: rerank", cfg={"groups": True},
                          injections=[{"kind": "scroll", "collection_kind": "text", "status": 403}])
        self.assertEqual((answer["ok"], answer.get("refused"), answer["rerank_fallback"]),
                         (False, True, [{"kind": "multimodal", "error": "stub rerank failure"}]))
        self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    def test_boundary_answers_and_reuse(self):
        frame = retrieve(self.gateway.port, self.rid(), [fg.KBV])  # vision dataset, no vision model
        self.assertEqual(self.worker.ask(frame), {"type": "result", "request_id": frame["request_id"], "ok": False,
                                                  "boundary": "vision_model_missing", "rerank_fallback": []})
        self.assertEqual(self.gateway.recorded(), [])
        answer = self.ask([fg.KB1], rerank=True, question="deny: rerank")
        self.assertEqual((answer["ok"], answer.get("boundary")), (False, "stub_denied"))
        # An image outside the delegated datasets: the object adapter denies inside the fork's per-image
        # swallow (base64_image.py:183) and the denial still ends the request.
        answer = self.ask([fg.KBV], vision=True, rerank=True, cfg={"vision": True, "foreign_image": True})
        self.assertEqual((answer["ok"], answer.get("boundary")), (False, "object_scope"))
        self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    REFUSALS = [
        # inventory.md (d): sites that swallow a failed read into a code-0 answer.
        ("text exists", [fg.KB1], {}, {"kind": "exists", "collection_kind": "text"}, {}),
        ("vision exists (per dataset)", [fg.KBV], {"vision": True}, {"kind": "exists", "collection_kind": "vision"},
         {"vision": True}),
        ("vision exists (legacy)", [fg.KBV], {"vision": True}, {"kind": "exists", "collection_kind": "legacy_vision"},
         {"vision": True}),
        ("PUT index", [fg.KB1], {}, {"kind": "WRITE:create-payload-index"}, {}),
        ("text group lookup S18", [fg.KB1], {"groups": True}, {"kind": "scroll", "collection_kind": "text"}, {}),
        ("vision group lookup S22", [fg.KBV], {"vision": True}, {"kind": "scroll", "collection_kind": "vision"},
         {"vision": True}),
        ("rerank image read", [fg.KBV], {"vision": True}, {"kind": "object-get"}, {"vision": True, "rerank": True}),
        # Q1-vg: _expand_visual_neighbors swallows failures (search.py:708); in the VG world the first text scroll
        # is the S24 relation scroll and the vision retrieve is S25.
        ("visual-graph relation scroll S24", [fg.KBV], dict(VG), {"kind": "scroll", "collection_kind": "text"}, {"vision": True}),
        ("visual-graph neighbour fetch S25", [fg.KBV], dict(VG), {"kind": "retrieve", "collection_kind": "vision"}, {"vision": True}),
        # Sites that fail the request anyway (code 100 in the fork): a refusal is still named as one.
        ("document existence", [fg.KB1], {"extra_doc": None}, {"kind": "documents-exists"}, {}),
        ("children retrieve S17", [fg.KB1], {"children": True}, {"kind": "retrieve"}, {}),
        ("text info", [fg.KB1], {}, {"kind": "info", "collection_kind": "text"}, {}),
    ]

    def test_refusal_at_every_swallow_site_surfaces_and_the_worker_answers_next(self):
        for name, kbs, cfg, injection, extra in self.REFUSALS:
            with self.subTest(site=name):
                if "extra_doc" in cfg:
                    cfg = dict(cfg, extra_doc=self.fresh_document())
                answer = self.ask(kbs, cfg=cfg, injections=[dict(injection, status=403)], **extra)
                self.assertEqual({k: answer[k] for k in ("ok", "refused", "rerank_fallback")},
                                 {"ok": False, "refused": True, "rerank_fallback": []}, answer)
                hits = [r for r in self.gateway.recorded() if r["kind"] == injection["kind"] and
                        injection.get("collection_kind") in (None, fg.collection_kind(r["collection"]))]
                self.assertEqual(len(hits), 1, "a refusal is never retried")
                self.assert_golden("T1 text, one dataset", self.ask([fg.KB1]))

    def test_backend_failure_at_the_text_exists_raises_as_in_the_fork(self):
        # Not a refusal: RC-464 (invariant 315) makes search's existence check strict, so a persistent 500 on the
        # text collection's exists is the fork's exception, not "no chunks" (qdrant_conn.py:1624-1626).
        answer = self.ask([fg.KB1], injections=[{"kind": "exists", "collection_kind": "text", "status": 500, "times": 99}])
        self.assertFalse(answer["ok"], answer)
        self.assertEqual(answer["error"]["type"], "qdrant_client.http.exceptions.UnexpectedResponse", answer)
        self.assertIn("500", answer["error"]["str"])

    def test_backend_failure_at_a_swallow_site_stays_fork_behaviour(self):
        # Q1-vg: a persistent 500 on the relation scroll (S24) is swallowed into "genuine vision hits only"
        # (search.py:849-851): the answer is VG0's world minus nothing but the neighbours.
        answer = self.ask([fg.KBV], vision=True, cfg=self.VG,
                          injections=[{"kind": "scroll", "collection_kind": "text", "status": 500, "times": 2}])
        self.assertTrue(answer["ok"], answer)
        self.assertFalse([ch["chunk_id"] for ch in answer["ranks"]["chunks"] if ch.get("vision_hit") and ch["chunk_id"] in ("vc4", "vc5", "vcb1")])
        self.assertNotIn("S25", self.shapes())

    def test_two_users_share_nothing_but_existence(self):
        a = self.ask([fg.KB1], token=TOKEN_A)
        self.assertTrue(a["ok"])
        self.assert_scoped(TOKEN_A)
        b = self.ask([fg.KB2], token=TOKEN_B)
        self.assertTrue(b["ok"])
        self.assert_scoped(TOKEN_B)
        self.assertEqual({ch["kb_id"] for ch in b["ranks"]["chunks"]}, {fg.KB2})
        self.assertEqual([r["collection"] for r in self.gateway.recorded() if r["kind"] == "query"], ["ragflow_" + fg.TB])


class SingleWorker(unittest.TestCase):
    """A worker started for one test (mutations, protocol errors, real SPLADE)."""

    def run_worker(self, *flags):
        gateway = fg.FakeGateway()
        worker = WorkerProcess(gateway, *flags)
        self.addCleanup(gateway.close)
        self.addCleanup(lambda: worker.close() if worker.process.returncode is None else None)
        ready = worker.start()
        self.assertEqual(ready["type"], "ready", ready)
        return gateway, worker

    def golden(self, name):
        goldens, id_map = golden_cases()
        return goldens[name]["response"]["json"], id_map


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class StagesThreeTests(SingleWorker):
    """RC-247 (invariant 262): a stages-3 vision query (the TCM fixture's toolkit on) reads each collection's schema
    first; a collection with vision_global gets the split stage 1 (S23s), one without gets S19. One fresh worker per
    case, so its sequence holds every existence read; the sequences are STAGES3_GOLDEN, recorded from these tests
    (docs/develop/audits/rc247_lab_port_20261126/record_g)."""
    PER_DATASET = "ragflow_%s_%s_vision" % (fg.TA, fg.KBV)
    LEGACY = "ragflow_%s_vision" % fg.TA

    def run_case(self, cfg):
        gateway, worker = self.run_worker()
        answer = worker.ask(retrieve(gateway.port, "s3", [fg.KBV], vision=True, cfg=cfg), TOKEN_A, (), **cfg)
        self.assertTrue(answer["ok"], answer)
        records = gateway.recorded()
        self.assertEqual([s for s in map(shape_of, records) if s and s.startswith("unrecorded")], [])
        maxsim = [r for r in records if r["kind"] == "query" and "prefetch" in r["body"] and
                  fg.collection_kind(r["collection"]).endswith("vision")]
        for record in maxsim:  # the schema read comes right before each MaxSim query
            before = records[records.index(record) - 1]
            self.assertEqual((before["method"], before["kind"], before["collection"]), ("GET", "info", record["collection"]))
        return gateway, answer, records, maxsim

    def assert_golden_sequence(self, records, case):
        golden = json.loads(STAGES3_GOLDEN.read_text(encoding="utf-8"))["cases"][case]
        sent = [{"method": r["method"], "path": r["path"], "body": fg.truncated(r["body"])} for r in records]
        self.assertEqual(sent, golden)

    def test_with_global_splits_stage_one_and_returns_points_with_and_without_it(self):
        gateway, _, records, maxsim = self.run_case({"vision": True, "stages": 3, "vision_global": True})
        self.assertEqual([(r["collection"], shape_of(r)) for r in maxsim], [(self.PER_DATASET, "S23s"), (self.LEGACY, "S19")])
        # vp1pk and vr1pk hold the global vector and pass the cascade, vp2pk does not and passes the plain branch:
        # all three come back. vforg/vforp (another dataset, one with the global vector) stay out by the base
        # filter; vctxpk and vg1 by its exclusions.
        points = gateway.world.store[self.PER_DATASET]

        def ids(node):
            return [p["payload"]["id"] for p in points if p["searchable"] and fg.body_ok(p, node)]
        cascade, plain = maxsim[0]["body"]["prefetch"]
        self.assertEqual((ids(cascade), ids(plain)), (["vp1pk", "vr1pk"], ["vp2pk"]))
        # A set: real Qdrant ranks the union by MaxSim, the fake answers in store order.
        self.assertEqual(set(maxsim[0]["answered"]), {fg.qid(p) for p in ("vp1pk", "vr1pk", "vp2pk")})
        self.assert_golden_sequence(records, "with_global")

    def test_without_global_sends_the_two_stage_body(self):
        _, answer, records, maxsim = self.run_case({"vision": True, "stages": 3})
        self.assertEqual([(r["collection"], shape_of(r)) for r in maxsim], [(self.PER_DATASET, "S19"), (self.LEGACY, "S19")])
        golden, id_map = self.golden("V1 vision")
        self.assertEqual(named(route_body(answer["ranks"]), id_map), golden)
        self.assert_golden_sequence(records, "without_global")


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class SettingsMutationTests(SingleWorker):
    """Each settings-contract value unset after configure(): the pinned observation fails."""

    def test_engine_flag(self):
        gateway, worker = self.run_worker("mutate:engine")
        answer = worker.ask(retrieve(gateway.port, "m1", [fg.KBV], vision=True), TOKEN_A, (), vision=True)
        golden, id_map = self.golden("V1 vision")
        self.assertFalse(answer["ok"] and named(route_body(answer["ranks"]), id_map) == golden)
        self.assertFalse([r for r in gateway.recorded() if fg.collection_kind(r["collection"]).endswith("vision")])

    def test_text_sparse_triple(self):
        gateway, worker = self.run_worker("mutate:qdrant")
        worker.ask(retrieve(gateway.port, "m1", [fg.KB1]), TOKEN_A, ())
        self.assertNotIn("S2", [shape_of(r) for r in gateway.recorded()])

    def test_storage(self):
        gateway, worker = self.run_worker("mutate:storage")
        worker.ask(retrieve(gateway.port, "m1", [fg.KBV], vision=True, rerank=True), TOKEN_A, (), vision=True)
        self.assertEqual([r for r in gateway.recorded() if r["kind"] == "object-get"], [])

    def test_retriever(self):
        gateway, worker = self.run_worker("mutate:retriever")
        answer = worker.ask(retrieve(gateway.port, "m1", [fg.KB1]), TOKEN_A, ())
        self.assertEqual(answer["ok"], False)
        self.assertEqual(answer["error"]["type"], "builtins.AttributeError")


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class QueryLanguageMutationTests(SingleWorker):
    """The negative control of the English-query pin: a worker whose tokenizer is set to German stems the
    same question in German, so the pin's observation sees a setter on the query path."""

    def test_a_german_tokenizer_changes_the_sparse_query(self):
        gateway, worker = self.run_worker("mutate:language")
        worker.ask(german_dataset_question(gateway.port, "m1"), TOKEN_A, ())
        indices = sparse_query_indices(gateway.recorded())
        self.assertLessEqual({token_sparse_index(t) for t in GERMAN_STEMS}, indices)
        self.assertFalse({token_sparse_index(t) for t in ENGLISH_STEMS} & indices)


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class KeyWorkerTests(SingleWorker):
    """Findings 2 and 4 of review_q1b.md on the running worker. The launcher points the two key files at a
    directory under /tmp (the audit hook admits /tmp; the /run/secrets admission is pinned by KeyTests and
    ProtocolTests.test_isolation_of_query_mode) and logs the key every constructed model receives."""

    def key_dir(self, **files):
        root = tempfile.mkdtemp(prefix="q1-worker-keys-", dir="/tmp")
        self.addCleanup(shutil.rmtree, root, True)
        for name, value in files.items():
            path = os.path.join(root, {"model": "model-api-key", "rerank": "rerank-model-api-key"}[name])
            if value is IsADirectoryError:
                os.mkdir(path)
            else:
                Path(path).write_text(value, encoding="utf-8")
        return root

    @staticmethod
    def seen(root):
        path = Path(root) / "seen.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        if path.exists():
            path.unlink()
        return sorted({(entry["kind"], entry["api_key"]) for entry in map(json.loads, lines)})

    def test_rerank_never_receives_the_embedding_key(self):
        root = self.key_dir(model="embed-key-1")
        gateway, worker = self.run_worker("keys:" + root)
        golden, id_map = self.golden("T4 rerank")
        answer = worker.ask(retrieve(gateway.port, "k1", [fg.KB1], rerank=True), TOKEN_A, ())
        self.assertEqual(named(route_body(answer["ranks"]), id_map), golden)
        self.assertEqual(self.seen(root), [("embedding", "embed-key-1"), ("rerank", "")])
        keyed = retrieve(gateway.port, "k2", [fg.KB1], rerank=True)
        keyed["models"]["rerank"]["needs_key"] = True
        self.assertEqual(worker.ask(keyed, TOKEN_A, ()), {"type": "result", "request_id": "k2", "ok": False,
                                                          "boundary": "rerank_model_key", "rerank_fallback": []})
        self.assertEqual((gateway.recorded(), self.seen(root)), ([], []))

    def test_keys_are_read_once_at_start(self):
        root = self.key_dir(model="embed-key-1", rerank="rerank-key-2")
        gateway, worker = self.run_worker("keys:" + root)
        keyed = retrieve(gateway.port, "k1", [fg.KB1], rerank=True)
        keyed["models"]["rerank"]["needs_key"] = True
        answer = worker.ask(keyed, TOKEN_A, ())
        golden, id_map = self.golden("T4 rerank")
        self.assertEqual(named(route_body(answer["ranks"]), id_map), golden)
        self.assertEqual(self.seen(root), [("embedding", "embed-key-1"), ("rerank", "rerank-key-2")])
        # The secrets become unreadable after start: requests still use the keys read at start, so the vision
        # lookup inside the fork's swallow (search.py:445-454) cannot fail into a text-only answer.
        for name in ("model-api-key", "rerank-model-api-key"):
            os.unlink(os.path.join(root, name))
            os.mkdir(os.path.join(root, name))
        answer = worker.ask(retrieve(gateway.port, "k2", [fg.KBV], vision=True, rerank=True), TOKEN_A, (), vision=True)
        golden, id_map = self.golden("V2 vision + rerank")
        self.assertEqual(named(route_body(answer["ranks"]), id_map), golden)
        self.assertEqual(self.seen(root), [("embedding", "embed-key-1"), ("rerank", "rerank-key-2"),
                                           ("vision_retrieval", "embed-key-1")])

    def test_the_embedding_check_model_receives_the_embedding_key(self):
        # F-SET-4 v2 §2 (r1 F5): the check's candidate is built as retrieve builds its embedding model, with the
        # worker's model key (Go admits only a candidate whose stored key is that key).
        root = self.key_dir(model="embed-key-1", rerank="rerank-key-2")
        gateway, worker = self.run_worker("keys:" + root)
        answer = worker.ask(check_frame(gateway.port, "k1", [check_sample("c1", "alpha", fg.vec("alpha", 2048))]), TOKEN_A, ())
        self.assertEqual((answer["ok"], answer["check"]["status"]), (True, True), answer)
        self.assertEqual(self.seen(root), [("embedding", "embed-key-1")])

    def test_an_unreadable_key_fails_the_start_before_ready(self):
        for files, code in (({"model": IsADirectoryError}, "model_key"),
                            ({"model": "embed-key-1", "rerank": IsADirectoryError}, "rerank_model_key")):
            with self.subTest(code=code):
                gateway = fg.FakeGateway()
                self.addCleanup(gateway.close)
                worker = WorkerProcess(gateway, "keys:" + self.key_dir(**files))
                began = time.monotonic()
                self.assertEqual(worker.start(), {"type": "fatal", "code": code})
                self.assertLess(time.monotonic() - began, 30, "the keys are read before the fork is imported")
                self.assertEqual(worker.close(), (1, "canonical-query: %s\n" % code))
                self.assertEqual(gateway.recorded(), [])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class ProtocolTests(SingleWorker):
    def test_invalid_start_frame_is_fatal_before_any_import(self):
        gateway = fg.FakeGateway()
        self.addCleanup(gateway.close)
        worker = WorkerProcess(gateway)
        began = time.monotonic()
        worker.send(start_frame(gateway.port, settings={"qdrant": {}}))
        self.assertEqual(worker.recv(timeout=60), {"type": "fatal", "code": "qdrant_settings"})
        code, stderr = worker.close()
        self.assertEqual((code, stderr), (1, "canonical-query: qdrant_settings\n"))
        self.assertLess(time.monotonic() - began, 30)

    def test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean(self):
        gateway, worker = self.run_worker()
        worker.send({"type": "bogus"})
        self.assertEqual(worker.recv(), {"type": "fatal", "code": "frame_type"})
        code, stderr = worker.close()
        self.assertEqual(code, 1)
        self.assertTrue(stderr.endswith("canonical-query: frame_type\n"), stderr)
        gateway, worker = self.run_worker()
        self.assertEqual(worker.close()[0], 0)

    def test_isolation_of_query_mode(self):
        script = r"""
import os, resource, signal, socket, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_bootstrap as b
cpu = resource.getrlimit(resource.RLIMIT_CPU)
b.arm_input_deadline()
b.isolate(sys.argv[1])
if sys.argv[1] == "query":
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0), signal.getitimer(signal.ITIMER_REAL)
    assert resource.getrlimit(resource.RLIMIT_CPU) == cpu, resource.getrlimit(resource.RLIMIT_CPU)
else:
    assert signal.getitimer(signal.ITIMER_REAL)[0] > 60
    assert resource.getrlimit(resource.RLIMIT_CPU) != cpu
assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
assert b.MAX_FILE == 512 * 1024 * 1024
assert resource.getrlimit(resource.RLIMIT_FSIZE) == (b.MAX_FILE, b.MAX_FILE)
assert os.environ["OMP_NUM_THREADS"] == "2" and "PYTHONHASHSEED" not in os.environ, dict(os.environ)
assert open("/proc/self/oom_score_adj").read().strip() == "1000"
try:
    socket.create_connection(("127.0.0.1", 9), timeout=1)
    raise SystemExit("socket admitted")
except c.SideEffectDenied:
    pass
try:
    b.isolate("bogus")
    raise SystemExit("unknown mode admitted")
except c.BoundaryError as error:
    assert str(error) == "isolation_mode"
# The rerank key is readable in query mode only (absent here: the hook admits the open, the file is missing).
try:
    open("/run/secrets/rerank-model-api-key").close()
    assert sys.argv[1] == "query"
except FileNotFoundError:
    assert sys.argv[1] == "query"
except c.SideEffectDenied as error:
    assert sys.argv[1] != "query" and str(error) == "file_read_denied", str(error)
"""
        for mode in ("query", "index"):
            with self.subTest(mode=mode):
                done = subprocess.run([sys.executable, "-B", "-c", script, mode], capture_output=True, timeout=120,
                                      cwd=str(HERE), env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
                self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class RealModelTests(SingleWorker):
    def test_real_splade_and_real_client_construction(self):
        gateway, worker = self.run_worker("real-splade")
        answer = worker.ask(retrieve(gateway.port, "s1", [fg.KBV], vision=True), TOKEN_A, (), vision=True)
        self.assertTrue(answer["ok"], answer)
        sparse = [r["body"]["query"]["nearest"] for r in gateway.recorded() if shape_of(r) == "S20"]
        self.assertEqual(len(sparse), 2)
        self.assertNotEqual(sparse[0]["indices"], [5, 77, 1001])
        self.assertGreater(len(sparse[0]["indices"]), 3)
        # The embedding config with a `real-` name is built by the fork's model_instance (unwrapped, no
        # Langfuse): its client posts to the configured api_base -- the fake gateway, which answers 404.
        frame = retrieve(gateway.port, "s2", [fg.KB1])
        frame["models"]["embedding"].update(llm_name="real-embedding", runtime_model_name="real-embedding")
        answer = worker.ask(frame, TOKEN_A, ())
        self.assertEqual((answer["ok"], answer["error"]["type"]), (False, "common.exceptions.ModelException"), answer)
        self.assertEqual([(r["method"], r["path"], r["body"]) for r in gateway.recorded()],
                         [("POST", "/embed", {"inputs": fg.QUESTION})])

    def test_embedding_check_constructs_the_real_model_without_a_binding(self):
        # W1 with the fork's own model client and no request binding installed: the client posts the check's two
        # inputs to the configured api_base (the fake gateway answers 404) and the copied verdict catches it.
        gateway, worker = self.run_worker()
        frame = check_frame(gateway.port, "e1", [check_sample("c1", "alpha", [0.5, 1.0])])
        frame["model"].update(llm_name="real-embedding", runtime_model_name="real-embedding")
        answer = worker.ask(frame, TOKEN_A, ())
        self.assertEqual((answer["ok"], answer["check"]["status"]), (True, False), answer)
        self.assertTrue(answer["check"]["result"].startswith("Embedding failure. "), answer)
        self.assertEqual([(r["method"], r["path"]) for r in gateway.recorded()], [("POST", "/embed")])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class ForkPinTests(unittest.TestCase):
    def test_label_question_is_none_without_tag_kbs_and_usage_sites_are_the_known_ones(self):
        script = r"""
import sys
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b
b.write_inert_config()
b.load_query_modules()
from rag.app.tag import label_question
from canonical_query import KbRow
sys.path.insert(0, "/sidecar")
from harness import q1_fake_gateway as fg
rows = [KbRow(fg.kb_row(kb, {})) for kb in (fg.KB1, fg.KBV)]
assert label_question(fg.QUESTION, rows) is None
import ast, inspect
from api.db.services import llm_service
tree = ast.parse(inspect.getsource(llm_service))
sites = sorted(f.name for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
               and "increase_usage_by_id" in ast.unparse(f) and not any(
                   isinstance(g, (ast.FunctionDef, ast.AsyncFunctionDef)) and g is not f and "increase_usage_by_id" in ast.unparse(g)
                   for g in ast.walk(f)))
print(sites)
"""
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=600, cwd=str(HERE),
                              env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        # plan v2.2: usage is recorded only at these sites, each only for a config carrying a tenant_llm `id`,
        # which the worker refuses (read_request) and denies (increase_usage_by_id adapter).
        sites = eval(done.stdout.decode().strip().splitlines()[-1])
        self.assertEqual(sites, ["describe_with_prompt_and_logprobs", "encode_visual_pages", "encode_visual_query",
                                 "score_multimodal", "score_visual_query_images"])


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class VisionGenerationForkTests(unittest.TestCase):
    """P-RC267 U4 (Q12, Q14): the vendored core names each dataset's vision collection from the frame row's
    vision_generation, for a frame of two datasets at different generations: Dealer._vision_collection_names (the
    query and probe retrievals; answer mode's _hydrate_group_members and _fetch_page_frames call it too) under a query
    binding and an answer binding, and annotate_group_displays (kb.vision_generation of the row)."""

    def test_the_core_names_each_rows_generation(self):
        script = r"""
import asyncio, json, sys
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b
b.write_inert_config()
b.load_query_modules()
import canonical_answer as ca
import canonical_query as cq
from api.db.services.knowledgebase_service import KnowledgebaseService
from rag.nlp import search
from harness import q1_fake_gateway as fg
cq.install_kb_adapters(KnowledgebaseService)

def rows(generation):
    out = [fg.kb_row(kb, {"vision_generations": {fg.KBV3: generation}}) for kb in (fg.KBV, fg.KBV3)]
    for row in out:
        row["parser_config"]["artifact_enrichment_enabled"] = True
    return out

def names():
    return search.Dealer._vision_collection_names([fg.TA], [fg.KBV, fg.KBV3])

class Store:
    def __init__(self, live):
        self.live, self.seen = live, []
    def index_exist(self, idx, kb_id=None):
        self.seen.append(idx)
        return idx == self.live
    def search(self, fields, highlight, condition, match, order_by, offset, limit, idx, kb_ids):
        return idx
    def get_fields(self, res, fields):
        if res != self.live:
            return {}
        return {"g1": {"artifact_group_id": "g1", "kb_id": fg.KBV3, "doc_id": "d1", "display_img_id": "panel",
                       "artifact_group_kind": "vision"}}

def annotate(generation, live):
    cq._BOUND["current"] = cq.Binding({"token": "t" * 16, "tenant_ids": [fg.TA], "models": None, "kbs": rows(generation)})
    try:
        store = Store(live)
        chunks = [{"id": "m1", "chunk_id": "m1", "kb_id": fg.KBV3, "doc_id": "d1", "artifact_group_id": "g1"}]
        asyncio.run(search.Dealer(store).annotate_group_displays(chunks, [fg.KBV3]))
        return {"panel": chunks[0].get("group_display_image_id"), "seen": store.seen}
    finally:
        cq._BOUND["current"] = None

out = {}
cq._BOUND["current"] = cq.Binding({"token": "t" * 16, "tenant_ids": [fg.TA], "models": None, "kbs": rows(17)})
out["query"] = names()
cq._BOUND["current"] = None
with ca.bound("answer-token-0123456789", [fg.TA], rows(17)):
    out["answer"] = names()
live = "ragflow_%s_%s_g17_vision" % (fg.TA, fg.KBV3)
out["annotate_at_n"] = annotate(17, live)
out["annotate_at_m"] = annotate(3, live)
print(json.dumps(out))
"""
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=600, cwd=str(HERE),
                              env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-3000:])
        out = json.loads(done.stdout.decode().strip().splitlines()[-1])
        expected = ["ragflow_%s_%s_vision" % (fg.TA, fg.KBV), "ragflow_%s_%s_g17_vision" % (fg.TA, fg.KBV3),
                    "ragflow_%s_vision" % fg.TA]
        self.assertEqual(out["query"], expected)
        self.assertEqual(out["answer"], expected)
        # The row at N finds the vision GROUP in gN's collection; at M it looks in gM's and finds nothing.
        text = "ragflow_%s" % fg.TA
        self.assertEqual(out["annotate_at_n"], {"panel": "panel", "seen": [text, "ragflow_%s_%s_g17_vision" % (fg.TA, fg.KBV3)]})
        self.assertEqual(out["annotate_at_m"], {"panel": None, "seen": [text, "ragflow_%s_%s_g3_vision" % (fg.TA, fg.KBV3)]})


# ---------------------------------------------------------------- P-RC267 U5 (u5_design.md §4 P8w, P9-P14)
# The worlds below are the fake world's (configure) with collections injected after configure (§8 R2-4); the store of
# every existing cfg stays as it is. The cells run through the mode's real worker, QdrantConnection and FakeGateway
# and read the gateway's request log. Probe and answer mode reuse them (test_canonical_probe, test_canonical_answer).

GEN_N, GEN_M = 17, 3
DV3 = "d0c0000e" * 4  # KBV3's document in the U5 worlds (the fake world gives KBV3 none)
LEGACY_VISION = "ragflow_%s_vision" % fg.TA
U5_VG = {"vision": True, "visual_graph": True}


def vision_name(kb, generation):
    """Tenant A's per-dataset vision collection at a generation, spelled here, not through the code under test."""
    if generation:
        return "ragflow_%s_%s_g%d_vision" % (fg.TA, kb, generation)
    return "ragflow_%s_%s_vision" % (fg.TA, kb)


def u5_frame(port, rid, kbs, generations, cfg, token=TOKEN_A, **params):
    """A vision retrieve frame whose rows carry the given generations."""
    return retrieve(port, rid, kbs, token=token, vision=True, cfg=dict(cfg, vision_generations=generations), **params)


def mixed_world(gateway):
    """P8w, after configure(vision=True): KBV's points are in its g17 collection and KBV3's in its own g3 collection
    (two pages, their source text chunks in the text collection, their document known to the gateway); there is no
    unsuffixed per-dataset collection. Returns each dataset's seeded vision point ids (Qdrant ids)."""
    world, store = gateway.world, gateway.world.store
    kbv = store.pop(vision_name(fg.KBV, 0))
    store[vision_name(fg.KBV, GEN_N)] = kbv
    third = [fg.World.vision_point("w3p%d" % page, fg.KBV3, DV3, "page", page, "%s-page-%d-g3.png" % (fg.KBV3, page),
                                   ["v3c%d" % page]) for page in (1, 2)]
    store[vision_name(fg.KBV3, GEN_M)] = third
    store["ragflow_" + fg.TA] += [world.text_point("v3c%d" % page, fg.KBV3, DV3, "Third dataset page %d on cold herb "
                                                   "decoction." % page, page_num_int=[page]) for page in (1, 2)]
    gateway.cfg["extra_doc"] = DV3
    return {fg.KBV: {p["id"] for p in kbv}, fg.KBV3: {p["id"] for p in third}}


def bump_world(gateway, empty):
    """P9-P14, after configure(**U5_VG): KBV's frame row is at GEN_M while a bump has moved its points to the next
    generation's collection (g4); g3 is absent, or present and empty. Every vision site that names g3 is enabled (C2,
    sol r1 F8): the vision and sparse searches; the group annotation (KBV has artifact enrichment on, vc2 is a group
    member); the neighbour fetch (get_points_payloads: the visual graph links the legacy hits to neighbours the legacy
    collection holds); patch grounding (retrieve_vision_vectors: the legacy page points carry their image size)."""
    store = gateway.world.store
    moved = store.pop(vision_name(fg.KBV, 0))
    store[vision_name(fg.KBV, GEN_M + 1)] = moved
    if empty:
        store[vision_name(fg.KBV, GEN_M)] = []
    legacy = store[LEGACY_VISION]
    for point in legacy:
        if point["payload"]["vision_scope_kwd"] == "page":
            point["payload"].update(image_width=1000, image_height=1400)
    legacy += [copy.deepcopy(p) for p in moved if p["payload"]["id"] in ("vn1", "vn2", "vnb")]
    text = store["ragflow_" + fg.TA]
    for point in [p for p in text if p["payload"].get("knowledge_graph_kwd") == "relation"]:
        payload = point["payload"]
        if not any(str(payload.get(k, "")).endswith("pk") for k in ("from_entity_kwd", "to_entity_kwd")):
            continue
        rid = payload["id"] + "lg"
        twin = copy.deepcopy(point)
        twin["id"], twin["payload"]["id"] = fg.qid(rid), rid
        for key in ("from_entity_kwd", "to_entity_kwd"):
            twin["payload"][key] = re.sub(r"pk$", "lg", payload[key])
        text.append(twin)


def with_vector(record):
    body = record["body"] or {}
    return body.get("with_vector", body.get("with_vectors"))


def assert_mixed_generations(test, ok, chunks, recorded, seeded):
    """P8w (sol r2 R2-1): each dataset's vision collection is searched at its own row's generation and answers that
    dataset's seeded points; no other generation of either dataset is named; the output holds vision-derived chunks of
    both datasets (their page images)."""
    test.assertTrue(ok)
    for kb, generation in ((fg.KBV, GEN_N), (fg.KBV3, GEN_M)):
        queries = [r for r in recorded if r["kind"] == "query" and r["collection"] == vision_name(kb, generation)]
        test.assertTrue(queries, "no vision search of %s" % vision_name(kb, generation))
        answered = set().union(*(r.get("answered", []) for r in queries))
        test.assertTrue(answered, "the search of %s answered nothing" % vision_name(kb, generation))
        test.assertLessEqual(answered, seeded[kb])
    named = {r["collection"] for r in recorded if r["collection"]}
    for kb, generation in ((fg.KBV, 0), (fg.KBV3, 0), (fg.KBV, GEN_M), (fg.KBV3, GEN_N)):
        test.assertNotIn(vision_name(kb, generation), named)
    images = [ch.get("image_id") or "" for ch in chunks]
    test.assertTrue([i for i in images if i.startswith(fg.KBV + "-") and i.endswith("-pk.png")], images)
    test.assertTrue([i for i in images if i.startswith(fg.KBV3 + "-") and i.endswith("-g3.png")], images)


def assert_bump_window(test, ok, chunks, recorded, empty, sites=4, payload_reads=1):
    """P9-P14 (C1, C2, sol r2 F8 rest): the request names the frame row's generation (g3) and never the bump's (g4);
    an absent g3 is only probed for existence, an empty one is searched and read by id (each enabled by-id branch) and
    answers nothing; nothing raises and the answer holds the legacy collection's hits. `sites` counts the readers
    that list the names through _vision_collection_names (the retrieval's four; answer mode adds one)."""
    test.assertTrue(ok)
    g3, g4 = vision_name(fg.KBV, GEN_M), vision_name(fg.KBV, GEN_M + 1)
    test.assertEqual([r["path"] for r in recorded if r["collection"] == g4], [])
    on_g3 = [r for r in recorded if r["collection"] == g3]
    on_legacy = [r for r in recorded if r["collection"] == LEGACY_VISION]
    test.assertIn("exists", [r["kind"] for r in on_g3])
    # _vision_collection_names lists g3 before the legacy name, so each of its sites (in the retrieval: the MaxSim and
    # sparse searches, the neighbour fetch, patch grounding) reaches g3 right before it probes the legacy collection.
    # The group annotation names g3 from the row instead (kb.vision_generation), so its probe alone does not pin the
    # names.
    before_legacy = [recorded[i - 1]["collection"] for i, r in enumerate(recorded)
                     if i and r["collection"] == LEGACY_VISION and r["kind"] == "exists"]
    test.assertEqual(before_legacy, [g3] * sites)
    # The by-id branches ran (on the legacy collection), so the absent cells' negative is not vacuous.
    for rows in ([on_legacy] + ([on_g3] if empty else [])):
        kinds = [(r["kind"], with_vector(r)) for r in rows]
        test.assertIn(("retrieve", False), kinds)  # neighbour fetch, get_points_payloads
        test.assertIn(("retrieve", ["vision_late"]), kinds)  # patch grounding, retrieve_vision_vectors
    if empty:
        queries = [r for r in on_g3 if r["kind"] == "query"]
        test.assertGreaterEqual(len(queries), 2, [r["kind"] for r in on_g3])  # the MaxSim and the sparse leg
        test.assertEqual([r["answered"] for r in queries], [[]] * len(queries))
        test.assertIn("scroll", [r["kind"] for r in on_g3])  # the group annotation's lookup
        # Payload-only by-id reads of g3: the neighbour fetch, plus answer mode's _fetch_page_frames (u5_diff_sol_r1
        # U5-01: a set membership test would let one read stand for both).
        test.assertEqual(len([r for r in on_g3 if (r["kind"], with_vector(r)) == ("retrieve", False)]), payload_reads)
    else:
        test.assertEqual({r["kind"] for r in on_g3}, {"exists"})
    images = [ch.get("image_id") or "" for ch in chunks]
    test.assertTrue([i for i in images if i.endswith("-lg.png")], images)


def ask_in_world(worker, gateway, frame, cfg, build):
    """configure the world, inject the cell's collections, then send the frame (WorkerProcess.ask configures and
    sends at once)."""
    gateway.configure(frame["token"], (), **cfg)
    built = build(gateway)
    worker.send(frame)
    return worker.recv(), built


@unittest.skipUnless(LAB_RUNTIME, "the query worker imports the vendored fork only in the lab runtime")
class VisionGenerationQueryWorkerTests(unittest.TestCase):
    """P-RC267 U5 P8w (query), P9, P10: the query worker over the fake gateway."""

    @classmethod
    def setUpClass(cls):
        cls.gateway = fg.FakeGateway()
        cls.worker = WorkerProcess(cls.gateway)
        cls.ready = cls.worker.start()
        cls.counter = 0

    @classmethod
    def tearDownClass(cls):
        code, stderr = cls.worker.close()
        cls.gateway.close()
        if code != 0:
            raise AssertionError("worker exit %s: %s" % (code, stderr[-2000:]))

    def ask(self, kbs, generations, cfg, build):
        type(self).counter += 1
        frame = u5_frame(self.gateway.port, "u5-%d" % self.counter, kbs, generations, cfg)
        answer, built = ask_in_world(self.worker, self.gateway, frame, cfg, build)
        self.assertEqual((answer["type"], answer["request_id"]), ("result", frame["request_id"]))
        self.assertNotIn("error", answer)
        return answer, built

    def test_p8w_each_dataset_is_searched_at_its_rows_generation(self):
        answer, seeded = self.ask([fg.KBV, fg.KBV3], {fg.KBV: GEN_N, fg.KBV3: GEN_M}, {"vision": True}, mixed_world)
        assert_mixed_generations(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), seeded)

    def test_p9_bump_window_absent_collection(self):
        answer, _ = self.ask([fg.KBV], {fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=False))
        assert_bump_window(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), empty=False)

    def test_p10_bump_window_empty_collection(self):
        answer, _ = self.ask([fg.KBV], {fg.KBV: GEN_M}, U5_VG, lambda gateway: bump_world(gateway, empty=True))
        assert_bump_window(self, answer["ok"], answer["ranks"]["chunks"], self.gateway.recorded(), empty=True)


if __name__ == "__main__":
    unittest.main()
