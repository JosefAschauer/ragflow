"""Comparison rules for the three production-code bugs the lab fixed after Gate Q1-e3 (F-Q-19, F-Q-20, F-Q-21;
production bug register PB-1..PB-3; plans docs/develop/audits/go_query_seam_20261008/q1e3_prodbug_fix_plan.md v3 and
fq21_remedy_b_plan.md, step H design fq21_remedy_b_h_design.md).

The lab now differs from production on purpose. These helpers turn each difference into an asserted deviation that is
checked from the stores, never assumed. Host process, standard library only, Python 3.10.

F-Q-21  PB-3 remedy B: the lab stores a chunk row without evidence text (the vendored string_utils.is_chunk_row and
        row_has_evidence_text) without text similarity vectors; production (the oracle tree) keeps them. Bodies are
        compared as recorded. pb3_exclusion is the read-only proxy's production-side transform for gate (b): the
        whole recorded selection excluded by id inside every dense node's own filter, after keying. pb3_s16
        attributes the lab-only zero-hit document scroll; fq21_row is the per-case PB-3 index-time row, which
        recomputes every P3 forwarded body from the stored bytes (pb3_r4).
F-Q-19  the lab drops images over the Qwen2-VL aspect bound; the P4 model replay transform (q1e_common.fq19_strip)
        records what it removed in the served log (T4H); fq19_row judges it; fq19_exempt judges P2's 400 on R alone.
F-Q-20  the lab's synonyms and highlight keywords are ordered; fq20_row admits a highlight difference only when the
        seed-pinned recomputation reproduces both sides.
"""
import ast
import base64
import builtins
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess

import q1e_common as qc

HERE = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HERE)
STRING_UTILS = os.path.join(SIDECAR, "vendor", "common", "string_utils.py")
QUERY_PATH = re.compile(r"^/collections/([A-Za-z0-9_-]+)/points/query$")
SCROLL_PATH = re.compile(r"^/collections/([A-Za-z0-9_-]+)/points/scroll$")
QWEN2VL_400 = "Failed to apply Qwen2VLProcessor"


def text_collection(name):
    return not name.endswith("_vision") and not name.startswith("ragflow_doc_meta_")


# ------------------------------------------------------------------------------------------------ F-Q-21 predicate
_STRING_UTILS = {}


def string_utils(path=None):
    """The vendored common/string_utils.py, executed from source (standard library only; no bytecode is written into
    the vendor tree). Cached per path."""
    path = path or STRING_UTILS
    if path not in _STRING_UTILS:
        namespace = {"__name__": "pb3_string_utils"}
        with open(path, encoding="utf-8") as stream:
            exec(compile(stream.read(), path, "exec"), namespace)
        _STRING_UTILS[path] = namespace
    return _STRING_UTILS[path]


def unevidenced_row(payload):
    """A chunk row without evidence text: the vendored is_chunk_row and row_has_evidence_text themselves (the one rule,
    string_utils.py has_evidence_text; never a copy)."""
    su = string_utils()
    return su["is_chunk_row"](payload) and not su["row_has_evidence_text"](payload)


# The functions that decide selection membership; pb3_predicate_digest adds the module-level names they read.
PB3_PREDICATE_FUNCTIONS = ("chunk_embedding_text", "has_evidence_text", "row_has_evidence_text", "is_chunk_row",
                           "strip_markup")
# pb3_predicate_digest() of the C1 predicate step D's selection was taken with (fq21_remedy_b_h_design.md §2.5 S1).
# A change means the membership rule changed: the data gates stop and the selection is derived again (§2.3).
# 2026-10-19, PB-4 (fork 109e9bfbf re-vendored): is_chunk_row excludes compile_kwd rows. Step D's digest was
# 83e95c803dbc0fea463bc157c0ec06edbbf165605f335b97c908ccdeb8c94197. Membership-neutral on the lab data: a read-only
# count found 0 points with a non-empty compile_kwd in the lab text collections (2026-10-19; command in register
# PB-4). S2 checks each run's scan sets against the selection with the new rule only because SELECTION_FIELDS
# carries compile_kwd (added with this change; without it the scan never saw the field and kept the old rule). The
# selection file keeps its old predicate_source sha256 (recorded as predicate_file_changed, not a stop).
PB3_PREDICATE_DIGEST = "b40a2a37b315274b33366641105eca0f9f2fffcc5928c676d2ab4531dc59cd82"


def _module_names(tree):
    names = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names[node.target.id] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names[(alias.asname or alias.name).split(".")[0]] = node
    return names


def _free_names(node):
    """The names a module-level statement reads that it does not bind itself."""
    bound, loads = set(), set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            (loads if isinstance(sub.ctx, ast.Load) else bound).add(sub.id)
        elif isinstance(sub, ast.arg):
            bound.add(sub.arg)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and sub is not node:
            bound.add(sub.name)
    return loads - bound - set(dir(builtins))


def pb3_predicate_digest(path=None):
    """sha256 over canonical {name: source} of PB3_PREDICATE_FUNCTIONS and every module-level name they read,
    transitively (AST source segments). Refuses when a read name is no module-level def, assignment or import, so the
    closure is complete. An edit to any other function of the file leaves it unchanged."""
    with open(path or STRING_UTILS, encoding="utf-8") as stream:
        source = stream.read()
    tree = ast.parse(source)
    names = _module_names(tree)
    closure, todo = {}, list(PB3_PREDICATE_FUNCTIONS)
    while todo:
        name = todo.pop()
        if name in closure:
            continue
        node = names.get(name)
        if node is None:
            raise ValueError("the predicate reads %r, which is no module-level def, assignment or import" % name)
        closure[name] = ast.get_source_segment(source, node)
        todo.extend(sorted(_free_names(node)) if not isinstance(node, (ast.Import, ast.ImportFrom)) else [])
    return hashlib.sha256(canonical(closure).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------ F-Q-21 selection
# The selection file (fq21_remedy_b_plan.md Q6; the Go loader labdata.LoadTextVectorSelection reads the same schema).
SELECTION_KEYS = ("collection", "generated_at", "predicate_source", "rows", "sha256")
SELECTION_ROW_KEYS = ("kb_id", "doc_id", "id", "storage_id", "evidence_sha256")
# every payload field the predicate (is_chunk_row, row_has_evidence_text) reads; compile_kwd since PB-4. The
# selection identity (evidence_sha256) stays the four evidence fields.
SELECTION_FIELDS = ["id", "kb_id", "doc_id", "question_kwd", "content_with_weight", "artifact_label", "content_ltks",
                    "compile_kwd"]
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class SelectionError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def evidence_sha256(payload):
    """The digest of a row's evidence fields as stored (labdata textvectors_test.go pins the same values)."""
    return hashlib.sha256(canonical([payload.get("question_kwd"), payload.get("content_with_weight"),
                                     payload.get("artifact_label"), payload.get("content_ltks")]).encode()).hexdigest()


def selection_sha256(rows, predicate_sha256):
    """N10: over the rows and the predicate file's digest only (no path, no time)."""
    return hashlib.sha256(canonical({"predicate_sha256": predicate_sha256, "rows": rows}).encode()).hexdigest()


def pb3_selection_parse(raw):
    """The validated selection of a file's bytes: {"doc", "file_sha256", "ids" (selection order), "by_kb": {kb: ids},
    "rows": {storage id: row}}. SelectionError on any schema or digest problem."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as err:
        raise SelectionError("selection: not JSON (%s)" % err)
    if not isinstance(doc, dict) or sorted(doc) != sorted(SELECTION_KEYS):
        raise SelectionError("selection: keys must be exactly %s" % (SELECTION_KEYS,))
    source = doc["predicate_source"]
    if not isinstance(source, dict) or sorted(source) != ["path", "sha256"]:
        raise SelectionError("selection: predicate_source must be {path, sha256}")
    for value in (doc["collection"], doc["generated_at"], doc["sha256"], source["path"], source["sha256"]):
        if not isinstance(value, str) or not value:
            raise SelectionError("selection: collection, generated_at, sha256 and predicate_source are nonempty "
                                 "strings")
    if not HEX64.match(doc["sha256"]) or not HEX64.match(source["sha256"]):
        raise SelectionError("selection: sha256 values must be 64 lowercase hex digits")
    rows = doc["rows"]
    if not isinstance(rows, list) or not rows:
        raise SelectionError("selection: rows must be a nonempty list")
    ids, by_kb, by_id = [], {}, {}
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or sorted(row) != sorted(SELECTION_ROW_KEYS) or \
                not all(isinstance(row[k], str) and row[k] for k in SELECTION_ROW_KEYS):
            raise SelectionError("selection: row %d must be {%s} of nonempty strings"
                                 % (i, ", ".join(SELECTION_ROW_KEYS)))
        if not HEX64.match(row["evidence_sha256"]):
            raise SelectionError("selection: row %d evidence_sha256 is not 64 lowercase hex digits" % i)
        if ids and ids[-1] >= row["storage_id"]:
            raise SelectionError("selection: row %d: storage ids are not strictly ascending" % i)
        ids.append(row["storage_id"])
        by_kb.setdefault(row["kb_id"], []).append(row["storage_id"])
        by_id[row["storage_id"]] = row
    if selection_sha256(rows, source["sha256"]) != doc["sha256"]:
        raise SelectionError("selection: sha256 %s does not recompute" % doc["sha256"])
    return {"doc": doc, "file_sha256": hashlib.sha256(raw).hexdigest(), "ids": ids, "by_kb": by_kb, "rows": by_id}


def pb3_selection_load(path, want_sha256=None):
    """pb3_selection_parse of a file; SelectionError when `want_sha256` is given and the file's bytes differ."""
    try:
        with open(path, "rb") as stream:
            raw = stream.read()
    except OSError as err:
        raise SelectionError("selection %s: %s" % (path, err))
    sel = pb3_selection_parse(raw)
    if want_sha256 is not None and sel["file_sha256"] != want_sha256:
        raise SelectionError("selection %s: sha256 %s, expected %s" % (path, sel["file_sha256"], want_sha256))
    return sel


def pb3_selection_record(sel, path):
    """What the data gates and P3 record of a selection: path, file sha256, the selection's own digest, rows per kb."""
    return {"path": path, "sha256": sel["file_sha256"], "selection_sha256": sel["doc"]["sha256"],
            "by_kb": {kb: len(v) for kb, v in sorted(sel["by_kb"].items())}}


# ------------------------------------------------------------------------------------------------ F-Q-21 gate (b)
def pb3_exclusion(path, body, ids):
    """(body, [node paths]): on a POST .../points/query body of a text collection, a copy with {"has_id": ids} (the
    whole selection) appended as a new member of the own filter.must_not of every node using "dense", the top level
    and every prefetch node at any depth (filter and must_not created when absent; never merged into another
    clause). Any other body is returned as given with no node."""
    m = QUERY_PATH.match(path or "")
    if not m or not text_collection(m.group(1)) or not isinstance(body, dict):
        return body, []
    out, nodes = copy.deepcopy(body), []

    def visit(node, where):
        if isinstance(node, list):
            for i, item in enumerate(node):
                visit(item, "%s[%d]" % (where, i))
            return
        if not isinstance(node, dict):
            return
        if node.get("using") == "dense":
            flt = node.get("filter") if isinstance(node.get("filter"), dict) else {}
            flt["must_not"] = list(flt.get("must_not") or []) + [{"has_id": list(ids)}]
            node["filter"] = flt
            nodes.append(where or "$")
        if "prefetch" in node:
            visit(node["prefetch"], (where or "$") + ".prefetch")
    visit(out, "")
    return out, nodes


def _post_queries(entries):
    return [e for e in entries or [] if e.get("method") == "POST" and QUERY_PATH.match(e.get("path", ""))]


def pb3_r4(xl_entries, xp_entries, ids):
    """R4 from the stored bytes (the pb3_exclusion audit note is never read): every production P3 points/query entry
    forwarded exactly exact_body(pb3_exclusion(request)), every lab one exactly exact_body(request). Returns
    {"checked", "excluded" (production entries sent with the clause), "problems"}."""
    import q1e_qdrant_proxy as qp          # the proxy imports this module; imported here, not at module level
    out = {"checked": 0, "excluded": 0, "problems": []}
    for side, entries in (("lab", xl_entries), ("prod", xp_entries)):
        for e in _post_queries(entries):
            out["checked"] += 1
            try:
                request = json.loads(e.get("request") or "")
                sent = json.loads(e["transformed"])
            except (KeyError, TypeError, ValueError):
                out["problems"].append("%s seq %s: no parsable request and transformed body" % (side, e.get("seq")))
                continue
            if side == "prod":
                if ids is None:
                    out["problems"].append("prod seq %s: no PB-3 selection recorded for P3" % e.get("seq"))
                    continue
                body, nodes = pb3_exclusion(e["path"], request, ids)
                out["excluded"] += bool(nodes)
            else:
                body = request
            if sent != qp.exact_body(body):
                out["problems"].append("%s seq %s: the forwarded body is not exact_body(%s)" % (
                    side, e.get("seq"), "pb3_exclusion(request)" if side == "prod" else "request"))
    return out


# ------------------------------------------------------------------------------------------------ F-Q-21 answers
def answer_points(entry):
    """The points of a recorded 2xx points/query answer (with payloads when the fork asked for them); None if none."""
    if not 200 <= int(entry.get("status") or 0) < 300:
        return None
    try:
        raw = entry["response"] if "response" in entry else base64.b64decode(entry.get("response_b64", "")).decode()
        result = json.loads(raw).get("result")
    except (ValueError, KeyError, AttributeError):
        return None
    points = result.get("points") if isinstance(result, dict) else result
    return points if isinstance(points, list) else None


def _unevidenced_points(entry, ids):
    """The answered point ids that are selected or whose payload is a chunk row without evidence text."""
    out = []
    for p in answer_points(entry) or []:
        if not isinstance(p, dict):
            continue
        payload = p.get("payload")
        if str(p.get("id")) in ids or (isinstance(payload, dict) and unevidenced_row(payload)):
            out.append(str(p.get("id")))
    return out


def pb3_answers(lab_entries, prod_entries, ids=None):
    """The PB-3 record of one comparison (P2: L vs P; P4: T4L vs T4P): the text-collection points/query bodies equal
    as multisets (R1), the lab answers holding a selected or unevidenced row (R2), the count of such production
    points (R3)."""
    from collections import Counter
    ids = set(ids or ())

    def text(entries):
        return [e for e in _post_queries(entries) if text_collection(QUERY_PATH.match(e["path"]).group(1))]
    lab, prod = text(lab_entries), text(prod_entries)
    lab_bad = [{"seq": e.get("seq"), "ids": bad} for e in lab for bad in [_unevidenced_points(e, ids)] if bad]
    return {"text_queries": len(lab), "prod_text_queries": len(prod),
            "text_queries_equal": Counter(e.get("request") for e in lab) ==
            Counter(e.get("request") for e in prod), "lab_unevidenced": lab_bad,
            "prod_unevidenced": sum(len(_unevidenced_points(e, ids)) for e in prod)}


def _leaves(body):
    """The similarity leaves of a text query body: each prefetch node of a fusion query, or the top level of a
    dense-only query (S14)."""
    prefetch = body.get("prefetch")
    if isinstance(prefetch, dict):
        prefetch = [prefetch]
    if isinstance(prefetch, list) and prefetch:
        return prefetch
    return [body] if body.get("using") is not None and "filter" in body else []


def _trigger_filter(entry):
    try:
        body = json.loads(entry.get("request") or "")
    except ValueError:
        return None
    leaves = _leaves(body) if isinstance(body, dict) else []
    return leaves[0].get("filter") if leaves else None


def pb3_s16(lab_seq, prod_seq, lab_idx):
    """The lab-only zero-hit document scrolls PB-3 causes (search.py's `total == 0` retry with doc_id: production's
    oracle answered only rows the lab no longer indexes), taken out of the differing lab indices before positional
    pairing (v3 V2-3, V2-6). An index qualifies only when:
      1. it is a POST .../<text collection>/points/scroll whose filter equals the filter of the nearest preceding lab
         text similarity query, and that query is bound to no other scroll;
      2. that lab query answered 0 points;
      3. the production query with the same body, n-th with n-th, answered at least 1 point and every answered point
         has a payload that is a chunk row without evidence text (unevidenced_row).
    Returns (rows, remaining lab indices)."""
    rows, remaining, bound = [], [], set()
    prod_queries = [j for j, e in enumerate(prod_seq) if QUERY_PATH.match(e.get("path", ""))]
    for i in lab_idx:
        e = lab_seq[i]
        m = SCROLL_PATH.match(e.get("path", ""))
        why = None
        trigger = None
        if not m or not text_collection(m.group(1)):
            remaining.append(i)
            continue
        for t in range(i - 1, -1, -1):
            q = QUERY_PATH.match(lab_seq[t].get("path", ""))
            if q and text_collection(q.group(1)):
                trigger = t
                break
        try:
            scroll_filter = json.loads(e.get("request") or "").get("filter")
        except (ValueError, AttributeError):
            scroll_filter = None
        if trigger is None:
            why = "no preceding text similarity query"
        elif trigger in bound:
            why = "a second document scroll for the same query"
        elif scroll_filter is None or scroll_filter != _trigger_filter(lab_seq[trigger]):
            why = "the scroll filter is not the triggering query's filter"
        elif answer_points(lab_seq[trigger]) != []:
            why = "the lab's triggering query did not answer 0 points"
        if why is None:
            same = [j for j in prod_queries if prod_seq[j].get("request") == lab_seq[trigger].get("request")]
            nth = sum(1 for t in range(trigger) if lab_seq[t].get("request") == lab_seq[trigger].get("request"))
            prod_points = answer_points(prod_seq[same[nth]]) if nth < len(same) else None
            if not prod_points:
                why = "production's query answered no point"
            elif not all(isinstance(p, dict) and isinstance(p.get("payload"), dict) and unevidenced_row(p["payload"])
                         for p in prod_points):
                why = "production's answer holds a point that is not a chunk row without evidence text"
        if why is None:
            bound.add(trigger)
            rows.append({"path": e["path"], "lab_index": i, "lab_key": e.get("key"), "prod_index": None,
                         "attribution": "downstream_pb3_s16",
                         "trigger_lab_index": trigger, "prod_points": len(prod_points),
                         "reason": "the lab's zero-hit document scroll: production's query answered only chunk rows "
                                   "without evidence text, which the lab stores without text vectors (PB-3)"})
        else:
            remaining.append(i)
    return rows, remaining


def fq21_row(case_id, p2_record, p4_record, r4, dense_rows=()):
    """The per-case PB-3 index-time row (fq21_remedy_b_h_design.md §2.4): R1 the P4 text query bodies equal, R2 no lab
    answer holds a selected or unevidenced row (P2 and P4), R4 every P3 forwarded body recomputes from the stored
    bytes; R3 (production's count) and R5 (the text_dense gate (b) outcomes) are recorded."""
    row = {"case": case_id, "records": {"p2": p2_record, "p4": p4_record, "p3": r4},
           "text_dense": [{k: r.get(k) for k in ("outcome", "boundary_tie_members") if k in r} for r in dense_rows]}
    if not p4_record or not (p4_record.get("text_queries") or p4_record.get("prod_text_queries")):
        return dict(row, outcome="unexercised", reason="no P4 text similarity query on either side")
    problems = []
    if not p4_record["text_queries_equal"]:
        problems.append("R1: the P4 text similarity bodies differ")
    for side, rec in (("P2", p2_record), ("P4", p4_record)):
        if rec and rec["lab_unevidenced"]:
            problems.append("R2: a %s lab answer holds a chunk row without evidence text: %s"
                            % (side, rec["lab_unevidenced"][:3]))
    if r4 is None:
        problems.append("R4: no P3 stores")
    elif r4["problems"]:
        problems.append("R4: %s" % r4["problems"][:3])
    if problems:
        return dict(row, outcome="failed", reason="; ".join(problems))
    if (p2_record or {}).get("prod_unevidenced") or r4.get("excluded"):
        return dict(row, outcome="asserted_deviation",
                    reason="the lab stores chunk rows without evidence text without text vectors; production answers "
                           "them (R3) and gate (b) excludes them by id on production (R4)")
    return dict(row, outcome="passed", reason="PB-3 not exercised: no exclusion sent, production answered none")


# ------------------------------------------------------------------------------------------------ F-Q-19
def _raw(entry, name):
    if name in entry:
        return entry[name].encode("utf-8")
    return base64.b64decode(entry.get(name + "_b64", ""))


def over_bound_images(raw):
    """[(document index, width, height, ratio)] of the request's image parts over the Qwen2-VL bound."""
    return [(r["index"], r["width"], r["height"], r["ratio"]) for r in qc.fq19_strip(raw)[1]["removed"]]


def fq19_exempt(entry):
    """P2's one F-Q-19 rule, judged on the R entry alone: a rerank 400 whose body names Qwen2VLProcessor and whose
    own request holds at least one image part over the bound."""
    if int(entry.get("status") or 0) != 400 or entry.get("class") != "rerank":
        return False
    body = _raw(entry, "response").decode("utf-8", "replace")
    return QWEN2VL_400 in body and bool(over_bound_images(_raw(entry, "request_raw")))


def fq19_exemptions(r_entries):
    """The R entries of one case P2's non-2xx rule exempts, as (method, path, status) occurrences to discount."""
    return [{"method": e["method"], "path": e["path"], "status": int(e.get("status") or 0), "key": e.get("key"),
             "images": over_bound_images(_raw(e, "request_raw"))} for e in r_entries if fq19_exempt(e)]


def _image_indices(raw):
    try:
        docs = json.loads(raw.decode("utf-8")).get("text_2") or []
    except (UnicodeDecodeError, ValueError, AttributeError):
        return set()
    return {i for i, d in enumerate(docs) if isinstance(d, dict) and any(
        isinstance(p, dict) and p.get("type") == "image_url" for p in d.get("content") or [])}


def fq19_row(case_id, t4h_entries, t4m_entries, d_row, transcript_row):
    """The per-case F-Q-19 row from the P4 served logs. `t4h_entries` carry the transform's audit (`fq19`); the lab's
    refused set S_lab is read from the lab's own /score body (T4M), aligned by the transform's index map."""
    audits = [e for e in t4h_entries if e.get("class") == "rerank" and e.get("fq19")]
    row = {"case": case_id, "audits": [{k: a["fq19"].get(k) for k in ("removed", "dropped_by_lab", "index_map",
                                                                       "untouched_key", "transformed_key")}
                                       for a in audits]}
    if not audits:
        return dict(row, outcome="unexercised", reason="the P4 transform removed no image")
    for a in audits:
        audit = a["fq19"]
        if audit.get("dropped_by_lab"):
            return dict(row, outcome="incomparable",
                        reason="a refused candidate without OCR text: the lab sends no document, production expects a "
                               "score for it; not equalisable in P4 without changing production code (v3 V2-2)")
    for a in audits:
        audit = a["fq19"]
        if not 200 <= int(a.get("status") or 0) < 300 or not str(a.get("source", "")).startswith("replay:"):
            return dict(row, outcome="failed", reason="the transformed production request did not replay a 2xx lab "
                                                      "answer")
        lab = next((m for m in t4m_entries if m.get("class") == "rerank" and m.get("key") == audit["transformed_key"]),
                   None)
        if lab is None:
            return dict(row, outcome="failed", reason="no lab /score request with the transformed key")
        untouched = _image_indices(_raw(a, "request_raw"))
        lab_images = {i for i in range(len(audit["index_map"]))
                      if audit["index_map"][i] is not None and audit["index_map"][i] in _image_indices(
                          _raw(lab, "request_raw"))}
        s_lab = sorted(untouched - lab_images)
        removed = sorted(r["index"] for r in audit["removed"])
        if s_lab != removed or not all(r["ratio"] > qc.FQ19_BOUND for r in audit["removed"]):
            return dict(row, outcome="failed", s_lab=s_lab, removed=removed,
                        reason="the lab's missing images are not exactly the images over the bound")
    parts = {"d": (d_row or {}).get("outcome"), "rerank_transcript": (transcript_row or {}).get("outcome")}
    if any(v != "passed" for v in parts.values()):
        return dict(row, outcome="failed", parts=parts, reason="P4 answers differ although the scores are the lab's")
    return dict(row, outcome="asserted_deviation", parts=parts,
                reason="the lab sent %d image(s) over the Qwen2-VL bound as text only; production, given the lab's "
                       "scores, built the same answer" % sum(len(a["fq19"]["removed"]) for a in audits))


# ------------------------------------------------------------------------------------------------ F-Q-20
def fq20_row(case_id, d_row, lab_resp, prod_resp, recompute):
    """Reclassifies one gate (d) row of a highlight case. Passes (asserted_deviation) only when every diff is a
    chunks[i].highlight field, the differing chunks' ids and contents are equal on both sides, the recomputation
    child reproduced the P4 production harness's seed_probe, and the recorded lab and production highlights equal
    the lab and production recomputations. Everything else fails; the v1 rules are diagnostics only."""
    row = {"case": case_id}
    if (d_row or {}).get("outcome") == "passed":
        return dict(row, outcome="passed", reason="gate (d) equal")
    diffs = (d_row or {}).get("diffs") or []
    fields = [d.get("field", "") for d in diffs]
    if not diffs or not all(re.fullmatch(r"chunks\[\d+\]\.highlight", f) for f in fields):
        return dict(row, outcome="failed", fields=fields, reason="a gated difference other than a highlight")
    chunks = lambda r: (((r or {}).get("body") or {}).get("data") or {}).get("chunks") or []  # noqa: E731
    lab_chunks, prod_chunks = chunks(lab_resp), chunks(prod_resp)
    rec = recompute or {}
    row["diagnostics"] = rec.get("diagnostics")
    if not rec.get("seed_probe_ok"):
        return dict(row, outcome="failed", reason="the recomputation did not reproduce the P4 seed_probe")
    for f in fields:
        i = int(re.search(r"\d+", f).group())
        a, b = lab_chunks[i], prod_chunks[i]
        if a.get("id") != b.get("id") or a.get("content_with_weight", a.get("content")) != \
                b.get("content_with_weight", b.get("content")):
            return dict(row, outcome="failed", chunk=i, reason="the differing chunk's id or content differs")
        got = (rec.get("chunks") or {}).get(a.get("id")) or {}
        if got.get("lab") != a.get("highlight") or got.get("prod") != b.get("highlight"):
            return dict(row, outcome="failed", chunk=i, reason="the recomputation does not reproduce the recorded "
                                                               "highlights")
    return dict(row, outcome="asserted_deviation", deviation="F-Q-20",
                reason="%d highlight difference(s), each reproduced by the seed-pinned recomputation" % len(fields))


# ------------------------------------------------------------------------------------------------ oracle tree
def tracked_files(repo, prefix):
    out = subprocess.run(["git", "--no-optional-locks", "-C", repo, "ls-files", "-z", prefix], check=True,
                         capture_output=True).stdout.decode().split("\0")
    return [p for p in out if p]


def git_blob_for(repo, path, sha256):
    """The bytes of the newest committed blob of `path` whose sha256 is `sha256` (history only, never the working
    tree)."""
    revs = subprocess.run(["git", "--no-optional-locks", "-C", repo, "log", "--format=%H", "--", path], check=True,
                          capture_output=True).stdout.decode().split()
    for rev in revs:
        blob = subprocess.run(["git", "--no-optional-locks", "-C", repo, "show", "%s:%s" % (rev, path)],
                              capture_output=True)
        if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == sha256:
            return blob.stdout
    raise ValueError("no committed blob of %s has sha256 %s" % (path, sha256))


def materialise_oracle(repo, out_root, sidecar_rel="vision_sidecar"):
    """The production oracle tree (plan §4.3, v3 V2-4): the current tracked vision_sidecar/ sources, with every
    lab-changed vendored file replaced by its fork blob (sha256 == lab_change.fork_sha256), those manifest entries
    restored (bytes, sha256, no lab_change) and the dependency closure restored to the fork's (recomputed and
    checked by vendor_tool.verify). Only tracked files are copied (no ignored files such as __pycache__). Returns
    (path, record)."""
    import sys
    sys.path.insert(0, os.path.join(repo, sidecar_rel))
    import vendor_tool
    manifest_path = os.path.join(repo, sidecar_rel, "manifest.json")
    with open(manifest_path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    changed = {n: e for n, e in manifest["files"].items() if e.get("lab_change")}
    files = tracked_files(repo, sidecar_rel)
    vendor_prefix = sidecar_rel + "/vendor/"
    blobs = {}
    for name, entry in changed.items():
        blobs[vendor_prefix + name] = git_blob_for(repo, vendor_prefix + name, entry["lab_change"]["fork_sha256"])
    oracle = json.loads(json.dumps(manifest))
    for name, entry in changed.items():
        blob = blobs[vendor_prefix + name]
        oracle["files"][name] = {"bytes": len(blob), "dirty": entry.get("dirty", False),
                                 "sha256": hashlib.sha256(blob).hexdigest()}
    # Every copied file's bytes key the tree (fix round 1, R1): a later edit of any tracked sidecar file, harness
    # or bootstrap included, yields another directory, and a reused directory is checked file by file.
    contents = {}
    for rel in files:
        if rel == sidecar_rel + "/manifest.json":
            continue
        if rel in blobs:
            contents[rel] = blobs[rel]
        else:
            with open(os.path.join(repo, rel), "rb") as stream:
                contents[rel] = stream.read()
    lines = ["%s %s" % (rel, hashlib.sha256(blob).hexdigest()) for rel, blob in sorted(contents.items())]
    # the whole restored manifest but its dependency closure, which the file bytes determine (re-review F1): a
    # metadata-only change (source_head, excluded, ...) yields another directory too
    meta = {k: v for k, v in oracle.items() if k != "dependencies"}
    lines.append("manifest " + hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest())
    tree_sha256 = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    path = os.path.join(out_root, tree_sha256[:16])
    tree = os.path.join(path, sidecar_rel)
    if os.path.isdir(path) and not _tree_matches(path, contents, sidecar_rel, meta):
        shutil.rmtree(path)                    # a stale or altered tree is rebuilt, never mounted
    if not os.path.isdir(tree):
        staging = path + ".staging"
        shutil.rmtree(staging, ignore_errors=True)
        for rel, blob in contents.items():
            dst = os.path.join(staging, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as stream:
                stream.write(blob)
        vendor = os.path.join(staging, sidecar_rel, "vendor")
        oracle["dependencies"] = vendor_tool.dependencies(vendor_tool.Path(vendor), sorted(oracle["files"]))
        with open(os.path.join(staging, sidecar_rel, "manifest.json"), "w", encoding="utf-8") as stream:
            stream.write(vendor_tool.render_manifest(oracle))
        vendor_tool.verify(vendor_tool.Path(vendor), oracle)
        os.rename(staging, path)
    if not _tree_matches(path, contents, sidecar_rel, meta):
        raise ValueError("the oracle tree %s does not hold the expected files" % path)
    with open(os.path.join(tree, "manifest.json"), encoding="utf-8") as stream:
        on_disk = json.load(stream)
    vendor_tool.verify(vendor_tool.Path(os.path.join(tree, "vendor")), on_disk)
    if any(e.get("lab_change") for e in on_disk["files"].values()):
        raise ValueError("the oracle manifest still records lab changes")
    with open(os.path.join(tree, "manifest.json"), "rb") as stream:
        manifest_sha256 = hashlib.sha256(stream.read()).hexdigest()
    return tree, {"path": tree, "manifest_sha256": manifest_sha256, "tree_sha256": tree_sha256,
                  "files": len(contents) + 1, "restored": sorted(changed)}


def _tree_matches(path, contents, sidecar_rel, meta):
    """True when the directory holds exactly the expected files (plus the oracle manifest) with the expected bytes,
    and the oracle manifest equals `meta` apart from its dependency closure."""
    on_disk = set()
    for dirpath, _, filenames in os.walk(path):
        for f in filenames:
            on_disk.add(os.path.relpath(os.path.join(dirpath, f), path))
    if on_disk != set(contents) | {sidecar_rel + "/manifest.json"}:
        return False
    for rel, blob in contents.items():
        with open(os.path.join(path, rel), "rb") as stream:
            if stream.read() != blob:
                return False
    with open(os.path.join(path, sidecar_rel, "manifest.json"), encoding="utf-8") as stream:
        on_disk = json.load(stream)
    return {k: v for k, v in on_disk.items() if k != "dependencies"} == meta
