"""Fork-side goldens of `POST /api/v1/retrieval` (Gate Q1, slice Q1-a2; review R7, Q-N4).

Loads the vendored API app (`import api.apps`: every blueprint, `settings.init_settings()`) offline and drives
the unchanged route through Quart's test client: request decoding, `@login_required`, `@add_tenant_id_to_kwargs`,
the route body, the app's error handlers and `teardown_request` all run. Prints testdata/q1_retrieval_goldens.json:
per case the request bytes, the HTTP status and the response JSON. The Go route shell (slice Q1-d) is pinned
against that file; test_retrieval_goldens.py regenerates it and diffs.

Adapters (the only replaced crossings; everything else is the vendored code):
* auth: an app `before_request` hook sets `g.user` to a strict fixture user (only `id`), which `_load_user`
  (`api/apps/__init__.py:151-230`) returns first; no MySQL. Cases with `authenticated: false` set nothing, so
  `_load_user` takes its session path, finds no user and `login_required` raises.
* stores: a fake Qdrant on loopback (filters evaluated, scores by position), MinIO host `minio.invalid` (never
  contacted; object reads served in-process), Redis replaced by an inert fake, every `*Service` class/static method
  and joint-service function served from a named fixture (FIXTURES; a subset of the inventory probe's,
  `docs/develop/audits/go_query_seam_20261008/q1a/inventory_probe.py`), passed through (PASSTHROUGH, incl. the
  world-database reads below) or failing the run (`Unmapped`).
* world database: the tenant, user_tenant, tenant_model_provider/instance/model, legacy tenant_llm and llm rows live
  in an in-memory SQLite bound to the vendored peewee models (WORLD_MODELS). The reads in WORLD_READS run their own
  queries on it, so `TenantService.get_joined_tenants_by_user_id` (`user_service.py:234-241`) and the
  `tenant_model_service` resolvers (`get_model_config_by_id`, `get_model_config_from_provider_instance`,
  `resolve_model_config`, `get_vision_model_config_by_name`, `get_tenant_default_model_by_type`,
  `get_composite_model_name_by_ids` and their helpers) run unchanged, including every `LookupError` they raise. A case
  patches rows with `world` ({table: {id: fields | null}}) and dataset columns with `kb`. During a case only SELECT
  reaches the database. Limit: SQLite compares strings case-sensitively where MySQL's default collation does not;
  every lookup here matches exactly.
* datasets and documents stay Python fixtures (`KnowledgebaseService.get_by_id`/`get_by_ids`, `DocumentService.get_by_ids`):
  `get_by_ids` is `WHERE id IN (...)` without ORDER BY (`common_service.py:322-333`); the fixture answers one row per
  id in primary-key order, as the lab MySQL 8.4.5 and production MySQL do (EXPLAIN: range on PRIMARY; production
  observed read-only on 2026-10-08).
* models: deterministic stubs built by `TenantLLMService.model_instance` (embedding 2048-d, vision multivector,
  SPLADE, rerank, chat); no network.

Data: ids, rows, payloads and texts are synthetic. Two kinds of production data are used, read-only and without
secrets or document content (provenance: testdata/q1_retrieval_fixtures/provenance.json): the TCM KB's vision
settings (`tcm_kb_parser_config.json`: its parser_config, incl. production tenant-model ids and a RAPTOR prompt) and
the schema and statistics of a production text and vision collection (`*_collection_info.json`). Those files are
byte-identical copies of `docs/develop/audits/go_query_seam_20261008/q1a/fixtures/` (the inventory probe reads
that copy); test_retrieval_goldens.py asserts the copies equal.

Determinism: the run re-executes itself under PYTHONHASHSEED=0 (`--hash-seed N` picks another seed); cases run in
one process with the store, the world database, the connection and the `Dealer` (its `_doc_exists_cache`) rebuilt
per case; `--reverse` runs the cases in reverse order (the output keeps the declared order) to show that no case
depends on another. test_retrieval_goldens.py regenerates forward, reversed and under two other seeds. Output:
sorted keys, ASCII, no timestamps; synthetic ids written as <NAME> outside the request bytes.
Hash-dependent fork behaviour would be marked `exact: false`; no case is since fork F-Q-10 (inv-180): the tenant
order is the first appearance over the datasets in id order (`dict.fromkeys` over `get_by_ids`' rows), parents are
looked up in every tenant collection, and equal-score hits across tenant collections keep that tenant order (the fake
scores tenant B's hits 0.01 lower so that only the cases recording it have ties). The highlight cases are exact: the vendored synonym lookup and highlight keywords
are ordered (F-Q-20, production bug register PB-2).

Run in the lab image (stdout is the JSON; the vendored code's own prints go to stderr):
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \\
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \\
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_retrieval_goldens.py
"""
import os
import sys

HASH_SEED = sys.argv[sys.argv.index("--hash-seed") + 1] if "--hash-seed" in sys.argv else "0"
if os.environ.get("PYTHONHASHSEED") != HASH_SEED:
    env = dict(os.environ, PYTHONHASHSEED=HASH_SEED)
    os.execve(sys.executable, [sys.executable, "-B", os.path.abspath(__file__)] + sys.argv[1:], env)

REAL_STDOUT = sys.stdout
sys.stdout = sys.stderr  # anything the vendored code prints stays out of the JSON

import asyncio  # noqa: E402
import base64  # noqa: E402
import copy  # noqa: E402
import functools  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import inspect  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import pkgutil  # noqa: E402
import socket  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import urllib.parse  # noqa: E402
import uuid  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

SIDECAR = "/sidecar"
FIXTURE_DIR = os.path.join(SIDECAR, "testdata", "q1_retrieval_fixtures")

# ---------------------------------------------------------------- synthetic world (ids, rows, payloads, texts)
TA = "a1" * 16  # requesting user = its own tenant (route: tenant_id = current_user.id)
TB = "b2" * 16  # tenant A is a normal, valid member
TC = "c3" * 16  # tenant A is not a member
TI = "d4" * 16  # tenant A's membership has role `invite`
TD = "e5" * 16  # tenant A is a normal member, the tenant is disabled
TS = "f5" * 16  # tenant A's membership has status 0 (role normal, tenant valid)
KB1 = "c0ffee01" * 4  # text, tenant A
KB2 = "c0ffee02" * 4  # text, tenant B, team
KBP = "c0ffee03" * 4  # text, tenant B, private (`me`)
KBN = "c0ffee04" * 4  # text, tenant C, team
KBI = "c0ffee05" * 4  # text, tenant I, team
KBD = "c0ffee06" * 4  # text, tenant D, team
KB0 = "c0ffee07" * 4  # text, tenant A, status 0
KBE = "c0ffee08" * 4  # text, tenant A, another embedding model
KBNE = "c0ffee09" * 4  # text, tenant A, no embedding model
KBV = "c0ffee0a" * 4  # vision, tenant A, TCM vision settings
KBV2 = "c0ffee0b" * 4  # vision, tenant A, another vision retrieval model (F-Q-4)
KBT = "c0ffee0c" * 4  # tag KB, tenant A
KBS = "c0ffee0d" * 4  # text, tenant S, team
KBV3 = "c0ffee0e" * 4  # vision, tenant A, KBV's vision model and sparse settings, its own vision_topk/vision_sparse_topk
KBA2 = "c0ffee0f" * 4  # text, tenant A, its id sorts above KB2's (tenant B): id order differs from the tenant sort
KB_UNKNOWN = "c0ffeeff" * 4
D1, D2, DX = "d0c00001" * 4, "d0c00002" * 4, "d0c000ff" * 4  # KB1; DX has points but no row
D3 = "d0c00003" * 4  # KB2
D4 = "d0c00004" * 4  # KBA2
DV, DV2, DT = "d0c0000a" * 4, "d0c0000b" * 4, "d0c0000c" * 4
DVB = "d0c0000d" * 4  # KBV's second document: holds a visual-graph neighbour of DV's figures (Q1-vg)
D_UNKNOWN = "d0c0fffe" * 4
DOCS = {D1: KB1, D2: KB1, D3: KB2, D4: KBA2, DV: KBV, DV2: KBV2, DT: KBT, DVB: KBV}
EMBD_REF = "jina-embeddings-v4@default@HuggingFace"
EMBD_REF_E = "bge-m3@default@BAAI"
RERANK_REF = "jina-reranker-m0@default@Jina"
CHAT_REF = "chat-model@default@OpenAI-API-Compatible"
VISION_REF_2 = "jina-clip-v2@default@Jina"  # KBV2's (F-Q-4)
SEARCH_ID, SEARCH_OTHER = "5e" * 16, "5f" * 16
QUESTION = "cold herb decoction"

# Model rows (tenant_model_provider / tenant_model_instance / tenant_model; legacy tenant_llm). No id contains
# "401" or "not_found": the route and server_error_response match those substrings in an exception's text.
PA_HF, PA_BAAI, PA_JINA, PA_OAI, PB_HF, PC_HF = ("f0" * 16, "f1" * 16, "f2" * 16, "f3" * 16, "f4" * 16, "f6" * 16)
IA_HF, IA_BAAI, IA_JINA, IA_OAI, IB_HF, IC_HF = ("90" * 16, "91" * 16, "92" * 16, "93" * 16, "94" * 16, "96" * 16)
EMBD_TM_ID = "e0" * 16  # tenant A's embedding model
EMBD_TM_ID_E = "e1" * 16  # tenant A's other embedding model
EMBD_TM_ID_B = "e2" * 16  # tenant B's embedding model
CHAT_TM_ID = "e3" * 16  # tenant A's default chat model
RERANK_TM_ID = "e4" * 16
VISION_TM_ID = "e6" * 16
VISION_TM_ID_2 = "e7" * 16
EMBD_TM_ID_C = "e8" * 16  # an embedding model on tenant C's provider
LEGACY_EMBD, LEGACY_CHAT, LEGACY_FOREIGN = 7, 8, 9  # tenant_llm ids (AutoField)
PROVIDERS = [  # (id, tenant, provider_name)
    (PA_HF, TA, "HuggingFace"), (PA_BAAI, TA, "BAAI"), (PA_JINA, TA, "Jina"), (PA_OAI, TA, "OpenAI-API-Compatible"),
    (PB_HF, TB, "HuggingFace"), (PC_HF, TC, "HuggingFace")]
INSTANCES = [  # (id, provider, instance_name)
    (IA_HF, PA_HF, "default"), (IA_BAAI, PA_BAAI, "default"), (IA_JINA, PA_JINA, "default"),
    (IA_OAI, PA_OAI, "default"), (IB_HF, PB_HF, "default"), (IC_HF, PC_HF, "default")]
MODELS = [  # (id, provider, instance, model_name, model_type bitmask: 1 chat, 2 embedding, 16 rerank, 128 vision_retrieval)
    (EMBD_TM_ID, PA_HF, IA_HF, "jina-embeddings-v4", 2), (EMBD_TM_ID_E, PA_BAAI, IA_BAAI, "bge-m3", 2),
    (EMBD_TM_ID_B, PB_HF, IB_HF, "jina-embeddings-v4", 2), (CHAT_TM_ID, PA_OAI, IA_OAI, "chat-model", 1),
    (RERANK_TM_ID, PA_JINA, IA_JINA, "jina-reranker-m0", 16), (VISION_TM_ID, PA_HF, IA_HF, "jinaai/jina-embeddings-v4", 128),
    (VISION_TM_ID_2, PA_JINA, IA_JINA, "jina-clip-v2", 128), (EMBD_TM_ID_C, PC_HF, IC_HF, "jina-embeddings-v4", 2)]
LEGACY_MODELS = [  # tenant_llm (id, tenant, factory, llm_name, model_type)
    (LEGACY_EMBD, TA, "HuggingFace", "jina-embeddings-v4", "embedding"),
    (LEGACY_CHAT, TA, "OpenAI-API-Compatible", "legacy-chat", "chat"),
    (LEGACY_FOREIGN, TC, "HuggingFace", "jina-embeddings-v4", "embedding")]

TENANT_STATUS = {TA: "1", TB: "1", TC: "1", TI: "1", TD: "0", TS: "1"}
TENANT_DEFAULTS = {  # tenant: (llm_id, tenant_llm_id, embd_id, tenant_embd_id)
    TA: (CHAT_REF, CHAT_TM_ID, EMBD_REF, EMBD_TM_ID), TB: ("", None, EMBD_REF, EMBD_TM_ID_B)}
MEMBERSHIPS = [  # user_tenant rows of user A (beyond its own tenant)
    {"user_id": TA, "tenant_id": TB, "role": "normal", "status": "1"},
    {"user_id": TA, "tenant_id": TI, "role": "invite", "status": "1"},
    {"user_id": TA, "tenant_id": TD, "role": "normal", "status": "1"},
    {"user_id": TA, "tenant_id": TS, "role": "normal", "status": "0"},
]
KB_TABLE = {  # id: (tenant, permission, status, embd_id, tenant_embd_id, kind)
    KB1: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "text"),
    KB2: (TB, "team", "1", EMBD_REF, EMBD_TM_ID_B, "text"),
    KBP: (TB, "me", "1", EMBD_REF, EMBD_TM_ID_B, "text"),
    KBN: (TC, "team", "1", EMBD_REF, EMBD_TM_ID_C, "text"),
    KBI: (TI, "team", "1", EMBD_REF, "", "text"),
    KBD: (TD, "team", "1", EMBD_REF, "", "text"),
    KBS: (TS, "team", "1", EMBD_REF, "", "text"),
    KB0: (TA, "me", "0", EMBD_REF, EMBD_TM_ID, "text"),
    KBE: (TA, "me", "1", EMBD_REF_E, EMBD_TM_ID_E, "text"),
    KBNE: (TA, "me", "1", "", "", "text"),
    KBV: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "vision"),
    KBV2: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "vision"),
    KBV3: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "vision"),
    KBT: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "text"),
    KBA2: (TA, "me", "1", EMBD_REF, EMBD_TM_ID, "text"),
}
ID_NAMES = {TA: "TA", TB: "TB", TC: "TC", TI: "TI", TD: "TD", TS: "TS"}
ID_NAMES.update({v: k for k, v in dict(KB1=KB1, KB2=KB2, KBP=KBP, KBN=KBN, KBI=KBI, KBD=KBD, KBS=KBS, KB0=KB0,
                                       KBE=KBE, KBNE=KBNE, KBV=KBV, KBV2=KBV2, KBV3=KBV3, KBT=KBT, KBA2=KBA2, KB_UNKNOWN=KB_UNKNOWN,
                                       D1=D1, D2=D2, DX=DX, D3=D3, D4=D4, DV=DV, DV2=DV2, DT=DT, DVB=DVB, D_UNKNOWN=D_UNKNOWN,
                                       PA_HF=PA_HF, PA_BAAI=PA_BAAI, PA_JINA=PA_JINA, PA_OAI=PA_OAI, PB_HF=PB_HF,
                                       PC_HF=PC_HF, IA_HF=IA_HF, IA_BAAI=IA_BAAI, IA_JINA=IA_JINA, IA_OAI=IA_OAI,
                                       IB_HF=IB_HF, IC_HF=IC_HF, EMBD_TM_ID=EMBD_TM_ID, EMBD_TM_ID_E=EMBD_TM_ID_E,
                                       EMBD_TM_ID_B=EMBD_TM_ID_B, CHAT_TM_ID=CHAT_TM_ID, RERANK_TM_ID=RERANK_TM_ID,
                                       VISION_TM_ID=VISION_TM_ID, VISION_TM_ID_2=VISION_TM_ID_2,
                                       EMBD_TM_ID_C=EMBD_TM_ID_C).items()})

CFG = {}  # the running case's fixture flags


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as stream:
        return json.load(stream)


# ================================================================ fake Qdrant (filter-evaluating, as the inventory probe)
def qid(external):
    try:
        uuid.UUID(str(external))
        return str(external)
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "ragflow:%s" % external))


def vec(seed, n):
    h = hashlib.sha256(seed.encode()).digest()
    return [((h[i % 32] / 255.0) - 0.5) for i in range(n)]


PAGE_SEQ = [0]


def text_point(cid, kb, doc, text, searchable=True, **extra):
    PAGE_SEQ[0] += 1  # one page per chunk: the fork keeps one text candidate per (doc, page)
    page = PAGE_SEQ[0]
    payload = {"id": cid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "doc-%s.pdf" % doc[-6:],
               "content_with_weight": text, "content_ltks": text.lower(), "title_tks": "doc " + doc[-6:],
               "available_int": 1, "page_num_int": [page], "position_int": [[page, 10, 200, 10, 60]], "top_int": [10],
               "img_id": "", "important_kwd": [], "question_kwd": [], "create_timestamp_flt": 1.7e9,
               "doc_type_kwd": "", "chunk_order_int": 0}
    payload.update(extra)
    return {"id": qid(cid), "payload": payload, "searchable": searchable, "vector": {"dense": vec(cid, 2048)}}


def vision_point(pid, kb, doc, scope, page, img, sources, searchable=True, **extra):
    payload = {"id": pid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "tcm-%s.pdf" % doc[:6], "img_id": img,
               "page_num_int": [page], "position_int": [[page, 0, 1000, 0, 1400]],
               "content_with_weight": "page %d ocr text cold herb" % page, "content_ltks": "page ocr text cold herb",
               "vision_scope_kwd": scope, "source_chunk_ids_kwd": sources, "available_int": 1,
               "doc_type_kwd": "", "important_kwd": []}
    if CFG.get("image_size"):
        # The grounding gate (inventory V4, F-Q-8): a page point's payload takes its size from the
        # image it stores (task_executor.py:1447-1450, invariant 206) or from the page-size backfill.
        payload.update(image_width=1000, image_height=1400)
    payload.update(extra)
    return {"id": qid(pid), "payload": payload, "searchable": searchable,
            "vector": {"vision_late": [vec(pid + str(i), 128) for i in range(16)],
                       "vision_dense": [vec(pid + "d" + str(i), 128) for i in range(4)]}}


def figure_name(doc, page, pid):
    return "fig:%s:%d:%s" % (doc, page, pid)  # rag/visual_graph.py figure_node_name


def graph_point(rid, kb, kind, sources, **fields):
    """A visual-graph row as production stores it (probed 2026-10-09): marker `visual_graph_kwd: vg1`, no doc_id,
    `source_id` list, `available_int: 0` (never retrieved by the availability-filtered searches)."""
    payload = {"id": rid, "kb_id": kb, "knowledge_graph_kwd": kind, "visual_graph_kwd": "vg1", "source_id": sources,
               "available_int": 0, "content_with_weight": json.dumps({"description": fields.get("important_kwd")}),
               "content_ltks": "visual graph row"}
    payload.update(fields)
    return {"id": qid(rid), "payload": payload, "searchable": False, "vector": {"dense": vec(rid, 2048)}}


def relation_point(rid, frm, to, weight, sources, rel="visually_similar"):
    return graph_point(rid, KBV, "relation", sources, from_entity_kwd=frm, to_entity_kwd=to, weight_int=weight,
                       important_kwd=[rel])


def build_store():
    PAGE_SEQ[0] = 0
    text_a, text_b = "ragflow_" + TA, "ragflow_" + TB
    store = {text_a: [], text_b: []}
    a, b = store[text_a], store[text_b]
    a += [text_point("c1", KB1, D1, "Cold herb decoction is boiled twice.", tag_kwd=["herb"]),
          text_point("c2", KB1, D1, "The decoction of cold herbs clears heat.", tag_kwd=["herb", "heat"]),
          text_point("c3", KB1, D2, "Warm herbs are used for cold patterns."),
          text_point("cx", KB1, DX, "Stale chunk of a deleted document about cold herb.")]
    a.append(text_point("cnav", KB1, D1, "Contents: cold herb .... 3", navigation_kind_kwd="toc"))
    a.append(text_point("ccomp", KB1, D2, "Compiled knowledge about cold herb decoction.", compile_kwd="summary"))
    if CFG.get("children"):
        a += [text_point("ch1", KB1, D1, "child one cold herb", mom_id="p1"),
              text_point("ch2", KB1, D1, "child two cold herb decoction", mom_id="p1"),
              text_point("p1", KB1, D1, "Parent chunk: child one cold herb. child two cold herb decoction.", searchable=False)]
    if CFG.get("children_b"):
        b += [text_point("bch1", KB2, D3, "tenant B child one cold herb", mom_id="bp1"),
              text_point("bch2", KB2, D3, "tenant B child two cold herb decoction", mom_id="bp1"),
              text_point("bp1", KB2, D3, "Tenant B parent: child one cold herb. child two cold herb decoction.",
                         searchable=False)]
    if CFG.get("groups"):
        layout = json.dumps({"width": 800, "height": 600, "members": [{"id": "cg1", "top": 0, "width": 800, "height": 300}]})
        a += [text_point("cg1", KB1, D1, "Figure 1 member: cold herb table", artifact_group_id="g1"),
              text_point("g1", KB1, D1, "GROUP: figure 1", artifact_group_id="g1", artifact_group_kind="figure_group",
                         vision_scope_kwd="group", display_img_id="%s-group-g1.png" % KB1, display_members_json=layout)]
    if CFG.get("toc"):
        a.append(text_point("ctoc", KB1, D1, json.dumps([{"level": 1, "title": "Cold herbs", "chunk_id": "c2"}]),
                            searchable=False, toc_kwd="toc"))
    if CFG.get("tags"):
        a += [text_point("t1", KBT, DT, "herb tag sample cold", tag_kwd=["herb"]),
              text_point("t2", KBT, DT, "heat tag sample", tag_kwd=["heat"])]
    b += [text_point("b1", KB2, D3, "Tenant B note on cold herb decoction.")]
    if CFG.get("tenant_a2"):
        a.append(text_point("a2c1", KBA2, D4, "Second tenant A dataset on cold herb decoction."))
    if CFG.get("vision"):
        a += [text_point("vc1", KBV, DV, "Page one text on cold herb decoction.", page_num_int=[1]),
              text_point("vc2", KBV, DV, "Region text: figure of cold herb", artifact_group_id="vg1", page_num_int=[1]),
              text_point("vc3", KBV, DV, "Second page text about warm herbs.", page_num_int=[2]),
              text_point("v2c1", KBV2, DV2, "Other vision dataset text on cold herb.", page_num_int=[1])]
        present = CFG.get("vision_collections", ("pk", "lg"))  # per-KB and/or the legacy tenant-wide collection
        for name, sfx in (("ragflow_%s_%s_vision" % (TA, KBV), "pk"), ("ragflow_%s_vision" % TA, "lg")):
            if sfx not in present:
                continue
            store[name] = [
                vision_point("vp1" + sfx, KBV, DV, "page", 1, "%s-page-1-%s.png" % (KBV, sfx), ["vc1"]),
                vision_point("vr1" + sfx, KBV, DV, "region", 1, "%s-region-1-%s.png" % (KBV, sfx), ["vc2"],
                             vision_region_chunk_id_kwd="vc2", artifact_group_id="vg1"),
                vision_point("vp2" + sfx, KBV, DV, "page", 2, "%s-page-2-%s.png" % (KBV, sfx), ["vc3"]),
                vision_point("vctx" + sfx, KBV, DV, "page", 3, "%s-page-3-%s.png" % (KBV, sfx), [], vision_context_only_b=True),
            ]
        if "pk" in present:
            store["ragflow_%s_%s_vision" % (TA, KBV)].append(
                vision_point("vg1", KBV, DV, "group", 1, "", ["vc2"], artifact_group_id="vg1",
                             artifact_group_kind="figure_group", display_img_id="%s-group-vg1.png" % KBV,
                             display_members_json=json.dumps({"width": 800, "height": 600, "members": [
                                 {"id": "vc2", "top": 0, "width": 800, "height": 300}]})))
        if CFG.get("visual_graph") and "pk" in present:
            # Q1-vg: the visual graph of KBV (rag/visual_graph.py). The vision search retrieves vp1pk (page 1),
            # vr1pk (region, page 1) and vp2pk (page 2); the neighbours are unretrieved points (searchable False):
            # vn1/vn2 on DV's pages 4/5, vnb in KBV's second document DVB, vctxpk context-only (skipped by the fork).
            # Edges from vp1pk: vctxpk (6), vnb (5) fill neighbor_k 2; vp2pk (9) is already retrieved; `adjacent`
            # rows and entity rows do not match the relation search.
            a += [text_point("vc4", KBV, DV, "Page four text on cold herb preparation.", page_num_int=[4]),
                  text_point("vc5", KBV, DV, "Page five text on herb storage.", page_num_int=[5]),
                  text_point("vcb1", KBV, DVB, "Companion volume text on cold herb decoction.", page_num_int=[7])]
            store["ragflow_%s_%s_vision" % (TA, KBV)] += [
                vision_point("vn1", KBV, DV, "page", 4, "%s-page-4-pk.png" % KBV, ["vc4"], searchable=False),
                vision_point("vn2", KBV, DV, "page", 5, "%s-page-5-pk.png" % KBV, ["vc5"], searchable=False),
                vision_point("vnb", KBV, DVB, "page", 7, "%s-page-7-pk.png" % KBV, ["vcb1"], searchable=False)]
            vp1, vr1, vp2 = figure_name(DV, 1, "vp1pk"), figure_name(DV, 1, "vr1pk"), figure_name(DV, 2, "vp2pk")
            a += [relation_point("rel1", vp1, figure_name(DV, 3, "vctxpk"), 6, [DV]),
                  relation_point("rel2", vp1, figure_name(DVB, 7, "vnb"), 5, [DV, DVB]),
                  relation_point("rel3", vr1, figure_name(DV, 4, "vn1"), 4, [DV]),
                  relation_point("rel4", figure_name(DV, 5, "vn2"), vp2, 3, [DV]),
                  relation_point("rel5", vp1, vp2, 9, [DV]),
                  relation_point("rel6", vp1, figure_name(DV, 8, "vadj"), 9, [DV], rel="adjacent"),
                  graph_point("ent1", KBV, "entity", [DV], entity_kwd=vp1, entity_type_kwd="figure", important_kwd=[vp1])]
    store["ragflow_doc_meta_" + TA] = [
        {"id": qid(D1), "searchable": True, "vector": {"dense": [0.0] * 8},
         "payload": {"id": D1, "kb_id": KB1, "meta_fields": {"author": "alice", "year": "2020"}}},
        {"id": qid(D2), "searchable": True, "vector": {"dense": [0.0] * 8},
         "payload": {"id": D2, "kb_id": KB1, "meta_fields": {"author": "bob"}}}]
    return store


STORE = {}
QUERY_COUNT = {}


def coll_info(name):
    if "_vision" in name:
        return load_fixture("vision_collection_info.json")
    info = load_fixture("text_collection_info.json")
    if name.startswith("ragflow_doc_meta_"):
        info = copy.deepcopy(info)
        info["config"]["params"]["vectors"] = {"dense": {"size": 8, "distance": "Cosine"}}
        info["config"]["params"]["sparse_vectors"] = {}
        info["payload_schema"] = {}
    return info


def cond_ok(point, c):
    if any(k in c for k in ("must", "must_not", "should")):
        return filter_ok(point, c)
    payload = point["payload"]
    if "is_empty" in c:
        v = payload.get(c["is_empty"]["key"])
        return v is None or v == []
    if "is_null" in c:
        return payload.get(c["is_null"]["key"]) is None
    if "has_id" in c:
        return point["id"] in {qid(x) for x in c["has_id"]}
    v = payload.get(c.get("key"))
    vals = v if isinstance(v, list) else [v]
    if c.get("match") is not None:
        m = c["match"]
        if "any" in m:
            return any(x in m["any"] for x in vals)
        if "value" in m:
            return m["value"] in vals
        if "except" in m:
            return not any(x in m["except"] for x in vals)
        if "text" in m:
            return any(isinstance(x, str) and m["text"].lower() in x.lower() for x in vals)
        raise ValueError("fake: unsupported match %r" % m)
    if c.get("range") is not None:
        r = c["range"]

        def ok(x):
            return all([r.get("lt") is None or x < r["lt"], r.get("lte") is None or x <= r["lte"],
                        r.get("gt") is None or x > r["gt"], r.get("gte") is None or x >= r["gte"]])
        return any(ok(x) for x in vals if isinstance(x, (int, float)))
    raise ValueError("fake: unsupported condition %r" % c)


def filter_ok(point, f):
    if not f:
        return True
    if any(not cond_ok(point, c) for c in f.get("must") or []):
        return False
    if any(cond_ok(point, c) for c in f.get("must_not") or []):
        return False
    should = f.get("should") or []
    return not should or any(cond_ok(point, c) for c in should)


def all_filters(body):
    out = []

    def walk(node):
        if isinstance(node, dict):
            if "filter" in node:
                out.append(node["filter"])
            pre = node.get("prefetch")
            for p in ([pre] if isinstance(pre, dict) else pre or []):
                walk(p)
    walk(body or {})
    return out


def classify(method, path):
    p = path.split("?")[0]
    if p.startswith("/qdrant"):
        p = p[len("/qdrant"):]
    parts = p.strip("/").split("/")
    coll = parts[1] if len(parts) > 1 and parts[0] == "collections" else None
    tail = "/".join(parts[2:])
    if coll is None:
        return ("list-collections" if p.rstrip("/") == "/collections" else "other"), coll
    if tail == "exists":
        return "exists", coll
    if tail == "" and method == "GET":
        return "info", coll
    if tail == "" and method == "PUT":
        return "WRITE:create-collection", coll
    if tail == "index":
        return "WRITE:create-payload-index", coll
    if tail in ("points/query", "points/scroll", "points/count"):
        return tail.split("/")[1], coll
    if tail == "points" and method == "POST":
        return "retrieve", coll
    return "WRITE:%s %s" % (method, tail), coll


def vectors_of(point, with_vector):
    if not with_vector:
        return None
    if with_vector is True:
        return point["vector"]
    return {k: v for k, v in point["vector"].items() if k in with_vector}


class FakeQdrant(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, payload):
        out = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _do(self, method):
        n = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(n) if n else b""
        body = json.loads(raw) if raw else None
        kind, coll = classify(method, self.path)
        points = STORE.get(coll, []) if coll else []
        code, result = 200, None
        if kind == "list-collections":
            result = {"collections": [{"name": c} for c in STORE]}
        elif kind == "exists":
            result = {"exists": coll in STORE}
        elif kind == "info":
            if coll not in STORE:
                code = 404
            else:
                result = coll_info(coll)
        elif kind == "WRITE:create-collection":
            STORE.setdefault(coll, [])
            result = True
        elif kind == "WRITE:create-payload-index":
            result = {"operation_id": 1, "status": "completed"}
        elif kind.startswith("WRITE:"):
            unmapped("qdrant " + kind)
            return self._send(500, {"status": {"error": "fake: unmapped write"}, "time": 0})
        elif kind in ("query", "scroll", "count"):
            filters = all_filters(body)
            matched = [p for p in points if (p["searchable"] or kind != "query") and all(filter_ok(p, f) for f in filters)]
            if kind == "query" and coll and not coll.endswith("_vision") and not coll.startswith("ragflow_doc_meta_"):
                QUERY_COUNT[coll] = QUERY_COUNT.get(coll, 0) + 1
                if QUERY_COUNT[coll] <= CFG.get("zero_text", 0):
                    matched = []
            offset = int(body.get("offset") or 0) if kind == "query" else 0
            page = matched[offset:offset + int(body.get("limit") or 10)]
            wv = body.get("with_vector", body.get("with_vectors"))
            rows = []
            for i, p in enumerate(page):
                row = {"id": p["id"], "version": 1, "payload": p["payload"]}
                if kind == "query":
                    # Tenant B's hits score 0.01 lower: equal scores across tenant collections keep the tenant
                    # order (first appearance over the datasets in id order, F-Q-10); `tie_scores` keeps them equal to record that.
                    lower = 0.01 if coll == "ragflow_" + TB and not CFG.get("tie_scores") else 0.0
                    row["score"] = round(0.9 - 0.05 * (i + offset) - lower, 4)
                vectors = vectors_of(p, wv)
                if vectors is not None:
                    row["vector"] = vectors
                rows.append(row)
            result = {"points": rows} if kind == "query" else (
                {"points": rows, "next_page_offset": None} if kind == "scroll" else {"count": len(matched)})
        elif kind == "retrieve":
            wanted = {str(x) for x in body.get("ids", [])}
            wv = body.get("with_vector", body.get("with_vectors"))
            result = []
            for p in points:
                if p["id"] in wanted:
                    row = {"id": p["id"], "version": 1, "payload": p["payload"]}
                    vectors = vectors_of(p, wv)
                    if vectors is not None:
                        row["vector"] = vectors
                    result.append(row)
        elif kind == "other" and method == "GET":
            result = {}  # GET / (the client's version check at connect), answered as the inventory probe does
        else:
            unmapped("qdrant %s %s" % (method, self.path))
            return self._send(500, {"status": {"error": "fake: unmapped request"}, "time": 0})
        if code != 200:
            return self._send(code, {"status": {"error": "Not found: Collection `%s` doesn't exist!" % coll}, "time": 0})
        return self._send(200, {"result": result, "status": "ok", "time": 0})

    def do_GET(self):
        self._do("GET")

    def do_POST(self):
        self._do("POST")

    def do_PUT(self):
        self._do("PUT")

    def do_PATCH(self):
        self._do("PATCH")

    def do_DELETE(self):
        self._do("DELETE")


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), FakeQdrant)
PORT = SERVER.server_address[1]
threading.Thread(target=SERVER.serve_forever, daemon=True).start()

# ================================================================ unmapped crossings fail the run
UNMAPPED = []


class Unmapped(Exception):
    """A crossing without a fixture. An ordinary Exception, so a swallowing fork site still shows up."""


def unmapped(name):
    UNMAPPED.append("%s: %s" % (CFG.get("_case", "<setup>"), name))
    return Unmapped(name)


# ================================================================ isolation (index mode) + pre-import guards
sys.path.insert(0, SIDECAR)
import canonical_bootstrap as cb  # noqa: E402

cb.isolate("index")
cb.allow_endpoint("127.0.0.1", PORT)
CONF_DIR = tempfile.mkdtemp(prefix="q1-goldens-conf-", dir="/tmp")  # per process: the test runs several at once
with open(CONF_DIR + "/service_conf.yaml", "w", encoding="utf-8") as stream:
    stream.write("mysql:\n  name: canonical_isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\n"
                 "redis: {}\n"
                 "minio:\n  host: minio.invalid:9000\n  user: golden\n  password: golden\n"
                 "qdrant:\n  host: 127.0.0.1\n  http_port: %d\n  grpc_port: 1\n  https: false\n  prefer_grpc: false\n"
                 "  timeout: 10\n  sparse_model: token\n  sparse_vocab_size: 4294967296\n  text_index_tokenizer: multilingual\n" % PORT)
os.environ["RAGFLOW_CONFIG"] = CONF_DIR + "/service_conf.yaml"
os.environ["DOC_ENGINE"] = "qdrant"

_connect = socket.socket.connect


def guarded_connect(self, address):
    # During the cases nothing but the fake Qdrant may be reached; before them (the import) the
    # bootstrap's audit hook governs, as in the inventory probe.
    if "_case" in CFG and not (isinstance(address, tuple) and address[0] == "127.0.0.1" and address[1] == PORT):
        raise unmapped("socket connect %r" % (address,))
    return _connect(self, address)


socket.socket.connect = guarded_connect

import peewee  # noqa: E402

DB_METHODS = {name: peewee.Database.__dict__[name] for name in ("connect", "execute_sql", "is_closed", "close")}


def guard_database(klass):
    def execute_sql(self, sql, params=None, *a, **k):
        raise unmapped("SQL %s" % str(sql)[:200])
    klass.connect = lambda self, *a, **k: False
    klass.execute_sql = execute_sql
    klass.is_closed = lambda self: True
    klass.close = lambda self: False


guard_database(peewee.Database)
from lab_imports import activate  # noqa: E402

activate(resource_base="/lab-assets")
from api.db import db_models  # noqa: E402

guard_database(type(db_models.DB))


class InertRedis:
    DEFAULTS = {"get": None, "set": True, "exist": False, "set_obj": True, "mget": None, "delete": True,
                "is_alive": False}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            if name == "get_or_create_secret_key":
                return args[1] if len(args) > 1 else "golden"
            if name not in self.DEFAULTS:
                raise unmapped("redis." + name)
            return self.DEFAULTS[name]
        return call


import rag.utils.redis_conn as redis_conn  # noqa: E402

REAL_REDIS, FAKE_REDIS = redis_conn.REDIS_CONN, InertRedis()
redis_conn.REDIS_CONN = FAKE_REDIS

import api.apps  # noqa: E402,F401  (settings.init_settings(), every blueprint, chunk_api via register_page)


def rebind(original, replacement):
    """Replace every module-level binding of `original` (from-imports included)."""
    for mname, module in list(sys.modules.items()):
        d = getattr(module, "__dict__", None)
        if not d or module is sys.modules[__name__]:
            continue
        for key, value in list(d.items()):
            if value is original:
                d[key] = replacement


rebind(REAL_REDIS, FAKE_REDIS)

from common import settings  # noqa: E402
from rag.nlp import search  # noqa: E402
from rag.graphrag import search as kg_search  # noqa: E402
import canonical_index as ci  # noqa: E402

settings.DOC_ENGINE_QDRANT = True
settings.QDRANT = {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}

# ---------------------------------------------------------------- object storage (multimodal rerank image reads)
from PIL import Image  # noqa: E402

_png = io.BytesIO()
Image.new("RGB", (8, 8), (200, 10, 10)).save(_png, format="PNG")
PNG = _png.getvalue()


class Storage:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            if name == "get":
                return PNG
            if name == "obj_exist":
                return True
            raise unmapped("storage." + name)
        return call


settings.STORAGE_IMPL = Storage()

# ---------------------------------------------------------------- model stubs (built by TenantLLMService.model_instance)
import numpy as np  # noqa: E402
from rag.llm.embedding_model import Base as EmbeddingBase  # noqa: E402
from rag.utils.sparse_vector import SparseVector  # noqa: E402


class EmbeddingStub(EmbeddingBase):
    def __init__(self, *a, **k):
        self.llm_name = "embedding-stub"
        self.max_length = 8192

    def encode(self, texts):
        return np.array([np.array(vec(t, 2048)) for t in texts]), 5 * len(texts)

    def encode_queries(self, text):
        v = np.array(vec(text, 2048))
        return v / np.linalg.norm(v), 5


class VisionStub:
    def encode_visual_query(self, query):
        return [vec(query + str(i), 128) for i in range(12)], 7

    def pool_multivector(self, mv):
        return vec("pool", 128)

    def pool_multivector_rows(self, mv, max_rows=32):
        return mv[:max_rows]

    def patch_layout(self, width, height, n_patches):
        # The lab's vision model is jina-embeddings-v4 behind HuggingFaceVisionRetrieval, whose patch_layout is
        # jina_v4_patch_layout (vision_retrieval_model.py, inv-206).
        from rag.llm.vision_retrieval_model import jina_v4_patch_layout
        return jina_v4_patch_layout(width, height, n_patches)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.vision_retrieval." + name)


class RerankStub:
    def supports_multimodal(self):
        return True

    def image_refusal(self, image):
        # Not served by vLLM: the Qwen2-VL contract of JinaRerank.image_refusal never applies.
        return None

    def similarity(self, query, texts):
        return np.array([0.5 + 0.01 * (len(t) % 17) for t in texts]), 11

    def score_multimodal(self, query, candidates):
        return [0.5 + 0.01 * (len(c.get("text") or "") % 17) for c in candidates], 13

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.rerank." + name)


class ChatStub:
    def __init__(self):
        self.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.is_tools = False

    async def async_chat(self, system, history, gen_conf=None, **kwargs):
        return "golden chat output", 3

    def chat(self, system, history, gen_conf=None, **kwargs):
        return "golden chat output", 3

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.chat." + name)


class SpladeStub:
    def encode_queries(self, text):
        return SparseVector(indices=[5, 77, 1001], values=[0.4, 0.3, 0.2]), 3


def model_type_of(config):
    t = config.get("model_type")
    return getattr(t, "value", t)


# ---------------------------------------------------------------- rows
class Row:
    """A strict ORM row: model columns answer; anything else fails the run."""

    def __init__(self, table, fields):
        object.__setattr__(self, "_t", table)
        object.__setattr__(self, "_f", fields)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        table, fields = object.__getattribute__(self, "_t"), object.__getattribute__(self, "_f")
        if name in fields:
            return fields[name]
        if name == "to_dict":
            return lambda: dict(fields)
        raise unmapped("row.%s.%s" % (table, name))

    def __setattr__(self, name, value):
        raise unmapped("row write %s" % name)


def model_defaults(model):
    out = {}
    for name, field in model._meta.fields.items():
        default = field.default
        out[name] = default() if callable(default) else default
    return out


TCM_PC = load_fixture("tcm_kb_parser_config.json")


def parser_config(kb_id):
    tenant, permission, status, embd, tm, kind = KB_TABLE[kb_id]
    pc = {"chunk_token_num": 512, "delimiter": "\\n", "layout_recognize": "DeepDOC", "topn_tags": 3}
    if kind == "vision":
        pc = copy.deepcopy(TCM_PC)
        if kb_id == KBV2:
            pc["vision_retrieval_id"] = VISION_REF_2
        if kb_id == KBV3:
            # Passes the consistency gate (search.py:439 compares only the model and the sparse settings) with
            # its own per-dataset settings: whichever row comes first decides them (search.py:442).
            pc.update(vision_topk=1, vision_sparse_topk=3)
        if kb_id == KBV and CFG.get("stages"):
            pc["vision_search_stages"] = CFG["stages"]
        if kb_id == KBV and CFG.get("visual_graph"):
            # Production TCM (2026-10-09): visual_graph_enabled true, visual_graph_neighbor_k 2 (Q1-vg).
            pc.update(visual_graph_enabled=CFG.get("visual_graph_enabled", True), visual_graph_neighbor_k=2)
        if kb_id == KBV and CFG.get("vision_id_list"):
            # Valid JSON, unhashable: the vision_ids set (search.py:436) raises TypeError inside the route's try.
            pc["vision_retrieval_id"] = [pc["vision_retrieval_id"]]
    if CFG.get("groups") and kb_id == KB1:
        pc["artifact_enrichment_enabled"] = True
    if CFG.get("tags") and kb_id == KB1:
        pc["tag_kb_ids"] = [KBT]
    return pc


def kb_row(kb_id):
    tenant, permission, status, embd, tm, kind = KB_TABLE[kb_id]
    fields = model_defaults(db_models.Knowledgebase)
    fields.update(id=kb_id, tenant_id=tenant, name="kb-" + kb_id[:8], embd_id=embd, tenant_embd_id=tm,
                  parser_id="naive", parser_config=parser_config(kb_id), status=status, permission=permission,
                  language="English", pagerank=0, doc_num=2, chunk_num=6, token_num=100, created_by=tenant)
    fields.update((CFG.get("kb") or {}).get(kb_id, {}))
    return Row("knowledgebase", fields)


class Query(list):
    def dicts(self):
        return list(self)


# ---------------------------------------------------------------- fixtures (the inventory's adapter list)
GET_BY_ID_CALLS = [0]


def fx_get_by_ids(ids, cols=None):
    # CommonService.get_by_ids is `WHERE id IN (...)` without ORDER BY: one row per id; rows in primary-key
    # order, as the lab MySQL 8.4.5 and production MySQL answer it (EXPLAIN: range on PRIMARY).
    return Query(kb_row(i) for i in sorted(set(ids)) if i in KB_TABLE)


def fx_get_by_id(kb_id):
    GET_BY_ID_CALLS[0] += 1
    limit = CFG.get("get_by_id_found_calls")
    if limit is not None and GET_BY_ID_CALLS[0] > limit:
        return False, None
    return (True, kb_row(kb_id)) if kb_id in KB_TABLE else (False, None)


def fx_doc_get_by_ids(ids, cols=None):
    return Query({"id": i} for i in sorted(set(ids)) if i in DOCS)


def fx_list_documents_by_ids(kb_ids):
    return [d for d, kb in DOCS.items() if kb in kb_ids]


def fx_model_instance(config, lang="Chinese", **kwargs):
    stubs = {"embedding": EmbeddingStub, "rerank": RerankStub, "vision_retrieval": VisionStub, "chat": ChatStub}
    t = model_type_of(config)
    if t not in stubs:
        raise unmapped("model_instance:" + str(t))
    return stubs[t]()


def fx_search_detail(search_id):
    if search_id == SEARCH_ID:
        return {"id": search_id, "tenant_id": TA, "search_config": {"kb_ids": [KB1], "similarity_threshold": 0.2}}
    if search_id == SEARCH_OTHER:
        return {"id": search_id, "tenant_id": TB, "search_config": {"kb_ids": [KB2]}}
    return None


def fx_increase_usage(model_id, used_tokens, *a, **k):
    raise unmapped("TenantLLMService.increase_usage_by_id")


def fx_langfuse(**kwargs):
    return None


def fx_peewee_kb_get_by_id(pk, *a, **k):
    if pk not in KB_TABLE:
        raise db_models.Knowledgebase.DoesNotExist(pk)
    return kb_row(pk)


def fx_get_vision_generations(kb_ids):
    # KnowledgebaseService.get_vision_generations (knowledgebase_service.py:495-500): empty ids dropped, an id without
    # a row omitted, no ids {}; each world row's column (its model default unless CFG["kb"] sets it).
    return {k: int(kb_row(k).vision_generation) for k in dict.fromkeys(i for i in (kb_ids or []) if i) if k in KB_TABLE}


def fx_sparse_model(mode, model_name=None):
    return None if (mode or "off").strip().lower() == "off" else SpladeStub()


FIXTURES = {
    "KnowledgebaseService.get_by_ids": fx_get_by_ids,
    "KnowledgebaseService.get_by_id": fx_get_by_id,
    "KnowledgebaseService.get_vision_generations": fx_get_vision_generations,
    "KnowledgebaseService.list_documents_by_ids": fx_list_documents_by_ids,
    "DocumentService.get_by_ids": fx_doc_get_by_ids,
    "TenantLLMService.model_instance": fx_model_instance,
    "TenantLLMService.increase_usage_by_id": fx_increase_usage,
    "TenantLangfuseService.filter_by_tenant": fx_langfuse,
    "SearchService.get_detail": fx_search_detail,
    "peewee:Knowledgebase.get_by_id": fx_peewee_kb_get_by_id,
    "vision_sparse.get_vision_sparse_model": fx_sparse_model,
}
# Vendored service reads that run unchanged against the world database (WORLD_MODELS bound to it).
WORLD_READS = (
    "TenantService.get_joined_tenants_by_user_id", "TenantService.get_by_id",
    "TenantModelService.get_by_id", "TenantModelService.get_by_ids",
    "TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name",
    "TenantModelProviderService.get_by_id", "TenantModelProviderService.get_by_ids",
    "TenantModelProviderService.get_by_tenant_id_and_provider_name",
    "TenantModelInstanceService.get_by_id", "TenantModelInstanceService.get_by_ids",
    "TenantModelInstanceService.get_by_provider_id_and_instance_name", "TenantModelInstanceService.get_all_by_provider_id",
    "TenantLLMService.get_by_id", "TenantLLMService.get_api_key", "TenantLLMService.query",
    "TenantLLMService.split_model_name_and_factory", "TenantLLMService._decode_api_key_config",
    "TenantLLMService.llm_id2llm_type", "LLMService.query",
)
# Computation that runs unchanged: every tenant_model_service function (the resolvers and their helpers;
# a write they would reach is a service write, which stays Unmapped), plus the access check and doc metadata.
PASSTHROUGH = ("KnowledgebaseService.accessible", "DocMetadataService.", "tenant_model_service.") + WORLD_READS


class InjectedUnauthorized(Exception):
    code = 401


INJECTED = {  # exception raised at a fixture by a case's `inject: {site: kind}`
    "not_found": lambda: RuntimeError("golden-injected: chunk not_found"),
    "index_not_found_exception": lambda: RuntimeError("golden-injected: index_not_found_exception"),
    "code_401": lambda: InjectedUnauthorized("golden-injected"),
    "unauthorized_text": lambda: RuntimeError("golden-injected: Unauthorized"),
    "runtime": lambda: RuntimeError("golden-injected failure"),
}


def serve(name, original_call, args, kwargs):
    inject = (CFG.get("inject") or {}).get(name)
    if inject:
        raise INJECTED[inject]()
    if name in FIXTURES:
        return FIXTURES[name](*args, **kwargs)
    if name in PASSTHROUGH or any(p.endswith(".") and name.startswith(p) for p in PASSTHROUGH):
        return original_call(*args, **kwargs)
    raise unmapped(name)


def import_all(package):
    pkg = importlib.import_module(package)
    for info in pkgutil.walk_packages(pkg.__path__, package + "."):
        try:
            importlib.import_module(info.name)
        except BaseException:  # the inventory records which ones fail; none is reached by the route
            pass


for package in ("api.db.services", "api.db.joint_services"):
    import_all(package)
from api.db.services.common_service import CommonService  # noqa: E402

SERVICE_CLASSES = {CommonService}
for mname, module in list(sys.modules.items()):
    if mname.startswith(("api.db.services", "api.db.joint_services")):
        for value in list(vars(module).values()):
            if inspect.isclass(value) and value.__name__.endswith("Service") and value.__module__.startswith(("api.db.", "common.")):
                SERVICE_CLASSES.add(value)
PLANS = {}
for klass in SERVICE_CLASSES:
    plan = []
    for attr in dir(klass):
        if attr.startswith("__"):
            continue
        try:
            raw = inspect.getattr_static(klass, attr)
        except AttributeError:
            continue
        if isinstance(raw, (classmethod, staticmethod)):
            plan.append((attr, raw))
    PLANS[klass] = plan
for klass, plan in PLANS.items():
    for attr, raw in plan:
        name = "%s.%s" % (klass.__name__, attr)
        func = raw.__func__
        if isinstance(raw, classmethod):
            def make_cm(func=func, name=name):
                def w(k, *args, **kwargs):
                    return serve(name, lambda *a, **kw: func(k, *a, **kw), args, kwargs)
                return classmethod(w)
            setattr(klass, attr, make_cm())
        else:
            def make_sm(func=func, name=name):
                def w(*args, **kwargs):
                    return serve(name, func, args, kwargs)
                return staticmethod(w)
            setattr(klass, attr, make_sm())

for mname, module in list(sys.modules.items()):
    if not mname.startswith("api.db.joint_services."):
        continue
    short_mod = mname.rsplit(".", 1)[-1]
    for fname, func in list(vars(module).items()):
        if inspect.isfunction(func) and func.__module__ == mname:
            def make(func=func, name="%s.%s" % (short_mod, fname)):
                @functools.wraps(func)
                def w(*args, **kwargs):
                    return serve(name, func, args, kwargs)
                return w
            rebind(func, make())

from rag.utils import vision_sparse  # noqa: E402

_real_sparse = vision_sparse.get_vision_sparse_model
rebind(_real_sparse, lambda *a, **k: serve("vision_sparse.get_vision_sparse_model", _real_sparse, a, k))

for model in [m for m in vars(db_models).values() if inspect.isclass(m) and issubclass(m, peewee.Model) and m is not peewee.Model]:
    for meth in ("get_by_id", "get_or_none", "get", "select", "update", "insert", "insert_many", "delete", "create",
                 "get_or_create", "replace", "delete_by_id"):
        raw = inspect.getattr_static(model, meth, None)
        if not isinstance(raw, classmethod):
            continue

        def make_model(model=model, meth=meth, raw=raw):
            name = "peewee:%s.%s" % (model.__name__, meth)

            def w(klass, *args, **kwargs):
                if klass is not model:
                    return raw.__func__(klass, *args, **kwargs)
                if name in FIXTURES:
                    return serve(name, None, args, kwargs)
                return raw.__func__(klass, *args, **kwargs)
            return classmethod(w)
        setattr(model, meth, make_model())

# ---------------------------------------------------------------- world database (tenant, membership and model rows)
WORLD_SEEDING = [False]


class WorldDatabase(peewee.SqliteDatabase):
    """In-memory SQLite holding the synthetic tenant, user_tenant, model-provider/instance/model and legacy
    tenant_llm rows; WORLD_READS run their vendored peewee queries against it. peewee.Database's guard is lifted
    for this class only; while a case runs, only SELECT statements pass."""

    def execute_sql(self, sql, params=None, *args, **kwargs):
        if not WORLD_SEEDING[0] and not sql.lstrip().upper().startswith("SELECT"):
            raise unmapped("world write %s" % sql[:200])
        return DB_METHODS["execute_sql"](self, sql, params, *args, **kwargs)


WorldDatabase.connect = DB_METHODS["connect"]
WorldDatabase.is_closed = DB_METHODS["is_closed"]
WorldDatabase.close = DB_METHODS["close"]
WORLD_MODELS = [db_models.Tenant, db_models.UserTenant, db_models.TenantModelProvider, db_models.TenantModelInstance,
                db_models.TenantModel, db_models.TenantLLM, db_models.LLM]
WORLD = WorldDatabase(":memory:", thread_safe=False, check_same_thread=False)
WORLD.bind(WORLD_MODELS, bind_refs=False, bind_backrefs=False)
WORLD_SEEDING[0] = True
WORLD.create_tables(WORLD_MODELS)
WORLD_SEEDING[0] = False
STUB_BASE = json.dumps({"base_url": "http://model-stub.invalid"})


def world_rows():
    """The base rows by table, keyed by primary key."""
    tenants = {}
    for t, status in TENANT_STATUS.items():
        llm_id, tenant_llm_id, embd_id, tenant_embd_id = TENANT_DEFAULTS.get(t, ("", None, EMBD_REF, None))
        tenants[t] = dict(id=t, name="tenant-" + ID_NAMES[t], llm_id=llm_id, tenant_llm_id=tenant_llm_id,
                          embd_id=embd_id, tenant_embd_id=tenant_embd_id, asr_id="", img2txt_id="", rerank_id="",
                          parser_ids="naive:General", status=status)
    owners = [{"user_id": t, "tenant_id": t, "role": "owner", "status": "1"} for t in TENANT_STATUS]
    user_tenant = {}
    for m in owners + MEMBERSHIPS:
        key = hashlib.md5((m["user_id"] + m["tenant_id"]).encode()).hexdigest()
        user_tenant[key] = dict(m, id=key, invited_by=m["tenant_id"])
    return {
        "tenant": tenants,
        "user_tenant": user_tenant,
        "tenant_model_provider": {i: dict(id=i, tenant_id=t, provider_name=n) for i, t, n in PROVIDERS},
        "tenant_model_instance": {i: dict(id=i, provider_id=p, instance_name=n, api_key="", status="active", extra=STUB_BASE)
                                  for i, p, n in INSTANCES},
        "tenant_model": {i: dict(id=i, provider_id=p, instance_id=n, model_name=m, model_type=t, status="active", extra="{}")
                         for i, p, n, m, t in MODELS},
        "tenant_llm": {i: dict(id=i, tenant_id=t, llm_factory=f, llm_name=m, model_type=k, api_key="",
                               api_base="http://model-stub.invalid", max_tokens=8192, status="1")
                       for i, t, f, m, k in LEGACY_MODELS},
    }


def seed_world():
    """Reset the world database to the base rows plus the case's `world` patch ({table: {id: fields | None}})."""
    rows = world_rows()
    for table, patch in (CFG.get("world") or {}).items():
        for key, fields in patch.items():
            key = int(key) if table == "tenant_llm" else key
            if fields is None:
                rows[table].pop(key)
            else:
                rows[table][key] = dict(rows[table].get(key, {"id": key}), **fields)
    WORLD_SEEDING[0] = True
    try:
        for model in WORLD_MODELS:
            model.delete().execute()
            data = list(rows.get(model._meta.table_name, {}).values())
            if data:
                model.insert_many(data).execute()
    finally:
        WORLD_SEEDING[0] = False


# ---------------------------------------------------------------- auth fixture (Q-N4)
from quart import g  # noqa: E402

APP = api.apps.app


class FixtureUser:
    """The current user as `_load_user` returns it from `g.user`; only `id` exists, so any other read
    by the decorators or the route would surface as an AttributeError in the golden."""
    __slots__ = ("id",)

    def __init__(self, user_id):
        self.id = user_id


@APP.before_request
async def golden_auth_fixture():
    if CFG.get("authenticated", True):
        g.user = FixtureUser(TA)


# ================================================================ cases
def J(obj):
    return ("application/json", json.dumps(obj).encode())


def Q(**extra):
    req = {"dataset_ids": [KB1], "question": QUESTION}
    req.update(extra)
    return req


def case(name, group, body, ct="application/json", path="/api/v1/retrieval", method="POST", exact=True, note=None, **cfg):
    """`body`: a JSON value (serialized as sent), or bytes (sent as is)."""
    if isinstance(body, bytes):
        raw = body
    elif body is None:
        raw = b""
    else:
        raw = json.dumps(body).encode()
    return dict(name=name, group=group, path=path, method=method, ct=ct, raw=raw, exact=exact, note=note, cfg=cfg)


def form(**fields):
    return urllib.parse.urlencode(fields).encode()


ROW_ORDER_NOTE = ("the message lists the datasets in KnowledgebaseService.get_by_ids row order: `WHERE id IN (...)` "
                  "without ORDER BY, recorded in primary-key order (lab MySQL 8.4.5 and production MySQL: range scan "
                  "on PRIMARY)")
VISION_ROW_ORDER_NOTE = ("the vision settings (vision_topk, vision_sparse_topk, ...) are the first vision dataset's in "
                         "KnowledgebaseService.get_by_ids row order (search.py:442), primary-key order (KBV), not the "
                         "request order")
MANUAL = {"method": "manual", "manual": [{"key": "author", "op": "=", "value": "alice"}], "logic": "and"}
COND = {"logic": "and", "conditions": [{"name": "author", "comparison_operator": "is", "value": "alice"}]}

CASES = [
    # --- route and authentication
    case("unauthenticated (no user; session path)", "auth", Q(), authenticated=False),
    case("unauthenticated, invalid body", "auth", b"{", authenticated=False),
    case("route /datasets/<id>/retrieval does not exist", "route", Q(), path="/api/v1/datasets/%s/retrieval" % KB1),
    case("GET /retrieval", "route", None, ct=None, method="GET"),
    # --- request decoding (api_utils.py:63-95)
    case("empty body, JSON content type", "decoding", None),
    case("empty body, no content type", "decoding", None, ct=None),
    case("form body (urlencoded)", "decoding", form(dataset_ids=KB1, question=QUESTION), ct="application/x-www-form-urlencoded"),
    case("form body, dataset_ids missing", "decoding", form(question=QUESTION), ct="application/x-www-form-urlencoded"),
    case("text/plain body", "decoding", b"dataset_ids=x", ct="text/plain"),
    case("JSON string", "decoding", "abc"),
    case("JSON list", "decoding", [KB1]),
    case("JSON null", "decoding", b"null"),
    case("JSON number", "decoding", b"7"),
    case("invalid JSON", "decoding", b"{\"dataset_ids\": ["),
    case("JSON with charset parameter", "decoding", Q(), ct="application/json; charset=utf-8"),
    case("JSON empty object", "decoding", {}),
    # --- search_id (first check)
    case("search_id unknown", "validation", {"question": QUESTION, "search_id": "00" * 16}),
    case("search_id of another tenant", "validation", {"question": QUESTION, "search_id": SEARCH_OTHER}),
    case("search_id unknown, dataset_ids missing too", "validation", {"search_id": "00" * 16}),
    # --- dataset_ids
    case("dataset_ids missing", "validation", {"question": QUESTION}),
    case("dataset_ids empty list", "validation", {"dataset_ids": [], "question": QUESTION}),
    case("dataset_ids null", "validation", {"dataset_ids": None, "question": QUESTION}),
    case("dataset_ids a string", "validation", {"dataset_ids": KB1, "question": QUESTION}),
    case("dataset_ids an object", "validation", {"dataset_ids": {"id": KB1}, "question": QUESTION}),
    case("dataset unknown", "validation", Q(dataset_ids=[KB_UNKNOWN])),
    case("dataset second of two unknown", "validation", Q(dataset_ids=[KB1, KB_UNKNOWN])),
    case("dataset disabled (status 0)", "validation", Q(dataset_ids=[KB0])),
    case("dataset private in a joined tenant", "validation", Q(dataset_ids=[KBP])),
    case("team dataset, not a member", "validation", Q(dataset_ids=[KBN])),
    case("team dataset, membership role invite", "validation", Q(dataset_ids=[KBI])),
    case("team dataset, tenant disabled", "validation", Q(dataset_ids=[KBD])),
    case("team dataset, membership disabled (status 0)", "validation", Q(dataset_ids=[KBS])),
    case("dataset_ids unknown, question missing", "validation", {"dataset_ids": [KB_UNKNOWN]}),
    # --- embedding agreement (knowledgebase_service.py:62-95)
    case("mixed embedding models", "validation", Q(dataset_ids=[KB1, KBE])),
    case("mixed embedding models, request order reversed", "validation", Q(dataset_ids=[KBE, KB1]),
         note=ROW_ORDER_NOTE),
    case("mixed embedding models, a dataset id twice", "validation", Q(dataset_ids=[KBE, KB1, KBE]),
         note=ROW_ORDER_NOTE),
    case("dataset id twice", "validation", Q(dataset_ids=[KB1, KB1])),
    case("some datasets without embedding model", "validation", Q(dataset_ids=[KB1, KBNE])),
    case("composite names unresolvable (swallowed), same embd_id", "validation", Q(dataset_ids=[KB1, KB2]),
         inject={"tenant_model_service.get_composite_model_name_by_ids": "runtime"}),
    # --- question, page, page_size
    case("question missing", "validation", {"dataset_ids": [KB1]}),
    case("question missing, page_size 101", "validation", {"dataset_ids": [KB1], "page_size": 101}),
    case("question empty", "validation", Q(question="")),
    case("question whitespace", "validation", Q(question="   ")),
    case("question null", "validation", Q(question=None)),
    # the empty-question answer (chunk_api.py:431-432) precedes every later check
    case("question empty, document_ids a string", "validation", Q(question="", document_ids="x")),
    case("question whitespace, similarity_threshold not a number", "validation", Q(question=" ", similarity_threshold="x")),
    case("question empty, meta_data_filter a string", "validation", Q(question="", meta_data_filter="auto")),
    case("question empty, document of a dataset not requested", "validation", Q(question="", document_ids=[D3])),
    case("question empty, knn_top_k -1 and highlight invalid", "validation", Q(question="", knn_top_k=-1, highlight="yes")),
    case("question empty, rerank_id unknown", "validation", Q(question="", rerank_id="no-such-reranker@default@Jina")),
    case("question empty, mixed embedding models", "validation", Q(question="", dataset_ids=[KB1, KBE])),
    case("question a number", "validation", Q(question=7)),
    case("page_size 101 (ValueError before the try)", "validation", Q(page_size=101)),
    case("page_size 101, question empty", "validation", Q(page_size=101, question="")),
    case("page_size 100", "validation", Q(page_size=100)),
    case("page_size not a number (silent default)", "validation", Q(page_size="many")),
    case("page_size 0 (silent default)", "validation", Q(page_size=0)),
    case("page not a number (silent default)", "validation", Q(page="first")),
    case("page 0 (silent default)", "validation", Q(page=0)),
    case("page 3 beyond the results", "validation", Q(page=3, page_size=2)),
    case("alias size", "validation", Q(size=2)),
    case("alias size ignored when page_size given", "validation", Q(size=2, page_size=3)),
    # --- document_ids
    case("document_ids a string", "validation", Q(document_ids=D1)),
    case("document_ids unknown document", "validation", Q(document_ids=[D_UNKNOWN])),
    case("document_ids of a dataset not requested", "validation", Q(document_ids=[D3])),
    case("alias doc_ids", "validation", Q(doc_ids=[D1])),
    case("alias doc_ids ignored when document_ids given", "validation", Q(doc_ids=[D_UNKNOWN], document_ids=[D1])),
    case("document_ids empty list (unrestricted)", "validation", Q(document_ids=[])),
    # --- numeric parameters in order
    case("similarity_threshold not a number", "validation", Q(similarity_threshold="high")),
    case("similarity_threshold null", "validation", Q(similarity_threshold=None)),
    case("similarity_threshold numeric string", "validation", Q(similarity_threshold="0.3")),
    case("vector_similarity_weight not a number", "validation", Q(vector_similarity_weight="x")),
    case("top_k not an integer", "validation", Q(top_k="x")),
    case("top_k 0", "validation", Q(top_k=0)),
    case("top_k 5 (deprecated, accepted)", "validation", Q(top_k=5)),
    case("knn_top_k not an integer", "validation", Q(knn_top_k="x")),
    case("knn_top_k -1", "validation", Q(knn_top_k=-1)),
    case("knn_top_k wins over top_k", "validation", Q(knn_top_k="x", top_k=5)),
    case("knn_num_candidates not an integer", "validation", Q(knn_num_candidates="x")),
    case("knn_num_candidates below knn_top_k", "validation", Q(knn_num_candidates=10)),
    case("rerank_candidates_count not an integer", "validation", Q(rerank_candidates_count="x")),
    case("rerank_candidates_count 0", "validation", Q(rerank_candidates_count=0)),
    case("rerank_candidates_count below page x page_size", "validation", Q(rerank_candidates_count=10)),
    case("rerank_candidates_count equals page x page_size", "validation", Q(rerank_candidates_count=30)),
    case("rerank_candidates_count null (ignored)", "validation", Q(rerank_candidates_count=None)),
    # --- numeric edge values: the fork accepts what Python's int()/float() accept (pagination_utils.py:23-44,
    # chunk_api.py:486-517); JSON strings, floats and booleans included
    case("page numeric string", "numeric", Q(page="2", page_size=2)),
    case("page float 2.9 (truncated)", "numeric", Q(page=2.9, page_size=2)),
    case("page float string 2.9 (silent default)", "numeric", Q(page="2.9", page_size=2)),
    case("page true", "numeric", Q(page=True, page_size=2)),
    case("page -1 (silent default)", "numeric", Q(page=-1, page_size=2)),
    case("page_size numeric string", "numeric", Q(page_size="2")),
    case("page_size float 2.9 (truncated)", "numeric", Q(page_size=2.9)),
    case("page_size float string 2.9 (silent default)", "numeric", Q(page_size="2.9")),
    case("page_size true", "numeric", Q(page_size=True)),
    case("page_size false (silent default)", "numeric", Q(page_size=False)),
    case("page_size -1 (silent default)", "numeric", Q(page_size=-1)),
    case("page_size string 101 (ValueError before the try)", "numeric", Q(page_size="101")),
    case("page_size float 100.9 (truncated to 100)", "numeric", Q(page_size=100.9)),
    case("top_k numeric string", "numeric", Q(top_k="5")),
    case("top_k float 2.9", "numeric", Q(top_k=2.9)),
    case("top_k true", "numeric", Q(top_k=True)),
    case("top_k false", "numeric", Q(top_k=False)),
    case("top_k -1", "numeric", Q(top_k=-1)),
    case("knn_top_k numeric string", "numeric", Q(knn_top_k="5")),
    case("knn_top_k float 2.9", "numeric", Q(knn_top_k=2.9)),
    case("knn_top_k float string 2.9", "numeric", Q(knn_top_k="2.9")),
    case("knn_top_k true", "numeric", Q(knn_top_k=True)),
    case("knn_top_k false", "numeric", Q(knn_top_k=False)),
    case("knn_num_candidates numeric string", "numeric", Q(knn_num_candidates="2048")),
    case("knn_num_candidates float 2048.9", "numeric", Q(knn_num_candidates=2048.9)),
    case("knn_num_candidates true", "numeric", Q(knn_num_candidates=True)),
    case("knn_num_candidates -1", "numeric", Q(knn_num_candidates=-1)),
    case("knn_num_candidates numeric string equal to knn_top_k", "numeric", Q(knn_top_k=5, knn_num_candidates="5")),
    case("similarity_threshold true", "numeric", Q(similarity_threshold=True)),
    case("similarity_threshold false", "numeric", Q(similarity_threshold=False)),
    case("similarity_threshold string nan", "numeric", Q(similarity_threshold="nan")),
    case("similarity_threshold string inf", "numeric", Q(similarity_threshold="inf")),
    case("similarity_threshold string -inf", "numeric", Q(similarity_threshold="-inf")),
    case("similarity_threshold string 1e-1", "numeric", Q(similarity_threshold="1e-1")),
    case("similarity_threshold -1", "numeric", Q(similarity_threshold=-1)),
    case("vector_similarity_weight true", "numeric", Q(vector_similarity_weight=True)),
    case("vector_similarity_weight string nan", "numeric", Q(vector_similarity_weight="nan")),
    case("vector_similarity_weight string 1e-1", "numeric", Q(vector_similarity_weight="1e-1")),
    case("vector_similarity_weight -1", "numeric", Q(vector_similarity_weight=-1)),
    case("vector_similarity_weight 2", "numeric", Q(vector_similarity_weight=2)),
    case("rerank_candidates_count numeric string", "numeric", Q(rerank_candidates_count="30")),
    case("rerank_candidates_count float 30.9", "numeric", Q(rerank_candidates_count=30.9)),
    case("rerank_candidates_count true", "numeric", Q(rerank_candidates_count=True)),
    case("rerank_candidates_count false", "numeric", Q(rerank_candidates_count=False)),
    case("rerank_candidates_count -1", "numeric", Q(rerank_candidates_count=-1)),
    case("include_knowledge_compilation not a boolean", "validation", Q(include_knowledge_compilation="no")),
    case("include_knowledge_compilation false", "validation", Q(include_knowledge_compilation=False)),
    case("highlight not a boolean", "validation", Q(highlight="yes")),
    case("highlight 1 (not a boolean)", "validation", Q(highlight=1)),
    case("highlight string true", "validation", Q(highlight="TRUE")),
    case("two errors: similarity_threshold and highlight", "validation", Q(similarity_threshold="x", highlight="yes")),
    # --- meta_data_filter (plan v2.2 table; chunk_api.py:444-466, metadata_utils.py:220-282)
    case("meta_data_filter null", "meta_data_filter", Q(meta_data_filter=None)),
    case("meta_data_filter empty object", "meta_data_filter", Q(meta_data_filter={})),
    case("meta_data_filter disabled", "meta_data_filter", Q(meta_data_filter={"method": "disabled"})),
    case("meta_data_filter disabled with document_ids", "meta_data_filter",
         Q(meta_data_filter={"method": "disabled"}, document_ids=[D2])),
    case("meta_data_filter manual", "meta_data_filter", Q(meta_data_filter=MANUAL)),
    case("meta_data_filter manual, no match", "meta_data_filter",
         Q(meta_data_filter=dict(MANUAL, manual=[{"key": "author", "op": "=", "value": "nobody"}]))),
    case("meta_data_filter auto", "meta_data_filter", Q(meta_data_filter={"method": "auto"})),
    case("meta_data_filter semi_auto", "meta_data_filter", Q(meta_data_filter={"method": "semi_auto", "semi_auto": ["author"]})),
    case("meta_data_filter unknown method", "meta_data_filter", Q(meta_data_filter={"method": "fancy"})),
    case("meta_data_filter unknown method with document_ids", "meta_data_filter",
         Q(meta_data_filter={"method": "fancy"}, document_ids=[D1])),
    case("meta_data_filter without method", "meta_data_filter", Q(meta_data_filter={"logic": "and"})),
    case("meta_data_filter a string (before the try)", "meta_data_filter", Q(meta_data_filter="auto")),
    case("meta_data_filter a list", "meta_data_filter", Q(meta_data_filter=["auto"])),
    case("meta_data_filter ignored when metadata_condition present", "meta_data_filter",
         Q(meta_data_filter={"method": "auto"}, metadata_condition=None)),
    case("meta_data_filter auto after a foreign document", "meta_data_filter",
         Q(meta_data_filter={"method": "auto"}, document_ids=[D3])),
    case("meta_data_filter auto before an invalid similarity_threshold", "meta_data_filter",
         Q(meta_data_filter={"method": "auto"}, similarity_threshold="x")),
    case("meta_data_filter unknown before an invalid similarity_threshold", "meta_data_filter",
         Q(meta_data_filter={"method": "fancy"}, similarity_threshold="x")),
    # --- fields the lab refuses, with the fork's answer (refusal positions)
    case("toc_enhance", "refused", Q(toc_enhance=True), toc=True),
    case("toc_enhance, dataset_ids missing", "refused", {"question": QUESTION, "toc_enhance": True}),
    case("toc_enhance, highlight invalid", "refused", Q(toc_enhance=True, highlight="yes")),
    case("use_kg", "refused", Q(use_kg=True)),
    case("use_kg, highlight invalid", "refused", Q(use_kg=True, highlight="yes")),
    case("keyword", "refused", Q(keyword=True)),
    case("keyword, highlight invalid", "refused", Q(keyword=True, highlight="yes")),
    case("cross_languages", "refused", Q(cross_languages=["English", "German"])),
    case("cross_languages, highlight invalid", "refused", Q(cross_languages=["German"], highlight="yes")),
    case("metadata_condition", "refused", Q(metadata_condition=COND)),
    case("metadata_condition, no match", "refused",
         Q(metadata_condition={"logic": "and", "conditions": [{"name": "author", "comparison_operator": "is", "value": "nobody"}]})),
    case("metadata_condition, foreign document first", "refused", Q(metadata_condition=COND, document_ids=[D3])),
    case("metadata_condition, similarity_threshold invalid", "refused", Q(metadata_condition=COND, similarity_threshold="x")),
    case("include_metadata (response metadata enrichment)", "refused", Q(include_metadata=True)),
    case("search_id of the user", "refused", {"question": QUESTION, "search_id": SEARCH_ID}),
    case("search_id of the user, dataset_ids given", "refused", Q(search_id=SEARCH_ID)),
    case("dataset with tag_kb_ids", "refused", Q(), tags=True),
    case("dataset with tag_kb_ids, highlight invalid", "refused", Q(highlight="yes"), tags=True),
    # --- exceptions inside the route's try (chunk_api.py:598-601, api_utils.py:138-156)
    case("in-try not_found", "exception", Q(),
         inject={"tenant_model_service.get_model_config_by_id": "not_found"}),
    case("in-try index_not_found_exception", "exception", Q(),
         inject={"tenant_model_service.get_model_config_by_id": "index_not_found_exception"}),
    case("in-try exception with code 401", "exception", Q(),
         inject={"tenant_model_service.get_model_config_by_id": "code_401"}),
    case("in-try exception mentioning Unauthorized", "exception", Q(),
         inject={"tenant_model_service.get_model_config_by_id": "unauthorized_text"}),
    case("in-try generic exception", "exception", Q(),
         inject={"tenant_model_service.get_model_config_by_id": "runtime"}),
    case("in-try rerank model resolution fails", "exception", Q(rerank_id=RERANK_REF),
         inject={"tenant_model_service.resolve_model_config": "runtime"}),
    case("in-try document existence read fails", "exception", Q(),
         inject={"DocumentService.get_by_ids": "runtime"}),
    case("in-try dataset vanished (get_by_id)", "exception", Q(), get_by_id_found_calls=1),
    case("before-try document list read fails", "exception", Q(document_ids=[D1]),
         inject={"KnowledgebaseService.list_documents_by_ids": "runtime"}),
    case("before-try accessible fails", "exception", Q(), inject={"KnowledgebaseService.get_by_id": "runtime"}),
    # --- model resolution through the vendored resolvers (tenant_model_service.py); rows in the world database
    # embedding by tenant_embd_id: get_model_config_by_id (:611-675), legacy tenant_llm fallback (:45-81)
    case("embedding id unknown (legacy lookup not found)", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": "77" * 16}}),
    case("embedding id containing 401 unknown", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": "4010" * 8}}),
    case("embedding legacy tenant_llm id", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": str(LEGACY_EMBD)}}),
    case("embedding legacy tenant_llm id of another tenant", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": str(LEGACY_FOREIGN)}}),
    case("embedding legacy tenant_llm id of type chat", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": str(LEGACY_CHAT)}}),
    case("embedding model disabled", "model_resolution", Q(), world={"tenant_model": {EMBD_TM_ID: {"status": "inactive"}}}),
    case("embedding model unsupported", "model_resolution", Q(),
         world={"tenant_model": {EMBD_TM_ID: {"status": "unsupported"}}}),
    case("embedding model not of type embedding", "model_resolution", Q(),
         world={"tenant_model": {EMBD_TM_ID: {"model_type": 1}}}),
    case("embedding model provider missing", "model_resolution", Q(), world={"tenant_model_provider": {PA_HF: None}}),
    case("embedding model on a provider of a tenant not joined", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": EMBD_TM_ID_C}}),
    case("embedding model on a provider of a joined tenant", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": EMBD_TM_ID_B}}),
    case("embedding model instance missing", "model_resolution", Q(), world={"tenant_model_instance": {IA_HF: None}}),
    # embedding by embd_id (no tenant_embd_id): get_model_config_from_provider_instance (:525-608)
    case("embedding by name", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": ""}}),
    case("embedding by name, provider missing", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": ""}},
         world={"tenant_model_provider": {PA_HF: None}}),
    case("embedding by name, instance unknown", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": "", "embd_id": "jina-embeddings-v4@other@HuggingFace"}}),
    case("embedding by name, default instance renamed, one active instance", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": ""}}, world={"tenant_model_instance": {IA_HF: {"instance_name": "primary"}}}),
    case("embedding by name, default instance renamed and inactive", "model_resolution", Q(),
         kb={KB1: {"tenant_embd_id": ""}},
         world={"tenant_model_instance": {IA_HF: {"instance_name": "primary", "status": "inactive"}}}),
    case("embedding by name, model disabled", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": ""}},
         world={"tenant_model": {EMBD_TM_ID: {"status": "inactive"}}}),
    case("embedding by name, model unsupported", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": ""}},
         world={"tenant_model": {EMBD_TM_ID: {"status": "unsupported"}}}),
    case("embedding by name, model not of type embedding", "model_resolution", Q(), kb={KB1: {"tenant_embd_id": ""}},
         world={"tenant_model": {EMBD_TM_ID: {"model_type": 1}}}),
    # rerank: resolve_model_config tries id, provider instance, legacy name; only the last error surfaces
    case("rerank by tenant model id", "model_resolution", Q(rerank_id=RERANK_TM_ID)),
    case("rerank model disabled", "model_resolution", Q(rerank_id=RERANK_REF),
         world={"tenant_model": {RERANK_TM_ID: {"status": "inactive"}}}),
    case("rerank ref unknown", "model_resolution", Q(rerank_id="no-such-reranker@default@Jina")),
    case("rerank id of an embedding model", "model_resolution", Q(rerank_id=EMBD_TM_ID)),
    # the tenant's default chat model: before the try (meta_data_filter auto) and inside it (keyword)
    case("meta_data_filter auto, default chat model disabled", "model_resolution", Q(meta_data_filter={"method": "auto"}),
         world={"tenant_model": {CHAT_TM_ID: {"status": "inactive"}}}),
    case("meta_data_filter auto, no default chat model", "model_resolution", Q(meta_data_filter={"method": "auto"}),
         world={"tenant": {TA: {"llm_id": "", "tenant_llm_id": None}}}),
    case("meta_data_filter auto, chat_id unknown", "model_resolution",
         Q(meta_data_filter={"method": "auto"}, chat_id="no-such-chat")),
    case("meta_data_filter auto, chat_id a tenant model id", "model_resolution",
         Q(meta_data_filter={"method": "auto"}, chat_id=CHAT_TM_ID)),
    case("keyword, default chat model disabled", "model_resolution", Q(keyword=True),
         world={"tenant_model": {CHAT_TM_ID: {"status": "inactive"}}}),
    # vision: a resolution failure is swallowed (search.py:446-453): text-only answer
    case("vision model disabled (text-only fallback)", "model_resolution", Q(dataset_ids=[KBV]), vision=True,
         world={"tenant_model": {VISION_TM_ID: {"status": "inactive"}}}),
    case("in-try vision_retrieval_id unhashable", "exception", Q(dataset_ids=[KBV]), vision=True, vision_id_list=True),
    # --- success branches
    case("T1 text, one dataset", "success", Q()),
    case("T2 text, two datasets in two tenants (team)", "success", Q(dataset_ids=[KB1, KB2])),
    case("T2 order reversed", "success", Q(dataset_ids=[KB2, KB1])),
    case("T2 with equal scores across tenants (F-Q-10)", "success", Q(dataset_ids=[KB1, KB2]), tie_scores=True,
         note="equal-score hits of two tenant collections keep the tenant order (F-Q-10)"),
    case("T2 equal scores, tenant B's dataset id first (F-Q-10)", "success", Q(dataset_ids=[KBA2, KB2]),
         tie_scores=True, tenant_a2=True,
         note=("the tenants follow the datasets in id order (KB2 of tenant B sorts before KBA2 of tenant A), not the "
               "request order or the tenant sort: tenant B's equal-score hits come first (F-Q-10)")),
    case("T2 equal scores, tenant B's dataset id first, request order reversed", "success", Q(dataset_ids=[KB2, KBA2]),
         tie_scores=True, tenant_a2=True),
    case("T3 document_ids", "success", Q(document_ids=[D1])),
    case("T4 rerank", "success", Q(rerank_id=RERANK_REF)),
    case("T5 highlight", "success", Q(highlight=True)),
    case("T6 page 2, page_size 2", "success", Q(page=2, page_size=2)),
    case("T7 zero hits (retry)", "success", Q(), zero_text=99),
    case("T7d zero hits with document_ids (filter-only scroll)", "success", Q(document_ids=[D1]), zero_text=99),
    case("T8 children (retrieval_by_children)", "success", Q(), children=True),
    case("T9 group members (group display)", "success", Q(), groups=True),
    case("T13 question of stop characters", "success", Q(question="? ? ?")),
    case("team + children (F-Q-10)", "success", Q(dataset_ids=[KB1, KB2]), children=True, children_b=True,
         note="retrieval_by_children looks parents up in every tenant collection (F-Q-10)"),
    case("V1 vision", "success", Q(dataset_ids=[KBV]), vision=True),
    case("V2 vision + rerank", "success", Q(dataset_ids=[KBV], rerank_id=RERANK_REF), vision=True),
    case("V1 vision page 2", "success", Q(dataset_ids=[KBV], page=2, page_size=2), vision=True),
    case("two vision datasets with different vision settings (F-Q-4)", "success", Q(dataset_ids=[KBV, KBV2]), vision=True),
    case("two vision datasets, one vision model, other per-dataset settings", "success", Q(dataset_ids=[KBV, KBV3]),
         vision=True, note=VISION_ROW_ORDER_NOTE),
    case("two vision datasets, one vision model, other per-dataset settings, request order reversed", "success",
         Q(dataset_ids=[KBV3, KBV]), vision=True, note=VISION_ROW_ORDER_NOTE),
    case("V1 vision with document_ids", "success", Q(dataset_ids=[KBV], document_ids=[DV]), vision=True),
    case("V1 vision, per-KB vision collection only", "success", Q(dataset_ids=[KBV]), vision=True, vision_collections=["pk"]),
    case("V1 vision, legacy vision collection only", "success", Q(dataset_ids=[KBV]), vision=True,
         vision_collections=["lg"]),
    case("V3 vision_search_stages 3", "success", Q(dataset_ids=[KBV]), vision=True, stages=3),
    case("V4 vision points with image_width/height (grounding gate, F-Q-8)", "success", Q(dataset_ids=[KBV]), vision=True,
         image_size=True),
    # --- visual-graph neighbour expansion (Q1-vg; search.py _expand_visual_neighbors)
    case("VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)", "success", Q(dataset_ids=[KBV]), vision=True,
         visual_graph=True),
    case("VG2 visual-graph neighbours with document_ids [DV] (the fork appends the cross-document neighbour)", "success",
         Q(dataset_ids=[KBV], document_ids=[DV]), vision=True, visual_graph=True,
         note="fork defect (q1vg_plan.md): the neighbour expansion ignores document_ids, so a chunk of DVB is answered"),
    case("VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)", "success", Q(dataset_ids=[KBV]),
         vision=True, visual_graph=True, visual_graph_enabled=False),
]


# ================================================================ driver
def decoded(ct, raw):
    if not raw:
        return None
    text = raw.decode("utf-8", "replace")
    if ct and ct.startswith("application/json"):
        try:
            return {"json": json.loads(text)}
        except ValueError:
            return {"text": text}
    if ct == "application/x-www-form-urlencoded":
        return {"form": dict(urllib.parse.parse_qsl(text, keep_blank_values=True))}
    return {"text": text}


def named(obj):
    """Synthetic ids replaced by their names, so the golden reads like the world description."""
    text = json.dumps(obj, sort_keys=True)
    for raw, name in sorted(ID_NAMES.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(raw, "<%s>" % name)
    return json.loads(text)


async def run_case(c):
    global STORE
    CFG.clear()
    CFG.update(c["cfg"])
    CFG["_case"] = c["name"]
    GET_BY_ID_CALLS[0] = 0
    QUERY_COUNT.clear()
    seed_world()
    STORE = build_store()
    conn = ci.qdrant_connection("http://127.0.0.1:%d" % PORT)
    settings.docStoreConn = conn
    settings.retriever = search.Dealer(conn)
    settings.kg_retriever = kg_search.KGSearch(conn)
    before = len(UNMAPPED)
    headers = {"Content-Type": c["ct"]} if c["ct"] else {}
    client = APP.test_client()
    response = await client.open(c["path"], method=c["method"], data=c["raw"], headers=headers)
    payload = await response.get_data()
    try:
        body = json.loads(payload)
    except ValueError:
        body = {"_non_json": payload.decode("utf-8", "replace")}
    out = {"name": c["name"], "group": c["group"], "exact": c["exact"],
           "fixture": {k: v for k, v in sorted(c["cfg"].items()) if k != "authenticated"},
           "request": {"method": c["method"], "path": c["path"], "content_type": c["ct"],
                       "authenticated": c["cfg"].get("authenticated", True),
                       "body": {"b64": base64.b64encode(c["raw"]).decode(), "decoded": decoded(c["ct"], c["raw"])}},
           "response": {"http_status": response.status_code, "json": body}}
    if c["note"]:
        out["note"] = c["note"]
    if len(UNMAPPED) > before:
        out["unmapped"] = UNMAPPED[before:]
    return out


async def error_handlers():
    """Which app error handler Quart selects for the exceptions the cases raise (a code handler wins over a
    class handler: flask/sansio/app.py `_find_error_handler`)."""
    from quart import request
    from quart_auth import Unauthorized as QuartAuthUnauthorized
    from werkzeug.exceptions import BadRequest, MethodNotAllowed
    out = {}
    async with APP.test_request_context("/api/v1/retrieval", method="POST"):
        for exc in (QuartAuthUnauthorized(), MethodNotAllowed(), BadRequest(), ValueError("x"), InjectedUnauthorized("x")):
            handler = APP._find_error_handler(exc, request.blueprints)
            out[type(exc).__module__ + "." + type(exc).__name__] = getattr(handler, "__name__", repr(handler))
    return out


async def run_all(order):
    return {c["name"]: await run_case(c) for c in order}


def main():
    names = [c["name"] for c in CASES]
    if len(set(names)) != len(names):
        raise SystemExit("duplicate case names")
    order = list(reversed(CASES)) if "--reverse" in sys.argv else list(CASES)
    results = asyncio.run(run_all(order))
    if UNMAPPED:
        sys.stderr.write("UNMAPPED crossings:\n  " + "\n  ".join(UNMAPPED) + "\n")
        raise SystemExit(2)
    handlers = asyncio.run(error_handlers())
    with open(os.path.join(SIDECAR, "manifest.json"), encoding="utf-8") as stream:
        manifest = json.load(stream)
    base = world_rows()
    world = {
        "user": "TA (the requesting user is its own tenant)",
        "tenants": {t: {k: r[k] for k in ("status", "llm_id", "tenant_llm_id", "embd_id", "tenant_embd_id")}
                    for t, r in base["tenant"].items()},
        "user_tenant": sorted(({k: r[k] for k in ("user_id", "tenant_id", "role", "status")}
                               for r in base["user_tenant"].values()), key=lambda r: (r["user_id"], r["tenant_id"])),
        "tenant_model_provider": base["tenant_model_provider"],
        "tenant_model_instance": base["tenant_model_instance"],
        "tenant_model": base["tenant_model"],
        "tenant_llm": {str(k): v for k, v in base["tenant_llm"].items()},
        "datasets": {kb: {"tenant_id": t, "permission": p, "status": s, "embd_id": e, "tenant_embd_id": tm, "kind": k}
                     for kb, (t, p, s, e, tm, k) in KB_TABLE.items()},
        "documents": DOCS,
        "documents_without_row": [DX],
        "search_apps": {SEARCH_ID: {"tenant_id": TA, "kb_ids": [KB1]}, SEARCH_OTHER: {"tenant_id": TB, "kb_ids": [KB2]}},
        "vision_parser_config": ("testdata/q1_retrieval_fixtures/tcm_kb_parser_config.json; KBV2 differs in "
                                 "vision_retrieval_id, KBV3 in vision_topk (1) and vision_sparse_topk (3)"),
        "world_database": ("tenant, user_tenant, tenant_model_provider, tenant_model_instance, tenant_model, tenant_llm "
                           "and llm are tables of an in-memory SQLite bound to the vendored peewee models; the vendored "
                           "reads (TenantService.get_joined_tenants_by_user_id, the tenant_model_service resolvers' "
                           "service reads) run their own queries on it. A case's fixture.world patches rows "
                           "(null deletes), fixture.kb patches dataset columns. SQLite compares strings "
                           "case-sensitively (MySQL's default collation does not); every lookup here matches exactly"),
        "row_order": ("KnowledgebaseService.get_by_ids answers one row per id in primary-key order: `WHERE id IN (...)` "
                      "has no ORDER BY; the lab MySQL 8.4.5 and production MySQL answer it by a range scan on "
                      "PRIMARY (EXPLAIN), so datasets are listed in id order and duplicates collapse"),
    }
    out = {
        "generator": "harness/gen_retrieval_goldens.py",
        "vendored_source_head": manifest.get("source_head"),
        "hash_seed": int(HASH_SEED),
        "ids": "synthetic ids are written as <NAME> (id_map: NAME -> raw id); the request bytes (body.b64) carry the raw ids",
        "id_map": {name: raw for raw, name in sorted(ID_NAMES.items(), key=lambda kv: kv[1])},
        "normalized": [],
        "determinism": ("nothing volatile was found to normalize: two runs and a reverse-order run give byte-identical "
                        "output, and so do hash seeds 4 and 8 (no case is exact=false since F-Q-10); "
                        "test_retrieval_goldens.py checks reverse order and seeds 4 and 8 on every run"),
        "error_handlers": handlers,
        "world": named(world),
        "cases": [named(results[n]) for n in names],
    }
    for case_out, c in zip(out["cases"], CASES):
        case_out["request"]["body"]["b64"] = base64.b64encode(c["raw"]).decode()
    REAL_STDOUT.write(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n")
    REAL_STDOUT.flush()


main()
os._exit(0)
