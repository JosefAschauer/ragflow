"""Gate Q1-e3 data gates (q1e3_plan.md "Data gates", q1e3_plan_v2.md majors 6, 8, 9, v2.1 N5/N9, v2.2 R2/R8): the
universe, the SPLADE and token-sparse files, and the re-snapshot before and after each phase. Host process, standard
library only, Python 3.10. Production is read only: SELECTs through q1e_prod_ro.sh, Qdrant reads on 127.0.0.1:6333,
`docker exec ragflow_test` reads under `timeout`. The lab is read through the lab MySQL client and a helper container
in the api's network namespace (qdrant-go:6333 directly, never through the window's proxy).

Universe (step 0 item 2; q1e3_plan_v2_3.md ruling 1): per dataset and side, the points whose doc_id is absent, empty
or not among the manifest's ids. `literal` counts them all, split for the text collection into `literal_graph`
(non-empty visual_graph_kwd) and `literal_plain`; `reachable` counts those the chunk-retrieval filters can return (the
available_int clause: every /points/query body the fork emits carries must_not available_int < 1). The has_id clause
P3 adds (R8) is the union of both sides' reachable ids per collection. S24 (the visual-graph relation scrolls,
search.py:663-674) carries no available_int clause and reads graph rows: it is covered by the graph-row gate.

Graph-row gate (v2.3): per side, for every dataset whose graph rows an S24 of the matrix can reach (TCM, plus any
dataset G0 finds selectable by a three-dataset case), the relation rows (knowledge_graph_kwd relation, visual_graph_kwd
vg1, important_kwd visually_similar, kb_id) must be equal in count and in a digest over (id, from_entity_kwd,
to_entity_kwd, important_kwd, weight_int, source_id); the lab's visual_graph_sources digest must equal the manifest's.
G0 records the config each side selects for the three-dataset cases (search.py:435-443 takes the first vision-enabled
row of KnowledgebaseService.get_by_ids: production's order is read by a read-only SELECT of that statement, the lab's
adapter answers in primary-key order, canonical_query.py kb_get_by_ids).

Re-snapshot (R2, amended by v2.3): production against the manifest's snapshot_after for the fields it holds (per
document run, progress, chunk_num, update_time; the dataset column digests; the active-task count; the dataset tasks;
the visual-graph source digests). Every `before` is compared against the data-gates snapshot, always, and against the
run's latest clean `after` (informational: a clean `after` equals its `before`, which equals the data-gates snapshot on
every compared field, so the second reference adds no field the first does not check), and every `after` against
its `before`, on both sides: per document
fields, per dataset counters, the universe counts (literal, split, reachable), the graph-row gate values and the lab's
active ingestion tasks. The data-gates command also checks once that the lab's datasets and documents equal the
manifest selection (ownership included), that its chunk_num/progress equal snapshot_after, and that its dataset
counters equal the import's recomputation (importer.go:628-640).
"""
import hashlib
import json
import os
import subprocess
import time
import urllib.request

import q1e_driver as drv
import q1e_prodbug as pb

LAB_MYSQL = "ragflow-go-stack-mysql-go-1"
SPLADE = "models--naver--splade-v3-distilbert"
PROD_HF_HUB = "/root/.cache/huggingface/hub"
LAB_HF_HUB = os.path.join(drv.RUNTIME, "hf-cache", "hub")
LAB_RAG_RES = os.path.join(drv.RUNTIME, "rag-res")
# production's project base (PYTHONPATH=/ragflow-src:/ragflow; common/file_utils.py derives it from its own path)
PROD_RAG_RES = "/ragflow-src/rag/res"
# rag/res files no vendored code reads (the deepdoc model card): recorded, never a stop
NOT_READ_BY_CODE = frozenset(("deepdoc/README.md",))
DATASET_VOLATILE = ("doc_num", "chunk_num", "token_num", "update_time", "update_date")   # export.go datasetVolatileColumns
IN_FLIGHT_MS = 3600 * 1000                       # export.go inFlightWindow (one hour)
LAB_ACTIVE = ("CREATED", "SCHEDULED", "RUNNING", "STOPPING")
UNREACHABLE = {"key": "available_int", "range": {"lt": 1.0}}
VISUAL_GRAPH_ROW = {"is_empty": {"key": "visual_graph_kwd"}}
GRAPH_FIELDS = ("from_entity_kwd", "to_entity_kwd", "important_kwd", "weight_int", "source_id")

LAB_QDRANT = r'''
import json, sys, urllib.error, urllib.request
base = sys.argv[1]
def call(method, path, body, timeout):
    r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                               method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read())
for line in sys.stdin:
    d = json.loads(line)
    try:
        if d.get("scroll_all"):
            ids, off = [], None
            while True:
                b = dict(d["body"])
                if off is not None:
                    b["offset"] = off
                st, doc = call("POST", d["path"], b, 600)
                ids += [p["id"] for p in doc["result"]["points"]]
                off = doc["result"].get("next_page_offset")
                if off is None:
                    break
            out = {"status": st, "result": {"ids": ids}}
        elif d.get("scroll_payload"):
            pts, off = [], None
            while True:
                b = dict(d["body"])
                if off is not None:
                    b["offset"] = off
                st, doc = call("POST", d["path"], b, 600)
                pts += [[p["id"], p.get("payload") or {}] for p in doc["result"]["points"]]
                off = doc["result"].get("next_page_offset")
                if off is None:
                    break
            out = {"status": st, "result": {"points": pts}}
        else:
            st, doc = call(d["method"], d["path"], d.get("body"), 600)
            out = {"status": st, "result": doc.get("result")}
    except urllib.error.HTTPError as e:
        out = {"status": e.code, "result": None}
    except Exception as e:
        out = {"status": None, "result": None, "error": "%s: %s" % (type(e).__name__, e)}
    print(json.dumps(out), flush=True)
'''


class GateFailure(Exception):
    pass


# ------------------------------------------------------------------------------------------------ access
def manifest(path=drv.MANIFEST):
    with open(path, "rb") as stream:
        raw = stream.read()
    return hashlib.sha256(raw).hexdigest(), json.loads(raw)


def prod_qdrant(method, path, body=None, timeout=900):
    req = urllib.request.Request(drv.PROD_QDRANT + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read()).get("result")


def prod_scroll_payload(path, body):
    """Every point of a production scroll as (id, payload)."""
    out, off = [], None
    while True:
        b = dict(body)
        if off is not None:
            b["offset"] = off
        result = prod_qdrant("POST", path, b)
        out += [(p["id"], p.get("payload") or {}) for p in result["points"]]
        off = result.get("next_page_offset")
        if off is None:
            return out


def prod_scroll(path, body, field=None):
    """Every point of a production scroll: ids, or (id, payload[field]) pairs."""
    out, off = [], None
    while True:
        b = dict(body)
        if off is not None:
            b["offset"] = off
        result = prod_qdrant("POST", path, b)
        out += [(p["id"], (p.get("payload") or {}).get(field)) if field else p["id"] for p in result["points"]]
        off = result.get("next_page_offset")
        if off is None:
            return out


def lab_qdrant(requests_, timeout=1800):
    cmd = ["timeout", str(timeout), "docker", "run", "--rm", "-i", "--pull", "never", "--network",
           "container:" + drv.API_CONTAINER, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", drv.APP_IMAGE, "-B", "-I", "-c",
           LAB_QDRANT, "http://qdrant-go:6333"]
    r = subprocess.run(cmd, input="".join(json.dumps(x) + "\n" for x in requests_).encode(), capture_output=True,
                       timeout=timeout + 60)
    if r.returncode != 0:
        raise GateFailure("lab qdrant helper failed rc=%d %s" % (r.returncode, r.stderr[-300:]))
    answers = [json.loads(l) for l in r.stdout.decode().splitlines() if l.strip()]
    if len(answers) != len(requests_) or any(a.get("status") != 200 for a in answers):
        raise GateFailure("lab qdrant answered %s" % [(a.get("status"), a.get("error")) for a in answers])
    return [a["result"] for a in answers]


def lab_sql(sql, timeout=120):
    r = subprocess.run(["timeout", str(timeout), "docker", "exec", "-i", LAB_MYSQL, "sh", "-c",
                        'MYSQL_PWD="$(cat /run/secrets/mysql-password)" exec mysql -ugolab ragflow_go --batch '
                        '--default-character-set=utf8mb4'], input=sql.encode(), capture_output=True,
                       timeout=timeout + 20)
    if r.returncode != 0:
        raise GateFailure("lab sql failed: %s" % r.stderr.decode("utf-8", "replace")[-300:])
    return drv.parse_tsv(r.stdout.decode("utf-8"))


def ro_exec(argv, timeout=60, stdin=None):
    r = subprocess.run(["timeout", str(timeout), "docker", "exec"] + (["-i"] if stdin is not None else [])
                       + ["ragflow_test"] + argv, input=stdin, capture_output=True, timeout=timeout + 15)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def quoted(ids):
    return ", ".join("'%s'" % i for i in ids)


# ------------------------------------------------------------------------------------------------ universe
def universe_filter(kb, doc_ids, vision, reachable, split=None):
    """The out-of-universe filter of one dataset: doc_id absent, empty or foreign (must_not match-any: a point without
    a doc_id never matches the match-any, so must_not keeps it); `reachable` adds must_not available_int < 1 (the
    chunk-retrieval filters' clause); `split` "graph" keeps the rows with a visual_graph_kwd, "plain" the others. The
    text collection is tenant-wide, so its filter also selects the dataset by kb_id (vision collections are per
    dataset)."""
    must_not = [{"key": "doc_id", "match": {"any": list(doc_ids)}}] + ([UNREACHABLE] if reachable else [])
    out = {"must_not": must_not}
    if not vision:
        out["must"] = [{"key": "kb_id", "match": {"value": kb}}]
    if split == "graph":
        out["must_not"] = must_not + [VISUAL_GRAPH_ROW]
    elif split == "plain":
        out.setdefault("must", []).append(VISUAL_GRAPH_ROW)
    return out


UNIVERSE_COUNTS = (("literal", False, None), ("literal_graph", False, "graph"), ("literal_plain", False, "plain"),
                   ("reachable", True, None))


def universe_plan(m):
    """[(dataset, leg, collection, kb, doc ids)] for the three datasets, text and vision."""
    plan = []
    for d in m["selection"]["datasets"]:
        plan.append((d["name"], "text", drv.TEXT_COLLECTION, d["id"], sorted(d["doc_ids"])))
        plan.append((d["name"], "vision", "%s_%s_vision" % (drv.TEXT_COLLECTION, d["id"]), d["id"],
                     sorted(d["doc_ids"])))
    return plan


def universe_counts(m, prod_count=None, lab_counts=None):
    """{dataset/leg: {collection, prod: {literal, literal_graph, literal_plain, reachable}, lab: {...}}} by exact
    counts (the split only for the text collection)."""
    prod_count = prod_count or (lambda c, f: prod_qdrant("POST", "/collections/%s/points/count" % c,
                                                          {"exact": True, "filter": f})["count"])
    plan = [(ds, leg, c, kb, ids, name, reach, split) for (ds, leg, c, kb, ids) in universe_plan(m)
            for (name, reach, split) in UNIVERSE_COUNTS if leg == "text" or split is None]
    requests_ = [{"method": "POST", "path": "/collections/%s/points/count" % c,
                  "body": {"exact": True, "filter": universe_filter(kb, ids, leg == "vision", reach, split)}}
                 for (_, leg, c, kb, ids, _, reach, split) in plan]
    lab = (lab_counts or (lambda reqs: [r["count"] for r in lab_qdrant(reqs)]))(requests_)
    out = {}
    for (ds, leg, c, kb, ids, name, reach, split), lab_n in zip(plan, lab):
        row = out.setdefault("%s/%s" % (ds, leg), {"collection": c, "prod": {}, "lab": {}})
        row["prod"][name] = prod_count(c, universe_filter(kb, ids, leg == "vision", reach, split))
        row["lab"][name] = lab_n
    return out


def universe_ids(m, counts, prod_ids=None, lab_ids=None):
    """has_id: per collection, the union of both sides' reachable out-of-universe point ids (scrolled only where a
    side counted any)."""
    prod_ids = prod_ids or (lambda c, f: prod_scroll("/collections/%s/points/scroll" % c,
                                                      {"limit": 1000, "with_payload": False, "with_vector": False,
                                                       "filter": f}))
    lab_ids = lab_ids or (lambda c, f: lab_qdrant([{"scroll_all": True, "path": "/collections/%s/points/scroll" % c,
                                                    "body": {"limit": 1000, "with_payload": False,
                                                             "with_vector": False, "filter": f}}])[0]["ids"])
    has_id = {}
    for (ds, leg, c, kb, ids) in universe_plan(m):
        row = counts["%s/%s" % (ds, leg)]
        f = universe_filter(kb, ids, leg == "vision", True)
        found = set()
        if row["prod"]["reachable"]:
            found |= {str(i) for i in prod_ids(c, f)}
        if row["lab"]["reachable"]:
            found |= {str(i) for i in lab_ids(c, f)}
        if found:
            has_id.setdefault(c, set()).update(found)
    return {c: sorted(v) for c, v in has_id.items()}


# ------------------------------------------------------------------------------------------------ F-Q-21 gates
def fq21_filter(kb):
    """The rows the lab's text similarity legs exclude (the unembedded-text clause), in one dataset."""
    return {"must": [{"key": "kb_id", "match": {"value": kb}}, pb.FQ21_CLAUSE]}


def fq21_counts(m, prod_count=None, lab_counts=None):
    """Per phase snapshot (plan v3 §3.3): {dataset: {"prod": n, "lab": n}} rows the clause matches in the text
    collection, by exact counts."""
    prod_count = prod_count or (lambda f: prod_qdrant("POST", "/collections/%s/points/count" % drv.TEXT_COLLECTION,
                                                       {"exact": True, "filter": f})["count"])
    plan = [(d["name"], d["id"]) for d in m["selection"]["datasets"]]
    reqs = [{"method": "POST", "path": "/collections/%s/points/count" % drv.TEXT_COLLECTION,
             "body": {"exact": True, "filter": fq21_filter(kb)}} for _, kb in plan]
    lab = (lab_counts or (lambda r: [x["count"] for x in lab_qdrant(r)]))(reqs)
    return {name: {"prod": prod_count(fq21_filter(kb)), "lab": n} for (name, kb), n in zip(plan, lab)}


_STRING_UTILS = None


def _string_utils():
    """The vendored common/string_utils.py, executed from source (standard library only; no bytecode is written into
    the vendor tree)."""
    global _STRING_UTILS
    if _STRING_UTILS is None:
        namespace = {}
        with open(os.path.join(drv.SIDECAR_DIR, "vendor", "common", "string_utils.py"), encoding="utf-8") as stream:
            exec(compile(stream.read(), "string_utils.py", "exec"), namespace)
        _STRING_UTILS = namespace
    return _STRING_UTILS


def strip_markup(text):
    return _string_utils()["strip_markup"](text)


def embeds_as_none(payload):
    """The vendored chunk_embedding_text (common/string_utils.py:134-145) itself, on the row's questions, content and
    label (fix round 1, R5): the row embeds as the literal "None"."""
    questions = payload.get("question_kwd")
    questions = questions if isinstance(questions, list) else ([questions] if questions else [])
    return _string_utils()["chunk_embedding_text"](questions, payload.get("content_with_weight") or "",
                                                     payload.get("artifact_label")) == "None"


def fq21_classify(points):
    """{"none_unmatched": ids embedded as "None" the clause misses (markup-only, whitespace-only, blank questions),
    "whitespace": n, "empty_with_text_inputs": n} over (id, payload) pairs."""
    unmatched, whitespace, inputs = [], 0, 0
    for pid, payload in points:
        payload = payload or {}
        content = payload.get("content_with_weight")
        if isinstance(content, str) and content and not content.strip():
            whitespace += 1
        if content == "" and (payload.get("question_kwd") or payload.get("artifact_label")):
            inputs += 1
        if embeds_as_none(payload) and not pb.is_unembedded_payload(payload):
            unmatched.append(str(pid))
    return {"none_unmatched": sorted(unmatched), "whitespace": whitespace, "empty_with_text_inputs": inputs}


def fq21_scan(m, prod_points=None, lab_points=None):
    """Once per run (plan v3 §3.3): per dataset and side, fq21_classify over the text collection's rows of that
    dataset (a kb-scoped payload scroll)."""
    fields = ["content_with_weight", "question_kwd", "artifact_label"]
    body = lambda kb: {"limit": 1024, "with_payload": fields, "with_vector": False,  # noqa: E731
                       "filter": {"must": [{"key": "kb_id", "match": {"value": kb}}]}}
    path = "/collections/%s/points/scroll" % drv.TEXT_COLLECTION
    prod_points = prod_points or (lambda kb: prod_scroll_payload(path, body(kb)))
    lab_points = lab_points or (lambda kb: [(p[0], p[1]) for p in lab_qdrant([{"scroll_payload": True, "path": path,
                                                                               "body": body(kb)}])[0]["points"]])
    return {d["name"]: {"prod": fq21_classify(prod_points(d["id"])), "lab": fq21_classify(lab_points(d["id"]))}
            for d in m["selection"]["datasets"]}


FQ21_BASELINE = os.path.join(drv.SIDECAR_DIR, "testdata", "fq21_none_unmatched_baseline.json")


def fq21_baseline(path=None):
    """{dataset: [point ids]}: the recorded rows embedded as "None" that the clause cannot exclude (fix round 1, R2)."""
    with open(path or FQ21_BASELINE, encoding="utf-8") as stream:
        return json.load(stream)["datasets"]


def fq21_problems(counts, scan=None, baseline=None):
    """Both sides equal, and (plan §3.3) no row embedded as "None" outside the recorded baseline on either side, even
    when both sides agree: a new id stops the run for review."""
    problems = ["F-Q-21 %s: production %s != lab %s rows the clause matches" % (ds, v["prod"], v["lab"])
                for ds, v in sorted((counts or {}).items()) if v["prod"] != v["lab"]]
    problems += ["F-Q-21 %s: production %s != lab %s (rows embedded as None the clause misses)" % (ds, v["prod"],
                                                                                                 v["lab"])
                 for ds, v in sorted((scan or {}).items()) if v["prod"] != v["lab"]]
    if scan:
        known = baseline if baseline is not None else fq21_baseline()
        for ds, v in sorted(scan.items()):
            for side in ("prod", "lab"):
                new = sorted(set((v.get(side) or {}).get("none_unmatched") or []) - set(known.get(ds) or []))
                if new:
                    problems.append("F-Q-21 %s %s: rows embedded as None the clause misses, outside the recorded "
                                    "baseline, for review: %s" % (ds, side, new))
    return problems


# ------------------------------------------------------------------------------------------------ graph-row gate, G0
def graph_filter(kb):
    """The relation rows S24 reads (search.py:663-674 without the entity names): knowledge_graph_kwd relation,
    visual_graph_kwd vg1, important_kwd visually_similar, kb_id."""
    return {"must": [{"key": "kb_id", "match": {"value": kb}},
                     {"key": "knowledge_graph_kwd", "match": {"any": ["relation"]}},
                     {"key": "visual_graph_kwd", "match": {"any": ["vg1"]}},
                     {"key": "important_kwd", "match": {"any": ["visually_similar"]}}]}


def graph_digest(points):
    """sha256 over the rows sorted by id, each the canonical JSON [id, from_entity_kwd, to_entity_kwd, important_kwd,
    weight_int, source_id]; (count, digest)."""
    rows = sorted((str(pid), json.dumps([str(pid)] + [(payload or {}).get(f) for f in GRAPH_FIELDS],
                                        sort_keys=True, ensure_ascii=False, separators=(",", ":")))
                  for pid, payload in points)
    ids = [r[0] for r in rows]
    if len(set(ids)) != len(ids):
        raise GateFailure("a graph row appears twice")
    h = hashlib.sha256()
    for _, line in rows:
        h.update(line.encode("utf-8") + b"\n")
    return len(rows), h.hexdigest()


def prod_graph(kb):
    pts = prod_scroll_payload("/collections/%s/points/scroll" % drv.TEXT_COLLECTION,
                              {"limit": 1024, "with_payload": list(GRAPH_FIELDS), "with_vector": False,
                               "filter": graph_filter(kb)})
    return graph_digest(pts)


def lab_graph(kb):
    pts = lab_qdrant([{"scroll_payload": True, "path": "/collections/%s/points/scroll" % drv.TEXT_COLLECTION,
                       "body": {"limit": 1024, "with_payload": list(GRAPH_FIELDS), "with_vector": False,
                                "filter": graph_filter(kb)}}])[0]["points"]
    return graph_digest(pts)


def graph_values(kbs, prod=None, lab=None):
    """{kb: {prod: [count, digest], lab: [count, digest]}} for the gated datasets."""
    prod, lab = prod or prod_graph, lab or lab_graph
    return {kb: {"prod": list(prod(kb)), "lab": list(lab(kb))} for kb in kbs}


def graph_problems(values):
    return ["graph rows of %s differ: production %s, lab %s" % (kb, v["prod"], v["lab"])
            for kb, v in sorted(values.items()) if v["prod"] != v["lab"]]


def lab_visual_graph_sources(m, scroll=None):
    """The lab side's visual_graph_sources digests (the manifest anchor), by the same port as production's."""
    scroll = scroll or (lambda kb, ids: [(pid, pl.get("source_id")) for pid, pl in lab_qdrant([
        {"scroll_payload": True, "path": "/collections/%s/points/scroll" % drv.TEXT_COLLECTION,
         "body": {"limit": 1024, "with_payload": ["source_id"], "with_vector": False,
                  "filter": visual_graph_filter(kb, ids)}}])[0]["points"]])
    return {"visual_graph/%s" % d["id"]: source_digest(scroll(d["id"], d["doc_ids"]))
            for d in m["selection"]["datasets"] if d.get("visual_graph")}


G0_KEYS = ("enable_vision_rag", "visual_graph_enabled", "visual_graph_neighbor_k")


def first_vision_config(order, configs):
    """search.py:435-443: the first vision-enabled row's dataset in the given order, and whether its config runs the
    visual-graph expansion (S24)."""
    for kb in order:
        cfg = configs.get(kb) or {}
        if cfg.get("enable_vision_rag"):
            return {"dataset": kb, "visual_graph": bool(cfg.get("visual_graph_enabled"))
                    and int(cfg.get("visual_graph_neighbor_k") or 0) > 0}
    return {"dataset": None, "visual_graph": False}


def g0(kbs, select=None, sql=None):
    """G0: the config each side selects for a case over `kbs`. Production: the order of a read-only SELECT of the
    fork's statement (common_service.py:322-333, `SELECT * ... WHERE id IN`, no ORDER BY) and its plan (DESCRIBE).
    Lab: the worker's adapter answers in primary-key order (canonical_query.py kb_get_by_ids), over the Go route's
    rows (route/store.go knowledgebases, ORDER BY k.id). Returns the record; `visual_graph_datasets` lists every
    dataset whose graph rows such a case can reach on either side."""
    select, sql = select or drv.prod_select, sql or lab_sql
    ids = ", ".join("'%s'" % k for k in kbs)
    prod_order = [r["id"] for r in select("SELECT * FROM knowledgebase WHERE id IN (%s)" % ids)]
    plan = select("DESCRIBE SELECT * FROM knowledgebase WHERE id IN (%s)" % ids)
    keys = ", ".join("JSON_EXTRACT(parser_config, '$.%s') AS `%s`" % (k, k) for k in G0_KEYS)

    def parsed(rows):
        return {r["id"]: {k: json.loads(r[k]) if r[k] not in ("NULL", "") else None for k in G0_KEYS} for r in rows}
    prod_cfg = parsed(select("SELECT id, %s FROM knowledgebase WHERE id IN (%s)" % (keys, ids)))
    lab_cfg = parsed(sql("SELECT kb_id AS id, %s FROM fork_dataset_profile WHERE kb_id IN (%s);" % (keys, ids)))
    lab_order = sorted(kbs)
    sides = {"prod": dict(first_vision_config(prod_order, prod_cfg), order=prod_order,
                          plan=[{k: r.get(k) for k in ("type", "key", "Extra")} for r in plan]),
             "lab": dict(first_vision_config(lab_order, lab_cfg), order=lab_order,
                         basis="canonical_query.py kb_get_by_ids sorts by id; route/store.go ORDER BY k.id")}
    selectable = any(side["visual_graph"] for side in sides.values())
    reach = sorted(kbs) if selectable else []        # S24 then runs over every kb_id of the case
    return {"kbs": list(kbs), "sides": sides, "configs": {"prod": prod_cfg, "lab": lab_cfg},
            "tcm_config_selectable": selectable,
            "visual_graph_datasets": reach}


# ------------------------------------------------------------------------------------------------ SPLADE, rag/res
def hash_tree(root):
    out = {}
    for base, _, files in os.walk(root):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as stream:
                out[os.path.relpath(p, root)] = hashlib.sha256(stream.read()).hexdigest()
    return out


def prod_hashes(root, names, exec_=ro_exec):
    """sha256 of each listed file under a production directory (MISSING when absent); one newline-terminated name per
    line on stdin (`read` drops an unterminated last line)."""
    listing = "".join(n + "\n" for n in sorted(names)).encode()
    rc, out = exec_(["sh", "-c", "cd %s && while IFS= read -r f; do if [ -e \"$f\" ]; then sha256sum -- \"$f\"; "
                                 "else echo \"MISSING  $f\"; fi; done" % root], 600, listing)
    if rc != 0:
        raise GateFailure("production hash read failed in %s (rc %d)" % (root, rc))
    got = {}
    for line in out.splitlines():
        digest, _, path = line.partition("  ")
        got[path] = digest
    return got


def model_files(exec_=ro_exec, lab_hub=LAB_HF_HUB, lab_res=LAB_RAG_RES):
    """The SPLADE snapshot refs/main resolves to in each cache, per file; the lab rag-res files against production's
    effective rag/res. Equal, or a GateFailure-worthy difference (the caller stops the run)."""
    with open(os.path.join(lab_hub, SPLADE, "refs", "main"), encoding="utf-8") as stream:
        lab_commit = stream.read().strip()
    lab_snap = hash_tree(os.path.join(lab_hub, SPLADE, "snapshots", lab_commit))
    rc, prod_commit = exec_(["cat", "%s/%s/refs/main" % (PROD_HF_HUB, SPLADE)], 30, None)
    prod_commit = prod_commit.strip()
    prod_snap = prod_hashes("%s/%s/snapshots/%s" % (PROD_HF_HUB, SPLADE, prod_commit), lab_snap, exec_) \
        if rc == 0 and prod_commit else {}
    res = hash_tree(lab_res)
    prod_res = prod_hashes(PROD_RAG_RES, res, exec_)
    res_diff = sorted(f for f in res if prod_res.get(f) != res[f])
    splade_equal = bool(lab_snap) and lab_commit == prod_commit and all(prod_snap.get(f) == h
                                                                      for f, h in lab_snap.items())
    read_diff = [f for f in res_diff if f not in NOT_READ_BY_CODE]
    return {"splade": {"lab_commit": lab_commit, "prod_commit": prod_commit, "files": lab_snap,
                       "differ": sorted(f for f in lab_snap if prod_snap.get(f) != lab_snap[f]),
                       "equal": splade_equal},
            "rag_res": {"prod_root": PROD_RAG_RES, "files": res, "differ_or_missing": res_diff,
                        "not_read_by_code": sorted(NOT_READ_BY_CODE), "equal_read_by_code": bool(res) and not read_diff},
            "equal": splade_equal and bool(res) and not read_diff}


# ------------------------------------------------------------------------------------------------ re-snapshot
def source_digest(points):
    """labdata Digester over (id, {"source_id": ...}) points (points.go encode, canonicalJSON, Digester.Sum)."""
    def canon(v):
        if isinstance(v, dict):
            return "{" + ",".join(json.dumps(k) + ":" + canon(v[k]) for k in sorted(v)) + "}"
        if isinstance(v, list):
            return "[" + ",".join(canon(x) for x in v) + "]"
        if v is None:
            return "null"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace(
                "&", "\\u0026")
        return json.dumps(v)

    def field(b):
        return len(b).to_bytes(8, "little") + b
    per = {}
    for pid, source in points:
        pid = str(pid)
        if pid in per:
            raise GateFailure("point %s digested twice" % pid)
        per[pid] = hashlib.sha256(field(pid.encode()) + field(canon({"source_id": source}).encode())).digest()
    h = hashlib.sha256()
    for pid in sorted(per, key=lambda s: s.encode()):
        h.update(len(pid.encode()).to_bytes(8, "little") + pid.encode() + per[pid])
    return h.hexdigest()


def visual_graph_filter(kb, doc_ids):
    """labdata VisualGraphFilter (selection.go)."""
    return {"must": [{"key": "kb_id", "match": {"value": kb}}, {"key": "source_id", "match": {"any": list(doc_ids)}}],
            "must_not": [{"is_empty": {"key": "visual_graph_kwd"}}]}


def prod_snapshot(m, select=None, scroll=None, counts=None, now_ms=None, graph=None):
    """Production's snapshot: the manifest fields, token_num and the dataset counters."""
    select = select or drv.prod_select
    scroll = scroll or (lambda kb, ids: prod_scroll("/collections/%s/points/scroll" % drv.TEXT_COLLECTION,
                                                    {"limit": 1024, "with_payload": ["source_id"],
                                                     "with_vector": False, "filter": visual_graph_filter(kb, ids)},
                                                    "source_id"))
    sel = m["selection"]
    ids = sorted(i for d in sel["datasets"] for i in d["doc_ids"])
    kbs = [d["id"] for d in sel["datasets"]]
    docs = {r["id"]: r for r in select("SELECT id, run, progress, chunk_num, update_time, token_num FROM document "
                                       "WHERE id IN (%s)" % quoted(ids))}
    cols = [r["COLUMN_NAME"] for r in select("SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA "
                                             "= 'rag_flow' AND TABLE_NAME = 'knowledgebase' ORDER BY "
                                             "ORDINAL_POSITION")]
    digest = ", ".join("IF(`%s` IS NULL, 'NULL', SHA2(CAST(`%s` AS CHAR), 256)) AS `%s`" % (c, c, c)
                       for c in cols if c not in DATASET_VOLATILE)
    task_cols = [c for c in cols if c.endswith("_task_id")]
    datasets, counters, task_ids = {}, {}, set()
    for kb in kbs:
        row = select("SELECT %s FROM knowledgebase WHERE id = '%s'" % (digest, kb))[0]
        datasets[kb] = row
        raw = select("SELECT doc_num, chunk_num, token_num%s FROM knowledgebase WHERE id = '%s'"
                     % ("".join(", `%s`" % c for c in task_cols), kb))[0]
        counters[kb] = {k: raw[k] for k in ("doc_num", "chunk_num", "token_num")}
        task_ids |= {raw[c] for c in task_cols if raw.get(c) not in (None, "", "NULL")}
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    active = int(select("SELECT COUNT(*) AS n FROM task WHERE doc_id IN (%s) AND progress >= 0 AND progress < 1 "
                        "AND update_time > %d" % (quoted(ids), now_ms - IN_FLIGHT_MS))[0]["n"])
    tasks = {t: {"absent": True} for t in task_ids}
    for r in (select("SELECT id, progress, update_time FROM task WHERE id IN (%s)" % quoted(sorted(task_ids)))
              if task_ids else []):
        tasks[r["id"]] = {"progress": r["progress"], "update_time": r["update_time"]}
    sources = {}
    for d in sel["datasets"]:
        if d.get("visual_graph"):
            sources["visual_graph/%s" % d["id"]] = source_digest(scroll(d["id"], d["doc_ids"]))
    return {"documents": docs, "datasets": datasets, "counters": counters, "active_tasks": active,
            "dataset_tasks": tasks, "visual_graph_sources": sources,
            "universe": {k: v["prod"] for k, v in (counts or {}).items()},
            "graph": {kb: v["prod"] for kb, v in (graph or {}).items()}}


def against_manifest(snap, m):
    """Production's snapshot against the manifest's snapshot_after, on the fields it holds (R2)."""
    after = m["snapshot_after"]
    problems = []
    for doc_id, want in after["documents"].items():
        got = snap["documents"].get(doc_id)
        have = {k: (got or {}).get(k) for k in ("run", "progress", "chunk_num", "update_time")}
        if have != want:
            problems.append("document %s: %s != snapshot_after %s" % (doc_id, have, want))
    for kb, want in after["datasets"].items():
        got = snap["datasets"].get(kb) or {}
        diff = sorted(c for c in set(want) | set(got) if want.get(c) != got.get(c))
        if diff:
            problems.append("dataset %s columns %s differ from snapshot_after" % (kb, diff))
    if snap["active_tasks"] != 0:
        problems.append("%d task rows of the selected documents are in flight" % snap["active_tasks"])
    want_tasks = {t: ({"absent": True} if v.get("absent") else {"progress": v.get("progress"),
                                                                 "update_time": v.get("update_time")})
                  for t, v in (after.get("dataset_tasks") or {}).items()}
    if snap["dataset_tasks"] != want_tasks:
        problems.append("dataset tasks %s != snapshot_after %s" % (snap["dataset_tasks"], want_tasks))
    if snap["visual_graph_sources"] != (after.get("visual_graph_sources") or {}):
        problems.append("visual-graph source digests %s != snapshot_after %s"
                        % (snap["visual_graph_sources"], after.get("visual_graph_sources")))
    return problems


def lab_snapshot(m, counts=None, sql=None, graph=None):
    """The lab's snapshot: every document the selected datasets own (not only the manifest's ids, so an extra or a
    missing document shows), the dataset counters, the active ingestion tasks, the universe counts, the graph rows."""
    sql = sql or lab_sql
    kbs = [d["id"] for d in m["selection"]["datasets"]]
    docs = {r["id"]: r for r in sql("SELECT id, kb_id, progress, chunk_num, token_num, update_time FROM document "
                                    "WHERE kb_id IN (%s);" % quoted(kbs))}
    rows = {r["id"]: r for r in sql("SELECT id, doc_num, chunk_num, token_num FROM knowledgebase WHERE id IN (%s);"
                                    % quoted(kbs))}
    active = int(sql("SELECT COUNT(*) AS n FROM ingestion_task WHERE status IN (%s);" % quoted(LAB_ACTIVE))[0]["n"])
    return {"documents": docs, "counters": {k: {f: v[f] for f in ("doc_num", "chunk_num", "token_num")}
                                            for k, v in rows.items()},
            "active_tasks": active, "universe": {k: v["lab"] for k, v in (counts or {}).items()},
            "graph": {kb: v["lab"] for kb, v in (graph or {}).items()}}


def lab_selection_problems(snap, m):
    """v2.3 (review finding 4): the lab's datasets and the documents each owns equal the manifest selection, and each
    document's chunk_num/progress equal snapshot_after."""
    problems = []
    want = {d["id"]: set(d["doc_ids"]) for d in m["selection"]["datasets"]}
    if set(snap["counters"]) != set(want):
        problems.append("lab datasets %s != selection %s" % (sorted(snap["counters"]), sorted(want)))
    have = {}
    for doc_id, row in snap["documents"].items():
        have.setdefault(row["kb_id"], set()).add(doc_id)
    for kb, ids in sorted(want.items()):
        if have.get(kb, set()) != ids:
            problems.append("lab dataset %s owns %d documents, the selection %d (missing %s, extra %s)"
                            % (kb, len(have.get(kb, set())), len(ids), sorted(ids - have.get(kb, set()))[:5],
                               sorted(have.get(kb, set()) - ids)[:5]))
    after = m["snapshot_after"]["documents"]
    for doc_id, row in sorted(snap["documents"].items()):
        ref = after.get(doc_id)
        if ref is not None and (str(row["chunk_num"]), str(row["progress"])) != (ref["chunk_num"], ref["progress"]):
            problems.append("lab document %s chunk_num/progress %s/%s != snapshot_after %s/%s"
                            % (doc_id, row["chunk_num"], row["progress"], ref["chunk_num"], ref["progress"]))
    return problems


def lab_recount(snap):
    """importer.go:628-640: the lab's dataset counters equal the copied documents' count and sums."""
    problems = []
    for kb, have in snap["counters"].items():
        docs = [d for d in snap["documents"].values() if d["kb_id"] == kb]
        want = {"doc_num": str(len(docs)), "chunk_num": str(sum(int(d["chunk_num"]) for d in docs)),
                "token_num": str(sum(int(d["token_num"]) for d in docs))}
        if {k: str(v) for k, v in have.items()} != want:
            problems.append("lab dataset %s counters %s != recomputed %s" % (kb, have, want))
    return problems


def before_after(before, after):
    """Both sides' fields with no manifest target, a reference (or a before) against a later snapshot (R2, v2.3):
    documents, dataset counters, every universe count, the graph-row gate values, the lab's active tasks."""
    problems = []
    for side in ("prod", "lab"):
        b, a = before[side], after[side]
        for doc_id in sorted(set(b["documents"]) | set(a["documents"])):
            if b["documents"].get(doc_id) != a["documents"].get(doc_id):
                problems.append("%s document %s changed: %s -> %s" % (side, doc_id, b["documents"].get(doc_id),
                                                                     a["documents"].get(doc_id)))
        for key in ("counters", "universe", "graph", "fq21"):
            if b.get(key) != a.get(key):
                problems.append("%s %s changed: %s -> %s" % (side, key, b.get(key), a.get(key)))
    if after["lab"]["active_tasks"]:
        problems.append("%d active lab ingestion tasks" % after["lab"]["active_tasks"])
    return problems


def gated_datasets(m, g0_record):
    """The datasets the graph-row gate covers: every visual-graph dataset of the selection, plus every dataset G0
    finds reachable by a three-dataset case on either side."""
    return sorted({d["id"] for d in m["selection"]["datasets"] if d.get("visual_graph")}
                  | set((g0_record or {}).get("visual_graph_datasets") or []))


def take_snapshot(m, counts=None, gated=None, fq21=None):
    counts = counts if counts is not None else universe_counts(m)
    graph = graph_values(gated if gated is not None else gated_datasets(m, None))
    fq21 = fq21 if fq21 is not None else fq21_counts(m)
    prod, lab = prod_snapshot(m, counts=counts, graph=graph), lab_snapshot(m, counts=counts, graph=graph)
    prod["fq21"], lab["fq21"] = {k: v["prod"] for k, v in fq21.items()}, {k: v["lab"] for k, v in fq21.items()}
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prod": prod, "lab": lab}


def phase_snapshot(out, tag, before, take=None, m=None, references=(), gated=None):
    """The re-snapshot of one phase boundary, written to <out>/resnapshot_<tag>.json (never overwritten). Problems:
    production against the manifest (both tags); `before` against every fixed reference (the data-gates snapshot and
    the run's latest clean `after`, fix round 2); `after` against its `before`; any failure to take the snapshot.
    `gated` is the data-gates record's graph-row datasets (finding 8)."""
    path = os.path.join(out, "resnapshot_%s.json" % tag)
    if os.path.exists(path):
        raise drv.DriverAbort("%s exists (never overwritten)" % path)
    started = time.time()
    try:
        if m is None:
            _, m = manifest()
        snap = (take or (lambda m: take_snapshot(m, gated=gated)))(m)
        problems = against_manifest(snap["prod"], m)
        if tag == "after":
            problems += before_after(before["doc"], snap) if before and before.get("doc") else \
                ["no before snapshot to compare with"]
        elif not references:
            problems.append("no reference snapshot (the data gates) to compare with")
        else:
            for ref in references:
                problems += ["against %s: %s" % (ref["source"], p) for p in before_after(ref["doc"], snap)]
    except Exception as err:            # v2.3 (finding 5): a failed snapshot is a problem, never an escape
        snap, problems = None, ["snapshot failed: %s: %s" % (type(err).__name__, err)]
    doc = {"tag": tag, "seconds": round(time.time() - started, 1), "problems": problems, "doc": snap,
           "references": [r["source"] for r in references]}
    drv.write_json(path, doc)
    return doc


def gates_record(rundir):
    """The run's data-gates record; DriverAbort when it is missing, carries no reference snapshot, or its `stop` is
    non-empty (fix round 2, finding 2: a failed data gate stops every phase)."""
    path = os.path.join(rundir, "data_gates.json")
    doc = drv.read_json(path)
    if not isinstance(doc, dict):
        raise drv.DriverAbort("no data-gates record %s: run data-gates before any phase" % path)
    if doc.get("stop") is None or doc["stop"]:
        raise drv.DriverAbort("the data gates of %s stopped the run: %s" % (path, doc.get("stop")))
    return doc


def run_references(rundir):
    """The fixed references of a run's next `before` (v2.3, fix round 2): the data-gates snapshot, always, and the
    latest clean `after` of any phase of the run, a prod-rerun's `<phase>/prod/` included (fix round 3, finding 8; an
    `after` with problems is never a reference, so a retried phase cannot launder drift). The second reference is
    informational: a clean `after` equals the data-gates snapshot on every compared field. Returns (references, the
    graph-row gate's datasets); DriverAbort per gates_record, or when the record has no snapshot."""
    gates = gates_record(rundir)
    if not gates.get("snapshot"):
        raise drv.DriverAbort("the data-gates record of %s has no reference snapshot (it predates v2.3)" % rundir)
    refs = [{"source": os.path.relpath(os.path.join(rundir, "data_gates.json"), drv.REPO), "doc": gates["snapshot"]}]
    latest = None
    for name in sorted(os.listdir(rundir)):
        for path in (os.path.join(rundir, name, "resnapshot_after.json"),
                     os.path.join(rundir, name, "prod", "resnapshot_after.json")):
            doc = drv.read_json(path) if os.path.exists(path) else None
            if doc and doc.get("doc") and not doc.get("problems"):
                key = (doc["doc"].get("at") or "", os.path.getmtime(path))
                if latest is None or key > latest[0]:
                    latest = (key, {"source": os.path.relpath(path, drv.REPO), "doc": doc["doc"]})
    if latest:
        refs.append(latest[1])
    return refs, list((gates.get("graph_gate") or {}).get("datasets") or [])


# ------------------------------------------------------------------------------------------------ the command
def data_gates(rundir, m=None, sha=None, counts=None, ids=None, files=None, g0_record=None, take=None,
               lab_sources=None, fq21=None):
    """The data gates before P1: G0, the universe (literal, split and reachable counts per dataset and side, the
    has_id union), the graph-row gate (count and digest per gated dataset, the lab's visual_graph_sources against the
    manifest), the SPLADE and rag/res files, the lab selection, its chunk_num/progress and its counter recount, and
    the reference snapshot of the run. Returns the record; `stop` lists every failure (any one stops the run)."""
    if m is None:
        sha, m = manifest()
    all3 = sorted(d["id"] for d in m["selection"]["datasets"])
    g0_record = g0_record if g0_record is not None else g0(all3)
    gated = gated_datasets(m, g0_record)
    counts = counts if counts is not None else universe_counts(m)
    has_id = ids if ids is not None else universe_ids(m, counts)
    files = files if files is not None else model_files()
    snap = (take or (lambda m: take_snapshot(m, counts=counts, gated=gated)))(m)
    sources = lab_sources if lab_sources is not None else lab_visual_graph_sources(m)
    stop = []
    if not files["equal"]:
        stop.append("SPLADE or rag/res files differ: %s %s" % (files["splade"]["differ"],
                                                             files["rag_res"]["differ_or_missing"]))
    graph = {kb: {"prod": snap["prod"]["graph"].get(kb), "lab": snap["lab"]["graph"].get(kb)} for kb in gated}
    stop += graph_problems(graph)
    want_sources = m["snapshot_after"].get("visual_graph_sources") or {}
    if sources != want_sources:
        stop.append("lab visual_graph_sources %s != manifest %s" % (sources, want_sources))
    stop += against_manifest(snap["prod"], m)
    selection = lab_selection_problems(snap["lab"], m)
    recount = lab_recount(snap["lab"])
    stop += selection + recount
    # F-Q-21 (plan v3 §3.3): the rows the clause matches, per phase snapshot, and once per run the rows embedded as
    # "None" that it misses, whitespace-only content and empty content with questions or a label; both sides equal
    scan = fq21 if fq21 is not None else fq21_scan(m)
    fq21_now = {ds: {"prod": snap["prod"].get("fq21", {}).get(ds), "lab": snap["lab"].get("fq21", {}).get(ds)}
                for ds in sorted(set(snap["prod"].get("fq21") or {}) | set(snap["lab"].get("fq21") or {}))}
    stop += fq21_problems(fq21_now, scan)
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "manifest": {"path": drv.MANIFEST,
                                                                                   "sha256": sha},
            "fq21": {"counts": fq21_now, "scan": scan},
            "g0": g0_record, "graph_gate": {"datasets": gated, "values": graph, "lab_visual_graph_sources": sources},
            "universe": counts, "has_id": has_id, "has_id_counts": {c: len(v) for c, v in has_id.items()},
            "universe_rule": "reachable by the chunk-retrieval filters (available_int clause); S24 reads graph rows "
                             "and is covered by the graph-row gate; has_id = the union of both sides' reachable ids "
                             "per collection (q1e3_plan_v2_3.md ruling 1)",
            "files": files, "lab_selection": selection, "lab_recount": recount, "snapshot": snap, "stop": stop}
