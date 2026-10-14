"""Comparison rules for the three production-code bugs the lab fixed after Gate Q1-e3 (F-Q-19, F-Q-20, F-Q-21;
production bug register PB-1..PB-3; plan docs/develop/audits/go_query_seam_20261008/q1e3_prodbug_fix_plan.md v3).

The lab now differs from production on purpose. These helpers turn each difference into an asserted deviation that is
checked from the stores, never assumed. Host process, standard library only, Python 3.10.

F-Q-21  the lab's text similarity legs carry one nested must_not clause (testdata/fq21_unembedded_clause.json).
        fq21_normalise strips exactly one clause per leaf from the lab's text-collection points/query bodies so gate
        (a) compares like with like; fq21_s16 attributes the lab-only zero-hit document scroll the clause can cause.
F-Q-19  the lab drops images over the Qwen2-VL aspect bound; the P4 model replay transform (q1e_common.fq19_strip)
        records what it removed in the served log (T4H); fq19_row judges it; fq19_exempt judges P2's 400 on R alone.
F-Q-20  the lab's synonyms and highlight keywords are ordered; fq20_row admits a highlight difference only when the
        seed-pinned recomputation reproduces both sides.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess

import q1e_common as qc

HERE = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HERE)
CLAUSE_FILE = os.path.join(SIDECAR, "testdata", "fq21_unembedded_clause.json")
with open(CLAUSE_FILE, encoding="utf-8") as _stream:
    FQ21_CLAUSE_TEXT = _stream.read()
FQ21_CLAUSE = json.loads(FQ21_CLAUSE_TEXT)
QUERY_PATH = re.compile(r"^/collections/([A-Za-z0-9_-]+)/points/query$")
SCROLL_PATH = re.compile(r"^/collections/([A-Za-z0-9_-]+)/points/scroll$")
QWEN2VL_400 = "Failed to apply Qwen2VLProcessor"


def text_collection(name):
    return not name.endswith("_vision") and not name.startswith("ragflow_doc_meta_")


def is_unembedded_payload(payload):
    """The in-memory form of the clause (vendored qdrant_conn.is_unembedded_text): empty content, no questions, no
    artifact label."""
    # is_empty semantics per field (fix round 1, R8): questions missing, null or []; label missing, null or ""
    return isinstance(payload, dict) and payload.get("content_with_weight") == "" and \
        payload.get("question_kwd") in (None, []) and payload.get("artifact_label") in (None, "")


def _leaves(body):
    """The similarity leaves of a text query body: each prefetch node of a fusion query, or the top level of a
    dense-only query (S14)."""
    prefetch = body.get("prefetch")
    if isinstance(prefetch, dict):
        prefetch = [prefetch]
    if isinstance(prefetch, list) and prefetch:
        return prefetch
    return [body] if body.get("using") is not None and "filter" in body else []


def _clauses(node):
    flt = node.get("filter") if isinstance(node, dict) else None
    return sum(1 for c in (flt or {}).get("must_not") or [] if c == FQ21_CLAUSE)


def fq21_normalise(entries, side="lab"):
    """(entries, record): the lab's text-collection points/query entries with exactly one clause stripped per leaf,
    by textual removal from the canonical `request` (so raw comparisons stay byte comparisons), checked structurally.
    record = {"stripped": leaves stripped, "bodies": bodies stripped, "missing": [seq], "unexpected": [seq]}.
    A body with a leaf without the clause is left untouched (`missing`); two clauses in a leaf, a clause that differs
    in any byte, a clause outside a leaf, or any clause on the production side or in another body are `unexpected`
    and also left untouched, so gate (a) fails them."""
    record = {"stripped": 0, "bodies": 0, "missing": [], "unexpected": []}
    out = []
    for e in entries:
        request = e.get("request") or ""
        m = QUERY_PATH.match(e.get("path", "")) if e.get("method") == "POST" else None
        mentions = request.count(FQ21_CLAUSE_TEXT)
        loose = '"content_with_weight","match":{"value":""}' in request or '"key":"question_kwd"' in request
        if side != "lab" or not m or not text_collection(m.group(1)):
            if mentions or loose:
                record["unexpected"].append(e.get("seq"))
            out.append(e)
            continue
        try:
            body = json.loads(request)
        except ValueError:
            out.append(e)
            continue
        leaves = _leaves(body) if isinstance(body, dict) else []
        counts = [_clauses(leaf) for leaf in leaves]
        if not leaves or all(c == 0 for c in counts):
            if mentions or loose:
                record["unexpected"].append(e.get("seq"))
            elif leaves:
                record["missing"].append(e.get("seq"))
            out.append(e)
            continue
        if any(c != 1 for c in counts) or mentions != len(leaves) or \
                request.count("," + FQ21_CLAUSE_TEXT) != len(leaves):
            record["unexpected" if any(c > 1 for c in counts) or mentions != sum(counts) else "missing"].append(
                e.get("seq"))
            out.append(e)
            continue
        stripped = request.replace("," + FQ21_CLAUSE_TEXT, "")
        expected = json.loads(request)
        for leaf in _leaves(expected):
            leaf["filter"]["must_not"] = [c for c in leaf["filter"]["must_not"] if c != FQ21_CLAUSE]
        try:
            ok = json.loads(stripped) == expected and '"key":"question_kwd"' not in stripped and \
                '"content_with_weight","match":{"value":""}' not in stripped
        except ValueError:
            ok = False
        if not ok:
            record["unexpected"].append(e.get("seq"))
            out.append(e)
            continue
        new = dict(e, request=stripped)
        new["fq21_stripped"] = len(leaves)
        record["stripped"] += len(leaves)
        record["bodies"] += 1
        out.append(new)
    return out, record


def fq21_key_map(entries):
    """{lab request key: the key of the same request with the clause stripped} for the lab's text similarity entries,
    so V3's per-key occurrence counts pair them with production's keys."""
    out = {}
    for e in fq21_normalise(entries, "lab")[0]:
        if e.get("fq21_stripped"):
            orig = next(o for o in entries if o.get("seq") == e.get("seq") and o.get("key") == e.get("key"))
            out[orig["key"]] = qc.request_key(e.get("endpoint", ""), e["method"], e["path"], e.get("query", ""),
                                              e["request"])
    return out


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


def _trigger_filter(entry):
    try:
        body = json.loads(entry.get("request") or "")
    except ValueError:
        return None
    leaves = _leaves(body) if isinstance(body, dict) else []
    return leaves[0].get("filter") if leaves else None


def fq21_s16(lab_seq, prod_seq, lab_idx):
    """The lab-only zero-hit document scrolls the clause causes (search.py's `total == 0` retry with doc_id), taken
    out of the differing lab indices before positional pairing (v3 V2-3, V2-6). An index qualifies only when:
      1. it is a POST .../<text collection>/points/scroll whose filter equals the filter of the nearest preceding lab
         text similarity query (normalised: clause stripped), and that query is bound to no other scroll;
      2. that lab query answered 0 points;
      3. the production query with the same (normalised) body, n-th with n-th, answered at least 1 point and every
         answered point matches the clause on its recorded payload.
    Returns (rows, remaining lab indices). `lab_seq` must be normalised (fq21_normalise)."""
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
            elif not all(is_unembedded_payload((p or {}).get("payload")) for p in prod_points):
                why = "production's answer holds a point the clause does not match"
        if why is None:
            bound.add(trigger)
            rows.append({"path": e["path"], "lab_index": i, "lab_key": e.get("key"), "prod_index": None,
                         "attribution": "downstream_fq21_s16",
                         "trigger_lab_index": trigger, "prod_points": len(prod_points),
                         "reason": "the lab's zero-hit document scroll: production's query answered only rows the "
                                   "F-Q-21 clause excludes"})
        else:
            remaining.append(i)
    return rows, remaining


def fq21_row(case_id, p2_record, p4_record):
    """The per-case F-Q-21 deviation row: clauses stripped on every lab text similarity body, none missing or
    unexpected, on both comparisons that normalise (P2 and P4)."""
    records = {"p2": p2_record, "p4": p4_record}
    present = {k: v for k, v in records.items() if v is not None}
    row = {"case": case_id, "records": records}
    if not present:
        return dict(row, outcome="unexercised", reason="no gate (a) comparison")
    if any(v["missing"] or v["unexpected"] for v in present.values()):
        return dict(row, outcome="failed", reason="a text similarity body without exactly one clause per leaf, or a "
                                                  "clause elsewhere")
    if not any(v["stripped"] for v in present.values()):
        return dict(row, outcome="unexercised", reason="no lab text similarity body")
    return dict(row, outcome="asserted_deviation",
                reason="the lab's text similarity legs carry the unembedded-text clause; bodies otherwise equal")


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
