"""Mutation check of the three lab fixes after Gate Q1-e3 (q1e3_prodbug_fix_plan.md v3; production bug register
PB-1..PB-3). Host tool. Three groups, each on copies (the live tree is never written; its digests are checked after):

  host  the comparison harness (q1e_prodbug.py, q1e_driver.py, q1e_common.py, q1e_data_gates.py, q1e_qdrant_proxy.py) against
        test_q1e3_prodbug.py on the system python3, with q1e2_mutation_check's run and kill rules.
  lab   the vendored fixes (rerank_model.py, search.py, synonym.py; PB-3 remedy B: qdrant_conn.py and the writers of
        text similarity vectors, fq21_remedy_b_plan.md §4; RC-13: the per-chunk fill of the dataflow executors; RC-14/RC-15/RC-17: the dataflow text shape, selector and email body) against the lab-runtime pins (test_prodbug_*.py) in the lab image (--network none, read-only mounts of a temporary copy of
        vision_sidecar/). The copy's manifest entry of the mutated file is re-recorded so lab_imports.verify passes:
        a mutant must be killed by its pin, never by the integrity check.
  go    the Go synonym lookup (the clause mutants retired with PB-3 remedy B), in the pinned offline builder: the mutated file is bound
        read-only over its path in the read-only source mount; killed only when the named test reports --- FAIL
        (a build failure is INCONCLUSIVE).

Exit 0: baselines green and every mutant killed; 1: a mutant survived; 2: a baseline not green or a result
inconclusive. Usage: python3 q1e3_prodbug_mutation_check.py host|lab|go|all [ids ...]"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HARNESS = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HARNESS)
REPO = os.path.dirname(SIDECAR)
# The lab runtime (python, site-packages, assets) mounted read-only into the throwaway container. A git worktree has
# no .runtime/: LAB_RUNTIME_VISION names the main tree's (e.g. /home/jo/rf/ragflow_go/.runtime/vision).
LAB_RUNTIME = os.environ.get("LAB_RUNTIME_VISION") or os.path.join(REPO, ".runtime", "vision")
sys.path.insert(0, HARNESS)
import q1e2_mutation_check as base  # noqa: E402

T = "test_q1e3_prodbug."
P, D, C, G, Q = "q1e_prodbug.py", "q1e_driver.py", "q1e_common.py", "q1e_data_gates.py", "q1e_qdrant_proxy.py"
A, S, RW, B = T + "Pb3GateATests.", T + "S16Tests.", T + "Pb3RowTests.", T + "Pb3GateBTests."
PX, LP, SL, DG = T + "Pb3ProxyTests.", T + "Pb3LabProxyTests.", T + "Pb3SelectionTests.", T + "Pb3DataGateTests."
HOST_FILES = {"vision_sidecar/" + n: os.path.join(SIDECAR, n) for n in (
    "test_q1e3_prodbug.py", "test_q1e_servers.py", "vendor_tool.py", "lab_imports.py",
    "vendor/rag/llm/rerank_model.py", "vendor/common/string_utils.py")}
# N8a reads the Go golden itself (one shared golden, tested on both sides)
GOLDEN = "internal/forkquery/labdata/textvectors_test.go"
HOST_FILES[GOLDEN] = os.path.join(REPO, GOLDEN)
HOST_FILES.update({"vision_sidecar/harness/" + n: os.path.join(HARNESS, n) for n in (
    P, D, C, G, "q1e_model_server.py", "q1e_qdrant_proxy.py", "q1e_prod_retrieval.py")})

HOST = [
 # ---- PB-3 remedy B, step H (fq21_remedy_b_h_design.md §4; host mutants numbered from M50)
 ("M50 gate (a) normalises a content_with_weight clause away", D,
  '    return Counter((e["method"], e["path"], e["request"]) for e in entries\n',
  '    return Counter((e["method"], e["path"], re.sub(r\',\\{"key":"content_with_weight","match":\\{"value":""\\}\\}\', '
  '"", e["request"])) for e in entries\n',
  A + "test_n1a_equal_bodies_pass_and_an_extra_must_not_member_fails"),
 ("M51 F entries are re-keyed", D,
  '        return [dict(e) for e in entries], record', '        return [dict(e, key=e["key"] + "-f") for e in entries], record',
  A + "test_n1b_f_keeps_the_lab_keys"),
 ("M52 the S16 condition 3 back to empty content", P,
  '            elif not all(isinstance(p, dict) and isinstance(p.get("payload"), dict) and unevidenced_row(p["payload"])',
  '            elif not all(isinstance(p, dict) and isinstance(p.get("payload"), dict) and '
  'p["payload"].get("content_with_weight") == ""',
  S + "test_n2a_a_markup_only_production_row_qualifies"),
 ("M53 unevidenced_row without is_chunk_row", P,
  '    return su["is_chunk_row"](payload) and not su["row_has_evidence_text"](payload)',
  '    return not su["row_has_evidence_text"](payload)', S + "test_n2b_variants_fail"),
 ("M54 a point without payload qualifies for the S16", P,
  '            elif not all(isinstance(p, dict) and isinstance(p.get("payload"), dict) and unevidenced_row(p["payload"])',
  '            elif not all(isinstance(p, dict) and (not isinstance(p.get("payload"), dict) or '
  'unevidenced_row(p["payload"]))', S + "test_n2b_variants_fail"),
 ("S16-1 the scroll filter is not bound to the triggering query", P,
  '        elif scroll_filter is None or scroll_filter != _trigger_filter(lab_seq[trigger]):',
  '        elif scroll_filter is None:', S + "test_n2b_variants_fail"),
 ("S16-2 a second scroll for one query is accepted", P,
  '        elif trigger in bound:', '        elif False:', S + "test_n2b_variants_fail"),
 ("S16-3 the S16 stays in the multiset for positional pairing", D,
  '    s16_rows, lab_idx = pb.pb3_s16(lab_seq, prod_seq, lab_idx)',
  '    s16_rows, _ = pb.pb3_s16(lab_seq, prod_seq, lab_idx)',
  S + "test_n2a_a_bound_lab_only_document_scroll_is_downstream " + S + "test_n2a_the_scroll_leaves_before_positional_pairing"),
 ("S16-4 the lab answer is not required to be empty", P,
  '        elif answer_points(lab_seq[trigger]) != []:', '        elif False:', S + "test_n2b_variants_fail"),
 ("AGG an S16 pair is not counted as downstream", D,
  '    elif pairs and all(p["attribution"] in ("downstream", "downstream_pb3_s16") for p in pairs):',
  '    elif pairs and all(p["attribution"] == "downstream" for p in pairs):',
  S + "test_n2a_aggregation_counts_the_s16_as_downstream"),
 ("V3-1 the S16 count flag is labelled a body difference", D,
  '            out.append(dict(f, label="pb3_s16"))', '            out.append(dict(f, label="body_difference"))',
  S + "test_n2a_aggregation_counts_the_s16_as_downstream"),
 ("R6-a the S16 label ignores the size of p1 - p2", D,
  '                0 < f.get("p1", 0) - f.get("p2", 0) <= s16[f.get("key")]:',
  '                f.get("p1", 0) > f.get("p2", 0):', S + "test_n2a_aggregation_counts_the_s16_as_downstream"),
 ("F2-M the attributed S16 path explains other scrolls as a body difference", D,
  '                 if p.get("attribution") != "downstream_pb3_s16"} | \\',
  '                 } | \\', S + "test_n2a_aggregation_counts_the_s16_as_downstream"),
 ("M55 R2 skipped", P, '        if rec and rec["lab_unevidenced"]:', '        if False:',
  RW + "test_n3c_a_lab_answer_holding_such_a_row_fails"),
 ("M56 R2 by payload only", P,
  '        if str(p.get("id")) in ids or (isinstance(payload, dict) and unevidenced_row(payload)):',
  '        if isinstance(payload, dict) and unevidenced_row(payload):',
  RW + "test_n3c_a_lab_answer_holding_such_a_row_fails"),
 ("M57 R4 skipped", P, '    elif r4["problems"]:', '    elif False:', RW + "test_n3d_r4_recomputes_every_forwarded_body"),
 ("M58 R4 reads the audit note instead of the stored bytes", P,
  '            if sent != qp.exact_body(body):',
  '            if (side == "prod" and not (e.get("pb3_exclusion") or {}).get("nodes")) or '
  '(side == "lab" and sent != qp.exact_body(body)):',
  RW + "test_n3g_a_correct_clause_plus_another_change_fails"),
 ("M83 R1 skipped", P, '    if not p4_record["text_queries_equal"]:', '    if False:',
  RW + "test_n3_r1_different_p4_text_bodies_fail"),
 ("M85 unexercised when only the lab has no text query", P,
  '    if not p4_record or not (p4_record.get("text_queries") or p4_record.get("prod_text_queries")):',
  '    if not p4_record or not p4_record.get("text_queries"):', RW + "test_n3f_no_p4_text_query_is_unexercised"),
 ("M86 the boundary rule on any gate", D,
  'boundary == "last_run_at_limit" and stage["gate"] == "b" and', 'boundary == "last_run_at_limit" and',
  B + "test_n5d_the_boundary_rule"),
 ("M59 the lab vector check skipped", G, '            if v["lab"].get("sel_" + n) != 0:', '            if False:',
  DG + "test_n4b_a_selected_row_with_a_vector_or_a_count_off_stops"),
 ("M60 N3 problems ignored", G, '        if n3[side]:', '        if False:', DG + "test_n4d_n3_failures_stop"),
 ("M61 N3 skips the evidence digest", G, '            elif pb.evidence_sha256(payload) != row["evidence_sha256"]:',
  '            elif False:', DG + "test_n4d_n3_failures_stop"),
 ("M62 the per-phase pb3 counts are not compared before and after", G,
  '        for key in ("counters", "universe", "graph", "pb3"):', '        for key in ("counters", "universe", "graph"):',
  DG + "test_n4e_a_per_phase_change_is_reported"),
 ("M63 a side compared by count only", G, '            if have != want:', '            if len(have) != len(want):',
  DG + "test_n4c_set_differences_stop"),
 ("M77 a non-list question_kwd does not stop", G, '            if v["bad_questions"]:', '            if False:',
  DG + "test_n4f_a_question_kwd_that_is_no_list_stops"),
 ("M64 a text_dense difference passes", D,
  '            row.update(outcome="failed", reason="ids or scores differ")',
  '            row.update(outcome="passed" if stage["stage"] == "text_dense" else "failed", reason="ids or scores differ")',
  B + "test_n5a_text_dense_needs_exact_ids_and_scores"),
 ("M65 text_sparse gated", D, 'STAGE_GATES = {"text_dense": "b", "text_sparse": "drift",',
  'STAGE_GATES = {"text_dense": "b", "text_sparse": "b",', B + "test_n5b_routing"),
 ("M78 the boundary rule without the limit check", D,
  '    if not isinstance(limit, int) or isinstance(limit, bool) or len(pa) != limit or len(pb) != limit or not pa:',
  '    if not pa:', B + "test_n5d_the_boundary_rule"),
 ("M79 the boundary rule on any run", D,
  '    if len(ra) != len(rb) or tie_order_equal(pa[:ra[-1][1]], pb[:rb[-1][1]]) is None:',
  '    if len(ra) != len(rb):', B + "test_n5d_the_boundary_rule"),
 ("M66 the exclusion applied without pb3 in the mode", Q, '    if (cfg or {}).get("pb3"):',
  '    if selection is not None:', PX + "test_n7b_keys_stay_the_untouched_bodys"),
 ("M67 the proxy keys the transformed body", C,
  '        canonical = canonical_body(raw)\n        key =',
  '        canonical = canonical_body((self.transform(method, path, raw, cfg)[0] if cfg["exact"] and self.transform '
  'else None) or raw)\n        key =', PX + "test_n7b_keys_stay_the_untouched_bodys"),
 ("M68 the clause on the top-level filter", P, '        if node.get("using") == "dense":',
  '        if node is out or node.get("using") == "dense":',
  PX + "test_n7e_a_fusion_body_touches_only_the_dense_prefetch_and_s14_gets_it"),
 ("M69 the using check dropped", P, '        if node.get("using") == "dense":', '        if node.get("using"):',
  PX + "test_n7g_other_bodies_are_untouched"),
 ("M70 the collection check dropped", P,
  '    if not m or not text_collection(m.group(1)) or not isinstance(body, dict):',
  '    if not m or not isinstance(body, dict):', PX + "test_n7g_other_bodies_are_untouched"),
 ("M71 the clause merged into the universe has_id", P,
  '            flt["must_not"] = list(flt.get("must_not") or []) + [{"has_id": list(ids)}]',
  '            flt["must_not"] = [dict(c, has_id=list(c["has_id"]) + list(ids)) if "has_id" in c else c for c in '
  'flt.get("must_not") or []] if any("has_id" in c for c in flt.get("must_not") or []) else '
  'list(flt.get("must_not") or []) + [{"has_id": list(ids)}]', PX + "test_n7a_the_clause_goes_into_the_leafs_own_must_not"),
 ("M80 the exclusion scoped to the datasets the body names", Q,
  '        body, nodes = pb.pb3_exclusion(path, body, selection["ids"])',
  '        body, nodes = pb.pb3_exclusion(path, body, [i for k, v in sorted(selection["by_kb"].items()) '
  'if k in raw.decode("utf-8") for i in v])', PX + "test_n7c_every_kb_scope_gets_the_whole_selection"),
 ("M72 canonical without sort_keys", P,
  '    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))',
  '    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))',
  SL + "test_n8a_the_digests_reproduce_the_go_golden"),
 ("M73 the evidence field order changed", P,
  '    return hashlib.sha256(canonical([payload.get("question_kwd"), payload.get("content_with_weight"),',
  '    return hashlib.sha256(canonical([payload.get("content_with_weight"), payload.get("question_kwd"),',
  SL + "test_n8a_the_digests_reproduce_the_go_golden"),
 ("M74 the selection self-digest not verified", P, '    if selection_sha256(rows, source["sha256"]) != doc["sha256"]:',
  '    if False:', SL + "test_n8b_a_bad_selection_refuses"),
 ("M81 the predicate digest omits the globals", P,
  '        todo.extend(sorted(_free_names(node)) if not isinstance(node, (ast.Import, ast.ImportFrom)) else [])',
  '        todo.extend([])', SL + "test_n8c_the_predicate_digest_follows_the_predicate_only"),
 ("M82 the predicate digest over the whole file", P,
  '    return hashlib.sha256(canonical(closure).encode("utf-8")).hexdigest()',
  '    return hashlib.sha256(source.encode("utf-8")).hexdigest()',
  SL + "test_n8c_the_predicate_digest_follows_the_predicate_only"),
 ("M84 a gone row tagged edited", G, '        elif sid in missing:', '        elif False:',
  SL + "test_n8d_a_derived_selection_is_the_q6_schema_with_its_causes"),
 ("M75 pb3 accepted without a loaded selection", C, '        if cfg.get("pb3") and not pb3_loaded:', '        if False:',
  LP + "test_n9a_a_proxy_without_a_selection_refuses_pb3"),
 ("M75b pb3 accepted outside qdrant record exact", C,
  '        if cfg.get("pb3") and (name != "qdrant" or mode != "record" or not cfg.get("exact")):', '        if False:',
  PX + "test_n9b_pb3_is_only_for_qdrant_record_with_exact"),
 ("M76 P3 sets pb3 on the lab proxy", D,
  '    return ({"proxy": {"qdrant": {"mode": "record", "write": block_store(block, "XL"), "exact": True}}},',
  '    return ({"proxy": {"qdrant": {"mode": "record", "write": block_store(block, "XL"), "exact": True, "pb3": True}}},',
  LP + "test_n9d_p3_sets_pb3_only_on_production"),
 ("FT1 the transform keys the untouched body", C,
  '                key = request_key(endpoint, method, path, query, canonical)\n                fq19 = dict(record',
  '                fq19 = dict(record', T + "Fq19ReplayTests.test_the_transformed_body_is_the_key_and_the_audit_is_served"),
 ("FT2 an image at exactly the bound is removed", C,
  '            if ratio > FQ19_BOUND:', '            if ratio >= FQ19_BOUND:',
  T + "Fq19TransformTests.test_only_images_over_the_bound_are_removed"),
 ("FT3 a refused image without text keeps its document", C,
  '        if len(new_parts) != len(parts) and all(', '        if len(new_parts) < 0 and all(',
  T + "Fq19TransformTests.test_a_refused_image_without_text_drops_the_document_and_maps_indices"),
 ("FT4 fq19 is accepted on any class and mode", C,
  '        if cfg.get("fq19") and (mode != "replay" or name != "rerank"):',
  '        if cfg.get("fq19") and mode not in MODES:', T + "Fq19TransformTests.test_fq19_is_only_for_rerank_replay"),
 ("FT5 the JPEG height and width are swapped", C,
  '            return int.from_bytes(blob[i + 7:i + 9], "big"), int.from_bytes(blob[i + 5:i + 7], "big")',
  '            return int.from_bytes(blob[i + 5:i + 7], "big"), int.from_bytes(blob[i + 7:i + 9], "big")',
  T + "Fq19TransformTests.test_image_sizes_come_from_the_header"),
 ("EX1 the P2 exemption does not look at R's request", P,
  '    return QWEN2VL_400 in body and bool(over_bound_images(_raw(entry, "request_raw")))',
  '    return QWEN2VL_400 in body', T + "Fq19RowTests.test_the_p2_exemption_is_judged_on_r_alone"),
 ("EX2 one R entry discounts every 400 occurrence", D,
  '            hit = next((a for a in allowed if a not in used and item ==',
  '            hit = next((a for a in allowed if item ==',
  T + "Fq19RowTests.test_apply_exemption_discounts_one_occurrence_per_qualifying_entry"),
 ("R19-1 a no-OCR refusal is judged like the others", P,
  '        if audit.get("dropped_by_lab"):', '        if False:', T + "Fq19RowTests.test_rows"),
 ("R19-2 the lab's missing images are not compared with the removed ones", P,
  '        if s_lab != removed or not all(r["ratio"] > qc.FQ19_BOUND for r in audit["removed"]):',
  '        if not all(r["ratio"] > qc.FQ19_BOUND for r in audit["removed"]):', T + "Fq19RowTests.test_rows"),
 ("R19-3 the P4 answers are not required equal", P,
  '    if any(v != "passed" for v in parts.values()):', '    if False:', T + "Fq19RowTests.test_rows"),
 ("R19-4 an upstream answer counts as a replayed one", P,
  '        if not 200 <= int(a.get("status") or 0) < 300 or not str(a.get("source", "")).startswith("replay:"):',
  '        if not 200 <= int(a.get("status") or 0) < 300:', T + "Fq19RowTests.test_rows"),
 ("VERD an incomparable case reads as asserted", D,
  '    for outcome in ("failed", "incomparable", "asserted_deviation", "passed"):',
  '    for outcome in ("failed", "asserted_deviation", "incomparable", "passed"):',
  T + "Fq19RowTests.test_an_incomparable_case_counts_against_the_verdict"),
 ("Z7 fq20_row skips the content check", P,
  '            return dict(row, outcome="failed", chunk=i, reason="the differing chunk\'s id or content differs")',
  '            pass', T + "Fq20RowTests.test_f20_3_a_content_difference_fails"),
 ("Z8 fq20_row passes on the diagnostics", P,
  '        if got.get("lab") != a.get("highlight") or got.get("prod") != b.get("highlight"):',
  '        if not rec.get("diagnostics"):',
  T + "Fq20RowTests.test_f20_2_an_unexplained_difference_fails " + T + "Fq20RowTests.test_f20_6_diagnostics_alone_never_pass"),
 ("Z9 fq20_row skips the seed-probe check", P,
  '    if not rec.get("seed_probe_ok"):', '    if False:', T + "Fq20RowTests.test_f20_4_a_seed_probe_mismatch_fails"),
 ("Z10 fq20_row admits a non-highlight difference", P,
  '    if not diffs or not all(re.fullmatch(r"chunks\\[\\d+\\]\\.highlight", f) for f in fields):',
  '    if not diffs:', T + "Fq20RowTests.test_f20_5_a_non_highlight_difference_fails"),
 ("O1 the production harness mounts the live sidecar", D,
  '        tree = self.sidecar or SIDECAR_DIR', '        tree = SIDECAR_DIR',
  T + "OracleTests.test_the_production_harness_mounts_the_oracle_with_the_seed"),
 ("O2 the fork blob's digest is not checked", P,
  '        if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == sha256:',
  '        if blob.returncode == 0:', T + "OracleTests.test_a_missing_fork_blob_refuses"),
 ("O3 the oracle keeps the lab manifest entries", P,
  '        oracle["files"][name] = {"bytes": len(blob), "dirty": entry.get("dirty", False),\n'
  '                                 "sha256": hashlib.sha256(blob).hexdigest()}',
  '        pass', T + "OracleTests.test_the_oracle_is_the_current_tree_with_the_fork_blobs"),
 ("O4 ignored files reach the oracle", P,
  '    for rel in files:\n',
  '    for rel in files + [os.path.relpath(p, repo) for p in __import__("glob").glob(os.path.join(repo, '
  'sidecar_rel, "**", "*.pyc"), recursive=True)]:\n',
  T + "OracleTests.test_the_oracle_is_the_current_tree_with_the_fork_blobs"),
 ("R1-a the oracle directory is keyed on the vendor manifest only", P,
  '    path = os.path.join(out_root, tree_sha256[:16])',
  '    path = os.path.join(out_root, hashlib.sha256(json.dumps(oracle["files"], sort_keys=True).encode()).hexdigest()[:16])',
  T + "OracleTests.test_a_later_edit_of_any_copied_file_is_never_served_stale"),
 ("R1-b a reused oracle directory is not checked", P,
  '    if os.path.isdir(path) and not _tree_matches(path, contents, sidecar_rel, meta):',
  '    if False:', T + "OracleTests.test_a_later_edit_of_any_copied_file_is_never_served_stale"),
 ("F1-a the oracle key covers the manifest's files only", P,
  '    meta = {k: v for k, v in oracle.items() if k != "dependencies"}\n'
  '    lines.append("manifest " + hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest())',
  '    meta = {k: v for k, v in oracle.items() if k != "dependencies"}\n'
  '    lines.append("manifest " + hashlib.sha256(json.dumps(oracle["files"], sort_keys=True).encode()).hexdigest())',
  T + "OracleTests.test_a_manifest_metadata_change_is_never_served_stale"),
 ("F1-b a reused oracle's manifest is not compared", P,
  '    return {k: v for k, v in on_disk.items() if k != "dependencies"} == meta',
  '    return True', T + "OracleTests.test_a_manifest_metadata_change_is_never_served_stale"),
 ("R4-M a split-label block reads the windowed P4", D,
  '    path = os.path.join(paths["p4_prod"], "result.p4.json")\n    return path, read_json(path, {}) or {}',
  '    path = os.path.join(os.path.dirname(paths["p4_lab"]), "result.p4.json")\n'
  '    return path, (read_json(path, {}) or {}).get("prod") or {}',
  T + "P4ResultTests.test_a_split_label_reads_the_prod_rerun"),
 ("SEED1 the hash seed is not passed to the harness", D,
  '            cmd += ["-e", "PYTHONHASHSEED=%d" % int(self.hash_seed)]', '            cmd += []',
  T + "OracleTests.test_the_production_harness_mounts_the_oracle_with_the_seed"),
 ("SEED2 the start-up record drops the seed probe", D,
  '"seed_probe": (ready or {}).get("seed_probe")}', '"seed_probe": None}',
  T + "SeedTests.test_the_startup_record_carries_the_seed_probe"),
]

RR = "test_prodbug_rerank_refusal.RerankRefusalTests."
SO = "test_prodbug_synonym_order.SynonymOrderTests."
RM, SE, SY = "rag/llm/rerank_model.py", "rag/nlp/search.py", "rag/nlp/synonym.py"
WT, QW = "test_prodbug_index_writers.", "test_prodbug_qdrant_write."
AE, SU = "rag/svr/task_executor_refactor/artifact_enrichment.py", "common/string_utils.py"
LAB = [
 ("R1 the bound refuses exactly 200", RM,
  "        if ratio > QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO:", "        if ratio >= QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO:",
  RR + "test_t2_the_contract_is_the_smart_resize_aspect_bound"),
 ("R2 the bound is 300", RM, "QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 200\n", "QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 300\n",
  RR + "test_t1_refused_images_with_text_are_scored_text_only_in_their_slots "
  + RR + "test_t2_the_contract_is_the_smart_resize_aspect_bound"),
 ("R3 the ratio is height over width", RM,
  "        ratio = max(width, height) / min(width, height)", "        ratio = height / width",
  RR + "test_t1_refused_images_with_text_are_scored_text_only_in_their_slots"),
 ("R4 a refused candidate with text loses its payload", SE,
  "                if not text and image_obj is None:\n", "                if image_obj is None and (not text or images_refused):\n",
  RR + "test_t1_refused_images_with_text_are_scored_text_only_in_their_slots"),
 ("R5 a refused candidate without text sends an empty document", SE,
  "                if not text and image_obj is None:\n", "                if not text and image_obj is None and not images_refused:\n",
  RR + "test_t6_a_refused_candidate_without_text_takes_the_no_payload_branch"),
 ("R6 the per-image refusal is logged at DEBUG", SE,
  '                        logging.warning(\n                            "Post-fusion rerank: image %s of candidate %d refused',
  '                        logging.debug(\n                            "Post-fusion rerank: image %s of candidate %d refused',
  RR + "test_t3_each_refusal_is_logged_and_counted"),
 ("R7 the summary reports no refusal", SE,
  "            images_refused,\n            refused_unscored,\n        )", "            0,\n            0,\n        )",
  RR + "test_t3_each_refusal_is_logged_and_counted"),
 ("R8 a /score HTTP error is retried", RM,
  '            logging.warning("Jina M0 /score failed: %s; body=%s", exc, body)\n            raise\n',
  '            logging.warning("Jina M0 /score failed: %s; body=%s", exc, body)\n'
  '            response = requests.post(self.score_url, headers=self.headers, json=data, timeout=60)\n',
  RR + "test_t5_a_score_400_still_raises_once"),
 ("R9 the contract applies to the hosted path", RM,
  "        if not (self.supports_multimodal() and _looks_like_local_vllm_score_endpoint(self.base_url)):",
  "        if not self.supports_multimodal():", RR + "test_t8_the_contract_applies_to_the_vllm_path_only"),
 ("R10 the refused image is still passed on", SE,
  "                        image_obj = None\n                        if not text:\n",
  "                        if not text:\n", RR + "test_t7_a_refused_image_is_closed_and_never_passed_on"),
 ("Z1 synonyms in set order (the original bug)", SY,
  '            heads = dict.fromkeys(re.sub("_", " ", syn.name().split(".")[0]) for syn in wordnet.synsets(tk))',
  '            heads = dict.fromkeys({re.sub("_", " ", syn.name().split(".")[0]) for syn in wordnet.synsets(tk)})',
  SO + "test_s1_lookup_is_the_same_under_two_hash_seeds"),
 ("Z2 synonyms sorted alphabetically", SY,
  "            wn_res = [t for t in heads if t]", "            wn_res = sorted(t for t in heads if t)",
  SO + "test_s1_lookup_is_the_same_under_two_hash_seeds " + SO + "test_s2_lookup_equals_the_wordnet_order_golden"),
 ("Z3 the token itself is kept", SY, "            heads.pop(tk, None)", "            pass",
  SO + "test_s3_the_token_is_never_returned_and_dictionary_hits_keep_file_order"),
 ("Z4 one synonym too many", SY, "            return wn_res[:topn]", "            return wn_res[:topn + 1]",
  SO + "test_s2_lookup_equals_the_wordnet_order_golden"),
 ("Z5 highlight keywords in set order (the original bug)", SE,
  "        kwds = {}\n", '        kwds = type("S", (set,), {"setdefault": set.add})()\n',
  SO + "test_s4_highlight_keywords_are_the_same_under_two_hash_seeds"),
 ("FR2 the recomputation skips remove_redundant_spaces", "harness/q1e_fq20_recompute.py",
  'remove_redundant_spaces(marks[h["_id"]]) if h["_id"] in marks', 'marks[h["_id"]] if h["_id"] in marks',
  SO + "test_s6_the_recomputation_tool_reproduces_highlights_and_checks_the_seed"),
 ("FR1 the recomputation ignores the seed probe", "harness/q1e_fq20_recompute.py",
  '            "seed_probe_ok": probe_ok and not non_english,', '            "seed_probe_ok": not non_english,',
  SO + "test_s6_the_recomputation_tool_reproduces_highlights_and_checks_the_seed"),
 # PB-3 remedy B's lab mutants M0-M41 retired at the r34 re-vendor (fork e2261192e): the vendored writers are the
 # fork's own port (109e9bfbf, inv-172), pinned by the fork's vendored tests (revendor_r34_enumeration.md §7).
 # ---- fork deviations re-vendored 2026-10-19 (fork 109e9bfbf / 462a10720; register PB-4, PB-3, PB-1)
 ("M111 a compiled row counts as a chunk row (PB-4)", SU,
  ' and not row.get("compile_kwd")', "",
  QW + "B5MakePointTests.test_pb4_compiled_rows_are_not_chunk_rows "
  + QW + "B6UpdateTests.test_pb4_wiki_page_edit_clear_refill_keeps_its_dense_vector "
  + "test_prodbug_evidence_text.EvidenceTextTests.test_pb4_a_compiled_row_is_never_a_chunk_row"),
 ("M112 rollback re-embeds the content alone", AE,
  "            derived = await recompute_embed(base, evidence=point)",
  "            derived = await recompute_embed(base)",
  WT + "B13HeadingPrefixTests.test_b13_rollback_reembeds_a_child_whose_evidence_is_its_questions_or_label "
  + WT + "B13HeadingPrefixTests.test_b13_rollback_with_questions_and_label_embeds_ingestions_text"),
 ("M113 the rollback probe drops the label", AE,
  '            temp["artifact_label"] = evidence.get("artifact_label") or ""\n', "",
  WT + "B13HeadingPrefixTests.test_b13_rollback_reembeds_a_child_whose_evidence_is_its_questions_or_label "
  + WT + "B13HeadingPrefixTests.test_b13_rollback_with_questions_and_label_embeds_ingestions_text"),
 ("M114 the rollback probe drops the questions", AE,
  '            temp["question_kwd"] = evidence.get("question_kwd") or []\n', "",
  WT + "B13HeadingPrefixTests.test_b13_rollback_reembeds_a_child_whose_evidence_is_its_questions_or_label "
  + WT + "B13HeadingPrefixTests.test_b13_rollback_with_questions_and_label_embeds_ingestions_text"),
 ("M115 the planner does not read the questions", AE,
  '    "question_kwd",\n]', "]",
  WT + "B13HeadingPrefixTests.test_b13_the_enrichment_select_fields_carry_the_questions"),
 ("M116 a failing refusal check sends the image (PB-1)", SE,
  '                        refusal = "refusal check failed: %s" % exc', "                        refusal = None",
  RR + "test_t9_a_failing_refusal_check_withholds_the_image"),
 ("M117 an image load failure is logged at DEBUG (RC-3)", SE,
  "                        logging.warning(\n"
  '                            "Post-fusion rerank: image load failed for %s (%s); falling back to text-only payload",',
  "                        logging.debug(\n"
  '                            "Post-fusion rerank: image load failed for %s (%s); falling back to text-only payload",',
  RR + "test_t10_an_image_that_cannot_be_loaded_is_logged_at_warning"),
 ("M118 a None answer of id2image is not logged (RC-3)", SE,
  "                        if image_obj is None:\n", "                        if False:\n",
  RR + "test_t10_an_image_that_cannot_be_loaded_is_logged_at_warning"),
]

NL = "internal/service/nlp/synonym.go"
GO = [
 ("Z6 the Go lookup is not in sense order", NL, "			wnRes = append(wnRes, word)\n		}\n",
  "			wnRes = append(wnRes, word)\n		}\n		for i, j := 0, len(wnRes)-1; i < j; i, j = i+1, j-1 {\n"
  "			wnRes[i], wnRes[j] = wnRes[j], wnRes[i]\n		}\n", "./internal/service/nlp/",
  "TestSynonymLookupMatchesSharedGolden"),
 ("Z6b the Go lookup keeps the synset's case", NL,
  '			word := strings.ToLower(strings.ReplaceAll(strings.Split(syn.Name, ".")[0], "_", " "))',
  '			word := strings.ReplaceAll(strings.Split(syn.Name, ".")[0], "_", " ")', "./internal/service/nlp/",
  "TestSynonymLookupMatchesSharedGolden"),
]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def tree_digest(root):
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for f in filenames:
            path = os.path.join(dirpath, f)
            out[os.path.relpath(path, root)] = sha(path)
    return out


def run_host(mutants):
    saved = sys.argv
    sys.argv = [saved[0]]
    try:
        base.MUTANTS = mutants
        return base.main()
    finally:
        sys.argv = saved


LABRUN = ("timeout {t} docker run --rm --pull never --network none --read-only --tmpfs /tmp -w /sidecar "
          "--entrypoint /lab-python/bin/python -v {s}:/sidecar:ro -v {v}/python:/lab-python:ro "
          "-v {v}/site-packages:/lab-python/lib/python3.13/site-packages:ro -v {v}/assets:/lab-assets:ro "
          "-v {s}/vendor/rag/prompts:/lab-assets/rag/prompts:ro -v {v}/rag-res:/lab-assets/rag/res:ro "
          "-v {s}/vendor/conf:/lab-assets/conf:ro -v {v}/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro "
          "-v {v}/hf-cache:/lab-hf:ro ragflow-go-lab-app:local -B -m unittest -v")


def lab_run(copy, tests):
    cmd = LABRUN.format(t=2400, s=copy, v=LAB_RUNTIME).split() + tests
    r = subprocess.run(cmd, capture_output=True, text=True)
    err = r.stderr
    ran = re.search(r"^Ran (\d+) tests? in", err, re.M)
    ran = int(ran.group(1)) if ran else None
    tail = " | ".join(l for l in err.strip().splitlines() if l.startswith(("FAILED", "OK", "Ran")))
    if r.returncode == 0 and ran == len(tests) and re.search(r"^OK\b", err, re.M) and "skipped" not in tail:
        return "GREEN", r, tail
    if r.returncode != 0 and ran == len(tests) and re.search(r"^FAILED \(", err, re.M) and \
            all(base.failed_inside(err, t) for t in tests):
        return "KILLED", r, tail
    return "INCONCLUSIVE", r, tail


def record(copy, rel):
    sys.path.insert(0, copy)
    path = os.path.join(copy, "manifest.json")
    with open(path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    blob = open(os.path.join(copy, "vendor", rel), "rb").read()
    manifest["files"][rel].update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def lab(only):
    chosen = [m for m in LAB if not only or m[0].split()[0] in only]
    live = tree_digest(SIDECAR)
    tmp = tempfile.mkdtemp(prefix="q1e3-prodbug-lab-")
    copy = os.path.join(tmp, "vision_sidecar")
    code = 0
    try:
        shutil.copytree(SIDECAR, copy, ignore=shutil.ignore_patterns("__pycache__"))
        os.chmod(tmp, 0o755)
        tests = sorted({t for m in chosen for t in m[4].split()})
        state, r, tail = lab_run(copy, tests)
        print("%-74s %s exit=%d %s" % ("LAB BASELINE (%d pinning tests)" % len(tests), state, r.returncode, tail))
        if state != "GREEN":
            print(r.stderr[-3000:])
            return 2
        manifest = open(os.path.join(copy, "manifest.json"), encoding="utf-8").read()
        for name, rel, old, new, mtests in chosen:
            vendored = not rel.startswith("harness/")
            path = os.path.join(copy, "vendor", rel) if vendored else os.path.join(copy, rel)
            source = open(path, encoding="utf-8").read()
            assert source.count(old) == 1, (name, source.count(old))
            try:
                with open(path, "w", encoding="utf-8") as stream:
                    stream.write(source.replace(old, new))
                if vendored:
                    record(copy, rel)
                state, r, tail = lab_run(copy, mtests.split())
            finally:
                with open(path, "w", encoding="utf-8") as stream:
                    stream.write(source)
                with open(os.path.join(copy, "manifest.json"), "w", encoding="utf-8") as stream:
                    stream.write(manifest)
            print("%-74s %s exit=%d %s" % (name, state, r.returncode, tail))
            if state == "GREEN":
                print("   !!! MUTANT SURVIVED")
                code = max(code, 1)
            elif state == "INCONCLUSIVE":
                print("   ??? INCONCLUSIVE:", r.stderr[-1500:])
                code = 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        changed = sorted(k for k, v in tree_digest(SIDECAR).items() if live.get(k) != v)
        changed += sorted(set(live) - set(tree_digest(SIDECAR)))
        print("live tree unchanged:", not changed, changed or "")
        if changed:
            code = 2
    print("%d lab mutants; all killed: %s" % (len(chosen), code == 0))
    return code


BUILDER = os.environ.get("Q1E_BUILDER", os.path.join(REPO, "docker", "go-lab-test.sh"))  # WORDNET_DIR set (R9)


def go_run(overlay, rel, pkg, test):
    extra = "--mount type=bind,src=%s,dst=/src/%s,readonly" % (overlay, rel) if overlay else ""
    env = dict(os.environ, BUILDER_EXTRA=extra)
    r = subprocess.run(["bash", BUILDER, pkg, "-run", "^%s$" % test, "-count=1", "-v"], capture_output=True, text=True,
                       env=env, timeout=1800)
    out = r.stdout + r.stderr
    if r.returncode == 0 and re.search(r"^--- PASS: %s " % re.escape(test), out, re.M) and \
            not re.search(r"^--- SKIP: %s " % re.escape(test), out, re.M):
        return "GREEN", out
    if r.returncode != 0 and re.search(r"^--- FAIL: %s " % re.escape(test), out, re.M):
        return "KILLED", out
    return "INCONCLUSIVE", out


def go(only):
    chosen = [m for m in GO if not only or m[0].split()[0] in only]
    live = {m[1]: sha(os.path.join(REPO, m[1])) for m in chosen}
    if not os.path.isfile(BUILDER):
        print("the offline builder wrapper %s is missing (docker/README.go-lab-build.md)" % BUILDER)
        return 2
    tmp = tempfile.mkdtemp(prefix="q1e3-prodbug-go-")
    os.chmod(tmp, 0o755)
    code = 0
    try:
        for name, rel, old, new, pkg, test in chosen:
            source = open(os.path.join(REPO, rel), encoding="utf-8").read()
            state, out = go_run(None, rel, pkg, test)
            if state != "GREEN":
                print("%-74s BASELINE %s\n%s" % (name, state, out[-2000:]))
                code = 2
                continue
            assert source.count(old) == 1, (name, source.count(old))
            overlay = os.path.join(tmp, os.path.basename(rel))
            with open(overlay, "w", encoding="utf-8") as stream:
                stream.write(source.replace(old, new))
            os.chmod(overlay, 0o644)
            state, out = go_run(overlay, rel, pkg, test)
            print("%-74s %s" % (name, state))
            if state == "GREEN":
                print("   !!! MUTANT SURVIVED")
                code = max(code, 1)
            elif state == "INCONCLUSIVE":
                print("   ??? INCONCLUSIVE:", out[-1500:])
                code = 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        changed = [rel for rel, digest in live.items() if sha(os.path.join(REPO, rel)) != digest]
        print("live tree unchanged:", not changed, changed or "")
        if changed:
            code = 2
    print("%d go mutants; all killed: %s" % (len(chosen), code == 0))
    return code


def main():
    group, only = (sys.argv[1] if len(sys.argv) > 1 else "all"), sys.argv[2:]
    codes = []
    if group in ("host", "all"):
        codes.append(run_host([m for m in HOST if not only or m[0].split()[0] in only]))
    if group in ("lab", "all"):
        codes.append(lab(only))
    if group in ("go", "all"):
        codes.append(go(only))
    return max(codes) if codes else 2


if __name__ == "__main__":
    base.FILES = HOST_FILES
    sys.exit(main())
