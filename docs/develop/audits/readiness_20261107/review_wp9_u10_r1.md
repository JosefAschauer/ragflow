Reviewer: codex gpt-6.1-sol (profile: default)  [+ in-model verification of every cited line; 2 findings added in-model]

# Review WP9 U10 r1: docs/develop/audits/readiness_20261107/wp9_u10_abstain_enumeration.md (commit 93c52f106)

## Impact checked
- CodeGraph initialized in both repos (Codex used explore/node/impact/callers/callees, `--path /home/jo/rf/ragflow_p1` for the fork; Serena unavailable to Codex, callback assignments read directly).
- In-model `codegraph callers`: documentPointIDs (Enrich :246/:267 + test), Store.ObjectInventory (Enrich), parseGeneration (parseOutcome, Queue, LiveDocument), LiveDocument (Enrich :179 as callback + 2 tests), serveEnrichmentDocument (serveEnrichment), dryRunReads (dryRunRead), Image2TextConfig (Enrich wrapper + tests), ChatEndpoint (admitModels, Enrich :132), serveObjectGet (ServeHTTP), DocumentDAO.ListByKBIDWithOptions (ListByKBID + 5 dao tests).
- Sidecar installers read in full: install_adapters (canonical_index.py:532-580), EnrichRun.install (CE:650-665), check_inputs (CE:158-185), vlm_lookup (CE:404-440), EnrichStorage (CE:530-566), DocumentAdapter.get_by_id (CE:348-359), dry_run dispatch (CE:729 check_inputs, CE:749-750 dry_run).
- Tree untouched by Codex (`git status --short` unchanged).

## Findings

| # | Severity | File:Line (doc) | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | :84-88 (S7), :119 (E4), :210-212 (Dec 2) | "No Go document listing with the fork's DONE predicate" is false: `DocumentDAO.ListByKBIDWithOptions` (internal/dao/document.go:188-235) with `RunStatuses` (:124, filter :316-317) is the Go port of `get_list`: INNER JOIN file2document/file (:202-203), LEFT JOIN user_canvas (:204), order create_time desc, latest ingestion_task (:150-162). Its status expr (:164-179) reads `document.run` ('3'→COMPLETED) at runtime when the column exists (`HasColumn`), else ingestion_task.status; pinned by TestDocumentListFallsBackToReadOnlyLegacyRun. Also answers the "Not verified" bullet on the run column (:247-248). | E4: name this symbol as the existing counterpart; S7: entity has no field, but the DAO reads the column; Dec 2: list it as a candidate predicate beside `current()` (they differ: no progress==1, no generation). | VERIFIED |
| 2 | Medium | :52-60 (S3), :149 (A13), :189 (F4), :233-234 (Dec 12) | "lane_off only via vlm_unresolvable" is wrong. Other lab producers: (a) empty/whitespace `--model` → `None` before any lookup (AE:1031-1033); (b) any `Exception` in LLMBundle construction or `load_prompt` inside AE:1034-1044, e.g. factory not in `CvModel` → `model_instance` returns None (vendor tenant_llm_service.py:310-312) → `assert self.mdl` (:717) → caught → lane_off; Go `Image2TextConfig` does not check CvModel membership (Codex, SUSPECTED for the Go side). Conversely, under `vlm_unresolvable` a model id ≠ picker raises SideEffectDenied (CE:421-422), so that path gives lane_off only when `--model` == the picker. | Restate S3/F4 lab column and Dec 12 with all producers and the picker constraint; drop "only if Go sends vlm_unresolvable" from the pin-A4 sentence. | VERIFIED (fork + sidecar); Go-side CvModel gap SUSPECTED |
| 3 | Medium | :118 (E3), :121 (E6) | Missing sidecar adapters the scripts read even for one document: no `KnowledgebaseService.get_by_id` adapter in install_adapters (canonical_index.py:532-580) or EnrichRun.install (CE:650-665); DocumentAdapter.get_by_id returns only id/kb_id/run/process_begin_at/artifact_enrichment_version (CE:357-359), so export :71 `doc.parser_config`/`doc.name` would raise AttributeError. E3's counterpart is a Go row, not a sidecar crossing. | E3: "no adapter" for the KB service read; E6: list the missing `parser_config`/`name` fields; add both to Decisions. | VERIFIED |
| 4 | Low | :124-125 (E9, E10) | E10 "Same vendored code" misses that the Go entry fails first on a missing index: ProcessSidecar.Enrich calls documentPointIDs (enrich.go:246) → ScrollPoints (enrich.go:339-343, qdrant/storage.go:117-118) → HTTP 404 → StatusError (qdrant/connector.go:120-121); the sidecar never starts. The fork returns `[]` (AE:155-159). | E10: name the Go preflight deviation; add to U11 decisions. | VERIFIED |
| 5 | Low | :204-209 (Dec 1), :216-217 (Dec 4) | Reusing `dry_run` (Dec 1 option a) inherits `check_inputs` (CE:729 runs before the CE:749 dispatch): vision_inputs (CE:167-168), vision_model_ref/vision_sparse_refused (CE:172-181), vlm_inputs (CE:182-185), task_scope/generation (CE:121-124). The fork export has none of these gates; the doc names vlm_inputs only for the A/B (A7). | Add to Dec 1/4 that export-side request validation (which gates apply) is a decision. | VERIFIED |
| 6 | Low | :209 (Dec 1), :220 (Dec 5) | Two "choices" are already settled: design §3.8 :312-316 fixes Go holding `<id>.lock` from the prior-record read through the call(s) and the replace; :320 "Go writes S4/S5". Dec 5 "who writes the merged list back" is not open. Dec 1's lock-span question follows only from surprise 1 breaking §3.8's one-call premise; it should read as "the lock must span all N calls (D15)", not "whether". | Reword Dec 1/5 as consequences of settled D15 and the Go-writer rule. | VERIFIED (Codex rated Medium; downgraded: wording, no wrong fact) |

UNIT/VERDICT/REASON/EVIDENCE/SCOPE per finding (all UNIT = U10, VERDICT = FIX, SCOPE = enumeration doc only: rows/surprises/decisions named above; no code, no design proposals):
1. REASON E4/S7/Dec 2 deny an existing Go DONE listing. EVIDENCE internal/dao/document.go:124,164-179,188-235,316-317.
2. REASON S3 exclusivity is false both ways. EVIDENCE AE:1031-1044,1256-1258; vendor tenant_llm_service.py:310-312,716-717; CE:413-424.
3. REASON E3/E6 omit missing sidecar adapters/fields. EVIDENCE export:41,71; canonical_index.py:532-580; CE:650-665,357-359.
4. REASON missing-index gate pre-empted in Go. EVIDENCE enrich.go:246,339-343; storage.go:117-118; connector.go:120-121; AE:155-159.
5. REASON dry_run reuse carries enrich validation gates not in the fork. EVIDENCE CE:121-124,167-185,729,749-750.
6. REASON settled contracts listed as open. EVIDENCE wp9_design.md:312-316,320.

## Verified clean (surprises and spot checks)
- S1: confirmed (CE:117 scope.doc_id; enrich.go:143 + store.go:134-144 per-doc inventory; enrich.go:243-247; forkindex/enrichment.go:153-161; CE:348-350).
- S2: confirmed. SideEffectDenied(BaseException) canonical.py:42; EnrichStorage.get CE:541-543; Gateway.get_object canonical_index.py:302-306; Go 403/500 visiongateway.go:465-476; id2image except Exception (fork base64_image.py:183, lab vendor :211); AE:1091 except Exception. Outer canonical entry maps it to a failure code (canonical.py:413), i.e. the run fails, not no_crop.
- S5: confirmed for the reparse-to-zero-candidates case: export docstring :14-15 promises stale candidates are dropped, but gold:208 builds refreshed_docs from fresh records only, so gold:210-213 keeps every prior record of a document with zero fresh records. The not-DONE/deleted cases follow the merge docstring's intent (gold:200-206); they are not a defect, but they still feed stale crops to the A/B. The doc should split defect from intent.
- S11: confirmed. gold:70 sorts; AE:681-695 member_ids and crop_img_ids both in walk (reading) order; gold:187 keeps crop order; ab:45 sends canonical (sorted) ids; prompt line 6 "ordered member_ids matching the crops". The production lane is consistent (AE:684); only the A/B replay misaligns.
- S7: confirmed for the entity (no `run` column tag in internal/entity/document.go); see finding 1 for the DAO.
- S4 (AE:1260-1264, no take_call / no store), S6 (enrichment.go:348-353, :507), S8 (document_service.py:383-417, :414), S9 (llm_service.py:118, 624-663), S10 (gold:255-258; ev:127) cited lines match.
- M1/M3 (tenant_model_service.py:614-678 incl. joined tenants :648; tenant_llm_service.py:709-735 Langfuse), M6 stub (chat_stub.py:18-28; keyed match is list-equality :209, so sorted keys are required, as M6 says; ADJUDICATION_DECISIONS includes abstain :62), F2 config (fork_sidecar_config.go:30-33, 290-295), design anchors U10/U11 :364-365, Q5 wp9_enumeration.md:387.
- xxhash for candidate_key: present in the sidecar manifest (not an unlisted dependency).

## Tests touched
None (document-only commit).

## Verdict
SHIP WITH FIXES. Findings 1-3 correct factual "no adapter"/"only via" claims and add missing decisions. Findings 4-6 are Low accuracy/wording corrections. Nothing blocks U11 briefing once the 15 decisions are amended (new decision items: KB-service + document-field adapters, export request gates, Go missing-index preflight).
