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
The manifest's snapshot_after is read through the recorded amendments (AMENDMENTS, q1e3/manifest_amendments.json;
operator ruling 2026-10-18, F-SET-6 re-stamp): each names a document's update_time, its manifest value and the one
value accepted instead, nothing else; any mismatch with the manifest refuses. The data-gates record carries the file's
record and every phase refuses when the file changed since.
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
AMENDMENTS = os.path.join(drv.REPO, "docs", "develop", "audits", "go_query_seam_20261008", "q1e3",
                          "manifest_amendments.json")
AMENDABLE = ("update_time",)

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
def manifest(path=drv.MANIFEST, amendments=AMENDMENTS):
    """(sha256 of the raw manifest, the manifest with the amendments at `amendments` applied; None: none applied).
    m["amendments"] is the file's amendment_record (None when absent or not applied)."""
    with open(path, "rb") as stream:
        raw = stream.read()
    sha, m = hashlib.sha256(raw).hexdigest(), json.loads(raw)
    m["amendments"] = apply_amendments(m, sha, amendments) if amendments else None
    return sha, m


def _unique_keys(pairs):
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise drv.DriverAbort("manifest amendments: duplicate key %s" % sorted({k for k in keys if keys.count(k) > 1}))
    return dict(pairs)


def _amendments(path):
    """(the amendment file, its record) or (None, None) when absent; DriverAbort when malformed."""
    if not os.path.exists(path):
        return None, None
    with open(path, "rb") as stream:
        raw = stream.read()
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_keys)
    except ValueError as err:
        raise drv.DriverAbort("manifest amendments %s: %s" % (path, err))
    if not isinstance(doc, dict) or not isinstance(doc.get("manifest"), dict) \
            or not isinstance(doc.get("amendments"), list) or not all(isinstance(a, dict) for a in doc["amendments"]):
        raise drv.DriverAbort("manifest amendments %s: no manifest or amendments list" % path)
    for a in doc["amendments"]:
        if not all(a.get(k) for k in ("id", "date", "ruling", "reason")) or not a.get("documents") \
                or not isinstance(a["documents"], dict):
            raise drv.DriverAbort("manifest amendment %s: needs id, date, ruling, reason and documents" % a.get("id"))
    return doc, {"path": os.path.relpath(path, drv.REPO), "sha256": hashlib.sha256(raw).hexdigest(),
                 "ids": [a["id"] for a in doc["amendments"]],
                 "documents": sorted({d for a in doc["amendments"] for d in a["documents"]})}


def amendment_record(path=AMENDMENTS):
    """The amendment file's record {path (repo-relative), sha256, ids, documents (sorted ids)}, None when absent."""
    return _amendments(path)[1]


def apply_amendments(m, sha, path=AMENDMENTS):
    """Rewrite m["snapshot_after"]["documents"][id][field] from each amendment's `from` to its `to`; returns the
    amendment_record (None when the file is absent). DriverAbort, never a skip: the file names another manifest, a
    document not in snapshot_after or named twice, a field outside AMENDABLE, a `from` that is not the manifest's
    value, a `to` missing, not a string or equal to `from`."""
    doc, record = _amendments(path)
    if doc is None:
        return None
    if doc["manifest"].get("sha256") != sha:
        raise drv.DriverAbort("manifest amendments %s name manifest %s, loaded %s"
                              % (path, doc["manifest"].get("sha256"), sha))
    after, seen, changes = m["snapshot_after"]["documents"], set(), []
    for a in doc["amendments"]:
        for doc_id, fields in a["documents"].items():
            if doc_id not in after:
                raise drv.DriverAbort("manifest amendment %s: document %s not in snapshot_after" % (a["id"], doc_id))
            if doc_id in seen:
                raise drv.DriverAbort("manifest amendment %s: document %s amended twice" % (a["id"], doc_id))
            seen.add(doc_id)
            if not isinstance(fields, dict) or not fields:
                raise drv.DriverAbort("manifest amendment %s: document %s names no field" % (a["id"], doc_id))
            for field, change in fields.items():
                if field not in AMENDABLE:
                    raise drv.DriverAbort("manifest amendment %s: %s.%s is not amendable" % (a["id"], doc_id, field))
                if not isinstance(change, dict) or change.get("from") != after[doc_id].get(field):
                    raise drv.DriverAbort("manifest amendment %s: %s.%s from %r != snapshot_after %s" % (
                        a["id"], doc_id, field, change.get("from") if isinstance(change, dict) else change,
                        after[doc_id].get(field)))
                if not isinstance(change.get("to"), str) or change["to"] == change["from"]:
                    raise drv.DriverAbort("manifest amendment %s: %s.%s to %r" % (a["id"], doc_id, field,
                                                                                change.get("to")))
                changes.append((doc_id, field, change["to"]))
    for doc_id, field, value in changes:
        after[doc_id][field] = value
    return record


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


# ------------------------------------------------------------------------------------------------ PB-3 gates
# PB-3 remedy B (fq21_remedy_b_h_design.md §2.3, §2.5): the recorded selection (the chunk rows without evidence text,
# which the lab stores without text similarity vectors) against both sides, once per run (S1-S4) and per phase.
TEXT_VECTORS = ("dense", "sparse", "text_lexical")
N3_BATCH = 256


def _count_path():
    return "/collections/%s/points/count" % drv.TEXT_COLLECTION


def pb3_count_bodies(kb, ids):
    """The per-phase exact counts of one dataset: {name: count body}. Lab: every selected row lacks each text vector
    (`sel_<name>` = 0) and the rows without dense are the selected ones (`without_dense`); production: the oracle
    keeps the selected rows' dense vectors (`sel_dense`); both: the dataset's points."""
    kb_must = {"key": "kb_id", "match": {"value": kb}}
    lab = {"points": {"exact": True, "filter": {"must": [kb_must]}},
           "without_dense": {"exact": True, "filter": {"must": [kb_must], "must_not": [{"has_vector": "dense"}]}}}
    prod = {"points": {"exact": True, "filter": {"must": [kb_must]}}}
    if ids:
        for name in TEXT_VECTORS:
            lab["sel_" + name] = {"exact": True, "filter": {"must": [kb_must, {"has_id": list(ids)},
                                                                     {"has_vector": name}]}}
        prod["sel_dense"] = {"exact": True, "filter": {"must": [kb_must, {"has_id": list(ids)},
                                                                {"has_vector": "dense"}]}}
    return {"prod": prod, "lab": lab}


def pb3_counts(m, selection, prod_count=None, lab_counts=None):
    """{dataset: {"prod": {name: n}, "lab": {name: n}}} (a dataset without selected rows counts 0 for the sel_ names
    without a query)."""
    prod_count = prod_count or (lambda body: prod_qdrant("POST", _count_path(), body)["count"])
    lab_counts = lab_counts or (lambda bodies: [x["count"] for x in lab_qdrant(
        [{"method": "POST", "path": _count_path(), "body": b} for b in bodies])])
    out = {}
    for d in m["selection"]["datasets"]:
        ids = selection["by_kb"].get(d["id"]) or []
        bodies = pb3_count_bodies(d["id"], ids)
        names = sorted(bodies["lab"])
        lab = dict(zip(names, lab_counts([bodies["lab"][n] for n in names])))
        prod = {n: prod_count(b) for n, b in sorted(bodies["prod"].items())}
        if not ids:
            lab.update({"sel_" + n: 0 for n in TEXT_VECTORS})
            prod["sel_dense"] = 0
        out[d["name"]] = {"prod": prod, "lab": lab}
    return out


def pb3_count_problems(counts, m, selection):
    """S4 (lab vectors) and production's selected dense vectors, from the per-phase counts."""
    problems = []
    for d in m["selection"]["datasets"]:
        want = len(selection["by_kb"].get(d["id"]) or [])
        v = (counts or {}).get(d["name"])
        if v is None:
            problems.append("PB-3 %s: no counts" % d["name"])
            continue
        for n in TEXT_VECTORS:
            if v["lab"].get("sel_" + n) != 0:
                problems.append("PB-3 %s lab: %s selected rows still carry %s"
                                % (d["name"], v["lab"].get("sel_" + n), n))
        if v["lab"].get("without_dense") != want:
            problems.append("PB-3 %s lab: %s rows without dense, the selection holds %d" % (
                d["name"], v["lab"].get("without_dense"), want))
        if v["prod"].get("sel_dense") != want:
            problems.append("PB-3 %s production: %s selected rows with dense, expected %d" % (
                d["name"], v["prod"].get("sel_dense"), want))
    return problems


def pb3_classify(points):
    """Over (id, payload) pairs of one dataset and side: the chunk rows without evidence text by storage id with
    their identity ({kb_id, doc_id, id, evidence_sha256}), chunk rows whose question_kwd is neither a list nor null
    (the harness predicate and the selection's would differ on them: a stop), and two counts for the register."""
    su = pb.string_utils()
    rows, bad, whitespace, blank = {}, [], 0, 0
    for pid, payload in points:
        payload = payload or {}
        if not su["is_chunk_row"](payload):
            continue
        questions = payload.get("question_kwd")
        if questions is not None and not isinstance(questions, list):
            bad.append(str(pid))
            continue
        content = payload.get("content_with_weight")
        if content and not content.strip():
            whitespace += 1
        if questions and not any(su["strip_markup"](str(q)).strip() for q in questions):
            blank += 1
        if pb.unevidenced_row(payload):
            rows[str(pid)] = {"kb_id": payload.get("kb_id"), "doc_id": payload.get("doc_id"), "id": payload.get("id"),
                              "evidence_sha256": pb.evidence_sha256(payload)}
    return {"rows": rows, "bad_questions": sorted(bad), "whitespace": whitespace, "blank_questions": blank}


def pb3_scan(m, prod_points=None, lab_points=None):
    """S2, once per run: per dataset and side, pb3_classify over a kb-scoped payload scroll of the text collection."""
    body = lambda kb: {"limit": 1024, "with_payload": pb.SELECTION_FIELDS, "with_vector": False,  # noqa: E731
                       "filter": {"must": [{"key": "kb_id", "match": {"value": kb}}]}}
    path = "/collections/%s/points/scroll" % drv.TEXT_COLLECTION
    prod_points = prod_points or (lambda kb: prod_scroll_payload(path, body(kb)))
    lab_points = lab_points or (lambda kb: [(p[0], p[1]) for p in lab_qdrant([{"scroll_payload": True, "path": path,
                                                                               "body": body(kb)}])[0]["points"]])
    return {d["name"]: {"prod": pb3_classify(prod_points(d["id"])), "lab": pb3_classify(lab_points(d["id"]))}
            for d in m["selection"]["datasets"]}


def pb3_n3(selection, prod_get=None, lab_get=None):
    """S3: every selected row retrieved by id (batches of 256) on both sides: present, with the selection's payload
    id, kb_id, doc_id and evidence_sha256. Returns {side: [problems]}."""
    path = "/collections/%s/points" % drv.TEXT_COLLECTION
    prod_get = prod_get or (lambda bodies: [prod_qdrant("POST", path, b) for b in bodies])
    lab_get = lab_get or (lambda bodies: lab_qdrant([{"method": "POST", "path": path, "body": b} for b in bodies]))
    ids = selection["ids"]
    bodies = [{"ids": ids[i:i + N3_BATCH], "with_payload": pb.SELECTION_FIELDS, "with_vector": False}
              for i in range(0, len(ids), N3_BATCH)]
    out = {}
    for side, get in (("prod", prod_get), ("lab", lab_get)):
        found = {str(p.get("id")): p.get("payload") or {} for result in get(bodies) for p in result or []}
        problems = []
        for sid in ids:
            row, payload = selection["rows"][sid], found.get(sid)
            if payload is None:
                problems.append({"storage_id": sid, "problem": "missing"})
            elif any(payload.get(k) != row[k] for k in ("id", "kb_id", "doc_id")):
                problems.append({"storage_id": sid, "problem": "payload id/kb_id/doc_id differ"})
            elif pb.evidence_sha256(payload) != row["evidence_sha256"]:
                problems.append({"storage_id": sid, "problem": "evidence_sha256 differs"})
        out[side] = problems
    return out


def pb3_problems(m, selection, scan, n3, predicate):
    """S1 (predicate), S2 (both sides' sets equal the selection; non-list questions), S3 (N3). Any one stops the run;
    S4 is checked from the snapshot's counts (pb3_count_problems)."""
    problems = []
    if not predicate["equal"]:
        problems.append("PB-3 predicate digest %s != the recorded %s: the membership rule changed; derive a new "
                        "selection (data-gates --pb3-derive-selection)"
                        % (predicate["digest"], pb.PB3_PREDICATE_DIGEST))
    if selection["doc"]["collection"] != drv.TEXT_COLLECTION:
        problems.append("PB-3 selection collection %s is not %s" % (selection["doc"]["collection"],
                                                                    drv.TEXT_COLLECTION))
    known = {d["id"] for d in m["selection"]["datasets"]}
    if set(selection["by_kb"]) - known:
        problems.append("PB-3 selection rows of datasets outside the manifest: %s"
                        % sorted(set(selection["by_kb"]) - known))
    for d in m["selection"]["datasets"]:
        want = set(selection["by_kb"].get(d["id"]) or [])
        for side in ("prod", "lab"):
            v = scan[d["name"]][side]
            have = set(v["rows"])
            if have != want:
                problems.append("PB-3 %s %s: chunk rows without evidence text differ from the selection (only %s: %s; "
                                "only selection: %s)" % (d["name"], side, side, sorted(have - want)[:5],
                                                         sorted(want - have)[:5]))
            if v["bad_questions"]:
                problems.append("PB-3 %s %s: chunk rows whose question_kwd is neither a list nor null: %s"
                                % (d["name"], side, v["bad_questions"][:5]))
    for side in ("prod", "lab"):
        if n3[side]:
            problems.append("PB-3 N3 %s: %d selected rows differ: %s" % (side, len(n3[side]), n3[side][:3]))
    return problems


def pb3_derive(selection, scan, n3, predicate, out_path, now=None):
    """§2.3: a new selection file in the Q6 schema from the lab side of the S2 scan, with the predicate the tree runs;
    returns the change record, every added or removed id tagged with its cause. Never overwrites."""
    if os.path.exists(out_path):
        raise drv.DriverAbort("%s exists (never overwritten)" % out_path)
    lab_rows = {sid: row for ds in scan.values() for sid, row in ds["lab"]["rows"].items()}
    rows = [dict(lab_rows[sid], storage_id=sid) for sid in sorted(lab_rows)]
    rows = [{k: r[k] for k in pb.SELECTION_ROW_KEYS} for r in rows]
    with open(pb.STRING_UTILS, "rb") as stream:
        source = {"path": pb.STRING_UTILS, "sha256": hashlib.sha256(stream.read()).hexdigest()}
    doc = {"collection": drv.TEXT_COLLECTION, "generated_at": now or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "predicate_source": source, "rows": rows, "sha256": pb.selection_sha256(rows, source["sha256"])}
    missing = {p["storage_id"] for p in n3.get("lab") or [] if p["problem"] == "missing"}
    changes = []
    old = selection["rows"]
    for sid in sorted(set(lab_rows) | set(old)):
        if sid in lab_rows and sid in old and lab_rows[sid]["evidence_sha256"] == old[sid]["evidence_sha256"]:
            continue
        if not predicate["equal"]:
            cause = "predicate"
        elif sid not in old:
            cause = "new_row"
        elif sid in missing:
            cause = "gone"
        else:
            cause = "edited"
        changes.append({"storage_id": sid, "change": "added" if sid not in old else
                        ("removed" if sid not in lab_rows else "changed"), "cause": cause})
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "x", encoding="utf-8") as stream:         # never stubbed or overwritten (not write_json)
        stream.write(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return {"path": out_path, "sha256": drv.file_sha256(out_path), "selection_sha256": doc["sha256"],
            "changes": changes}


def pb3_scan_record(scan):
    """The scan as recorded (counts and a digest of each id set, not the ids)."""
    return {ds: {side: {"rows": len(v["rows"]), "rows_sha256": hashlib.sha256(
        "\n".join(sorted(v["rows"])).encode()).hexdigest(), "bad_questions": v["bad_questions"],
        "whitespace": v["whitespace"], "blank_questions": v["blank_questions"]} for side, v in sides.items()}
        for ds, sides in scan.items()}


def pb3_predicate():
    digest = pb.pb3_predicate_digest()
    return {"digest": digest, "equal": digest == pb.PB3_PREDICATE_DIGEST}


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
        for key in ("counters", "universe", "graph", "pb3"):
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


def take_snapshot(m, counts=None, gated=None, selection=None, pb3=None):
    """`selection` (a q1e_prodbug.pb3_selection_load result) adds the per-phase PB-3 counts (pb3_counts; `pb3`
    injects them for tests). Without a selection the key is None."""
    counts = counts if counts is not None else universe_counts(m)
    graph = graph_values(gated if gated is not None else gated_datasets(m, None))
    if pb3 is None and selection is not None:
        pb3 = pb3_counts(m, selection)
    prod, lab = prod_snapshot(m, counts=counts, graph=graph), lab_snapshot(m, counts=counts, graph=graph)
    prod["pb3"], lab["pb3"] = ({k: v["prod"] for k, v in pb3.items()}, {k: v["lab"] for k, v in pb3.items()}) \
        if pb3 is not None else (None, None)
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "prod": prod, "lab": lab}


def phase_snapshot(out, tag, before, take=None, m=None, references=(), gated=None, selection=None):
    """The re-snapshot of one phase boundary, written to <out>/resnapshot_<tag>.json (never overwritten). Problems:
    production against the manifest (both tags); `before` against every fixed reference (the data-gates snapshot and
    the run's latest clean `after`, fix round 2); `after` against its `before`; any failure to take the snapshot.
    `gated` is the data-gates record's graph-row datasets (finding 8); `selection` the PB-3 selection (its counts)."""
    path = os.path.join(out, "resnapshot_%s.json" % tag)
    if os.path.exists(path):
        raise drv.DriverAbort("%s exists (never overwritten)" % path)
    started = time.time()
    try:
        if m is None:
            _, m = manifest()
        snap = (take or (lambda m: take_snapshot(m, gated=gated, selection=selection)))(m)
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


def run_references(rundir, amendments=AMENDMENTS):
    """The fixed references of a run's next `before` (v2.3, fix round 2): the data-gates snapshot, always, and the
    latest clean `after` of any phase of the run, a prod-rerun's `<phase>/prod/` included (fix round 3, finding 8; an
    `after` with problems is never a reference, so a retried phase cannot launder drift). The second reference is
    informational: a clean `after` equals the data-gates snapshot on every compared field. Returns {"references",
    "gated" (the graph-row gate's datasets), "selection" (the PB-3 selection, loaded and checked against the record's
    sha256)}; DriverAbort per gates_record, or when the record has no snapshot or no loadable PB-3 selection, or its
    manifest amendments (absent: None) differ from amendment_record(amendments) (the file changed since)."""
    gates = gates_record(rundir)
    if not gates.get("snapshot"):
        raise drv.DriverAbort("the data-gates record of %s has no reference snapshot (it predates v2.3)" % rundir)
    sel_rec = (gates.get("pb3") or {}).get("selection")
    if not sel_rec:
        raise drv.DriverAbort("the data-gates record of %s has no PB-3 selection (it predates step H)" % rundir)
    try:
        selection = pb.pb3_selection_load(os.path.join(drv.REPO, sel_rec["path"]), sel_rec["sha256"])
    except pb.SelectionError as err:
        raise drv.DriverAbort("the PB-3 selection of %s: %s" % (rundir, err))
    recorded, now = (gates.get("manifest") or {}).get("amendments"), amendment_record(amendments)
    if recorded != now:
        raise drv.DriverAbort("the manifest amendments of %s changed since its data gates: %s -> %s"
                              % (rundir, recorded, now))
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
    return {"references": refs, "gated": list((gates.get("graph_gate") or {}).get("datasets") or []),
            "selection": selection}


# ------------------------------------------------------------------------------------------------ the command
def data_gates(rundir, m=None, sha=None, counts=None, ids=None, files=None, g0_record=None, take=None,
               lab_sources=None, pb3_path=None, pb3=None, derive=None):
    """The data gates before P1: G0, the universe (literal, split and reachable counts per dataset and side, the
    has_id union), the graph-row gate (count and digest per gated dataset, the lab's visual_graph_sources against the
    manifest), the SPLADE and rag/res files, the lab selection, its chunk_num/progress and its counter recount, the
    PB-3 gates S1-S4 over the selection at `pb3_path` (repo-relative; fq21_remedy_b_h_design.md §2.5), and the
    reference snapshot of the run. `pb3` injects {selection, scan, n3, predicate} for tests; `derive` writes a derived
    selection (§2.3) and stops. Returns the record; `stop` lists every failure (any one stops the run)."""
    if m is None:
        sha, m = manifest()
    pb3 = dict(pb3 or {})
    stop = []
    pb3_sel = pb3.get("selection")
    if pb3_sel is None and pb3_path:
        try:
            pb3_sel = pb.pb3_selection_load(os.path.join(drv.REPO, pb3_path))
        except pb.SelectionError as err:
            stop.append("PB-3 S1: %s" % err)
    elif pb3_sel is None:
        stop.append("PB-3: no selection (data-gates --pb3-selection)")
    all3 = sorted(d["id"] for d in m["selection"]["datasets"])
    g0_record = g0_record if g0_record is not None else g0(all3)
    gated = gated_datasets(m, g0_record)
    counts = counts if counts is not None else universe_counts(m)
    has_id = ids if ids is not None else universe_ids(m, counts)
    files = files if files is not None else model_files()
    snap = (take or (lambda m: take_snapshot(m, counts=counts, gated=gated, selection=pb3_sel)))(m)
    sources = lab_sources if lab_sources is not None else lab_visual_graph_sources(m)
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
    # PB-3 remedy B: S1 predicate and selection, S2 both sides' sets, S3 N3 by id, S4 the lab's vectors (snapshot)
    record = None
    if pb3_sel is not None:
        predicate = pb3.get("predicate") or pb3_predicate()
        scan = pb3["scan"] if "scan" in pb3 else pb3_scan(m)
        n3 = pb3["n3"] if "n3" in pb3 else pb3_n3(pb3_sel)
        pb3_now = {ds: {"prod": (snap["prod"].get("pb3") or {}).get(ds), "lab": (snap["lab"].get("pb3") or {}).get(ds)}
                   for ds in sorted(set(snap["prod"].get("pb3") or {}) | set(snap["lab"].get("pb3") or {}))}
        stop += pb3_problems(m, pb3_sel, scan, n3, predicate) + pb3_count_problems(pb3_now, m, pb3_sel)
        with open(pb.STRING_UTILS, "rb") as stream:
            file_changed = hashlib.sha256(stream.read()).hexdigest() != pb3_sel["doc"]["predicate_source"]["sha256"]
        record = {"selection": pb.pb3_selection_record(pb3_sel, pb3_path), "predicate": dict(
            predicate, recorded=pb.PB3_PREDICATE_DIGEST, predicate_file_changed=file_changed),
            "counts": pb3_now, "scan": pb3_scan_record(scan), "n3": {k: v[:20] for k, v in n3.items()},
            "n3_problems": {k: len(v) for k, v in n3.items()}}
        if derive:
            record["derived"] = pb3_derive(pb3_sel, scan, n3, predicate, derive)
            stop.append("PB-3: derived a new selection at %s (%d changes); register it and run again"
                        % (derive, len(record["derived"]["changes"])))
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "manifest": {"path": drv.MANIFEST,
                                                                                   "sha256": sha,
                                                                                   "amendments": m.get("amendments")},
            "pb3": record,
            "g0": g0_record, "graph_gate": {"datasets": gated, "values": graph, "lab_visual_graph_sources": sources},
            "universe": counts, "has_id": has_id, "has_id_counts": {c: len(v) for c, v in has_id.items()},
            "universe_rule": "reachable by the chunk-retrieval filters (available_int clause); S24 reads graph rows "
                             "and is covered by the graph-row gate; has_id = the union of both sides' reachable ids "
                             "per collection (q1e3_plan_v2_3.md ruling 1)",
            "files": files, "lab_selection": selection, "lab_recount": recount, "snapshot": snap, "stop": stop}
