"""Plan-before-purge step 0 (plan v2 §7 step 0, v2.1 A11): M4 and M5.

Run in the lab app image with --network none and the api service's read-only sidecar mounts; inputs are read-only
binds under /probe. Nothing is written outside the container's /tmp tmpfs.

M4: cold start of an admission worker (isolate("plan") + load_plan_modules()), RSS after load, warm admission()
    + toc_requested() over the lab's fork documents (exported by a read-only SELECT, /tmp/probe/admit_inputs.jsonl) and
    over test_canonical_plan.py's predicate corpus, a 256-document frame, RSS after the calls, executed().
M5: the validate worker's ready frame (canonical_validate.py, start frame only).
"""
import copy
import json
import os
import resource
import statistics
import subprocess
import sys
import time

sys.path.insert(0, "/sidecar")
INPUTS = [json.loads(line) for line in open("/tmp/probe/admit_inputs.jsonl", encoding="utf-8")]


def rss():
    for line in open("/proc/self/status", encoding="ascii"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return 0


def mib(value):
    return round(value / (1 << 20), 1)


def lab_request(row):
    """planRequest's doc / kb_parser_config / chunking_config (runner.go:556-568) without the source."""
    profile = json.loads(row["profile_config"]) if row["profile_config"] else {}
    parser_config = json.loads(row["doc_config"]) if row["doc_config"] else profile
    parser_config = parser_config or {}
    doc = dict(id=row["doc_id"], kb_id=row["kb_id"], name=row["name"], type=row["type"], parser_id=row["parser_id"],
               parser_config=parser_config, size=row["size"], location=row["location"] or "")
    chunking = dict(id=row["doc_id"], kb_id=row["kb_id"], parser_id=row["parser_id"], parser_config=parser_config,
                    size=row["size"], content_hash=row["content_hash"] or "", language=row["language"] or "",
                    embd_id=row["embd_id"], tenant_id=row["tenant_id"], img2txt_id=row["img2txt_id"],
                    asr_id=row["asr_id"], llm_id=row["llm_id"])
    return dict(doc=doc, kb_parser_config=profile or {}, chunking_config=chunking)


def corpus_requests():
    """test_canonical_plan.py's predicate corpus (test_refusal_predicates, the vision cases, non-PDF), as
    admission inputs (its request() helper, without a source)."""
    import test_canonical_plan as t
    pc = {"layout_recognize": "DeepDOC"}
    vision = dict(t.VISION_KB)
    cases = [dict(), dict(kb_parser_config={"enable_vision_rag": True}),
             dict(parser_config=pc | {"raptor": {"do_raptor": True}}),
             dict(parser_config=pc | {"compilation_template_group_id": "group-1"}),
             dict(kb_parser_config={"artifact_enrichment_enabled": True}),
             dict(kb_parser_config={"visual_graph_enabled": True}),
             dict(parser_config=pc | {"auto_keywords": 3}),
             dict(parser_config=pc | {"children_delimiter": "\\n"}),
             dict(parser_config={"layout_recognize": "MinerU"}), dict(parser_id="picture"),
             dict(kb_parser_config=vision), dict(kb_parser_config=vision | {"visual_graph_enabled": True}),
             dict(kb_parser_config=vision | {"vision_sparse_mode": "bm25", "vision_adaptive_scope": True}),
             dict(kb_parser_config=vision | {"vision_sparse_mode": "sentence_transformers",
                                             "vision_sparse_model_id": "naver/splade-v3-distilbert"}),
             dict(parser_config=pc | {"toc_extraction": True}),
             dict(name="unit.docx", doc_type="doc", kb_parser_config=vision)]
    out = []
    for overrides in cases:
        req = t.request(**overrides)
        out.append({key: req[key] for key in ("doc", "kb_parser_config", "chunking_config")})
    described = t.request()
    described["chunking_config"]["img2txt_id"] = "vlm@Factory"
    out.append({key: described[key] for key in ("doc", "kb_parser_config", "chunking_config")})
    return out


def m4():
    import canonical_bootstrap as cb
    t0 = time.monotonic()
    cb.isolate("plan")
    t1 = time.monotonic()
    fork = cb.load_plan_modules()
    t2 = time.monotonic()
    rss_load, max_load = rss(), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    import canonical_plan as cp
    from canonical_index import toc_requested
    corpus = corpus_requests()
    lab = [lab_request(row) for row in INPUTS]

    def judge(req):
        a = time.monotonic()
        refused, settings = cp.admission(copy.deepcopy(req), fork)
        toc = toc_requested(req["doc"])
        return time.monotonic() - a, (refused, settings is not None, toc)

    walls = {}
    verdicts = {}
    for name, requests in (("lab", lab), ("corpus", corpus)):
        walls[name] = []
        verdicts[name] = []
        for req in requests:
            wall, verdict = judge(req)
            walls[name].append(wall)
            verdicts[name].append(verdict)
    # One 256-document frame: the lab documents and the corpus, cycled.
    frame = [(lab + corpus)[i % (len(lab) + len(corpus))] for i in range(256)]
    a = time.monotonic()
    for req in frame:
        judge(req)
    frame_seconds = time.monotonic() - a
    out = {
        "t_isolate": round(t1 - t0, 3), "t_load": round(t2 - t1, 3), "cold_start": round(t2 - t0, 3),
        "rss_after_load_mib": mib(rss_load), "max_rss_after_load_mib": mib(max_load),
        "documents": {name: len(w) for name, w in walls.items()},
        "per_document_ms": {name: {"median": round(statistics.median(w) * 1000, 3), "max": round(max(w) * 1000, 3)}
                            for name, w in walls.items()},
        "frame_256_seconds": round(frame_seconds, 3),
        "rss_after_calls_mib": mib(rss()),
        "max_rss_after_calls_mib": mib(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024),
        "executed": cb.executed(),
        "lab_verdicts": sorted({json.dumps(v) for v in verdicts["lab"]}),
    }
    return out


def m5():
    """The validate worker's own ready frame (canonical_validate.py:370-375)."""
    process = subprocess.Popen(["/lab-python/bin/python", "-B", "/sidecar/canonical_validate.py"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd="/sidecar",
                               env={"PATH": "/usr/bin:/bin"})
    start = json.dumps({"type": "start"}).encode()
    a = time.monotonic()
    process.stdin.write(len(start).to_bytes(4, "big") + start)
    process.stdin.flush()
    size = int.from_bytes(process.stdout.read(4), "big")
    ready = json.loads(process.stdout.read(size))
    wall = time.monotonic() - a
    process.stdin.close()
    process.wait(timeout=60)
    stderr = process.stderr.read().decode(errors="replace").strip()
    return {"wall_to_ready": round(wall, 3), "type": ready.get("type"), "protocol": ready.get("protocol"),
            "import_seconds": ready.get("import_seconds"), "rss_mib": mib(ready.get("rss_bytes", 0)),
            "max_rss_mib": mib(ready.get("max_rss_bytes", 0)), "executed": ready.get("executed"),
            "exit": process.returncode, "stderr": stderr}


if __name__ == "__main__":
    # M5 first, from this still small process: a child's ru_maxrss starts at its parent's resident size at the fork
    # and survives the exec, so a validator spawned after M4's load would report M4's 1.4 GiB as its own maximum.
    result = {"M5": m5()}
    result["M4"] = m4()
    print("ADMIT-PROBE " + json.dumps(result, ensure_ascii=False), flush=True)
