"""Gate SV vector oracle and production comparison (lab only; record: docs/develop/audits/go_sparse_revendor_20261008/
sv_acceptance_report.md).

Lab points are read back with their vectors and every point's `sparse` and `text_lexical` vector is re-encoded with
the vendored encoder (`TokenSparseEmbeddingModel(2**32)` over `sparse_source_text(payload)`, and
`build_text_lexical_vector(payload)`) under the task's tokenizer language, in the lab runtime. Exact against the
vendored encoder under the adapter's language (plan v2.1 N4); `title_tks` is not re-tokenised here, it is read from
the payload as stored (N8).

Three halves, one file:

  fetch <qdrant url> <collection> <doc_id> <out.json>
        scroll one document's points with payloads and the `sparse` and `text_lexical` vectors (no isolation; the
        container joins the Qdrant network). Read-only.
  encode <points.json> <language>
        lab runtime, `--network none`, `--volumes-from ragflow-go-app-ingestor-1`: the index mode's own isolation and
        module load (`canonical_bootstrap.isolate("index")`, `load_index_modules()`), then
        `rag_tokenizer.tokenizer.set_language(language)` as the SV-a adapter does, then re-encode and compare.
        Stored values are float32 (Qdrant); the expected values are compared after a float32 cast, exactly, and with
        `--verify`'s own tolerance (rel 1e-6, abs 1e-7). The report is the stdout line `RESULT:<json>` (isolation
        admits no write outside /tmp).
  forkverify <qdrant url> <collection> <doc_id> <out.json>
        the vendored `TextSparseSpaceMigrator` (the class `migrate_text_sparse_space.py --verify` runs) scoped to one
        document: `counts()` then `verify()`, unmodified; English (it never sets a language). Read-only.
  pair <a.json> <b.json> <out.json>
        production comparison: pair two fetched documents' points by (content_with_weight, position_int) and ordinal
        within equal keys; compare `sparse` and `text_lexical` exactly (both float32 as stored).
  emptyscan <qdrant url> <collection> <out.json> <kb_id>...
        SV-e inventory: per dataset, points whose `sparse` / `text_lexical` vector is non-empty, empty or absent
        (Qdrant's `has_vector` counts an empty sparse vector as present). Read-only.
  encode-query <question>
        acceptance 4: the text sparse query vector of Dealer.search (`encode_sparse_queries`), query-time English
        (no setter on the query path, N3); isolated like `encode`.
  sparseleg <qdrant url> <collection> <query.json> <out.json> <kb_id>...
        acceptance 4: the hybrid query's sparse prefetch alone, with the fork's filter, per dataset. Read-only.

Invocation (O=<scratch dir with a writable work/>): the script runs from the ingestor's read-only mount of this
directory (`/sidecar/harness/`), never from an extra mount: under `isolate("index")` reads are admitted only below
/sidecar, /lab-python, /lab-assets, /lab-hf, /tmp and the runtime's own paths, and an import that formats a stack
trace (torch) opens the script's own source.
    docker run --rm --network ragflow-go-lab_qdrant-go-private --read-only --user 0:1000 --cap-drop ALL \\
      --volumes-from ragflow-go-app-ingestor-1 -v $O/work:/work --entrypoint /lab-python/bin/python \\
      ragflow-go-lab-app:local -I /sidecar/harness/sv_vector_oracle.py fetch http://qdrant-go:6333 <coll> <doc> /work/p.json
    docker run --rm --network none --read-only --user 0:1000 --cap-drop ALL --security-opt no-new-privileges \\
      --tmpfs /tmp:rw,size=1g,mode=1777 --volumes-from ragflow-go-app-ingestor-1 -v $O/work:/work \\
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /sidecar/harness/sv_vector_oracle.py \\
      encode /work/p.json German > enc.log        # likewise encode-query; the report is the RESULT: line
"""
import json
import math
import sys
import urllib.request


def plain(vector):
    if vector is None:
        return None
    if isinstance(vector, dict):
        return {"indices": [int(i) for i in vector["indices"]], "values": [float(v) for v in vector.get("values") or []]}
    return {"indices": [int(i) for i in vector.indices], "values": [float(v) for v in (vector.values or [])]}


def cmd_fetch(url, collection, doc_id, out):
    points, offset = [], None
    while True:
        body = {"filter": {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}, "limit": 256, "with_payload": True,
                "with_vector": ["sparse", "text_lexical"]}
        if offset is not None:
            body["offset"] = offset
        req = urllib.request.Request("%s/collections/%s/points/scroll" % (url, collection), data=json.dumps(body).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        result = json.loads(urllib.request.urlopen(req, timeout=120).read())["result"]
        for p in result["points"]:
            vectors = p.get("vector") or {}
            points.append({"id": p["id"], "payload": p["payload"], "sparse": vectors.get("sparse"),
                           "text_lexical": vectors.get("text_lexical")})
        offset = result.get("next_page_offset")
        if offset is None:
            break
    json.dump({"collection": collection, "doc_id": doc_id, "points": points}, open(out, "w"), ensure_ascii=False)
    print("fetched", len(points), "points;", sum(1 for p in points if p["sparse"]), "with sparse;",
          sum(1 for p in points if p["text_lexical"]), "with text_lexical")


def compare(stored, expected):
    """(exact after float32 cast, within --verify's tolerance, detail) for one vector."""
    import numpy as np

    stored = stored or {"indices": [], "values": []}
    if stored["indices"] != expected["indices"]:
        a, b = set(stored["indices"]), set(expected["indices"])
        return False, False, {"indices_only_stored": len(a - b), "indices_only_expected": len(b - a)}
    sv = np.asarray(stored["values"], dtype=np.float32)
    ev = np.asarray(expected["values"], dtype=np.float64)
    exact = bool(np.array_equal(sv, ev.astype(np.float32)))
    close = all(math.isclose(float(s), float(e), rel_tol=1e-6, abs_tol=1e-7) for s, e in zip(sv, ev))
    return exact, close, None if exact else {"max_abs": float(np.max(np.abs(sv.astype(np.float64) - ev))) if len(ev) else 0.0}


def cmd_encode(points_path, language):
    data = json.load(open(points_path))
    sys.path.insert(0, "/sidecar")
    import canonical_bootstrap as b

    b.isolate("index")
    b.load_index_modules()
    from rag.nlp import rag_tokenizer
    from rag.utils.sparse_vector import TokenSparseEmbeddingModel, sparse_source_text
    from rag.utils.text_lexical import build_text_lexical_vector

    rag_tokenizer.tokenizer.set_language(language)
    model = TokenSparseEmbeddingModel(2 ** 32)
    rows, totals = [], {"points": 0, "toc_points": 0}
    for name in ("sparse", "text_lexical"):
        totals.update({name + "_stored": 0, name + "_exact": 0, name + "_close": 0, name + "_differs": 0,
                       name + "_absent_expected_empty": 0})
    for p in data["points"]:
        payload = p["payload"]
        expected = {"sparse": plain(model.encode_queries(sparse_source_text(dict(payload)))[0]),
                    "text_lexical": plain(build_text_lexical_vector(dict(payload)))}
        row = {"id": p["id"], "toc": payload.get("toc_kwd") == "toc", "chunk_order_int": payload.get("chunk_order_int")}
        totals["points"] += 1
        totals["toc_points"] += row["toc"]
        for name in ("sparse", "text_lexical"):
            stored = p.get(name)
            if stored is None and not expected[name]["indices"]:
                totals[name + "_absent_expected_empty"] += 1
                row[name] = "absent, expected empty"
                continue
            totals[name + "_stored"] += stored is not None
            exact, close, detail = compare(stored, expected[name])
            totals[name + "_exact"] += exact
            totals[name + "_close"] += close
            totals[name + "_differs"] += not close
            row[name] = {"exact": exact, "close": close, "n": len(expected[name]["indices"]), "detail": detail}
        rows.append(row)
    # A point without a stored vector is correct only when the encoder yields an empty one (Qdrant refuses empty
    # sparse vectors; the fork's attach drops them): counted separately, not a difference.
    # The verdict is float32-exact (`close` is information only) and needs at least one point compared.
    ok = totals["points"] > 0 and all(
        totals[n + "_exact"] + totals[n + "_absent_expected_empty"] == totals["points"] for n in ("sparse", "text_lexical"))
    probe = rag_tokenizer.tokenize("Kinder Ergebnisse")
    report = {"collection": data["collection"], "doc_id": data["doc_id"], "language": language, "probe_tokens": probe,
              "ok": ok, "totals": totals, "rows": rows}
    print(json.dumps({"ok": ok, "language": language, "probe 'Kinder Ergebnisse'": probe, **totals}, ensure_ascii=False))
    print("RESULT:" + json.dumps(report, ensure_ascii=False))  # isolation admits no write outside /tmp


def cmd_forkverify(url, collection, doc_id, out):
    sys.path.insert(0, "/sidecar")
    from lab_imports import activate

    activate(resource_base="/lab-assets")
    from qdrant_client import QdrantClient
    from rag.utils.text_sparse_migration import TextSparseSpaceMigrator

    migrator = TextSparseSpaceMigrator(QdrantClient(url=url, timeout=60), collection, 2 ** 32, doc_ids=[doc_id])
    counts = migrator.counts()
    result = {"collection": collection, "doc_id": doc_id, "counts": counts.__dict__}
    try:
        result["verify"] = migrator.verify().__dict__
    except Exception as caught:  # the verdict is the evidence
        result["verify_error"] = [type(caught).__name__, str(caught)]
    json.dump(result, open(out, "w"), indent=1)
    print(json.dumps(result))


def cmd_pair(a_path, b_path, out):
    import numpy as np

    sides = [json.load(open(a_path)), json.load(open(b_path))]

    def key(p):
        pl = p["payload"]
        return (pl.get("content_with_weight"), json.dumps(pl.get("position_int"), sort_keys=True))

    def ordinary(p):
        pl = p["payload"]
        return pl.get("toc_kwd") != "toc" and not pl.get("question_kwd") and not pl.get("artifact_label")

    groups = []
    for side in sides:
        g = {}
        for p in side["points"]:
            if ordinary(p):
                g.setdefault(key(p), []).append(p)
        # Points with an equal key are indistinguishable by content and positions, and their ids differ between the
        # sides by construction: compare such a group as a multiset (members ordered by their vectors).
        for members in g.values():
            members.sort(key=lambda p: json.dumps([p.get("sparse"), p.get("text_lexical")], sort_keys=True))
        groups.append(g)
    pairs, unpaired = [], {"a": 0, "b": 0}
    for k in set(groups[0]) | set(groups[1]):
        la, lb = groups[0].get(k, []), groups[1].get(k, [])
        for i in range(max(len(la), len(lb))):
            if i < len(la) and i < len(lb):
                pairs.append((la[i], lb[i]))
            else:
                unpaired["a" if i < len(la) else "b"] += 1
    totals = {"points_a": len(sides[0]["points"]), "points_b": len(sides[1]["points"]),
              "ordinary_a": sum(len(v) for v in groups[0].values()), "ordinary_b": sum(len(v) for v in groups[1].values()),
              "paired": len(pairs), "unpaired": unpaired}
    rows = []
    for name in ("sparse", "text_lexical"):
        both = equal = 0
        for a, b in pairs:
            if a.get(name) is None or b.get(name) is None:
                continue
            both += 1
            same = a[name]["indices"] == b[name]["indices"] and np.array_equal(
                np.asarray(a[name]["values"], dtype=np.float32), np.asarray(b[name]["values"], dtype=np.float32))
            equal += same
            if not same:
                rows.append({"vector": name, "a": a["id"], "b": b["id"]})
        totals[name] = {"both_present": both, "equal": equal, "differs": both - equal,
                        "absent_a": sum(1 for a, _ in pairs if a.get(name) is None),
                        "absent_b": sum(1 for _, b in pairs if b.get(name) is None)}
    ok = bool(pairs) and not unpaired["a"] and not unpaired["b"] and all(
        totals[n]["differs"] == 0 and totals[n]["both_present"] == len(pairs) for n in ("sparse", "text_lexical"))
    json.dump({"ok": ok, "totals": totals, "differs": rows}, open(out, "w"), indent=1)
    print(json.dumps({"ok": ok, **totals}))


def cmd_encode_query(question):
    """Acceptance 4: the text sparse query vector the fork's Dealer.search sends (`encode_sparse_queries(qst)` ->
    `TokenSparseEmbeddingModel.encode_queries`), at query time's tokenizer state: no setter on the query path (N3),
    so the process default (English). Lab runtime, isolated like `encode`."""
    sys.path.insert(0, "/sidecar")
    import canonical_bootstrap as b

    b.isolate("index")
    b.load_index_modules()
    from rag.nlp import rag_tokenizer
    from rag.utils.sparse_vector import TokenSparseEmbeddingModel

    vector = plain(TokenSparseEmbeddingModel(2 ** 32).encode_queries(question)[0])
    print(json.dumps({"tokens": rag_tokenizer.tokenize(question), "nnz": len(vector["indices"])}, ensure_ascii=False))
    print("RESULT:" + json.dumps({"question": question, "tokens": rag_tokenizer.tokenize(question), "vector": vector,
                                  "probe 'Kinder Ergebnisse'": rag_tokenizer.tokenize("Kinder Ergebnisse")},
                                 ensure_ascii=False))


def cmd_sparseleg(url, collection, query_path, out, *kb_ids):
    """Acceptance 4: the hybrid query's sparse prefetch alone (qdrant_conn._query_points_hybrid: `using: sparse`,
    the fork's filter on kb_id and available_int, limit = knn_top_k 1024), per dataset. Read-only."""
    vector = json.load(open(query_path))["vector"]
    report = {}
    for kb in kb_ids:
        body = {"query": {"indices": vector["indices"], "values": vector["values"]}, "using": "sparse", "limit": 1024,
                "with_payload": ["id", "doc_id", "chunk_order_int", "toc_kwd"],
                # _build_filter's S2 shape: kb_id MatchAny, available_int as must_not < 1, and the
                # artifact-group / navigation exclusions as IsEmpty conditions.
                "filter": {"must": [{"is_empty": {"key": "artifact_group_kind"}},
                                    {"is_empty": {"key": "navigation_kind_kwd"}},
                                    {"key": "kb_id", "match": {"any": [kb]}}],
                           "must_not": [{"key": "available_int", "range": {"lt": 1}}]}}
        req = urllib.request.Request("%s/collections/%s/points/query" % (url, collection), data=json.dumps(body).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        points = json.loads(urllib.request.urlopen(req, timeout=120).read())["result"]["points"]
        report[kb] = {"candidates": len(points), "top": [{"id": p["id"], "score": p["score"], **(p.get("payload") or {})}
                                                         for p in points[:10]],
                      "chunk_ids": [(p.get("payload") or {}).get("id") for p in points]}
        print(kb, "sparse-leg candidates:", len(points), flush=True)
    json.dump(report, open(out, "w"), indent=1)


def cmd_emptyscan(url, collection, out, *kb_ids):
    """SV-e: per dataset, how many text points carry a non-empty / empty / no `sparse` and `text_lexical` vector.
    Qdrant's `has_vector` counts an empty sparse vector as present, so the vectors are scrolled. Read-only."""
    report = {}
    for kb in kb_ids:
        counts = {"points": 0, "toc": 0}
        for name in ("sparse", "text_lexical"):
            counts.update({name + "_nonempty": 0, name + "_empty": 0, name + "_absent": 0})
        offset = None
        while True:
            body = {"filter": {"must": [{"key": "kb_id", "match": {"value": kb}}]}, "limit": 2000,
                    "with_payload": ["toc_kwd"], "with_vector": ["sparse", "text_lexical"]}
            if offset is not None:
                body["offset"] = offset
            req = urllib.request.Request("%s/collections/%s/points/scroll" % (url, collection), data=json.dumps(body).encode(),
                                         method="POST", headers={"Content-Type": "application/json"})
            result = json.loads(urllib.request.urlopen(req, timeout=600).read())["result"]
            for p in result["points"]:
                counts["points"] += 1
                counts["toc"] += (p.get("payload") or {}).get("toc_kwd") == "toc"
                vectors = p.get("vector") or {}
                for name in ("sparse", "text_lexical"):
                    v = vectors.get(name)
                    counts[name + ("_absent" if v is None else "_nonempty" if v["indices"] else "_empty")] += 1
            offset = result.get("next_page_offset")
            if offset is None:
                break
        report[kb] = counts
        print(kb, json.dumps(counts), flush=True)
    json.dump({"collection": collection, "datasets": report}, open(out, "w"), indent=1)


if __name__ == "__main__":
    command, args = sys.argv[1], sys.argv[2:]
    {"fetch": cmd_fetch, "encode": cmd_encode, "forkverify": cmd_forkverify, "pair": cmd_pair,
     "emptyscan": cmd_emptyscan, "encode-query": cmd_encode_query, "sparseleg": cmd_sparseleg}[command](*args)
