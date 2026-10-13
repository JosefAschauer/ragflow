"""Gate Q1-e3 step 0: read-only measurements (q1e3_plan_v2.md "Step 0", amended by v2.1 N6/N7/N9/N12 and v2.2
R2/R9/R10/R13). Every production read is a SELECT through q1e_prod_ro.sh, a Qdrant read on 127.0.0.1:6333 or a
read-only `docker exec ragflow_test` under `timeout`; every lab read is a SELECT through the lab MySQL client or a
Qdrant read from a helper container in the api's network namespace (outside any window). Nothing is written except
this directory's step0.json (merged per item) and the per-item id lists next to it.

Usage: python3 -B step0_probe.py <item> [<item> ...]   items: manifest universe structures segments splade headings
                                                              timings n6 resnapshot rerank dialogs
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "vision_sidecar", "harness"))
import q1e_driver as drv  # noqa: E402

OUT = os.path.join(HERE, "step0.json")
MANIFEST = "/mnt/backup/ragflow-go-lab/exports/2026-10-11-prod4/manifest.json"
TENANT = drv.TENANT
TEXT = drv.TEXT_COLLECTION
VISION = {name: "%s_%s_vision" % (TEXT, kb) for name, kb in drv.DATASETS.items()}
LAB_MYSQL = "ragflow-go-stack-mysql-go-1"

# Qdrant client for the lab: JSON lines {method, path, body, timeout} on stdin; one JSON line {status, seconds, body}
# per request. A scroll request ({"scroll_all": true, ...}) pages through the filter and prints the ids only.
LAB_QDRANT = r'''
import json, sys, time, urllib.error, urllib.request
base = sys.argv[1]
def call(method, path, body, timeout):
    r = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                               method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read())
for line in sys.stdin:
    d = json.loads(line)
    start = time.time()
    try:
        if d.get("scroll_all"):
            ids, off, pages = [], None, 0
            while True:
                b = dict(d["body"])
                if off is not None:
                    b["offset"] = off
                st, doc = call("POST", d["path"], b, d.get("timeout", 600))
                pages += 1
                ids += [p["id"] for p in doc["result"]["points"]]
                off = doc["result"].get("next_page_offset")
                if off is None:
                    break
            out = {"status": st, "body": {"ids": ids, "pages": pages}}
        else:
            st, doc = call(d["method"], d["path"], d.get("body"), d.get("timeout", 600))
            out = {"status": st, "body": doc}
    except urllib.error.HTTPError as e:
        out = {"status": e.code, "body": None, "error": e.read()[:500].decode("utf-8", "replace")}
    except Exception as e:
        out = {"status": None, "body": None, "error": "%s: %s" % (type(e).__name__, e)}
    out["seconds"] = round(time.time() - start, 3)
    print(json.dumps(out), flush=True)
'''


def merge(item, doc):
    import fcntl
    with open(OUT + ".lock", "w") as lock:          # items may run in parallel processes
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = drv.read_json(OUT, {}) or {}
        cur[item] = doc
        cur.setdefault("_meta", {})["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        drv.write_json(OUT, cur)


def manifest():
    with open(MANIFEST, "rb") as stream:
        raw = stream.read()
    return raw, json.loads(raw)


def lab_qdrant(requests_, timeout=1800):
    cmd = ["timeout", str(timeout), "docker", "run", "--rm", "-i", "--pull", "never", "--network",
           "container:" + drv.API_CONTAINER, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", drv.APP_IMAGE, "-B", "-I", "-c",
           LAB_QDRANT, "http://qdrant-go:6333"]
    r = subprocess.run(cmd, input="".join(json.dumps(x) + "\n" for x in requests_).encode(), capture_output=True,
                       timeout=timeout + 60)
    if r.returncode != 0:
        raise SystemExit("lab qdrant helper failed rc=%d %s" % (r.returncode, r.stderr[-500:]))
    return [json.loads(l) for l in r.stdout.decode().splitlines() if l.strip()]


def prod_qdrant(method, path, body=None, timeout=900):
    start = time.time()
    req = urllib.request.Request(drv.PROD_QDRANT + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read()), round(time.time() - start, 3)


def prod_scroll_ids(path, body, timeout=900):
    ids, off, pages, start = [], None, 0, time.time()
    while True:
        b = dict(body)
        if off is not None:
            b["offset"] = off
        _, doc, _ = prod_qdrant("POST", path, b, timeout)
        pages += 1
        ids += [p["id"] for p in doc["result"]["points"]]
        off = doc["result"].get("next_page_offset")
        if off is None:
            return ids, pages, round(time.time() - start, 3)


def lab_sql(sql, timeout=120):
    r = subprocess.run(["timeout", str(timeout), "docker", "exec", "-i", LAB_MYSQL, "sh", "-c",
                        'MYSQL_PWD="$(cat /run/secrets/mysql-password)" exec mysql -ugolab ragflow_go --batch '
                        '--default-character-set=utf8mb4'], input=sql.encode(), capture_output=True,
                       timeout=timeout + 20)
    if r.returncode != 0:
        raise SystemExit("lab sql failed: %s" % r.stderr[-500:])
    return drv.parse_tsv(r.stdout.decode("utf-8"))


def ro_exec(argv, timeout=60):
    r = subprocess.run(["timeout", str(timeout), "docker", "exec", "ragflow_test"] + argv, capture_output=True,
                       timeout=timeout + 15)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


# ------------------------------------------------------------------------------------------------ 1 manifest
def item_manifest():
    raw, m = manifest()
    per = {d["name"]: {"id": d["id"], "docs": len(d["doc_ids"]), "doc_ids": sorted(d["doc_ids"]),
                       "visual_graph": d.get("visual_graph")} for d in m["selection"]["datasets"]}
    return {"path": MANIFEST, "sha256": hashlib.sha256(raw).hexdigest(), "format": m["format"],
            "created_at": m["created_at"], "datasets": per, "total_docs": sum(v["docs"] for v in per.values()),
            "snapshot_after_at": m["snapshot_after"]["at"], "snapshot_after_counts": m["snapshot_after"]["counts"]}


# ------------------------------------------------------------------------------------------------ 2 universe
GRAPH = {"is_empty": {"key": "visual_graph_kwd"}}


def universe_filters(kb, ids):
    """Per dataset: the out-of-universe filter (doc_id absent, empty or foreign: must_not match-any) and its split
    into visual-graph rows (non-empty visual_graph_kwd) and every other point."""
    foreign = {"key": "doc_id", "match": {"any": ids}}
    text_all = {"must": [{"key": "kb_id", "match": {"value": kb}}], "must_not": [foreign]}
    text_graph = {"must": [{"key": "kb_id", "match": {"value": kb}}], "must_not": [foreign, GRAPH]}
    text_plain = {"must": [{"key": "kb_id", "match": {"value": kb}}, GRAPH], "must_not": [foreign]}
    vision = {"must_not": [foreign]}
    return {"text_all": text_all, "text_graph": text_graph, "text_plain": text_plain, "vision": vision}


def item_universe():
    _, m = manifest()
    out, id_files = {}, {}
    for d in m["selection"]["datasets"]:
        name, kb, ids = d["name"], d["id"], sorted(d["doc_ids"])
        filt = universe_filters(kb, ids)
        row = {}
        plan = [("text_all", TEXT), ("text_graph", TEXT), ("text_plain", TEXT), ("vision", VISION[name])]
        lab_answers = lab_qdrant([{"method": "POST", "path": "/collections/%s/points/count" % c,
                                   "body": {"exact": True, "filter": filt[k]}, "timeout": 900} for k, c in plan])
        for (k, c), la in zip(plan, lab_answers):
            _, pd, secs = prod_qdrant("POST", "/collections/%s/points/count" % c, {"exact": True, "filter": filt[k]})
            row[k] = {"collection": c, "prod": pd["result"]["count"], "prod_seconds": secs,
                      "lab": (la.get("body") or {}).get("result", {}).get("count"), "lab_seconds": la["seconds"],
                      "lab_error": la.get("error")}
        # point ids of the non-graph out-of-universe text points and of the vision ones (both sides)
        for k, c in (("text_plain", TEXT), ("vision", VISION[name])):
            body = {"limit": 1000, "with_payload": False, "with_vector": False, "filter": filt[k]}
            pids, pages, secs = prod_scroll_ids("/collections/%s/points/scroll" % c, body)
            la = lab_qdrant([{"scroll_all": True, "path": "/collections/%s/points/scroll" % c, "body": body,
                              "timeout": 900}])[0]
            lids = (la.get("body") or {}).get("ids") or []
            row[k]["prod_ids"], row[k]["lab_ids"] = len(pids), len(lids)
            row[k]["union"] = sorted({str(i) for i in pids} | {str(i) for i in lids})
            row[k]["prod_only"] = sorted({str(i) for i in pids} - {str(i) for i in lids})
            row[k]["lab_only"] = sorted({str(i) for i in lids} - {str(i) for i in pids})
            row[k]["scroll_seconds"] = {"prod": secs, "lab": la["seconds"]}
        # the text dense vector on visual-graph rows (can a graph row reach the text dense leg at all?)
        _, sample, _ = prod_qdrant("POST", "/collections/%s/points/scroll" % TEXT,
                                   {"limit": 3, "with_payload": ["visual_graph_kwd", "knowledge_graph_kwd",
                                                                 "available_int", "artifact_group_kind",
                                                                 "navigation_kind_kwd"],
                                    "with_vector": True, "filter": filt["text_graph"]})
        row["graph_row_sample"] = [{"id": p["id"], "payload": p["payload"],
                                    "vectors": sorted((p.get("vector") or {}).keys())
                                    if isinstance(p.get("vector"), dict) else type(p.get("vector")).__name__}
                                   for p in sample["result"]["points"]]
        out[name] = row
    return out


# ------------------------------------------------------------------------------------------------ 3 structures
VISION_KEYS = ("enable_vision_rag", "vision_search_stages", "vision_use_toolkit", "vision_quantization",
               "vision_score_threshold", "vision_global_prefetch_k", "vision_topk", "vision_candidate_k",
               "vision_sparse_topk", "vision_sparse_mode", "vision_sparse_model_id", "vision_retrieval_id",
               "tenant_vision_retrieval_id", "visual_graph_enabled", "visual_graph_neighbor_k", "vision_rrf_weights",
               "vision_rrf_k")


def predict(pc, toolkit):
    """The structures qdrant_conn.py:685-756 emits for these settings (search.py:486-610)."""
    stages = int(pc.get("vision_search_stages") or 2)
    stages = stages if stages in (2, 3) else 2
    three = stages >= 3 and bool(pc.get("vision_use_toolkit", True)) and toolkit
    b = ["text_dense"] + (["vision_3stage_global", "vision_3stage_pooled", "vision_3stage_maxsim"] if three
                          else ["vision_dense_expr_stage1", "vision_dense_expr_maxsim"])
    c = ["vision_sparse"] if str(pc.get("vision_sparse_mode") or "off").lower() != "off" else []
    return {"b": b, "c": c, "never": ["vision_pooled_stage1", "vision_pooled_maxsim", "vision_sparse_sibling",
                                      "vision_maxsim_bare"],
            "never_reason": "the vision MaxSim query always carries prefetch_vector (search.py:527-535), so the bare "
                            "and pooled-only structures are not emitted; the sparse leg is its own search call "
                            "(search.py:596-607), never a sibling prefetch",
            "visual_graph": bool(pc.get("visual_graph_enabled")) and int(pc.get("visual_graph_neighbor_k") or 0) > 0}


def item_structures():
    kbs = drv.DATASETS
    keys = ", ".join("JSON_EXTRACT(%s, '$.%s') AS `%s`" % ("parser_config", k, k) for k in VISION_KEYS)
    prod = drv.prod_select("SELECT id, %s FROM knowledgebase WHERE id IN (%s) ORDER BY id"
                           % (keys, ", ".join("'%s'" % v for v in kbs.values())))
    lab = lab_sql("SELECT kb_id AS id, %s FROM fork_dataset_profile WHERE kb_id IN (%s) ORDER BY kb_id;"
                  % (keys.replace("parser_config", "parser_config"), ", ".join("'%s'" % v for v in kbs.values())))

    def norm(rows):
        out = {}
        for r in rows:
            out[r["id"]] = {k: (json.loads(r[k]) if r[k] not in ("NULL", "") else None) for k in VISION_KEYS}
        return out
    prod, lab = norm(prod), norm(lab)
    # toolkit availability (irrelevant when stages == 2; recorded)
    probe = ("import importlib.util, json; s = importlib.util.find_spec('visual_rag'); v = None\n"
             "try:\n import importlib.metadata as m; v = m.version('visual-rag-toolkit')\nexcept Exception: pass\n"
             "print(json.dumps({'found': s is not None, 'version': v}))")
    rc, out, err = ro_exec(["python3", "-c", probe], 60)
    prod_toolkit = json.loads(out) if rc == 0 else {"error": err[-300:]}
    lab_sp = os.path.join(REPO, ".runtime", "vision", "site-packages")
    lab_toolkit = {"found": os.path.isdir(os.path.join(lab_sp, "visual_rag")),
                   "dist": sorted(f for f in os.listdir(lab_sp) if f.lower().startswith("visual_rag"))}
    per = {}
    for name, kb in kbs.items():
        per[name] = {"prod": prod.get(kb), "lab": lab.get(kb), "equal": prod.get(kb) == lab.get(kb),
                     "predicted_prod": predict(prod.get(kb) or {}, bool(prod_toolkit.get("found"))),
                     "predicted_lab": predict(lab.get(kb) or {}, lab_toolkit["found"])}
    # legacy tenant-wide vision collection (R10), both sides
    legacy = "%s_vision" % TEXT
    _, pd, _ = prod_qdrant("GET", "/collections/%s/exists" % legacy)
    la = lab_qdrant([{"method": "GET", "path": "/collections/%s/exists" % legacy}])[0]
    # vision/embedding model api_base per side (the harness rewrites only jina-hf-runtime:8080 and
    # jina-reranker-m0:8000, q1e_prod_retrieval.py MODEL_HOSTS)
    prod_bases = drv.prod_select(
        "SELECT m.id, m.model_name, m.model_type, i.instance_name, JSON_UNQUOTE(JSON_EXTRACT(i.extra, '$.base_url')) "
        "AS base_url, p.provider_name FROM tenant_model m JOIN tenant_model_instance i ON i.id = m.instance_id "
        "JOIN tenant_model_provider p ON p.id = m.provider_id WHERE p.tenant_id = '%s' AND m.model_name IN "
        "('jinaai/jina-embeddings-v4', 'jinaai/jina-reranker-m0') ORDER BY m.id" % TENANT)
    lab_bases = lab_sql(
        "SELECT m.id, m.model_name, m.model_type, i.instance_name, JSON_UNQUOTE(JSON_EXTRACT(i.extra, '$.base_url')) "
        "AS base_url, p.provider_name FROM tenant_model m JOIN tenant_model_instance i ON i.id = m.instance_id "
        "JOIN tenant_model_provider p ON p.id = m.provider_id WHERE p.tenant_id = '%s' ORDER BY m.id;" % TENANT)
    return {"per_dataset": per, "toolkit": {"prod": prod_toolkit, "lab": lab_toolkit},
            "legacy_vision_collection": {"name": legacy, "prod_exists": pd["result"]["exists"],
                                         "lab_exists": ((la.get("body") or {}).get("result") or {}).get("exists")},
            "model_bases": {"prod": prod_bases, "lab": lab_bases,
                            "harness_rewrites": {"jina-hf-runtime:8080": "127.0.0.1:18111",
                                                 "jina-reranker-m0:8000": "127.0.0.1:18112"}},
            "f_q_4": "one vision model on all three datasets: %s" % sorted(
                {str((v["prod"] or {}).get("vision_retrieval_id")) for v in per.values()})}


# ------------------------------------------------------------------------------------------------ 4 segments
def item_segments():
    out = {}
    names = list(VISION.items())
    lab = lab_qdrant([{"method": "GET", "path": "/collections/%s" % c} for _, c in names])
    for (name, c), la in zip(names, lab):
        _, pd, _ = prod_qdrant("GET", "/collections/%s" % c)
        pick = lambda r: {k: r.get(k) for k in ("points_count", "indexed_vectors_count", "segments_count", "status",
                                                 "optimizer_status")}
        out[name] = {"collection": c, "prod": pick(pd["result"]), "lab": pick((la.get("body") or {}).get("result")
                                                                              or {})}
        out[name]["sparse_config"] = {
            "prod": ((pd["result"].get("config") or {}).get("params") or {}).get("sparse_vectors"),
            "lab": ((((la.get("body") or {}).get("result") or {}).get("config") or {}).get("params") or {}).get(
                "sparse_vectors")}
    return out


# ------------------------------------------------------------------------------------------------ 5 splade, rag/res
SPLADE = "models--naver--splade-v3-distilbert"
PROD_RES = "/ragflow-src/rag/res"
PROD_RES_IMAGE = "/ragflow/rag/res"
NOT_READ_BY_CODE = frozenset(("deepdoc/README.md",))
LIBS = ("torch", "transformers", "sentence-transformers", "tokenizers")


def item_splade():
    lab_root = os.path.join(REPO, ".runtime", "vision", "hf-cache", "hub", SPLADE)
    with open(os.path.join(lab_root, "refs", "main"), encoding="utf-8") as stream:
        lab_commit = stream.read().strip()
    lab_snap = os.path.join(lab_root, "snapshots", lab_commit)
    lab_files = {}
    for base, _, files in os.walk(lab_snap):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as stream:
                lab_files[os.path.relpath(p, lab_snap)] = hashlib.sha256(stream.read()).hexdigest()
    prod_root = "/root/.cache/huggingface/hub/%s" % SPLADE
    rc, commit, err = ro_exec(["cat", prod_root + "/refs/main"], 30)
    prod_commit = commit.strip()
    rc2, sums, err2 = ro_exec(["sh", "-c", "cd %s/snapshots/%s && find . -type f -o -type l | sort | "
                                           "while read f; do sha256sum -- \"$f\"; done" % (prod_root, prod_commit)], 300)
    prod_files = {}
    for line in sums.splitlines():
        digest, _, path = line.partition("  ")
        prod_files[path[2:] if path.startswith("./") else path] = digest
    splade_equal = rc == 0 and rc2 == 0 and lab_commit == prod_commit and lab_files == prod_files and bool(lab_files)
    # rag/res: every file of the lab copy present in production's rag/res with the same sha256
    res_root = os.path.join(REPO, ".runtime", "vision", "rag-res")
    res_lab = {}
    for base, _, files in os.walk(res_root):
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as stream:
                res_lab[os.path.relpath(p, res_root)] = hashlib.sha256(stream.read()).hexdigest()
    # every line newline-terminated: `read` drops an unterminated last line
    listing = "".join(f + "\n" for f in sorted(res_lab))

    def prod_tree(root):
        r = subprocess.run(["timeout", "600", "docker", "exec", "-i", "ragflow_test", "sh", "-c",
                            "cd %s && while IFS= read -r f; do if [ -e \"$f\" ]; then sha256sum -- \"$f\"; "
                            "else echo \"MISSING  $f\"; fi; done" % root], input=listing.encode(),
                           capture_output=True, timeout=640)
        out = {}
        for line in r.stdout.decode().splitlines():
            digest, _, path = line.partition("  ")
            out[path] = digest
        return r.returncode, out, sorted(f for f in res_lab if out.get(f) != res_lab[f])
    # production's project base is /ragflow-src (PYTHONPATH=/ragflow-src:/ragflow; file_utils.py
    # _default_project_base_directory from common/file_utils.py's own path; RAG_PROJECT_BASE unset), so that is the
    # effective tree; /ragflow/rag/res (the image copy) is recorded alongside
    rc_eff, _, diff_eff = prod_tree(PROD_RES)
    rc_img, _, diff_img = prod_tree(PROD_RES_IMAGE)
    # deepdoc/README.md is the model card: no vendored code reads it (grep README over rag/ deepdoc/ common/ api/)
    read_by_code = sorted(f for f in diff_eff if f not in NOT_READ_BY_CODE)
    # library versions (recorded, not a stop)
    probe = ("import json, importlib.metadata as m\nout = {}\nfor n in %r:\n    try: out[n] = m.version(n)\n"
             "    except Exception as e: out[n] = None\nprint(json.dumps(out))" % (LIBS,))
    rcv, vout, _ = ro_exec(["python3", "-c", probe], 60)
    lab_versions = {}
    sp = os.path.join(REPO, ".runtime", "vision", "site-packages")
    for n in LIBS:
        key = n.replace("-", "_").lower()
        dist = [f for f in os.listdir(sp) if f.lower().startswith(key + "-") and f.endswith(".dist-info")]
        lab_versions[n] = dist[0][len(key) + 1:-len(".dist-info")] if dist else None
    return {"splade": {"lab_commit": lab_commit, "prod_commit": prod_commit, "lab_files": lab_files,
                       "prod_files": prod_files, "equal": splade_equal, "prod_rc": [rc, rc2],
                       "prod_hf_home": "/root/.cache/huggingface"},
            "rag_res": {"files": len(res_lab), "prod_effective_root": PROD_RES, "prod_image_root": PROD_RES_IMAGE,
                        "rc": [rc_eff, rc_img], "differ_or_missing_effective": diff_eff,
                        "differ_or_missing_image": diff_img, "not_read_by_code": sorted(NOT_READ_BY_CODE),
                        "differ_read_by_code": read_by_code,
                        "equal_read_by_code": rc_eff == 0 and not read_by_code and bool(res_lab),
                        "lab_sha256": res_lab},
            "libraries": {"prod": json.loads(vout) if rcv == 0 else None, "lab": lab_versions},
            "stop": not splade_equal or bool(read_by_code) or rc_eff != 0}


# ------------------------------------------------------------------------------------------------ 6 headings
# The heading scroll restricted to retrievable points: GraphRAG and visual-graph rows carry available_int 0 and no
# doc_id (universe item), and every retrieval filter has must_not available_int < 1.
HEADS_RETRIEVABLE = drv.HEADS_CLIENT.replace(
    '"filter": {"must": [{"key": "kb_id", "match": {"value": kb}}]}}',
    '"filter": {"must": [{"key": "kb_id", "match": {"value": kb}}], '
    '"must_not": [{"key": "available_int", "range": {"lt": 1.0}}]}}')
assert HEADS_RETRIEVABLE != drv.HEADS_CLIENT
def item_headings():
    _, m = manifest()
    gold_dir = ro_exec(["printenv", "GOLD_SET_DIR"], 20)[1].strip()
    feedback = ro_exec(["printenv", "EVAL_CITATION_FEEDBACK_PATH"], 20)[1].strip()
    rc_f, feedback_raw, _ = ro_exec(["cat", feedback], 60)
    out = {"gold_set_dir": gold_dir, "feedback_path": feedback, "feedback_read": rc_f == 0}
    for d in m["selection"]["datasets"]:
        name, kb = d["name"], d["id"]
        rc_m, managed_raw, _ = ro_exec(["cat", "%s/%s.json" % (gold_dir, kb)], 30)
        try:
            managed = json.loads(managed_raw) if rc_m == 0 and managed_raw.strip() else []
        except ValueError:
            managed = []
        gold = drv.gold_questions(feedback_raw.splitlines() if rc_f == 0 else [], managed, kb)
        start = time.time()
        cmd = ["timeout", "1800", "docker", "run", "--rm", "-i", "--pull", "never", "--network",
               "container:" + drv.API_CONTAINER, "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--entrypoint", "/usr/bin/python3", drv.APP_IMAGE, "-B", "-I",
               "-c", HEADS_RETRIEVABLE, TEXT, kb]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1860)
        secs = round(time.time() - start, 3)
        points = [json.loads(l) for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []
        heads = drv.heading_questions(points, count=10 ** 6)
        fresh = [h for h in heads if h["question"] not in set(gold)]
        out[name] = {"gold": gold, "gold_count": len(gold), "managed_file": rc_m == 0, "points_read": len(points),
                     "scroll_seconds": secs, "scroll_rc": r.returncode, "heading_yield": len(heads),
                     "heading_after_gold_dedup": len(fresh), "headings": fresh[:12],
                     "manifest_docs": len(d["doc_ids"]),
                     "chunk_counts_top": sorted(((m["chunk_counts"].get(i, 0), i) for i in d["doc_ids"]),
                                                reverse=True)[:6]}
    return out


# ------------------------------------------------------------------------------------------------ 7 timings
def item_timings():
    base = os.path.join(REPO, "docs", "develop", "audits", "go_query_seam_20261008", "q1e2b", "r20261012t142057")
    out = {}
    for phase, rel in (("p1", ("p1", "result.p1.json")), ("p2", ("p2", "result.p2.json")),
                       ("p4_lab", ("p4", "result.p4.json"), ), ("p3", ("p3", "result.p3.json")),
                       ("probe", ("probe_rerank", "result.probe_rerank.json"))):
        doc = drv.read_json(os.path.join(base, *rel), {}) or {}
        if phase == "p4_lab":
            for side in ("lab", "prod"):
                sub = doc.get(side) or {}
                out["p4_" + side] = {k: (v.get("api") or {}).get("seconds") for k, v in (sub.get("cases") or {}).items()}
            continue
        if phase == "p3":
            out["p3"] = {side: {k: (v.get("api") or {}).get("seconds") for k, v in ((doc.get(side) or {}).get("cases")
                                                                                   or {}).items()}
                         for side in ("lab", "prod")}
            continue
        out[phase] = {k: (v.get("api") or {}).get("seconds") for k, v in (doc.get("cases") or {}).items()}
    # wall clock per phase from the control-call logs (first and last call)
    walls = {}
    for phase, rel in (("p1", "p1"), ("p2", "p2"), ("p3", "p3"), ("p4", "p4"), ("probe", "probe_rerank")):
        times = []
        for root, _, files in os.walk(os.path.join(base, rel)):
            for f in files:
                if f == "control_calls.jsonl":
                    with open(os.path.join(root, f), encoding="utf-8") as stream:
                        times += [json.loads(l)["at"] for l in stream if l.strip()]
        walls[phase] = round(max(times) - min(times), 1) if times else None
    out["phase_wall_s"] = walls
    return out


def item_n6():
    """N6/R13: one exact TCM vision MaxSim body (Psychology's recorded body, retargeted to TCM's collection and kb_id;
    TCM's step-0 structure is the same 2-stage dense-prefetch + MaxSim), params.exact=true at every level, from a
    helper in the api's network namespace against qdrant-go:6333, under timeout 900. Read-only."""
    import q1e_qdrant_proxy as qp
    doc = drv.load_store(drv.STORE_ROOT, "L.r20261012t142057", "psy-q1-r0")
    entry = next(e for e in doc["entries"] if e["method"] == "POST" and e["path"].endswith("_vision/points/query")
                 and "prefetch" in json.loads(e["request"]))
    body = json.loads(entry["request"])
    psy, tcm = drv.DATASETS["Psychology"], drv.DATASETS["TCM"]
    text = json.dumps(body).replace(psy, tcm)
    body = qp.exact_body(json.loads(text))
    body.update({"with_payload": False, "with_vector": False})
    path = "/collections/%s/points/query" % VISION["TCM"]
    answers = lab_qdrant([{"method": "POST", "path": path, "body": body, "timeout": 900},
                          {"method": "POST", "path": path, "body": body, "timeout": 900}], timeout=2000)
    sparse_entry = next(e for e in doc["entries"] if e["method"] == "POST" and e["path"].endswith("_vision/points/query")
                        and "prefetch" not in json.loads(e["request"]))
    sbody = qp.exact_body(json.loads(json.dumps(json.loads(sparse_entry["request"])).replace(psy, tcm)))
    sbody.update({"with_payload": False, "with_vector": False})
    sparse = lab_qdrant([{"method": "POST", "path": path, "body": sbody, "timeout": 900}], timeout=1000)
    return {"structure": "2-stage vision_dense prefetch (limit 128) + vision_late MaxSim (limit 20), exact; then the "
                         "exact vision sparse leg (limit 24)",
            "maxsim": [{"status": a["status"], "seconds": a["seconds"], "error": a.get("error"),
                        "points": len(((a.get("body") or {}).get("result") or {}).get("points") or [])}
                       for a in answers],
            "sparse": [{"status": a["status"], "seconds": a["seconds"], "error": a.get("error")} for a in sparse]}


# ------------------------------------------------------------------------------------------------ re-snapshot cost
def source_digest(points):
    """labdata Digester over (id, {"source_id": ...}) points (points.go: encode, canonicalJSON, Sum)."""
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
            raise ValueError("point %s digested twice" % pid)
        payload = canon({"source_id": source}).encode()
        per[pid] = hashlib.sha256(field(pid.encode()) + field(payload)).digest()
    h = hashlib.sha256()
    for pid in sorted(per, key=lambda s: s.encode()):
        h.update(len(pid.encode()).to_bytes(8, "little") + pid.encode() + per[pid])
    return h.hexdigest()


def item_resnapshot():
    _, m = manifest()
    ids = sorted(i for d in m["selection"]["datasets"] for i in d["doc_ids"])
    out = {}
    start = time.time()
    rows = drv.prod_select("SELECT id, run, progress, chunk_num, update_time, token_num FROM document WHERE id IN (%s)"
                           % ", ".join("'%s'" % i for i in ids))
    out["doc_select_seconds"] = round(time.time() - start, 3)
    after = m["snapshot_after"]["documents"]
    diffs = [r["id"] for r in rows if {k: r[k] for k in ("run", "progress", "chunk_num", "update_time")}
             != after.get(r["id"])]
    out["documents"] = {"rows": len(rows), "differ_from_snapshot_after": diffs}
    # the TCM visual-graph source digest, timed (export.go sourceDigest: page 1024, only source_id)
    tcm = next(d for d in m["selection"]["datasets"] if d["name"] == "TCM")
    filt = {"must": [{"key": "kb_id", "match": {"value": tcm["id"]}},
                     {"key": "source_id", "match": {"any": tcm["doc_ids"]}}],
            "must_not": [{"is_empty": {"key": "visual_graph_kwd"}}]}
    pts, off, pages, start = [], None, 0, time.time()
    while True:
        body = {"limit": 1024, "with_payload": ["source_id"], "with_vector": False, "filter": filt}
        if off is not None:
            body["offset"] = off
        _, doc, _ = prod_qdrant("POST", "/collections/%s/points/scroll" % TEXT, body)
        pages += 1
        pts += [(p["id"], (p.get("payload") or {}).get("source_id")) for p in doc["result"]["points"]]
        off = doc["result"].get("next_page_offset")
        if off is None:
            break
    secs = round(time.time() - start, 1)
    digest = source_digest(pts)
    want = m["snapshot_after"]["visual_graph_sources"]["visual_graph/%s" % tcm["id"]]
    out["visual_graph_sources"] = {"points": len(pts), "pages": pages, "prod_seconds": secs, "digest": digest,
                                   "snapshot_after": want, "equal": digest == want}
    return out


# ------------------------------------------------------------------------------------------------ 8 rerank
def item_rerank():
    """resolve_model_id for jinaai/jina-reranker-m0@default@VLLM under kb.tenant_id (tenant_model_service.py:492-512,
    678-703): provider by (tenant, name) -> instance by (provider, name), or the single active instance when the
    name is 'default' and none matches -> model by (provider, instance, type, name). SELECTs only; api_key never
    read (a keyed boolean computed in SQL)."""
    t = TENANT
    providers = drv.prod_select("SELECT id, provider_name, tenant_id FROM tenant_model_provider WHERE tenant_id = '%s' "
                                "AND provider_name = 'VLLM'" % t)
    out = {"providers": providers}
    if len(providers) != 1:
        out["stop"] = "expected exactly one VLLM provider, found %d" % len(providers)
        return out
    pid = providers[0]["id"]
    keyed = ("CASE WHEN api_key IS NULL OR api_key = '' THEN 0 WHEN NOT JSON_VALID(api_key) THEN 1 "
             "WHEN JSON_TYPE(CAST(api_key AS JSON)) <> 'OBJECT' THEN 1 "
             "WHEN JSON_LENGTH(JSON_REMOVE(CAST(api_key AS JSON), '$.api_key', '$.is_tools')) > 0 THEN 1 "
             "WHEN JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key') IS NULL THEN 0 "
             "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) = 'NULL' THEN 0 "
             "WHEN JSON_TYPE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key')) = 'STRING' "
             "THEN CHAR_LENGTH(JSON_UNQUOTE(JSON_EXTRACT(CAST(api_key AS JSON), '$.api_key'))) > 0 ELSE 1 END")
    instances = drv.prod_select("SELECT id, instance_name, status, extra, %s AS keyed FROM tenant_model_instance "
                                "WHERE provider_id = '%s' ORDER BY id" % (keyed, pid))
    named = [i for i in instances if i["instance_name"] == "default"]
    active = [i for i in instances if i["status"] == "active"]
    fallback = False
    if len(named) == 1:
        inst = named[0]
    elif not named and len(active) == 1:
        inst, fallback = active[0], True
    else:
        out.update(instances=instances, stop="instance 'default' is ambiguous (%d named, %d active)"
                   % (len(named), len(active)))
        return out
    models = drv.prod_select("SELECT id, model_name, model_type, status, extra, provider_id, instance_id FROM "
                             "tenant_model WHERE provider_id = '%s' AND instance_id = '%s' AND model_name = "
                             "'jinaai/jina-reranker-m0'" % (pid, inst["id"]))
    rerank_models = [r for r in models if int(r["model_type"]) & 16]
    out.update({"instances": [{k: v for k, v in i.items()} for i in instances], "instance": inst,
                "default_fallback_fired": fallback, "models": models, "rerank_models": rerank_models})
    if len(rerank_models) != 1:
        out["stop"] = "expected exactly one rerank model row, found %d" % len(rerank_models)
        return out
    model = rerank_models[0]
    out["lands_on"] = {"model": model["id"], "instance": inst["id"]}
    out["expected"] = {"model_prefix": "2c38846c", "instance_prefix": "29103927"}
    out["matches_expected"] = model["id"].startswith("2c38846c") and inst["id"].startswith("29103927")
    # dialogs (q1e3_plan.md Facts; v2 rerank table) re-read
    out["dialogs"] = drv.prod_select(
        "SELECT id, name, kb_ids, similarity_threshold, vector_similarity_weight, top_n, top_k, rerank_id, "
        "tenant_rerank_id, rerank_candidates_count, tenant_id, status, meta_data_filter FROM dialog "
        "WHERE JSON_LENGTH(kb_ids) = 1 AND status = '1' AND (%s) ORDER BY id"
        % " OR ".join("JSON_CONTAINS(kb_ids, '\"%s\"')" % kb for kb in drv.DATASETS.values()))
    # the lab's existing VLLM provider/instances for the tenant (the enter guard)
    out["lab_vllm"] = lab_sql("SELECT p.id AS provider, i.id AS instance, i.instance_name, i.status FROM "
                              "tenant_model_provider p LEFT JOIN tenant_model_instance i ON i.provider_id = p.id "
                              "WHERE p.tenant_id = '%s' AND p.provider_name = 'VLLM';" % TENANT)
    return out


ITEMS = {"manifest": item_manifest, "universe": item_universe, "structures": item_structures,
         "segments": item_segments, "splade": item_splade, "headings": item_headings, "timings": item_timings,
         "n6": item_n6, "resnapshot": item_resnapshot, "rerank": item_rerank}

if __name__ == "__main__":
    for name in sys.argv[1:]:
        ok, record = drv.prod_idle(HERE, "step0-" + name)
        if not ok:
            raise SystemExit("production is not idle: %s" % record["out"])
        started = time.time()
        doc = ITEMS[name]()
        doc = dict(doc, _seconds=round(time.time() - started, 1), _idle=record["out"])
        merge(name, doc)
        print(json.dumps({name: "done", "seconds": doc["_seconds"]}))
