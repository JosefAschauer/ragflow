# Review r1: re-vendor r34 step 3a diff (0b8016c4c..bb6657acc), TIER complex
Codex gpt-6-astra launched in background (/tmp/ragflow-go-codex-review-r34s3a.out); own review in parallel.

## Findings (incremental)
- Codex gpt-6-astra (default profile) exit 0, tree unchanged: no verified code defect; DO NOT SHIP solely on deploy readiness (gate 8 open; music replay has 0 vision_late_vectors).
- Own checks done so far, clean vs fork e2261192e: inv-176 (DatasetExtFields == _dataset_ext_fields; unknown keys refused before any write; only 2 columns reach forkExtColumns; worker ext consumed only by validateForkRequest -> Create/UpdateForkDataset; order: update after permission, create before name/tenant as fork); G1 A4 body == retrieve_vision_vectors; G2 field sets == TEXT/VISION_FILTER_INDEX_FIELDS, GET /collections/{c} admitted (ensure_filter_indexes probe); G3 == F-V-1 (_document_disabled via Go /document/status records docEnabled); G4 == server_error_response; G5/S3 == search.py:472-485; G6b order == _apply_vision_store_changes texts.
- Vendor spot-check: all 1,289 manifest files byte-equal fork e2261192e (git cat-file), 0 lab_change, 0 extra files on disk.
- Remaining q1e3 LAB/HOST mutant anchors (98) each occur exactly once in their target files.
- FORK_BASE_SHA256 = sha256(fork d0cfeec38:common/string_utils.py) = sha256(c1c88e247 blob) = old manifest fork_sha256. llm_service.py line pins 254/260/343/362/410 match the vendored file.
- S3b classifier replay histogram equals committed s3c_music_out.jsonl (112/112), 0 A4 bodies in it.

F1 Medium: 165 raw logs under revendor_r34_step3a/ are gitignored (*.log, .gitignore:79) and untracked; only 70 files committed. Evidence file cites them (gate2_host_pytest.log, gate6_*.log, g6_measure_forksettings.log, gate4/*/test_*.log, gate5 per-file logs). Precedent: step1 dir and canonical_* audits force-add logs. Fix: git add -f.
F2 Low (gate open, not a code defect): gate 8 not run; no A4 body has gone through checkNeighbourFetch outside unit pins; A4 response size vs 64 MiB cap (gateway.go:64, :306) unmeasured. Blocks deploy, not merge of code.
F3 Low: canonical_answer.error_body (canonical_answer.py:661-666) no longer guards getattr(e,"code"); a raising `code` property now escapes AnswerWorker.handle's except (:342-347) and ends the worker; fork answers Quart's 500. Regression vs old lab code, mirrors fork; edge only.
F4 Low: VG2 golden case name still says "(the fork appends the cross-document neighbour)" (golden_test.go:228, :279, gen_retrieval_goldens.py, q1_retrieval_goldens.json) while the case now pins the opposite.
F5 Low pre-existing: docs/.../s3b/zz_s3b_classify_test.go (package forkquery in a docs dir) makes `build.sh --test` all-unit report FAIL [build failed]; gate 6 "all unit" is therefore never green. Fix: build tag on the overlay file. Register, not this slice.
- G3 sidecar half verified: index mode (load_index_modules, canonical_bootstrap.py:483-505) keeps the real DocumentService class; canonical_index.py:550-570 replaces get_by_id with gateway.document_status() -> Go serveDocumentStatus stores docEnabled. Vendored _document_disabled (task_executor.py:1520-1525) reads it once before the vision inserts (:1598-1600). No sidecar cell for a disabled-document vision write (F6 Low test gap).
- Generator: _dataset_ext_fields/_auto_metadata_parser_fields/_apply_vision_store_changes/flatten_document_parser_config_ext are ast-cut from vendored files with manifest sha256 checks (gen_fork_settings_golden.py:104-135, 330-399), not retyped.
- ports_test.go -19 = only TestAudioHintOnlyWhereAParserConfigAvoidsTheLookup (ErrAudioDefaults, now golden audio cells, MG6-FSET11 killed).
- s3b overlay [build failed] pre-existing: file since 66c4076a9, package forkquery, undefined names are forkquery internals (gate6_all_unit.log:30-38).
