"""A fake of Go's query read gateway for the query-mode tests (test_canonical_query.py; Gate Q1 slice Q1-b).

Serves, on loopback, what the worker reaches: the Qdrant REST mirror under `/qdrant` (the filter-evaluating fake
of `docs/develop/audits/go_query_seam_20261008/q1a/inventory_probe.py`, with the `--paginate` scroll rule of
`q1a/continuation.md`), `POST /documents/exists` and `GET /objects/get`. The world is the golden generator's
(`harness/gen_retrieval_goldens.py`: identities, points, scores), copied here so the worker's answers can be diffed
against `testdata/q1_retrieval_goldens.json`; the generator itself stays unchanged because its output is pinned.

Per request the test sets the world flags (`configure`), the token the worker must send (`X-Lab-Token`), and
optional injections: a refusal (HTTP 403 + `X-Lab-Refusal`) or a backend failure (HTTP 500) for one request kind.
Every request is recorded (method, path, kind, collection, body, token).

`model_stubs` builds the golden generator's deterministic model stubs for the worker's child launcher.
"""
import copy
import hashlib
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE_DIR = os.path.join(HERE, "testdata", "q1_retrieval_fixtures")
TOKEN_HEADER = "X-Lab-Token"
REFUSAL_HEADER = "X-Lab-Refusal"

# ---------------------------------------------------------------- the golden generator's synthetic world
TA = "a1" * 16
TB = "b2" * 16
KB1 = "c0ffee01" * 4  # text, tenant A
KB2 = "c0ffee02" * 4  # text, tenant B, team
KBV = "c0ffee0a" * 4  # vision, tenant A, TCM vision settings
KBV2 = "c0ffee0b" * 4  # vision, tenant A, another vision retrieval model (F-Q-4)
KBT = "c0ffee0c" * 4  # tag KB, tenant A
KBV3 = "c0ffee0e" * 4  # vision, tenant A, KBV's vision model and sparse settings, its own vision_topk/vision_sparse_topk
KBA2 = "c0ffee0f" * 4  # text, tenant A, its id sorts above KB2's (tenant B): id order differs from the tenant sort
D1, D2, DX = "d0c00001" * 4, "d0c00002" * 4, "d0c000ff" * 4  # KB1; DX has points but no row
D3 = "d0c00003" * 4  # KB2
D4 = "d0c00004" * 4  # KBA2
DV, DV2, DT = "d0c0000a" * 4, "d0c0000b" * 4, "d0c0000c" * 4
DVB = "d0c0000d" * 4  # KBV's second document: holds a visual-graph neighbour of DV's figures (Q1-vg)
DOCS = {D1: KB1, D2: KB1, D3: KB2, D4: KBA2, DV: KBV, DV2: KBV2, DT: KBT, DVB: KBV}
EMBD_REF = "jina-embeddings-v4@default@HuggingFace"
EMBD_TM_ID = "e0" * 16
RERANK_REF = "jina-reranker-m0@default@Jina"
QUESTION = "cold herb decoction"
KB_TABLE = {  # id: (tenant, permission, embd_id, tenant_embd_id, kind)
    KB1: (TA, "me", EMBD_REF, EMBD_TM_ID, "text"),
    KB2: (TB, "team", EMBD_REF, EMBD_TM_ID, "text"),
    KBV: (TA, "me", EMBD_REF, EMBD_TM_ID, "vision"),
    KBV2: (TA, "me", EMBD_REF, EMBD_TM_ID, "vision"),
    KBV3: (TA, "me", EMBD_REF, EMBD_TM_ID, "vision"),
    KBT: (TA, "me", EMBD_REF, EMBD_TM_ID, "text"),
    KBA2: (TA, "me", EMBD_REF, EMBD_TM_ID, "text"),
}


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as stream:
        return json.load(stream)


def qid(external):
    try:
        uuid.UUID(str(external))
        return str(external)
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, "ragflow:%s" % external))


def vec(seed, n):
    h = hashlib.sha256(seed.encode()).digest()
    return [((h[i % 32] / 255.0) - 0.5) for i in range(n)]


def parser_config(kb_id, cfg):
    kind = KB_TABLE[kb_id][4]
    pc = {"chunk_token_num": 512, "delimiter": "\\n", "layout_recognize": "DeepDOC", "topn_tags": 3}
    if kind == "vision":
        pc = load_fixture("tcm_kb_parser_config.json")
        if kb_id == KBV2:
            pc["vision_retrieval_id"] = "jina-clip-v2@default@Jina"
        if kb_id == KBV3:
            pc.update(vision_topk=1, vision_sparse_topk=3)
        if kb_id == KBV and cfg.get("stages"):
            pc["vision_search_stages"] = cfg["stages"]
        if kb_id == KBV and cfg.get("vision_id_list"):
            pc["vision_retrieval_id"] = [pc["vision_retrieval_id"]]
        if kb_id == KBV and cfg.get("visual_graph"):
            pc.update(visual_graph_enabled=cfg.get("visual_graph_enabled", True), visual_graph_neighbor_k=2)
    if cfg.get("groups") and kb_id == KB1:
        pc["artifact_enrichment_enabled"] = True
    if cfg.get("tags") and kb_id == KB1:
        pc["tag_kb_ids"] = [KBT]
    return pc


def kb_row(kb_id, cfg):
    """The delegated knowledgebase row (QUERY.md): the columns the core reads. Every dataset of the world is at
    vision generation 0 (its collections and the recordings name g0) unless cfg["vision_generations"] names one
    (P-RC267 U4: a frame with mixed generations)."""
    tenant, permission, embd, tm, _ = KB_TABLE[kb_id]
    return {"id": kb_id, "tenant_id": tenant, "status": "1", "embd_id": embd, "tenant_embd_id": tm,
            "permission": permission, "parser_config": parser_config(kb_id, cfg), "name": "kb-" + kb_id[:8],
            "language": "English", "pagerank": 0,
            "vision_generation": (cfg.get("vision_generations") or {}).get(kb_id, 0)}


class World:
    def __init__(self, cfg):
        self.cfg = cfg
        self.page_seq = 0
        self.store = self.build()

    def text_point(self, cid, kb, doc, text, searchable=True, **extra):
        self.page_seq += 1  # one page per chunk: the fork keeps one text candidate per (doc, page)
        page = self.page_seq
        payload = {"id": cid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "doc-%s.pdf" % doc[-6:],
                   "content_with_weight": text, "content_ltks": text.lower(), "title_tks": "doc " + doc[-6:],
                   "available_int": 1, "page_num_int": [page], "position_int": [[page, 10, 200, 10, 60]], "top_int": [10],
                   "img_id": "", "important_kwd": [], "question_kwd": [], "create_timestamp_flt": 1.7e9,
                   "doc_type_kwd": "", "chunk_order_int": 0}
        payload.update(extra)
        return {"id": qid(cid), "payload": payload, "searchable": searchable, "vector": {"dense": vec(cid, 2048)}}

    @staticmethod
    def vision_point(pid, kb, doc, scope, page, img, sources, searchable=True, **extra):
        payload = {"id": pid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "tcm-%s.pdf" % doc[:6], "img_id": img,
                   "page_num_int": [page], "position_int": [[page, 0, 1000, 0, 1400]],
                   "content_with_weight": "page %d ocr text cold herb" % page, "content_ltks": "page ocr text cold herb",
                   "vision_scope_kwd": scope, "source_chunk_ids_kwd": sources, "available_int": 1,
                   "doc_type_kwd": "", "important_kwd": []}
        payload.update(extra)
        return {"id": qid(pid), "payload": payload, "searchable": searchable,
                "vector": {"vision_late": [vec(pid + str(i), 128) for i in range(16)],
                           "vision_dense": [vec(pid + "d" + str(i), 128) for i in range(4)]}}

    @staticmethod
    def figure_name(doc, page, pid):
        return "fig:%s:%d:%s" % (doc, page, pid)  # rag/visual_graph.py figure_node_name

    @staticmethod
    def graph_point(rid, kb, kind, sources, **fields):
        """A visual-graph row as production stores it: marker vg1, no doc_id, source_id list, available_int 0."""
        payload = {"id": rid, "kb_id": kb, "knowledge_graph_kwd": kind, "visual_graph_kwd": "vg1", "source_id": sources,
                   "available_int": 0, "content_with_weight": json.dumps({"description": fields.get("important_kwd")}),
                   "content_ltks": "visual graph row"}
        payload.update(fields)
        return {"id": qid(rid), "payload": payload, "searchable": False, "vector": {"dense": vec(rid, 2048)}}

    def relation_point(self, rid, frm, to, weight, sources, rel="visually_similar"):
        return self.graph_point(rid, KBV, "relation", sources, from_entity_kwd=frm, to_entity_kwd=to, weight_int=weight,
                                important_kwd=[rel])

    def build(self):
        cfg, tp, vp = self.cfg, self.text_point, self.vision_point
        text_a, text_b = "ragflow_" + TA, "ragflow_" + TB
        store = {text_a: [], text_b: []}
        a, b = store[text_a], store[text_b]
        a += [tp("c1", KB1, D1, "Cold herb decoction is boiled twice.", tag_kwd=["herb"]),
              tp("c2", KB1, D1, "The decoction of cold herbs clears heat.", tag_kwd=["herb", "heat"]),
              tp("c3", KB1, D2, "Warm herbs are used for cold patterns.",
                 **({"pagerank_fea": 5} if cfg.get("pagerank") else {})),
              tp("cx", KB1, DX, "Stale chunk of a deleted document about cold herb.")]
        a.append(tp("cnav", KB1, D1, "Contents: cold herb .... 3", navigation_kind_kwd="toc"))
        a.append(tp("ccomp", KB1, D2, "Compiled knowledge about cold herb decoction.", compile_kwd="summary"))
        if cfg.get("children"):
            a += [tp("ch1", KB1, D1, "child one cold herb", mom_id="p1"),
                  tp("ch2", KB1, D1, "child two cold herb decoction", mom_id="p1"),
                  tp("p1", KB1, D1, "Parent chunk: child one cold herb. child two cold herb decoction.", searchable=False)]
        if cfg.get("children_b"):
            b += [tp("bch1", KB2, D3, "tenant B child one cold herb", mom_id="bp1"),
                  tp("bch2", KB2, D3, "tenant B child two cold herb decoction", mom_id="bp1"),
                  tp("bp1", KB2, D3, "Tenant B parent: child one cold herb. child two cold herb decoction.",
                     searchable=False)]
        if cfg.get("groups"):
            layout = json.dumps({"width": 800, "height": 600, "members": [{"id": "cg1", "top": 0, "width": 800, "height": 300}]})
            a += [tp("cg1", KB1, D1, "Figure 1 member: cold herb table", artifact_group_id="g1"),
                  tp("g1", KB1, D1, "GROUP: figure 1", artifact_group_id="g1", artifact_group_kind="figure_group",
                     vision_scope_kwd="group", display_img_id="%s-group-g1.png" % KB1, display_members_json=layout)]
        b += [tp("b1", KB2, D3, "Tenant B note on cold herb decoction.")]
        if cfg.get("tenant_a2"):
            a.append(tp("a2c1", KBA2, D4, "Second tenant A dataset on cold herb decoction."))
        if cfg.get("extra_doc"):  # a document no earlier request asked about (the Dealer caches existence)
            a.append(tp("cfresh", KB1, cfg["extra_doc"], "Fresh chunk on cold herb decoction."))
        if cfg.get("big_doc"):  # continuation.md P1: a document with more than one scroll page
            a += [tp("big%03d" % i, KB1, D1, "Bulk chunk %d of the long document." % i) for i in range(cfg["big_doc"])]
        if cfg.get("vision"):
            a += [tp("vc1", KBV, DV, "Page one text on cold herb decoction.", page_num_int=[1]),
                  tp("vc2", KBV, DV, "Region text: figure of cold herb", artifact_group_id="vg1", page_num_int=[1]),
                  tp("vc3", KBV, DV, "Second page text about warm herbs.", page_num_int=[2]),
                  tp("v2c1", KBV2, DV2, "Other vision dataset text on cold herb.", page_num_int=[1])]
            # foreign_image: a page image in a bucket outside the delegation (the object adapter's scope denial)
            bucket = KB1 if cfg.get("foreign_image") else KBV
            for name, sfx in (("ragflow_%s_%s_vision" % (TA, KBV), "pk"), ("ragflow_%s_vision" % TA, "lg")):
                store[name] = [
                    vp("vp1" + sfx, KBV, DV, "page", 1, "%s-page-1-%s.png" % (bucket, sfx), ["vc1"]),
                    vp("vr1" + sfx, KBV, DV, "region", 1, "%s-region-1-%s.png" % (KBV, sfx), ["vc2"],
                       vision_region_chunk_id_kwd="vc2", artifact_group_id="vg1"),
                    vp("vp2" + sfx, KBV, DV, "page", 2, "%s-page-2-%s.png" % (KBV, sfx), ["vc3"]),
                    vp("vctx" + sfx, KBV, DV, "page", 3, "%s-page-3-%s.png" % (KBV, sfx), [], vision_context_only_b=True),
                ]
            store["ragflow_%s_%s_vision" % (TA, KBV)].append(
                vp("vg1", KBV, DV, "group", 1, "", ["vc2"], artifact_group_id="vg1",
                   artifact_group_kind="figure_group", display_img_id="%s-group-vg1.png" % KBV,
                   display_members_json=json.dumps({"width": 800, "height": 600, "members": [
                       {"id": "vc2", "top": 0, "width": 800, "height": 300}]})))
        if cfg.get("vision") and cfg.get("vision_global"):
            # RC-247: KBV's per-dataset collection is built for 3 stages (its schema: coll_info); its points
            # are mixed, every point but vp2pk holds the global vector. Two points of another dataset lie outside
            # the request's base filter, one with the global vector and one without.
            name = "ragflow_%s_%s_vision" % (TA, KBV)
            for point in store[name]:
                if point["payload"]["id"] != "vp2pk":
                    point["vector"]["vision_global"] = vec(point["payload"]["id"] + "g", 128)
            outside = [vp("vforg", KBV2, DV2, "page", 6, "%s-page-6-pk.png" % KBV2, ["v2c1"]),
                       vp("vforp", KBV2, DV2, "page", 7, "%s-page-7-pk.png" % KBV2, ["v2c1"])]
            outside[0]["vector"]["vision_global"] = vec("vforgg", 128)
            store[name] += outside
        if cfg.get("vision") and cfg.get("visual_graph"):
            # Q1-vg: KBV's visual graph, as the golden generator builds it (unretrieved neighbours vn1/vn2 on DV's
            # pages 4/5, vnb in DVB, vctxpk context-only; one `adjacent` row and one entity row do not match).
            fn, rel = self.figure_name, self.relation_point
            a += [tp("vc4", KBV, DV, "Page four text on cold herb preparation.", page_num_int=[4]),
                  tp("vc5", KBV, DV, "Page five text on herb storage.", page_num_int=[5]),
                  tp("vcb1", KBV, DVB, "Companion volume text on cold herb decoction.", page_num_int=[7])]
            store["ragflow_%s_%s_vision" % (TA, KBV)] += [
                vp("vn1", KBV, DV, "page", 4, "%s-page-4-pk.png" % KBV, ["vc4"], searchable=False),
                vp("vn2", KBV, DV, "page", 5, "%s-page-5-pk.png" % KBV, ["vc5"], searchable=False),
                vp("vnb", KBV, DVB, "page", 7, "%s-page-7-pk.png" % KBV, ["vcb1"], searchable=False)]
            vp1, vr1, vp2 = fn(DV, 1, "vp1pk"), fn(DV, 1, "vr1pk"), fn(DV, 2, "vp2pk")
            a += [rel("rel1", vp1, fn(DV, 3, "vctxpk"), 6, [DV]),
                  rel("rel2", vp1, fn(DVB, 7, "vnb"), 5, [DV, DVB]),
                  rel("rel3", vr1, fn(DV, 4, "vn1"), 4, [DV]),
                  rel("rel4", fn(DV, 5, "vn2"), vp2, 3, [DV]),
                  rel("rel5", vp1, vp2, 9, [DV]),
                  rel("rel6", vp1, fn(DV, 8, "vadj"), 9, [DV], rel="adjacent"),
                  self.graph_point("ent1", KBV, "entity", [DV], entity_kwd=vp1, entity_type_kwd="figure", important_kwd=[vp1])]
            # continuation.md: a relation scroll of more than one page (ghost neighbours, never fetched: weight 1
            # loses the neighbor_k slots).
            a += [rel("relmany%03d" % i, vp1, fn(DV, 9, "ghost%03d" % i), 1, [DV]) for i in range(cfg.get("vg_many", 0))]
        store["ragflow_doc_meta_" + TA] = [
            {"id": qid(D1), "searchable": True, "vector": {"dense": [0.0] * 8},
             "payload": {"id": D1, "kb_id": KB1, "meta_fields": {"author": "alice", "year": "2020"}}},
            {"id": qid(D2), "searchable": True, "vector": {"dense": [0.0] * 8},
             "payload": {"id": D2, "kb_id": KB1, "meta_fields": {"author": "bob"}}}]
        return store


def coll_info(name, cfg):
    if "_vision" in name:
        info = load_fixture("vision_collection_info.json")
        if cfg.get("vision_global") and name == "ragflow_%s_%s_vision" % (TA, KBV):
            info["config"]["params"]["vectors"]["vision_global"] = {"size": 128, "distance": "Cosine"}
        return info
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
    if "has_vector" in c:
        return c["has_vector"] in point["vector"]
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


def body_ok(point, node):
    """Whether a query/scroll body (or one of its prefetches) can return point: its own filter holds and, when it
    has prefetches, at least one of them can (Qdrant unions sibling prefetches, as RC-247's split stage 1 needs)."""
    if "filter" in node and not filter_ok(point, node["filter"]):
        return False
    pre = node.get("prefetch")
    branches = [pre] if isinstance(pre, dict) else pre or []
    return not branches or any(body_ok(point, p) for p in branches)


def filter_keys(f):
    keys = set()

    def walk(node):
        if isinstance(node, dict):
            if "key" in node:
                keys.add(node["key"])
            for k in ("must", "must_not", "should"):
                for c in node.get(k) or []:
                    walk(c)
            if "is_empty" in node:
                keys.add("is_empty:" + node["is_empty"]["key"])
            if "has_vector" in node:
                keys.add("has_vector:" + node["has_vector"])
    walk(f)
    return keys


def query_shape(body):
    """The inventory's shape digest of a query/scroll body (inventory_probe.py `query_shape`)."""
    def q(node):
        query = node.get("query")
        if isinstance(query, dict):
            kind = "+".join(sorted(query))
            inner = next(iter(query.values()))
            if kind == "fusion":
                kind = "fusion:" + str(inner)
            elif isinstance(inner, dict):
                kind += ":sparse"
            elif isinstance(inner, list) and inner and isinstance(inner[0], list):
                kind += ":multivector"
            elif isinstance(inner, list):
                kind += ":dense%d" % len(inner)
        elif isinstance(query, list):
            kind = "multivector" if query and isinstance(query[0], list) else "dense%d" % len(query)
        elif query is None:
            kind = "none"
        else:
            kind = type(query).__name__
        out = {"query": kind}
        for key in ("using", "limit", "offset", "score_threshold"):
            if node.get(key) is not None:
                out[key] = node[key]
        if node.get("params"):
            out["params"] = node["params"]
        if "filter" in node:
            out["filter"] = sorted(filter_keys(node["filter"]))
        pre = node.get("prefetch")
        if isinstance(pre, dict):
            pre = [pre]
        if pre:
            out["prefetch"] = [q(p) for p in pre]
        return out
    return q(body or {})


def truncated(node):
    """A request body as the Go gateway's recorded fixtures keep it (internal/forkquery/testdata): every numeric
    query vector cut to its first 4 values, every multivector to its first 2 rows of 4."""
    if isinstance(node, dict):
        return {k: (truncated_vector(v) if k in ("query", "nearest") and isinstance(v, list) else truncated(v))
                for k, v in node.items()}
    if isinstance(node, list):
        return [truncated(item) for item in node]
    return node


def truncated_vector(value):
    if value and isinstance(value[0], list):
        return [row[:4] for row in value[:2]]
    return value[:4]


def classify(method, path):
    p = urlsplit(path).path
    if p == "/documents/exists" and method == "POST":
        return "documents-exists", None
    if p == "/objects/get" and method == "GET":
        return "object-get", None
    if not p.startswith("/qdrant"):
        return "other", None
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


def collection_kind(coll):
    if not coll:
        return ""
    if coll.startswith("ragflow_doc_meta_"):
        return "doc_meta"
    if coll == "ragflow_%s_vision" % TA or coll == "ragflow_%s_vision" % TB:
        return "legacy_vision"
    if coll.endswith("_vision"):
        return "vision"
    return "text"


def vectors_of(point, with_vector):
    if not with_vector:
        return None
    if with_vector is True:
        return point["vector"]
    return {k: v for k, v in point["vector"].items() if k in with_vector}


class FakeGateway:
    """The read gateway on 127.0.0.1:<port>. `configure` before each request (single-threaded test driver)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.requests = []
        self.cfg = {}
        self.world = World({})
        self.query_count = {}
        self.token = None
        self.injections = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.port

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def configure(self, token, injections=(), **cfg):
        """World flags (the golden generator's CFG), the expected token, and injections: dicts with
        `kind` (classify's kind), optional `collection_kind`, `status` (403 = refusal with the marker,
        500 = backend failure) and `times` (default 1)."""
        with self.lock:
            self.cfg = dict(cfg)
            self.world = World(self.cfg)
            self.query_count = {}
            self.token = token
            self.injections = [dict(i, times=i.get("times", 1)) for i in injections]
            self.requests = []

    def recorded(self):
        with self.lock:
            return list(self.requests)

    def _inject(self, kind, coll):
        for injection in self.injections:
            if injection["times"] and injection["kind"] == kind and \
                    injection.get("collection_kind") in (None, collection_kind(coll)):
                injection["times"] -= 1
                return injection["status"]
        return None

    def _answer(self, method, path, body, raw):
        kind, coll = classify(method, path)
        status = self._inject(kind, coll)
        if status == 403:
            return 403, {"status": {"error": "refused by the fake gateway"}}, {REFUSAL_HEADER: "shape_refused"}
        if status is not None:
            return status, {"status": {"error": "fake backend failure"}, "time": 0}, {}
        store, cfg = self.world.store, self.cfg
        if kind == "documents-exists":
            ids = body.get("ids", [])
            return 200, {"exists": [i for i in ids if i in DOCS or i == cfg.get("extra_doc")]}, {}
        if kind == "object-get":
            query = parse_qs(urlsplit(path).query)
            bucket, key = query.get("bucket", [""])[0], query.get("key", [""])[0]
            return 200, png_bytes(bucket, key), {"content-type": "image/png"}
        points = store.get(coll, []) if coll else []
        result = None
        if kind == "list-collections":
            result = {"collections": [{"name": c} for c in store]}
        elif kind == "exists":
            result = {"exists": coll in store}
        elif kind == "info":
            if coll not in store:
                return 404, {"status": {"error": "Not found: Collection `%s` doesn't exist!" % coll}, "time": 0}, {}
            result = coll_info(coll, cfg)
        elif kind == "WRITE:create-payload-index":
            result = {"operation_id": 1, "status": "completed"}
        elif kind in ("query", "scroll", "count"):
            matched = [p for p in points if (p["searchable"] or kind != "query") and body_ok(p, body)]
            if kind == "query" and coll and collection_kind(coll) == "text":
                self.query_count[coll] = self.query_count.get(coll, 0) + 1
                if self.query_count[coll] <= cfg.get("zero_text", 0):
                    matched = []
            offset = int(body.get("offset") or 0) if kind == "query" else 0
            limit = int(body.get("limit") or 10)
            page = matched[offset:offset + limit]
            next_page_offset = None
            if kind == "scroll" and cfg.get("paginate"):
                # Qdrant's scroll (continuation.md): ordered by point id; `offset` is the id the page starts at
                # (inclusive); `next_page_offset` is the next page's first id, null on the last page.
                matched = sorted(matched, key=lambda p: p["id"])
                start = 0
                if body.get("offset") is not None:
                    start = next((i for i, p in enumerate(matched) if p["id"] >= str(body["offset"])), len(matched))
                page = matched[start:start + limit]
                if start + limit < len(matched):
                    next_page_offset = matched[start + limit]["id"]
            wv = body.get("with_vector", body.get("with_vectors"))
            rows = []
            for i, p in enumerate(page):
                row = {"id": p["id"], "version": 1, "payload": p["payload"]}
                if kind == "query":
                    lower = 0.01 if coll == "ragflow_" + TB and not cfg.get("tie_scores") else 0.0
                    row["score"] = round(0.9 - 0.05 * (i + offset) - lower, 4)
                vectors = vectors_of(p, wv)
                if vectors is not None:
                    row["vector"] = vectors
                rows.append(row)
            result = {"points": rows} if kind == "query" else (
                {"points": rows, "next_page_offset": next_page_offset} if kind == "scroll" else {"count": len(matched)})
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
            # Go's S25 answer rule (q1vg_plan.md, F-Q-16 fixed in the lab): under a document restriction, a by-id
            # vision fetch drops the points of other documents from the answer (the fork's expansion then skips
            # them as neighbours it could not fetch). `scope_documents` is the request's document restriction.
            documents = cfg.get("scope_documents")
            if documents and collection_kind(coll).endswith("vision"):
                result = [row for row in result if row["payload"].get("doc_id") in documents]
        else:
            return 404, {"status": {"error": "fake: unmapped request %s %s" % (method, path)}}, {}
        return 200, {"result": result, "status": "ok", "time": 0}, {}

    def _handler(self):
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _do(self, method):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n) if n else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = {"_raw": raw.decode("utf-8", "replace")}
                kind, coll = classify(method, self.path)
                record = {"method": method, "path": self.path, "kind": kind, "collection": coll, "body": body,
                          "token": self.headers.get(TOKEN_HEADER)}
                with gateway.lock:
                    gateway.requests.append(record)
                    code, payload, headers = gateway._answer(method, self.path, body or {}, raw)
                    if kind == "query" and code == 200:
                        record["answered"] = [row["id"] for row in payload["result"]["points"]]
                out = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("content-type", headers.pop("content-type", "application/json"))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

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

        return Handler


_PNG = []


def png_bytes(bucket, key):
    """The golden generator's 8x8 image (its storage fixture answers every get with it)."""
    if not _PNG:
        import io
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (8, 8), (200, 10, 10)).save(out, format="PNG")
        _PNG.append(out.getvalue())
    return _PNG[0]


# ---------------------------------------------------------------- the golden generator's model stubs
class StubError(Exception):
    """Raised by the embedding stub for a question starting with `raise:` (error-frame tests)."""


def model_stubs(embedding_base, sparse_vector, np, denied):
    """Stub classes keyed by model type, as the golden generator builds them (TenantLLMService.model_instance).
    `denied` is the worker's SideEffectDenied (a rerank on a question starting with `deny:` raises it at the
    fork's rerank swallow site); a rerank on a question starting with `fail:` fails as an endpoint does (the fork
    falls back to RRF order and logs its RC-21 WARNING)."""

    class EmbeddingStub(embedding_base):
        def __init__(self, *a, **k):
            self.llm_name = "embedding-stub"
            self.max_length = 8192

        def encode(self, texts):
            return np.array([np.array(vec(t, 2048)) for t in texts]), 5 * len(texts)

        def encode_queries(self, text):
            if text.startswith("raise:"):
                error = StubError("stub failure " + text)
                if text == "raise:401":
                    error.code = 401
                elif text == "raise:str401":
                    error.code = "401"
                raise error
            v = np.array(vec(text, 2048))
            return v / np.linalg.norm(v), 5

    class VisionStub:
        def encode_visual_query(self, query):
            return [vec(query + str(i), 128) for i in range(12)], 7

        def pool_multivector(self, mv):
            return vec("pool", 128)

        def pool_multivector_rows(self, mv, max_rows=32):
            return mv[:max_rows]

    class RerankStub:
        def supports_multimodal(self):
            return True

        def image_refusal(self, image):
            # Not served by vLLM: the Qwen2-VL contract of JinaRerank.image_refusal never applies.
            return None

        def similarity(self, query, texts):
            return np.array([0.5 + 0.01 * (len(t) % 17) for t in texts]), 11

        def score_multimodal(self, query, candidates):
            if query.startswith("deny:"):
                raise denied("stub_denied")
            if query.startswith("fail:"):
                raise StubError("stub rerank failure")
            return [0.5 + 0.01 * (len(c.get("text") or "") % 17) for c in candidates], 13

    class SpladeStub:
        def encode_queries(self, text):
            return sparse_vector(indices=[5, 77, 1001], values=[0.4, 0.3, 0.2]), 3

    return {"embedding": EmbeddingStub, "vision_retrieval": VisionStub, "rerank": RerankStub, "splade": SpladeStub}
