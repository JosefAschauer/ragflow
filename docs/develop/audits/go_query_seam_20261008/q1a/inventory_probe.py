"""Gate Q1-a boundary inventory probe (2026-10-08).

Runs the fork's unchanged `/retrieval` route body (`chunk_api.retrieval_test`, decorators
unwrapped) inside the lab image with `--network none`, and records every boundary crossing:
ORM service and joint-service calls (served from named fixtures or raising `Unmapped`),
peewee model calls and raw SQL, Redis, Qdrant HTTP (a recording fake that evaluates filters),
object storage, model calls (stubs; no network), Langfuse/usage accounting, environment reads,
socket attempts, WARNING+ log records and every exception a vendored `except` handled.

Container (one run per branch):
  docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --tmpfs /tmp \
    -v <this dir>:/tmp/q1a:ro --user 0:1000 --cap-drop ALL --security-opt no-new-privileges \
    -w /sidecar --entrypoint /lab-python/bin/python ragflow-go-lab-app:local \
    -B /tmp/q1a/inventory_probe.py <branch> [--inject <site>]
  The run prints one JSON document after the line `=====Q1A-JSON=====`.
  --inject <site> refuses one boundary: `http:<kind>[@text|vision|doc_meta]` (kind = exists, info, query,
  scroll, retrieve, WRITE:create-payload-index, ...; the fake answers HTTP 500), `fx:<fixture or peewee name>`
  (e.g. `fx:DocumentService.get_by_ids`, `fx:peewee:Knowledgebase.get_by_id`), `model:<model>.<method>`
  (e.g. `model:rerank.score_multimodal`), `storage:<method>`. `--no-monitor` (debug) disables the
  `sys.settrace` exception tracking.
  --paginate (slice Q1-a2, review R12): the fake answers scrolls page by page as Qdrant does (points ordered by
  id, `limit` per page, `next_page_offset` = the id of the next page's first point, a request `offset` starts at
  that id inclusive) and the JSON gains `scrolls` (every scroll request body in full with the answer's
  `next_page_offset`) and `scroll_chains` (continuations grouped with the request they continue). Without the flag
  every scroll answers `next_page_offset: null`, as in the recorded inventory. `--inject http:scroll-continuation`
  refuses the first continuation request once (HTTP 500). Branches P1-P3 exist for this flag.
Host:
  python3 inventory_probe.py render <out dir with <run>.json files>   (stdlib only)

No production data: ids, payloads and texts are synthetic; the collection-info bodies are
production's schema (read-only GETs) and the vision KB settings are the TCM KB's
(`fixtures/`). No model, cloud endpoint or store outside this process is reached.
"""
import json
import os
import sys

SENTINEL = "=====Q1A-JSON====="
HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DIR = os.path.join(HERE, "fixtures")

# ---------------------------------------------------------------- synthetic identities
TA = "a1" * 16  # requesting user = tenant A (route: tenant_id = current_user.id)
TB = "b2" * 16  # second tenant (team-shared KB)
KB1 = "c0ffee01" * 4  # text KB, tenant A
KB2 = "c0ffee02" * 4  # text KB, tenant B, same embedding model, team permission
KBV = "c0ffee0a" * 4  # vision KB, tenant A, TCM vision settings
KBT = "c0ffee0c" * 4  # tag KB, tenant A
D1, D2, DX = "d0c00001" * 4, "d0c00002" * 4, "d0c000ff" * 4  # KB1 docs; DX has points but no row
D3 = "d0c00003" * 4  # KB2
DV = "d0c0000a" * 4  # KBV
DT = "d0c0000c" * 4  # KBT
DOCS = {D1: KB1, D2: KB1, D3: KB2, DV: KBV, DT: KBT}
EMBD_REF = "jina-embeddings-v4@default@HuggingFace"
EMBD_TM_ID = "e0" * 16
RERANK_REF = "jina-reranker-m0@default@Jina"
SEARCH_ID = "5e" * 16

# ---------------------------------------------------------------- branch matrix
BRANCHES = {
    "T1": dict(doc="text-only, one KB", req={"dataset_ids": [KB1], "question": "cold herb decoction"}),
    "T2": dict(doc="text, two KBs in two tenants (KB2 team-shared), same embedding",
               req={"dataset_ids": [KB1, KB2], "question": "cold herb decoction"}),
    "T3": dict(doc="document_ids given", req={"dataset_ids": [KB1], "question": "cold herb decoction", "document_ids": [D1]}),
    "T4": dict(doc="rerank_id given (text KB)", req={"dataset_ids": [KB1], "question": "cold herb decoction", "rerank_id": RERANK_REF}),
    "T5": dict(doc="highlight true", req={"dataset_ids": [KB1], "question": "cold herb decoction", "highlight": True}),
    "T6": dict(doc="page 2 with page_size 2", req={"dataset_ids": [KB1], "question": "cold herb decoction", "page": 2, "page_size": 2}),
    "T7": dict(doc="zero-hit (fake answers every text query empty), no doc filter",
               req={"dataset_ids": [KB1], "question": "cold herb decoction"}, zero_text=99),
    "T7d": dict(doc="zero-hit with document_ids (filter-only retry)",
                req={"dataset_ids": [KB1], "question": "cold herb decoction", "document_ids": [D1]}, zero_text=99),
    "T8": dict(doc="children: hits carry mom_id; parent fetched by id (retrieval_by_children)",
               req={"dataset_ids": [KB1], "question": "cold herb decoction"}, children=True),
    "T9": dict(doc="artifact GROUP members in hits; KB artifact_enrichment_enabled (group display annotation)",
               req={"dataset_ids": [KB1], "question": "cold herb decoction"}, groups=True),
    "T10": dict(doc="metadata_condition given (doc-meta collection present)",
                req={"dataset_ids": [KB1], "question": "cold herb decoction",
                     "metadata_condition": {"logic": "and", "conditions": [
                         {"name": "author", "comparison_operator": "is", "value": "alice"}]}}),
    "T10x": dict(doc="metadata_condition given, doc-meta collection ABSENT in the store",
                 req={"dataset_ids": [KB1], "question": "cold herb decoction",
                      "metadata_condition": {"logic": "and", "conditions": [
                          {"name": "author", "comparison_operator": "is", "value": "alice"}]}}, no_doc_meta=True),
    "T11": dict(doc="response metadata enrichment (include_metadata true)",
                req={"dataset_ids": [KB1], "question": "cold herb decoction", "include_metadata": True}),
    "T11x": dict(doc="include_metadata true, doc-meta collection ABSENT in the store",
                 req={"dataset_ids": [KB1], "question": "cold herb decoction", "include_metadata": True}, no_doc_meta=True),
    "T12": dict(doc="include_knowledge_compilation false", req={"dataset_ids": [KB1], "question": "cold herb decoction",
                                                               "include_knowledge_compilation": False}),
    "T13": dict(doc="empty token-sparse query (weighted_sum fallback): question of stop characters only",
                req={"dataset_ids": [KB1], "question": "? ? ?"}),
    "V1": dict(doc="vision KB (TCM settings), no rerank", req={"dataset_ids": [KBV], "question": "cold herb decoction"}, vision=True),
    "V2": dict(doc="vision KB with rerank (multimodal stub: image reads)",
               req={"dataset_ids": [KBV], "question": "cold herb decoction", "rerank_id": RERANK_REF}, vision=True),
    "V3": dict(doc="vision KB with vision_search_stages 3 (toolkit gate)", req={"dataset_ids": [KBV], "question": "cold herb decoction"},
               vision=True, stages=3),
    "V4": dict(doc="V1 with image_width/height on page points (grounding gate; no stored point has them)",
               req={"dataset_ids": [KBV], "question": "cold herb decoction"}, vision=True, image_size=True),
    "U1": dict(doc="V2 with model configs carrying an `id` (usage accounting)",
               req={"dataset_ids": [KBV], "question": "cold herb decoction", "rerank_id": RERANK_REF}, vision=True, model_id=True),
    "R1": dict(doc="toc_enhance true", req={"dataset_ids": [KB1], "question": "cold herb decoction", "toc_enhance": True}, toc=True),
    "R2": dict(doc="use_kg true", req={"dataset_ids": [KB1], "question": "cold herb decoction", "use_kg": True}),
    "R3": dict(doc="keyword true", req={"dataset_ids": [KB1], "question": "cold herb decoction", "keyword": True}),
    "R4": dict(doc="cross_languages given", req={"dataset_ids": [KB1], "question": "cold herb decoction", "cross_languages": ["English", "German"]}),
    "R5": dict(doc="KB with parser_config.tag_kb_ids", req={"dataset_ids": [KB1], "question": "cold herb decoction"}, tags=True),
    "R6": dict(doc="meta_data_filter method auto", req={"dataset_ids": [KB1], "question": "cold herb decoction",
                                                        "meta_data_filter": {"method": "auto"}}),
    "R7": dict(doc="search_id given", req={"question": "cold herb decoction", "search_id": SEARCH_ID}),
    "H": dict(doc="response helper pin (no route run)", req=None),
    "P1": dict(doc="T7d on a document with 300 more chunks (S16 filter-only scroll past one page; use --paginate)",
               req={"dataset_ids": [KB1], "question": "cold herb decoction", "document_ids": [D1]}, zero_text=99,
               big_doc=300),
    "P2": dict(doc="V1 whose vision points list 300 more source chunks (S21 hydration scroll past one page; use --paginate)",
               req={"dataset_ids": [KBV], "question": "cold herb decoction"}, vision=True, many_sources=300),
    "P3": dict(doc="V1 with 150 group members in distinct vision GROUPs, page_size 100 (S18/S22 group lookups at the "
                   "page bound; use --paginate)",
               req={"dataset_ids": [KBV], "question": "cold herb decoction", "page_size": 100, "similarity_threshold": 0},
               vision=True,
               many_groups=150),
    "P4": dict(doc="T9 with 150 members in distinct text GROUPs, page_size 100 (S18 group lookup at the page bound; "
                   "use --paginate)",
               req={"dataset_ids": [KB1], "question": "cold herb decoction", "page_size": 100, "similarity_threshold": 0},
               groups=True,
               many_text_groups=150),
}


# ================================================================ host-side rendering
ID_NAMES = {TA: "<TA>", TB: "<TB>", KB1: "KB1", KB2: "KB2", KBV: "KBV", KBT: "KBT"}


def _names(text):
    for raw, name in ID_NAMES.items():
        text = text.replace(raw, name)
    return text


def _first_anchor(item):
    return item.split(" — ", 1)[1].split(" < ")[0] if " — " in item else ""


def _qdrant_events(sections):
    """[(kind, collection, facts, client anchor)] from a run's qdrant section."""
    import re
    out, anchor = [], ""
    for item in sections.get("qdrant", []):
        if "HTTP" not in item:
            chain = item.split(" — ", 1)[1].split(" < ") if " — " in item else []
            outside = [a for a in chain if "qdrant_conn" not in a]
            anchor = (outside or chain or [""])[0]
            continue
        m = re.match(r".*HTTP `(\w+) ([^`]+)` facts=`(.*?)` body=", item)
        facts = json.loads(m.group(3))
        parts = m.group(2).split("/")
        coll = parts[3] if len(parts) > 3 else ""
        out.append((facts["kind"], _names(coll), facts, anchor))
    return out


def _shape_key(kind, facts):
    return json.dumps([kind, facts.get("collection_kind"), facts.get("shape"), facts.get("with_vector"),
                       "ids" in facts], sort_keys=True)


def render(out_dir):
    """Compact markdown of every <run>.json in out_dir: the shape table, then one block per run."""
    runs = {}
    for name in sorted(os.listdir(out_dir)):
        if name.endswith(".json"):
            with open(os.path.join(out_dir, name), encoding="utf-8") as stream:
                runs[name[:-5]] = json.load(stream)
    injected = {run: data for run, data in runs.items() if data.get("inject")}
    runs = {run: data for run, data in runs.items() if not data.get("inject")}
    shapes, shape_runs, shape_scope = {}, {}, {}
    for run, data in runs.items():
        for kind, coll, facts, anchor in _qdrant_events(data.get("sections", {})):
            if kind in ("exists", "info", "list-collections", "other"):
                continue
            key = _shape_key(kind, facts)
            if key not in shapes:
                shapes[key] = "S%d" % (len(shapes) + 1)
            shape_runs.setdefault(key, set()).add(run)
            shape_scope.setdefault(key, set()).add("%s @%s" % ("kb_id" if facts.get("kb_scope") else
                                                             ("NO FILTER" if not facts.get("filters") else "filter without kb_id"), anchor))
    lines = ["#### Qdrant request shapes (union; `exists`/`info` GETs omitted)", "",
             "| id | kind | collection | shape (filter keys, query, using, limits) | vectors / ids | scope | caller | runs |",
             "|---|---|---|---|---|---|---|---|"]
    for key, sid in sorted(shapes.items(), key=lambda kv: int(kv[1][1:])):
        kind, ck, shape, wv, ids = json.loads(key)
        scopes = sorted(shape_scope[key])
        lines.append("| %s | %s | %s | `%s` | %s | %s | %s | %s |" % (
            sid, kind, ck, json.dumps(shape) if shape else "", (json.dumps(wv) if wv else "") + (" ids" if ids else ""),
            "; ".join(sorted({x.split(" @")[0] for x in scopes})), "; ".join(sorted({x.split(" @")[1] for x in scopes})),
            ", ".join(sorted(shape_runs[key]))))
    lines.append("")
    for run, data in runs.items():
        sec = data.get("sections", {})
        lines.append("#### %s — %s%s" % (run, data.get("doc", ""), (" — inject `%s`" % data["inject"]) if data.get("inject") else ""))
        lines.append("")
        lines.append("- request: `%s`" % _names(json.dumps(data.get("request"), sort_keys=True)))
        if data.get("helpers"):
            for name, h in data["helpers"].items():
                if name.startswith("_"):
                    continue
                ctx = h.get("in_request_context") or {}
                lines.append("- `%s`: bare %s `%s`; in request context %s HTTP %s `%s`" % (
                    name, h["bare_type"], json.dumps(h.get("bare")), ctx.get("type"), ctx.get("status"), json.dumps(ctx.get("body"))))
            lines.append("")
            continue
        seq, seen = [], {}
        for item in sec.get("orm", []):
            name, tag = item.split("`")[1], item.split("[")[1].split("]")[0]
            k = "%s [%s] @%s" % (name, tag, _first_anchor(item))
            if k in seen:
                seen[k] += 1
            else:
                seen[k] = 1
                seq.append(k)
        if seq:
            lines.append("- ORM/service: " + "; ".join("`%s`%s" % (k, " ×%d" % seen[k] if seen[k] > 1 else "") for k in seq))
        sql = [x for x in sec.get("sql", []) if not x.startswith("`RetryingPooled") and not x.startswith("`dicts()")]
        if sql:
            lines.append("- peewee/SQL: " + "; ".join("`%s` @%s" % (x.split("`")[1], _first_anchor(x)) for x in sql))
        if sec.get("row_attrs"):
            lines.append("- row columns read: " + ", ".join(x.split("`")[1] for x in sec["row_attrs"]))
        q = []
        for kind, coll, facts, anchor in _qdrant_events(sec):
            tag = shapes.get(_shape_key(kind, facts), kind)
            label = {"exists": "exists", "info": "info"}.get(kind, tag)
            extra = []
            if facts.get("injected"):
                extra.append("REFUSED")
            if "returned" in facts:
                extra.append("→%d" % facts["returned"])
            q.append("%s(%s)%s" % (label, coll, (" " + " ".join(extra)) if extra else ""))
        if q:
            lines.append("- Qdrant: " + " · ".join(q))
        for title, key in (("Redis", "redis"), ("storage", "storage"), ("models", "model"), ("Langfuse/usage", "accounting"),
                           ("sockets", "socket"), ("env reads", "env"), ("UNMAPPED", "unmapped"), ("injected", "injected")):
            items = sec.get(key) or []
            if items:
                lines.append("- %s: %s" % (title, "; ".join(_names(x.replace("\n", " "))[:260] for x in items)))
        for x in sec.get("logs") or []:
            lines.append("- log: " + _names(x.replace("\n", " "))[:300])
        for x in sec.get("handled") or []:
            lines.append("- handled: " + _names(x.replace("\n", " "))[:320])
        r = data.get("response_summary") or {}
        lines.append("- response: code %s%s; data keys %s; chunks %s %s; total %s; doc_aggs %s %s; scope violations %s%s" % (
            r.get("code"), (" message `%s`" % r["message"][:160]) if r.get("message") else "", r.get("data_keys"),
            r.get("chunks"), r.get("chunk_ids"), r.get("total"), r.get("doc_aggs_type"),
            _names(json.dumps(r.get("doc_aggs"))) if isinstance(r.get("doc_aggs"), list) and len(json.dumps(r.get("doc_aggs"))) < 300 else "",
            r.get("scope_violations"), (" (route raised: `%s`)" % data["error"]) if data.get("error") else ""))
        lines.append("")
    lines += ["#### Fault injection (one boundary refused per run; the fake answers HTTP 500 where a gateway would refuse)", "",
              "| run | refused boundary | baseline code / chunks / total | observed code / chunks / total | silent loss | message | where the exception stopped (last vendored frame) |",
              "|---|---|---|---|---|---|---|"]
    for run, data in injected.items():
        base = (runs.get(data["branch"]) or {}).get("response_summary") or {}
        r = data.get("response_summary") or {}
        stops = []
        for h in (data.get("sections") or {}).get("handled", []):
            if "probe-injected" not in h and "Unexpected Response" not in h:
                continue
            stop = h.split(" — stopped in ", 1)[1].split(" (raised")[0] if " — stopped in " in h else h
            if "(_retry)" in stop or stop in stops:
                continue
            stops.append(stop)
        loss = []
        if r.get("code") == 0:
            for key, label in (("chunks_with_document_metadata", "document_metadata"), ("chunks_with_group_display", "group panel"),
                               ("chunks", "chunks")):
                if (base.get(key) or 0) > (r.get(key) or 0):
                    loss.append("%s %s→%s" % (label, base.get(key), r.get(key)))
            if sorted(base.get("chunk_ids") or []) != sorted(r.get("chunk_ids") or []) and not any(x.startswith("chunks") for x in loss):
                loss.append("chunk set differs")
        lines.append("| %s | `%s` | %s / %s / %s | %s / %s / %s | %s | %s | %s |" % (
            data["branch"], data["inject"], base.get("code"), base.get("chunks"), base.get("total"),
            r.get("code"), r.get("chunks"), r.get("total"), ", ".join(loss) or ("none visible" if r.get("code") == 0 else "—"),
            ((r.get("message") or "") or ("route body raised (Quart error handler): " + data["error"] if data.get("error") else ""))[:90].replace("|", "/").replace("\n", " "),
            "; ".join(stops) or "(none)"))
    lines.append("")
    print("\n".join(lines))


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "render":
    render(sys.argv[2])
    sys.exit(0)

# ================================================================ container side
import copy  # noqa: E402
import functools  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import inspect  # noqa: E402
import io  # noqa: E402
import logging  # noqa: E402
import pkgutil  # noqa: E402
import socket  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
import uuid  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

BRANCH = sys.argv[1] if len(sys.argv) > 1 else "T1"
INJECT = sys.argv[sys.argv.index("--inject") + 1] if "--inject" in sys.argv else None
PAGINATE = "--paginate" in sys.argv
CFG = BRANCHES[BRANCH]
VENDOR = "/sidecar/vendor/"
EVENTS = []
_LOCK = threading.Lock()
PHASE = {"name": "setup"}
TLS = threading.local()


def stage(label):
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    except Exception:
        rss = -1
    sys.stderr.write("[probe] %s maxrss=%sMiB t=%.1f\n" % (label, rss, time.monotonic()))
    sys.stderr.flush()


def rel(path):
    return path[len(VENDOR):] if path.startswith(VENDOR) else path


def anchor(limit=3):
    """The nearest vendored frames (innermost first), plus the thread-pool origin."""
    out = []
    frame = sys._getframe(1)
    while frame is not None and len(out) < limit:
        name = frame.f_code.co_filename
        if name.startswith(VENDOR):
            out.append("%s:%d" % (rel(name), frame.f_lineno))
        frame = frame.f_back
    origin = getattr(TLS, "origin", None)
    if origin:
        out.append("pool<-" + origin)
    return " < ".join(out)


def record(kind, name, detail=None, at=None):
    with _LOCK:
        EVENTS.append({"seq": len(EVENTS), "phase": PHASE["name"], "kind": kind, "name": name,
                       "detail": detail, "at": at if at is not None else anchor()})


class Unmapped(Exception):
    """Raised at a boundary that has no fixture. An ordinary Exception on purpose: a fork
    site that swallows it shows up as handled while the route still answers."""


def unmapped(name, detail=None):
    record("unmapped", name, detail)
    return Unmapped(name)


def short(value, depth=0):
    """A short argument summary: types, ids, lengths; never vectors."""
    if isinstance(value, str):
        return value if len(value) <= 48 else value[:45] + "..."
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        if depth > 1:
            return "{%d keys}" % len(value)
        return {str(k): short(v, depth + 1) for k, v in list(value.items())[:12]}
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        if seq and all(isinstance(v, (int, float)) for v in seq) and len(seq) > 6:
            return "<%d numbers>" % len(seq)
        if depth > 1 or len(seq) > 8:
            return "<%s of %d>" % (type(value).__name__, len(seq))
        return [short(v, depth + 1) for v in seq]
    return "<%s>" % type(value).__name__


def shrink(o):
    if isinstance(o, list) and o and all(isinstance(v, (int, float)) for v in o) and len(o) > 6:
        return "<%d numbers>" % len(o)
    if isinstance(o, list) and o and all(isinstance(v, list) for v in o) and all(
            v and all(isinstance(x, (int, float)) for x in v) for v in o):
        return "<%dx%d multivector>" % (len(o), len(o[0]))
    if isinstance(o, list):
        return [shrink(v) for v in o]
    if isinstance(o, dict):
        return {k: shrink(v) for k, v in o.items()}
    return o


# ================================================================ fake Qdrant (recording, filter-evaluating)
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
    # one page per chunk: the fork keeps one text candidate per (doc, page) (_candidate_key)
    PAGE_SEQ[0] += 1
    page = PAGE_SEQ[0]
    payload = {"id": cid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "doc-%s.pdf" % doc[-6:],
               "content_with_weight": text, "content_ltks": text.lower(), "title_tks": "doc " + doc[-6:],
               "available_int": 1, "page_num_int": [page], "position_int": [[page, 10, 200, 10, 60]], "top_int": [10],
               "img_id": "", "important_kwd": [], "question_kwd": [], "create_timestamp_flt": 1.7e9,
               "doc_type_kwd": "", "chunk_order_int": 0}
    payload.update(extra)
    return {"id": qid(cid), "payload": payload, "searchable": searchable,
            "vector": {"dense": vec(cid, 2048)}}


def vision_point(pid, kb, doc, scope, page, img, sources, searchable=True, **extra):
    payload = {"id": pid, "kb_id": kb, "doc_id": doc, "docnm_kwd": "tcm-%s.pdf" % doc[:6], "img_id": img,
               "page_num_int": [page], "position_int": [[page, 0, 1000, 0, 1400]],
               "content_with_weight": "page %d ocr text cold herb" % page, "content_ltks": "page ocr text cold herb",
               "vision_scope_kwd": scope, "source_chunk_ids_kwd": sources, "available_int": 1,
               "doc_type_kwd": "", "important_kwd": []}
    if CFG.get("image_size"):
        # The ingest unit carries image_width/height (task_executor.py:1312), but no stored point in
        # production or the lab has them (read-only counts, inventory.md); V4 alone sets them.
        payload.update(image_width=1000, image_height=1400)
    payload.update(extra)
    return {"id": qid(pid), "payload": payload, "searchable": searchable,
            "vector": {"vision_late": [vec(pid + str(i), 128) for i in range(16)],
                       "vision_dense": [vec(pid + "d" + str(i), 128) for i in range(4)]}}


def build_store():
    text_a, text_b = "ragflow_" + TA, "ragflow_" + TB
    store = {text_a: [], text_b: []}
    a = store[text_a]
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
    store[text_b] += [text_point("b1", KB2, D3, "Tenant B note on cold herb decoction.")]
    if CFG.get("big_doc"):
        a += [text_point("big%03d" % i, KB1, D1, "Bulk chunk %d of the long document." % i) for i in range(CFG["big_doc"])]
    many_sources = ["ms%03d" % i for i in range(CFG.get("many_sources", 0))]
    if many_sources:
        a += [text_point(cid, KBV, DV, "Source chunk %s on a page." % cid) for cid in many_sources]
    if CFG.get("many_groups"):
        a += [text_point("mg%03d" % i, KBV, DV, "Member %d of a figure about cold herb." % i, artifact_group_id="mgg%03d" % i)
              for i in range(CFG["many_groups"])]
    for i in range(CFG.get("many_text_groups", 0)):
        gid, member = "tgg%03d" % i, "tg%03d" % i
        a += [text_point(member, KB1, D1, "Member %d of a table about cold herb." % i, artifact_group_id=gid),
              text_point(gid, KB1, D1, "GROUP: table %d" % i, artifact_group_id=gid, artifact_group_kind="figure_group",
                         vision_scope_kwd="group", display_img_id="%s-group-%s.png" % (KB1, gid),
                         display_members_json=json.dumps({"width": 800, "height": 600, "members": [
                             {"id": member, "top": 0, "width": 800, "height": 300}]}))]
    if CFG.get("vision"):
        a += [text_point("vc1", KBV, DV, "Page one text on cold herb decoction.", page_num_int=[1]),
              text_point("vc2", KBV, DV, "Region text: figure of cold herb", artifact_group_id="vg1", page_num_int=[1]),
              text_point("vc3", KBV, DV, "Second page text about warm herbs.", page_num_int=[2])]
        half = len(many_sources) // 2
        for name, sfx in (("ragflow_%s_%s_vision" % (TA, KBV), "pk"), ("ragflow_%s_vision" % TA, "lg")):
            store[name] = [
                vision_point("vp1" + sfx, KBV, DV, "page", 1, "%s-page-1-%s.png" % (KBV, sfx), ["vc1"] + many_sources[:half]),
                vision_point("vr1" + sfx, KBV, DV, "region", 1, "%s-region-1-%s.png" % (KBV, sfx), ["vc2"],
                             vision_region_chunk_id_kwd="vc2", artifact_group_id="vg1"),
                vision_point("vp2" + sfx, KBV, DV, "page", 2, "%s-page-2-%s.png" % (KBV, sfx), ["vc3"] + many_sources[half:]),
                vision_point("vctx" + sfx, KBV, DV, "page", 3, "%s-page-3-%s.png" % (KBV, sfx), [], vision_context_only_b=True),
            ]
        # the vision GROUP lives only in the per-KB collection (annotate_group_displays looks there)
        store["ragflow_%s_%s_vision" % (TA, KBV)].append(
            vision_point("vg1", KBV, DV, "group", 1, "", ["vc2"], artifact_group_id="vg1",
                         artifact_group_kind="figure_group", display_img_id="%s-group-vg1.png" % KBV,
                         display_members_json=json.dumps({"width": 800, "height": 600, "members": [
                             {"id": "vc2", "top": 0, "width": 800, "height": 300}]})))
        for i in range(CFG.get("many_groups", 0)):
            gid, member = "mgg%03d" % i, "mg%03d" % i
            store["ragflow_%s_%s_vision" % (TA, KBV)].append(
                vision_point(gid, KBV, DV, "group", 1, "", [member], artifact_group_id=gid,
                             artifact_group_kind="figure_group", display_img_id="%s-group-%s.png" % (KBV, gid),
                             display_members_json=json.dumps({"width": 800, "height": 600, "members": [
                                 {"id": member, "top": 0, "width": 800, "height": 300}]})))
    if not CFG.get("no_doc_meta"):
        meta = "ragflow_doc_meta_" + TA
        store[meta] = [{"id": qid(D1), "searchable": True, "vector": {"dense": [0.0] * 8},
                        "payload": {"id": D1, "kb_id": KB1, "meta_fields": {"author": "alice", "year": "2020"}}},
                       {"id": qid(D2), "searchable": True, "vector": {"dense": [0.0] * 8},
                        "payload": {"id": D2, "kb_id": KB1, "meta_fields": {"author": "bob"}}}]
    return store


STORE = build_store()
QUERY_COUNT = {}
SCROLLS = []  # --paginate: every scroll request (full body) and its answer's next_page_offset
CONTINUATION_REFUSED = []


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as stream:
        return json.load(stream)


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
    key = c.get("key")
    v = payload.get(key)
    vals = v if isinstance(v, list) else [v]
    if "match" in c and c["match"] is not None:
        m = c["match"]
        if "any" in m:
            return any(x in m["any"] for x in vals)
        if "value" in m:
            return m["value"] in vals
        if "except" in m:
            return not any(x in m["except"] for x in vals)
        if "text" in m:
            return any(isinstance(x, str) and m["text"].lower() in x.lower() for x in vals)
        raise ValueError("probe fake: unsupported match %r" % m)
    if "range" in c and c["range"] is not None:
        r = c["range"]
        nums = [x for x in vals if isinstance(x, (int, float))]
        def ok(x):
            return all([r.get("lt") is None or x < r["lt"], r.get("lte") is None or x <= r["lte"],
                        r.get("gt") is None or x > r["gt"], r.get("gte") is None or x >= r["gte"]])
        return any(ok(x) for x in nums)
    raise ValueError("probe fake: unsupported condition %r" % c)


def filter_ok(point, f):
    if not f:
        return True
    for c in f.get("must") or []:
        if not cond_ok(point, c):
            return False
    for c in f.get("must_not") or []:
        if cond_ok(point, c):
            return False
    should = f.get("should") or []
    if should and not any(cond_ok(point, c) for c in should):
        return False
    return True


def all_filters(body):
    """Every filter at every level of a query body: (path, filter)."""
    out = []
    def walk(node, path):
        if isinstance(node, dict):
            for key in ("filter",):
                if key in node:
                    out.append((path + "." + key, node[key]))
            pre = node.get("prefetch")
            if isinstance(pre, dict):
                walk(pre, path + ".prefetch")
            elif isinstance(pre, list):
                for i, p in enumerate(pre):
                    walk(p, path + ".prefetch[%d]" % i)
    walk(body or {}, "$")
    return out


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
    walk(f)
    return keys


def kb_scope(f):
    """kb_id values a filter's top-level `must` pins (match any/value); None when absent."""
    for c in (f or {}).get("must") or []:
        if c.get("key") == "kb_id" and c.get("match"):
            m = c["match"]
            return sorted(m.get("any") or [m.get("value")])
    return None


def query_shape(body):
    """A compact, comparable digest of a query/scroll body: the gateway's shape key."""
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


def vectors_of(point, with_vector):
    if not with_vector:
        return None
    if with_vector is True:
        return point["vector"]
    return {k: v for k, v in point["vector"].items() if k in with_vector}


def classify(method, path):
    p = path.split("?")[0]
    if p.startswith("/qdrant"):
        p = p[len("/qdrant"):]
    parts = p.strip("/").split("/")
    coll = parts[1] if len(parts) > 1 and parts[0] == "collections" else None
    tail = "/".join(parts[2:])
    if coll is None:
        return "list-collections" if p.rstrip("/") == "/collections" else "other", coll, tail
    if tail == "exists":
        return "exists", coll, tail
    if tail == "" and method == "GET":
        return "info", coll, tail
    if tail == "" and method == "PUT":
        return "WRITE:create-collection", coll, tail
    if tail == "" and method == "PATCH":
        return "WRITE:update-collection", coll, tail
    if tail == "index":
        return "WRITE:create-payload-index", coll, tail
    if tail == "points/query":
        return "query", coll, tail
    if tail == "points/query/batch":
        return "query-batch", coll, tail
    if tail == "points/scroll":
        return "scroll", coll, tail
    if tail == "points/count":
        return "count", coll, tail
    if tail == "points" and method == "POST":
        return "retrieve", coll, tail
    if tail.startswith("points/facet"):
        return "facet", coll, tail
    return "WRITE:" + method + " " + tail, coll, tail


def coll_kind(coll):
    if coll is None:
        return ""
    if coll.startswith("ragflow_doc_meta_"):
        return "doc_meta"
    if coll.endswith("_vision"):
        return "vision"
    return "text"


def inject_http(kind, coll):
    if not INJECT or not INJECT.startswith("http:"):
        return False
    spec = INJECT[5:]
    want_kind, _, want_coll = spec.partition("@")
    return kind == want_kind and (not want_coll or coll_kind(coll) == want_coll)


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
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", "replace")
        kind, coll, tail = classify(method, self.path)
        facts = {"kind": kind, "collection_kind": coll_kind(coll)}
        if isinstance(body, dict):
            filters = all_filters(body)
            facts["filters"] = len(filters)
            facts["filters_without_kb_id"] = [p for p, f in filters if kb_scope(f) is None]
            facts["kb_scope"] = sorted({k for _, f in filters for k in (kb_scope(f) or [])})
            facts["filter_keys"] = sorted({k for _, f in filters for k in filter_keys(f)})
            wv = body.get("with_vector", body.get("with_vectors"))
            if wv:
                facts["with_vector"] = wv
            if kind in ("query", "scroll", "count"):
                facts["shape"] = query_shape(body)
            if "ids" in body:
                facts["ids"] = len(body["ids"])
        result, code = None, 200
        if (INJECT == "http:scroll-continuation" and kind == "scroll" and isinstance(body, dict)
                and body.get("offset") is not None and not CONTINUATION_REFUSED):
            CONTINUATION_REFUSED.append(True)
            facts["injected"] = True
            record("qdrant-http", "%s %s" % (method, self.path.split("?")[0]), {"body": shrink(body), "facts": facts}, at="(server)")
            SCROLLS.append({"collection": coll, "body": body, "refused": True})
            return self._send(500, {"status": {"error": "probe-injected refusal"}, "time": 0})
        if inject_http(kind, coll):
            facts["injected"] = True
            record("qdrant-http", "%s %s" % (method, self.path.split("?")[0]), {"body": shrink(body), "facts": facts}, at="(server)")
            return self._send(500, {"status": {"error": "probe-injected refusal"}, "time": 0})
        points = STORE.get(coll, []) if coll else []
        if kind == "list-collections":
            result = {"collections": [{"name": c} for c in STORE]}
        elif kind == "exists":
            result = {"exists": coll in STORE}
        elif kind == "info":
            if coll not in STORE:
                code, result = 404, None
            else:
                result = coll_info(coll)
        elif kind.startswith("WRITE:"):
            if kind == "WRITE:create-collection":
                STORE.setdefault(coll, [])
                result = True
            elif kind == "WRITE:create-payload-index":
                result = {"operation_id": 1, "status": "completed"}
            else:
                result = True
        elif kind in ("query", "scroll", "count"):
            filters = [f for _, f in all_filters(body)]
            matched = [p for p in points if (p["searchable"] or kind != "query") and all(filter_ok(p, f) for f in filters)]
            if kind == "query" and coll_kind(coll) == "text":
                QUERY_COUNT[coll] = QUERY_COUNT.get(coll, 0) + 1
                if QUERY_COUNT[coll] <= CFG.get("zero_text", 0):
                    matched = []
                    facts["zero_hit_mode"] = True
            offset = int(body.get("offset") or 0) if kind == "query" else 0
            limit = int(body.get("limit") or 10)
            page = matched[offset:offset + limit]
            next_page_offset = None
            if kind == "scroll" and PAGINATE:
                # Qdrant's scroll: ordered by point id; `offset` is the id the page starts at (inclusive);
                # `next_page_offset` is the id of the next page's first point, null on the last page.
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
                    # --paginate: a slower decay keeps >100 hits positive (P3/P4 fill a 100-chunk page)
                    row["score"] = round(0.9 - (0.0005 if PAGINATE else 0.05) * (i + offset), 4)
                vectors = vectors_of(p, wv)
                if vectors is not None:
                    row["vector"] = vectors
                rows.append(row)
            facts["returned"] = len(rows)
            if kind == "query":
                result = {"points": rows}
            elif kind == "scroll":
                result = {"points": rows, "next_page_offset": next_page_offset}
                if PAGINATE:
                    facts["next_page_offset"] = next_page_offset
                    SCROLLS.append({"collection": coll, "body": body, "matched": len(matched), "returned": len(rows),
                                    "next_page_offset": next_page_offset})
            else:
                result = {"count": len(matched)}
        elif kind == "retrieve":
            wanted = {str(x) for x in body.get("ids", [])}
            wv = body.get("with_vector", body.get("with_vectors"))
            rows = []
            for p in points:
                if p["id"] in wanted:
                    row = {"id": p["id"], "version": 1, "payload": p["payload"]}
                    vectors = vectors_of(p, wv)
                    if vectors is not None:
                        row["vector"] = vectors
                    rows.append(row)
            facts["returned"] = len(rows)
            facts["returned_kb_ids"] = sorted({r["payload"].get("kb_id") for r in rows})
            result = rows
        else:
            result = {}
        record("qdrant-http", "%s %s" % (method, self.path.split("?")[0]), {"body": shrink(body), "facts": facts}, at="(server)")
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

# ================================================================ isolation (as index mode) + pre-import recorders
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as cb  # noqa: E402
import faulthandler  # noqa: E402

faulthandler.enable()

cb.isolate("index")
cb.allow_endpoint("127.0.0.1", PORT)
CONF_DIR = "/tmp/q1a-conf"
os.makedirs(CONF_DIR, exist_ok=True)
with open(CONF_DIR + "/service_conf.yaml", "w", encoding="utf-8") as stream:
    stream.write("mysql:\n  name: canonical_isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\n"
                 "redis: {}\n"
                 "minio:\n  host: minio.invalid:9000\n  user: probe\n  password: probe\n"
                 "qdrant:\n  host: 127.0.0.1\n  http_port: %d\n  grpc_port: 1\n  https: false\n  prefer_grpc: false\n"
                 "  timeout: 10\n  sparse_model: token\n  sparse_vocab_size: 4294967296\n  text_index_tokenizer: multilingual\n" % PORT)
os.environ["RAGFLOW_CONFIG"] = CONF_DIR + "/service_conf.yaml"
os.environ["DOC_ENGINE"] = "qdrant"

_getaddrinfo = socket.getaddrinfo


def rec_getaddrinfo(host, port, *a, **k):
    if not (host in ("127.0.0.1", b"127.0.0.1") and int(port or 0) == PORT):
        record("socket", "getaddrinfo", {"host": str(host), "port": port})
    return _getaddrinfo(host, port, *a, **k)


socket.getaddrinfo = rec_getaddrinfo
_connect = socket.socket.connect


def rec_connect(self, address):
    if not (isinstance(address, tuple) and address[0] == "127.0.0.1" and address[1] == PORT):
        record("socket", "connect", {"address": str(address)})
    return _connect(self, address)


socket.socket.connect = rec_connect

LOGS = []
_handle = logging.Logger.handle


def rec_handle(self, rec):
    if rec.levelno >= logging.WARNING and PHASE["name"] == "request":
        try:
            message = rec.getMessage()
        except Exception as error:  # a malformed record is itself evidence
            message = "<unformattable: %r>" % error
        exc = None
        if rec.exc_info and rec.exc_info[1] is not None:
            exc = "%s: %s" % (type(rec.exc_info[1]).__name__, str(rec.exc_info[1])[:200])
        LOGS.append({"logger": rec.name, "level": rec.levelname, "msg": message[:300], "exc": exc,
                     "site": "%s:%d" % (rel(rec.pathname), rec.lineno)})
    return _handle(self, rec)


logging.Logger.handle = rec_handle

import peewee  # noqa: E402


def rec_db_connect(self, *a, **k):
    # Entered by @DB.connection_context() around passthrough methods; nothing connects.
    record("peewee-connect", type(self).__name__)
    return False


def rec_execute_sql(self, sql, params=None, *a, **k):
    raise unmapped("SQL", {"sql": str(sql)[:400], "params": short(list(params or []))})


def guard_database(klass):
    klass.connect = rec_db_connect
    klass.execute_sql = rec_execute_sql
    klass.is_closed = lambda self: True
    klass.close = lambda self: False


guard_database(peewee.Database)

from lab_imports import activate  # noqa: E402

activate(resource_base="/lab-assets")
from api.db import db_models  # noqa: E402  (the fork's DB subclass overrides execute_sql with retries)

guard_database(type(db_models.DB))


class RecRedis:
    DEFAULTS = {"get": None, "set": True, "exist": False, "set_obj": True, "mget": None, "delete": True,
                "get_or_create_secret_key": None, "is_alive": False}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            record("redis", name, {"key": short(args[0]) if args else None, "argc": len(args), "kwargs": sorted(kwargs)})
            if name == "get_or_create_secret_key":
                return args[1] if len(args) > 1 else "probe"
            return self.DEFAULTS.get(name)
        return call


import rag.utils.redis_conn as redis_conn  # noqa: E402

REAL_REDIS = redis_conn.REDIS_CONN
FAKE_REDIS = RecRedis()
redis_conn.REDIS_CONN = FAKE_REDIS

# ================================================================ import the fork's API package as the API process does
PHASE["name"] = "import"
stage('import start')
IMPORT = {}
_t = time.monotonic()
try:
    import api.apps  # noqa: F401,E402  (settings.init_settings(), every blueprint, chunk_api via register_page)
    IMPORT["api.apps"] = "ok"
except BaseException as error:  # recorded, never hidden
    IMPORT["api.apps"] = "FAIL %s: %s" % (type(error).__name__, error)
    IMPORT["traceback"] = traceback.format_exception(error)[-6:]
IMPORT["seconds"] = round(time.monotonic() - _t, 2)
PHASE["name"] = "post-import"
stage('import done')


def rebind(original, replacement, label):
    """Replace every module-level binding of `original` (from-imports included)."""
    sites = []
    for mname, module in list(sys.modules.items()):
        d = getattr(module, "__dict__", None)
        if not d or module is sys.modules[__name__]:
            continue
        for key, value in list(d.items()):
            if value is original:
                d[key] = replacement
                sites.append("%s.%s" % (mname, key))
    return sites


REBOUND = {"REDIS_CONN": rebind(REAL_REDIS, FAKE_REDIS, "redis")}

from common import settings  # noqa: E402
from rag.nlp import search  # noqa: E402
import canonical_index as ci  # noqa: E402

CONN = ci.qdrant_connection("http://127.0.0.1:%d" % PORT)
INIT_CONN = settings.docStoreConn
settings.docStoreConn = CONN
settings.retriever = search.Dealer(CONN)
from rag.graphrag import search as kg_search  # noqa: E402

settings.kg_retriever = kg_search.KGSearch(CONN)
settings.DOC_ENGINE_QDRANT = True
SETTINGS_SEEN = {"QDRANT_after_init": short(dict(settings.QDRANT or {})), "DOC_ENGINE": settings.DOC_ENGINE,
                 "init_docStoreConn": type(INIT_CONN).__name__, "STORAGE_IMPL_at_init": type(settings.STORAGE_IMPL).__name__}
settings.QDRANT = {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}

# ---------------------------------------------------------------- object storage
from PIL import Image  # noqa: E402

_png = io.BytesIO()
Image.new("RGB", (8, 8), (200, 10, 10)).save(_png, format="PNG")
PNG = _png.getvalue()


class RecStorage:
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            record("storage", name, {"args": short(list(args)), "kwargs": short(kwargs)})
            if INJECT == "storage:" + name:
                record("injected", "storage." + name)
                raise RuntimeError("probe-injected storage failure")
            if name in ("get",):
                return PNG
            if name in ("obj_exist",):
                return True
            raise unmapped("storage." + name)
        return call


settings.STORAGE_IMPL = RecStorage()

# ---------------------------------------------------------------- model stubs (constructed by TenantLLMService.model_instance)
import numpy as np  # noqa: E402
from rag.llm.embedding_model import Base as EmbeddingBase  # noqa: E402
from rag.utils.sparse_vector import SparseVector  # noqa: E402


def model_call(model, method, **detail):
    record("model", "%s.%s" % (model, method), detail)
    if INJECT == "model:%s.%s" % (model, method):
        record("injected", "model:%s.%s" % (model, method))
        raise RuntimeError("probe-injected model failure")


class EmbeddingStub(EmbeddingBase):
    def __init__(self, *a, **k):
        self.llm_name = "embedding-stub"
        self.max_length = 8192

    def encode(self, texts):
        model_call("embedding", "encode", n=len(texts))
        return np.array([np.array(vec(t, 2048)) for t in texts]), 5 * len(texts)

    def encode_queries(self, text):
        model_call("embedding", "encode_queries", n=1)
        v = np.array(vec(text, 2048))
        return v / np.linalg.norm(v), 5


class VisionStub:
    def encode_visual_query(self, query):
        model_call("vision_retrieval", "encode_visual_query", n=1)
        return [vec(query + str(i), 128) for i in range(12)], 7

    def pool_multivector(self, mv):
        model_call("vision_retrieval", "pool_multivector", rows=len(mv))
        return vec("pool", 128)

    def pool_multivector_rows(self, mv, max_rows=32):
        model_call("vision_retrieval", "pool_multivector_rows", rows=len(mv))
        return mv[:max_rows]

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.vision_retrieval." + name)


class RerankStub:
    def supports_multimodal(self):
        model_call("rerank", "supports_multimodal")
        return True

    def similarity(self, query, texts):
        model_call("rerank", "similarity", n=len(texts))
        return np.array([0.5 + 0.01 * (len(t) % 17) for t in texts]), 11

    def score_multimodal(self, query, candidates):
        model_call("rerank", "score_multimodal", n=len(candidates),
                   with_image=sum(1 for c in candidates if c.get("image") is not None))
        return [0.5 + 0.01 * (len(c.get("text") or "") % 17) for c in candidates], 13

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.rerank." + name)


class ChatStub:
    """Records; never reaches a network."""

    def __init__(self):
        self.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.is_tools = False

    async def async_chat(self, system, history, gen_conf=None, **kwargs):
        model_call("chat", "async_chat", system_chars=len(system or ""), history=len(history or []))
        return "probe chat output", 3

    def chat(self, system, history, gen_conf=None, **kwargs):
        model_call("chat", "chat", system_chars=len(system or ""), history=len(history or []))
        return "probe chat output", 3

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise unmapped("model.chat." + name)


class SpladeStub:
    def encode_queries(self, text):
        model_call("splade", "encode_queries", n=1)
        return SparseVector(indices=[5, 77, 1001], values=[0.4, 0.3, 0.2]), 3


def model_type_of(config):
    t = config.get("model_type")
    return getattr(t, "value", t)


def model_config(kind, ref):
    cfg = {"llm_factory": ref.split("@")[-1] if "@" in ref else "Jina", "api_key": "", "llm_name": ref.split("@")[0],
           "api_base": "http://model-stub.invalid", "model_type": kind, "is_tools": False, "max_tokens": 8192,
           "runtime_model_name": ref.split("@")[0], "profile": None}
    if CFG.get("model_id"):
        cfg["id"] = 4242
    return cfg


# ---------------------------------------------------------------- rows
from api.db import db_models  # noqa: E402

ROW_READS = {}


class Row:
    """A strict ORM row: model columns answer (and are recorded); anything else is Unmapped."""

    def __init__(self, table, fields):
        object.__setattr__(self, "_t", table)
        object.__setattr__(self, "_f", fields)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        table, fields = object.__getattribute__(self, "_t"), object.__getattribute__(self, "_f")
        if name in fields:
            ROW_READS.setdefault(table, {}).setdefault(name, anchor(1))
            return fields[name]
        if name == "to_dict":
            def to_dict():
                ROW_READS.setdefault(table, {}).setdefault("to_dict()", anchor(1))
                return dict(fields)
            return to_dict
        raise unmapped("row.%s.%s" % (table, name))

    def __setattr__(self, name, value):
        record("row-write", "row.%s.%s" % (object.__getattribute__(self, "_t"), name))
        object.__getattribute__(self, "_f")[name] = value


def model_defaults(model):
    out = {}
    for name, field in model._meta.fields.items():
        default = field.default
        out[name] = default() if callable(default) else default
    return out


TCM_PC = load_fixture("tcm_kb_parser_config.json")


def kb_row(kb_id):
    fields = model_defaults(db_models.Knowledgebase)
    tenant = TB if kb_id == KB2 else TA
    pc = {"chunk_token_num": 512, "delimiter": "\\n", "layout_recognize": "DeepDOC", "topn_tags": 3}
    if kb_id == KBV:
        pc = copy.deepcopy(TCM_PC)
        if CFG.get("stages"):
            pc["vision_search_stages"] = CFG["stages"]
    if CFG.get("groups") and kb_id == KB1:
        pc["artifact_enrichment_enabled"] = True
    if CFG.get("tags") and kb_id == KB1:
        pc["tag_kb_ids"] = [KBT]
    fields.update(id=kb_id, tenant_id=tenant, name="kb-" + kb_id[:8], embd_id=EMBD_REF, tenant_embd_id=EMBD_TM_ID,
                  parser_id="naive", parser_config=pc, status="1", permission="team" if kb_id == KB2 else "me",
                  language="English", pagerank=0, doc_num=2, chunk_num=6, token_num=100, created_by=tenant)
    return Row("knowledgebase", fields)


class Query(list):
    def dicts(self):
        record("orm-query", "dicts()")
        return list(self)


# ---------------------------------------------------------------- fixtures (= the adapter list) and passthroughs
def known_kb(kb_id):
    return kb_id in (KB1, KB2, KBV, KBT)


def fx_get_by_ids(ids, cols=None):
    return Query(kb_row(i) for i in ids if known_kb(i))


def fx_get_by_id(kb_id):
    return (True, kb_row(kb_id)) if known_kb(kb_id) else (False, None)


def fx_doc_get_by_ids(ids, cols=None):
    return Query({"id": i} for i in ids if i in DOCS)


def fx_list_documents_by_ids(kb_ids):
    return [d for d, kb in DOCS.items() if kb in kb_ids]


def fx_joined_tenants(user_id):
    return [{"tenant_id": TB, "role": "normal"}] if user_id == TA else []


def fx_model_instance(config, lang="Chinese", **kwargs):
    t = model_type_of(config)
    stubs = {"embedding": EmbeddingStub, "rerank": RerankStub, "vision_retrieval": VisionStub, "chat": ChatStub}
    if t not in stubs:
        raise unmapped("model_instance:" + str(t))
    record("model", "model_instance", {"type": t, "llm_name": config.get("llm_name"), "factory": config.get("llm_factory"),
                                       "has_id": "id" in config})
    return stubs[t]()


def fx_cfg_by_id(tenant_id, model_type, model_id):
    t = getattr(model_type, "value", model_type)
    return model_config(t, EMBD_REF if t == "embedding" else str(model_id))


def fx_cfg_provider(tenant_id, model_type, model_name):
    return model_config(getattr(model_type, "value", model_type), model_name)


def fx_resolve(tenant_id, model_type, model_ref):
    return model_config(getattr(model_type, "value", model_type), model_ref)


def fx_vision_by_name(tenant_id, model_type, model_name):
    return model_config(getattr(model_type, "value", model_type), model_name)


def fx_default_model(tenant_id, model_type):
    t = getattr(model_type, "value", model_type)
    return model_config(t, "chat-model@default@OpenAI-API-Compatible")


def fx_composite_names(ids):
    return {i: EMBD_REF for i in ids}


def fx_search_detail(search_id):
    return {"id": search_id, "tenant_id": TA, "search_config": {"kb_ids": [KB1], "similarity_threshold": 0.2}}


def fx_increase_usage(model_id, used_tokens, *a, **k):
    record("usage", "increase_usage_by_id", {"id": model_id, "tokens": used_tokens})
    return True


def fx_langfuse(**kwargs):
    record("langfuse", "filter_by_tenant", short(kwargs))
    return None


def fx_peewee_kb_get_by_id(pk, *a, **k):
    if not known_kb(pk):
        raise db_models.Knowledgebase.DoesNotExist(pk)
    return kb_row(pk)


def fx_sparse_model(mode, model_name=None):
    record("model", "get_vision_sparse_model", {"mode": mode, "model": model_name})
    if (mode or "off").strip().lower() == "off":
        return None
    return SpladeStub()


FIXTURES = {
    "KnowledgebaseService.get_by_ids": fx_get_by_ids,
    "KnowledgebaseService.get_by_id": fx_get_by_id,
    "KnowledgebaseService.list_documents_by_ids": fx_list_documents_by_ids,
    "DocumentService.get_by_ids": fx_doc_get_by_ids,
    "TenantService.get_joined_tenants_by_user_id": fx_joined_tenants,
    "TenantLLMService.model_instance": fx_model_instance,
    "TenantLLMService.increase_usage_by_id": fx_increase_usage,
    "TenantLangfuseService.filter_by_tenant": fx_langfuse,
    "SearchService.get_detail": fx_search_detail,
    "tenant_model_service.get_model_config_by_id": fx_cfg_by_id,
    "tenant_model_service.get_model_config_from_provider_instance": fx_cfg_provider,
    "tenant_model_service.resolve_model_config": fx_resolve,
    "tenant_model_service.get_vision_model_config_by_name": fx_vision_by_name,
    "tenant_model_service.get_tenant_default_model_by_type": fx_default_model,
    "tenant_model_service.get_composite_model_name_by_ids": fx_composite_names,
    "peewee:Knowledgebase.get_by_id": fx_peewee_kb_get_by_id,
    "vision_sparse.get_vision_sparse_model": fx_sparse_model,
}
# Run the real body; the crossings inside are recorded at the deeper layer.
PASSTHROUGH = {
    "KnowledgebaseService.accessible": "composite: get_by_id + row status/tenant_id/permission + joined tenants",
    "DocMetadataService.*": "composite: peewee Knowledgebase.get_by_id + doc-meta collection reads",
}


def passthrough(name):
    cls = name.split(".")[0]
    return name in PASSTHROUGH or (cls + ".*") in PASSTHROUGH


def serve(name, original_call, args, kwargs):
    record("orm", name, {"args": short(list(args)), "kwargs": short(kwargs)})
    if INJECT == "fx:" + name:
        record("injected", name)
        raise RuntimeError("probe-injected: " + name)
    if name in FIXTURES:
        return FIXTURES[name](*args, **kwargs)
    if passthrough(name):
        return original_call(*args, **kwargs)
    raise unmapped(name, {"args": short(list(args))})


WRAPPED = []
IMPORT_FAILURES = {}


def service_plan(cls):
    """(attr, raw descriptor) for every class/static method, read before any class is wrapped."""
    plan = []
    for attr in dir(cls):
        if attr.startswith("__"):
            continue
        try:
            raw = inspect.getattr_static(cls, attr)
        except AttributeError:
            continue
        if isinstance(raw, (classmethod, staticmethod)):
            plan.append((attr, raw))
    return plan


def wrap_service_class(cls, plan):
    for attr, raw in plan:
        name = "%s.%s" % (cls.__name__, attr)
        if isinstance(raw, classmethod):
            func = raw.__func__

            def make_cm(func=func, name=name):
                def w(klass, *args, **kwargs):
                    return serve(name, lambda *a, **k: func(klass, *a, **k), args, kwargs)
                return classmethod(w)
            setattr(cls, attr, make_cm())
            WRAPPED.append(name)
        elif isinstance(raw, staticmethod):
            func = raw.__func__

            def make_sm(func=func, name=name):
                def w(*args, **kwargs):
                    return serve(name, func, args, kwargs)
                return staticmethod(w)
            setattr(cls, attr, make_sm())
            WRAPPED.append(name)


def import_all(package):
    pkg = importlib.import_module(package)
    for info in pkgutil.walk_packages(pkg.__path__, package + "."):
        try:
            importlib.import_module(info.name)
        except BaseException as error:
            IMPORT_FAILURES[info.name] = "%s: %s" % (type(error).__name__, str(error)[:160])


for package in ("api.db.services", "api.db.joint_services"):
    import_all(package)
SERVICE_CLASSES = set()
stage('services imported')
for mname, module in list(sys.modules.items()):
    if not mname.startswith(("api.db.services", "api.db.joint_services")):
        continue
    for value in list(vars(module).values()):
        if inspect.isclass(value) and value.__name__.endswith("Service") and value.__module__.startswith(("api.db.", "common.")):
            SERVICE_CLASSES.add(value)
from api.db.services.common_service import CommonService  # noqa: E402

SERVICE_CLASSES.add(CommonService)
PLANS = {klass: service_plan(klass) for klass in SERVICE_CLASSES}
for klass, plan in PLANS.items():
    wrap_service_class(klass, plan)

# joint-service module functions (strict: fixture or Unmapped), rebound everywhere they were imported
JOINT_REBOUND = {}
for mname, module in list(sys.modules.items()):
    if not mname.startswith("api.db.joint_services."):
        continue
    short_mod = mname.rsplit(".", 1)[-1]
    for fname, func in list(vars(module).items()):
        if inspect.isfunction(func) and func.__module__ == mname:
            name = "%s.%s" % (short_mod, fname)

            def make(func=func, name=name):
                @functools.wraps(func)
                def w(*args, **kwargs):
                    return serve(name, func, args, kwargs)
                return w
            JOINT_REBOUND[name] = rebind(func, make(), name)

# selected free functions that are boundaries (model loading)
from rag.utils import vision_sparse  # noqa: E402

_real_sparse = vision_sparse.get_vision_sparse_model


def w_sparse(*args, **kwargs):
    return serve("vision_sparse.get_vision_sparse_model", _real_sparse, args, kwargs)


JOINT_REBOUND["vision_sparse.get_vision_sparse_model"] = rebind(_real_sparse, w_sparse, "sparse")

# peewee model class methods (recorded; fixture or real query -> SQL -> Unmapped)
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
                record("peewee", name, {"args": short([str(a)[:80] for a in args])})
                if INJECT == "fx:" + name:
                    record("injected", name)
                    raise RuntimeError("probe-injected: " + name)
                if name in FIXTURES:
                    return FIXTURES[name](*args, **kwargs)
                return raw.__func__(klass, *args, **kwargs)
            return classmethod(w)
        setattr(model, meth, make_model())

# thread pool: keep the caller's anchor on work run in pool threads
from common import misc_utils  # noqa: E402

_pool = misc_utils.thread_pool_exec


async def rec_pool(func, *args, **kwargs):
    origin = anchor(1)
    label = getattr(func, "__qualname__", None) or getattr(getattr(func, "func", None), "__qualname__", repr(func))
    record("pool", label)

    def run(*a, **k):
        TLS.origin = origin
        try:
            return func(*a, **k)
        finally:
            TLS.origin = None
    return await _pool(run, *args, **kwargs)


REBOUND["thread_pool_exec"] = rebind(_pool, rec_pool, "pool")

# qdrant-client calls (anchor) — the HTTP request each one makes follows it in the event list
from qdrant_client import QdrantClient  # noqa: E402

for meth in ("collection_exists", "get_collection", "query_points", "query_batch_points", "scroll", "retrieve", "count",
             "create_payload_index", "update_collection", "create_collection", "upsert", "delete", "set_payload",
             "delete_payload", "delete_vectors", "get_collections", "facet", "search", "recreate_collection",
             "delete_collection", "overwrite_payload", "update_vectors"):
    real = getattr(QdrantClient, meth, None)
    if real is None:
        continue

    def make_client(real=real, meth=meth):
        @functools.wraps(real)
        def w(self, *args, **kwargs):
            record("qdrant-client", meth, {"collection": kwargs.get("collection_name", args[0] if args else None)})
            return real(self, *args, **kwargs)
        return w
    setattr(QdrantClient, meth, make_client())

# environment reads during the request
_env_get = os._Environ.__getitem__
ENV_READS = {}


def rec_env_getitem(self, key):
    if PHASE["name"] == "request":
        ENV_READS.setdefault(key, anchor(1))
    return _env_get(self, key)


os._Environ.__getitem__ = rec_env_getitem
_env_contains = os._Environ.__contains__


def rec_env_contains(self, key):
    if PHASE["name"] == "request":
        ENV_READS.setdefault(key, anchor(1))
    return _env_contains(self, key)


os._Environ.__contains__ = rec_env_contains

# langfuse client construction
try:
    import langfuse  # noqa: E402

    _lf_init = langfuse.Langfuse.__init__

    def rec_lf(self, *a, **k):
        record("langfuse", "Langfuse()", short(sorted(k)))
        return _lf_init(self, *a, **k)
    langfuse.Langfuse.__init__ = rec_lf
except Exception as error:
    IMPORT_FAILURES["langfuse"] = repr(error)

# Exceptions seen by vendored frames (sys.settrace 'exception' events, request phase only; the
# sys.monitoring EXCEPTION_HANDLED route killed the process). An exception's last vendored frame
# is where it stopped propagating: the handler (or the route body when it escaped).
HANDLED = {}
HANDLED_ORDER = []
stage('wrapping done')


def _local_trace(frame, event, arg):
    if event == "exception":
        exc = arg[1]
        if not isinstance(exc, (StopIteration, StopAsyncIteration, GeneratorExit)):
            site = "%s:%d (%s)" % (rel(frame.f_code.co_filename), frame.f_lineno, frame.f_code.co_name)
            entry = HANDLED.get(id(exc))
            if entry is None or entry["obj"] is not exc:
                entry = HANDLED[id(exc)] = {"exc": "%s: %s" % (type(exc).__name__, str(exc)[:160]), "sites": [], "obj": exc}
                HANDLED_ORDER.append(id(exc))
            if not entry["sites"] or entry["sites"][-1] != site:
                entry["sites"].append(site)
            entry["last"] = site
    return _local_trace


def _global_trace(frame, event, arg):
    if event == "call" and frame.f_code.co_filename.startswith(VENDOR):
        return _local_trace
    return None


def trace_on():
    threading.settrace(_global_trace)
    sys.settrace(_global_trace)


def trace_off():
    sys.settrace(None)
    threading.settrace(None)


# ================================================================ drive the route body
def summarize(result, allowed_kbs, allowed_docs):
    out = {"type": type(result).__name__}
    if not isinstance(result, dict):
        return out
    out["keys"] = sorted(result)
    out["code"] = int(result.get("code")) if result.get("code") is not None else None
    if "message" in result:
        out["message"] = str(result["message"])[:300]
    data = result.get("data")
    if isinstance(data, dict):
        out["data_keys"] = sorted(data)
        chunks = data.get("chunks") or []
        out["chunks"] = len(chunks)
        out["chunk_ids"] = [c.get("id") for c in chunks]
        keys = set()
        for c in chunks:
            keys |= set(c)
        out["chunk_keys"] = sorted(keys)
        out["total"] = data.get("total")
        aggs = data.get("doc_aggs")
        out["doc_aggs_type"] = type(aggs).__name__
        out["doc_aggs"] = aggs if isinstance(aggs, list) else aggs
        for k in ("total_relation", "total_scope", "aggregation_scope"):
            if k in data:
                out[k] = data[k]
        out["scope_violations"] = (
            [c.get("id") for c in chunks if c.get("dataset_id") not in allowed_kbs]
            + [c.get("id") for c in chunks if allowed_docs is not None and c.get("document_id") not in allowed_docs]
            + [a.get("doc_id") for a in (aggs if isinstance(aggs, list) else []) if allowed_docs is not None and a.get("doc_id") not in allowed_docs])
        out["chunks_with_document_metadata"] = sum(1 for c in chunks if "document_metadata" in c)
        out["chunks_with_highlight"] = sum(1 for c in chunks if "highlight" in c)
        out["chunks_with_group_display"] = sum(1 for c in chunks if "group_display_image_id" in c)
    return out


async def run_route():
    import inspect as _inspect
    if IMPORT.get("api.apps") != "ok":
        raise SystemExit("api.apps import failed: %s" % IMPORT.get("api.apps"))
    from api.apps.restful_apis import chunk_api
    wrapped = chunk_api.retrieval_test
    chain = []
    body = wrapped
    while hasattr(body, "__wrapped__"):
        chain.append(getattr(body, "__qualname__", "?") + "@" + rel(body.__code__.co_filename))
        body = body.__wrapped__
    chain.append(body.__qualname__ + "@" + rel(body.__code__.co_filename))

    request = copy.deepcopy(CFG["req"])

    async def fake_request_json():
        record("route", "get_request_json")
        return copy.deepcopy(request)
    chunk_api.get_request_json = fake_request_json
    PHASE["name"] = "request"
    stage("route start")
    if "--no-monitor" not in sys.argv:
        trace_on()
    t0 = time.monotonic()
    try:
        result = await body(tenant_id=TA)
        error = None
    except BaseException as exc:  # propagated out of the route body (not converted by server_error_response)
        result, error = None, "%s: %s" % (type(exc).__name__, exc)
        record("route-raised", type(exc).__name__, {"tb": traceback.format_exception(exc)[-4:]})
    finally:
        trace_off()
        PHASE["name"] = "after"
        stage("route end")
    return chain, result, error, round(time.monotonic() - t0, 2), _inspect.iscoroutinefunction(body)


def helper_pin():
    """F18: each response helper bare and under a Quart test request context."""
    import asyncio
    from quart import Quart
    from api.utils import api_utils
    from common.constants import RetCode

    class E401(Exception):
        code = 401

    calls = [("get_result(data)", lambda: api_utils.get_result(data={"total": 0, "chunks": [], "doc_aggs": []})),
             ("get_result(code=DATA_ERROR)", lambda: api_utils.get_result(message="m", code=RetCode.DATA_ERROR)),
             ("get_error_data_result", lambda: api_utils.get_error_data_result("m")),
             ("get_json_result", lambda: api_utils.get_json_result(code=RetCode.SUCCESS, message="ok", data={"x": 1})),
             ("server_error_response(ValueError)", lambda: api_utils.server_error_response(ValueError("boom"))),
             ("server_error_response(401)", lambda: api_utils.server_error_response(E401("Unauthorized"))),
             ("server_error_response(not_found)", lambda: api_utils.server_error_response(RuntimeError("x not_found y")))]
    out = {}
    for name, fn in calls:
        bare = fn()
        out[name] = {"bare_type": type(bare).__name__, "bare": bare if isinstance(bare, dict) else None}
    try:
        from api.apps import app as fork_app
        app_name = "api.apps.app (fork app)"
    except Exception:
        fork_app, app_name = Quart("probe"), "Quart('probe')"

    async def in_ctx():
        res = {}
        async with fork_app.test_request_context("/api/v1/retrieval", method="POST"):
            for name, fn in calls:
                try:
                    resp = fn()
                    body = await resp.get_data() if hasattr(resp, "get_data") else None
                    res[name] = {"type": type(resp).__name__, "status": getattr(resp, "status_code", None),
                                 "body": json.loads(body) if body else resp}
                except Exception as error:
                    res[name] = {"error": repr(error)}
        return res
    ctx = asyncio.run(in_ctx())
    for name in out:
        out[name]["in_request_context"] = ctx.get(name)
    out["_app"] = app_name
    return out


def sections():
    s = {k: [] for k in ("orm", "sql", "row_attrs", "redis", "qdrant", "storage", "model", "accounting", "socket", "env",
                         "unmapped", "injected", "logs", "handled")}
    req = [e for e in EVENTS if e["phase"] == "request"]
    for e in req:
        k, at = e["kind"], e["at"]
        d = e["detail"]
        if k == "orm":
            tag = "fixture" if e["name"] in FIXTURES else ("passthrough" if passthrough(e["name"]) else "UNMAPPED")
            s["orm"].append("`%s` [%s] args=%s — %s" % (e["name"], tag, json.dumps(d.get("args"))[:160], at))
        elif k in ("peewee", "peewee-connect", "orm-query"):
            s["sql"].append("`%s` %s — %s" % (e["name"], json.dumps(d)[:160] if d else "", at))
        elif k == "redis":
            s["redis"].append("`%s` %s — %s" % (e["name"], json.dumps(d), at))
        elif k == "qdrant-client":
            s["qdrant"].append("client `%s(%s)` — %s" % (e["name"], (d or {}).get("collection"), at))
        elif k == "qdrant-http":
            s["qdrant"].append("&nbsp;&nbsp;HTTP `%s` facts=`%s` body=`%s`" % (
                e["name"], json.dumps(d["facts"], sort_keys=True), json.dumps(d["body"])[:900]))
        elif k == "storage":
            s["storage"].append("`%s` %s — %s" % (e["name"], json.dumps(d)[:200], at))
        elif k == "model":
            s["model"].append("`%s` %s — %s" % (e["name"], json.dumps(d), at))
        elif k in ("langfuse", "usage"):
            s["accounting"].append("`%s.%s` %s — %s" % (k, e["name"], json.dumps(d), at))
        elif k == "socket":
            s["socket"].append("`%s` %s — %s" % (e["name"], json.dumps(d), at))
        elif k == "unmapped":
            s["unmapped"].append("`%s` %s — %s" % (e["name"], json.dumps(d)[:200] if d else "", at))
        elif k == "injected":
            s["injected"].append("`%s` — %s" % (e["name"], at))
        elif k == "row-write":
            s["row_attrs"].append("WRITE `%s` — %s" % (e["name"], at))
    for table, attrs in sorted(ROW_READS.items()):
        for attr, at in sorted(attrs.items()):
            s["row_attrs"].append("`%s.%s` — first read at %s" % (table, attr, at))
    for key, at in sorted(ENV_READS.items()):
        s["env"].append("`%s` — %s" % (key, at))
    for rec in LOGS:
        s["logs"].append("%s `%s` %s: %s%s" % (rec["level"], rec["logger"], rec["site"], rec["msg"].replace("\n", " ")[:220],
                                               (" [exc %s]" % rec["exc"]) if rec["exc"] else ""))
    for key in HANDLED_ORDER:
        h = HANDLED[key]
        s["handled"].append("%s — stopped in %s%s" % (h["exc"], h["last"],
                                                       (" (raised/propagated via %s)" % " → ".join(h["sites"][:-1][-4:])) if len(h["sites"]) > 1 else ""))
    return s


def scroll_record():
    """--paginate: every scroll request with its caller, and the requests grouped into chains (a request
    without `offset` starts a chain; one with `offset` continues the chain on the same collection whose
    last answer returned that `next_page_offset`). Per chain: is every continuation the first request
    plus `offset` only, and does every `offset` equal the previous answer's `next_page_offset`?"""
    callers, last_client = [], None
    for e in EVENTS:
        if e["kind"] == "qdrant-client":
            last_client = "%s(%s) @ %s" % (e["name"], (e["detail"] or {}).get("collection"), e["at"])
        elif e["kind"] == "qdrant-http" and e["name"].endswith("/points/scroll"):
            callers.append(last_client)
    scrolls = []
    for i, s in enumerate(SCROLLS):
        body = s["body"] if isinstance(s["body"], dict) else {}
        flt = json.dumps(body.get("filter"), sort_keys=True)
        scrolls.append({"seq": i, "collection": _names(s["collection"] or ""), "caller": callers[i] if i < len(callers) else None,
                        "offset": body.get("offset"), "limit": body.get("limit"), "refused": bool(s.get("refused")),
                        "matched": s.get("matched"), "returned": s.get("returned"), "next_page_offset": s.get("next_page_offset"),
                        "filter_sha256": hashlib.sha256(flt.encode()).hexdigest()[:16],
                        "filter_value_counts": {(c.get("key") or ("has_id" if "has_id" in c else "?")):
                                                len(c.get("has_id") or (c.get("match") or {}).get("any") or [])
                                                for c in (body.get("filter") or {}).get("must") or []
                                                if isinstance(c, dict) and ("has_id" in c or (c.get("match") or {}).get("any"))},
                        "body": json.loads(_names(json.dumps(body)))})
    chains = []
    for s in scrolls:
        if s["offset"] is None:
            chains.append({"collection": s["collection"], "requests": [s["seq"]], "pages_answered": 0 if s["refused"] else 1,
                           "continuation_rule_holds": True, "last_next": None if s["refused"] else s["next_page_offset"]})
            continue
        owner = next((c for c in reversed(chains) if c["collection"] == s["collection"] and c["last_next"] == s["offset"]), None)
        if owner is None:
            chains.append({"collection": s["collection"], "requests": [s["seq"]], "orphan_offset": s["offset"],
                           "continuation_rule_holds": False, "last_next": None, "pages_answered": 0})
            continue
        first = dict(scrolls[owner["requests"][0]]["body"])
        this = dict(s["body"])
        this.pop("offset", None)
        owner["requests"].append(s["seq"])
        owner["continuation_rule_holds"] = owner["continuation_rule_holds"] and this == first
        if s["refused"]:
            owner["refused_at_request"] = s["seq"]
            owner["last_next"] = None
        else:
            owner["pages_answered"] += 1
            owner["last_next"] = s["next_page_offset"]
    for c in chains:
        c["complete"] = c.pop("last_next") is None and "refused_at_request" not in c and "orphan_offset" not in c
    return scrolls, chains


def main():
    out = {"branch": BRANCH, "doc": CFG["doc"], "inject": INJECT, "request": CFG["req"], "import": IMPORT,
           "settings": SETTINGS_SEEN, "wrapped_service_methods": len(WRAPPED),
           "service_import_failures": IMPORT_FAILURES, "rebound": {k: len(v) for k, v in REBOUND.items()},
           "joint_rebound": {k: v for k, v in JOINT_REBOUND.items() if any("chunk_api" in s or "search" in s for s in v)}}
    try:
        from rag.utils import vision_rag
        out["toolkit"] = {"is_toolkit_available": vision_rag.is_toolkit_available()}
        import visual_rag
        out["toolkit"]["visual_rag_version"] = getattr(visual_rag, "__version__", "?")
    except Exception as exc:
        out.setdefault("toolkit", {})["error"] = repr(exc)
    if BRANCH == "H":
        out["helpers"] = helper_pin()
    else:
        import asyncio
        chain, result, error, seconds, is_coro = asyncio.run(run_route())
        out["unwrap_chain"] = chain
        out["route_seconds"] = seconds
        out["error"] = error
        req = CFG["req"] or {}
        kbs = set(req.get("dataset_ids") or [])
        if BRANCH == "R7":
            kbs = {KB1}
        docs = set(req.get("document_ids")) if req.get("document_ids") else None
        out["response_summary"] = summarize(result, kbs, docs)
        try:
            out["response"] = json.loads(json.dumps(result, default=lambda o: "<%s>" % type(o).__name__))
        except Exception as exc:
            out["response"] = "unserializable: %r" % exc
    stage("summarized")
    if PAGINATE:
        out["scrolls"], out["scroll_chains"] = scroll_record()
    out["sections"] = sections()
    out["events_all_phases"] = {ph: sum(1 for e in EVENTS if e["phase"] == ph) for ph in ("setup", "import", "post-import", "request", "after")}
    out["import_phase_events"] = [{"kind": e["kind"], "name": e["name"], "detail": e["detail"], "at": e["at"]}
                                  for e in EVENTS if e["phase"] == "import" and e["kind"] not in ("qdrant-http",)][:60]
    out["import_phase_qdrant_http"] = [e["name"] + " " + json.dumps(e["detail"]["facts"]) for e in EVENTS
                                       if e["phase"] == "import" and e["kind"] == "qdrant-http"][:20]
    out["processes"] = cb.executed()
    sys.stdout.flush()
    print(SENTINEL)
    print(json.dumps(out, default=lambda o: "<%s>" % type(o).__name__))
    sys.stdout.flush()


main()
os._exit(0)
