"""Vision measurement harness (design r2, unit M1). Runs ONLY inside a throwaway lab-app-image container started by
`run_harness.sh` (read-only mounts from the api, the lab Qdrant network and the encoder egress). Reads only:
  * qdrant-go through an httpx transport that admits GETs and the read-only point POSTs (query, scroll, count,
    retrieve) and refuses every other request;
  * the encoder model object (HuggingFaceVisionRetrieval on the lab runtime), never LLMBundle (usage writes);
  * POST /api/v1/retrieval as the dataset owner (E-a), the one fused entry point;
  * the frozen inputs under /audit/inputs.
Writes only under /audit/res.

Subcommands:
  preflight [--pilot QID ...]   design r2 M1 preflight list; writes res/preflight.json; exit 1 on a failed gate
  encode                        one encoding per frozen question -> res/emb/<qid>.npy (+ determinism record)
  run [--only DATASET]          M2: variants (a) (b) (c), stage-1 survival, fused E-a -> res/runs.jsonl
  summarize                     C1-C3 numbers from res/runs.jsonl -> res/summary.json

The vendored code is loaded with `canonical_bootstrap.load_query_modules()` unchanged (ORM connect/execute denied).
R-a's substitutions are installed in this process only (design r2 Controls, r2 review F2).
"""
import argparse
import asyncio
import hashlib
import json
import logging
import math
import re
import socket
import sys
import time
from pathlib import Path

import numpy as np

AUDIT = Path("/audit")
INPUTS = AUDIT / "inputs"
RES = AUDIT / "res"
EMB = RES / "emb"
TOKEN_FILE = Path("/run/harness/token")
QDRANT_URL = "http://qdrant-go:6333"
API_URL = "http://ragflow-api:9380/api/v1/retrieval"
TENANT = "18ae692a25c011f0b40b0242ac140007"
DATASETS = {
    "TCM": "415b04a62bad11f1b4cf95d41b044d0b",
    "Psychology": "119fa2d4b2a511f181271de208d4ec14",
    "music": "fb3d6b9e7c4811f1b87fb7e4956d8186",
}
NAMES = {v: k for k, v in DATASETS.items()}
TOPK = 20  # live vision_topk (design r2 Cutoff)
CANDIDATE_K = 128  # live vision_candidate_k
# Variant (c) bound: Qdrant's server-side timeout plus the client's, per call (design r2 Variants (c), F6).
EXHAUSTIVE_TIMEOUT_S = 300
# E-a pinned body (design r2 Controls).
EA_BODY = {"page": 1, "page_size": 20, "similarity_threshold": 0.0, "vector_similarity_weight": 0.3}
VISION_BRANCHES = {"vision", "vision+text"}
# The page-base control (advisor/M1): captured label cap-01 is Bensky p.1110, and the captured answer quotes the
# page ("disperses wind-dampness and opens the nasal passages"). The lab re-ingested the document, so the label's
# region img_id does not exist in the lab; the control reads the label page and its neighbours by (doc, page).
PAGE_CONTROL = {"doc_id": "69f1d25c7e0911f1acc2755379fdd7ca", "page": 1110, "phrase": "opens the nasal passages"}
RELATION_FIELDS = (("knowledge_graph_kwd", "relation"), ("visual_graph_kwd", "vg1"))

LOG_RECORDS: list[dict] = []


class Capture(logging.Handler):
    """Every WARNING+ record of this process (a swallowed vendored failure must not pass unseen)."""

    def __init__(self):
        super().__init__(logging.WARNING)

    def emit(self, record):
        LOG_RECORDS.append({"logger": record.name, "level": record.levelname, "func": record.funcName,
                            "msg": record.getMessage()[:2000]})


def take_logs():
    out = list(LOG_RECORDS)
    LOG_RECORDS.clear()
    return out


# ------------------------------------------------------------------ read-only transport
READ_POST = re.compile(r"^/collections/[A-Za-z0-9_\-]+/points(/(query|scroll|count))?$")
REFUSED: list[str] = []


def readonly_transport():
    import httpx

    class ReadOnlyTransport(httpx.HTTPTransport):
        def handle_request(self, request):
            path = request.url.path
            if request.method == "GET" or (request.method == "POST" and READ_POST.fullmatch(path)):
                return super().handle_request(request)
            REFUSED.append("%s %s" % (request.method, path))
            raise PermissionError("harness: refused non-read Qdrant request %s %s" % (request.method, path))

    return ReadOnlyTransport()


def qdrant_client():
    from qdrant_client import QdrantClient
    return QdrantClient(url=QDRANT_URL, prefer_grpc=False, timeout=EXHAUSTIVE_TIMEOUT_S + 30,
                        check_compatibility=False, transport=readonly_transport())


# ------------------------------------------------------------------ frozen inputs
def load_json(name):
    return json.loads((INPUTS / name).read_text(encoding="utf-8"))


def kb_rows():
    return {row["id"]: row for row in load_json("kb_rows.json")}


def questions():
    """Every frozen question: captured, TCM eval, and the lead-written Q-F sets (queries_lead_*.json)."""
    out = []
    out.extend(load_json("queries_captured.json")["questions"])
    out.extend(load_json("queries_tcm_eval.json")["questions"])
    for path in sorted(INPUTS.glob("queries_lead_*.json")):
        out.extend(json.loads(path.read_text(encoding="utf-8"))["questions"])
    ids = [q["qid"] for q in out]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate qids in the frozen inputs")
    return out


def collection_names(kb_id, rows):
    """search.py:283-306: the per-KB generation name, then the legacy tenant-wide name."""
    gen = rows[kb_id]["vision_generation"]
    names = ["ragflow_%s_%s_vision" % (TENANT, kb_id) if not gen else "ragflow_%s_%s_g%d_vision" % (TENANT, kb_id, gen),
             "ragflow_%s_vision" % TENANT]
    return names


# ------------------------------------------------------------------ the condition (M0 §1, F6)
def vision_filter(kb_id):
    from qdrant_client import models
    return models.Filter(
        must=[models.IsEmptyCondition(is_empty=models.PayloadField(key="artifact_group_kind")),
              models.IsEmptyCondition(is_empty=models.PayloadField(key="navigation_kind_kwd")),
              models.FieldCondition(key="kb_id", match=models.MatchAny(any=[kb_id]))],
        must_not=[models.FieldCondition(key="available_int", range=models.Range(lt=1)),
                  models.FieldCondition(key="vision_context_only_b", match=models.MatchValue(value=True))])


def _empty(value):
    """IsEmpty as the vendored re-check reads it (qdrant_conn.py:514): missing, None or []."""
    return value is None or value == []


def recheck(payload, kb_id):
    """The post-limit re-check (qdrant_conn.py:1683-1699) for this condition: True keeps the point."""
    available = payload.get("available_int")
    try:  # qdrant_conn.py:475-486: missing counts as available; float() of the stored value, else reject
        if (1.0 if available is None else float(available)) < 1:
            return False
    except Exception:
        return False
    vcob = payload.get("vision_context_only_b")  # _match_field_condition membership rules (487-493)
    if vcob is True or (isinstance(vcob, list) and True in vcob):
        return False
    if not _empty(payload.get("artifact_group_kind")) or not _empty(payload.get("navigation_kind_kwd")):
        return False
    return payload.get("kb_id") == kb_id or (isinstance(payload.get("kb_id"), list) and kb_id in payload["kb_id"])


# ------------------------------------------------------------------ projection (design r2 Cutoff and projection)
def page_num(value):
    """search.py:198-207 (_page_num)."""
    if isinstance(value, list):
        if not value:
            return 0
        value = value[0]
    try:
        return int(value or 0)
    except Exception:
        return 0


def candidate_key(payload, point_id):
    """search.py:225-240 with prefer_regions False (the /retrieval route), chunk_id as to_candidates passes it."""
    doc_id = payload.get("doc_id", "")
    scope = str(payload.get("vision_scope_kwd", "") or "").strip().lower()
    chunk_id = payload.get("vision_region_chunk_id_kwd") or point_id
    if scope == "group":
        group_id = payload.get("artifact_group_id") or chunk_id
        if group_id:
            return "%s::group::%s" % (doc_id, group_id)
    if scope == "region":
        region_id = payload.get("img_id") or payload.get("vision_region_chunk_id_kwd") or chunk_id
        if region_id:
            return "%s::region::%s" % (doc_id, region_id)
    return "%s::%d" % (doc_id, page_num(payload.get("page_num_int")))


def point_record(point):
    payload = point.payload or {}
    # The hit id the vendored store reports (qdrant_conn.py:191-195): the payload's chunk id, else the point id.
    pid = str(payload["id"]) if payload.get("id") is not None else str(point.id)
    return {"id": pid, "score": float(point.score), "doc_id": payload.get("doc_id", ""),
            "page": page_num(payload.get("page_num_int")), "scope": payload.get("vision_scope_kwd") or "page",
            "key": candidate_key(payload, pid), "img_id": payload.get("img_id", ""),
            "source_chunk_ids": list(payload.get("source_chunk_ids_kwd") or [])}


def dedup(points):
    """to_candidates (search.py:677-714): first point per candidate_key, in order."""
    seen, out = set(), []
    for p in points:
        if p["key"] in seen:
            continue
        seen.add(p["key"])
        out.append(p)
    return out


def pages_of(points):
    return [[p["doc_id"], p["page"]] for p in points]


# ------------------------------------------------------------------ the variants: one raw request builder
def _query(client, kb_id, rows, vector, variant, limit):
    """One query shape per variant over the collections the live lane resolves; hits merged by score, as
    qdrant_conn.py:1792-1802 merges collections. (b) puts the condition on the prefetch only (F6)."""
    from qdrant_client import models
    flt = vision_filter(kb_id)
    q = vector.tolist()
    hits, dropped = [], 0
    for name in collection_names(kb_id, rows):
        if not client.collection_exists(name):
            continue
        kwargs = dict(collection_name=name, limit=limit, with_payload=True, with_vectors=False)
        if variant == "b":
            kwargs.update(query=q, using="vision_late",
                          prefetch=[models.Prefetch(query=q, using="vision_dense", filter=flt, limit=CANDIDATE_K)])
        elif variant == "a":
            kwargs.update(query=q, using="vision_dense", query_filter=flt)
        elif variant == "s1":
            kwargs.update(query=q, using="vision_dense", query_filter=flt)
        elif variant == "c":
            kwargs.update(query=q, using="vision_late", query_filter=flt, timeout=EXHAUSTIVE_TIMEOUT_S)
        else:
            raise ValueError(variant)
        for point in client.query_points(**kwargs).points:
            if recheck(point.payload or {}, kb_id):
                hits.append(point_record(point))
            else:
                dropped += 1
    return hits, dropped


def variant(client, kb_id, rows, vector, name):
    """Returns the variant's point list at the cutoff. (b) is the live shape exactly (limit 20, Qdrant's order);
    (a) and (c) fetch one point more so a tie at rank 20 is broken by point id and flagged."""
    if name == "s1":
        hits, dropped = _query(client, kb_id, rows, vector, "s1", CANDIDATE_K)
        hits.sort(key=lambda h: -h["score"])
        return {"points": hits[:CANDIDATE_K], "dropped": dropped}
    if name == "b":
        hits, dropped = _query(client, kb_id, rows, vector, "b", TOPK)
        hits.sort(key=lambda h: -h["score"])
        top = hits[:TOPK]
        return {"points": top, "dropped": dropped, "tie_at_cutoff": None}
    hits, dropped = _query(client, kb_id, rows, vector, name, TOPK + 1)
    hits.sort(key=lambda h: (-h["score"], h["id"]))
    tie = len(hits) > TOPK and hits[TOPK - 1]["score"] == hits[TOPK]["score"]
    return {"points": hits[:TOPK], "dropped": dropped, "tie_at_cutoff": bool(tie)}


# ------------------------------------------------------------------ encoder
def encoder(modules):
    """The lab's model object as the worker builds it (models.go buildConfig; tenant_llm_service.model_instance),
    without LLMBundle; the key is the worker's own source (canonical_index.model_key, empty in the lab)."""
    sys.path.insert(0, "/sidecar")
    import canonical_index
    from canonical import SideEffectDenied
    mod = modules["tenant_llm_service"]
    # The worker's own model-construction adapter (canonical_query.py:573-575): the ORM-free constructor body,
    # and usage accounting denied.
    canonical_index.install_model_construction(mod.TenantLLMService, mod.TenantLangfuseService)

    def no_usage(*args, **kwargs):
        raise SideEffectDenied("usage_accounting")

    mod.TenantLLMService.increase_usage_by_id = staticmethod(no_usage)
    tenant_llm = mod.TenantLLMService
    cfg = {"llm_factory": "HuggingFace", "llm_name": "jinaai/jina-embeddings-v4", "model_type": canonical_index.VISION_MODEL_TYPE,
           "api_base": "http://model-egress:18080", "max_tokens": 4096, "profile": None,
           "runtime_model_name": "jinaai/jina-embeddings-v4", "api_key": canonical_index.model_key()}
    model = tenant_llm.model_instance(cfg)
    if model is None or getattr(model, "remote_runtime", None) is None:
        raise SystemExit("encoder: the model object is not the remote runtime (%r)" % type(model))
    return model


def encode_one(model, question):
    vec, _tokens = model.encode_visual_query(question)
    arr = np.asarray(vec, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[1] != 128:
        raise RuntimeError("encoder returned shape %r" % (arr.shape,))
    return arr


def emb_path(qid):
    return EMB / ("%s.npy" % qid)


def load_emb(qid):
    return np.load(emb_path(qid))


# ------------------------------------------------------------------ vendored modules and R-a
def load_vendored():
    """The query worker's module load. isolate("query") is not called: it installs the worker sandbox (audit hook
    on files and sockets, rlimits) that would also refuse this harness's reads. Its environment and the inert ORM
    config (canonical_bootstrap.py:333-357) are reproduced here; the ORM deny comes from load_query_modules."""
    import os
    sys.path.insert(0, "/sidecar")
    from canonical_bootstrap import load_query_modules, write_inert_config
    os.environ.update(PATH="/lab-python/bin:/usr/bin:/bin", HOME="/tmp", TMPDIR="/tmp", PYTHONDONTWRITEBYTECODE="1",
                      HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME="/lab-hf", HF_HUB_DISABLE_TELEMETRY="1",
                      CUDA_VISIBLE_DEVICES="", DEVICE="cpu",
                      NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data",
                      LITELLM_LOCAL_MODEL_COST_MAP="True", DB_TYPE="mysql", OMP_NUM_THREADS="2",
                      OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false")
    sys.dont_write_bytecode = True
    write_inert_config()
    modules = load_query_modules()  # unchanged: peewee connect/execute denied, chdir(VENDOR)
    return modules


def vendored_connection():
    """The fork's QdrantConnection without its connecting constructor (canonical_index.qdrant_connection's pattern),
    pointed at qdrant-go directly (substitution: not through the Go gateway) with the read-only transport."""
    from rag.utils.qdrant_conn import QdrantConnection
    conn = object.__new__(QdrantConnection)
    conn.logger = logging.getLogger("ragflow.qdrant_conn")
    conn.prefer_grpc = False
    conn.timeout = 60
    conn.url = QDRANT_URL
    conn.client = qdrant_client()
    return conn


class EncoderDouble:
    """R-a's encoder substitution: the stored embedding (R-a never tests live encoding)."""

    def __init__(self, vector):
        self.vector = vector
        self.calls = 0

    def encode_visual_query(self, question):
        self.calls += 1
        return self.vector, 0


class RaReference:
    """Dealer._vision_branch_candidates in this process with the design's substitutions:
    encoder double, direct Qdrant, kb rows and generations from the frozen MySQL read, sparse_model=None."""

    def __init__(self, modules, rows):
        self.modules = modules
        self.rows = rows
        kb_service = modules["knowledgebase_service"].KnowledgebaseService

        def vision_generations(kb_ids):
            # knowledgebase_service.get_vision_generations: empty ids dropped, unknown ids omitted.
            return {k: rows[k]["vision_generation"] for k in dict.fromkeys(i for i in (kb_ids or []) if i) if k in rows}

        kb_service.get_vision_generations = staticmethod(vision_generations)
        settings = modules["settings"]
        settings.DOC_ENGINE_QDRANT = True
        self.conn = vendored_connection()
        settings.docStoreConn = self.conn
        self.dealer = modules["search"].Dealer(self.conn)
        settings.retriever = self.dealer

    def candidates(self, question, kb_id, vector):
        parser_config = self.rows[kb_id]["parser_config"]
        double = EncoderDouble(vector)
        loop = asyncio.new_event_loop()
        try:
            vision, sparse, _ = loop.run_until_complete(self.dealer._vision_branch_candidates(
                question, [TENANT], [kb_id], parser_config, double, None, None))
        finally:
            loop.close()
        if double.calls != 1:
            raise RuntimeError("R-a: encoder double called %d times" % double.calls)
        if sparse:
            raise RuntimeError("R-a: sparse candidates with sparse_model=None")
        return [{"id": str(c["id"]), "key": c["candidate_key"], "source": c["source"]} for c in vision]

    def effective_inputs(self, kb_id):
        pc = self.rows[kb_id]["parser_config"]
        return {"collections": self.dealer._vision_collection_names([TENANT], [kb_id]),
                "topk": int(pc.get("vision_topk", 20) or 20), "candidate_k": int(pc.get("vision_candidate_k", 128) or 128),
                "generation": self.rows[kb_id]["vision_generation"], "stages": pc.get("vision_search_stages"),
                "score_threshold": pc.get("vision_score_threshold"), "quantization": pc.get("vision_quantization"),
                "visual_graph_enabled": pc.get("visual_graph_enabled"),
                "visual_graph_neighbor_k": pc.get("visual_graph_neighbor_k")}

    def vendored_filter(self, kb_id, collection):
        """_build_filter on the condition the lane builds plus the search loop's addition (search.py:599,
        qdrant_conn.py:1665), for comparison with the harness's own filter."""
        search = self.modules["search"].Dealer
        cond = {"available_int": 1,
                "must_not": search._exclude_navigation_points(search._exclude_group_points({"vision_context_only_b": True}))}
        cond = {**cond, "must_not": {**cond["must_not"], "vision_context_only_b": True}}
        return self.conn._build_filter(cond, [kb_id], collection)


def filters_equal(a, b):
    def norm(f):
        d = f.model_dump(exclude_none=True)
        return {k: sorted(json.dumps(x, sort_keys=True) for x in v) for k, v in d.items()}
    return norm(a) == norm(b)


# ------------------------------------------------------------------ E-a (/retrieval as the owner)
def retrieval(question, kb_id):
    import httpx
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token.startswith("Bearer "):
        token = "Bearer " + token
    body = dict(EA_BODY, question=question, dataset_ids=[kb_id])
    resp = httpx.post(API_URL, json=body, headers={"Authorization": token}, timeout=300)
    if resp.status_code != 200:
        raise RuntimeError("retrieval HTTP %d" % resp.status_code)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError("retrieval code %r: %s" % (data.get("code"), str(data.get("message"))[:300]))
    return data["data"]["chunks"]


def chunk_pages(chunk):
    """F8: a fused chunk's pages by positions[*][0]; a chunk spanning pages counts for each."""
    pages = []
    for pos in chunk.get("positions") or []:
        if isinstance(pos, (list, tuple)) and pos:
            p = page_num(pos[0])
            if p not in pages:
                pages.append(p)
    return pages


def chunk_record(chunk):
    return {"chunk_id": chunk.get("chunk_id") or chunk.get("id"), "doc_id": chunk.get("document_id") or chunk.get("doc_id"),
            "pages": chunk_pages(chunk), "page_num": chunk.get("page_num"),
            "source_branch": chunk.get("source_branch"), "image_id": chunk.get("image_id") or chunk.get("img_id")}


def rb_check(chunks, b_points):
    """R-b: every fused chunk with a vision branch maps to a (doc, page), a point id or a source_chunk_ids entry
    of (b)'s list. No order clause (r2 review F1). Zero vision chunks is inconclusive."""
    b_pages = {(p["doc_id"], p["page"]) for p in b_points}
    b_ids = {p["id"] for p in b_points}
    b_src = {cid for p in b_points for cid in p["source_chunk_ids"]}
    vision = [c for c in chunks if c["source_branch"] in VISION_BRANCHES]
    missing = []
    for c in vision:
        pages = set(c["pages"])
        if c["page_num"] is not None:
            pages.add(page_num(c["page_num"]))
        if not ({(c["doc_id"], p) for p in pages} & b_pages) and c["chunk_id"] not in b_ids and c["chunk_id"] not in b_src:
            missing.append(c)
    verdict = "inconclusive" if not vision else ("pass" if not missing else "fail")
    return {"verdict": verdict, "vision_chunks": len(vision), "missing": missing}


# ------------------------------------------------------------------ preflight
def count(client, collection, conditions):
    from qdrant_client import models
    flt = models.Filter(must=[models.FieldCondition(key=k, match=models.MatchValue(value=v)) for k, v in conditions])
    return client.count(collection, count_filter=flt, exact=True).count


def count_exists(client, collection, field, kb_id):
    from qdrant_client import models
    flt = models.Filter(must=[models.FieldCondition(key="kb_id", match=models.MatchAny(any=[kb_id]))],
                        must_not=[models.IsEmptyCondition(is_empty=models.PayloadField(key=field))])
    return client.count(collection, count_filter=flt, exact=True).count


def preflight(args):
    RES.mkdir(exist_ok=True)
    EMB.mkdir(exist_ok=True)
    logging.getLogger().addHandler(Capture())
    report = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "gates": {}, "records": {}}
    gates, rec = report["gates"], report["records"]
    rows = kb_rows()
    qs = {q["qid"]: q for q in questions()}

    def gate(name, ok, detail=None):
        gates[name] = {"ok": bool(ok), "detail": detail}
        print("%-28s %s %s" % (name, "OK  " if ok else "FAIL", "" if detail is None else json.dumps(detail, default=str)[:400]),
              flush=True)
        return ok

    # 1. qdrant-go reachable, collections re-listed.
    client = qdrant_client()
    rec["qdrant_ip"] = socket.gethostbyname("qdrant-go")
    names = sorted(c.name for c in client.get_collections().collections)
    expected = {kb: collection_names(kb, rows) for kb in DATASETS.values()}
    present = {NAMES[kb]: [n for n in cols if n in names] for kb, cols in expected.items()}
    gate("qdrant_collections", all(len(v) >= 1 and v[0] == expected[DATASETS[k]][0] for k, v in present.items()),
         {"present": present, "legacy_present": any(cols[1] in names for cols in expected.values())})

    # 1b. the read-only transport is the one in use: a PATCH on a collection name that does not exist must be
    # refused in-process (if it reached Qdrant it would be a 404 on a missing collection, no effect).
    probe = "harness_readonly_probe_nonexistent"
    try:
        client.update_collection(collection_name=probe, optimizer_config=None)
        installed = False
    except PermissionError:
        installed = True
    except Exception as error:  # qdrant_client may wrap the transport's error
        installed = "refused non-read" in repr(error)
    gate("readonly_transport_installed", installed and any(probe in r for r in REFUSED), {"refused": list(REFUSED)})
    REFUSED.clear()

    # 2. relation rows (visual graph) and mom_id still 0.
    text_coll = "ragflow_%s" % TENANT
    rel = {"%s=%s" % (k, v): count(client, text_coll, [(k, v)]) for k, v in RELATION_FIELDS}
    gate("relation_rows_zero", all(v == 0 for v in rel.values()), rel)
    mom = {}
    for name, kb in DATASETS.items():
        mom[name] = {"text": count_exists(client, text_coll, "mom_id", kb),
                     "vision": count_exists(client, expected[kb][0], "mom_id", kb),
                     "kb_control_text": client.count(text_coll, count_filter=vision_kb(kb), exact=True).count}
    gate("mom_id_zero", all(v["text"] == 0 and v["vision"] == 0 and v["kb_control_text"] > 0 for v in mom.values()), mom)

    # 3. vendored modules and the encoder model object.
    modules = load_vendored()
    model = encoder(modules)
    pilots = args.pilot or default_pilots(qs)
    t0 = time.monotonic()
    first = encode_one(model, qs[pilots[0]]["question"])
    rec["encode_seconds"] = round(time.monotonic() - t0, 3)
    gate("encoder_answers", first.shape[0] > 0, {"shape": list(first.shape)})
    second = encode_one(model, qs[pilots[0]]["question"])
    same = first.shape == second.shape and first.tobytes() == second.tobytes()
    gate("encoding_deterministic", True, {"byte_identical": same,
                                         "max_abs_diff": None if first.shape != second.shape else float(np.max(np.abs(first - second))),
                                         "policy": "embedding computed once and stored either way (res/emb)"})

    # 4. R-a constructs; harness filter equals the vendored filter.
    ra = RaReference(modules, rows)
    for name, kb in DATASETS.items():
        rec.setdefault("ra_inputs", {})[name] = ra.effective_inputs(kb)
    flt_ok = all(filters_equal(vision_filter(kb), ra.vendored_filter(kb, expected[kb][0])) for kb in DATASETS.values())
    gate("filter_equals_vendored", flt_ok)

    # 5. page_sparse: recorded, not gated here (R-a runs sparse_model=None; the fused answer shows the lane).
    # 6. per pilot: embedding stored, (b) direct vs R-a, /retrieval non-empty, fields kept, R-b.
    for qid in pilots:
        q = qs[qid]
        kb = q["dataset_id"]
        vec = encode_one(model, q["question"])
        np.save(emb_path(qid), vec)
        vec = load_emb(qid)
        b = variant(client, kb, rows, vec, "b")
        b_list = dedup(b["points"])
        take_logs()
        ref = ra.candidates(q["question"], kb, vec)
        ra_logs = take_logs()
        mine = [{"id": p["id"], "key": p["key"]} for p in b_list]
        theirs = [{"id": r["id"], "key": r["key"]} for r in ref]
        gate("ra_match_%s" % NAMES[kb], mine == theirs and len(mine) > 0,
             {"qid": qid, "n_harness": len(mine), "n_ra": len(theirs), "dropped": b["dropped"],
              "first_diff": next(({"i": i, "harness": m, "ra": t} for i, (m, t) in enumerate(zip(mine, theirs)) if m != t),
                                 None), "ra_warnings": ra_logs})
        chunks = retrieval(q["question"], kb)
        recs = [chunk_record(c) for c in chunks]
        gate("retrieval_nonempty_%s" % NAMES[kb], len(chunks) > 0, {"qid": qid, "chunks": len(chunks)})
        keys = sorted(set().union(*(c.keys() for c in chunks))) if chunks else []
        kept = "source_branch" in keys and "positions" in keys
        gate("retrieval_fields_%s" % NAMES[kb], kept, {"keys": keys})
        branches = {}
        for c in recs:
            branches[c["source_branch"]] = branches.get(c["source_branch"], 0) + 1
        rec.setdefault("fused_branches", {})[NAMES[kb]] = branches
        rb = rb_check(recs, b_list) if kept else {"verdict": "unavailable"}
        gate("rb_%s" % NAMES[kb], rb["verdict"] in ("pass", "inconclusive", "unavailable"), rb)
        mism = [c for c in recs if c["source_branch"] in VISION_BRANCHES and c["page_num"] is not None
                and page_num(c["page_num"]) not in c["pages"]]
        gate("fused_page_base_%s" % NAMES[kb], not mism, {"vision_chunks_page_num_not_in_positions": mism[:5]})
    pc = page_control(client, rows)
    gate("page_control", pc["ok"], pc)
    rec["page_sparse_seen"] = {k: v.get("page_sparse", 0) for k, v in rec.get("fused_branches", {}).items()}

    # 7. (c) timing on TCM, one query, under the bound.
    tcm_pilot = next(qid for qid in pilots if qs[qid]["dataset_id"] == DATASETS["TCM"])
    t0 = time.monotonic()
    try:
        c = variant(client, DATASETS["TCM"], rows, load_emb(tcm_pilot), "c")
        rec["exhaustive_tcm_seconds"] = round(time.monotonic() - t0, 2)
        gate("exhaustive_tcm_within_bound", len(c["points"]) == TOPK, {"seconds": rec["exhaustive_tcm_seconds"],
                                                                         "bound": EXHAUSTIVE_TIMEOUT_S})
    except Exception as error:
        rec["exhaustive_tcm_seconds"] = round(time.monotonic() - t0, 2)
        gate("exhaustive_tcm_within_bound", False, {"error": repr(error)[:300], "seconds": rec["exhaustive_tcm_seconds"]})

    rec["refused_requests"] = list(REFUSED)
    rec["warnings_outside_ra"] = take_logs()
    report["ok"] = all(g["ok"] for g in gates.values())
    (RES / "preflight.json").write_text(json.dumps(report, indent=1, default=str, ensure_ascii=False) + "\n")
    print("PREFLIGHT", "PASS" if report["ok"] else "FAIL")
    return 0 if report["ok"] else 1


def vision_kb(kb_id):
    from qdrant_client import models
    return models.Filter(must=[models.FieldCondition(key="kb_id", match=models.MatchAny(any=[kb_id]))])


def default_pilots(qs):
    """One fixed question per dataset: the first captured question of TCM and music, the first lead question of
    Psychology (captured labels cover no Psychology question)."""
    out = []
    for name in ("TCM", "music", "Psychology"):
        kb = DATASETS[name]
        cand = [q for q in qs.values() if q["dataset_id"] == kb]
        cand.sort(key=lambda q: (q["source"] != "captured", q["qid"]))
        if not cand:
            raise SystemExit("no frozen question for %s" % name)
        out.append(cand[0]["qid"])
    return out


def page_control(client, rows):
    """The page base: the label page's vision points carry the label's evidence phrase and the neighbouring pages'
    do not; every point's position_int[0][0] equals its page_num_int (the projection rule's two page sources)."""
    from qdrant_client import models
    kb = DATASETS["TCM"]
    out = {"label_page": PAGE_CONTROL["page"], "pages": {}}
    for pg in (PAGE_CONTROL["page"] - 1, PAGE_CONTROL["page"], PAGE_CONTROL["page"] + 1):
        flt = models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=PAGE_CONTROL["doc_id"])),
                                  models.FieldCondition(key="page_num_int", match=models.MatchValue(value=pg))])
        points, _ = client.scroll(collection_names(kb, rows)[0], scroll_filter=flt, limit=256, with_payload=True)
        text = " ".join(re.sub(r"\s+", " ", str(p.payload.get("content_with_weight") or "")).lower() for p in points)
        base_bad = [str(p.id) for p in points
                    if page_num((p.payload.get("position_int") or [[None]])[0][0]) != page_num(p.payload.get("page_num_int"))]
        out["pages"][pg] = {"points": len(points), "phrase": PAGE_CONTROL["phrase"] in text, "position_base_mismatch": base_bad}
    lp = out["pages"][PAGE_CONTROL["page"]]
    out["ok"] = (lp["points"] > 0 and lp["phrase"]
                 and not any(v["phrase"] for k, v in out["pages"].items() if k != PAGE_CONTROL["page"])
                 and not any(v["position_base_mismatch"] for v in out["pages"].values()))
    return out


# ------------------------------------------------------------------ encode / run / summarize
def encode(args):
    EMB.mkdir(parents=True, exist_ok=True)
    modules = load_vendored()
    model = encoder(modules)
    out = []
    for q in questions():
        path = emb_path(q["qid"])
        if path.exists():
            out.append({"qid": q["qid"], "status": "kept"})
            continue
        try:
            vec = encode_one(model, q["question"])
            np.save(path, vec)
            out.append({"qid": q["qid"], "status": "encoded", "rows": int(vec.shape[0]),
                        "sha256": hashlib.sha256(vec.tobytes()).hexdigest()})
        except Exception as error:
            out.append({"qid": q["qid"], "status": "failed", "error": repr(error)[:300]})
        print(json.dumps(out[-1]), flush=True)
    (RES / "encode.json").write_text(json.dumps(out, indent=1) + "\n")
    return 0


def run(args):
    rows = kb_rows()
    client = qdrant_client()
    out_path = RES / (args.out or "runs.jsonl")
    done = set()
    if out_path.exists():
        done = {json.loads(line)["qid"] for line in out_path.read_text().splitlines() if line.strip()}
    with out_path.open("a", encoding="utf-8") as out:
        for q in questions():
            if q["qid"] in done or (args.only and NAMES[q["dataset_id"]] != args.only) or (args.qid and q["qid"] not in args.qid):
                continue
            kb = q["dataset_id"]
            record = {"qid": q["qid"], "dataset": NAMES[kb], "errors": {}}
            if not emb_path(q["qid"]).exists():
                record["errors"]["encoder"] = "no stored embedding"
                out.write(json.dumps(record) + "\n")
                continue
            vec = load_emb(q["qid"])
            for name in ("a", "b", "s1", "c"):
                t0 = time.monotonic()
                try:
                    res = variant(client, kb, rows, vec, name)
                    if name == "s1":
                        record["s1_ids"] = [p["id"] for p in res["points"]]
                    else:
                        record[name] = res
                    record.setdefault("seconds", {})[name] = round(time.monotonic() - t0, 2)
                except Exception as error:
                    record["errors"][name] = repr(error)[:300]
            try:
                record["fused"] = [chunk_record(c) for c in retrieval(q["question"], kb)]
            except Exception as error:
                record["errors"]["fused"] = repr(error)[:300]
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            out.flush()
            print(q["qid"], NAMES[kb], sorted(record["errors"]) or "ok", record.get("seconds"), flush=True)
    return 0


def _vision_pages(res):
    """Pages of a variant's 20 points: (b) dedups by candidate_key first (live, no refill); every variant projects
    a point to (doc_id, page_num_int)."""
    pts = dedup(res["points"])
    seen, out = set(), []
    for p in pts:
        key = (p["doc_id"], p["page"])
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _fused_pages(chunks):
    seen, out = set(), []
    for c in chunks:
        for p in c["pages"]:
            key = (c["doc_id"], p)
            if key not in seen:
                seen.add(key)
                out.append(key)
    return out


def summarize(args):
    qs = {q["qid"]: q for q in questions()}
    captured = {q["qid"]: q for q in load_json("queries_captured.json")["questions"] if q["gold"]}
    anchors = [tuple(a) for a in load_json("queries_tcm_eval.json")["tcm007_anchors"]]
    recs = [json.loads(line) for line in (RES / (args.runs or "runs.jsonl")).read_text().splitlines() if line.strip()]
    per = {}
    for r in recs:
        ds = per.setdefault(r["dataset"], {"n": 0, "excluded": 0, "failed": {}, "fid_b": [], "fid_a": [],
                                           "survival": [], "recall": {"a": [], "b": [], "c": [], "fused": []},
                                           "anchor": None})
        ds["n"] += 1
        if r["errors"]:
            # Design r2 M2: a question with a failed call (encoder, Qdrant, fused) is left out of every denominator.
            for k in r["errors"]:
                ds["failed"][k] = ds["failed"].get(k, 0) + 1
            ds["excluded"] += 1
            continue
        pages = {}
        for v in ("a", "b", "c"):
            if v in r:
                pages[v] = _vision_pages(r[v])
        if "fused" in r:
            pages["fused"] = _fused_pages(r["fused"])
        if "c" in pages and "b" in pages and "a" in pages and pages["c"]:
            c_set = set(pages["c"])
            ds["fid_b"].append(len(set(pages["b"]) & c_set) / len(c_set))
            ds["fid_a"].append(len(set(pages["a"]) & c_set) / len(c_set))
        if "c" in r and "s1_ids" in r and r["c"]["points"]:
            s1 = set(r["s1_ids"])
            ds["survival"].append(sum(p["id"] in s1 for p in r["c"]["points"]) / len(r["c"]["points"]))
        gold = None
        if r["qid"] in captured:
            gold = {tuple(g) for g in captured[r["qid"]]["gold"]}
        if gold:
            for v in ("a", "b", "c", "fused"):
                ds["recall"][v].append(len(gold & set(pages[v])) / len(gold))
        if r["qid"] == "tcm-007":
            ds["anchor"] = {v: [list(a) for a in anchors if a in set(pages[v])] for v in ("a", "b", "c", "fused")}

    def mean(xs):
        return None if not xs else round(sum(xs) / len(xs), 4)

    c_failed = {r["dataset"] for r in recs if "c" in r["errors"]}
    summary = {}
    for name, ds in per.items():
        summary[name] = {"questions": ds["n"], "excluded_failed": ds["excluded"], "failed_calls": ds["failed"],
                         "fidelity20_b_vs_c": {"mean": mean(ds["fid_b"]), "n": len(ds["fid_b"])},
                         "fidelity20_a_vs_c": {"mean": mean(ds["fid_a"]), "n": len(ds["fid_a"])},
                         "stage1_survival_by_point": {"mean": mean(ds["survival"]), "n": len(ds["survival"])},
                         "page_recall20_captured": {v: {"mean": mean(x), "n": len(x)} for v, x in ds["recall"].items()},
                         "tcm007_anchors_found": ds["anchor"]}
        if name == "TCM" and name in c_failed:
            # Design r2 Variants (c), F6: a TCM exhaustive call over the bound makes TCM C1/C2 unavailable.
            for key in ("fidelity20_b_vs_c", "fidelity20_a_vs_c", "stage1_survival_by_point"):
                summary[name][key] = "unavailable: a TCM (c) call failed or exceeded the bound"
    (RES / (args.out or "summary.json")).write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight")
    p.add_argument("--pilot", nargs="*")
    sub.add_parser("encode")
    r = sub.add_parser("run")
    r.add_argument("--only", choices=sorted(DATASETS))
    r.add_argument("--qid", nargs="*")
    r.add_argument("--out", help="file under res/ (default runs.jsonl)")
    m = sub.add_parser("summarize")
    m.add_argument("--runs", help="file under res/ (default runs.jsonl)")
    m.add_argument("--out", help="file under res/ (default summary.json)")
    args = parser.parse_args()
    return {"preflight": preflight, "encode": encode, "run": run, "summarize": summarize}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
