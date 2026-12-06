# Production bug register

Bugs found in production code (`/home/jo/rf/ragflow_p1`, vendored under `vision_sidecar/vendor/`) while porting
it to the lab. Operator rule, 2026-10-12: every such bug is fixed in the lab and recorded here, so production can be
fixed later from this list. Production itself stays read-only until the operator decides to fix it there.

**This is the central bug register (operator, 2026-10-15).** Every new production defect goes here and nowhere
else. Entries found before 2026-10-12 are in `docs/develop/audits/fork_defects_for_production.md` (frozen; its
state as of 2026-10-15 was handed to a production session). Do not add to that file.

Per entry:
- **Where:** the production path and line, and the vendored path when the code is vendored.
- **Bug:** the defect and a concrete failure scenario.
- **Evidence:** a test, log or measured run that shows it.
- **Lab fix:** the commit, the pinning test and its mutant, and the vendored-file record (manifest digest, L1 in
  `go_lab_rebase_prompt.md`) when vendored code changed.
- **Comparison:** the asserted deviation it creates in the Q1-e lab-versus-production comparison, if any. A lab fix
  makes the lab differ from production on purpose, so it is asserted there instead of being reported as a mismatch.
- **Production status:** open, or fixed with the production commit.

Production deploys (`ragflow_test` restarts by the operator; the processes run from the bind-mounted fork):
- 2026-10-19 15:21 UTC: invariants 173-186 — PB-1..PB-4, RC-1..RC-3, RC-13..RC-18. The PB-3 text-vector
  migration ran the same day (5,424 points).
- 2026-10-21 06:44 UTC: fork `633103494` — RC-22, RC-23, PB-5, the provider-error-body candidate (invariant 188)
  and the tools-path empty answer. No errors logged since the restart (read-only check, 2026-10-21).
- 2026-10-22 14:55 UTC: fork `f65316eb6` — RC-24 (invariant 189, with the LLMBundle span fix) and RC-25 (invariant
  190). No errors logged since the restart (read-only check, 2026-10-22).
- 2026-10-23 11:22 UTC: fork `854b8510c` — RC-26 (invariant 191; invariant 192 was already live through
  `web/dist`). No errors logged since the restart (read-only check, 2026-10-23).
- 2026-10-23 14:42 UTC: fork `efd98f259`: RC-6 and RC-5 (invariant 193). No errors logged since the restart. A dry
  run of the deletion-marker point on the live connection gives a zero vector, where before it was refused
  (read-only, 2026-10-23).

## Lab triage 2026-12-01 (classes A-D, operator 2026-12-01)

Lab-only classification of every entry below, valid until go-live (memory `feedback_lab_triage_classes.md`). It
does not change any production status.
- Audit: `audits/register_triage_20261201/` (README, `table.md` with per-entry evidence and triggers, two sol
  review rounds).
- Where an entry's own lab line disagrees with this section, this section wins until the entry is next edited.
- Classes:
  - **A:** fix before go-live.
  - **B:** fixed inside the named go-live package.
  - **C:** after go-live, or when its trigger fires.
  - **D:** closed for the lab, with reach evidence.

Tally: every record, 447 (RC-1..432 with 232a/b, PB-1..5, the 8 candidates), one current state each, recounted on
2026-12-04 (`audits/register_recount_20261204/`: `recount.py` and its per-id `classes.tsv`). The pass classified
the first 392; the C and D lists below cover only those. Registered after the pass, classified in their own entries: RC-378, RC-379, RC-380 (all C, 2026-12-01), RC-381
and RC-382 (both C, 2026-12-02), RC-383 (B, P-PARSERS, 2026-12-02), RC-384, RC-385, RC-386 (all C, 2026-12-02,
relayed by the prod session), RC-387, RC-388, RC-389 (all C, 2026-12-02, P-PARSERS T1), RC-390, RC-391, RC-392,
RC-393, RC-394 (all C, 2026-12-03, relayed by the prod session), RC-395, RC-396 (both C, 2026-12-03, P-PARSERS
T2 sol r1), RC-397, RC-398 (both C, 2026-12-03, P-PARSERS T2 review r2), RC-399 to RC-404 (all C, 2026-12-03, relayed by the
prod session from the RC-394 enumeration), RC-405 (C, 2026-12-03, relayed by the prod session from the RC-389 sol
r2), RC-406 (C) and RC-407 (D) (2026-12-03, relayed by the prod session from the RC-389 unit), RC-408 (C, 2026-12-03,
relayed by the prod session from the RC-344 enumeration), RC-409 (C, 2026-12-04, relayed by the prod session from the
RC-408 enumeration), RC-410 (C, 2026-12-04, P-PARSERS T2 oracle O3), RC-411 (B, P-PARSERS, 2026-12-04, RC-408 lab
design sol r1; provisional, see the entry), RC-412 (C) and RC-413 (C) (2026-12-04, RC-408 lab diff review and
implementation), RC-414 (C) and RC-415 (D) (2026-12-04, relayed by the prod session from the RC-410 design; lab
class settled by the RC-410 lab reach re-check), RC-416 (C, provisional, 2026-12-04, RC-410 lab reach re-check), RC-417 (UNSETTLED; A after its
control parse and prod's probe the same day) and RC-418 (C, provisional) (2026-12-04, RC-408 runtime check), RC-419 (C, 2026-12-04,
RC-417 control parse), RC-420 (C) and RC-421 (C) (2026-12-04, relayed by the prod session from its RC-417 probe),
RC-422 (D; its under-delete twin goes with RC-416) and RC-423 (C, provisional) (2026-12-04, relayed by the prod
session from its RC-410 U6 enumeration), RC-424 (C, 2026-12-04, RC-411 enumeration census), RC-425 (D, fork twin of RC-418) and
RC-426 (C) (2026-12-04, RC-411 result review and the Go connector check), RC-427 (D, 2026-12-04, relayed by the
prod session from its RC-410 U6 review), RC-428 (C, 2026-12-04, RC-411 enumeration), RC-429 and RC-430 (both C,
provisional, 2026-12-04, relayed by the prod session from its RC-410 U6 enumeration §F1), RC-431 (C) and RC-432
(C, provisional) (2026-12-04, RC-429/430 reach review), RC-433 (C) and RC-434 (D) (2026-12-04, relayed by the prod
session from its aftermath P1 fix), RC-435 (D), RC-436 (C), RC-437 (C, provisional) and RC-438 (D) (2026-12-04, relayed by the
prod session from its invariant 303 unit; citations corrected after the sol review, classes unchanged), RC-439 (D)
(2026-12-04, relayed by the prod session after its RC-434 fix), RC-440 (D) and RC-441 (D) (2026-12-04, relayed by the
prod session from its invariant 305 unit, the RC-438 split), RC-442 (D) and RC-443 (D) (2026-12-04, relayed by the
prod session from its cancel scan), RC-444 (D) and RC-445 (D) (2026-12-04, relayed by the prod session from its
RC-439 fix), RC-446 to RC-452 (all D; RC-450 (b) carries a Go-twin residual, C, Low) (2026-12-04, relayed by the
prod session from its RC-442 plan r3), RC-453 (D, 2026-12-04, relayed by the prod session: sweep-only test failures), RC-454 (D, 2026-12-04, relayed by
the prod session: stale stubs in three `--noconftest` route unit files), RC-455 to RC-457 (all D, 2026-12-04,
leads relayed by the prod session from its RC-443 plan r2; its "new candidate" there is RC-141, updated), RC-458 (C, confirmed by the operator 2026-12-05: the vendored answer-path metadata reads are reached; Go residual
C, Low; 2026-12-04, relayed by the prod session from the r2 reviews of its RC-443 plan), RC-459 (D, 2026-12-04,
relayed by the prod session from its RC-445 reviews), RC-460 and RC-461 (both D, provisional; 2026-12-05, Neon's
pre-existing notes from prod's RC-443 diff review, numbered at prod's request; both settled D and prod-fixed
2026-12-05), RC-462 (D, `clear_wiki` deletes a source row whose repair failed) and RC-463 (D, skill clustering
blocks the event loop) (2026-12-05, relayed by the prod session from its RC-460/461 work), RC-464 to RC-469 (all D,
2026-12-05, relayed by the prod session from its RC-462 work: five `clear_wiki` follow-ups and one prod test
harness), RC-470 to RC-472 (all D, 2026-12-05, relayed by the prod session from its RC-464 enumeration: GraphRAG
graph replace, wiki REDUCE cache, rerun task-row order), RC-473 and RC-474 (both D, 2026-12-05, from the sol
review of the same enumeration: artifact GC vision orphans, wiki incremental duplicates), RC-475 (D, 2026-12-05,
the ES-to-OceanBase migrator's checkpoint overwrite, from the lab's 12-04 audit cleanup), RC-476 (D, 2026-12-05,
relayed by prod: a gaussdb table-chunk test's stale `db_models` stub), RC-477 and RC-478 (both C, 2026-12-05,
relayed by prod from its RC-417 work: residual sideways false fires, and dpi parity of the sideways decision),
RC-479 (C; its delete half B in P-RC267, 2026-12-05).

Registered 2026-12-05, from prod's C3 and C3-F5 work (relayed) and the lab's twin audits
(`audits/register_c3_relay_20261205/`):
- **A, provisional:** RC-489, the lab-reached enrichment GC loss.
- **C:**
  - RC-490;
  - RC-493 to RC-495, all lab Go: purge before the row reset, broker delivery exhaustion, storage-probe swallows.
- **D:**
  - RC-480, with a C3-F2 Go residual (C);
  - RC-481, with an upstream-dataset Go residual (C, provisional);
  - RC-482 (provisional);
  - RC-483 to RC-486;
  - RC-487, with a Go residual for (ii) (C);
  - RC-488, except unit G (C), F45 (RC-489) and F72/F73 (RC-490); units E, F and G2 are provisional;
  - RC-491 (provisional) and RC-492;
  - RC-496 (registered later the same day from prod's C3-F5 U3 relay: the image scan stops at an image-free page).
- Registered 2026-12-06:
  - RC-497 (C): the lab e2e test's store constructor arity, found by P-RC267 U2's all-tags check.
  - RC-498 (C), RC-499 (C) and RC-500 (D), relayed by prod from its C3-F5 U4 work:
    - RC-498: a vision error in the enrichment GC loses the removed set, so the member stamps are never cleared.
    - RC-499: a swallowed wiki page-history delete. In Go the history is never deleted, so this is a parity decision.
    - RC-500: wiki reset marker orphans; no Go twin.
  - Wiki twin check: `audits/register_c3f5_u4_relay_20261206/wiki_twin.md`.
  - RC-501 (C), RC-502 (C) and RC-503 (C), relayed by prod from its C3-F5 U6 work:
    - RC-501: the Infinity search swallows `get_table` errors;
    - RC-502: ES/OpenSearch ignore `_shards.failed`;
    - RC-503: Qdrant offset paging skips a row under deletes. It was settled as C on 2026-12-06, once the
      `ChunkStore.list` offset callers were listed (`rc503_offset_callers.md`).
  - Store twin check: `audits/register_c3f5_u4_relay_20261206/u6_store_twin.md`.
  - RC-504, RC-505 and RC-506 (all D) and RC-507, relayed by prod from its C3-F5 U5s storage survey:
    - RC-504: Azure SPN `obj_exist` is always False;
    - RC-505: encrypted storage falls back to plain storage;
    - RC-506: the audit script's `filename=` TypeError reads as missing;
    - RC-507: MinIO reads a missing bucket as a missing object. Its Python part is D. Its Go twin was **A,
      provisional**: Go `ObjExist` reads any stat error as absent, so a store blip overwrites another document's
      source on upload, and replaces or removes a chunk image.
      - The A part was FIXED in the lab on 2026-12-06 and deployed there the same day (merge `1c6a6d7bd`, L104;
        binary `4c606ffb`).
      - Its remainder stays open as C, provisional: `Remove` and `NoSuchBucket`, and `ObjectSize`/`Stat`. The rest
        of the `PurgeDocument` body was not read.
  - Storage twin check: `audits/register_c3f5_u4_relay_20261206/u5s_storage_twin.md`.
  - RC-508 (D for the vendored routes; its Go twin is RC-507's Go half, fixed in the lab on 2026-12-06): prod's upload and move placement probes overwrite an
    occupied key on a store error.
  - RC-509 (D): prod's post-chunking loaders keep `index_exist`; the lab does not reach them.
  - RC-510 (C, settled on 2026-12-06 by the lead's trace; folded into the RC-507 Go unit): Go
    `documentMetadataExists` read a lookup error as "absent". That skipped the metadata replacement-lease check, so a
    writer without a lease could clobber a newer record. FIXED in the lab on 2026-12-06 and not deployed (merge
    `1c6a6d7bd`).
  - RC-511 (C, provisional; found by the RC-507 design review on 2026-12-06): a failed `clearParseResults`
    loses the document's knowledge-product deletion event on retry. The RC-507 merge widened its trigger.
  - RC-512 to RC-520 (all D, provisional), relayed by prod from its RC-472 implementation (`f406f5400`, not live),
    with extensions of RC-486 and RC-487 and the lab's Go twin check of the swap (none; RC-472).
  - The state tally below is still stale; it does not count these twenty-four.
- RC-472 was widened the same day. Its widening is D, provisional, with an imported-document Go residual.
- A sol r1 review (`audits/register_c3_relay_20261205/register_c3_sol_r1.md`) answered REVISE; its findings were
  applied before the commit.
Prod fixed RC-141 and RC-443 (`4f3484646`), RC-444
(`451bec620`) and RC-445 (`b2c5cd224`) on 2026-12-04, and RC-442 went live; prod fixed RC-459 (`78e44c1e5`), RC-460
(`a493df5bb`), RC-461 (`72fd31141`), RC-462 (`564fd9a15`) and RC-469 (`404f33dd4`, test only) on 2026-12-05 (RC-460/461 not live until the
executors restart, RC-462 until the API server restarts); lab classes unchanged.
RC-429 moved C → D on 2026-12-04 (`audits/rc429_430_reach_20261204/`: gateway guards, no canonical caller); RC-430
stays C, provisional, now with a named lab residual (the insert against the status toggle, see the entry).
RC-418 stays C, now settled (2026-12-04): the RC-411 enumeration located its mechanism, and the census gives its
path no use (see the entry).
RC-410 moved C → A on 2026-12-04 (vision page points reach the lab; see the entry). RC-344 moved C → B on 2026-12-03 (P-PARSERS) and B → DONE
on 2026-12-04 (lab sidecar twin deployed); RC-408 moved C → B and B → DONE on 2026-12-04 (lab merge `a481822de`; its fork-side runtime check passed the
same day on a second fixture that the RC-417 detector leaves upright, see the entry); RC-417 moved UNSETTLED → A (provisional) on 2026-12-04. RC-103
moved A → D on 2026-12-01 (see the entry). RC-157 (A) and RC-139 (B) moved to
DONE in the lab on 2026-12-01: both were fixed and deployed with Go binary `23c090b5`. The tally includes every move.

| State | Count |
|---|---|
| DONE in the lab | 171 |
| A | 2 |
| B | 10 |
| C | 166 |
| D | 100 |
| UNSETTLED | 2 |
| parent, class follows its children | 2 |
| **all records** | **453** |

- **A:** RC-410 (C → A on 2026-12-04): vision page points take the completion order of the vendored `docs` list.
  The fix re-vendors prod `5166002f3` before go-live ingest and Phase 8 (see the entry).
  RC-417 (UNSETTLED → A, 2026-12-04): the fork's sideways detector turns an upright page with one narrow
  text column 90°, and the parse silently loses most of its text. Prod confirmed it and found it fires on about 5% of
  vision page points (see the entry). The fix is fork code: prod fixed it (`cbc680fa2`, invariant 316; on prod main
  `de13f98db`, live 2026-12-06), and the lab re-vendors it in R1 (open).
  RC-489 (registered A, provisional, 2026-12-05): in canonical enrich, a swallowed probe error empties the GROUP
  load, and the unconditional GC then deletes every GROUP point of the document. The run reports done and is never
  retried. Fix route: re-vendor prod's C3-F5 U4 before go-live enrichment (see the entry).
  The earlier A entry was
  RC-157: `ListFolderByParentID` lacked `id != parent_id`, so the
  `/changes` scan recursed without bound on a self-parented root. Production fixed it on 2026-11-18. It was classed
  A as an explicit exception to the census clause, because any authenticated client could reach it. The lab fixed
  and deployed it on 2026-12-01 (binary `23c090b5`), with the runtime path checked on MySQL, and it is now DONE (see
  the entry).
- **B:**
  - P-SYNC: RC-68.
  - P-PARSERS: RC-383 (registered after the pass). RC-344 (moved C → B on 2026-12-03) was fixed
    and deployed in the lab sidecar on 2026-12-04 (merge `dc630a3e3`) and is now DONE. RC-408 (moved C → B on
    2026-12-04) was fixed and deployed on 2026-12-04 (merge `a481822de`, Go binary `20682f60`) and is now DONE. RC-411 (registered 2026-12-04, provisional). RC-418, RC-424 and RC-428 are C against the census (see
    RC-418); they become B here once P-PARSERS plans a Go text-layer unit.
  - P-XLANG: none open. RC-139 was fixed and deployed on 2026-12-01 and is now DONE.
  - P-RC267: RC-266, RC-267, RC-332, RC-333, RC-342, RC-357, RC-376, RC-377, and RC-479's delete half (plan r3,
    2026-12-05: `audits/prc267_go_plan_20261205/PLAN.md` D8).
- **UNSETTLED:**
  - RC-97: Go deletes a fork dataset's rows by `doc_id` only. Open question: does the lab write rows without a
    document `doc_id` (deletion markers, dataset-scope structure or meta rows) into a fork dataset's store? If yes,
    this is a Go twin of RC-97.
  - RC-328: a container entry. Its candidates are not split into entries and it names no lab path.
- **Parent:** RC-12, RC-232 (class follows the children).
- **C, each with its re-check trigger (full text in `table.md`):**
  - CAND-1: a lab/prod vision document hits LargeSourceWait/maxSource/largeSource/IndexBudget in real ingestion, or
    the operator schedules a settings design.
  - RC-4: a rerank model resolves to hosted Jina /v1/rerank multimodal (not self-owned jina-m0 /score) in lab or
    prod config.
  - RC-19: the operator resumes RC-19 epochs E0-E3, or the detector reports a hit in chunk/index, or a lab path
    serializes a datetime or non-JSON value via json.dumps.
  - RC-28: a pre-r35 lab dataset is carried into go-live, or the operator OKs running
    backfill_vision_frames/structural on lab collections.
  - RC-31: prod fixes RC-31/RC-107/RC-108 (next re-vendor of search.py/generator.py), or a lab smoke shows a
    continuation page missing from a retrieved package.
  - RC-33: the fork picks batching or a group cap (next re-vendor of dialog_service grounding), or a go-live TCM
    turn exceeds the paid-call budget.
  - RC-43: an operator reports an enrichment run that looks stuck, or a gateway progress route is scheduled.
  - RC-52: an embedding provider instance base_url is changed or renamed (the P-DEPLOY owned-Jina switch), or
    production fixes it.
  - RC-57: a go-live dataset enables artifact_enrichment_enabled with chunk_token_num != 0 or a non-Docling layout,
    or the next re-vendor of the enrichment code.
  - RC-71: the next change to forksettings PlanDocumentPatch, or production fixes it.
  - RC-83: the operator puts chunk editing in go-live scope, or the next change to chunk.go List.
  - RC-85: a dialog enables toc_enhance, or the operator decides the chat-settings surface.
  - RC-90: a lab path writes get_fields output back to Qdrant (skills or any rewrite), or a consumer reads an int
    field from get_fields without coercion.
  - RC-93: a dialog enables use_kg, or structure rows exist in a KG-queried dataset.
  - RC-95: the next change to the vendored test harness, or a re-vendor of those test files.
  - RC-100: a dataset gets a compilation template whose kind is changed, or structure KB use appears in the census.
  - RC-101: a vision/enrichment task fails with 'object read failed', or the P-DEPLOY backup/restore drill reports
    missing objects.
  - RC-104: the operator wants parse messages in the document list / rf-chat, or a P-PARSERS slice touches the
    runner messages.
  - RC-106: a go-live dataset stores a delimiter containing a literal backslash-n, or the UI/API is shown to accept
    one.
  - RC-107: prod fixes RC-31/RC-107/RC-108 (next re-vendor of search.py/generator.py), or a lab smoke shows a missing
    continuation.
  - RC-108: the fork lands a flow-order successor fix (next re-vendor of vision_pipeline.py), or a lab answer shows a
    wrong appended continuation.
  - RC-109: evidence-unit RFC invariant 231 is re-vendored, or answer revision is enabled on a go-live dialog.
  - RC-111: a follow-up planner prompt hits a context limit in a go-live dialog, or the evidence-unit RFC 4.6 view is
    re-vendored.
  - RC-118: a nav writer lands in the lab (VG design V7), or the Go purge gains a nav-cascade step.
  - RC-123: a client issues concurrent document PATCHes on a fork dataset, or the operator puts document edit in
    go-live scope.
  - RC-124: an ingestor hits pids.max again, or a thread count is measured and chosen (then apply
    sess_options=options).
  - RC-129: the fork lands a measured-gap join rule, or the lab builds a detect-box vs char-extent measurement
    harness.
  - RC-130: a lab parse logs the zoomin retry / empty page_images, or P-PARSERS touches pdf_parser.py.
  - RC-132: the fork opens a fifth approach for RC-132/RC-133, or the operator reopens answer scope.
  - RC-133: the operator rules on a fifth approach for RC-132/RC-133, or prod ships a fix (next re-vendor of the
    answer prompts).
  - RC-137: the fork measures label stability, or a lab turn shows a flipped answer shape on a repeat question.
  - RC-138: a lab/prod follow-up turn drops an earlier restriction, or the fork designs a restriction-carrying
    rewrite.
  - RC-140: canonical_plan/LOCAL_LAYOUT_PARSERS admits a layout beyond DeepDOC/Docling (P-PARSERS lifts the refusal),
    or a dataset selects Mistral OCR.
  - RC-141: a skill-generation or RAPTOR task is created in the lab, or the next re-vendor of
    dataset_skill_generator.py.
  - RC-142: the next change to harness/forktest.sh, or a re-vendor that adds api.apps-dependent pins.
  - RC-143: the next re-vendor or edit of test_dialog_service_chat_tail_round3.py.
  - RC-145: the fork finds a prompt/validation fix, or the faithfulness check is measured to miss these.
  - RC-148: a second same-name knowledgebase folder can exist in one tenant (e.g. per-user dataset folders), or the
    next change to deleteDataset folder cleanup.
  - RC-159: the operator puts file commit/file manager in scope, or the O4/O8 rename decision is made.
  - RC-160: the operator decides O1/O2/O9, or opens the RC-160 unit.
  - RC-161: a lab model row or dataset names a ColQwen/ColPali model, or the ST v6 MultiVectorEncoder re-vendor of
    vision_retrieval_model.py.
  - RC-162: a local in-process HuggingFace jina-v4 or nemotron vision model is configured in the lab, or
    deprecated_colpali U1/U0b lands.
  - RC-167: the lab or go-live compose selects OSS shared-bucket storage (oss.bucket set).
  - RC-168: the operator puts file-manager/commit residuals in scope, or a deterministic wrong answer is shown.
  - RC-172: the next change to the dataset delete transaction (internal/service/dataset crud.go), or a dataset delete
    refused with ErrDatasetChanged in the lab.
  - RC-173: P-DEPLOY (WP13) or any lab image rebuild runs uv sync / uv pip check from the vendor uv.lock.
  - RC-181: a knowledge-compile (wiki, mindmap or skill) task is created in the lab, or an upstream PR for it is
    taken.
  - RC-182: agentic list_chunks deep read is enabled on an upstream-profile dataset, or a Qdrant regexp path is added.
  - RC-183: a table-method dataset is created on an engine with text-to-SQL (ES/Infinity/OceanBase), or the operator
    unparks the design.
  - RC-184: the lab runs an Elasticsearch doc engine, or a threshold keyed to dense score is added.
  - RC-186: the lab runs an Elasticsearch doc engine, or an upstream PR for query_builder.go is taken.
  - RC-187: the next change to use-knowledge-request.ts, or a caller of useUpdateKnowledge that omits name.
  - RC-234: prod designs a quote-off fix for the text route (follow-up of RC-232a), or a quote-off turn leaks [ID:N]
    markers in the lab.
  - RC-232b: prod re-opens RC-232b with an index-coverage design, or a lab turn shows a run of 100+ citation markers.
  - RC-236: prod re-opens RC-236 on heading-level evidence (block geometry or parser-stored level), or re-vendors
    rag/utils/sections.py.
  - RC-272: a writer other than the validated settings route can store a non-finite vision_search_stages, or a lab
    row holds one.
  - RC-273: the next change to harness/q1_fake_gateway.py or gen_retrieval_goldens.py (stage-3 / S23s goldens).
  - RC-270: a re-vendor of docker/jina_runtime/server.py past prod 9d657566c.
  - RC-271: the lab unit suite is run under xdist (-n).
  - RC-259: an enumeration of the ~74 default-gather sites, or the next re-vendor of
    agent_api/canvas/chat_model/chunk_post_processor gather_settled sites.
  - RC-262: verifyProviderModel starts persisting a verification result.
  - RC-286: the operator deletes a user whose datasets can still receive uploads or connector syncs (or P-SYNC syncs
    into such datasets).
  - RC-293: CHUNK_FEEDBACK_ENABLED is set for a lab/prod deployment, or rf-chat starts using the message feedback
    route.
  - RC-294: the RC-129 measured-gap design starts, or prod fixes RC-294 (next re-vendor of pdf_parser.py).
  - RC-295: prod fixes the RC-127 sibling readers (next re-vendor of follow_up.py / dialog_service.py).
  - RC-296: the lab unit suite runs test_delete_datasets.py alone, or the next re-vendor of its stubs.
  - RC-301: prod confirms the replayed put, or a lab parse leaves an image object after a terminal purge.
  - RC-302: the lab unit suite runs these files alone, or the next re-vendor of the stubs.
  - RC-303: a tenant adds a Replicate model.
  - RC-304: a tenant adds a Baidu model.
  - RC-305: a tenant adds a Baidu model.
  - RC-307: the next re-vendor of vision_pipeline.py/llm_service.py carrying prod's RC-255 fix, or an idle-timeout
    abort observed on a vision answer.
  - RC-308: an enrichment VLM call hangs, or the next re-vendor of rag/llm/cv_model.py.
  - RC-309: a dialog configures a Bedrock rerank model.
  - RC-310: a dialog configures a HuggingFace rerank model.
  - RC-311: a dataset is found with vision enabled and parser_config {}.
  - RC-312: a chat selects several vision datasets with different configs, or the next re-vendor of rag/nlp/search.py.
  - RC-313: a chat selects several vision datasets with different configs, or the next re-vendor of rag/nlp/search.py.
  - RC-314: a chat selects several vision datasets with different configs, or the next re-vendor of rag/nlp/search.py.
  - RC-319: P-PARSERS admits the table parser on fork datasets, or the RC-183 field_map writer lands.
  - RC-320: an upstream-kind dataset is used with auto-metadata, or the next change to service/dataset/metadata.go.
  - RC-327: the lab unit suite runs them in one process after other files, or the next re-vendor of the stubs.
  - RC-335: P-SYNC lands (the syncer inserts into datasets), or an operator reports a refused dataset delete that lost
    data.
  - RC-336: prod confirms RC-336, or a lab dataset has a None vision_sparse key and a document-level value.
  - RC-345: a lab PDF with U+2010/U+2011/U+2043 line-break hyphens is found, or the next change to
    layout/dehyphen.go.
  - RC-346: concurrent parser_config saves on one dataset, or the RC-183 F1 locked read-modify-write is unparked.
  - RC-348: P-PARSERS admits the table parser on fork datasets.
  - RC-349: an upstream-kind dataset is used with concurrent document config edits, or the next change to
    document_dataset_update.go.
  - RC-354: a Go route or channel starts binding a ToolCallSession/tools into async chat.
  - RC-355: search/Ask apps are enabled, or an upstream-kind dataset is used by a go-live dialog.
  - RC-358: PageRank use is shown (see RC-377).
  - RC-359: prod fixes hydration (next re-vendor of dialog_service.py/search.py).
  - RC-361: the next change to nlp/reranker.go, or a negative-cosine citation is seen on an upstream-kind dataset.
  - RC-362: an upstream-kind dataset is used by a go-live dialog, or Ask/search is enabled.
  - RC-363: a dataset mixes a tenant model id and a legacy embd_id name in a go-live dialog.
  - RC-364: the next change to chat_pipeline.go decorateAnswer, or an upstream-kind go-live dialog.
  - RC-365: an upstream-kind non-1024-dim dataset in a go-live dialog.
  - RC-366: a go-live or later deployment selects seekdb/OceanBase as doc engine.
  - RC-367: a deployment selects SereneDB as doc engine.
  - RC-368: a go-live Ask or Go-profile chat dataset holds chunk text with malformed numeric entities and shows a
    citation misattribution, or the next change to the helper.
  - RC-369: prod fixes RC-369/RC-213 (next re-vendor of dialog_service.py; apply the Go mirror in think_tag.go in the
    same unit), or a lost-first-token answer is observed. FIRED 2026-12-03 (prod D-A live); RC-384 rides with it.
  - RC-370: a search app or searchbot Ask is enabled in go-live, or the operator rules on follow-fork vs
    keep-upstream.
  - RC-371: a Go route binds a ToolCallSession, or the OpenAI-compatible route is enabled for go-live clients.
  - RC-372: native Go-profile chat sessions enter go-live use, or the next change to the chat_session.go save path.
  - RC-373: a go-live dialog binds vision datasets with different quantization/oversampling, or prod fixes RC-373
    (next re-vendor of search.py).
  - RC-374: a dialog or request selects agentic reasoning (agent_mode / reasoning level agentic) in go-live.
  - RC-377: a dataset sets pagerank != 0, or P-RC267 touches updateDatasetPagerankChunks / the settings-save error
    suffix. **Fired 2026-12-05:** the P-RC267 Go plan takes it (D6/U8); now B in P-RC267.
  - RC-479: the P-RC267 plan changes the dataset/user delete's vision drop, or a lab/go-live settings save or ingest
    fails on a vision collection dropped under it. **Fired 2026-12-05** for the delete half (now B in P-RC267); the
    rest stays here (see the entry).
  - RC-351: a Korean PDF is in a go-live dataset, or P-PARSERS rewrites chars_boxes.go.
  - RC-347: TTS is enabled for go-live chat (the Go tts refusal is lifted), or an iOS client without MediaSource is in
    scope.
  - RC-252: a lab/prod tenant adds a Baidu Yiyan model, or the next re-vendor of chat_model.py brings fork 8a8e9c580.
  - RC-253: a Go route or channel binds a ToolCallSession/tools into the sidecar async_chat.
  - RC-255: a census dialog enables vision hit expansion with multimodal answering off, or the invariant-277
    re-vendor (with RC-256/252/254/257).
  - RC-256: the next re-vendor of cv_model.py carrying prod's 8a8e9c580 fix, or an idle-timeout abort of a vision
    answer during a CV retry back-off.
  - RC-257: a dialog's rerank model is on the HuggingFace factory.
  - RC-213: prod fixes RC-213/RC-369 (next re-vendor of dialog_service.py), or a missing runaway notice is observed.
  - RC-219: a lab dataset answers through a streamed CV model (VLM answer goal), or prod ships a CV stream retry (next
    re-vendor of cv_model.py).
  - RC-220: a lab/prod tenant adds an MWS or native Google (google-genai) chat model.
  - RC-222: a lab route binds tools or runs an agent canvas, or prod verifies RC-222.
  - RC-215: the next change to vendored test/unit_test/rag/conftest.py or test_mineru_parser.py, or the combined fork
    test run becomes a gate.
  - RC-195: the operator rules on OP4 (refuse vs skip), or file-manager use appears in go-live.
  - RC-197: a client uploads several files with 255-rune colliding names, or the next change to file_upload.go.
  - RC-189: the next re-vendor of document_service.py or that test, or the fork test run becomes a gate.
  - RC-477 (provisional): a lab parse shows a residual sideways fire, or prod designs the text-layer check (re-vendor
    it). The R1 fixture re-runs are done, with no fire (2026-12-06).
  - RC-478: a lab document takes the 648 dpi `__images__` retry with vision frames on, or the next change to the frame
    probe.
  - RC-480 (Go C3-F2 residual): prod merges a fix for the no-op reset on an unchanged `pipeline_id`.
  - RC-481 (upstream-dataset Go residual): upstream-kind datasets enter the go-live scope, or a partial index is
    reported after a delete-reparse.
  - RC-487 (ii): prod decides its C2 rule.
  - RC-472 (imported-document Go residual, provisional): the lab-data import is used for a go-live dataset.
  - RC-488 G: prod's C3-F5 fix is taken at a re-vendor, or a lab store-outage drill.
  - RC-490: prod confirms F72/F73, or a lab A/B shows a doubled group citation.
  - RC-493: a fork reset failure is reported, or the next change to the fork reset.
  - RC-494: a task is stuck after a broker or DB outage, or a NATS outage drill runs before go-live.
  - RC-495: a MinIO error drill, or go-live of upstream-dataset re-parse, chunk-image edits, chunk delete-all, or
    document delete with KB-owned files.
- **D, closed for the lab (evidence per row in `table.md`):**
  - Vendored, no call path from a sidecar mode: RC-7, RC-20, RC-72, RC-73, RC-74, RC-75, RC-77, RC-78, RC-79, RC-80,
    RC-81, RC-82, RC-86, RC-87, RC-88, RC-89, RC-91, RC-92, RC-94, RC-96, RC-150, RC-151, RC-165, RC-176, RC-177,
    RC-178, RC-179, RC-180, RC-260, RC-288, RC-290, RC-297, RC-298, RC-299, RC-300, RC-306, RC-315, RC-322, RC-325,
    RC-326, RC-339, RC-340, RC-341, RC-221, RC-199, RC-200.
  - Production-only: RC-39, RC-58, RC-110, RC-155, RC-245.
  - Not vendored: RC-56, RC-66, RC-268, RC-248, RC-317.
  - Vendored, branch guarded off in the modes: RC-63, RC-76, RC-105, RC-337.
  - Sidecar output guard (re-triaged A → D 2026-12-01, see the entry): RC-103. `canonical.py:501-504` sends fd 1 and
    fd 2 to `/dev/null` before any fork import.
  - Go owns the route or behaviour: RC-69, RC-99, RC-102, RC-122, RC-156, RC-235, RC-261, RC-280, RC-287, RC-289,
    RC-291, RC-316, RC-318, RC-321, RC-323, RC-324, RC-330, RC-331, RC-334, RC-338, RC-375, RC-254, RC-194, RC-196,
    RC-198.
  - Lab harness: RC-278, RC-279.
- **Register text stale** (the lab state is DONE per the audit; the entry text says otherwise): PB-4, CAND-2, CAND-6,
  RC-6, RC-8, RC-21, CAND-7, RC-30, RC-61, RC-115, RC-125, RC-135, RC-154, RC-166, RC-217. The CAND numbers are the
  un-numbered candidates in register order (audit README, Method 1).
- **Go twins found** (the lab Go form of the entry; class C): RC-100, RC-286, RC-320, RC-335, RC-349.
- **Upstream re-check flagged** (item 2 of the order): CAND-1, RC-39, RC-57, RC-68, RC-99, RC-100, RC-101, RC-102,
  RC-103, RC-104, RC-106, RC-122, RC-124, RC-129, RC-130, RC-140, RC-157, RC-181, RC-183, RC-259, RC-288, RC-294,
  RC-301, RC-311, RC-319, RC-322, RC-325, RC-331, RC-334, RC-336, RC-337, RC-339, RC-341, RC-344, RC-345, RC-348,
  RC-349, RC-351, RC-199.

## Entries

> Deploy note 2026-11-07 10:38 UTC (prod session; ragflow_p1 audit `08cafafaf`, "Deploy of invariants 216-232",
> operator OK): fork invariants 216-232 are live in production. They cover RC-51, RC-48, RC-50, RC-62, RC-59, RC-60
> (part 1), RC-64, RC-65, RC-67, RC-53, RC-54, RC-11, RC-12 b/c/d, RC-55, RC-120 and RC-121. `structure_published` was
> migrated (nullable TEXT). Where an entry's own status line predates this note, this note wins.

### PB-1 (F-Q-19): one processor-refused image fails the whole multimodal rerank
- **Where:** `rag/llm/rerank_model.py` `JinaRerank._score_multimodal_vllm` (production lines 342-395), with the
  fallback in `rag/nlp/search.py` `_rerank_candidates_post_fusion` (2096-2115). Vendored at the same paths under
  `vision_sidecar/vendor/`.
- **Bug:** every candidate's image goes into one vLLM `/score` request to jina-reranker-m0. vLLM's Qwen2-VL processor
  refuses any image with `max(h,w)/min(h,w) > 200` (transformers `image_processing_qwen2_vl.smart_resize`; strict, a
  ratio of exactly 200 passes). One such image makes the whole request answer 400 "Failed to apply
  Qwen2VLProcessor", so the query falls back to RRF order for every candidate. Example: a 1×213 px figure crop.
- **Evidence:**
  - Q1-e3 run `r20261013t200939`, case `psy-q7-r1`: lab and production both answered 400. Candidates 12 (1×213) and
    13 (1×266) of document `a6b6a296…`; candidate 17 (23×411) is accepted.
  - `docs/develop/audits/go_query_seam_20261008/q1e3/r20261013t200939/rerank_400_degenerate_images.json`.
  - Processor probe on transformers 5.13.1 / vLLM 0.25.1 (model revision `94bfe0ae…`):
    `q1e3_prodbug_fix_plan.md` §1.1.
- **Lab fix:** `c1c88e247` (`q1e3_prodbug_fix_report.md`).
  - `JinaRerank.image_refusal` names the bound (`QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 200`, vLLM path only), and
    `LLMBundle.image_refusal` passes it through.
  - `search.py` drops a refused image before the request and logs and counts it (`images_refused`). A candidate
    with OCR text is scored text-only. One without text takes the existing no-payload branch: it sorts to the end of
    the reranked block in RRF order, the same as a no-text/no-image candidate.
  - Pins: `vision_sidecar/test_prodbug_rerank_refusal.py`, killing mutants R1-R10
    (`harness/q1e3_prodbug_mutation_check.py lab`).
  - Vendored-file records in `manifest.json` (`lab_change`): `rag/llm/rerank_model.py`,
    `api/db/services/llm_service.py`, `rag/nlp/search.py`.
  - 2026-10-19, fork refinement re-vendored (fork `462a10720`, `prodbug_round2_DESIGN.md` §1 "deliberate
    non-match"): an exception inside the refusal check withholds the image (`refusal = "refusal check failed: …"`,
    vendored `search.py:2098-2101`) instead of sending it (the old `refusal = None`). Pin
    `test_t9_a_failing_refusal_check_withholds_the_image`, mutant M116. The fork's RC-3 logging hunks of the same
    block are re-vendored with it (see RC-3).
- **Comparison:** asserted deviation `F-Q-19 image refusal (PB-1)`.
  - In P4, the model replay server strips the over-bound images from production's `/score` request and keys on the
    transformed body. The audit sits in the T4H store entry (`fq19`), and `q1e_prodbug.fq19_row` judges it.
  - P2's 400 is exempt only when R's own entry names Qwen2VLProcessor and holds an over-bound image.
  - A refused candidate without OCR text is `incomparable` and counts against the full verdict.
- **Production status:** fixed in fork `462a10720` (invariant 173), deployed 2026-10-19.

### PB-2 (F-Q-20): synonym expansion and highlight keywords depend on the process hash seed
- **Where:** `rag/nlp/synonym.py` `Dealer.lookup` (production lines 79-101) and `rag/nlp/search.py` `Dealer.search`
  (1470, 1586-1598). Vendored at the same paths.
- **Bug:** WordNet synonyms are collected in a `set` and cut with `list(set)[:8]`, and the highlight keywords are a
  `set` too. Which synonyms survive, and the order `get_highlight` marks keywords in (overlapping keywords nest
  differently), change between processes. Example: "give a TCM HERBAL treatment for sinusitis" marks `establish` in
  one process and not in another.
- **Evidence:**
  - Q1-e3 run `r20261013t200939`, gate (d) `tcm-q1-hl`, `chunks[48].highlight` (chunk `e1fa3af322a4426b`).
  - Different top-8 lists under `PYTHONHASHSEED` 1, 2 and 3.
  - The retrieval goldens had to mark their highlight cases `exact: false`.
- **Lab fix:** `c1c88e247`.
  - WordNet sense order, first occurrence, the token dropped; an insertion-ordered keyword set.
  - The highlight goldens are now exact (`harness/gen_retrieval_goldens.py`, `testdata/q1_retrieval_goldens.json`).
  - The Go lookup (`internal/service/nlp/synonym.go`) is aligned to the same order, lower-cased as NLTK names
    synsets, against one shared golden (`vision_sidecar/testdata/synonym_order_golden.json`, generated from
    `wordnet.synsets` order directly).
  - Pins: `test_prodbug_synonym_order.py` (Z1-Z5) and `TestSynonymLookupMatchesSharedGolden` (Z6, Z6b).
  - Vendored-file records: `rag/nlp/synonym.py`, `rag/nlp/search.py`.
- **Comparison:** asserted deviation `F-Q-20 synonym order (PB-2)` on gate (d) highlight fields only, admitted only by
  the seed-pinned recomputation (`q1e_fq20_recompute.py`, `q1e_prodbug.fq20_row`).
- **Production status:** fixed in fork `462a10720` (invariant 174), deployed 2026-10-19.

### PB-3 (F-Q-21): chunks whose embedding text is "None" compete in text similarity with one shared vector per document
- **Where:**
  - produced by `deepdoc/parser/docling_parser.py:1066-1081` (caption-less pictures) and `rag/nlp/__init__.py`
    `tokenize_table` (list branch 1181-1196);
  - embedded through `common/string_utils.py` `chunk_embedding_text` (and the refactored
    `EmbeddingUtils.prepare_texts_for_embedding`): no questions, no label and blank text become `"None"`;
  - retrieved by `rag/utils/qdrant_conn.py` `search` (no exclusion).
  - Vendored at the same paths.
- **Bug:** such a chunk's vector is `0.1·emb(document name) + 0.9·emb("None")`, identical for every such chunk of a
  document. For any query they tie at one score and enter the text candidates as a block. Tie groups of 160-328 took
  up to 328 of 1,024 text_dense candidates (TCM `40a0dbb2…`, `406660ae…`; music `f24c97a3…`), and which members
  survive the limit depends on segment layout. The chunks are vision hydration targets, so they must stay indexed.
- **Evidence:**
  - Q1-e3 run `r20261013t200939`, gate (b) rows tcm-q7-r0/r1, tcm-q8-r0/r1, mus-q1-doc-r0, mus-q2-doc-r0.
  - Read-only counts 2026-10-14: production 5,423 rows match the exclusion predicate (5,424 embed as `"None"`; the
    extra row is markup-only, point `330c12bd-3870-5bf2-bd61-415bb38584fb`); lab 5,008 (5,009). Equal per imported
    dataset.
  - With the exclusion, the six rows' text_dense answers are equal on both sides.
- **Lab fix:** `c1c88e247`.
  - `qdrant_conn.search` adds one nested `must_not` (empty content, no `question_kwd`, `artifact_label` empty or `""`;
    `vision_sidecar/testdata/fq21_unembedded_clause.json`) to text-collection similarity legs only, and the in-memory
    matcher mirrors it.
  - `insert()`/`update()` count rows without evidence text and never rewrite them.
  - The Go query gateway admits exactly that clause on the text search leaf (`internal/forkquery/shapes.go`).
  - The Go index gateway counts and logs blank-text points, never refusing them.
  - Data gates count matched rows per phase, and once per run the rows the clause cannot express (markup-only,
    whitespace-only, blank questions).
  - Pins: `test_prodbug_empty_content.py` (E-M1-E-M5, E-M15), forkquery/forkindex tests (E-M6-E-M9),
    `test_q1e3_prodbug.py` (E-M10-E-M14).
  - Vendored-file record: `rag/utils/qdrant_conn.py`.
- **Comparison:** asserted deviation `F-Q-21 unembedded-text clause (PB-3)`.
  - Gate (a) normalises exactly one clause per lab text similarity leaf in P2 and P4.
  - derive-lf re-keys F by production's body.
  - A lab-only zero-hit document scroll is `downstream_fq21_s16` when bound to its query.
  - Gate (b) is expected equal.
- **Production status:** fixed in fork `109e9bfbf` (invariant 184; invariant 175's query-time clause was withdrawn),
  deployed 2026-10-19 with the text-vector migration (5,424 points). History below; 415 such rows are outside the lab
  import.
  - 2026-10-15: the fork commit `462a10720` (ragflow_p1, "inv-173..175") ports the lab's query-time clause; the running
    `ragflow_test` processes date from 2026-10-08, so it is committed, not deployed (read-only check, 2026-10-15).
  - Known gap of the index-time fix (operator, 2026-10-16): wiki rows (text in `md_with_weight`) are not covered by the
    evidence-text rule; follow-up planned right after the lab merge.
  - **Superseded before deployment (operator, 2026-10-15): do not deploy the query-time clause.** It re-implements
    `chunk_embedding_text`'s rule as a store filter, misses whitespace-only and markup-only rows, and costs 0.9–2.3 s
    per text query on the TCM collection (`q1e3/r20261014t201529/fq21_clause_latency_variants.json`). The lab moves to
    an index-time fix: rows whose embedding text is empty get no dense and no model-sparse text vectors (they stay
    stored for by-id reads and vision hydration), decided from `chunk_embedding_text` alone; existing points lose those
    vectors through `POST /points/vectors/delete`. Plan: `audits/go_query_seam_20261008/fq21_remedy_b_plan.md` (in
    review). Production needs the same change plus that re-index of its affected points. PB-1 and PB-2 in `462a10720`
    are unaffected.
  - 2026-10-19: remedy B is ported to the fork (`109e9bfbf`, invariant 184; `prodbug_round2_DESIGN.md`), committed, not
    deployed. Its plan review found a defect remedy B exposes in the heading-prefix rollback (§8 finding 1), re-vendored
    into the lab the same day: the rollback re-embedded a throwaway row of `content_with_weight` alone, so a child
    whose evidence text is only its questions or label (content `&nbsp;`) got no dense vector, the stale-vector loop
    dropped the old one, and `_make_point` refused the row (`missing_dense_vector`) on every retry. Before remedy B
    the same rollback silently embedded a different text than ingestion did. Lab fix (vendored
    `artifact_enrichment.py`): `ENRICHMENT_SELECT_FIELDS` carries `question_kwd` (`:84-86`, so the planner decides by
    the store's fields), and the rollback probe carries the stored row's `question_kwd` and `artifact_label`
    (`:906-912`, `:950-959`). The fork's inv-172 sparse attach after the re-embed is not taken: the lab does not vendor
    inv-172. Vendored test stand-in `test_artifact_enrichment.py` `_recompute` accepts `evidence` (fork bytes). Pins:
    `test_prodbug_index_writers.B13HeadingPrefixTests` (rollback by questions and by label, select fields; apply and
    question-only target preservation), mutants M112-M115. Production status: fixed in fork `109e9bfbf`.
- **Lab status (2026-10-27, r34 lab data steps, `revendor_r34_step3a.md` §12.1):** the 5 remaining lab rows of the class (gv-* acceptance datasets of 2026-10-07, one `evidence_sha256`) migrated with `migrate_pb3_text_vectors.py --apply --writes-paused` (backup kept); a fresh dry run selects 0.

### PB-4: a compiled row is treated as a chunk row, so a cleared wiki page loses its vectors and later edits fail silently
- **Where:** `common/string_utils.py` `is_chunk_row` (vendored `vision_sidecar/vendor/common/string_utils.py:164-169`
  before 2026-10-19; production before `109e9bfbf`, which carries it as the lab's code), read by
  `rag/utils/qdrant_conn.py` `_make_point` (vendored `:884`) and `update` (`:1678`), `text_lexical_migration`
  (`:561`) and `embedding_utils.dataflow_chunk_takes_vectors` (`:76`). Writer: `api/apps/services/
  dataset_api_service.py` `update_wiki_page` (vendored `:4840`, the `docStoreConn.update` at `:4943-4953`).
- **Bug:** PB-3 remedy B treats any row whose `content_with_weight` and `content_ltks` are strings as a chunk row and
  writes such a row without evidence text with no text vectors. A compiled wiki page row carries `content_ltks`, and
  `update_wiki_page` writes `content_with_weight` into it without re-embedding. Clearing a page therefore flipped it
  to "without evidence text" and `update()` dropped its dense vector; the next edit that refilled the page had no
  vector patch and failed with `missing_dense_vector`. `update()` returns False and `update_wiki_page` answers
  success anyway (`if not ok: return True, None`), so the page silently stops updating. Insert had the same rule: a
  compiled row without text was written with `vector={}` instead of being refused.
- **Evidence:** found by the fork's plan review of the remedy-B port (`prodbug_round2_DESIGN.md` §8 finding 4). Lab
  pins on the pre-fix vendored bytes, 2026-10-19: `test_pb4_wiki_page_edit_clear_refill_keeps_its_dense_vector`
  (clear step: `None != [0.1, 0.2, 0.3, 0.4]`), `test_pb4_compiled_rows_are_not_chunk_rows` (`ValueError not
  raised`), `test_pb4_a_compiled_row_is_never_a_chunk_row` (12 cells `True is not False`, and the list-valued
  `compile_kwd: ["tree"]` cell; `compile_kwd: []` is a preservation cell, a chunk row before and after). Not observed
  on lab data. Read-only count, 2026-10-19, lab `qdrant-go` only, per text collection
  (`ragflow_18ae692a…`, `ragflow_b6d5c4fe…`, `ragflow_trial-tenant`):
  `docker run --rm --pull never --network ragflow-go-lab_qdrant-go-private curlimages/curl:latest -s -X POST
  -H 'Content-Type: application/json' -d '{"exact":true,"filter":{"must_not":[{"is_empty":{"key":"compile_kwd"}}]}}'
  http://qdrant-go:6333/collections/<collection>/points/count` answered `0`, `0`, `0`. Control, the same filter on
  `docnm_kwd`: `61180`, `615`, `6`.
- **Lab fix (2026-10-19, uncommitted at the time of writing):** `is_chunk_row` also requires no `compile_kwd`
  (vendored `string_utils.py:164-175`, byte-equal to fork `109e9bfbf`), so compiled rows (wiki, skill, navigation,
  compiled trees) keep the insert and update rules of non-chunk rows. Pins above (B1 file host-runnable; B5/B6 in the
  lab runtime), mutant M111. Vendored-file record: `common/string_utils.py` (`register` PB-3, PB-4; L1). The PB-3
  predicate digest (`harness/q1e_prodbug.py` `PB3_PREDICATE_DIGEST`) is re-recorded (operator decision 2026-10-19);
  membership-neutral on the lab data (count above). The S2 scan and N3 read the payload fields `SELECTION_FIELDS`
  names, which lacked `compile_kwd`, so S2 and `--pb3-derive-selection` classified by the old rule; `compile_kwd` is
  added (`q1e_prodbug.py:136-138`; `evidence_sha256` still covers the four evidence fields, so selection identity is
  unchanged). Pin `test_q1e3_prodbug.Pb3DataGateTests.test_pb4_the_s2_scan_reads_compile_kwd_so_a_compiled_row_is_not_selected`
  (stores answer only the requested fields); before the field: `['c1', 'w1', 'w2'] != ['c1']`.
- **Comparison:** none (no compiled rows in the imported datasets).
- **Production status:** fixed in fork `109e9bfbf` (invariant 184), deployed 2026-10-19.

### PB-5: the section walk fetches one page per query, and batch boundaries duplicate multi-page chunks

- **Where:** `api/db/services/section_evidence.py` `PageChunks.prefetch` / `get` and `assemble_groups_sync`
  (invariant 162, called from `dialog_service.py` `async_chat` :1925-1930); `rag/utils/sections.py`
  `owning_node_index` / `anchor_of`. Vendored at the same paths (byte-equal to production before 2026-10-20).
- **Bug (cost):** for every candidate chunk of an outlined document, `owning_node_index` walks the bookmarks
  backwards and reads each bookmark page through `PageChunks.get`, one `data_store.search` per uncached page. On
  Qdrant each is a filter-only scroll on `doc_id` + `page_num_int` + `available_int`, none indexed, so a full
  collection scan (0.48 s production warm, 0.6-0.8 s lab). A TCM chat turn made 202 and 647 such serial queries
  (163 s and 558 s in this step alone) and formed no group (see the candidate "TCM forms no section groups" below).
- **Bug (results):** `prefetch` appended each returned row to `_pages[first_page]` whenever that page was cached,
  also when an earlier batch had cached it: a chunk spanning [p, q] fetched via p and later via q was stored twice,
  which can unanchor a heading (`align_page_anchors` sees two candidates) and inflate a manifest; whether a group
  forms then depends on batch boundaries. A failed row conversion also left half-filled pages cached.
- **Evidence:** W2a step 0 run 1 (`audits/vision_critical_path_20261018/w2a/step0_findings.md` F2; store log
  `w2a/step0/step0_store.txt`); the outline-based bound (192 / 640 bookmark pages) matches the observed 202 / 647
  scrolls. Duplicate: `test_a_heading_spanning_two_pages_anchors_whatever_the_batches` (fork code: no group; fixed:
  group), reproduced by the design review (`w2a/review_section_prefetch_r1.md` #1).
- **Lab fix (2026-10-20, branch `lab/section-prefetch`: 33383e32e, 5ed4857c1):** `prefetch` publishes a call's pages
  only after every row converted and appends a row only under a page of this call; the ownership walk reads through
  `_WalkCoverage`, which on a miss fetches the next N uncached bookmark pages in the walk's own order (N = 1, 2, 4, …
  per walk): about log2(k)+1 queries for a k-page walk, at most 2× the pages it reads; the segment range fetch is
  skipped when its closing page is cached and unanchored; a failed coverage fetch is logged once and the document
  reads lazily. Per-turn log line `Section groups (invariant 162): walk coverage prefetches=… page searches=…`.
  Design `w2a/section_prefetch_design.md` (v2.1), reviews `review_section_prefetch_r1/_r2.md`,
  `review_section_prefetch_impl_r1/_r2.md`. Pins in the vendored `test_section_evidence.py` on a Qdrant-like fake
  store, 21 mutants killed. Vendored-file record: `section_evidence.py`, `sections.py`, `test_section_evidence.py`
  (`register` PB-5; L1).
- **Production fix:** apply `audits/vision_critical_path_20261018/w2a/pb5_production_patch.diff` (sha256
  `849f8964f94ba03eb1858beff5ce9412438f0a8c5499a9bf43f56c74ce9cd0aa`, three files incl. the test; `git apply
  --check` passes on `ragflow_p1` 0a4c54fae), then run the vendored test file. Alternative not taken: payload
  indexes on `doc_id`/`page_num_int` (changes production collections; operator decision).
- **Comparison:** intentional result differences only (1) where a chunk spans two pages fetched in different batches,
  and (2) after a row fails to convert: the fork cached half-filled pages that later candidates of the document could
  group from; the lab caches nothing for that call, so each such chunk stays alone (`review_section_prefetch_impl_r2.md` #1).
- **Production status:** fixed in the fork (invariant 162 f, `e6910184f`), deployed 2026-10-21. The patch was applied
  byte-identical: the three fork files now equal the vendored ones. Against the old sources 12 of the new tests fail,
  including the duplicate-heading pin; on the fix 40 pass with `test_sections.py`.

## Register candidates (found while fixing the above; not fixed)

- **Fork sidecar path: hardwired waits, budgets and caps (candidate, 2026-11-12; r2 F15 of
  `p5_u2_fewer_workers_design.md`, lab Go code, same class as the production fork's own constants).** The
  lab's fork path carries its bounds as code constants, none a setting: `LargeSourceWait` 48 h
  (`forkrun/large_source.go`), `VisionWait` = `IndexBudget` (`sidecar.go`), `WaitDelay` 200 ms
  (`visioncanonical/caller.go`), `MaxSlots` 8 (`slot_lock.go`), `maxSource` 512 MiB (`sidecar.go`),
  `PlanBudget` / `CanonicalBudget` / `IndexBudget` / `VisualGraphBudget` / `EnrichBudget`,
  `MaxVisionRangePages` (`forkindex/visiongateway.go`), `LockTTL` 5 min / `LockRenewEvery` 1 min /
  `StopTimeout` 150 s (`service/fork_document.go`), `largeSource` 128 MiB. Not changed by the U2
  admission (it adds one required setting, `child_sample_interval`; its wake clock is the runner's lock
  renewal period, one constant in `newForkRunner`). One row; a settings design of its own.

- **TCM forms no section groups (candidate, 2026-10-20).** In W2a step 0 run 1 the TCM dialog's outlined
  documents (30 of 63) produced no `Evidence trace [groups]` line on either turn: every candidate's segment stayed
  unresolved, so invariant 162's grouping does nothing on TCM while costing the walk above. Cause unknown (outline
  bookmarks that do not align with heading chunks are the leading hypothesis). Also noted: routing calls `anchor_of`
  for every title-matching candidate before confirmation, one lazy page fetch each (numbered section references
  only; `review_section_prefetch_r1.md` #7).
  - **Root cause (fork round 3, 2026-10-23/24; mechanism CONFIRMED, attribution to chunk_token_num LIKELY):** no
    bookmark ANCHORED. "Every segment stayed unresolved" is imprecise: `owning_node_index` was None for every
    candidate, so `section_members` never ran.
    - Invariant 162 anchored a bookmark only to a chunk on its first page whose whole text equals the title. The
      TCM KB's 512-token merge swallows every heading into a body chunk: 0 of 2,153 bookmarks anchored on the
      TCM copy of the Yang book, against 1,776 on the atomic control copy.
    - Evidence: fork `docs/develop/audits/prodbug_round3_20261023/enum_B3_groups.md`.
  - **Production status (2026-10-24):** fixed in the fork (invariant 201, amends 162 (b)/(f)), not deployed. The
    commit hash is in the fork audit entry of the same day.
    - A bookmark anchors to a heading UNIT: a tag-matched Docling block in `source_blocks_json`, or the whole chunk
      when it has none. Chunks are looked up by page coverage, and membership is interval intersection.
    - The owner is the span of all intersecting segments (operator D-2), and every outcome is traced as
      `Evidence trace [segments]`.
    - Measured, read-only: the Yang TCM copy anchors 1,776 bookmarks and resolves 1,558 segments, the same
      anchored set as the control copy (0 before). No re-ingest (operator D-6).
    - The routing note stays: confirmation is now possible, and the per-candidate lazy fetch remains.
  - **Lab steps, in ONE lab commit:**
    - Re-vendor `rag/utils/sections.py`, `api/db/services/section_evidence.py` and
      `test/unit_test/api/db/services/test_section_evidence.py` (byte-identical today), plus the new
      `test/unit_test/rag/utils/test_section_units.py` and `test/unit_test/api/db/services/test_section_span_evidence.py`.
    - The vendored `vision_sidecar/vendor/api/db/services/dialog_service.py` is NOT byte-identical. Port by hand
      the three-value unpack at its line ~1958 (`prompt_candidates, section_manifests, section_outcomes = await
      assemble_section_groups(`, with `section_outcomes` initialised next to `section_manifests`) and the
      `Evidence trace [segments]` log line after `[groups]`. Without the unpack, every outlined lab chat turn
      raises `ValueError`.
    - Update the vendored-file invariant in `go_lab_rebase_prompt.md`.

- **Text-only grounding blocks are repeated in every batch (candidate, cost, 2026-10-21; promoted to RC-25 below, fixed in the lab).** `dialog_service.py`
  builds `locator_text` once (2283-2338) and sends it unchanged to all grounding batches (2525); its
  `[Region N | text-only]` section carries the full content of every text-only chunk (no max_chars,
  `vision_pipeline.py:4728`), and every batch may cite every text-only block (2558), with batch outputs concatenated
  without dedupe (2585-2595). On TCM (25 batches, one region each) that is about 17k tokens per call, ~420k input
  tokens per turn, out of ~0.65 M. Same code in production (hash-equal `vision_pipeline.py`; `dialog_service.py`
  differs only in tenant ordering). Found by the W2a grounding-text audit
  (`audits/vision_critical_path_20261018/w2a/paid/grounding_text_audit.md`); whether duplicate text-only evidence
  actually appears in answers was not checked. Not a correctness defect as shown; a cost/latency improvement
  candidate (e.g. ground text-only blocks once). Needs its own design and the operator's decision.
  **Update 2026-10-21 (W2a completion, recorded completion text):** the shared locator also drives *output*. The
  grounder copies the same locator passages in several batches and under regions it was not sent. For TCM
  qi_blood_stagnation, 49,769 of 103,051 grounding output characters repeat another batch's block, and 18 blocks were
  dropped as "region not sent in this batch". The replies that hit the 4,096-token completion limit (2-10 per turn) and
  the slowest calls (170-709 s) are mostly such copies (`audits/vision_critical_path_20261018/w2a/paid/step1_findings.md`,
  "Steps 2-3 completion"). This makes the candidate the main grounding latency driver, not only a cost item.

- **Grounding requests have no timeout: promoted to RC-24 (2026-10-21; see the entry below).**

- **A provider error body becomes a silent empty answer (candidate, 2026-10-20).** `rag/llm/chat_model.py`
  `Base._async_chat` (939-944, vendored at the same path) returns `("", 0)` when an HTTP 200 reply has no choices or
  no message content, for example an OpenRouter error body: no `**ERROR**` text, no retry, no log line. On TCM's
  path (`OpenAI_APIChat`, factory `OpenAI-API-Compatible`) the Stage-2 answer would then be empty and the
  faithfulness check skipped, with the turn reported as successful. Found by code reading in the W2a paid-variant
  review (`audits/vision_critical_path_20261018/w2a/review_paid_r2.md` #1); not observed in production logs. The lab
  harness detects such replies (`empty` / `error_body` in `harness/w2a_step0.py`) and stops.
  **Fixed in the fork 2026-10-20** (invariant 188, `6fdb3e945`; design `ragflow_p1`
  `docs/develop/prodbug_round2_DESIGN.md` §12; operator scope "core + consumers"):
  - A reply without choices raises a provider error, classified by its in-body status code rather than its
    prose. This covers the plain chat, tools and vision paths, and both the OpenAI-compatible and LiteLLM
    classes.
  - Empty content that ended in `content_filter` or `error` raises; any other empty answer stays "" with a
    WARNING.
  - The tools max-rounds fallback retries its own call instead of re-running the tools.
  - `LLMBundle` passes `**ERROR**` text on whole.
  - Six consumers no longer take error text as content: faithfulness repair and revise, window merge, tool
    memory, wiki page text and the skill label.
  - Pins: `test/unit_test/rag/llm/test_provider_reply_errors.py`, 31 cells; 29 fail on the old code and the
    other two are controls.
  - Production status: fixed in the fork, deployed 2026-10-21.
  - **Lab: not re-vendored yet.** The change touches `chat_model.py`, `cv_model.py`, `llm_service.py`,
    `answer_faithfulness.py`, `generator.py`, `wiki.py` and `dataset_skill_generator.py`. It changes the
    answer path the W2a run measures; `w2a_step0.py`'s `empty` / `error_body` detection would see retried
    errors instead. Re-vendor between W2a runs; `generator.py` needs a 3-way merge, because the vendor copy
    predates fork changes.
- **Tools path: an empty answer without tool calls fails as a GENERIC error (candidate, 2026-10-20; pre-existing
  in the fork and upstream; fixed in the fork 2026-10-20, `633103494`, deployed 2026-10-21; lab re-vendor pending
  together with invariant 188).** `rag/llm/chat_model.py` `Base.async_chat_with_tools` (fork `:732`) and
  the LiteLLM equivalent do `ans += message.content`. With `content=None` and no tool calls this raises
  `TypeError`, which is classified GENERIC. So an empty answer that ended in `content_filter` or `error` never
  reaches invariant 188's `check_empty_answer`, and a plain empty answer becomes `**ERROR**` text instead of "".
  Found by the invariant 188 review r2 (F4). Fix (fork, design §12 item 7): every round's reply goes through
  `check_tool_round_reply` (the rules of the non-tools paths). Its error is retried in place on the round's own
  history; the first version let it escape to the outer retry, which re-ran every tool that already ran.
  Pins: five tools-path tests in `test_provider_reply_errors.py`, all failing on `6fdb3e945`.

- **RC-1:** `rag/nlp/search.py` `insert_citations` (1685) picks citations with `list(set([str(ii) …]))[:4]`, so the
  choice depends on the hash seed. This is PB-2's defect class, on the chat answer path; it was not exercised by the
  retrieval matrix. Production status: fixed in fork `462a10720` (chunk order, no set), deployed 2026-10-19. Not taken into the lab: it
  changes which citations an answer gets (a behaviour change), so it needs its own decision.
  - **Lab status (2026-10-26, r34 step 3a, `revendor_r34_step3a.md`):** taken (operator, 2026-10-25); the vendor carries `462a10720` (target `e2261192e`, now `88c02dfb0`), deployed 2026-10-26 20:57 UTC (`b1ca2e4a2`).
- **RC-2:** `rag/llm/rerank_model.py` `_encode_image_for_jina` (541-542) returns `None` on any encode exception
  without logging. The candidate silently goes text-only, or becomes an empty-text `/score` document when it has no
  OCR text. Production status: fixed in fork `462a10720` (logged at WARNING), deployed 2026-10-19. Not taken into the lab yet.
  - **Lab status (2026-10-26, r34 step 3a, `revendor_r34_step3a.md`):** taken with RC-1 (operator, 2026-10-25), deployed 2026-10-26 20:57 UTC (`b1ca2e4a2`).
- **RC-3:** `rag/nlp/search.py` `_rerank_candidates_post_fusion` (2080-2085) logs an `id2image` failure at DEBUG only.
  The candidate silently loses its image. Production status: fixed in fork `462a10720`, deployed 2026-10-19. Lab fix 2026-10-19 (operator:
  take it, fork wins): the fork's hunks re-vendored byte-equal (vendored `search.py:2086-2099`: the failure at
  WARNING, and an `id2image` that answers `None` logged at WARNING). Pin
  `test_prodbug_rerank_refusal.test_t10_an_image_that_cannot_be_loaded_is_logged_at_warning`, mutants M117, M118.
  Vendored-file record: `rag/nlp/search.py` (`register` + RC-3).
- **RC-4:** the hosted Jina `/v1/rerank` multimodal branch of `JinaRerank.score_multimodal`: whether Jina's hosted
  preprocessing refuses the same images is unknown. Neither the lab nor production uses it.
- **RC-5:** `rag/svr/task_executor_refactor/dataset_structure_merger.py` `_save_build_time` (295-314) inserts a
  `kg_build_meta` row with no content and no vector. On Qdrant `_make_point` raises `missing_dense_vector`
  (`rag/utils/qdrant_conn.py:957`), `insert` returns it as an error list (1631-1632), and the caller ignores the
  result (314), so `_load_build_time` never finds the row. Code read by the main session 2026-10-15; production reach
  not verified. Found while planning the PB-3 remedy (`audits/go_query_seam_20261008/fq21_remedy_b_plan.md` §7).
  Production status (2026-10-23): since fork invariant 172 the caller raises on the error list, so every structure
  merge ended -1 (latent: production runs no structure tasks). Fixed in fork `0919d8ad5` (invariant 193, with
  RC-6): the watermark is written with `available_int: 0`, and Qdrant stores it with a zero vector. Deployed
  2026-10-23 14:42 UTC.
- **RC-6:** the same class (vector-less row, insert error list ignored or unchecked), code-read by the planning agent
  and the codex review, not re-verified: deletion meta (`dataset_structure_merger.py:255-266`); the `dataset_graph`
  meta row (`knowlege_compile/structure.py:2785-2802`); the wiki map-state marker (`wiki.py:1076-1085`, content `"{}"`);
  the wiki storage row (`file_commit_service.py:105-125`; its `try` catches exceptions, not the returned error list).
  - **Production status (2026-10-23):**
    - **Verified as a live regression** (fork round 3, `prodbug_round3_PLAN.md` S0). Since fork invariant 172
      (2026-10-08), `record_doc_deletion` raises on the refusal, so `DocumentService.remove_document` returns False
      before its purge. Every document delete in a KB with a text collection failed (web, REST, file manager).
      The server logs show no delete attempt since 10-08.
    - **Fixed in fork `0919d8ad5`** (invariant 193). `_make_point` gives a zero vector to one closed set of
      bookkeeping kinds when `available_int` is the number 0: `knowledge_graph_kwd` subgraph, graph, doc_deleted,
      kg_build_meta or dataset_graph; `compile_kwd` wiki_map_state or wiki_map_state_meta. The marker writer sets
      `available_int: 0`. Pins: `test_qdrant_bookkeeping_rows.py`, 20 cells including `remove_document` reaching
      its purge; mutants M1-M9 killed.
    - **Deployed** 2026-10-23 14:42 UTC.
    - **Still open:** the wiki map-state and dataset-graph meta writers ignore insert's error list (round 3 S5).
      The wiki storage row is dead (`"minio"`).
  - **Lab:** the vendored `qdrant_conn.py` and `dataset_structure_merger.py` carry the old code. Re-vendor them.
- **RC-7:** `api/db/services/document_service.py` `doc_upload_and_parse` ignores `insert`'s error list (2363) while
  crediting the chunk counts. Not re-verified.
  Production status (2026-10-23, fork round 3, `prodbug_round3_PLAN.md`): dead code, with no caller anywhere in the
  repository. Recorded, not fixed. The live add-chunk and update-chunk routes are fixed (invariant 198, below).
- **RC-8:** `rag/nlp/search.py` `retrieval_by_toc` (2882) and `retrieval_by_children` (2943-2976) start `vector_size = 1024` and gives a fetched chunk
  without a vector a `[0.0]*vector_size` placeholder; `dialog_service` (233-264) takes `dim` from the first non-empty
  vector, so a 1024 placeholder before a 2048-dim chunk zeroes every hydrated vector of the answer's citations. Latent
  for any vector-less chunk; becomes reachable with the PB-3 remedy (fixed in that plan, pin B11). Not re-verified.
  Production status (2026-10-23, fork round 3): already fixed in fork `109e9bfbf` (invariant 184; `search.py` gives
  `[]`, pin B11).
- **RC-9:** `common/string_utils.py` `chunk_embedding_text` (139): a `question_kwd` of blank strings (e.g. `["", ""]`)
  joins to `"\n"`, which is truthy, so the row's real content is ignored and it embeds as `"None"`. `chunk_api.update_chunk`
  already drops blank questions (`chunk_api.py:1347`); other writers do not. Lab count 0; production count not verified.
  Fixed in the lab by the PB-3 remedy (blank questions dropped; plan v3 C1, pin B1).
  Production status (2026-10-23, fork round 3): already fixed in fork `109e9bfbf` (invariant 184).
- **RC-10 (performance):** the text collection has payload indexes only on `content_with_weight` (text) and
  `text_lexical_generation_kwd` (keyword) — production and lab alike (read-only, 2026-10-15) — while every text
  similarity leg filters on `kb_id`, `available_int` and `is_empty` of `artifact_group_kind`/`navigation_kind_kwd`.
  Unindexed, Qdrant evaluates these from on-disk payload during filtered HNSW. Measured on a lab scratch copy
  (`audits/go_query_seam_20261008/q1e3/fq21b_measure/r20261015t182836/`, Qdrant time, tcm-q7): dense leg with the
  `kb_id` filter only 0.29 s; with the full base filter 1.88 s (filter matches 40,764 of 375,306 points); with the PB-3
  query clause 4.09 s; exact brute force ~4.4 s. The sparse leg is 0.2-0.3 s throughout. Candidate fix: payload
  indexes for the filter fields at `create_idx` (fork `qdrant_conn.py`; the Go gateway's `checkPayloadIndex` admits
  only the two current ones). Measured with the indexes in place on a scratch copy (run `r20261015t201548`, same
  directory): keyword indexes on `kb_id`, `artifact_group_kind`, `navigation_kind_kwd`, `doc_id` and an integer index
  on `available_int` take the tcm-q7 dense leg with the base filter from 4.87 s exact / 1.92 s approximate to
  0.06 s / 0.01 s (tcm-q8 4.71 → 0.03 s, tcm-q1 5.45 → 0.03 s exact), the sparse leg from 0.19 s to 0.01 s, and the
  leg with the PB-3 clause from 4.5 s to about 0.9 s (its `content_with_weight` condition has only a text index).
  Filter match counts are unchanged in every state and exact answers are equal to the unindexed ones except for which
  of the points tied at the 1,024 cut-off are returned. Dropping the indexes again restores the slow timings.
  Also found: in the unindexed collection the approximate tcm-q7 dense leg returned only 68 results, all PB-3 rows
  (exact search returns 1,024); after a forced HNSW rebuild it returned 1,024.
  - **Production status (2026-10-24, fork round 3 S6):** fixed in fork (invariant 200), not deployed. The
    commit hash is in the fork audit entry of the same day.
    - Text collections: keyword indexes on `kb_id`, `doc_id`, `artifact_group_kind`, `navigation_kind_kwd`,
      `compile_kwd` and `knowledge_graph_kwd`, plus an integer index on `available_int`.
    - Vision collections: `kb_id`, `doc_id`, `available_int`, `artifact_group_kind`, `navigation_kind_kwd` and
      `vision_context_only_b` (bool).
    - The indexes are created with a new collection only, never on a request. Existing collections get them from
      `scripts/ensure_qdrant_filter_indexes.py --apply` (operator, in a quiet window; decision D-B2). A read-only
      dry run on 2026-10-24 found the production text collection and all 8 vision collections missing every one.
  - **Lab steps:** before re-vendoring `rag/utils/qdrant_conn.py`, widen the gateway's `checkPayloadIndex`
    (`internal/ingestion/forkindex/gateway.go`) and its L-invariant in `go_lab_rebase_prompt.md` to admit these
    fields and schema types. Otherwise every new lab collection refuses its own indexes; the fork only logs that
    at WARNING.
  - **Lab status (2026-10-26, r34 step 3a, `revendor_r34_step3a.md`):** `qdrant_conn.py` at inv-200 vendored and the gateway's `/index` checks widened to the inv-200 lists (G2), deployed 2026-10-26 (`52390f31…`, `b1ca2e4a2`); new lab collections get the indexes. Existing lab collections still lack them: `ensure_qdrant_filter_indexes.py` dry run next (design §6).
  - **Lab status (2026-10-27, r34 lab data steps, `revendor_r34_step3a.md` §12.1):** applied on all 12 lab text and vision collections (12/12 `complete`, 29.9 s), matching production's schema; TCM retrieval smoke 15.2 s → 6.1 s, reranked 34.7 s → 17.4 s, same top scores.
- **RC-11 (verified, 2026-10-15):** parent ("mother") chunks are never stored on Qdrant. `rag/svr/task_executor_refactor/
  chunk_service.py` `_create_mother_chunks` (373-406) keeps only an allow-list of fields, which drops the `q_<dim>_vec`
  vector; `_make_point` then raises `missing_dense_vector` (`rag/utils/qdrant_conn.py:957`), `insert` returns it as an
  error list, and `_insert_mother_chunks` (408-427) ignores the result. The legacy path (`task_executor.py:2783-2801`)
  builds them the same way. Production: 8 points lack `content_ltks` with `available_int` 0, all GraphRAG checkpoints
  (read-only counts), so no mother chunk exists in production; any parent-child dataset retrieves no parent text.
  Found by the PB-3 remedy C0 audit (`audits/go_query_seam_20261008/fq21_remedy_b_c0_audit.md`).
  - **Production status (2026-10-23, operator decision D-B3: fail loudly now, embed parents in a feature round):**
    fork `6a7dadf60` (invariant 198), deployed 2026-10-25 with inv-194..202 (corrected 2026-10-30, triage r5).
    - `ChunkService._insert_mother_chunks` and the legacy `insert_chunks` end the task with
      `progress(-1, "Insert parent chunk error: ...")` and raise when the store refuses a parent batch.
    - Effect: a KB with a children delimiter fails its parse on Qdrant. In production that is one KB (`Astro_Auto`)
      with 2,630 never-started documents and 0 points (read-only probe 2026-10-30; the earlier "13" was stale).
      Do not parse it until parents are embedded (D-B3 feature round).
    - Readers of parent text: `Dealer.retrieval_by_children` from chat (`dialog_service.py`), the harness search tool
      (`rag/advanced_rag/harness/tools/search.py:106`) and the agent retrieval tool (`agent/tools/retrieval.py:211`).
  - **Lab status (2026-10-26, r34 step 3a):** the vendored task paths carry inv-198 (target `e2261192e`), deployed 2026-10-26 (`b1ca2e4a2`). The add-chunk half is a Go route in the lab: Go already refuses without a count credit, but a refused add-chunk leaves its stored image behind (`internal/service/chunk/chunk.go:1502-1546`; `revendor_r34_enumeration.md` row `6a7dadf60`). Lab defect, ported in a 3b slice.
  - **Fixed in the fork (2026-11-03), not deployed:** fork `a9f24b4cd`, invariant 227 (D-B3 feature round), design
    `audits/prodbug_round4_20261025/design_RC11.md`, enumeration `enum_RC11.md`. The four embed sites (standard and
    dataflow, both executors) encode each distinct parent text with the children's formula and carry the vector on the
    children under `mom_q_vec`; `ChunkService._create_mother_chunks` is the one builder (legacy calls it), pops the key
    and gives the parent its vector and `mom_kwd = "mom"`. `mom_kwd` is excluded by the document toggle and by
    `list_chunks` (search and `?id=`). Codex gpt-6-astra: plan 3 rounds, code r2 SHIP; 24 mutants; full gate EXIT=0.
    Deploy = API + executor restart; then `Astro_Auto` may be parsed (operator decision). New pre-existing items from
    its enumeration: RC-80..RC-83.
  - **Lab steps:** re-vendor `embedding_utils.py`, `embedding_service.py`, `dataflow_service.py`, `chunk_service.py`,
    legacy `task_executor.py`, `rag/utils/chunk_identity.py`; the lab Go `List`/`SwitchChunks`
    (`internal/service/chunk/chunk.go:899, 1069`) need `mom_kwd` (and `artifact_group_kind`) in the list exclusion,
    see RC-83.
  - **Lab status (2026-11-05, r36):** vendored at fork `22bb64331` (`a4750ba1f`), not reached: the plan refuses
    `parent_chunks` (`canonical_plan.py`) and the index refuses `mom` rows (`canonical_index.py`); existing refusal
    pins cover it. The Go `List`/`SwitchChunks` `mom_kwd` exclusion stays open as RC-83. Deployed 2026-11-05.
- **RC-12 (candidates from the same audit, not re-verified):** community-report rows get no vector and the insert raises;
  `knowlege_compile/structure.py:2877` relation rows never get a vector, so their mixed batch fails; about a dozen wiki
  and skill meta rows fail on Qdrant with the result ignored (see the C0 audit for sites).
  - **Production status (2026-10-23, fork round 3):** still open. The community-report and relation rows still lack
    vectors. Production has no structure templates and no community reports, so it is latent.
  - **Since fork `6a7dadf60` (invariant 198):** the dataset-graph writer raises on a refused entity/relation batch
    instead of dropping it. The structure compile runner (`runner.py:320-338`, was `597-614`) logs that error and
    continues (pre-existing containment).
  - **Triage r5 (2026-10-30, Grok-reviewed):** wider than listed.
    - The dataset-graph ENTITY rows are vector-less too: the runner never passes `embd_mdl`. Relation rows never get
      a vector at all.
    - `rebuild_dataset_structure_graph_json` writes its meta row first and leaves it behind on a refused batch,
      which its own comment forbids.
    - `run_corpus2skill` and `delete_skill` delete the old skill rows, then lose the refused re-insert and report
      success (data loss on Qdrant). Draft delete-then-insert has the same shape.
    - Site table and fix order: fork `docs/develop/audits/prodbug_round4_20261025/triage_r5_register.md`.
  - **The bookkeeping kinds are fixed** (invariant 193, RC-6).
  - **Data-loss slice fixed in the fork (2026-11-01), not deployed:** fork `a3a1b47f8`, invariant 213, design
    `audits/prodbug_round4_20261025/design_RC12_delete_before_insert.md`. `run_corpus2skill` inserts first, reads
    the new ids back and sweeps only the stale ids; `_wiki_persist_draft` has no pre-delete; `delete_skill` checks the
    parent read and both rewrites; `ESConnection.insert` answers an error, not `[]`, after all attempts timed out.
    Visible effect on Qdrant: a skill run now ends -1 "store refused N of N rows" instead of a false "built", until
    (b) makes skill rows storable. (b) and (c) stay open. Found while doing it: RC-53..RC-56.
  - **(b) fixed in the fork (2026-11-03), not deployed:** invariant 228, design
    `audits/prodbug_round4_20261025/design_RC12b.md`, enumeration `enum_RC12b.md` (Codex gpt-6-astra: enumeration
    r1 REVISE; plan r1 REVISE, r2 PROCEED; code r1 SHIP WITH FIXES, r2 SHIP WITH FIXES with one recorded gap, RC-89).
    - Closed set (now `rag/utils/vectorless_rows.py`): kg `community_report`; compile `skill`, `skill_all`,
      `wiki_refine_failure`, `wiki_doc_page_source`, `wiki_plan_group`, `wiki_map_extract`, `wiki_reduce_result`,
      `wiki_compilation_plan`, `wiki_mode_meta`, `wiki_entity`, `wiki_relation`, `raptor_graph`,
      `wiki_commit_content`. The writers write `available_int` 0. These rows get an empty `text_lexical` vector, so
      they add nothing to Qdrant's IDF statistics.
    - Operator decision: the wiki graph rows stay vector-less at 0. They leave ES chat full-text; their reader is a
      filter + payload text match.
    - The five delete-then-insert writers (refine failure, reduce, plan, page graph buckets, RAPTOR graph) and both
      tracking writers (doc page source, plan group) go through `replace_rows`: list, insert, check the answer,
      sweep stale ids.
    - The other wiki writers handle a refused write like an exception.
    - `_wiki_refine_page` no longer updates by a bare slug. Before, that rewrote the failure marker into a duplicate
      page; live on ES.
    - `wiki_refine_failure` is in reset/clear.
    - `switch_chunks`/`update_chunk` refuse ids that are not chunks of the document.
    - Correction to triage r5: invariant 58 does not keep compiled rows out of chat; it covers only the
      visual-graph universe.
    - **Production steps:** restart (API + executors) and a web build; no data step (Qdrant holds none of these
      rows).
    - **Lab:** re-vendor `vectorless_rows.py`, `doc_store_replace.py`, `text_lexical.py`, `qdrant_conn.py`, the
      skill, wiki and RAPTOR writers, `chunk_api.py`, `dataset_api_service.py`, `file_commit_service.py`, plus
      `web/src/pages/dataset/compilation/utils/skill-tree.ts`.
  - **(c) fixed in the fork (2026-11-04), not deployed:** fork `9e5f56c6c`, invariant 229, design
    `audits/prodbug_round4_20261025/design_RC12c.md`, enumeration `enum_RC12c.md`. Reviews (Codex gpt-6-astra):
    enumeration r1 REVISE; plan r1 REVISE (all on the ownership change, split out as (d)), r2 PROCEED WITH FIXES;
    code r1 and r2 SHIP WITH FIXES, all taken.
    - Structure-compile entity/relation rows (`compile_kwd`) are structure-API rows. Every KGSearch leg,
      `get_relation` and GraphRAG `del_edges` exclude `compile_kwd`.
    - Chat, agent and SDK retrieval (`Dealer.retrieval`) exclude kg entity/relation by equality (operator decision:
      chat too).
    - The GraphRAG wipe (default kind list) keeps them, and the visual-graph alignment skips them.
    - Fixed in passing: `KeyError('entity_kwd')` on a structure hit in KGSearch, which failed the chat/agent turn
      on Qdrant (code reading); the GraphRAG wipe deleting every structure row; visual-graph refresh failing closed.
    - Contract in `rag/utils/structure_rows.py`. On OceanBase/SeekDB it warns once per process, because it cannot
      express the exclusion.
    - **Production steps:** restart (API + executors); no data step (production has no structure templates).
    - **Lab:** re-vendor `rag/utils/structure_rows.py`, `rag/nlp/search.py`, `rag/graphrag/search.py`,
      `rag/graphrag/utils.py`, `rag/visual_graph.py`, `api/apps/services/dataset_api_service.py`. The Go KG pipeline
      needs its own exclusion (RC-93).
  - **(d) open (operator split, 2026-11-03):** the dataset-row ownership change.
    - The per-parse writer W4 (`_struct_upsert_dataset_graph_json`) and the merge task W5
      (`dataset_structure_merger`) write the same row ids. W4 is vector-less: Qdrant refuses its batch ("FAILED" in
      progress). On ES it overwrites W5's vectored rows and stamps the KB id as provenance.
    - Operator decision: W5 owns the rows; a W5 merge is queued where W4 ran.
    - First, the pre-existing W5 defects must be fixed (design_RC12c §6, all verified):
      - structure rows carry no `create_timestamp_flt`, so incremental runs skip every new row after the first
        build; the watermark is the build end time;
      - incremental merges drop earlier contributors' provenance;
      - a per-kind task consumes the whole KB's deletion markers;
      - auto and API merges are not serialized;
      - W2's dataset-scope dedup and alias rewrite rewrite dataset rows with `scope="doc"`.
    - The trigger must come from the actual compile selection, and structure merge tasks must reach a consumer
      (RC-96).
    - The per-kind structure wipe misses W4 relation rows (no `compilation_template_kind_kwd`).
    - Candidate direction: every W5 run is a full rebuild per template under a lock.
  - **(d-core) fixed in the fork (2026-11-04), not deployed:** fork `22bb64331`, invariant 230, design
    `audits/prodbug_round4_20261025/design_RC12d_core.md` r3 (plan r1/r2 REVISE, r3 PROCEED WITH FIXES); code review
    Codex gpt-6-astra r1/r2 SHIP WITH FIXES, all closed; gate EXIT=0. W5 owns the dataset rows under the KB lease
    `structure_dataset:{kb}`: every owned pair is rebuilt or emptied via `replace_rows`, and the published set feeds
    KB-wide compiled expansion. W2 is doc-scoped and W4 is removed; the watermark and markers are retired. Structure
    tasks are routed to `common` with a KB anchor. Explicit trigger only. Also fixed: `api.db.VALID_PIPELINE_TASK_TYPES`
    lacked the structure types, so every structure completion log raised. Deploy: API server first (`migrate_db`
    adds `Knowledgebase.structure_published`), then the executors.
  - **(e) open (operator split, 2026-11-04):** automatic trigger, coalescing, pause, lost-message recovery and
    durable dirty state (`design_RC12d.md` D3/D4/D6 enqueue). Starts with an enumeration of the task layer's state
    transitions, seeded with `design_RC12d.md` §9-§10. Until then, dataset rows and the published set stay as the
    last explicit merge left them (accepted freshness regression for `dataset_merge` templates; production has none).
  - **Lab status (2026-11-05, r36):** (a), (b), (d-core) writers and W5 merges are vendored and dead in the lab
    (RAPTOR and `structure_compile` refused in plan; the lab's structure merges are Go-native). (c) ported:
    `internal/forkquery` leaf flag on `textSearchLeaf` and `documentScrollLeaf` only, never on the vision leaves
    (`TestStructureRowExclusion`, mutants gm1-gm4 killed; gate 8: 13/13 text hybrid searches carry the clause, 0
    refusals). (d-core) answer mode: nullable `entity.Knowledgebase.StructurePublished` (`structure_published text NULL`,
    O2 option A; A1/A2 cells), column added by `ragflow_server --migrate` at deploy. Agentic KB-wide compiled-expansion
    turn not run post-deploy (open). Commits `b03eeb747`, `5a0952e1c`; deployed 2026-11-05.
- **RC-13 (verified by review, 2026-10-16; pre-existing in the fork):** dataflow rows can reach Qdrant without a dense
  vector and fail their whole insert batch with `missing_dense_vector`. `rag/flow/tokenizer/tokenizer.py:87` (fork) skips
  embedding when its text field is empty or table-tags only, while `dataflow_service.py:145` and `task_executor.py:2322`
  fill vectors only when no chunk of the batch has one (all-or-nothing). Failing shapes: `{"text": "", "summary": ...}`
  with full_text on, empty text with questions only, json rows with empty text, embedding-only rows with text
  `<td></td>`. Also the legacy `run_dataflow` fails on a chunk with no text, questions or summary (fork: KeyError; lab
  remedy B: TypeError in `truncate(None)`), while the refactored executor embeds `""`. Lab reach: none (the lab never
  runs dataflow through the sidecar). Found by review `/tmp/.../review_fq21b_py_fix3.md` (session scratchpad).
  - **Lab: FIXED 2026-10-17** (`c7c089b1b`, merge `ce24f78d4`; design `audits/rc13_dataflow_vector_fill_design.md`;
    reviews gpt-6-astra design r1 and diff r2, no code defect). One rule for both executors,
    `embedding_utils.dataflow_chunks_to_embed`: the chunks that take vectors (`dataflow_chunk_takes_vectors`) and carry
    no `q_<n>_vec` key (`fullmatch`, the store's rule). The batch gates are gone. `DataflowService._embed_chunks` and
    `embed_dataflow_chunks` take and return the full batch, encode and attach only that subset, and return before any
    progress message or model construction when it is empty. The legacy gate moved inside its try. The legacy path
    takes its texts from `EmbeddingUtils.prepare_texts_for_dataflow_embedding` (its own selector deleted). Pins B17
    (12, whole tokenizer output inserted through the store; shapes S1-S9 of the design), mutants M49-M58.
    Recorded gaps: S6 is pinned for "one vectored row + one row that takes none" only (not "no row takes vectors");
    the fill applies no title weighting (`filename_embd_weight`), so W1-embedded and filled rows of one document differ
    (operator, 2026-10-18: not applied, no benefit seen; the weight is the pipeline Tokenizer node's setting, default
    0.1, which the executors cannot read); rows filled from `""` (json rows without text) may be refused by some
    embedding providers and then fail as a caught embedding error instead of at insert.
  - **Production fix (to carry over; an adaptation, not a copy; fork 750acf7cb):** the fork has no
    `dataflow_chunk_takes_vectors` (PB-3 remedy B), so its rule is "no `q_<n>_vec` key" alone (without PB-3 it then
    encodes rows without evidence text as `""` or markup, as it already does when it embeds a whole batch).
    1. `rag/svr/task_executor_refactor/embedding_utils.py`: add `dataflow_chunks_to_embed(chunks)` (chunks without a
       key fullmatching `q_\d+_vec`).
    2. `rag/svr/task_executor_refactor/dataflow_service.py`: delete the batch gate (147) and always call
       `_embed_chunks` (258); in it, select the subset first inside the try, return `(chunks, token_consumption)` when
       empty, and move the text preparation (276), the count check (295) and `attach_vectors` (298) to the subset;
       still return the full batch.
    3. `rag/svr/task_executor.py` legacy `run_dataflow`: move the gate (2284) inside the try as "subset non-empty";
       replace the selector `o.get("questions", o.get("summary", o["text"]))` (2304, KeyError on a chunk without
       text) by `EmbeddingUtils.prepare_texts_for_dataflow_embedding` over the subset; move the count assert (2319)
       and the attach loop (2320-2322) to the subset.
    Pins to port: B17's whole-output insert for both executors, S5/S5b (selector), S6 (no model built), S9 (caught
    error).
- **RC-14 (verified in the lab image 2026-10-18; pre-existing in the fork):** non-string text reaches the dataflow
  executors. (a) Both executors normalize a `markdown`/`text`/`html` pipeline output to `[{"text": [payload]}]` (a
  list): `truncate` raises `TypeError: argument 'text': 'list' object cannot be converted to 'PyString'` (lab image,
  probe), so every such document fails embedding (caught: progress -1, no insert), and `dataflow_chunk_content` would
  store the Python repr `"['...']"` as `content_with_weight`. Upstream fixed the legacy copy in `db7481154` (#18921).
  (b) The email parser's `.msg` branch sets `text` to `msg.htmlBody` when the plain body is empty; extract_msg 0.55.0
  gives it as bytes, so json output fails the same way and markdown/text output silently drops the body. No other
  producer of non-string `text`/`questions` in `chunks`/`json` output was found (extractor, parser boxes, compiler).
  - **Lab: FIXED 2026-10-18** (`7fd66f6cd`, `25ea2b03d`, `d094338d1`, merge `3d4bae995`; design
    `audits/rc14_rc15_dataflow_text_design.md`; reviews gpt-6.1-sol design r1/r2, diff r1/r2). Both normalizations
    give `[{"text": payload}]`; the `.msg` branch decodes a bytes body with the email decoder (since RC-18, `ec0e56795`: upstream's nested `_decode_payload`)
    (`"utf-8"`, then the fallback chain). Pins B18 N1-N4 per executor, E1-E3; mutants M87-M92, M96.
  - **Production fix (to carry over; fork 750acf7cb):**
    1. `rag/svr/task_executor_refactor/dataflow_service.py:250-254` (`_normalize_chunks`) and
       `rag/svr/task_executor.py:2262-2268` (legacy `run_dataflow`): `[{"text": chunks[<type>]}]` instead of
       `[{"text": [chunks[<type>]]}]` (upstream `db7481154` for the legacy copy).
    2. `rag/flow/parser/parser.py`: after taking `msg.htmlBody` (:1355-1356), decode it when it is bytes with
       `_decode_payload(<body>, "utf-8")`, the decoder upstream `16b8f9bf8` puts at the top of `_email` (see RC-17,
       RC-18).
    3. The vendored `test_dataflow_service.py` asserts of the list shape (lab :209/:214/:219) become the string shape.
    Pins to port: B18 N1-N4 (both executors), E1-E3.
- **RC-15 (verified by review 2026-10-17; pre-existing in the fork):** the dataflow text selector takes `questions`
  first even when they are markup only (and `summary` before `text` likewise), while the embedding text rule
  (`chunk_embedding_text`) skips questions without text: `{"questions": "<td></td>", "text": "Real"}` takes a vector
  because of its content and is encoded from `"<td></td>"`.
  - **Lab: FIXED 2026-10-18** (same commits and merge as RC-14). `prepare_texts_for_dataflow_embedding` takes the first
    of `questions`, `summary`, `text`, `content_with_weight` with evidence text (`has_evidence_text(None, value)`), else
    the first truthy one (today's choice, so no new `""` reaches a provider), else `""`. The raw field is encoded, as
    before. Pins B18 Q1-Q8 (selector) and Q1/Q6/Q6b/Q6c/Q7 end to end per executor; mutants M93-M95, M101-M102; M54
    re-targeted. Recorded gap: a row with no field carrying evidence text that still takes a vector (not a chunk row)
    is encoded from markup, as before.
  - **Production fix (to carry over; fork 750acf7cb):** the same rule in
    `rag/svr/task_executor_refactor/embedding_utils.py:107` (selector line) and in the legacy inline selector
    `rag/svr/task_executor.py:2304` (`o.get("questions", o.get("summary", o["text"]))`), which RC-13's production
    fix replaces by the shared selector anyway. Pins to port: B18 Q1-Q8.
- **RC-16 (verified 2026-10-18; pre-existing in the fork and upstream):** `rag/flow/extractor/extractor.py:107-108`
  appends the result of `_build_TOC` even when it is None (an empty TOC from the model, `:76`). The flow tokenizer
  drops None items, but a pipeline that ends at the Extractor with `field_name=toc` hands None to both executors:
  the extractor's own output test raises `'NoneType' object is not subscriptable`, and the executors fail in
  `dataflow_stored_view` (caught embedding error, document not indexed). Observed before the fix (B19 T1).
  - **Lab: FIXED 2026-10-18** (`57d4fc6cc`, merge `ec0e56795`; design `audits/rc16_rc18_extractor_email_design.md`;
    reviews gpt-6.1-sol design r1/r2, diff r1). `if toc:` before the append. Pins B19 T1 (extractor and both
    executors), T2; mutant M103.
  - **Production fix (to carry over; fork 750acf7cb):** `rag/flow/extractor/extractor.py:107-108`: `if toc:` before
    `chunks.append(toc)`. Pins to port: B19 T1/T2.
- **RC-17 (verified 2026-10-18; pre-existing in the fork):** the `.eml` body is read from the outer message in every
  part: `_add_content(m, content_type)` calls `msg.get_payload(decode=True)` and `msg.get_content_charset()`
  (`rag/flow/parser/parser.py:1299-1300`, `:1303-1304`) instead of `m`. For a multipart mail the payload is None and
  `None.decode` raises an uncaught AttributeError: the parser fails on most real mail with the body field.
  - **Lab: FIXED 2026-10-18** (same commits and merge as RC-14). `_add_content` reads the part `m`; since RC-18 (`ec0e56795`) it has
    upstream `16b8f9bf8`'s exact shape, which fixed the same bug upstream: each part appends `_decode_payload(...)`
    once (empty or absent payload → `""`; the declared charset first, then utf-8, gb2312, gbk, gb18030, latin1). Pins B18 E4-E7 (declared charset, fallback, multipart/alternative, nested multipart/mixed); mutants
    M97-M100.
  - **Production fix (to carry over; fork 750acf7cb):** take upstream `16b8f9bf8`'s `_email` decoder and
    `_add_content` into `rag/flow/parser/parser.py` (fork `:1285-1304`: the nested `_decode_payload` and the `msg` for
    `m` reads). Pins to port: B18 E4-E7.
- **RC-18 (verified 2026-10-18; pre-existing in the fork):** email attachments and the `.msg` date.
  (a) `.eml` attachments are decoded as `part.get_payload(decode=True).decode(part.get_content_charset())`
  (`rag/flow/parser/parser.py:1324`): a binary attachment (no charset) raises TypeError, a text attachment without a
  declared charset too, a `message/rfc822` attachment (payload None) AttributeError; `.msg` attachments
  `t.data.decode("utf-8")` (`:1364`): a binary attachment raises UnicodeDecodeError, an embedded message
  AttributeError, an Outlook web-reference attachment NotImplementedError (extract_msg's `WebAttachment.data`). Each
  fails the whole parse. Upstream fixed all but the web attachment in `16b8f9bf8` (#19406). (b) The `.msg` `date` is
  stored as a datetime (`date` is in the email parser's default fields): no failure, because
  `api/utils/api_utils.py:54` replaces `json.dumps` process-wide (RC-19), but the END log and any stored copy lose the
  timezone, the raw datetime reaches the store, and the text output drops the date line; `.eml` stores the RFC 2822
  header string. Observed before the fix: B19 A2/A3/A5/A6/A7/A8 errors, M1/M2 failures.
  - **Lab: FIXED 2026-10-18** (`57d4fc6cc`, merge `ec0e56795`; design `audits/rc16_rc18_extractor_email_design.md`).
    `_email` converges on upstream `16b8f9bf8` (its `_decode_payload`, `_add_content` and attachment handling:
    `.eml` decodes only `text/*` attachments, `.msg` keeps a payload only when it is valid UTF-8), with three
    lab-original differences: the `.msg` HTML bytes body decode (RC-14), `t.data` read inside the try that also
    catches `NotImplementedError`, and the `.msg` date as `email.utils.format_datetime(msg.date)` (None stays None).
    A non-text attachment keeps its filename with payload `""`. Pins B19 A1-A8, M1 (through the real
    `Pipeline.run`), M2, M3, D1; every json cell also passes the stock `json.JSONEncoder`; mutants M104-M110, M96-M100
    re-targeted.
  - **Production fix (to carry over; fork 750acf7cb):** take upstream `16b8f9bf8`'s attachment handling into
    `rag/flow/parser/parser.py` (`.eml` attachments `:1324`, `.msg` attachments `:1364`) together with its decoder
    (RC-17); then read `t.data` inside the try and add `NotImplementedError` to the caught exceptions (lab-original),
    and in the `.msg` header block (`"date": msg.date`) use `format_datetime(msg.date)` when it is a datetime
    (lab-original). Pins to port: B19 A1-A8, M1-M3, D1.
- **RC-19 (code-read and probed 2026-10-18; pre-existing in the fork and upstream; not fixed):**
  `api/utils/api_utils.py:54` sets `requests.models.complexjson.dumps = partial(json.dumps, cls=CustomJSONEncoder)`.
  Without simplejson (neither production nor the lab has it) `requests.compat.json` is the stdlib `json` module, so
  importing the fork replaces `json.dumps` for the whole process (`rag.flow.pipeline` imports it through
  `knowledgebase_service`). `CustomJSONEncoder` writes datetimes as `"%Y-%m-%d %H:%M:%S"`, dropping the timezone, and
  any code that relies on `json.dumps` refusing a non-JSON value is silently changed. Probed in the lab image and
  checked read-only in `ragflow_test`. Candidate fix: patch only `requests` (assign a module-level function to the
  requests JSON hook, or pass `cls` where requests bodies are built), never the stdlib module.
  - **Lab: in progress 2026-10-18.** Caller audit (an enumeration reviewed before any design) round 1 rejected by
    review (gpt-6-astra): the sidecar's own encoders `canonical_query.encode_frame`, `canonical_index.py:869` and
    `canonical_plan.py:455` call the patched `json.dumps` (only `canonical.py:326` uses `json.JSONEncoder` directly),
    and CodeExec sandbox arguments, its `requests` body and RDBMS datetime lists were misclassified as safe. Round 2
    (the cap): ACCEPT-WITH-GAPS (the Codex model voted REJECT; the reviewer accepted with three required corrections,
    each confirmed in source): `agent/tools/code_exec.py:112` S → R (stdout falls back to `ast.literal_eval`, which
    can return a set; `normalize_output_value` keeps it), `agent/component/invoke.py:87` P3 → R (JSON-mode argument
    validation with the patched `dumps` runs before the `json=` body at `:236`), `rag/utils/redis_conn.py:203`
    `set_obj` S → U (raw event callers `agent/canvas.py:1086`, `agent_api.py:2379`; failures swallowed). Counts R 15 /
    U 21 / P3 11 / D 19 / S 309 = 375 non-test call sites; 63 `json=` bodies. The design must keep byte-equal output
    where producers are fixed (RDBMS content feeds content-hash document ids) and declare the oracle divergence
    (`q1e_prodbug.materialise_oracle` restores the fork file). Audit, reviews and gaps:
    `audits/rc19_json_dumps_20261018/`.
  - **Round 3 (operator 2026-10-18: another audit round, measured at runtime instead of re-read).**
    - Design: `round3_design.md` v3. Design review r1 REJECT; r2 (the cap) ACCEPT-WITH-CHANGES, F1-F11 written into
      v3.
    - Detector built on branch `rc19/detector`, not merged; head `68df33914`; worktree
      `/home/jo/rf/ragflow_go_rc19_detector`. It is a sidecar-owned `vision_sidecar/rc19_detector.py`, armed by
      `/tmp/rc19_detector.on` inside a container and inert otherwise.
    - Diff review r1 and r2 (the cap): ACCEPT-WITH-CHANGES, all findings fixed. Every mutant is killed except M2-lab,
      which is equivalent on Python 3.13 (`round3/mutants.md`).
    - W1 (the lab suite with the detector armed): same 19 `test_q1e_window` failures as the baseline. No vendor or
      sidecar site fired under test input.
    - Probe P: validate never loads `api_utils`. httpx keeps the stock `dumps`. curl_cffi and httpx2 bind the
      patched one in chunk and index.
    - Lab reach: the R and U sites are agent and API code the Go lab never runs. They stay classified by reading.
  - **PARKED 2026-10-18 (operator: not on the vision critical path; do not forget).**
    - To resume, run the live epochs E0-E3 of `round3_design.md` (merge `rc19/detector`, arm both containers, W3
      ingest and re-parses, W4 retrievals, harvest, revert). Then write `audit_v3.md` and the corrected `rows.json`.
      Then write the fix design and get it reviewed.
    - Fix outline (advisor; `default()` is CustomJSONEncoder's only override, so this is byte-identical on native
      input):
      - delete the patch at `api_utils.py:54`;
      - add `cls=CustomJSONEncoder` at every R and U site, but never next to an explicit `default=`, which shadows
        it;
      - send `json=` bodies as `data=json.dumps(..., cls=CustomJSONEncoder)` with a JSON content type, and give
        `invoke.py:87` the same `cls=`;
      - pin that the stdlib `json.dumps(datetime)` still raises `TypeError` after the fork is imported.
    - **Production fix (to carry over; fork 750acf7cb):** the same outline, in the fork files that match the vendored
      ones. Before rollout, run the detector (or an equivalent wrapper of `CustomJSONEncoder.default`) in production
      once. Production runs the agent, API, sandbox, Invoke, CodeExec, rdbms and graphrag paths the lab cannot
      measure.
- **RC-20 (probed 2026-10-18 in the lab interpreter; pre-existing in the fork and upstream; not fixed):** ExcelProcessor
  date cells. `agent/component/excel_processor.py` outputs `DataFrame.to_dict(orient="records")` (fork `:210`, `:260`,
  `:292`, `:296`, `:383`), whose date cells are `pandas.Timestamp` and, for an empty cell, `NaT`. The canvas renders a
  non-string variable with `json.dumps(v)` (`agent/canvas.py:228`). A fully populated date column serializes only
  because of RC-19's process-wide patch (stock `json.dumps`: `TypeError: Object of type Timestamp is not JSON
  serializable`); one empty date cell raises `ValueError: NaTType does not support strftime` even with the patch
  (`NaT` is a `datetime` instance, `CustomJSONEncoder.default` calls `strftime`), and fallbacks that catch only
  `TypeError` do not catch it. Probe: an xlsx with one date and one empty cell, `pd.read_excel` → `to_dict` →
  `json.dumps(..., cls=CustomJSONEncoder)` and stock `json.dumps`, lab `/lab-python` 3.13. Fix with RC-19 (format
  dates in the producer, `NaT` → `None`); production fix to be recorded with the lab fix.
- **RC-21 (observed 2026-10-19 by fault injection in the lab; pre-existing in the fork, deliberate; not fixed):** a
  failed rerank call silently degrades retrieval. `rag/nlp/search.py` `_rerank_candidates_post_fusion` catches every
  exception of `score_multimodal` (production 750acf7cb `:2206-2222`; vendored `vision_sidecar/vendor/rag/nlp/search.py`
  `:2144-2160` since the 2026-10-19 re-vendor, before `:2134-2150`) and `similarity` (production `:2254-2259`;
  vendored `:2192-2197`, before `:2182-2187`), logs a WARNING and returns the RRF
  order, so `POST /api/v1/retrieval` (and the chat path that calls it) answers code 0 with unreranked chunks. Observed
  in the lab: with `answer-rerank-egress` stopped, a TCM retrieval with production's `rerank_id` answered code 0,
  5 chunks, after 32.3 s, top similarities 0.0122 / 0.0105 / 0.0103 instead of 1.0 / 0.84 / 0.83
  (`audits/vision_critical_path_20261018/w1/w1_evidence.md`). In the lab the WARNING is not visible anywhere: the query
  worker sends fork logs to `/dev/null` (`vision_sidecar/QUERY.md`). The fork's comment records the downstream effect
  (answer mode selection differs from rerank-success runs). Operator decision D8 (2026-10-19): keep the fallback and make it visible. Lab fix scheduled in S2 (the worker reports
  the rerank failure to Go, which logs it at WARNING and marks the answer); production fix (to carry over): log the
  fallback where operators see it and carry the same marker in the response; recorded with the lab fix.
  Lab status (2026-10-22, W2b, `w2b_design.md` §5): the answer-mode worker carries the records as
  `rerank_fallback: [{"kind": "multimodal" | "cross_encoder", "error": str}]` on its `final` and `error` frames
  (`vision_sidecar/ANSWER.md`; no Go reader yet). The query half (worker field on every `result` frame, Go's strict
  decoder, WARNING and the `/retrieval` envelope marker) is slice R1 after the D14 merge; the chat marker and
  WARNING are W2d.
  Lab status (2026-10-23, R1): the query worker carries `rerank_fallback` on every `result` frame
  (`vision_sidecar/QUERY.md`); Go (`internal/forkquery/route`) decodes it strictly, logs a non-empty list at WARNING
  ("fork query rerank fell back to the fused order", request id, kinds, errors) on every outcome, and answers a
  success with a top-level `"rerank_fallback": true` next to `code` and `data`. Shared golden
  `vision_sidecar/testdata/q1_rerank_fallback_result.json` (worker-produced, Go-decoded). Deployed 2026-10-23;
  live cell: with `answer-rerank-egress` stopped a reranked TCM retrieval answers code 0 with the fused order,
  `"rerank_fallback": true` and the api WARNING (kinds `["multimodal"]`); with it started, reranked and unmarked.
  Remaining lab half: the chat marker and WARNING (W2d).
  - **Production status, retrieval half (2026-10-23):** fixed in fork `6a7dadf60` (invariant 197), not deployed.
    - The steps below are applied. A per-request ContextVar records `{kind, error}` in both `except` branches; the
      WARNINGs, the function name and the file are byte-identical.
    - By operator decision D-C1, the marker is also on `POST /datasets/search`, `POST /datasets/<id>/search` and
      `POST /searchbots/retrieval_test`.
    - A success answers a top-level `"rerank_fallback": true`. It is never inside `data`, never on an error, never
      stored.
    - The chat path opens no record, so it waits for W2d.
  Production fix steps, retrieval half (another session applies them in the fork): (1) in `rag/nlp/search.py`
  `_rerank_candidates_post_fusion`, record each fallback (kind and error) on the request (for example a
  contextvar set in both `except` branches next to the existing WARNING, reset at the start of
  `Dealer.retrieval`); the WARNING itself already reaches the fork's server log; (2) in the `POST /api/v1/retrieval`
  route (`api/apps/restful_apis/chunk_api.py`, the `get_result(data=ranks)` success return inside the route's
  `try`), add a top-level `"rerank_fallback": true` next to `code`/`data` when a fallback was recorded, never inside
  `data` and never stored; (3) pin it with a failing rerank model (the route answers the marker) and a healthy
  one (no marker). The chat half's steps are recorded with W2d.
- **RC-22 (code-read 2026-10-19 by the re-vendor review; same code in the fork; fixed 2026-10-19):** the dataflow vector
  rule can disagree with the store on a compiled chunk. `rag/svr/task_executor_refactor/embedding_utils.py`
  `dataflow_stored_view` (vendored `:57-67`, fork `:57`) builds the view `dataflow_chunk_takes_vectors` (`:70-76`)
  decides on from content, questions, label and `content_ltks` only; it drops `compile_kwd`. Since PB-4,
  `is_chunk_row` of the stored row is false for a row with `compile_kwd`, so a dataflow chunk carrying `compile_kwd`
  without evidence text would get no vectors from the executor and then be refused by the store
  (`missing_dense_vector`). Reach: suspected only; no known vendored dataflow component emits `compile_kwd` in its
  output chunks (the compiler writes compiled rows directly through `_struct_upsert_*`). Fix: carry `compile_kwd`
  into the view. **Fixed 2026-10-19** in the fork (invariant 185 d, pin `test_rc22_the_stored_view_carries_compile_kwd`)
  and re-vendored byte-identical (lab pin of the same name in `test_prodbug_index_writers.py`; it failed before the
  fix). Production status: fixed in the fork, deployed 2026-10-21.
- **RC-23 (code-read 2026-10-19 by the W2a design review r1, reproduced in isolation by Codex; same code in the fork;
  fixed 2026-10-19):** `api/db/joint_services/tenant_model_service.py` `get_tenant_default_model_by_type` (vendored
  `:422-463`, production identical) has no `LLMType.IMAGE2TEXT` arm, only `LLMType.VISION` (`"vision"`, not
  `"image2text"`, `common/constants.py:94-96`), so every image2text call falls to `case _` and raises
  `Exception("Unknown model type image2text")`. Callers: `vision_pipeline.py:5528` (grounder tier 3), `:5674`
  (dialog-model fallback), `:5821` (`expand_vision_hits`). Effect: a tenant's image-to-text default never serves as
  grounder or expansion model; the turn degrades to text-only when tiers 1-2 fail. TCM is not affected (grounder
  tier 1 resolves). Fix (lab and production): map `IMAGE2TEXT` onto the `VISION` arm (the tenant's `img2txt_id`),
  one pin per caller with the arm-removed mutant. Review: `audits/vision_critical_path_20261018/review_w2a_r1.md` #11a.
  **Fixed 2026-10-19** in the fork (invariant 187: `case LLMType.VISION.value | LLMType.IMAGE2TEXT.value:`, the
  requested type passed through) and re-vendored byte-identical. The source and the vendored
  `test_tenant_model_service.py` (pins `test_rc23_*`: by id, by name, no default, VISION unchanged) are recorded as
  lab changes. The three IMAGE2TEXT pins failed before the fix with `Unknown model type image2text`, which is also
  the arm-removed mutant. The pins are on the shared function rather than one per caller: all three callers pass
  `LLMType.IMAGE2TEXT` literally. Correction: the `:5674` path is not caught (`dialog_service.py:565`), so its error
  reached the chat request. The fix review found the same defect for `LLMType.ASR` (`rag/app/audio.py:48`, the
  transcription route `chat_api.py:1515`; only a `SPEECH2TEXT` arm, from upstream `3bfad1f00`). It is fixed in the
  same change with `case LLMType.SPEECH2TEXT.value | LLMType.ASR.value:` and pinned
  (`test_rc23_asr_default_resolves_the_tenant_asr_model`). Production reach: 0 matches in the production logs for
  either. Production status: fixed in the fork, deployed 2026-10-21.
- **RC-24 (observed 2026-10-21 in W2a paid runs; same code in the fork; fixed in the lab 2026-10-21, lab_change):**
  grounding requests have no timeout. `vision_pipeline.py` `_async_multimodal_chat` called the grounder without any
  bound, and `cv_model.py:764-765` (`OpenAI_APICV`) uses SDK defaults: a 600 s httpx *read* timeout, which trickled
  bytes never trip, plus 2 SDK retries. `vision_grounding_request_timeout_seconds`, named in `chat_model.py:957`
  (production `:1076`), was read by no code. In W2a (TCM qi_blood_stagnation via OpenRouter), single grounding
  requests stayed open 700-840 s in two runs. Each turn hit the harness's 900 s cap
  (`audits/vision_critical_path_20261018/w2a/paid/step1_findings.md`).
  - **Lab fix** (design `audits/vision_critical_path_20261018/w2a/paid/grounding_timeout_design.md`, reviews
    `review_gtimeout_r1.md`, `review_gtimeout_impl_r1.md`):
    - New dialog setting `vision_grounding_request_timeout_seconds`, default 600, where `0` (or a negative value)
      means no bound. It is read by `rag/utils/vision_rag.py` `vision_grounding_request_timeout_seconds` and added to
      `chat_api.py`'s defaults.
    - `_async_multimodal_chat(..., timeout_seconds)` wraps both transports in `asyncio.wait_for`. On expiry it logs
      a WARNING and returns `GROUNDING_TIMEOUT_ERROR_PREFIX + "{N}s"`.
    - The batched path does not retry a timeout, and its gap reason is `grounder_timeout[_text_fallback]`. The
      single-call path takes the mode's no-evidence route.
    - The `chat_model.py` comment is corrected.
  - **Production fix steps (another session):** apply the vendored diffs of lab commits `ac9b155b5` + `82b511929`
    to the fork **as hunks, never whole-file copies** (production `chat_api.py`, `dialog_service.py` and `chat_model.py`
    are past their `fork_sha256`; the hunks pass `git apply --check`, review r1), same paths under the fork root:
    - `rag/utils/vision_rag.py`, `api/apps/restful_apis/chat_api.py`, `api/db/services/vision_pipeline.py`,
      `api/db/services/dialog_service.py`, `rag/llm/chat_model.py`.
    - The four test files: `test/unit_test/api/db/services/test_grounding_table_glue.py`, `test_vision_toggles.py`,
      `test_dialog_service_prompt_sanitization.py`, `test_dialog_service_final_answer.py`.
    - Then run those tests. Production runs Python 3.13.11, where `asyncio.wait_for` raises the builtin
      `TimeoutError`. A production GUI field for the setting (the grounding sliders live in
      `web/src/pages/next-chats/chat/app-settings/`) is optional; the default applies without one.
  - **Not fixed, noted:** `LLMBundle.async_chat` (`llm_service.py:600-607`) ends its Langfuse generation only on
    `Exception`. A cancelled (timed-out) call leaves the span open and skips `_report_usage`. This is pre-existing;
    the timeout makes it routine. Cancelling also does not stop the provider's generation, which may still be billed.
    **Fixed in the fork 2026-10-22** (`f65316eb6`, invariant 189), together with the same defect in
    `async_chat_streamly` and `async_chat_streamly_delta` (a closed or cancelled stream). All three end the
    generation through `LLMBundle._end_generation_on_error`, which is best effort and never replaces the re-raised
    exception. Pins: `test/unit_test/api/db/services/test_llm_bundle_langfuse_cancel.py`. Not in the lab: the
    vendored `llm_service.py` still has the old handlers. Take it with the invariant 188 re-vendor.
  - **Production status:** fixed in the fork (`f65316eb6`, invariant 189; the hunks applied cleanly), deployed
    2026-10-22. No GUI field.
- **RC-25 (observed 2026-10-21 in W2a paid runs; pre-existing in production since at least 2026-07-13; fixed in the lab
  2026-10-21, lab_change):** grounding misattributes and duplicates evidence across batches. `dialog_service.py`
  built one locator over all prompt chunks: the main locator plus a `[Region N | text-only]` section carrying full
  chunk text. It sent that locator to every grounding batch and accepted every text-only region in every batch
  (`valid_regions_b ∪ text_only_indices`), contrary to the Slice 1 spec
  (`ragflow_p1/docs/develop/vision_rag_json_citation_spec.md:62-67`: valid = the batch's own regions, one block per
  region). The parser checks only region numbers, and the merge concatenated batch outputs without dedupe.
  - **Effect:** the grounder copied other chunks' text under its own or a text-only region number.
    - Lab qi_blood_stagnation: 104 of 160 grounder blocks misattributed; 117 duplicate and 100 misattributed blocks
      reached Stage 2. A final answer cited 7 chunks for a table only 2 contain, and faithfulness passed.
    - Production records show the same: sinusitis_b on 2026-09-04 had 32 misattributed blocks, and production
      answers cite wrong chunks (citri_semen 12 of 17).
    - About 17k text-only tokens were sent in each of 25 batches. The copies made up most of the replies that ran
      to the completion limit and most of the slowest grounding calls.
    - Citation alignment repair and faithfulness read the same grounded text, so they cannot detect it.
  - **Audit:** `audits/vision_critical_path_20261018/w2a/paid/grounding_dup_audit.md`. The defect is not caused by a
    register fix: no commit since 2026-08-25 touched this path. Origin is SUSPECTED as Fix B 4eb2dcadd + Slice 2b
    cbed66f0b + Slice 1 51dda5f47.
  - **Lab fix** (design `grounding_dup_design.md` v2; reviews `review_gdup_r1.md`, `review_gdup_impl_r1.md`):
    - The main locator is built once as today, with a chunk → blocks map. Each image batch's grounder locator holds
      only its own chunks' blocks.
    - Image batches accept only their own regions.
    - Text-only chunks are grounded per region in image-free calls (`regions_per_batch` rule; template flag
      `text_only_call`). A region a call omits gets its retrieved-text fallback block and a `region_omitted` gap.
    - The merge groups blocks by evidence index (rank order), drops exact duplicates, and makes one Stage-2 unit per
      index. The persisted `used_excerpts` equals the Stage-2 evidence.
    - The single call uses the sent chunks' blocks plus the text-only section. Recovery fires when no image batch
      produced evidence.
  - **Remaining (documented):**
    - Cross-attribution between regions of one multi-region batch.
    - Same-page relabelling via a full page image.
    - Doubled evidence for a region whose EXPLICIT block moves to a same-page chunk.
    - One extra short call per text-only chunk with `regions_per_batch=1`; latency and cost are measured in the
      W2a control run.
  - **Production fix steps (another session):** apply the vendored diffs of lab commits `7261b3195` + `2ce5a1601` (merge `6a7a2663f`) to the fork as hunks,
    on top of RC-24.
    - Code: `api/db/services/dialog_service.py`, `api/db/services/vision_pipeline.py`,
      `rag/prompts/vision_multimodal_grounding.md`.
    - Tests: `test/unit_test/api/db/services/test_dialog_service_final_answer.py`, `test_mixed_evidence_grounding.py`.
      The obsolete `_simulate_batched_grounding` tests are removed.
    - Then run those tests and `test/unit_test/wiring/test_vision_grounding_contracts.py`.
    - The default template render is byte-identical; only `text_only_call` changes wording.
  - **Known low items (review r2):** template line 1 still says "retrieved document images" in text-only calls (refusal
    rate to be checked in the control run; omission falls back per region).
  - **Pre-existing, noted (review r2; not regressions):**
    - `image_eligible_chunk_count = len - text_only` (`dialog_service.py` ~2269) undercounts source-routed chunks
      when the locator budget is computed.
    - `_locator_text_for_grounder` reformats the locator after the token trim, so its size can drift slightly from
      the trimmed budget.
  - **Production status:** fixed in the fork (`f65316eb6`, invariant 190; one combined vendor diff
    `4222ab4a3..2ce5a1601` applied cleanly), deployed 2026-10-22. Pre-fix, 36 + 7 of the ported tests fail on
    the old fork code. Mutants (region isolation, merge dedupe, image-batch locator) are killed.
- **The SSE relay's silence bound does not count grounding calls (candidate, 2026-10-22; pre-existing in the
  fork).** `api/apps/restful_apis/chat_api.py` `_default_sse_idle_timeout` sets how long the producer may stay
  silent before the relay cancels it: `LLM_TIMEOUT_SECONDS × (1 + GROUNDING_MAX_CALLS)`, which is 1,200 s with
  production's environment. Its comment says the bound covers the sequential grounding chain.
  - But no code calls `vision_pipeline._grounding_max_calls()`. The number of grounding calls comes from the
    region budget and `vision_grounding_regions_per_batch`, waves of `vision_grounding_parallel_batches`.
  - So a turn whose calls run more waves than the bound assumes can be cancelled while healthy. Grounding emits
    nothing to the relay, and the relay's own keepalives do not reset the bound.
  - Found by the production port's plan review (Codex). It is not caused by RC-25: RC-25 adds calls, but the
    control run's turns got shorter (200-295 s, slowest call 71 s).
  - Fix direction: a bound derived from the turn's actual chain, or a liveness signal from the producer per
    finished grounding call. Needs its own design.
  - **Production status (2026-10-24):** fixed in fork `2d6ed6e86` (invariant 199, round 3 C7), not deployed.
    - The producer reports liveness after each unit of silent work: an `LLMBundle.async_chat` call, a
      `Dealer.retrieval`, each streamed chunk, and each failed provider attempt and its back-off.
    - The relay counts a report as activity. It keeps two clocks: keepalive frames from the last frame sent,
      silence from the last activity.
    - The bound is per dialog: `max(LLM_TIMEOUT_SECONDS, vision_grounding_request_timeout_seconds) +
      keepalive`. A grounder timeout of 0 means no bound, and `SSE_IDLE_TIMEOUT_SECONDS` still overrides.
    - Recorded gaps: a CV Stage-2 model's hidden SDK retries; `KGSearch.retrieval` is not decorated.
    - Lab: the vendored `chat_model.py` and `llm_service.py` carry the old code (re-vendor). The relay
      (`chat_api`) is not vendored; the lab's Go gateway has its own stream path.
- **Stage-2 answer degenerates into word salad (candidate, quality, 2026-10-22; root-caused and promoted to RC-26 below).** In the lab W2a paid runs, 3 of 17
  answers (governor_vessel RC-25 control, insomnia_acupoints step23, sinusitis_a non-stream step23c) start on topic and
  then run into thousands of characters of unrelated term lists. Two of them fail faithfulness; citations stop. The
  answer call is `OpenAI_APIChat` on the TCM model via OpenRouter. Production's stored answers for the same 11 cases
  (2026-07..09) show none, so whether production is affected now is unknown. Cause not investigated (answer gen_conf,
  completion cap or repetition settings, provider route). Evidence:
  `audits/vision_critical_path_20261018/w2a/paid/rc25_control_results.md`.
- **RC-26 (observed 2026-10-22 in W2a paid runs; same code and dialog values in production; fixed in the lab
  2026-10-22, lab_change):** the presence and frequency penalties degrade cited answers. The TCM dialog's
  `presence_penalty`/`frequency_penalty` 0.5/0.5 (the GUI preset "Precise") reach the Stage-2 answer request
  unchanged. A frequency penalty taxes every repeated token, and every `[ID:n]` marker repeats the same tokens.
  - **Effect** (`audits/vision_critical_path_20261018/w2a/paid/answer_degeneration_experiment.md`, 20-call replay):
    - Penalties on: 187 well-formed and 29 malformed citations in 10 answers. Answers drop articles and run on, and
      long answers drift into word salad. Lab W2a: 3 of 17 answers, 14-29k chars, citations stop, faithfulness fails.
    - Penalties off (0/0): 545 well-formed citations, 0 malformed, no repetition loops.
    - Provider routing does not explain it (both Parasail and Venice affected).
  - **Lab fix** (design `answer_penalty_design.md` v2; reviews `review_penalty_r1.md`, `review_penalty_impl_r1.md`):
    - `dialog_service.strip_answer_penalties` removes both keys from every request that generates citation markers:
      the grounded Stage 2 (always), the text answer and condensed fallback (when `citation_enabled`), both grounding
      requests, and the non-stream `rag_agent` outer request.
    - One INFO line per turn names the removed non-zero values and the reason.
    - Uncited answers (quote off, no knowledge, passage extraction, solo chat, `async_ask`) keep the user's penalties.
    - Lab dialog set to 0/0 as well (D19).
  - **Production fix steps (another session):**
    - Apply the vendored diffs of lab commits `95bac923c` + `012a71b5f` to the fork as hunks, on top of RC-24/RC-25:
      `api/db/services/dialog_service.py` and the tests `test/unit_test/api/db/services/test_dialog_service_final_answer.py`,
      `test_dialog_service_rag_agent_messages.py`. Then run them.
    - Operator: set the production TCM dialog's penalties to 0/0 (the code makes this redundant for cited answers;
      the change keeps the stored settings honest).
  - **Production status:** fixed in the fork (`cac6e0b38`, invariant 191; one combined vendor diff
    `95bac923c^..012a71b5f` applied cleanly), deployed 2026-10-23 11:22 UTC. On the old fork code 20 + 1 of the ported
    tests fail; mutants N1-N9 are killed; port review (codex) SHIP. Read-only 2026-10-22: the production TCM dialog
    and six other active dialogs still store 0.5/0.5 or 0.4/0.7.
  - **Follow-ups (not fixed; review r1):**
    - Both webs show the two penalty sliders and resend them per request; every preset writes non-zero penalties
      (`web/src/constants/knowledge.ts:82-104`). Add a help-text sentence ("not applied to answers with citations or to
      grounding") and decide on the presets.
      **Decided (operator, 2026-10-22):** all three presets (Improvise, Precise, Balance) set both penalties to 0, and
      the slider help text says that in chat assistants they are not applied to answers with citations or to
      grounding. The same tooltip shows in the search and agent-node forms, where penalties still apply, hence the
      scope. After RC-26 the penalties act on chat text without model-written markers (solo chat, quote off), on
      search `async_ask` (citations inserted afterwards) and on canvas agents (the agent-components follow-up below).
      There they mainly guard small local models against repetition loops, so they stay available through "Custom".
      Stored dialogs keep their values; a preset only writes when chosen. Fork: invariant 192.
    - `checkParameterIsEqual` (`web/src/components/llm-setting-items/next.tsx` ~157-181, upstream, pre-existing)
      unpacks `form.getValues([parameter, temperature, top_p, frequency_penalty, presence_penalty, max_tokens])` into
      `[parameter, topPValue, frequencyPenaltyValue, temperatureValue, …]`. The names are shifted, so the comparison
      never matches and any slider move switches the form to "Custom" even when the values equal the preset. Found by
      the invariant 192 review (2026-10-22); not fixed.
    - Agent components (`agent/component/llm.py`, `agent_with_tools.py`) generate cited text with their own penalties.
    - Search defaults inject frequency 0.7 / presence 0.4 even when `*_enabled:false` (`llm_service.py:33-52`;
      `web/src/pages/next-search/llm-setting-defaults.ts`): a silent default substitution.
    - `LiteLLMBase.async_chat_with_tools` has no terminal short-circuit, so the outer model regenerates the cited `rag`
      result (`chat_model.py:2518-2606`).
    - Dead, never-consumed text stream iterator in `async_chat` (`dialog_service.py` text path, before the Stage-2
      calls).
    - Go `internal/service/openai_chat.go` forwards request penalties; not traced to an answer path.
    - A suppressed-stream answer is yielded without `final: True` (multi-window, claim-anchor, faithfulness on), so
      `chat_api` skips `_extract_visible_answer` for it (consumer impact SUSPECTED).
  - **Follow-ups, production status (2026-10-23, fork round 3, `prodbug_round3_PLAN.md`):** fixed in fork
    `6a7dadf60`, not deployed (`web/dist` is live; the Python half needs a restart).
    - `checkParameterIsEqual`: invariant 195. It reads each field by name and compares the shown fields. A second
      defect was fixed with it: the slider called `onChange` before `field.onChange`.
    - Agent components: invariant 194. Penalties are stripped at the six cited call sites.
    - Search defaults: invariant 195 (operator decision D-A1). A penalty that is off, unset or None is omitted, on
      the backend and in the search form, and the switches follow whether a value is stored. Stored values are
      not migrated.
    - `LiteLLMBase` terminal short-circuit: invariant 194. One `_terminal_tool_answer` rule covers all four tool
      loops (operator decision D-A2): an empty or failed result gets another round. `RAGTools.rag` no longer
      appends the `[Research status]` hint, which reached users.
    - Dead stream iterator: invariant 194, removed.
    - Suppressed-stream answer: invariant 194. It now ends as think markers plus a delta plus the final. The
      grounded-direct answer (R1) gets the same shape.
    - Not fixed: Go `openai_chat.go` is lab code.
    - Fixed 2026-10-24 in fork `20e407852` (invariant 202), DEPLOYED 2026-10-25 11:22 UTC:
      - The Dialog default `llm_setting` no longer stores 0.7/0.4.
      - New agent nodes start with both penalties off at 0.
      - The `RAGTools` router prompt moved to `rag/prompts/agentic_rag_router.md` (byte-identical render).
  - **Lab:** re-vendor `api/db/db_models.py` and `rag/advanced_rag/agentic_rag.py` together with
    `rag/prompts/agentic_rag_router.md`; the new prompt file must be vendored as well.

- **RC-27 (code-read 2026-10-23 by the W2c audit; same code in production, `doc_metadata_service.py` `_search_metadata`
  and `get_flatted_meta_by_kbs` identical; not fixed):** two doc-metadata read paths behave unlike reads.
  (a) `_search_metadata` (239-300, reached from reference-metadata enrichment, `enrich_chunks_with_document_metadata`,
  which any chat request can switch on with `reference_metadata`/`include_metadata`) **creates** the tenant's
  `ragflow_doc_meta_<tenant>` collection when it is missing (271-277): a read that writes. The lab gateway refuses
  that `PUT` (`RefusalRoute`), so in the lab such a turn fails for a tenant without a doc-meta collection
  (`audits/vision_critical_path_20261018/w2c_audit.md` §5 D3). (b) `get_flatted_meta_by_kbs` (905-997) reads only
  `kb_ids[0]`'s tenant collection while filtering on every kb, so a dialog over datasets of several tenants misses
  the other tenants' metadata (symbol-domain detection, meta filters). **Production fix steps:** (a) in
  `_search_metadata` return `[]` when `index_exist` is false instead of calling `create_doc_meta_idx` (the writers
  `insert_document_metadata`/`update_document_metadata` already create it); pin: a missing collection yields `{}`
  from `get_metadata_for_documents` and no create call. (b) group `kb_ids` by tenant and search each tenant's
  collection; pin: two tenants' kbs return both tenants' metadata. Then re-vendor (L1) and drop the lab deviation.
  - **Production status (2026-10-25):** fixed in fork `b21d55431` (invariant 204), DEPLOYED 2026-10-25 11:22 UTC. Enumeration:
    fork `docs/develop/audits/prodbug_round4_20261025/enum_RC27.md`.
    - (a) and (b) as above. An unknown kb in the list is skipped: peewee's `get_by_id` raises, so the old
      `if not kb` never ran.
    - New, same class: `filter_doc_ids_by_meta_pushdown` resolved only the first tenant. On Qdrant its
      `index_exist` check returned `[]` when that tenant had no collection, which scoped the turn to `["-999"]`.
      Now `None` (the in-memory fallback) when the kbs span tenants.
    - New, needed by (a): `QdrantConnection.get` raised 404 on a missing collection after two 1 s retries (verified
      in production). It now returns None at once, as ES/OB/GaussDB do; other errors are still retried and raised.
  - **Lab steps:** re-vendor `api/db/services/doc_metadata_service.py` and `rag/utils/qdrant_conn.py`, and copy
    `test_doc_metadata_tenant_reads_inv204.py` and `test_qdrant_get_missing_collection_inv204.py`. Then drop the
    lab deviation for the doc-meta `PUT` refusal on reads (W2c audit §5 D3). A read for a tenant without a
    doc-meta collection must answer empty, with no `PUT`. Check that the gateway's by-id read of a missing
    collection answers 404 (the connector maps it to None).
  - **Lab status (2026-10-26, r34 step 3a, `revendor_r34_step3a.md`):** re-vendored (inv-204 in target `e2261192e`), the doc-meta read no longer writes, so the lab deviation is gone (G8); deployed 2026-10-26 20:57 UTC (`b1ca2e4a2`).

- **RC-28 (observed 2026-10-24 by the S3c design, read-only counts in production and the lab; same code in
  production; not fixed):** patch grounding never runs, because vision page points are stored without their image
  size.
  - **Where:** `rag/svr/task_executor.py` `build_vision_points` (production 1187): the page unit gets
    `image_width`/`image_height` (production 1315-1316), but the stored `payload` dict (production 1424-1442) does not
    copy them. The reader `rag/nlp/search.py` `_ground_page_candidates` (production 883; gate at 904, sizes at 948)
    grounds a page candidate only when both are > 0. Vendored at the same paths (`task_executor.py:1314`, `:1423`;
    `search.py:808-857`).
  - **Evidence:** 0 points with `image_width > 0` in all 8 production vision collections (about 92k points; the
    payloads lack the key) and in all 9 lab vision collections (about 57k, including lab-ingested datasets).
    TCM has `vision_grounding_enabled` true, so this feature is silently dead on every dialog.
  - **Production fix steps:** copy `image_width` and `image_height` from the unit into `payload` for page units
    (`unit.get(...)`; the region loaders `_load_region_vision_units` and `_load_structural_region_vision_units` never
    set them). Pin: a page unit's stored payload carries both sizes; mutant: drop the copy. Existing points need a
    backfill without re-encoding: the page units do NOT name their image in `img_id` (a read-only scroll found no
    point naming any derived page key), so compute the key from each page-scope point as the reader does,
    `<kb_id>-xxh64("vision::<doc_id>::<page_num_int[0]>")` (`vision_pipeline.py` `_derived_vision_page_image_id`),
    read that object's size (it is the encoder image whose size the unit recorded, `"image": encoder_image`), and
    `set_payload` both fields; skip and count points whose object is missing. Turning this on is a behaviour change: `retrieve_vision_vectors`
    (`qdrant_conn.py` `retrieve_vision_vectors`, a by-id read with `with_vector: ["vision_late"]`) then runs for
    every grounded page candidate, which adds latency per turn. Measure that before deploying.
  - **Lab coupling:** the lab gateway refuses that by-id read today (S3c design §2.5, shape "A4", recorded as an
    open refusal). The lab change that re-vendors this fix must admit A4 in the same commit; otherwise every grounded
    turn fails with `with_vector`.
  - **Production status (2026-10-25):** fixed in the fork as invariant 206, NOT deployed (needs a restart, then the
    backfill). Design: fork `docs/develop/audits/prodbug_round4_20261025/design_RC28.md`.
    - **Corrections to this entry:** page points DO name their image in `img_id` (`<kb_id>-<id>`, all 26,726
      checked), so the backfill reads it. Grounding is on by default for every dialog, with top-k 12, not 5.
    - **Two more layers found:** the reader's `infer_patch_grid` guessed the grid wrongly (16 of 17 real points) and
      scored the 4 + 7 template tokens as patches; and the span-of-active-cells box covered the whole page on every
      measured page. The fix uses the exact layout (`jina_v4_patch_layout`, owned by the model; None, so no
      grounding, for unmeasured models) and a measured box rule (strongest 8-connected block ≥ p90; pilot in design
      §13). `vision_patch_percentile` default 90; the 9 stored 75s get migrated. Parser-region snapping is off until
      the coordinate defect below is fixed.
    - **New defect, own item next:** parser `position_int` is PDF points of the untrimmed page, while many stored
      page images are trimmed by an unrecorded margin (design §12). It affects region crops
      (`_load_structural_region_vision_units`) and the disabled region snapping.
    - **Cost:** about 0.4 s per vision turn (the by-id late-vector read for 12 candidates).
  - **Production status (2026-10-26):** DEPLOYED 2026-10-26 09:07 UTC (`e2261192e`). The writer fix `88c02dfb0`
    was DEPLOYED 13:53 UTC, with no errors logged since.
    - The writer fix: the deployed writer took the page size before autocrop and aspect padding. The fix reads it
      from the image actually stored and encoded. No point had been written in between.
    - The 9 stored percentiles were migrated 75 → 90. The backfill sized all 26,726 page points, with 0 refusals.
    - Live `/api/v1/retrieval` on ViDoRe localized 12/12 page candidates. On TCM the vision candidates are almost
      all regions (70 page vs 2,586 region candidates in the logs since 2026-09-24), so grounding rarely fires there.
    - Measured cost: 383-440 ms when 12 pages are grounded, about 1 ms when there is no page candidate.
    - Fork evidence: `df57770d3` (design §13.1, §14).
  - **Lab steps:** re-vendor `rag/svr/task_executor.py` (at `88c02dfb0` or later), `rag/utils/patch_grounding.py`, `rag/nlp/search.py`,
    `rag/llm/vision_retrieval_model.py`, `api/db/services/llm_service.py`, `rag/utils/vision_rag.py`,
    `api/utils/validation_utils.py`, the dataset form default, `scripts/backfill_vision_page_sizes.py` and the
    invariant 206 pins. Admit shape A4 in the same lab commit. Then dry-run the backfill on the lab collections.
  - **Lab status (2026-10-26, r34 step 3a, `revendor_r34_step3a.md`):** re-vendored at `e2261192e` with A4 admitted (`vision_late_vectors`), deployed 20:57 UTC (`b1ca2e4a2`). The deploy's throwaway ingest showed the target lacks the writer fix (page points 1072×1395, stored images 930×1355 / 943×1356); vendor moved to `88c02dfb0` (`467f20be0`), deployed 21:42 UTC, a second throwaway stores the true sizes. Backfill dry run on the existing lab collections next (design §6).
  - **Lab status (2026-10-27, r34 lab data steps, `revendor_r34_step3a.md` §12.1):** backfill applied, 19,101 page points in 9 vision collections written, 0 refused (rollback log kept); a re-run reports all `already_sized`. TCM stub harness 13/13 PASS afterwards.
  - **The coordinate defect (fork invariant 208, design_RC28 §16; 2026-10-27; DEPLOYED 2026-10-27 13:31 UTC,
    fork `9b5b74784`; stored pages get frames only after backfill B1, structural crops are re-cut by B2):**
    - **What was wrong:**
      - Structural crops were cut at half scale: `_positions_bbox` read PDF points as pixels on the 144-dpi
        render. 12/12 stored crops were replayed, and 3,231 points are affected.
      - Query-time crops cut point boxes from stored page images, which are rendered at 2 px/pt, autocropped and
        padded.
    - **Fix:**
      - One mapping (`rag/utils/vision_frame.py`) and a `vision_frame` record on page points. It is written only
        where the parser's page is the renderer's page: DeepDoc/Docling, portrait, no `/Rotate`,
        cropbox = mediabox, and not a sideways raster at DeepDoc's 216 dpi.
      - Structural crops are cut in that frame and marked `vision_crop_v`.
      - Readers crop only through the exact page image's frame, unmarked old structural crops are not sent, and
        the glue joins only crops in the same frame.
      - Group members are resolved from the stored points.
      - Snapping sits behind `vision_patch_snap` (default off).
    - **Data:** backfill B1 (frames) and B2 (re-cut and re-encode the 3,231 crops and their groups) each need
      their own design and an operator OK. Until B1, no positional crops are sent.
      - **B1 APPLIED 2026-10-27** (fork `scripts/backfill_vision_frames.py`, `a166c3084`; design §16.13): 12,484
        of 26,726 page points framed, counts equal to the dry run, no failure. Refused: 5,989 by the frame gate,
        8,185 without a source digest, 70 image files. Lab: run the same script on lab data after re-vendoring.
      - **B2 IMPLEMENTED** (fork `5f8f78522`, design §16.14-16.15; NOT applied, apply needs operator OK).
        - Diff review r3/r4 (2026-10-28, codex gpt-6.1-sol): each BLOCK with one High, both fixed and pinned.
          - fork `6d9a2cb72`: rollback now needs the vectors written ahead, not only the planned payload;
          - fork `292e19978`: resume rolls back a journal ending in `prestep`.

          - Diff review r5 (codex gpt-6-astra, the whole recovery state machine): BLOCK, r4 High closed. Fork
            `bd8ec073b` fixes all five confirmed findings:
            - an interrupted rollback stays open (`rolling_back`);
            - one backup file per attempt;
            - a purge stays retryable after a refused rollback;
            - the purge guards look only at the latest attempt;
            - `--apply` refuses while another journal is open.

            Design §16.15 holds the recovery state table.

          - Review r6 (Grok grok-4.7; both codex profiles unavailable), checked against the §16.15 state table:
            no cell disagrees with the code. Fork `b47b5b622`:
            - a torn last journal line is no longer read, and is cut before the next append (N2);
            - an orphaned `.c1` crop is recorded as Low (N1, not live; artifact GC collects it after the embargo);
            - four table cells are newly pinned.

          The N2 fix is unreviewed by a second model; the apply is held for the operator.

          - **B2 APPLIED to production, 2026-10-29** (operator go; journal
            `logs/backfill_vision_structural_20261029_apply.jsonl`):
            - pilot `0870d1fe` verified;
            - 29 more written;
            - 7 failed on Qdrant's 32 MiB request limit (B2 sent one upsert per document) and rolled back by
              themselves. Fork `6560ae859` sends the insert through the writer's `_iter_vision_insert_batches`;
              the 7 were then re-applied.
            - All 37 documents are `done`. A dry run afterwards plans nothing but the 6 known documents (re-parse).
            - Snapping pilot (design §16.16): `vision_patch_snap` stays off.
            - Lab: re-vendor the script with the batch fix.
        - Dry run: 37 of 43 docs clean (1,140 re-cut, 1,237 off-frame cuts deleted, 544 region points minted).
        - Refused:
          - 3 undigested;
          - 3 TCM Test docs whose vision points are stale against their chunks (re-parse; they hold all
            152 affected groups).
        - After the apply: TCM visual-graph rebuild, then purge.
        - Lab steps: re-vendor
          - `rag/svr/task_executor.py` (`_build_vision_units`/`_encode_vision_units`, `object_name`);
          - `rag/svr/task_executor_refactor/artifact_enrichment.py` (`pool_group_vectors`);
          - `api/db/services/task_service.py` (`pdf_task_page_ranges`);
          - `rag/utils/minio_conn.py` (`obj_missing`);
          - `scripts/backfill_vision_structural.py` and `test_backfill_vision_structural_inv208.py`.
    - **Lab steps:** re-vendor
      - `rag/utils/vision_frame.py`, `rag/utils/page_orientation.py`, `rag/utils/pdf_render_isolated.py`;
      - `deepdoc/parser/landscape.py`, `rag/svr/task_executor.py`,
        `rag/svr/task_executor_refactor/artifact_enrichment.py`;
      - `api/db/services/vision_pipeline.py`, `api/db/services/dialog_service.py`, `rag/nlp/search.py`;
      - `rag/utils/vision_rag.py`, `api/utils/validation_utils.py`, the SDK `DataSet.ParserConfig`;
      - the dataset form (schema, default, switch, `parser-config-utils.ts`; an unlisted key is moved into `ext`);
      - the four `test_vision_frame_*_inv208.py` pins.
    - **Lab status (2026-10-27, r35, `revendor_r35.md`):** re-vendored at fork `9b5b74784` and deployed 15:33 UTC
      (main `13f1e3e83`; no Go change). A throwaway Docling ingest of the Yang PDF pp. 29-43 wrote a `vision_frame`
      on page 41 (render 1072×1395, crop to the stored 943×1356) and marked its structural crop `vision_crop_v` 1;
      page 42 got no frame (sideways raster, the fork's rule). Lab points ingested before r35 carry no frame, so the
      lab sends no positional crops (13 TCM stub turns: `page-crop` specs 54 → 0). Not in the lab: B1/B2 (with
      production's), the dataset form's `vision_patch_snap` (3b form slice), the SDK field (legacy Python SDK).

- **RC-29 (observed 2026-10-24 in the S3b recording and checked read-only in production; same code in production;
  not fixed):** the multimodal answer derives page images for documents that have none.
  - **Where:** `api/db/services/vision_pipeline.py` `_derived_vision_page_image_id` (production 2763), used as the
    fallback of `_page_context_image_id_for_page` (2825). It returns `<kb>-xxh64("vision::<doc>::<page>")` and assumes
    that `build_vision_points` stored a page image for every page. That is false for documents without page-scope
    vision units.
  - **Evidence:** TCM document `4dcff8ae399ba379b45c4475b9fe09d8` (`Acupuncture Physical Medicine - Seem,
    Mark.epub`) has 0 page-scope and 351 region-scope vision points in production. In the S3b recording, turns
    `insomnia_acupoints` and `low_back_followup` asked for its derived page images of pages 359-362. None exists in
    production MinIO (`audits/vision_critical_path_20261018/s3b/classify/a5_missing_keys_prod.txt`), and the fork
    logs `Multimodal final answer skipped image load failure ... kind=page` (production 5450) and continues. Each miss
    costs a storage round trip and takes one of the turn's `max_images` slots, so the answer gets fewer images than
    it could.
  - **Production fix steps:** derive a page image id only for a document that has page-scope vision units (for
    example, carry the scope set in the source-chunk payloads already fetched, or check existence once per
    document), and otherwise fall back to the chunk's own `img_id`. Pin: an EPUB-shaped chunk (region units only)
    yields no derived page spec; mutant: always derive. Lab: the S3c gateway answers a non-inventoried key with an
    ordinary 404, so the lab degrades the same way until the fix is re-vendored.
  - **Production status (2026-10-25):** fixed in fork `45395f75a` (invariant 205), DEPLOYED 2026-10-25 12:56 UTC. Plan: fork
    `docs/develop/audits/prodbug_round4_20261025/plan_RC29.md`.
    - Signal: `Document.type` in {pdf, visual}. Ingestion renders page units only for those types
      (`_render_vision_units`). One `Document` lookup per spec-builder call; it falls back to deriving only on a
      database error.
    - A region of any other document (an EPUB figure, or an image artifact) is its own `stored` image, once, with
      no page spec.
    - Residuals: native-prose PDF pages without a region have no page unit by design, so a derived id there still
      misses; PDFs in vision-off datasets have `type=pdf`.
  - **Lab steps:** re-vendor `api/db/services/vision_pipeline.py` and copy `test_vision_page_image_docs_inv205.py`.
    The lab answer worker needs read access to the `document` table's `type` (it already reads documents). Re-run an
    S3b turn over the TCM EPUB (`insomnia_acupoints`): it should request no `vision::<doc>::<page>` key.
  - **Lab status (2026-10-26):** re-vendored early (the fork blob at `45395f75a`, inv-195 included) as lab commit
    `b3f5cf17f`, recorded as a lab change until the full rounds 3-4 re-vendor; DEPLOYED 2026-10-26 10:26 UTC (api,
    admin). Pin run from a scratch copy (13 passed; 13 failed on the pre-change tree). S3b harness: the 4 derived keys
    are no longer requested (skips 20 → 16; the 16 are the earlier-parse keys of `s3e_enumeration.md` §3). Evidence:
    ragflow_go `docs/develop/audits/vision_critical_path_20261018/revendor_r34_step1.md`.
- **RC-30 (observed 2026-10-24 in the lab's S33 re-run; same code in production; not fixed):** a non-stream chat
  turn that ends on the dialog's `empty_response` answers the non-final placeholder, without references.
  - **Where:** `api/db/services/dialog_service.py` `async_chat`, the empty-response branch (production 2161-2162)
    always yields a placeholder `{"reference": {}, "final": False}` before the final `{"reference": kbinfos, …,
    "final": True}`. Every non-stream consumer keeps the first yield and breaks, so it returns the placeholder:
    `api/apps/restful_apis/chat_api.py` (`rag_agent(dia, msg, False, …)`), `openai_api.py` (`async_chat(dia, msg,
    False, …)`, references lost when `quote` is set), `conversation_service.py` completion and iframe paths (the
    conversation is saved from the placeholder), `api/channels/bootstrap.py` (answer text only, harmless) and the
    lab's `vision_sidecar/canonical_answer.py`.
  - **Evidence:** lab music throwaway dialog `4fd968f6…` (default `empty_response`), question "How is a major scale
    built?": non-stream answered `"final": false`, `reference {"chunks": []}`; the stream turn's final frame had the
    same answer with `reference.total 89` and its chunks and doc aggregates
    (`audits/vision_critical_path_20261018/s3d_evidence.md` §S33). The lab's answer worker reproduces production
    because it runs the same route logic (`vision_sidecar/canonical_answer.py`). Production's music dialog has
    `empty_response ""`, so the branch does not run there; dialogs with a non-empty `empty_response` are affected.
  - **Production fix steps:** in `async_chat`, yield the placeholder only when `stream` is true. That one change
    fixes every non-stream consumer above, and the stream path keeps its two yields. A consumer-side fix would
    have to change every consumer and keep the convention that a missing `final` means final
    (`conversation_service.py` `structure_answer`). Pin: a non-stream
    turn on the empty-response branch returns `final` true with `kbinfos` references; mutant: yield the placeholder
    unconditionally.
  - **Production status (2026-10-25):** fixed in fork `14b4a7fed` (invariant 203), DEPLOYED 2026-10-25 11:22 UTC.
    - The fork found the same shape at three more `async_chat` sites, which are fixed too: the grounded top-K
      overflow notice, the irreducible-prompt overflow notice, and the deep-research progress events (a non-stream
      deep-research turn answered `<retrieving>`). All four yield their non-final events only when `stream` is
      true.
    - Pin: `test/unit_test/api/db/services/test_dialog_service_nonstream_first_event.py`, 9 cells, including
      `rag_agent(stream=False)`.
  - **Lab steps:** re-vendor `api/db/services/dialog_service.py` into `vision_sidecar/vendor/` (the four
    `# invariant 203` gates) and copy the pin file. Then re-run the S33 non-stream cell on the music throwaway
    dialog: expect `final` true (or absent) with `reference.total` > 0. `canonical_answer.py` needs no change.

- **RC-31 (observed 2026-10-26 in the fork's RC-28 spot-check, by the operator; probed read-only in production;
  cause unknown; not fixed):** evidence that continues onto the next page is retrieved without its continuation.
  This is a "keep evidence together" defect, not a grounding one.
  - **Evidence:** the TCM eval question 6 ("what accupuncture treatment works well for insomnia?") on the TCM Test
    vision collection (`ragflow_18ae…_476a19c4…_vision`), in `Chinese Herbal Medicines_ Compa - Yang, Yifan.pdf`
    (`eb0351a4…`).
    - Page 193 is rank 1 of the page-only late-interaction query. The operator judged it relevant, and its Dang Gui
      entry continues on page 194.
    - Page 194 is not in the top 60 of the page-only query, nor of the all-scope query.
    - Live retrieval (`Dealer.retrieval`, top 12) returns no point of this document at all: all 12 hits are regions
      of one other book in the same dataset (`Chinese Medical Herbology and Pharmacology`, Chen & Chen,
      `5955c72cb5be…`). A neighbouring page that lacks the query terms is never pulled in.
    - Fork evidence: `design_RC28.md` §13.1 (pilot P33); probe script read-only, 2026-10-26.
  - **Open questions:** does section grouping (invariants 162/201) cover this document? Should page adjacency
    expand a vision page hit when its text runs over the page edge? Is live top 12 being one book a separate
    diversity issue? Needs its own design, plus the operator's decision on scope.
  - **Update 2026-11-04 (fork enumeration `enum_RC31.md` r2, fork `225d10565`; read-only probes):**
    - The 10-26 observation cannot be repeated. The book was re-parsed on 2026-10-30, and pages 190-193 now have
      no vision point. That fits adaptive vision scope; the exclusion decision itself was not observed.
    - Section assembly (invariants 162/201) brings in the whole Dang Gui entry, 7/7 across p.193→194, for each of
      the four members tested.
    - The 12-regions-of-one-book result holds only for the default probe call. q6's first retrieval under the
      TCM dialog's own settings mixes four books, but the Dang Gui chunks are not in its top 50. The final
      package was not measured.
    - Real gap for option (2): a vision page hit without a text twin takes the identity of its **first** source
      chunk (`search.py:1119`). Grouping then attaches the page to that chunk's segment only: the p.194 page hit
      becomes the Fig. 16.1 chunk, and 0/7 Dang Gui members join it.
    - Recorded behaviour that bounds every keep-together fix:
      - `kb_prompt` emits an over-budget group's anchor alone (`generator.py:813-822`);
      - the image budget truncates an oversized candidate's trailing images (`vision_pipeline.py` ~4543).
    - New items from the enumeration: RC-107 (unresolved segments) and RC-108 (continuation pull-in).
    - Operator questions are open (enumeration §5): option (1)'s measurement, and the reading of the anchor
      fallback.
  - **Production status:** open.

- **RC-32 (observed 2026-10-26 in the fork's RC-28 answer comparison; pre-existing; fixed in the fork, deployed 2026-10-27 but inert while grounding is off):** patch grounding's
  boxes reach no answer model on multimodal dialogs.
  - **Where:**
    - `rag/nlp/search.py` `_ground_page_candidates` sets `grounded_bbox`.
    - Its answer-side consumer is the `Region bbox=` node in `rag/prompts/generator.py` `kb_prompt` (727). That
      text reaches the model only on the text-answer path.
    - With `vision_multimodal_answer` on, `api/db/services/dialog_service.py` answers from the multimodal
      grounder's evidence. `vision_pipeline.py` `build_specs_for_page` builds page images and crops from text
      positions, never from `grounded_bbox`.
  - **Evidence:**
    - One ViDoRe case on TCM dialog settings (fork design_RC28 §13.2): 25 boxes and 25 Region nodes, yet none of
      the 27 outgoing model calls carries a `bbox=`.
    - Server logs: 91 multimodal final answers, 0 text fallbacks.
    - Every grounded production dialog except Tarot has `vision_multimodal_answer` on.
  - **Effect:** about 0.4 s per retrieval with page candidates, for output that only reaches the reference payload
    and the follow-up turn state.
  - **Fix options (operator decision):**
    - a `page-crop` spec from `grounded_bbox` for page candidates;
    - skip grounding on multimodal dialogs;
    - leave it as it is.
  - **Fix (operator chose the page-crop option, 2026-10-26):** fork invariant 207, commit `1324e323c` (design_RC28
    §15).
    - `_ground_page_candidates` also records `grounded_image_id`.
    - `build_specs_for_page` sends the box as a `page-crop` of exactly that image, after the page and ahead of the
      text crops, and never glued to text crops.
    - A one-case smoke run sent 24 of 25 grounded crops to the model.
  - **Production status (verified 2026-10-30):** deployed 2026-10-27 with invariant 208, and inert:
    `llm_setting.vision_grounding_enabled` is False on all 22 production dialogs.
    - A newly created dialog defaults to grounding ON (web `chat-settings.tsx:101`; API default True,
      `chat_api.py:275`) and would exercise it.
    - Grounding goes back on after the §13 box work.
  - **History:** committed, not deployed; the fork's on/off rerun (§13.2, 90 turns) was to decide the deploy.
    - Rerun 2026-10-26 (fork `ccf75444a`, design_RC28 §15 "Rerun result"): exposure 30/30, no gain seen. Recall
      was ON 0.733 vs OFF 0.800 and OFF2 0.833. The flips (+3 −5) are within noise (p = 0.73), and none of the
      losses traces to the crop. Deploy held for the operator: the boxes are weak on tables (§13 box quality).
    - 2026-10-27: the code is DEPLOYED with invariant 208 (one restart deploys both) but inert. At the operator's
      choice, `vision_grounding_enabled` was set to `False` on all 22 production dialogs where grounding resolved
      on (fork `9b5b74784`; rollback snapshot `~/rf/tmp/inv207_grounding_off/`). Grounding goes back on after the
      §13 box work.
  - **Lab steps:** re-vendor `rag/nlp/search.py` and `api/db/services/vision_pipeline.py` at `1324e323c` or later,
    with the two `*_inv207.py` pins.
  - **Lab status (2026-10-27, r35, `revendor_r35.md`):** re-vendored at fork `9b5b74784` with inv-208 and deployed
    15:33 UTC. Inert in the lab as in production: TCM turns ground no page candidates by design. The
    `grounded_image_id` write is pinned by `test_page_grounding_inv206.py` (mutant killed), not by
    `test_grounded_image_id_inv207.py`.
- **RC-33 (observed 2026-10-26 in the lab's r34 gate 8, stub model; same code in production since 2026-10-24 18:35; not fixed):**
  a TCM turn's grounding calls grow with section-group size.
  - **Where:** invariant 201 (`0626b62bc`, "TCM forms section groups again") now emits whole section groups. RC-25 / invariant 190 grounds every text-only chunk in its own image-free call.
  - **Evidence (lab, the 13 recorded TCM turns, stub):**
    - Retrieval is byte-identical to the pre-201 control.
    - Prompt chunks rise from 41-60 to 41-296. Image batches stay at 24-25.
    - Text-only grounding calls rise from 15-32 to 15-240, so a turn goes from 40-56 to 40-265 grounding calls (insomnia_acupoints 265, nieren_meridian_de 197).
    - Fork-target audit: lab `docs/develop/audits/vision_critical_path_20261018/revendor_r34_step3a.md` §10.9.
  - **Effect:** up to about 5x the paid grounding calls and the latency of a TCM turn. Not measured in production.
  - **Fix options (operator decision):**
    - batch text-only chunks per grounding call;
    - cap a group's members in the grounding route;
    - accept the cost.
  - **Lab steps:** none until the fork decides. The lab harness's paid cap is 300 calls (operator, 2026-10-26).

- **RC-34 (code-read 2026-10-27 in the lab's 3b slice inv-198; same code in production; fixed in the lab, not in
  production):** a chunk write that fails after its image was stored leaves the image object changed.
  - **Where (fork `9b5b74784`):** `api/apps/restful_apis/chunk_api.py` `add_chunk` (store :1243-1250, embedding
    :1252-1254, insert :1256-1264) and `update_chunk` (store :1412-1419, Q&A check :1423-1428, embedding :1431,
    update :1434-1435); `api/utils/image_utils.py` `store_chunk_image` (:24-40) stacks onto an existing object.
  - **Bug:** both routes store the image before the index write. (1) `add_chunk` removes the object only on an insert
    refusal (invariant 198, "the chunk id is new"), but the id is `xxh64(content + document_id)`: adding content
    that already exists as a chunk with an image stacks onto that chunk's image, and the refusal then deletes it
    outright. An embedding exception between store and insert leaves the new object as an orphan. (2)
    `update_chunk` restores nothing: a Q&A-format refusal, an embedding exception or an "Index updating failure"
    answers an error while the chunk's image already has the new image stacked onto it (or is a new orphan
    object for a chunk without one).
  - **Evidence:** code read against the lab pins; the lab Go port had the same order and is pinned by
    `internal/service/chunk/chunk_image_restore_test.go` (A1-A8, U1-U6).
  - **Lab fix:** ragflow_go `49dc9f2e4` (Go `AddChunk`/`UpdateChunk`): the store returns the object it overwrote,
    read under the per-chunk lock before any write; every failure before the index write commits puts it back
    (prior bytes, or no object) on a context that outlives the request. Mutants M1-M7 killed. Not vendored code.
    Merged into `spike/go-qdrant-rc1` (`b10e7f0d4`) 2026-10-27; the lab Go binary is not yet deployed.
  - **Production fix steps:** in `store_chunk_image`, read the prior bytes (or "absent") before writing and return
    them; in `add_chunk` and `update_chunk`, wrap everything from the store to a successful index write so any
    failure (refusal, exception, Q&A-format return) restores the prior bytes with `put`, or `rm`s the object when
    there was none; never restore after the write committed. Pin: re-add existing content with an image under a
    refused insert, and update a chunk's image under a refused update — the stored object must be byte-identical.
  - **Comparison:** none (no Q1-e cell writes chunks).
  - **Production status:** **fixed in the fork, NOT deployed** (fork `81fc31153`, invariant 211, 2026-11-01).
    - A port of the lab fix: `store_chunk_image` returns the prior object, and each route restores it in a
      `try/finally` until its index write commits.
    - 16 pins, mutants M1-M6 killed, Codex review SHIP.
    - Goes live at the next authorized restart. No data step.
    - Recorded gaps:
      - no per-chunk lock;
      - `obj_exist` reads a storage error as absence;
      - the MinIO `put` swallows failures (pre-existing; a candidate entry).
  - **Lab:** nothing to re-vendor (the lab owns these routes in Go, fixed by `49dc9f2e4`).
  - **Lab status (2026-11-05, r36):** the fork's files are vendored only (`a4750ba1f`); the routes are Go-owned, so
    no Go change and no new pin. Deployed 2026-11-05.
- **RC-35 (code-read 2026-10-28 in the lab's 3b slice F-Q-10; same code in production; lab parity, nothing to fix in
  the lab):** the inv-180 tenant order is stated as "request order" but is the datasets' primary-key order.
  - **Where (fork `5f8f78522`):** `api/apps/restful_apis/chunk_api.py:552` and `api/db/services/dialog_service.py:1251,
    4716, 4840, 5054`: `tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))  # request order, not hash order
    (F-Q-10)`, where `kbs` is `KnowledgebaseService.get_by_ids(...)` (`common_service.py:322-333`: `WHERE id IN
    (...)`, no ORDER BY).
  - **Bug:** the comment's contract is not the behaviour. MySQL answers the `IN` list by a range scan on PRIMARY, so the
    tenants are ordered by first appearance over the datasets **in id order**, whatever the request order. The order
    decides which tenant's hit comes first at equal scores across tenant collections (`rag/utils/qdrant_conn.py`
    stable sort) and which tenant's parent `retrieval_by_children` finds first. Example: datasets `c0ffee02…` (tenant
    B) and `c0ffee0f…` (tenant A), requested as `[A's, B's]`: the comment promises tenant A first, production puts
    tenant B first. The fork's own T2 tie case uses datasets whose id order equals the request order, so it cannot
    show the difference. The row order is the observed plan, not an SQL guarantee (ids are lowercase hex, so byte
    order and the collation agree).
  - **Evidence:** the fork-generated retrieval goldens "T2 equal scores, tenant B's dataset id first (F-Q-10)" and its
    request-order-reversed twin (`vision_sidecar/testdata/q1_retrieval_goldens.json`, generated by the vendored route
    with `get_by_ids` answering in primary-key order): both answer tenant B's equal-score hit first.
  - **Lab fix:** none needed; the lab now follows production's behaviour (ragflow_go slice F-Q-10: the Go route sends
    the tenants in that order, the registry accepts any distinct order, the worker refuses any other order as
    `tenant_order`; record `audits/vision_critical_path_20261018/r35_3b/fq10_record.md`).
  - **Production fix steps:** decide the contract. Either keep the behaviour and correct the five comments ("first
    appearance over the datasets in id order"), or implement request order by re-sorting `kbs` by the index of each
    id in the request before `dict.fromkeys` (then the lab follows). Pin: two datasets of two tenants whose id order
    differs from the request order, equal scores.
  - **Comparison:** none (production and the lab agree).
  - **Production status:** open (comment only, unless request order is chosen).
- **RC-36 (observed 2026-10-28 in the lab's D24 slice A; same code in production, 5 datasets; fixed in the lab, not
  in production):** the dataset settings page cannot save a vision-off dataset whose config stores
  `vision_retrieval_id: null`, and says nothing.
  - **Where (fork `292e19978`):** `web/src/pages/dataset/setting/python/form-schema.ts`: `vision_retrieval_id:
    z.string().optional()` (also `symbol_domain` and the `visual_graph_*` keys, `optional()`); the save runs through
    `form.handleSubmit` (`saving-button.tsx`), so a schema refusal blocks the request.
  - **Bug:** `optional()` refuses JSON null. The form loads the stored config over its defaults, so a stored null
    reaches the schema. While vision is off the vision model field is hidden, so the refusal shows no message: the
    Save button does nothing. Example: any of the 5 production datasets with vision off and
    `vision_retrieval_id: null` (read-only probe, `rag_flow.knowledgebase`, `json_contains_path`); one production
    dataset also stores null `symbol_domain` and `visual_graph_*` keys.
  - **Evidence:** lab render test of the ported form (`fork-profile/__tests__/save-body.test.tsx`, book fixture with
    a lab profile config) never called `updateKb` before the fix; `formSchema.safeParse` of the loaded values names
    `parser_config.vision_retrieval_id` "Expected string, received null".
  - **Lab fix:** ragflow_go `cf43e46ec` (merged `3274618ec`), `nullish()` for the stored-null keys; pin
    `form-schema.test.ts` "admits the JSON nulls stored for unset vision and visual-graph keys" plus the golden save;
    mutant (`vision_retrieval_id` back to `optional()`) killed. Not vendored code (web).
  - **Production fix steps:** in `python/form-schema.ts` make `vision_retrieval_id`, `symbol_domain` and the
    `visual_graph_*` keys `.nullish()`; the `superRefine` still requires a model when vision is on. Pin: parse a
    vision-off config with those keys null.
  - **Comparison:** none.
  - **Production status:** fixed in the fork, not deployed (fork `f5a483cda`, invariant 214, with RC-37/38): every
    schema key whose backend `ParserConfig` field is `| None` is `nullish()` (24 keys, incl. `vision_sparse_model_id`
    and the `table_column_*` keys), not only the lab's set.
  - **Lab status (2026-11-05, r36):** ported in `web/` `fork-profile/form-schema.ts` (the 13 keys the lab lacked);
    `form-schema.test.ts` `it.each` per key, mutant wm2 killed. Commit `66f6fcf2d`; merged 2026-11-05 (the lab serves no web build).
- **RC-37 (code-read 2026-10-29 in the lab's D24 slice B enumeration; same code in production, latent: 0 of 18 active
  production chats hold an affected key; not fixed):** a chat settings save from the web deletes every stored
  `llm_setting` key the form schema does not declare.
  - **Where (fork `292e19978`):** `web/src/components/llm-setting-items/next.tsx:78-110` (`LlmSettingFieldSchema`),
    `web/src/pages/next-chats/chat/app-settings/chat-settings.tsx:62` (`zodResolver(formSchema)`), `:163` (`updateChat`,
    PUT, `services/next-chat-service.ts:56-58`); `api/apps/restful_apis/chat_api.py:912` `update_chat` stores the
    request's `llm_setting` as sent (`update_by_id`); only PATCH (`:1002`, merge `:1035`) merges.
  - **Bug:** `z.object` strips undeclared keys and `zodResolver` returns the parsed values, so the PUT body's
    `llm_setting` lacks them and replaces the stored map. Keys the backend reads that no form field declares:
    `rerank_window` (`dialog_service.py:1542, :1861`), `citation_fallback_max` (`:3352`), `answer_revision_enabled` (`:3655`),
    `vision_grounding_request_timeout_seconds` (`:2663`; GET fills 600 from `_DEFAULT_LLM_SETTING`, the stored row loses an
    operator value). An API-set value silently reverts to the code default on the next web save.
  - **Evidence:** node probe of `zodResolver` over a `z.object` with an undeclared key (lab web install, zod 3.25.76,
    `@hookform/resolvers` 3.10.0, same pins as the fork): the key is gone from the values. Production probe
    (read-only, `rag_flow.dialog`, `json_contains_path`, status 1): 0 of 18 chats hold any of the four keys.
  - **Lab fix:** none yet; the lab's schema has no vision key at all, so a lab save drops 19 keys on the TCM chat. The
    D24 slice B chat port must keep undeclared stored keys (`r35_3b/slice_b_enumeration.md`).
  - **Production fix steps:** keep undeclared keys in the save: either `.passthrough()` on the `llm_setting` object
    schema, or have `update_chat` merge `llm_setting` over the stored map as PATCH does. Pin: save a chat whose stored
    `llm_setting` holds `rerank_window` and assert the PUT body (or the stored row) keeps it.
  - **Comparison:** the lab drops more (every vision key) until slice B lands.
  - **Production status:** fixed in the fork, not deployed (fork `f5a483cda`, invariant 214). The operator's choice
    "PUT merges" is kept and extended: the web switches are key-presence (`setLLMSettingEnabledValues`), so a plain
    merge could not turn a parameter off. Rules: a submitted null removes a key and the web sends null for a
    switched-off variable; a model pair the PUT carries replaces the stored pair whole; a submitted value drops a
    stored `<key>_enabled`. PATCH (the SDK) is unchanged. **Deploy order:** API restart first, then the web build,
    then a hard reload of open tabs; never the full rebase gate before the restart (it builds the web).
  - **Lab:** slice B must keep the same wire rules (null removes; pair replaced whole) if the lab web keeps
    key-presence switches.
  - **Lab status (2026-11-05, r36):** ported (O5). Go `UpdateChat` PUT merges over the stored `llm_setting` in
    `internal/service/chat.go` (null removes; a submitted pair replaces whole; `<key>` drops `<key>_enabled`); PATCH
    unchanged. Web `withRemovedLlmSettingKeys` replaces `mergeChatLlmSetting` (D3). Pins `TestChatPut*`, mutants
    cm1-cm6 killed (cm6 after an added cell). Commits `b03eeb747`, `66f6fcf2d`, `ef1e5447d`; Go deployed 2026-11-05, web merged (the lab serves no web build).
- **RC-38 (code-read and probed 2026-10-29 in the lab's D24 slice B design; production, 1 text-only chat affected;
  not fixed in production, avoided in the lab):** the chat API fills `rerank_blend_alpha: 0.7` on create and on every
  read, so the modality-aware default (inv-36: 0.7 vision, 1.0 text-only) never applies to a chat created or saved
  through it.
  - **Where (fork `6560ae859`):** `api/apps/restful_apis/chat_api.py:257-284` (`_DEFAULT_LLM_SETTING`,
    `rerank_blend_alpha: 0.7` at `:267`), `_apply_llm_setting_defaults` `:716-722` (fills absent and null keys), called
    by `_apply_chat_defaults` on create (`:788`) and by `_build_chat_response` on every response (`:308-310`);
    `web/src/pages/next-chats/chat/app-settings/chat-settings.tsx:139-152` keeps alpha when "dirty or stored", and the
    GET fill makes it always look stored; `api/db/services/dialog_service.py:1057-1075` (`_coerce_optional_blend_alpha`:
    `None` = modality-aware default) and `:1548-1549` (an explicit value is used as given).
  - **Bug:** the default the form comment and inv-36 rely on (alpha absent → 1.0 on the text-only path) is unreachable
    for any chat created by the API or saved from the web: the stored value becomes 0.7 and the text-only path blends
    30% of the pre-rerank score into its ranking.
  - **Evidence:** production probe (read-only, `rag_flow.dialog`, status 1): `rerank_blend_alpha` 0.7 on 9 of 18
    active chats, absent on 9; of the nine, "Tarot" (`8d737d04fd2911f0b935cf77d9f314da`) has no dataset with
    `enable_vision_rag`, so it runs text-only on 0.7.
  - **Lab fix:** none needed: the lab Go chat API stores and answers `llm_setting` as sent (no fill), and the slice B
    design (`r35_3b/slice_b_design.md` B5) fills form defaults on the web side without alpha, so "stored" means stored.
  - **Production fix steps:** remove `rerank_blend_alpha` from `_DEFAULT_LLM_SETTING` (or skip it in
    `_apply_llm_setting_defaults`); then, with an operator OK, clear the stored 0.7 on chats whose operator never set it
    (at least text-only chats such as "Tarot"; the vision chats get 0.7 from the default anyway). Pin: create a chat
    without alpha and assert the stored and answered `llm_setting` has no `rerank_blend_alpha`.
  - **Comparison:** none.
  - **Production status:** fixed in the fork, not deployed (fork `f5a483cda`, invariant 214). Production step after
    the restart (operator OK, decided 2026-10-30): clear Tarot's 0.7 with PUT `{llm_setting: {rerank_blend_alpha:
    null}}` through the API (null removes), GET before and after.
  - **Lab status (2026-11-05, r36):** no Go change (Go fills no `rerank_blend_alpha`); the null-removes PUT rule now
    holds in the lab through the RC-37 port (`TestChatPutNullRemovesTheKey`). Go deployed 2026-11-05.
- **RC-39 (observed 2026-10-29 during the inv-208 re-parses; production; not fixed):** the parse executor keeps
  Docling's layout models on the shared GPU after use, which leaves the vision encoder too little VRAM for a large
  page.
  - **Where:** `ragflow_test` runs with `DEVICE=cuda` (`common/misc_utils.py:237`). The common task executor loads
    Docling onto the GPU and keeps about 7.5 GB resident between tasks. `run_vision_sidecar`'s `gc.collect()` and
    `torch.cuda.empty_cache()` (`rag/svr/task_executor.py:1669-1675`) cannot free memory that cached models still
    reference.
  - **Evidence:** the GPU was at 15.7 GB before the parse (encoder 7.9, reranker 7.1, API 0.6) and at 23.4 GB during it,
    752 MiB free.
    - `jina-hf-runtime` logged 15 CUDA OOMs in 90 min ("Tried to allocate 830.00 MiB") and was restarted by Docker.
    - Two copies of one 805-page book (`9a20eeb8`, `9af98282`, TCM) both failed fail-closed at pages 733–756 (encode
      read timeout or connection reset). `f437e7c3` failed on "Connection refused" while the encoder restarted.
    - A restart of `ragflow_test` freed the memory: 8.9 GB free afterwards.
  - **Effect:** any large PDF parse on this card can fail closed, and a re-parse leaves the document out of retrieval
    until it succeeds.
  - **Workaround (applied 2026-10-29, operator):** check free VRAM before large parses; if a task executor holds it,
    restart `ragflow_test`. Parse large documents one at a time.
  - **Production fix (open):** release Docling's models after a parse, or give the parse executor its own GPU memory
    budget. Pin: VRAM after a Docling parse returns to its level before the parse.
  - **Production status:** open (workaround in use).
- **RC-40 (observed 2026-10-29/30 during the inv-208 re-parses; production):** the failed-parse cleanup scrolls the
  main collection on owner fields that have no payload index. It times out and stalls the server's settle loop.
  - **Where:** `DocumentService.detach_document_qdrant_ownership` (`api/db/services/document_service.py:948-1000`),
    called by `_purge_document_chunks` from `_sync_progress`. It filters `ragflow_<tenant>` on `source_doc_ids`,
    `source_id` and `doc_ids_kwd`.
    - In production none of the three was indexed. The collection holds 534,740 points; `source_id` is on 370,589 of
      them.
    - Invariant 200's index lists and `scripts/ensure_qdrant_filter_indexes.py` do not include them.
  - **Evidence:**
    - "Failed-doc cleanup: derived Qdrant ownership … timed out" (13:55 and 13:58, `f437e7c3`).
    - A stack dump of the app's own settle step blocked in `qdrant_client.scroll` under `:968`.
    - The settle loop updated no document from 21:56 until 01:49, while all documents' parse state waited. The two
      failed TCM books were cleaned only at 01:49 and 06:02.
  - **Applied 2026-10-30 07:43 UTC (operator OK):** keyword payload indexes on the three fields in
    `ragflow_18ae692a25c011f0b40b0242ac140007`, built online, collection green. Script: session scratchpad
    `qdrant_owner_indexes.py`.
  - **Fork fix (DONE, fork `3269f0be9`, 2026-10-30):** the three fields are in `TEXT_FILTER_INDEX_FIELDS`, which
    also feeds `ensure_qdrant_filter_indexes.py`. The pin and 3 mutants are in place, and Grok asked for no code
    change. The script's dry run on production reports every collection `complete`.
  - **Lab:** the re-vendor must widen the Go gateway `checkPayloadIndex` to the new fields.
  - **Lab status (2026-11-05, r36):** done. `textFilterIndexes` in `internal/forkindex` now holds 10 fields (the three
    added as keyword; `TestGatewayAdmitsTheForkSchemaBodies`, wrong-schema refusal cell, mutants im1/im2 killed).
    O6: the 3 text collections lacked the indexes; 9 keyword indexes created 2026-11-05 after Qdrant snapshots.
    Commit `b03eeb747`; deployed 2026-11-05.
  - **Production status:** indexes applied on the main tenant. **DEPLOYED** 2026-11-01 09:56 UTC (fork
    `3269f0be9`, restart together with RC-41 and RC-45).
- **RC-41 (observed 2026-10-29; production):** a parse task cancelled while its window was encoding keeps its row at
  progress 0.95. Nothing settles it, so the document can never be re-parsed.
  - **Where:** the row froze just after "Docling Parsing done / Generate N chunks" when the encoder failed (RC-39) and
    the document's tasks were cancelled. The message was acked, so the orphan reaper (`reap_orphaned_tasks`, pending
    messages only) cannot see it. `_sync_progress` treats the row as unfinished, so the document never reaches the
    failed-parse cleanup, and the parse endpoint refuses it ("still has an active or unsettled prior parse").
  - **Evidence:** `9a20eeb8` task `0472b64e…` (pages 756–768) and `9af98282` task `023b1088…` (744–756), both at
    0.95 for hours after the cancel.
  - **Workaround applied 2026-10-29:** `TaskService.settle_stalled_task` (the reaper's own settle) on each row. The
    settle loop then cleaned both documents (slowly, RC-40).
  - **Also observed:** the stop endpoint turned a RUNNING document into CANCEL. It was cleaned the same way.
  - **Fork fix (DONE, fork `3269f0be9`, invariant 209, 2026-10-30; NOT deployed):** `handle_task`'s cancel branch
    calls `settle_stalled_task(..., append=True)`. The settle is gated on `0 <= p < 1` and wrapped, so the ack
    still runs.
    - 13 pins and 5 mutants.
    - Fable verification (SQLite probe): a CANCEL document whose rows are all -1 is purged, and the parse endpoint
      then accepts it.
    - Grok: commit, hold the restart.
  - **Production status:** **DEPLOYED** 2026-11-01 09:56 UTC together with RC-45 (fork `3269f0be9`).
  - **Lab:** `task_executor.py` and `task_service.py` are vendored, so the re-vendor covers RC-41 after RC-45.
  - **Lab status (2026-11-05, r36):** vendored but dead in the lab: the lab never runs `handle_task`
    (`has_canceled` is `lambda: False`, `canonical_bootstrap.py`), so the "re-vendor covers RC-41" line above is
    refuted. Go's ingestion task has its own STOPPED state machine (`internal/service/document_parse.go`). The
    vendored `test_cancel_settle` needs live MySQL and did not run in the lab (revendor_r36.md §5). Deployed 2026-11-05.
- **RC-42 (observed 2026-10-30, the post-B2 TCM visual-graph rebuild; production; not fixed):** the visual-graph
  text kNN (stage 6a) fails whole batches on chunk rows that have no `dense` vector, so the build aborts.
  - **Where:** `rag/visual_graph.py:520-560`. 6a scrolls the dataset's text chunks with `chunk_filter`, then
    queries each one BY POINT ID with `using="dense"`, 64 per `query_batch_points`.
    - Chunk rows without evidence text are stored with no text vectors (`QdrantConnection.insert` logs them).
    - Qdrant answers such a query with 404 "Vector with name "dense" for point not found", which fails the whole
      batch of 64.
  - **Evidence:** task `b7ad553ad47a11f1a804874711508c9e` (TCM, 2026-10-30 16:37 UTC) logged "41614/41742 text kNN
    queries failed — aborting before write".
    - A read-only replay of the first batch: 7 of 64 points 404 one by one. Each has empty content and no vectors.
    - No graph row was written, so the TCM graph is still the 2026-07/08 build. It references the region points B2
      deleted (1,237) and lacks the ones B2 minted (544).
  - **Fork fix (fork `0251d7dee`, 2026-10-30):** `_evidence_text_extension`'s scroll filter requires
    `HasVectorCondition(dense)`. That covers the whole 6a/6b universe, and the per-point kNN filters inherit it.
    - The TCM probe found 4,091 vectorless rows (4,090 empty image chunks, 1 markup-only). They get no text node,
      no edge and no 6b slot.
    - 7,505 vision points list such a chunk in `source_chunk_ids` (10,389 refs). Those structural edges are not
      built; figure nodes keep the full list in `adjacent_chunk_ids`.
    - Pins per shape. Mutants M1 and M2 killed. Grok PROCEED WITH FIXES, all findings taken. Rebase invariant #58.
  - **Lab:** `vision_sidecar/vendor/rag/visual_graph.py` carries the same 6a code. Re-vendor the fix (open).
  - **Production steps after the fix:** restart (operator OK), then re-run the TCM visual-graph build
    (`run_index … visual_graph`); the inv-208 purge waits for it.
  - **Production status:** fixed in the fork, not deployed (restart pending). Blocks the inv-208 TCM rebuild until then.
  - **Update 2026-10-30:** deployed by the 18:37 UTC restart. TCM rebuild task `513b33f0` finished 6a on 37,651
    chunks (41,742 − 4,091 vectorless), past the point where `b7ad553a` died.
  - **Lab status (2026-11-05, r36):** done by the vendor update (`a4750ba1f`; "re-vendor the fix" above). Not reached
    in the lab: the VG build is refused in plan mode and the query leaf S24 is unchanged. The vendored
    `test_visual_graph` needs live Redis (revendor_r36.md §5). Deployed 2026-11-05.
- **RC-43 (observed 2026-10-30, fork triage r5; production; not fixed):** artifact enrichment reports no progress
  for hours.
  - Between entry and the final `progress_cb(1.0)` (`task_handler.py:914`), the only `progress_cb` calls are cancel,
    skip and failure.
  - Run `6a062d5e…` (TCM Herbology book) sat at 0.056 from 13:54 to 18:37 UTC while doing VLM work and then
    encoding. It looked stuck, and the 18:37 restart killed it. The settle loop re-queued it as `37b1d05c`.
  - Fix: stage progress inside enrichment. Observation, not verified: encodes may not be batched.
  - **Lab status (2026-11-05, r36):** vendored (with RC-44, fork `e56a3e697`); no Go change. Enrichment is reached,
    but stage progress goes to `EnrichRecorder` only and the Go row shows none (a gateway route would be needed,
    not proposed). `test_canonical_enrich` 74 OK incl. the lane-failure messages. Deployed 2026-11-05.
- **RC-44 (observed 2026-10-30, fork triage r5; production; not fixed):** after a crash, the redelivered enrichment
  task meets the dead run's per-document lock (`timeout=1800`, `task_handler.py:707-709`) and ends at -1 with
  "another run holds this doc". That reason is false: nothing holds it.
  - Fix: an honest skip reason (lease left by a dead run), or a lease owner check.
  - **Fixed in the fork (2026-11-02), not deployed:** fork `e56a3e697`, invariant 215, together with RC-43 (stage
    progress 0.10/0.20/0.60/0.90 and a 30 s heartbeat on the task row). RC-44 took the honest-reason option: the
    lease value is `"<task id>:<uuid>"` and a failed acquire names the holder and its TTL. A lease keyed by the task
    id alone was rejected in review: `queue_product` retries XADD, so one task id can be delivered twice while the
    first run is live, and a shared token lets the duplicate delete the live lease (invariant 156d).
  - **Follow-up (not done):** an evidence-based takeover of a dead run's lease (same consumer with another boot time,
    or a dead consumer heartbeat, plus an atomic compare-and-delete on the full old value), so a redelivery after a
    restart need not wait up to 30 min. Only if that wait matters.
  - **Lab status (2026-11-05, r36):** vendored with RC-43; no Go change. `lock_value` is absorbed by the lease
    adapter and `GatewayLease.acquire` always returns True; Go's lease owner is already unique per run
    (`forkrun/fork_enrichment.go`). `test_canonical_enrich` 74 OK. Deployed 2026-11-05.
- **RC-45 (found 2026-10-30, RC-41 verification; both; pre-existing; fork fixed, not deployed):** `DocumentService._sync_progress`
  counts a per-document RAPTOR (non-ingestion) -1 row as `bad`. A document whose ingestion rows are all 1.0 then ends
  FAIL, and `_purge_document_chunks` wipes its parsed chunks.
  - **Where:** fork `api/db/services/document_service.py` ~1591-1657. Only `artifact_enrichment` rows are excluded
    from the settle set. `TaskService.update_progress` and `cancel_non_ingestion_tasks_of` both say a failed or
    cancelled additive task must not FAIL or wipe the parsed document.
  - **Evidence:** in-memory SQLite probe, Fable verification of RC-41:
    - a RUNNING document with parse rows at 1.0 and a RAPTOR row at -1 ends `run=FAIL`, purged, rows deleted;
    - the old shape, with the RAPTOR row at 0.5, stays stranded instead.
  - **Reach:** today through `set_progress(-1)` on RAPTOR (a callback after the cancel flag, or a hard failure).
    RC-41 adds RAPTOR cancels raised directly (`raptor.py` ~203-208).
  - **Fork fix (DONE, fork `44c78de3e`, invariant 210, 2026-10-30; NOT deployed):** design `design_RC45.md`
    (`f6c3c9ba5`, §6). When every ingestion row is complete and an additive row exists:
    - not cancelled → DONE, no purge;
    - cancelled → stays CANCEL, purge skipped (B3 widened from enrichment to any additive row).

    Grok's design review narrowed the cancel half: a CANCEL from `remove_document` or the SDK/chunk-API stops must
    not become DONE. 10 pins, 5 mutants killed; the Grok code review found no defect.
    - Correction: per-document RAPTOR has no caller today (`queue_per_doc_raptor_task`), so the RAPTOR reach was
      latent. Enrichment rows are the live additive rows.
  - **Lab:** a hard input to the lab's enrichment design: a follow-up row's -1 must never FAIL or purge the parsed
    document.
  - **Lab status (2026-11-05, r36):** vendored (fork `44c78de3e`); Go-owned document progress, no Go change: Go's
    ledger readers select only the empty `task_type`, so enrichment rows never set document state
    (`internal/ingestion/forkrun/enrichment.go`). Vendored `test_settle_additive_rc45` collects but needs live MySQL
    (revendor_r36.md §5). Deployed 2026-11-05.
  - **Production status:** **DEPLOYED** 2026-11-01 09:56 UTC together with RC-41 (fork `44c78de3e`).
- **RC-46 (code-read 2026-11-01, lab enrichment S1–S5 sweep; production; not fixed):** the residual-VLM lane of
  artifact enrichment has no stop-on-error and no call bound. After a model error it still calls the model for every
  remaining candidate. It raises only after the loop, and stores nothing for an `error` decision.
  - **Where:** fork `rag/svr/task_executor_refactor/artifact_enrichment.py` `adjudicate_abstain_candidates`:
    - `cap = max_calls if max_calls is not None else len(candidates)`;
    - the loop never breaks on `error`;
    - `if stats["error"]: raise ResidualVlmLaneError` comes only after the loop.
  - **Reach:** `task_handler.py` ~763-771 runs the lane whenever a VLM model is set and enrichment is on, and passes no
    `max_calls`. The resweep (`document_service.py` ~1997-2000, "deliberately no … hard retry cap") re-runs the whole
    lane each pass. A dead or failing endpoint therefore costs one paid call per candidate per run, again on every
    resweep and redelivery.
  - **Solution:**
    1. In the loop of `adjudicate_abstain_candidates`, keep a `stopped` flag. After the first `error` decision every
       further candidate that misses the decision store is recorded as `error` without calling
       `_adjudicate_candidate`. A store hit is still reused, since it costs nothing.
    2. Replace the positional `max_calls` with a bound on real calls (store misses), read from a setting
       `ARTIFACT_ENRICHMENT_VLM_CALL_CAP` (`common/constants.py`; 0 = unbounded, so behaviour is unchanged until the
       operator sets it). When the bound is reached, the remaining misses are `error` without a call, with
       `stats["stopped_at_cap"] = True`. Overflow handling is RC-47.
    3. The existing tail stays: `stats["error"] > 0` raises `ResidualVlmLaneError`, the handler keeps the settled
       merges, writes the groups, ends -1 and does not stamp (`task_handler.py` ~896-902). The resweep re-asks only
       the misses (invariant 153e).
    - Pins (5-candidate fixture, scripted `_adjudicate_candidate`): candidate 2 returns `error` → 2 calls, 3 `error`,
      raise; cap 3, all `merge` → 3 calls, `stopped_at_cap`, raise, no stamp; 2 store hits + cap 1 → 1 call, 2 reused.
      Mutants: no break after `error`; count store hits against the cap; cap off by one.
    - The lab's tested shape is `bounded_adjudicator` in `vision_sidecar/canonical_enrich.py` (pins P41–P43 in
      `test_canonical_enrich.py`); port that logic into the fork function rather than wrapping it.
  - **Production steps after the fix:** restart (operator OK). Set the cap only after a dry estimate of the candidate
    counts. No data migration.
  - **Lab:** handled by the wrapper with `fork_sidecar.enrichment_vlm_call_cap`. After the fork fix is re-vendored,
    remove the wrapper and pass the lab config into the fork's setting (one path).
  - **Fixed in the fork (2026-11-01):** fork `4bc50dfe7`, invariant 212, with RC-47. Codex gpt-6.1-sol review:
    round 1 SHIP WITH FIXES, round 2 SHIP. 8 mutants killed. **Not deployed:** it goes live with the next authorized
    restart. The cap defaults to 0 (unbounded), so the only live change is the stop after the first error.
    - **Correction to step 2 above, and a lab defect (`bounded_adjudicator`, the same shape):** counting every store
      miss is wrong. A `no_crop` candidate or one with fewer than 2 members ends before the model call and is never
      stored, so counting it spends the bound again on every run. With at least cap-many of them ahead of an
      unanswered candidate, that document is never stamped. The fork counts a call through a `take_call` hook that
      `_adjudicate_candidate` asks right before `async_chat`. Pin:
      `test_adjudicate_call_cap_never_spends_on_a_candidate_without_a_call`. The lab wrapper counts before calling
      `original`; the re-vendor (wrapper removed, lab config passed into the fork setting) closes it.
  - **Lab status (2026-11-05, r36):** wrapper reduced, not removed (O3; the "wrapper removed" lines above are
    superseded). `bounded_adjudicator` in `vision_sidecar/canonical_enrich.py` now takes the fork's 6th argument
    `take_call` and enforces the lab cap (0 = no calls) through it, so the fork's call no longer raises `TypeError`.
    `LabCallCapTests`, mutants py1-py3 killed; post-deploy stub run: cap 0 made 0 calls, cap 3 made 3. Commit
    `19b9e93bc`; deployed 2026-11-05.
- **RC-47 (code-read 2026-11-01; production; latent):** the same function's `max_calls` overflow is silent. Candidates
  past the cap count as `overflow`, never as `error`, so no `ResidualVlmLaneError` is raised and the version is
  stamped. The skipped candidates are never adjudicated again.
  - **Reach:** not reached today. The only production caller (`task_handler.py` ~768-771) passes no `max_calls`.
    It becomes live the moment anyone sets `max_calls` as the RC-46 fix: fix both together.
  - **Solution:** remove the positional `max_calls` parameter together with RC-46 step 2 (its only use is this
    overflow branch), so no caller can truncate silently. If a positional bound is kept for the P2-4b eval snapshot, an
    overflowed candidate counts into `stats["error"]` (lane failure, no stamp), never into a separate `overflow` bucket.
    - Pin: 5 candidates, bound 3 → `ResidualVlmLaneError`, no stamp. Mutant: count overflow outside `error`. The lab's
      control `test_control_the_forks_max_calls_truncates_silently` flips to the failing shape and becomes the pin.
  - **Production steps after the fix:** none beyond the RC-46 restart.
  - **Lab:** handled (the wrapper does not use `max_calls`).
  - **Fixed in the fork (2026-11-01):** fork `4bc50dfe7` together with RC-46 (invariant 212). `max_calls` and the
    `overflow` bucket are removed; a candidate past the cap is `error` (pin
    `test_adjudicate_call_cap_overflow_is_an_error_never_a_silent_stamp`). **Not deployed.**
  - **Lab status (2026-11-05, r36):** taken with RC-46: the vendored loop has no `max_calls` or `overflow`; a call
    past the lab cap ends as `error` via the reduced wrapper (`LabCallCapTests` C2, stop-at-cap). Commit `19b9e93bc`;
    deployed 2026-11-05.
- **RC-48 (code-read 2026-11-01; production; FIXED in the fork 2026-11-02 `30a2c0b4f`, invariant 217, NOT deployed;
  built as DELETE of the row, not -1: a persistent fault would add a -1 row per poll; prod probe 0 stranded rows, so
  no recovery update; stall inferred from code, not observed):** the enrichment
  auto-queue inserts the `task` row (progress 0.0), then enqueues to Redis, and swallows a failed enqueue
  ("auto-queue failed (non-fatal)").
  - **Where:** fork `api/db/services/document_service.py` `_maybe_queue_artifact_enrichment`:
    `bulk_insert_into_db(Task, …)` then `assert REDIS_CONN.queue_product(…)` inside `except Exception`.
  - **Effect:** the row stays at 0.0 with no message behind it.
    - Skip #2 of the same function treats any progress outside {-1, 1} as in flight, so every later settle, resweep
      or config backfill skips the document.
    - The settle loop excludes enrichment rows, and `reap_orphaned_tasks` sees only pending stream messages. Nothing
      resets the row, so the document is never enriched until it is re-parsed.
  - **Reach:** settle and resweep, on a Redis failure between the insert and the enqueue. Rare.
  - **Solution:**
    1. Split the `try`: the insert and the enqueue get their own handling. When `queue_product` fails or returns
       False, set the just-inserted row to -1 with `progress_msg` "enqueue failed: <error>" (`TaskService.update_by_id`),
       then log. Skip #2 treats -1 as terminal, so the next settle or resweep re-queues the document.
    2. Recovery for rows already stranded: a one-shot read-only probe lists enrichment rows with progress 0.0, no
       pending stream message and `begin_at` older than the lock timeout (1800 s); an operator-approved update sets
       them to -1. Run it once after the deploy.
    - Pins: `queue_product` raises → row -1 and the next call queues a new row; `queue_product` returns False → same;
      the success path is unchanged. Mutant: leave the row at 0.0 on failure.
  - **Production steps after the fix:** restart (operator OK); run the stranded-row probe (read-only), then its update
    with operator OK.
  - **Lab:** handled differently. Go creates the row with `published false`; the sweep publishes or abandons it (pin P7).
  - **Lab status (2026-11-05, r36):** confirmed, no change: Go-owned (`internal/ingestion/forkrun/enrichment.go`
    unpublished row plus sweep); the vendored fix is dead in the lab. Deployed 2026-11-05.
  - Related, not the same: RC-44 (stale lock after a crash).
- **RC-49 (code-read 2026-11-01, EPUB enumeration; production; not fixed):** the EPUB path drops images.
  - **Where:**
    - fork `deepdoc/parser/epub_parser.py`: hard caps `_MAX_IMAGES_PER_ITEM = 128` (break), `_MAX_STACK_PER_SLOT = 8`
      (skip), `_MAX_IMAGE_BYTES` 32 MiB (skip), each with only a log warning; `if not item_sections: continue` (~143)
      runs before the image loop, so a spine item without text (a plate, figure or cover page) loses every image.
    - Same class downstream: `rag/app/naive.py` (EPUB branch ~1442-1444) drops a section with empty text together
      with its image; `rag/nlp/__init__.py` `tokenize_chunks_with_images` (~1085) skips an empty-text chunk and its
      paired image; `naive_merge_with_images` loses an image whose section text is empty when it is the last section
      or under custom delimiters. These are latent for the parsers checked (Markdown sections keep the image syntax as
      text), but they would swallow the EPUB fix below.
  - **Reach:** every `.epub` through `rag/app/naive.py` (`EpubParser().parse_with_images`). The drop is not shown to the
    user. The hard caps also break the core contract (no hard caps).
  - **Solution:**
    1. Text-free spine item: emit one section per image (or one stacked section per item) whose text is the image's
       `alt`/`title`/`figcaption`, else the item's title, else the file name, so the image travels on a non-empty
       section and reaches the image-chunk path (img_id, vision encoding) like other images.
    2. Remove the three count/size caps. The real bounds already exist downstream: the image decoder's pixel limit and
       the chunk image stack (`concat_img`). An image that fails to decode is reported, not silently skipped.
    3. Report drops: the parse callback message lists every image not attached (count and reason), so the document's
       `progress_msg` shows it.
    4. Downstream guards: in the EPUB branch of `naive.py` keep a section with an image even when its text is empty
       (the step-1 fallback text makes this rare); in `tokenize_chunks_with_images` keep an empty-text chunk that has
       an image as an image chunk (`doc_type_kwd = "image"`) instead of `continue`.
    - Pins: an EPUB fixture with a text-free plate item (1 image), an item with 130 images, a stacked slot of 9 and an
      empty-text section with an image → every image stored as a chunk image; mutants: restore each `continue`/cap.
  - **Measured reach (2026-11-02, lab P2 enumeration `artifact_enrichment/p2_rc49_enumeration.md` §5/§7):** the
    vendored (= fork) parser on the 29 lab EPUBs (21 TCM, 8 Psychology, same books as production) drops 1,152 of
    6,269 image references: text-free items 93 (25 books), 128-per-item cap 525 (3 books), 8-per-slot cap 534
    (17 books); Mastering Yang Style Taijiquan keeps 48 of 303. Production's 110 EPUBs were parsed 2026-05-09..10-09;
    the sampled book parsed before the image path (2026-07-05) has no stored image at all, so a re-parse is what
    brings the drops (and the images) in.
  - **Solution corrections (codex review r1 of the enumeration, verified):** step 4 must also cover
    `naive_merge_with_images` (an empty or delimiter-only section gets no paragraph at `rag/nlp/__init__.py:2195-2196`,
    at any position); step 2's "pixel limit + `concat_img`" is not a bound (`concat_img`/`_stack_images` grow without
    limit) and JPEG refuses a side above 65,500 px — merged chunk images already reach 62,666 px on Accupressure's
    Potent Points, so removing the stack cap needs a split rule for tall stacks, not a bigger stack; `image2id`
    converts only `RGBA`/`P`, so an `LA`/`I;16` chunk image fails the document on a vision run and is dropped
    otherwise (`rag/utils/base64_image.py:80`, `:108`, `:115-118`; latent on these books); `_load_region_vision_units`
    skips an image whose `id2image` is None (`rag/svr/task_executor.py:866-868`). The lab design (P2) settles the
    solution; this entry is updated with it.
  - **Production steps after the fix:** restart (operator OK), then re-parse the EPUB documents that have images
    (list by suffix + `img_id` count before/after; the re-parse also re-runs enrichment).
  - **Lab:** the same vendored code (`vision_sidecar/vendor/deepdoc/parser/epub_parser.py`, `rag/app/naive.py`,
    `rag/nlp/__init__.py`). Fix in the lab first per the operator rule, record the vendored change (manifest
    `lab_change`, L1), then re-parse the lab's EPUB test datasets.
  - **Lab status (2026-11-03):** implemented on branch `lab/p2-epub-images` (`4dfd63590`, `590a34ed3`, `13638d1e6`;
    diff reviews r1/r2 in `artifact_enrichment/review_p2_diff_r*.md`), not merged: the operator asked to fix the
    captionless-image duplicate text first (P2b, Part 2 of `handover_r54_rc3_then_p2b.md`). Files the fork port touches:
    `deepdoc/parser/epub_parser.py`, `rag/app/naive.py`, `rag/utils/base64_image.py`,
    `test/unit_test/deepdoc/test_epub_images.py`, `test/unit_test/rag/utils/test_base64_image.py`.
  - **Pre-existing side findings (verified in ragflow_p1 2026-11-03, not fixed by P2):** `image2id`
    (`rag/utils/base64_image.py:80`) converts `RGBA`/`P` with `convert("RGB")`, so transparent areas turn black
    instead of being composited (shared by every image producer); `_load_region_vision_units`
    (`rag/svr/task_executor.py:866-868`) skips an image chunk whose `id2image` is None without a log or count (V1);
    references the parser never sees (non-XHTML spine items such as an SVG cover, CSS backgrounds, `<object>`) are
    neither stored nor counted (F9); table HTML is appended after its item's prose, so table images and table text
    are out of reading order.
  - **Lab status (2026-11-04):** P2 and P2b (captionless-image crowding, `artifact_enrichment/p2b_crowding_design.md`
    r4) merged into main as `44fd65cf2` and deployed 19:01 UTC. Live parse of Potent Points on a throwaway dataset
    with `vision_adaptive_scope` on: 895 chunks, 419/419 images stored with empty text, 419 region vision points, no
    image twin, clean logs (`artifact_enrichment/p2b_live/results.md`). Recorded gaps accepted by the operator: World
    Century's 2,035 inline glyphs, table-only books with empty-text images (Acupuncture PM 291 of 326), the
    2,036/2,048 object margin, F13, the non-flagged datasets keep the old crowding until flagged and re-parsed
    (Psychology is planned in P5 step 6), and on TCM a text hit on the donor prose no longer brings the figure.
    **Files the fork port touches** (vendored paths = fork paths): `deepdoc/parser/epub_parser.py`,
    `rag/app/naive.py`, `rag/svr/task_executor.py`, `rag/svr/task_executor_refactor/chunk_builder.py`,
    `rag/svr/task_executor_refactor/task_handler.py`, `rag/utils/base64_image.py`, and the tests
    `test/unit_test/deepdoc/test_epub_images.py`, `test/unit_test/rag/svr/test_task_executor.py`,
    `test/unit_test/rag/utils/test_base64_image.py`. In production the skip report appears as an extra
    `callback(0.8, msg)` line in `progress_msg` and a WARNING (at most 20 ids).
- **RC-50 (code-read 2026-11-01, F-SET-4 design; production; latent; FIXED in the fork 2026-11-02 `19385de3f`,
  invariant 218, NOT deployed):** fix reads the URL path like JinaRerank's `_jina_endpoint_url` (one Jina provider
  `base_url` feeds both): `rerank`/`score` → `embeddings`, `v1` → `v1/embeddings`, bare host → `/v1/embeddings`, empty
  → public URL; host and query kept (not the substring rule proposed below; Codex). Design
  `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/design_RC50.md`. Original entry:
  `JinaMultiVecEmbed.__init__`
  (`rag/llm/embedding_model.py` ~648-649, factory `Jina`) overwrites any configured `base_url` with
  `https://api.jina.ai/v1/embeddings`.
  - **Reach:** a `Jina`-factory model with a custom endpoint would post document text to the public API.
  - Production read-only probe (2026-11-01): every jina-embeddings-v4 model is under `VLLM` or `HuggingFace` with a
    local `base_url`. There is no `Jina` provider, so nothing reaches it today.
  - **Solution:** `self.base_url = (base_url or "").strip() or "https://api.jina.ai/v1/embeddings"`; when a custom
    base names the API root (`…/v1`), append `/embeddings` the way the other OpenAI-shaped clients normalise. Pin:
    a constructed client with `http://local:8080/v1/embeddings` posts there (`requests.post` spy); empty → the public
    URL. Mutant: the old unconditional assignment.
  - **Production steps after the fix:** restart with the next deploy; no data change.
  - **Lab:** the same vendored code. Latent; the lab's Jina is the local runtime.
  - **Lab status (2026-11-05, r36):** vendored (fork `19385de3f`, with RC-64), model construction in the index/query
    workers. `embedding_check_golden.json` regenerated: only `vendored_source_head`/`source_sha256` moved, no case
    changed. Which factory the lab model rows resolve to is not recorded: see revendor_r36.md §3. Deployed 2026-11-05.
- **RC-51 (code-read 2026-11-01, enrichment sweep; production; FIXED in the fork 2026-11-02 `bab755c35`, invariant
  216, NOT deployed):** the residual-VLM decision store
  (`artifact_enrichment_vlm_decisions::{kb_id}::{doc_id}`, a Redis hash) is never deleted or expired.
  - **Fix as built:** solution 1 and 2 below, plus a lease barrier: `remove_document` refuses while an enrichment run
    holds the lease and sets that task's cancel flag (a re-parse deletes the run's row without cancelling it, RC-59).
    Design `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/design_RC51.md`. Remaining races: RC-60.
  - **Where:** written only by `_DecisionStore.put` (`artifact_enrichment.py` ~1133); the key function
    (`rag/utils/vision_rag.py:188`) has no other caller, so document delete, dataset delete and re-parse leave it.
  - **Effect:** a slow Redis leak per enriched document. Every re-parse mints new chunk ids, so old fields are never
    hit again ("the hash grows by the distinct candidates ever asked"). A deleted document's hash stays forever.
  - **Solution:**
    1. Delete the key wherever the document's chunks are purged: `DocumentService.remove_document` and the dataset
       delete loop (per doc id), next to the existing chunk delete; best-effort with a log, never failing the delete.
    2. On a re-parse (the `begin2parse` reset that clears `artifact_enrichment_version`), delete the key too: the old
       fields cannot hit, since the field hash includes `parse_generation`.
    3. No TTL: invariant 156 keeps answers across complete runs on purpose.
    - Pins: delete a document → the key is gone; re-parse → gone; a second enrichment run without re-parse → the key
      is kept and its fields are reused. Mutant: skip the delete in `remove_document`.
  - **Production steps after the fix:** restart; one-shot cleanup that `SCAN`s `artifact_enrichment_vlm_decisions::*`
    and deletes keys whose document id no longer exists (read-only listing first, delete with operator OK).
  - **Lab:** no gap. The lab stores decisions in `fork_enrichment_decision`, purged with the document (S4).
  - **Lab status (2026-11-05, r36):** "no gap" confirmed against the target: Go-owned, decisions purged with the
    document (`internal/ingestion/forkrun/purge.go`); the vendored fix is dead in the lab, no change. Deployed
    2026-11-05.
- **RC-52 (code-read 2026-11-01, F-SET-4 enumeration F14; production; not fixed):** a provider instance's metadata
  update changes the encoder under datasets that already hold its vectors.
  - **Where:** `api/apps/services/provider_api_service.py` `update_provider_instance_metadata` (~1805-1846), reached
    from `provider_api.py` (~594-605). It rewrites `base_url` and allows an instance rename with no check of which
    datasets use the instance's embedding models.
  - **Effect:**
    - A `base_url` change points the same `embd_id` at another server, so new chunks and queries are encoded by a
      different model than the stored vectors: retrieval degrades silently and nothing reports it.
    - A rename breaks every dataset whose `embd_id` names the instance (`model@instance@provider`): resolution
      fails on the next parse or query.
  - **Reach:** production read-only probe (2026-11-01): 7 live datasets with chunks reference embedding models by
    instance name (`…@default@VLLM` 6 datasets / 33,584 chunks, `…@default@HuggingFace` 10 / 40,338,
    `…@vllm-embedding-8000@VLLM` 1 / 43); 3 more use a tenant_model id (56,494 chunks), which a `base_url` change
    reaches the same way.
  - **Solution:**
    1. In `update_provider_instance_metadata`, before writing: list the instance's models with the embedding bit and
       the datasets that use them (`embd_id` equal to the tenant_model id or to `model@instance@provider`, and
       `tenant_embd_id` pointing at those models) with `chunk_num > 0`.
    2. If any exist and `base_url` changes or the instance is renamed, refuse with a message that names the datasets
       ("re-embed or move these datasets first"), unless the request carries an explicit `force` flag; `force` is
       logged with the dataset list. Chat/rerank models are not affected (no stored vectors).
    3. A rename with `force` also rewrites the `embd_id` strings of the affected datasets in the same transaction, so
       resolution keeps working.
    - Pins: instance with an embedding model used by a dataset with chunks: `base_url` change → refused, dataset
      named; rename → refused; same with `force` → accepted, rename rewrites `embd_id`; no dataset with chunks →
      accepted. Mutants: skip the check; check chat models only; forget the rewrite on rename.
  - **Production steps after the fix:** restart; no data change. Before any planned instance change, the operator runs
    the step-1 listing.
  - **Lab:** Go owns the provider routes in the lab; check whether the Go instance update has the same gap when this is
    fixed (not checked).
- **RC-53 (code-read 2026-11-01, RC-12 slice design review; ES/Infinity deployments; latent in production):** a
  `delete` whose `id` list is empty matches the whole KB.
  - **Where:** fork `rag/utils/es_conn.py` `ESConnection.delete` (~581-589: "If chunk_ids is empty, we don't add an
    ids filter"); `common/doc_store/infinity_conn_base.py` ~340 (`if not v: continue`), used by `delete` (~770). Only
    the `kb_id` the adapter adds remains, so `delete({"id": []}, …)` deletes every row of the dataset.
  - **Reach:** any caller that builds an id list that can be empty. Production runs Qdrant, where `MatchAny([])`
    matches nothing (`qdrant_conn.py` ~622-623), so production is not reached. The RC-12 sweep never passes an empty
    list (invariant 213).
  - **Solution:** in both adapters, an `id` key with an empty list deletes nothing and answers 0 (Qdrant parity).
    Pin per adapter: `{"id": []}` with rows present → 0 deleted. Before the change, list the callers that pass `id`
    (`codegraph callers delete` is too wide; grep `delete({"id"` / `"id":` conditions) and confirm none relies on
    the match-all.
  - **Status (2026-11-02): FIXED in the fork `1a52b52d7` (invariant 225), not deployed.** The hole was wider than
    written: OpenSearch had the same ids drop; OB, SereneDB, Infinity and memory GaussDB skipped *any* empty value;
    memory ES turned `{"id": []}` into `match_all` without `memory_id`. Correction: Infinity `{"id": []}` alone raised
    (unconstrained-filter guard); with `doc_id` it deleted the whole document. Fix: a top-level empty collection
    matches nothing in every non-Qdrant `delete` (`DocStoreConnection.delete_matches_nothing`). Enumeration of 82
    sites (`audits/prodbug_round4_20261025/enum_RC53_54.md` in the fork): no caller can pass an empty list today.
    Production steps: restart; no data change.
  - **Lab status (2026-11-05, r36):** vendored (fork `1a52b52d7`), not reached: the lab's Qdrant adapter
    (`qdrant_conn.py`) is untouched and the changed adapters are other stores. Vendored
    `test_doc_store_delete_inv225_226`; see revendor_r36.md §3. Deployed 2026-11-05.
- **RC-54 (code-read 2026-11-01, RC-12 slice; ES deployments; latent in production):** `ESConnection.delete`
  swallows every error except not_found and answers 0 (`es_conn.py` ~631-644), so a caller cannot tell "nothing
  matched" from "the delete failed". The RC-12 sweep re-lists to compensate (invariant 213).
  - **Solution:** raise after the attempts are exhausted (not_found stays 0); audit the callers that treat 0 as
    success first.
  - **Status (2026-11-02): FIXED in the fork `1a52b52d7` (invariant 226), not deployed.** ES, OpenSearch, memory ES
    raise the last error; a 200 answer with `timed_out`/`failures` raises `PartialDeleteError` without retry; OB
    re-raises. GaussDB not changed (RC-74). Callers that now surface a failure on ES: RAPTOR stale cleanup fails the
    task, user deletion aborts with `success False` instead of orphaning chunks, chunk routes answer an error instead
    of a false "deleted 0". Production steps: restart; no data change.
  - **Lab status (2026-11-05, r36):** vendored with RC-53 (fork `1a52b52d7`), not reached (`qdrant_conn.py`
    untouched; ES/OpenSearch paths only). Deployed 2026-11-05.
- **RC-55 (code-read 2026-11-01, RC-12 slice design review; all stores; not fixed):** skill row ids can collide.
  `skill_node_es_row` ids are `xxh64("skill:{kb}:{folder_name}")` and folder names leave out the parent path
  (`group-NN-<label>`, label falling back to "cluster"), so nodes under different parents can share an id: one
  overwrites the other on Qdrant/ES; Infinity holds both; `delete_skill` by `skill_kwd` removes both.
  - **Solution:** derive the id (and `skill_kwd`) from the full path, with a migration of stored rows, together with
    RC-12 (b) since skill rows are not stored on Qdrant today.
  - **Fixed in the fork (2026-11-03, invariant 228, with RC-12 (b)), not deployed:** `assign_skill_folders` gives
    every node its full path as `folder_name`/`skill_kwd`/id. The md `name` and the web tree label show the last
    segment. Routes are already `<path:skill_kwd>`.
    - No migration: the next skill run writes the new ids and the invariant-213 sweep removes the old flat rows on
      ES/Infinity. Qdrant held none.
    - Lab: the Go server's skill routes are single-segment and query other field names; it does not serve Python
      skill rows today (RC-83).
  - **Lab status (2026-11-05, r36):** the vendored writers (with RC-12 (b), fork `6f61fb8e6`) are not reached in the
    lab: RAPTOR and `structure_compile` are refused in plan. See RC-12. Deployed 2026-11-05.
- **RC-56 (observed 2026-11-01 in the fork; tests only):** `test/testcases/test_http_api/test_chat_assistant_management/test_chat_sdk_routes_unit.py`
  cannot pass at HEAD: all 17 tests fail on import under `--noconftest` (the quart stub lacks `g`, then `api.apps`
  lacks `AUTH_API`, possibly more), and without `--noconftest` the directory conftest exits on a missing
  `ZHIPU_AI_API_KEY`. The PUT/PATCH chat route tests in it protect nothing. Candidate for the test-drift sweep (with
  the 10 `test_doc_sdk_routes_unit.py` failures and the 4 `test_chunk_app` files noted in handover r9).
- **RC-57 (observed 2026-11-02 in production, read-only, and in the lab enrichment acceptance A1; production; not
  fixed):** "Artifact grouping" (`artifact_enrichment_enabled`) on a dataset without element grouping does nothing,
  stamps the document as enriched and reports success.
  - **Where:** `rag/svr/task_executor_refactor/artifact_enrichment.py` `enrichment_ungrouped_by_config` (~93-116,
    `chunk_token_num != 0` or a child delimiter → ungrouped) and `load_ordered_chunks_for_enrichment` (~155, returns
    `[]`); the handler then stamps the version and writes "Artifact enrichment: 0 chunks … 0 groups"
    (`task_handler.py` ~903-914). Reading-order ordinals exist only on the Docling path (`rag/nlp/__init__.py`
    ~1019-1029, ~1144-1159), so DeepDOC documents at `chunk_token_num 0` load but are all "unplaced". UI:
    `web/src/pages/dataset/setting/python/configuration/common-item.tsx` `ArtifactEnrichmentToggle` (~1469) and the VLM
    picker (~1600) have no gate or warning; only the separate "Element grouping" switch (~1555) sets
    `chunk_token_num 0`, and only it warns about Docling. Same code vendored under `vision_sidecar/vendor/`.
  - **Effect:** the toggle's tooltip promises figure/caption and table grouping; with the default 512-token chunks it
    never groups anything, the residual-VLM lane never sees a candidate (the configured VLM model is never used), and
    the stamp makes every later sweep skip the document as done. Nothing in the UI, the task message or the log says
    why.
  - **Evidence:** production read-only probe 2026-11-02: TCM, Psychology and music have `artifact_enrichment_enabled`
    true and a VLM model, dataset and every document at `chunk_token_num 512` with Docling (music also DeepDOC); all
    263 `artifact_enrichment` tasks of the three datasets ended progress 1 with "0 chunks … 0 groups". Only "TCM Test"
    (`chunk_token_num` 0/1) formed groups (e.g. 28,608 chunks → 6,177 groups). Lab A1
    (`audits/vision_critical_path_20261018/artifact_enrichment/acceptance/`): 512 → 0 chunks; DeepDOC at 0 → all
    chunks unplaced, 0 groups; both stamped.
  - **Solution:**
    1. UI: show the enrichment toggle's warning when element grouping is off or the layout is not Docling ("grouping
       needs Element grouping and Docling; with the current settings nothing will be grouped"), and the same under the
       VLM picker.
    2. Handler: when the loader is ungrouped by config, end the task message with the cause ("ungrouped:
       chunk_token_num 512 / no reading-order ordinals") and log it once per document at info, so the task list shows
       why. Keep the stamp (re-running would change nothing until the config changes, and a config change re-sweeps).
    3. Dataset update API: no refusal (an existing dataset may be switched to grouping later), but return the warning.
    - Pins: toggle on with `chunk_token_num 512` → warning rendered; Element grouping on + Docling → no warning;
      handler at 512 → message names the cause, stamp written; at 0 + DeepDOC → message says "no reading-order
      ordinals". Mutant: drop the cause from the message.
  - **Production steps after the fix:** restart and web build; no data change. The operator decides per dataset
    whether to switch TCM/Psychology/music to element grouping, which means a re-parse (chunk size changes).
  - **Lab:** same behaviour (vendored code unchanged); the lab TCM copy is a faithful 512/Docling copy, so the A2/A3
    VLM sample and the TCM backfill would make no calls and form no groups under the current config. Not fixed in the
    lab yet. Operator 2026-11-02: the lab TCM copy moves to element grouping (re-parse), see RC-58 for its VLM.
- **RC-58 (observed 2026-11-02 in production, read-only; production configuration; not fixed):** the residual-VLM
  model of TCM, Psychology and music points at a server that is down and, if restarted, would serve another model.
  - **Where:** `tenant_model` `62812a38b00c11f1b27127838a5dd4f4` = `Qwen/Qwen2.5-VL-3B-Instruct-AWQ` (type 9) on
    instance `qwen-vl-server` (`http://qwen-vl-server:8000/v1`), referenced by `artifact_enrichment_vlm_model` of the
    three datasets. Container `qwen-vl-server` (created 2026-09-26 06:00, `vllm/vllm-openai:v0.25.1`, restart
    `unless-stopped`) exited 1 at 10:45:36 the same day: "Free memory on device cuda:0 (7.73/23.55 GiB) on startup is
    less than desired GPU memory utilization (0.5, 11.78 GiB)". Its command serves `QuantTrio/Qwen3.5-9B-AWQ` with
    `--language-model-only` (text only), not the registered image model.
  - **Effect:** every residual-VLM call of those datasets would fail (connection refused); a restart without a GPU
    budget fails the same way; a successful restart would answer image prompts with a text-only model under the
    VL model's name. Masked today by RC-57 (no candidate ever reaches the lane at `chunk_token_num` 512); it surfaces
    as soon as a dataset moves to element grouping.
  - **Solution:** operator choice of the VLM for enrichment: point the datasets at a reachable image2text model (the
    lab uses the TCM chat model `qwen/qwen3-vl-235b-a22b-instruct@def`, `2c389cc2…`, OpenRouter) or rebuild
    `qwen-vl-server` with the VL model and a GPU budget that fits beside the jina runtime and the reranker (~9 GiB free
    on 2026-11-02). Either way, verify with one image prompt before enabling grouping. Optionally a model-validation
    check on dataset save that the picked VLM resolves and answers (fork has none).
  - **Lab:** the lab copy points at the TCM chat model instead (operator 2026-11-02); the old id is not registered in
    the lab.
- **RC-59 (code-read 2026-11-02, RC-51 review; production; FIXED in the fork 2026-11-02 `4b2162eaa` + `0aae6943f`,
  invariant 219, NOT deployed (API restart); ten re-parse entries, design `design_RC59_62.md`; Codex 2 rounds):** a re-parse of a DONE document does not
  cancel a running artifact enrichment.
  - **Where:** fork `api/apps/restful_apis/document_api.py` re-parse `_run_sync` (~1763-1783): the guard refuses only
    RUNNING/SCHEDULE and FAIL/CANCEL with tasks; for DONE it deletes every task row (`TaskService.filter_delete`), the
    enrichment row included, without setting its cancel flag.
  - **Effect:** the old run keeps its lease, keeps calling the VLM (paid calls) and writing old-generation decision
    fields until its pre-GC generation check abandons it; the new parse's enrichment meets the held lease (-1) until
    it ends. Since invariant 216 a document delete waits for that run (lease barrier).
  - **Solution:** call `cancel_non_ingestion_tasks_of(doc_id)` before the `filter_delete` (it sets the cancel flag of
    the doc's non-ingestion rows). Check `queue_tasks`/`queue_dataflow` re-parse entries for the same gap. Pins: a
    DONE document with a running enrichment row → its cancel flag set before the rows go. Mutant: drop the call.
  - **Lab:** check whether the Go re-parse cancels the enrichment run.
  - **Update 2026-11-02 (design reviewed, not implemented):** the gap is at ten re-parse entries, not one, and the
    proposed single call is not enough (`RedisDB.set` returns False instead of raising, so a failed flag is silent;
    refusing after the RUNNING stamp would strand a document). Plan: step A `stop_additive_runs_for_reparse` (flags
    live non-ingestion rows and the enrichment lease holder, refuses on a failed flag, before any mutation) and step B
    `delete_tasks_for_reparse` at the status route, parse route, chunk_api parse route (before its atomic stamp),
    both pipeline reruns, `scripts/audit_vision_image_refs.py --requeue`, the connector refresh of an existing
    document (`file_service` ~614-630 → `connector_service` ~597, no guard), and `reset_document_for_reparse`
    (chunk-method/pipeline change: wipes the index, deletes no rows). Design
    `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/design_RC59_62.md` (Codex plan rounds 1-2, APPROVE WITH
    CHANGES, folded in); invariant 219 reserved. Residual windows recorded there (a worker taking the lease after
    step B at sites 2/4/5; writes in flight when the flag lands).
  - **Lab status (2026-11-05, r36):** answers the "check whether the Go re-parse cancels" line: no data-safety gap.
    Parse, purge, the marker pass and enrichment share the `forkrun_<doc>` Kvrocks lease and the gateway checks the
    parse generation. Behaviour differs (O7): during an enrichment run a lab reset PATCH is refused as busy by
    `GuardForkDocuments` (`internal/ingestion/forkrun/purge.go`), and the Go stop does not cancel enrichment; "stop
    the enrichment, then reset" is a later slice. The settings generator carries a recorded cut with that reason
    (D5). Commit `ed9cce805`; deployed 2026-11-05.
- **RC-60 (code-read 2026-11-02, RC-51 review round 2; production; rare; (1) FIXED in the fork 2026-11-02
  `0a176123b`, invariant 221, NOT deployed (executor restart); (2) not fixed):** two races can still recreate
  the residual-VLM decision hash of a deleted document after invariant 216.
  - (1) One hung VLM call (`LLM_TIMEOUT_SECONDS` 600 × `LLM_MAX_RETRIES` 5) can outlast the 1800 s lease;
    `adjudicate_abstain_candidates` (`artifact_enrichment.py` ~1209-1212) calls `store.put` before the next
    `cancel_check`/renew. Narrow fix: `cancel_check()` after the await and before `store.put` (a lost lease raises);
    full fix: an HSET that checks the lease token atomically. **Narrow fix done** (`0a176123b`, write branch only;
    design `ragflow_p1/docs/develop/audits/prodbug_round4_20261025/design_RC60.md`; Codex SHIP). Residual: a stall of
    more than 1800 s between the renew and the HSET; the atomic HSET is not taken.
  - (2) `remove_document` keeps the document DONE during `record_doc_deletion` and the purge; a resweep in that window
    can queue an enrichment that takes the lease and writes after the drop (suspected, timing not traced). Fix: mark
    the document before the purge so the resweep skips it.
  - Both leave orphans only; the post-deploy SCAN of RC-51 removes them once.
  - **Lab status (2026-11-05, r36):** (1) vendored (fork `0a176123b`); enrichment is reached, no Go change (one more
    lease renew per stored decision through the admitted `GET /enrichment/lease`; Go refuses a put after stop). No
    new pin in r36. Deployed 2026-11-05.
- **RC-61 (observed 2026-11-02 in the fork; tests only; FIXED in the fork 2026-11-02 `6c0c276b1`: the stub gained
  `total_page_number`; both collection orders pass):** `test/unit_test/api/db/services/test_task_service_queue_tasks.py`
  (2 tests) fails whenever it is collected together with `test/unit_test/rag/svr/task_executor_refactor/test_task_handler.py`
  (conftest `_StubPdfParser` has no `total_page_number`); each file passes alone. Fix the stub or isolate it.
- **RC-62 (code-read 2026-11-02, RC-48 review; production; FIXED in the fork 2026-11-02 `6c0c276b1`, invariant 220,
  NOT deployed (API restart)):** the document "stop" route counts a failed
  enrichment row as in flight.
  - **Where:** fork `api/apps/restful_apis/document_api.py` (~1634, ~1888): `enrichment_in_flight` is
    `(t.progress or 0) < 1`, so a -1 row counts.
  - **Effect:** "stop" on a DONE document with any failed enrichment row calls `cancel_non_ingestion_tasks_of` and
    answers success instead of DATA_ERROR ("nothing to stop").
  - **Solution:** `0 <= (t.progress or 0) < 1`, the same rule as skip #2 and the resweep. Pins: -1 row → DATA_ERROR;
    0.4 row → cancel. Mutant: the old condition.
  - **Lab status (2026-11-05, r36):** no data-safety gap (Go `StopParseDocuments` cancels only the ingestion task,
    `internal/service/document_parse.go`). Behaviour differs (O7): the lab stop cannot stop a running enrichment, so
    a reset PATCH during one is refused as busy (see RC-59). Deployed 2026-11-05.
- **RC-63 (code-read 2026-11-02, RC-48 review round 2; production; latent):** the Redis client has no
  `socket_timeout` (`rag/utils/redis_conn.py` ~127-138), so a blackholed connection can hang any caller, including the
  API's `update_progress` poll (which, since invariant 217, retries a failed enrichment enqueue every poll).
  - **Solution:** set `socket_timeout` / `socket_connect_timeout` from configuration with a default that is longer
    than the slowest legitimate call (stream reads use their own block timeout); check the blocking `XREADGROUP` callers
    before choosing it.
- **RC-64 (code-read 2026-11-02, RC-50 review; production; latent; FIXED in the fork 2026-11-02 `11f4d083c`,
  invariant 222, NOT deployed (restart); also fixed: a blank NovitaAI/GiteeAI `base_url` fell back to the SiliconFlow
  URL and sent that key to siliconflow.cn; design `design_RC64.md`):** `SILICONFLOWEmbed.__init__`
  (`rag/llm/embedding_model.py` ~1190) appends `/embeddings` only when the substring `"/embeddings"` is absent from the
  whole URL: a host named `embeddings…` (`http://embeddings:8080/v1`) is left at `/v1` (404), and `urljoin` drops the
  last path segment before a query (`http://host/v1?x=1` → `http://host/embeddings`).
  - **Solution:** the path-only rule of invariant 218 (RC-50) without the rerank swap. Pin + mutant as for RC-50.
  - **Lab:** the same vendored code.
  - **Lab status (2026-11-05, r36):** vendored (fork `11f4d083c`) with RC-50; same golden result (only the source
    head and sha moved) and the same open question of which factory the lab rows resolve to: see revendor_r36.md §3.
    Deployed 2026-11-05.
- **RC-65 (code-read 2026-11-02, RC-59 plan review; production; FIXED in the fork 2026-11-02 `19c8654e2`, invariant
  223, NOT deployed (API restart); `reparse_blocked` before step A, its refusal names the document; design
  `design_RC65.md`):** the parse-documents route
  (`api/apps/restful_apis/chunk_api.py` ~331-341) refuses only `run == RUNNING`; unlike the parse route, the status
  route and the pipeline reruns it accepts SCHEDULE, and FAIL/CANCEL with task rows left, then deletes those rows. An
  ingestion run still settling is orphaned (ingestion rows are not cancelled there).
  - **Solution:** the same guard as `document_api.py` `_run_sync` (RUNNING/SCHEDULE, or FAIL/CANCEL with rows →
    refuse). Pin per state.
  - **Lab status (2026-11-05, r36):** observation only, no Go port (D4): Go never deletes an ingestion row under a
    live run (`clearParseResults` refuses RUNNING and STOPPING; `DeleteIfTerminal` for SCHEDULED). New pin
    `TestReparseClearOfAnActiveOrSettlingTask`, mutant rm1 killed. Commit `37ab2393d`; deployed 2026-11-05.
- **RC-66 (observed 2026-11-02 in the fork, RC-59 test-reach probe; tests only; not fixed):** four
  `test/testcases/**/*_unit.py` files fail when run alone with `--noconftest` (stub drift: their module stubs lack names
  the fork code now imports):
  - `test_http_api/test_file_management_within_dataset/test_doc_sdk_routes_unit.py` (10 of 15 fail):
    `validate_dataset_embedding_models` (knowledgebase_service stub), `reparse_blocked` (document_api_service stub),
    one `assert 102 == 0`. Not in the gate.
  - `test_http_api/test_session_management/test_session_sdk_routes_unit.py` (9 of 39 fail alone):
    `_LLMType` has no `VISION_RERANK`. It is in the gate's run at line ~1700 together with three other files.
  - `test_web_api/test_agent_app/test_agents_webhook_unit.py` (17 of 17): `AUTH_JWT` from `api.apps`.
  - `test_web_api/test_connector_app/test_connector_routes_unit.py` (7 of 7): `ConnectorAuthorizationError` from
    `connector_service`. Its basename equals `restful_api/test_connector_routes_unit.py`, so the two cannot be collected
    in one process ("import file mismatch").
  - **Solution:** add the missing names to each stub; rename one connector test file. **Trap:** once
    `test_doc_sdk_routes_unit.py` imports again, `test_parse_branches` and the two other chunk_api parse tests reach
    RC-59's step A (invariant 219), which at `chunk_api.parse` runs before the RUNNING stamp. Their
    `document_service` stub must then provide `stop_additive_runs_for_reparse` and `delete_tasks_for_reparse`, or the
    tests read and write the container's Redis, which is production. Since invariant 223 (RC-65) `chunk_api` also
    imports `reparse_blocked` from `document_api_service` at module level, so that stub must provide it (the gate's
    chunk harness got one in `19c8654e2`). `chunk_api` no longer imports `TaskService`
    (its bare delete became step B), so those tests' `module.TaskService.filter_delete` patches must move to the
    step-B helper.
- **RC-67 (code-read 2026-11-02, RC-59 code review r2; production; latent, narrow; FIXED in the fork 2026-11-02
  `8ac8b8cf0`, invariant 224, NOT deployed (API restart); design `design_RC67.md`; Codex SWF all taken; reach
  corrected: the GUI override dialog writes overrides but never with a reparse term):** one document PATCH that both
  needs a re-parse and changes an enrichment key runs `trigger_enrichment_backfill_on_config_change`
  (`api/apps/restful_apis/document_api.py` ~380) after RC-59's step A and before `reset_document_for_reparse`.
  - **Effect:** the document is still DONE, so the trigger can queue an enrichment row that step A never flagged.
    The reset then wipes the indexes under that row. The user's later parse flags it if it is still live, but a run
    that already finished may have written artifacts against chunks that are gone. Reach: no GUI path writes a
    per-doc enrichment override; `parser_config_reset_keys` or a raw API PATCH can.
  - **Solution:** skip the backfill trigger when `reparse_needed`; the following parse enriches the new content.
  - **Lab status (2026-11-05, r36):** the lab had the gap; ported in Go `forksettings` (`PlanDocumentPatch` drops
    `StepEnrichmentTrigger` whenever the plan holds a `StepReset`, which equals the fork's `reparse_needed` on all six
    cells). `TestDocumentPatchResetDropsTheEnrichmentTrigger`, settings golden (19 cases move), mutants pm1/pm2 killed.
    Commit `ed9cce805`; deployed 2026-11-05.
- **RC-68 (code-read 2026-11-02, RC-59 code review r2; production; pre-existing):** poll-window connectors (RSS and
  others) advance `poll_range_start/end` to `max_update` in `increase_docs` (`api/db/services/connector_service.py`
  ~515-521) even when the batch had per-file errors. A refused or failed refresh is then not delivered again until
  the source changes or a full reindex runs. Blob connectors (S3/R2/OCI/GCS) re-fetch by fingerprint and do retry.
  - **Solution:** do not advance the poll window past a batch with per-file errors, or record the refused ids for
    the next sync.
  - **Lab line 2026-12-01 (class B, P-SYNC; triage basis corrected):** the Go twin is `CompleteSyncTask`
    (`dao/sync_task.go:419`), identical on `origin/main` (upstream delta report `audits/upstream_delta_20261201/`).
    The triage reasoned that admission refuses fork datasets; that refusal (`forkrun/admit.go`
    `ErrAdmissionNotConfigured`) covers a fork re-parse only. A sync insert publishes, links and commits the document
    (`service/document/sync_document.go:156-190`) and queues its parse through `StartParseDocuments`, which runs the
    fork path for fork documents. B stands because the lab compose deploys no syncer (`docker/compose.go-app.yml`), so
    nothing reaches it today; P-SYNC deploys it, and the fix rides with P-SYNC. It is free of upstream exposure and can
    start before the merge; its enumeration starts from `sync_document.go:156-190` and `CompleteSyncTask`.
- **RC-69 (code-read 2026-11-02, RC-59 code review r2; production; accepted residual, RC-60 class):** on the
  connector path (no step B) and between step B and `task_service.queue_tasks` (~749) on the route paths, a run that
  takes the enrichment lease after step A is not flagged again before `queue_tasks` deletes the rows. The DONE check
  under the lock (`task_handler.py` ~741) stops it once the document is RUNNING; the remaining window is recorded
  with RC-60.
- **RC-70 (code-read 2026-11-02, RC-67 review; production; pre-existing, rare):** the document PATCH
  (`api/apps/restful_apis/document_api.py` `update_document`) writes the parser config (~377) before the reset
  (`reset_document_for_reparse`, whose first write sets `run = UNSTART`). If that first write raises, the document
  stays DONE with the new config and is never reset; a retried PATCH sees no change, so neither a reset nor (since
  invariant 224) an enrichment backfill happens. Same family as F-SET-10.
  - **Solution:** make the config write and the reset one step (write the config inside the reset's update, or
    reset first and write the config after), so a failure leaves the request repeatable.
- **RC-71 (code-read 2026-11-02, RC-67 review; production; harmless repeat):** a PATCH with the same chunk method, a
  document that has a `pipeline_id`, and a template-group or OCR-override change resets twice
  (`document_api_service.update_chunk_method` ~113, then `document_api.py` ~400). Nothing is lost; the second reset
  repeats the index cleanup. **Solution:** skip the second reset when `update_chunk_method` already reset.
- **RC-72 (code-read 2026-11-02, RC-67 review; production; stale design note):**
  `DocumentService.get_docs_needing_enrichment_resweep` (`document_service.py` ~2069) says there is "NO write path
  for a per-document enrichment override", and its scope decision (no doc-level resweep clause) rests on that. The
  GUI enrichment-override dialog (`web/src/pages/dataset/dataset/enrichment-override-dialog.tsx`) and the API write
  such overrides; the event trigger covers the change itself, but a failed trigger or a lost enrichment run is not
  re-swept. **Solution:** re-check the scope decision (a doc-level stale-version clause without starvation), then
  update the note.
- **RC-73 (code-read 2026-11-02, RC-53/54 enumeration; memory on ES; latent):** memory ES `delete`
  (`memory/utils/es_conn.py` ~502-509): any `id` key builds `Q("ids")` alone and drops `memory_id` and every other
  condition, so `{"id": [x], "memory_id"-scope}` can delete a same-id message of another memory. No caller passes `id`
  today. **Solution:** combine the ids filter with the other conditions as the doc-store ES delete does; pin.
- **RC-74 (code-read 2026-11-02, RC-53/54 review; GaussDB deployments; latent):** GaussDB `delete`
  (`rag/utils/gaussdb_conn.py` ~460-462) and memory GaussDB delete (~382-384) answer 0 on every error, database
  execution errors included (RC-54's class). Upstream pins the validation case (`test_tc_wrt_609` expects 0 for an
  unsupported column). **Solution:** operator decision: raise on execution errors (keep or drop the validation 0);
  update the upstream pin if raised.
- **RC-75 (code-read 2026-11-02, RC-53/54 plan review; OB/SereneDB/Infinity; latent):** `update` widens on an empty
  list through the same builders (`ob_conn.py` ~337-341, `serenedb_conn.py` 318-319, `infinity_conn_base.py` 340):
  `update({"doc_id": []}, …)` updates the whole dataset. OB's builder also drops `available_int: 0` and `""`, so
  `{"doc_id": X, "available_int": 0}` deletes/updates all of X. No reaching caller found. **Solution:** apply the
  `delete_matches_nothing` rule at `update`; give OB `available_int` the special case the other builders have.
- **RC-76 (code-read 2026-11-02, RC-53/54 enumeration; ES deployments; pre-existing ordering):**
  `TaskService` queueing (`task_service.py` ~749-757) deletes the task rows before the stale-chunk delete; since
  RC-54 a failing ES delete raises there and leaves the document with no task rows. **Solution:** delete the chunks
  first, or restore the rows on failure; pin.
- **RC-77 (code-read 2026-11-02, RC-53/54 enumeration; all stores):** `knowlege_compile/dataset_nav.py` ~377-378
  swallows a failed nav-row delete with a bare `except Exception: pass`. **Solution:** log it and report the row as
  not removed.
- **RC-78 (code-read 2026-11-02, RC-53/54 review; memory; unverified):** when the FIFO delete in
  `memory_message_service.py` ~239 raises, the progress -1 update (~481) is skipped; whether the outer executor marks
  the task failed is not traced. **Solution:** trace, then pin the failure state.
- **RC-79 (code-read 2026-11-02, RC-54 round-2 review; ES/OpenSearch; pre-existing):** a transport timeout that lands
  after the server already deleted rows is retried, and the retry's `deleted` omits them (under-count, e.g.
  `chunk_api` decrements too little and reports a mismatch). **Solution:** after a timeout, re-count instead of
  trusting the retry's figure, or answer the failure.
- **RC-80 (code-read 2026-11-03, RC-11 enumeration; all stores; pre-existing):** GraphRAG `rag/graphrag/general/index.py:1070`
  reads a document's chunks with `chunk_list` WITHOUT `available_only`, so parent rows (children-delimiter datasets) are
  extracted as source text beside their children: duplicate entity/relation evidence. **Solution:** pass
  `available_only=True` like the RAPTOR loaders, or exclude `mom_kwd` (fork invariant 227).
- **RC-81 (code-read 2026-11-03, RC-11 plan reviews; OpenSearch / GaussDB / OceanBase / SereneDB; pre-existing):** the
  document toggle's `must_not: {exists: [compile_kwd, toc_kwd, mom_kwd]}` (F-T-1) only holds on Qdrant/ES/Infinity:
  the OpenSearch bulk update parser raises on the nested dict (`opensearch_conn.py:601`); GaussDB's concrete
  `_build_where_clause` passes the list to column validation (`gaussdb_conn.py:1094`), `update` returns False; OB
  (`ob_conn.py:334-351`) and SereneDB (`serenedb_conn.py:319-325`) drop exclusions on fields that are not columns, so a
  toggle flips TOC, compiled and parent rows. **Solution:** list support in GaussDB/OpenSearch; JSON `extra` predicates
  in OB/SereneDB.
- **RC-82 (code-read 2026-11-03, RC-11 plan review r3; Infinity; pre-existing class):** a chunk table whose `create_idx`
  was interrupted before `q_vec_idx` is skipped by `_migrate_db` (`infinity_conn_base.py:237`); a later `create_idx`
  (`ConflictType.Ignore`) adds the index but no columns, so it never gets a mapped column added later and an insert
  carrying one fails. **Solution:** migrate columns in `create_idx` too, or key the migration on the table prefix.
- **RC-83 (code-read 2026-11-03, RC-11 plan review r2; Go chunk routes; lab):** `internal/service/chunk/chunk.go` `List`
  (899) excludes only `compile_kwd` (Python also excludes `artifact_group_kind` and, since inv-227, `mom_kwd`), so the
  Go list offers GROUP points and parent rows as `SwitchChunks` targets. Not served by fork production (only
  `api/ragflow_server.py` runs). **Solution:** the lab's Go list takes Python's exclusion list.
- **RC-84 (code-read 2026-11-03, D15 silent-blend item 4; connectors; authorization; pre-existing):**
  `Connector2KbService.link_connectors` (`api/db/services/connector_service.py:615-630`) saves every `connector_id`
  from a dataset update without an ownership or `accessible` check (its `tenant_id` argument is unused). Its one
  caller (`api/apps/services/dataset_api_service.py:859`) passes the raw request list, `validation_utils.py:1077`
  only types it, `dataset_api.py` never reads it, and `SyncLogsService.schedule` checks nothing. The sync task
  takes the connector's own tenant and credentials (`connector_service.py:392`, `rag/svr/sync_data_source.py:633`,
  `:1719`) and writes into the caller's dataset. A user who can update a dataset and knows another tenant's
  connector UUID can therefore sync that tenant's source into their own dataset. This is a code read only: it was
  not reproduced, and it needs a known connector UUID. **Lab fix:** none needed, because the Go writer
  `LinkDatasetConnectorsTx` (`internal/dao/connector.go:144`) already requires `connector.tenant_id = kb.tenant_id`.
  **Solution:** refuse each connector the caller cannot access (`ConnectorService.accessible`, or tenant equality as
  in Go) before `save`.
- **RC-85 (code-read 2026-11-03, D15 silent-blend item 8; chat settings; cosmetic; pre-existing):**
  `prompt_config.toc_enhance` is honoured by `api/db/services/dialog_service.py:1659`, but no UI can set it. It is
  declared in `web/src/interfaces/database/chat.ts:27` and hard-coded to `false` in
  `web/src/pages/next-chats/hooks/use-create-chat.ts:39`, and no `.tsx` references it. Only the API sets it. The lab
  is the same (`internal/service/chat_fork.go:380` honours it, and rc3 removed even the declaration). **Solution:**
  expose it in the chat settings, or drop the flag.
- **RC-86 (code-read 2026-11-03, RC-12 (b) enumeration; ES/Infinity/other stores; pre-existing):**
  `_replace_community_reports` (`rag/graphrag/general/index.py:1971-1975`) raises `GraphRAGExtractionError` on
  every store except Qdrant ("requires the Qdrant scroll/filter contract"). GraphRAG community extraction therefore
  cannot finish on ES/Infinity deployments. Production (Qdrant) is not affected. **Solution:** replace the reports
  through `rag/utils/doc_store_replace.replace_rows` (adapter-neutral, invariant 228) instead of the Qdrant-only
  `must_not` delete.
- **RC-87 (code-read 2026-11-03, RC-12 (b) enumeration; wiki; pre-existing):** `wiki_reduce_from_extracts`
  (`rag/advanced_rag/knowlege_compile/wiki.py`) has no production caller; it is only imported in `__init__.py`. The
  reader `_wiki_load_reduce_result` is live through `wiki_plan_from_reduction` (`runner.py:734`), so the synthesis
  phase reads a REDUCE result nothing writes. **Solution:** decide whether synthesis must run REDUCE first (wire it)
  or read MAP extracts directly (drop the reader); needs a trace of the synthesis template path.
- **RC-88 (code-read 2026-11-03, RC-12 (b) enumeration; dataset navigation; pre-existing):** `dataset_nav` rows
  (kg `entity`, `rag/advanced_rag/knowlege_compile/dataset_nav.py:459-515`) get a vector only when the embedding is
  non-empty. `_store_upsert` (`:358`) ignores the error list, so on Qdrant a row without an embedding is refused
  silently. Not closed-set material, because it is content. **Solution:** check the answer and fail or skip the row
  loudly; embed every row.
- **RC-89 (code review r2 of invariant 228, 2026-11-03; OpenSearch; regression recorded by operator decision):**
  OpenSearch `search` pages with plain `from/size` and has no `search_after` fallback (`rag/utils/opensearch_conn.py`
  ~452). `rag/utils/doc_store_replace.list_row_ids` (invariant 228) and the invariant-213 skill sweep
  (`_list_skill_row_ids`) therefore fail past the 10,000-result window. Replacing a wiki graph bucket of 10k+ rows
  raises, logs and keeps the old graph (no loss); before invariant 228, delete-then-insert worked there. Qdrant, ES
  and Infinity are not affected. **Solution:** port ES's `_search_with_search_after` to the OpenSearch adapter.
- **RC-90 (code-read 2026-11-03, RC-12 (b) enumeration; Qdrant; pre-existing; cosmetic):** Qdrant `get_fields`
  stringifies scalar values other than `available_int` (`rag/utils/qdrant_conn.py` ~1966-1969). So `delete_skill`'s
  parent rewrite stores `depth_int` back as a string. **Solution:** keep numeric types for `_int`/`_flt` fields in
  `get_fields`, after checking its other callers.
- **RC-91 (code-read 2026-11-03, RC-12 (c) enumeration, confirmed statically by Codex; ES; pre-existing):**
  `ESConnection.get_fields` (`rag/utils/es_conn.py` ~664-700) reads `_source` only and never injects the hit `_score`.
  `KGSearch._ent_info_from_` / `_relation_info_from_` then treat every ES KNN hit as `_score` 0 and drop it at the
  0.3 threshold (`rag/graphrag/search.py` ~85), GraphRAG rows included. GraphRAG KG retrieval on ES may return
  nothing. Production (Qdrant) is not affected. Not reproduced at runtime. **Solution:** inject `_score` in
  `get_fields` as `_get_source` does (`common/doc_store/es_conn_base.py` ~312-318); confirm with a runtime probe.
- **RC-92 (code-read 2026-11-03, RC-12 (c) enumeration; RAPTOR/GraphRAG input; pre-existing; operator: decide
  separately):** `Dealer.chunk_list` deliberately keeps `compile_kwd` rows, so doc-scope structure entity/relation
  rows (JSON payload text, vectored) are RAPTOR leaves (`raptor_service.py` ~334/366, `available_only`) and GraphRAG
  extraction input (`index.py` ~1070). **Solution:** decide whether these builds should exclude structure rows;
  that needs a rebuild to take effect.
- **RC-93 (Codex enumeration review r1, 2026-11-03; lab Go; pre-existing):** the Go structure writers stamp
  `entity_type_kwd` (`internal/ingestion/knowledge_compile/writer.go`, `component.go` ~682). The Go chat KG pipeline
  (`internal/service/graph/pipeline.go` ~202, ~264) filters only by KG kind, so it takes structure rows as KG
  evidence. Fork production runs no Go server. **Solution:** the same `compile_kwd` exclusion on the Go KG legs (lab
  parity with invariant 229).
- **RC-94 (RC-12 (c) design, 2026-11-03; Infinity/OceanBase; recorded limitation):** Infinity drops the
  `Dealer.retrieval` equality exclusion (its adapter logs every drop); the KG-leg and wipe exclusions work there.
  OceanBase/SeekDB cannot express any of them: `compile_kwd` is not a column, and `must_not` equality is ignored.
  The GraphRAG wipe there still deletes structure rows; invariant 229 warns once per process. **Solution:** adapter
  work (a `compile_kwd` column on OceanBase; NULL-safe equality negation on Infinity), if those engines matter.
- **RC-95 (RC-12 (c) harness check, 2026-11-04; tests; pre-existing):** these test files fail when run alone, with
  identical results on a HEAD copy:
  `test/testcases/test_web_api/test_agent_app/test_agents_webhook_unit.py` (17),
  `test_connector_app/test_connector_routes_unit.py` (7), `test_user_app/test_user_app_unit.py` (3),
  `restful_api/test_user_tenant_routes_unit.py` (2),
  `test_http_api/test_file_management_within_dataset/test_doc_sdk_routes_unit.py` (10), all with `--noconftest`;
  `test/unit_test/rag/prompts/test_vision_figure_prompt.py` (4), `test_generator_message_fit_in.py` (5);
  `test/unit_test/rag/app/test_gaussdb_table_chunk_column_roles.py` (3 errors). Not in the rebase gate.
  **Solution:** triage per file (stub drift is the usual cause).
- **RC-96 (code-read + read-only process/MySQL check 2026-11-03; fork; latent):** `queue_raptor_o_graphrag_tasks`
  queues to `te.<prio>.<task type>` (`document_service.py` ~2271), and executors consume only their own `-t` type.
  Production runs `common`, `graphrag` and `visual_graph` executors only. A structure merge task (`structure_graph`,
  `structure`, ...) queued by `run_index` therefore has no consumer. It stays at progress 0, and `run_index` then
  refuses as "already running". None has ever been queued in production. UNVERIFIED for `raptor`, `mindmap`,
  `wiki` and `skill`. **Solution:** route those types to the `common` stream (keep task type, fake-doc sentinel and a
  real doc anchor), or run typed executors; part of RC-12 (d) for the structure types.
  - **Structure part fixed in the fork (2026-11-04, RC-12 (d-core), invariant 230, fork `22bb64331`), not
    deployed:** the six structure types queue on `te.<prio>.common`, and their message carries `kb_id`/`tenant_id`.
    `raptor`/`mindmap`/`wiki`/`skill` are still open.
- **RC-97 (RC-12 (d) enumeration, code-read 2026-11-04; fork; pre-existing; extent UNVERIFIED):** dataset delete
  leaves the dataset's rows in the shared tenant text index. `_delete_datasets_sync`
  (`api/apps/services/dataset_api_service.py` ~524-570) removes documents one by one, then calls
  `docStoreConn.delete_idx(idxnm, kb_id)`, which returns at once for a non-empty dataset id on ES
  (`common/doc_store/es_conn_base.py:205-208`) and Qdrant (`rag/utils/qdrant_conn.py:1250-1252`). Nothing deletes by
  `kb_id`, so rows without a real document's `doc_id` survive: the `doc_deleted` markers (one per deleted document),
  `kg_build_meta`, `dataset_graph` meta rows and dataset-scope structure rows without provenance. KB-level tasks on
  the fake doc id are not cancelled. Not checked: which other KB-scoped rows (GraphRAG, wiki, nav, RAPTOR) survive the
  per-document deletes, and the row count in production (read-only probe). Record: fork
  `enum_RC12d.md` §4b D8. **Solution:** a by-`kb_id` delete of the text index after the document loop, plus
  cancelling the KB-level task ids; check every engine adapter.
- **RC-98 (RC-12 (d) enumeration review, code-read 2026-11-04; fork; pre-existing):** two document deletes that share a
  derived row lose an update. `detach_document_qdrant_ownership` (`api/db/services/document_service.py` ~985-1013)
  reads the owner list, then writes `remaining` with no compare-and-set or lock, so the second writer re-adds the
  first document as an owner. Its verification search (~1015-1029) checks only its own document. Record: fork
  `enum_RC12d.md` §6 C10. **Solution:** serialize detach per (kb, row), or have the update remove a single owner
  instead of writing the list back; the RC-12 (d) lock may cover it for structure rows.
- **RC-99 (RC-12 (d) plan review r3, code-read 2026-11-04; fork; pre-existing; recovery path UNVERIFIED):** the
  RESTful parse route stamps the document `run=RUNNING, progress=0` (`api/apps/restful_apis/chunk_api.py` ~354-365)
  before two steps that can return an error: `_release_doc_counters` (~366) and
  `_delete_document_indexes_for_reparse` (~368-372, "Vision document cleanup failure"). Both exits leave the document
  RUNNING with no queued task and its old task rows intact (`delete_tasks_for_reparse` at ~373 never runs), so
  `reparse_blocked` (`api/apps/services/document_api_service.py` ~130-138) refuses every later re-parse. Whether
  stop-parsing clears this state is not checked. Record: fork `design_RC12d.md` §10 #4. **Solution:** on either
  error exit, roll the stamp back to the pre-call run/progress (or to FAIL with the error message) so that a retry
  is accepted; pin both exits.
- **RC-100 (RC-12 (d-core) plan review r3, code-read 2026-11-04; fork; pre-existing; latent):** after a compilation
  template changes kind, the dataset structure API (`get_dataset_structure`, `api/apps/services/dataset_api_service.py`)
  selects buckets by the rows' stamped kind (~2625-2631), but labels normal-mode metadata with the template's current
  kind (~2580-2586, ~2775). Rows still stamped with the old kind can be shown under the new kind's label when the old
  kind is requested. Record: fork `design_RC12d_core.md` §10. **Solution:** label buckets with the stamped row kind
  everywhere; RC-12 (d-core)'s whole-pair rebuild removes the old-kind dataset rows once the new kind's build runs.
- **RC-101 (P2b design review r3, 2026-11-04; lab; pre-existing):** a missing stored object fails the lab's vision
  range, where the fork skips the image. Lab `Storage.get`/`Gateway.get_object` (`vision_sidecar/canonical_index.py`)
  raise `SideEffectDenied` (a `BaseException`) on the Go gateway's 403/500 (`visiongateway.go` `serveObjectGet`), which
  passes `id2image`'s `except Exception`. **Solution:** map a missing object (404-class answer) to `None` inside the
  lab storage adapter, so it is counted as a region skip like the fork; keep `SideEffectDenied` for a key outside the
  set.
- **RC-102 (P2b design review r3, 2026-11-04; fork and lab; pre-existing):** the purge after a failed vision step is
  best-effort (fork `rag/svr/task_executor.py` ~486-540, `document_service.py` ~1490-1538; Go sweep
  `fork_document.go` ~317-382, `purge.go` ~102-137 keeps its ledger until the delete succeeds). A purge that fails
  after retries leaves partial points. **Solution:** record the leftover in a retry ledger on the fork side as Go does.
- **RC-103 (P2b design review r3 R3-5, 2026-11-04; lab; pre-existing):** `id2image` logs one traceback per decode
  failure. In lab index mode fork logging goes to stderr, which is capped at 64 KiB (`forkrun/sidecar.go:50`), and an
  overflow fails the range with `ErrLimit` even on success (`visioncanonical/caller.go:82-87`). Many undecodable images
  can therefore fail an otherwise good parse. **Solution:** log decode failures without the traceback (one line with
  the id), or route sidecar logging to a bounded handler.
  - **Lab D 2026-12-01 (was class A in the triage pass; RC-103 design review sol r1 F1, checked by the lead):** no lab
    reach. `canonical.py` `main` (`:497-504`) saves fd 2 as `error_fd` and points fd 1 and fd 2 at `/dev/null` before any
    fork import, so fork logging, C-library writes and grandchildren never reach the pipe Go reads; only the
    `canonical: <code>` line is written to `error_fd` (`:534`). Both Go command sites run this entry point
    (`service/fork_document.go:108`, `forkeval/abstain/wire.go:124`). The sink predates the entry (`926246d92`,
    2026-10-02); the reviewer found 0 `resource limit exceeded` lines in the lab ingestor log over 720 h. No code change.
    Design and review: `audits/rc103_stderr_20261201/`. Re-open if a mode stops redirecting fd 2.
- **RC-104 (P2b design review r3 R3-7, 2026-11-04; lab; pre-existing):** Go runs never write
  `document.progress_msg` (`go_migration_execution.md`, D15 entry). The fork's parse messages, including the P2b skip
  report, land only in the ingestion task log and the ingestor log, so a user sees none of them. **Solution:** write
  the Step texts of a fork run to `progress_msg` as the fork does.
- **RC-105 (P2b diff review r2, 2026-11-04; fork; pre-existing):** a cancel during the vision step is reported as
  "Vision indexing failed: Task has been canceled." with the `runtime_failure` code: `TaskCanceledException` is an
  `Exception` subclass and reaches the generic handler of `run_vision_sidecar`. **Solution:** catch the cancel before
  the generic handler and report it as a cancel.
- **RC-106 (P2b live parse, 2026-11-04; fork; measured in the lab; UI reach UNVERIFIED):** a delimiter field holding
  the two characters `\n` (not a newline) makes `naive_merge` split on `\` and on `n`, and the delimiter text is
  dropped, so every letter `n` disappears from the chunks ("You do ot have to use all of these poi ts"). Code:
  `rag/nlp/delim.py` `parse_delimiter_field` (identical in ragflow_p1), `rag/nlp/__init__.py` `naive_merge` ~2092.
  Evidence: `artifact_enrichment/p2b_live/results.md` run 1 (962 chunks, text corrupted). Whether the production UI or
  API can store a literal `\n` is not checked. **Solution:** decode `\n`/`\t` escapes in an unwrapped field, or refuse
  a field whose single-letter delimiters are alphanumeric.
- **RC-107 (fork RC-31 enumeration §1.5, 2026-11-04; fork, and the lab wherever it vendors section grouping;
  pre-existing; measured read-only in production):** many outline segments never form a section group.
  - **Measured:** the production `section_members` over each node of the two Yang books in TCM Test.
    - `eb0351a4`: 562 of 649 segments resolved (87 %), 85 `unanchored`. 23 of them close at a bare
      chapter-number bookmark ("17"), and every such bookmark has no heading unit.
    - `f8e3a40e`: 1,781 of 2,153 resolved (83 %), 371 `unanchored`.
    - Missing endpoint, `eb0351a4`: start only 32, closing only 32, both 21. `f8e3a40e`: 169 / 169 / 33.
  - **Effect:** a selected chunk in such a segment stays single (invariant 162 never guesses), so its section's
    evidence is not kept together.
  - **Not yet known:** why those bookmarks find no heading unit. **Next:** an enumeration of the unanchored
    bookmarks by cause, before any design.
- **RC-108 (fork RC-31 enumeration §1.6, 2026-11-04; fork; pre-existing; code reading, not run):** the continuation
  pull-in (`api/db/services/vision_pipeline.py` `extend_with_continuation_chunks` ~4342) can append the wrong
  chunk.
  - For a chunk whose text ends without a terminal, it fetches **at most 4** rows of **page + 1** with an empty
    `OrderByExpr`. It appends the one with the smallest `top_int` among those four.
  - This breaks in three ways:
    - a continuation on the same page is never found (Yang p.194: `7959bde0` continues in `0dd43b74`);
    - the chosen row is not established as the page's topmost;
    - the limit of 4 is a hard cap.
  - Downstream, the appended row consumes prompt and image budget and can form its own section group.
  - **Solution direction:** take the successor from flow order (the next chunk ordinal or unit), not from page
    + 1, with no row cap. Or retire the pull-in where section grouping already covers the chunk.
- **RC-109 (fork RC-31 evidence-unit RFC §12, D3, 2026-11-05; fork, and the lab wherever it vendors the answer
  path; pre-existing; code reading, not run):** on the condensed fallback (R3) and the extraction route, the
  faithfulness check reads the wrong evidence.
  - `verify_answer_faithfulness` reads `evidence_for_prompt`, else `knowledges` (`dialog_service.py:3619`).
    `evidence_for_prompt` is empty (2249) until the grounded synthesis branch fills it (3215).
  - So on R3 and extraction the check judges the answer against the earlier `knowledges` text, not the evidence
    those routes sent to the answer model. A verdict (and a revision, A3) can follow from evidence the model never saw.
  - Operator (2026-11-05): register only; not fixed by the evidence-unit RFC.
  - **Solution direction:** each route records the evidence it delivered and the check reads that.
- **RC-110 (fork RC-31 evidence-unit RFC §6.4/§12, 2026-11-05; fork rebase prompt; pre-existing doc/code
  disagreement):** invariant 20 (`vision_rag_rebase_prompt.md:1165`) says batched grounding stops at a
  token-aware bound. The code schedules every image batch and text-only call and keeps every successful part; Stage-2
  windows absorb the overflow (`dialog_service.py:2760-2790`). No such stop exists.
  - **Solution direction:** correct invariant 20's text to the code's behaviour (planned in the invariant 231
    implementation commit), or restore the stop by decision.
- **RC-111 (fork RC-31 evidence-unit RFC r3 review M11, 2026-11-05; fork, and the lab wherever it vendors
  follow-up planning; pre-existing; code reading, not run):** the follow-up planner prompt receives the prior turn's
  whole evidence ledger, record text included, with no budget.
  - `_planner_prior_turn_summary` copies `evidence_ledger` whole (`follow_up.py:725-727`). Each record's `to_dict`
    carries its full `text` (`follow_up.py:257`). The planner template serialises the whole object
    (`rag/prompts/generator.py:1135`, `json.dumps(prior_turn_state, ...)`).
  - That path bypasses `_compact_conversation_context`, so a long prior selection can inflate the planner prompt.
    Whether the ledger text is bounded where the ledger is written is **UNVERIFIED**.
  - **Solution direction:** a budgeted prompt view of the ledger (identity metadata plus a text projection), kept
    apart from the canonical ledger. The evidence-unit RFC §4.6 needs the same view.
- **RC-112 (lab P5 2026-11-05; fork and lab; pre-existing; code reading plus lab data):** a re-parse leaves the
  document's derived rows (visual graph, and every row that names the document only through `source_id`,
  `source_doc_ids` or `doc_ids_kwd`) in the main index, pointing at chunks that no longer exist.
  - Fork: the re-parse purge deletes `{"doc_id": doc_id}` only (`api/apps/restful_apis/document_api.py:88-95`).
    Only document delete and the failed-parse purge call `detach_document_qdrant_ownership`
    (`document_service.py:951`, through `_purge_document_chunks` `:1587`, callers `:759` and `:1770`).
  - Lab: `PurgeDocument` deletes text rows by `doc_id` only (`internal/ingestion/forkrun/purge.go:108`). All 314,126
    visual-graph rows of the lab TCM copy have `visual_graph_kwd` set and no `doc_id` (count 2026-11-05).
  - **Rule (operator 2026-11-05, D27):** derived rows belong to the document lifecycle, the same as stored vectors:
    every purge of a document (re-parse, delete, failed parse) removes the document from them (delete solely owned
    rows, drop the owner from shared ones). A rebuild then writes fresh rows.
  - **Solution direction:** call the ownership detach from the re-parse purge as well. Pin: after a re-parse no row
    in the main index names the document through any owner field except rows written by the new parse. Lab: the
    same in `PurgeDocument`, in the D25 visual-graph slice.
  - **Reach (prod session, fork code read 2026-11-05; corrected by lab review r2 N3):** two helpers of the same
    name. `document_api.py:88-103` (text delete by `doc_id`, `delete_vision_points_by_doc_id`,
    `delete_document_metadata`; callers `:1671`, `:1797`, `:1939`) and `chunk_api.py:263-272` (text and vision only,
    no metadata delete; callers `:369`, `:426`). All 5 callers are in scope. The detach's
    only caller is `_purge_document_chunks` (`document_service.py:1597`). Pin base: `test_document_service_purge.py:178`
    (covers the detach's provenance fields), extended to the re-parse path.
  - **Production status:** open (confirmed in fork code by the prod session; fix waits for the operator).
- **RC-113 (lab VG enumeration review r1 F4, 2026-11-05; fork; pre-existing; code reading, not run):** the
  visual-graph auto-build loses its trigger in two cases, and nothing replays it, so the graph stays stale.
  - `_maybe_queue_visual_graph` (`api/db/services/document_service.py` ~1841-1880) returns without recording
    anything when a build is in flight (`visual_graph_task_id` with progress not in (-1, 1)). Documents that settle
    during a long build (TCM: 16.5 h) are never built in. The re-sweep in `update_progress` covers enrichment only.
  - The call (`:1826`) runs only for a successful finisher (`finished and not bad and not cancelled`). A batch whose
    last document fails queues no build, even when its other documents succeeded.
  - **Solution direction:** a durable "graph due" flag per dataset (set on every settle that changes the dataset's
    documents, including a purge under D27). The flag is cleared only by a build that started after it was set; it
    is re-checked when a build ends. Pin: a document settling during an in-flight build leads to a second build.
  - **Production status:** open (confirmed in fork code by the prod session 2026-11-05: guards at `:1826`, `:1867`, `:1872`).
- **RC-114 (lab VG enumeration review r2 N1, 2026-11-05; fork; pre-existing; code reading, not run):** a visual-graph
  build can write back rows for a document that was purged during the build.
  - `rag/visual_graph.py` ~2195-2205 computes and embeds the rows outside the `_kb_build_lock` lease, by design
  (hours). Only the delete and insert window holds the lease. No purge path takes `visual_graph_build:{kb}`.
  - Sequence: a build reads document A, A is purged and its ownership detached (delete or failed parse), then the
    build deletes the graph and inserts rows that name A again. A later build repairs a deleted document's rows (under
    RC-113's due flag). After a dataset delete nothing rebuilds, so the rows stay as orphans. After a re-parse, rows
    point at dead chunk ids until the next build.
  - **Solution direction:** a publication fence. Before the write window, the build checks that no document of its
    snapshot was purged since the snapshot (a per-dataset purge epoch read at snapshot time and compared under the
    lease). Otherwise it drops the snapshot and stays due. Pin: purge during compute, then no row names the purged
    document.
  - **Production status:** open (confirmed in fork code by the prod session 2026-11-05: `_build_rows` at `:2201`
    before the lease at `:2208`; `_kb_build_lock` is used only at `:2208` and `:2617`).
- **RC-115 (fork RC-31 evidence-unit RFC r6, 2026-11-05; fork, and the lab wherever it vendors multimodal grounding;
  pre-existing; code reading, not run):** a prompt chunk whose only image fails to load drops out of the image batches
  without moving to the text-only calls.
  - The loader skips a spec whose image is `None` (NoSuchKey) with a warning (`vision_pipeline.py:5596-5610`), so
    the chunk has no image in any batch. `text_only_indices` is computed by the predicate before loading
    (`dialog_service.py:2322`), so the chunk is not in it either.
  - Whether the main locator text still carries that chunk's text into some grounder call is **UNVERIFIED**. If it
    does not, the chunk reaches the grounder nowhere and Stage 2 sees it only through fallback.
  - Known trigger: missing page images (e.g. p. 192 of the Dang Gui probe; page frames absent until the invariant
    208 backfill).
  - **Solution direction:** the evidence-unit RFC (invariant 231) admits text independently of image loading and
    pins it ("F1 / R6 load failure"). Until that ships, re-plan a failed-load chunk into a text-only call.
  - **Production status:** open.
- **RC-116 (lab VG design review r1 F1, 2026-11-05; fork; pre-existing; code reading, not run):** two concurrent
  purges of documents that share a derived row can put a removed owner back.
  - `detach_document_qdrant_ownership` (`api/db/services/document_service.py:951-1020`) reads each row's owners, then
    writes back the remainder (`:989-1004`). Nothing serialises purges of different documents in one dataset.
  - Sequence: the row has `source_id = [A, B]`. Purges of A and B both read it. A writes `[B]`, then B writes `[A]`.
    Both verification queries pass (each checks only its own document), and the row names the purged document A again.
  - With the visual graph on, a later build replaces the `vg1` rows. Other owner-field families (wiki, structure,
    GraphRAG) are never repaired.
  - **Solution direction:** serialise the detach per dataset (a per-KB lock across the read and the write), or
    remove the owner with a compare-and-set. Pin: two concurrent purges of one shared row, per owner field. The lab
    design takes the per-KB lock (`p5/vg_followup_design.md` V5/V6).
  - **Production status:** open (not yet confirmed by the prod session).
- **RC-117 (lab VG design review r1 M7, 2026-11-05; fork; pre-existing; code reading, not run):** a visual-graph build
  that fails after its first write leaves a partial graph.
  - `run_visual_graph_for_kb` (`rag/visual_graph.py` ~2214-2259) deletes every `vg1` row, then inserts in batches of
    64 and verifies the count. Its comment promises "never a mixed graph", which holds only for a crash between the
    delete and the first insert. A failed batch, a failed count check or a lost lease part-way leaves the inserted
    batches in place.
  - Query-time expansion (`_expand_visual_neighbors`) then reads a partial neighbour set until the next build.
  - **Solution direction:** on any failure after the delete, delete the dataset's `vg1` rows and verify 0, except on
    a lost lease (another holder may be writing). The lab design does this (`p5/vg_followup_design.md` §1).
  - **Production status:** open (not yet confirmed by the prod session).
- **RC-118 (lab VG design N2, 2026-11-06; fork; pre-existing; code reading, not run):** a document purge reports
  success when its nav-tree removal was skipped, which can leave empty nav parent clusters.
  - `detach_document_qdrant_ownership` (`api/db/services/document_service.py:951-961`) calls
    `remove_dataset_nav_doc_sync` first and ignores its outcome.
  - `remove_dataset_nav_doc` (`rag/advanced_rag/knowlege_compile/dataset_nav.py:1106-1140`) returns silently when the
    nav lock cannot be acquired, and only logs a failed removal, so the parent-cluster cascade never runs.
  - The field loop then deletes the solely owned `doc_ids_kwd` rows, and both document delete and the failed-parse
    purge succeed. The empty-cluster cleanup was not traced end to end.
  - **Solution direction:** let the nav removal's failure fail the purge, so the purge is retried. Pin: a nav lock
    that cannot be acquired fails the purge, and the retry removes the empty parent. Related, not a duplicate: RC-40.
  - Lab: no nav writer and 0 nav rows; the cascade is not ported (VG design V7, a recorded gap).
  - **Production status:** open (not yet confirmed by the prod session).
- **RC-119 (lab VG flag-on test, 2026-11-06; fork; pre-existing; observed in the lab):** reading a dataset's settings and
  writing them back unchanged switches parent-child chunking on when the stored config is inconsistent.
  - Lab TCM (imported from production) stores `parent_child: {use_parent_child: true, children_delimiter: "\n"}` but
    the flattened `enable_children: false` and `children_delimiter: ""`. `naive.chunk` reads `children_delimiter`
    alone, so TCM is chunked without children.
  - `update_dataset` (`api/apps/services/dataset_api_service.py:732-740`) flattens `parent_child` into the top-level
    keys whenever the request carries `parent_child` or `enable_children`. A PUT built from the dataset GET carries
    both, so a change to an unrelated key (here `visual_graph_enabled`) also stored `enable_children: true` and
    `children_delimiter: "\n"`. Every later parse then chunks with children. The lab port
    (`forksettings.DatasetParserConfigBlock`, `internal/forksettings/dataset.go:251-279`) has the same behaviour.
  - **Root cause of the inconsistent shape:** the off branch writes `parent_child: {}`, and `deep_merge`
    (`api/utils/api_utils.py:704`) merges object keys recursively, so `{}` over a stored `{use_parent_child: true, …}` is
    a no-op. Every child-chunking switch-off keeps `use_parent_child: true`. The lab `mergeInto`
    (`internal/forksettings/parser_config.go:170-180`) is the same. The create path flattens the same way
    (`p5/probe_r2/probe.md`).
  - **Trigger:** API/SDK round trips only. The web settings form (zod object schema) strips `parent_child` from the
    GET, so page saves do not carry it.
  - **Fix (narrow, operator 2026-11-06):** design v3 `rc119_parent_child_design.md` on branch `fix/rc119-parent-child`
    (`/home/jo/rf/ragflow_go-rc119`; sol reviews: design v3 r1 OK WITH FIXES, diff r1 SHIP WITH FIXES, both folded).
    (1) Echo guard: when every chunking key the request carries equals the stored value, the three keys are left
    untouched. (2) The off branch writes `{use_parent_child: false, children_delimiter: D}` instead of `{}`
    (D = request, then stored non-empty, then "\n"). Create and backfill are unchanged (recorded gap). Lab commits
    `78da919bc` (vendored block), `d09f7b2f4` (golden), `52afb6ff0` + `677cd6579` (Go port, pins; mutation-checked).
    Merged and deployed in the lab on 2026-11-07 (merge tip `ace809416`).
  - **Lab data repair done 2026-11-07:** the §4 SQL on `fork_dataset_profile`.
    - Inventory: 1 row, TCM (`{true,"\n"}`, `cd ""`, `ec` false). UPDATEs changed 0 (ON) + 1 (OFF), and 0 rows
      remain afterwards.
    - TCM now has `parent_child {false,"\n"}`, `cd ""`, `ec` false. A `jq -S` diff shows only `use_parent_child`
      changed.
    - TCM document snapshots: 0 of 55 with `cd "\n"`.
    - Backup: `ragflow_go_20261107_pre_r72.sql.gz`.
  - **Prod fix steps:** the design's §5 (the same two changes in `dataset_api_service.py:732-740`, inside the
    unchanged trigger), then the §4 data repair (guarded inventory SELECT, two UPDATEs, count check) on `knowledgebase`
    with the operator's OK, then one settings save + parse smoke on a repaired KB.
  - Lab: TCM's two keys were restored to their pre-test values by SQL (`p5/vg_flag_on/units5_7_tcm.md`).
  - **Production status:** open; data confirmed by the prod session (one read-only SELECT, 25 KBs, 2026-11-06):
    - `415b04a62bad11f1b4cf95d41b044d0b` TCM and `92a55eb44eb711f18addb1893da93722` test(1): the same shape as lab
      TCM (`use_parent_child` true, `enable_children` false, `children_delimiter` ""). An API round trip carrying
      `parent_child` turns child chunking on for their next parses. These two are the complete list for the predicate
      `use_parent_child = true AND children_delimiter = ""`.
    - `bacba444f77911f0aafaad5783f6bd40` Astro_Auto, reverse shape: `parent_child` absent, `enable_children` true,
      `children_delimiter` "\n". It chunks with children now; a round trip carrying `parent_child` turns that off
      (traced in the design's state table).
    - Every other KB is consistent. A prod data repair or code fix needs the operator's OK.
- **RC-120 (lab fence-refusal pins, 2026-11-06; fork; pre-existing; observed in the lab, prod by code reading):** a
  document PATCH whose reset fails after the new parser config is stored can never be completed by a retry.
  - The fork's PATCH (`api/apps/restful_apis/document_api.py:378-404`) first stores the merged parser config
    (`update_parser_config`, `:378`), then resets the document (`reset_document_for_reparse`, `:402`). The reset can fail
    after that write: `document_api_service.py` returns an error when the metadata cleanup fails (`:199-200`), and the
    vision-point delete raises (`raise_on_error=True`). The lab adds a third cause, the VG purge fence.
  - The trigger for a config-driven reset is computed against the stored row (`document_ocr_override_changed`, `:338`;
    template group `:343`). On a retry the stored row already holds the new config, so no reset is planned and the
    PATCH succeeds and nothing marks the document for re-parse.
  - **End state (prod session, read-only at `dc0f8ec53`):** the fallible steps come after the destructive ones.
    `reset_document_for_reparse` has already set `run=UNSTART`, progress 0 (`document_api_service.py:172`), released the
    counters (`:181`) and deleted the text chunks (`:186`) before the vision delete raises (`:191`) or the metadata
    cleanup returns its error (`:199-200`). The stuck document is UNSTART with no text chunks and released counters,
    with stale vision points (if `:191` raised) and/or stale metadata (`:199`), and with chunk images not deleted
    (`:204` never reached). Prod line numbers at that HEAD: config write `document_api.py:377`, reset calls `:400`/`:403`,
    triggers `:338`/`:343` against `old_parser_config` (`:318`). Correction (lab RC-120 design, verified on both sides): in prod a method switch does NOT converge either,
    because `reset_document_for_reparse` writes `parser_id`/`pipeline_id` in its first row update
    (`document_api_service.py:161-172`), before the fallible steps. A retry then sees `parser_id == chunk_method` and
    plans nothing (`document_api.py:346-351`). Only an explicit `pipeline_id` (`:347`) always re-plans. The lab writes
    the parser last, so its method switch converges.
  - RC-59's comment (`:353-354`, "so a refused PATCH can be retried as is") holds only for refusals before the first
    write.
  - Lab: the probe in `/home/jo/rf/ragflow_go-fencetests` showed attempt 1 refused by the fence with the row already
    `{"ocr_override":{"scan_policy":"force"}}`; attempt 2 returned success with no purge and no reset. The lab port
    (`internal/forksettings/document.go:500-536` planning, `internal/service/document/fork_document_update.go:162-190`
    write order) has the same behaviour. The pin `TestForkPatchResetFenceRefusalThenRetryConverges` covers the converging
    method-switch shape only.
  - **Solution direction:** run the reset (or its fallible steps) before storing the config, or store the config and
    the reset intent together so that a retry re-plans the reset (for example, a pending-reset marker written in the
    config transaction and cleared by the reset). Pin: a config-triggered reset refused once, then retried, ends reset
    with the new config.
  - **Production status:** DEPLOYED 2026-11-07 10:38 UTC (ragflow_p1 `1904b91e6`, invariant 232; audit `08cafafaf`).
    §5.4 repair closed with no prod write: step 2 (read-only Qdrant facets plus the doc-meta scroll) found 0 strong and
    0 weak among the 3,598 candidates. History (fork note
    `docs/develop/rc120_reset_retry_fork.md`).
    - The reset's first write holds only progress/progress_msg/run=UNSTART. parser_id, pipeline_id and parser_config
      are written last by `_write_reset_fields`, after the metadata cleanup, in one `DB.atomic()` with a FOR UPDATE
      lock that refuses unless run == UNSTART.
    - `update_document` resets before the metadata, rename and config writes. `merge_parser_config` is split out.
      `update_chunk_method` hands its defaults back via `deferred_defaults` when there is no reset.
    - 15 pins, 16/16 mutations killed, sol SHIP WITH FIXES (folded). The row lock is verified on fakes only. The
      deploy needs a restart (operator-gated; invariants 216-232 not deployed).
    - Repair §5.4 step 1 (read-only): 3,598 candidates, none with task rows, clustered on 2026-10-08/09/16 (bulk
      resets in October). The selector over-matches, so step 2 is not run and no repair happens without an
      operator-approved list.
    - Lab: fixed. `fix/rc120-reset-retry` (tip `add97a5b4`) merged `9942d66ea` (2026-11-07) and is in every lab
      binary since, the deployed `c441ccdb` included. (Register hygiene 2026-11-27.)
- **RC-121 (lab RC-120 design, 2026-11-06; fork; pre-existing; code reading on both sides):** a document PATCH that
  carries `meta_fields` and also triggers a reset loses the new metadata.
  - The fork's PATCH writes the metadata first (`document_api.py:361-367`, `DocMetadataService.update_document_metadata`,
    which upserts the `{"id": doc_id}` row of the doc-meta index). The reset then deletes that same row
    (`document_api_service.py:198-200`, `delete_document_metadata`).
  - The lab is the same: `SetDocumentMetadata` → `UpdateMetadata(docID)` (`document_metadata.go:68`), then the reset's
    `PurgeDocument` → `DeleteMetadata({"id": docID})` (`internal/ingestion/forkrun/purge.go:137`).
  - **Solution direction:** the RC-120 rule (write everything the planner reads, and the metadata, after every
    fallible reset step) also fixes this. Design: `rc120_reset_retry_design.md`, branch `fix/rc120-reset-retry`. Pin: a
    reset PATCH with `meta_fields` keeps them.
  - **Production status:** DEPLOYED 2026-11-07 with RC-120 (ragflow_p1 `1904b91e6`, invariant 232). Lab: fixed with
    RC-120 (`fix/rc120-reset-retry`, merged `9942d66ea`).
- **RC-122 (lab RC-120 design v2, 2026-11-06; fork; pre-existing; code reading):** the parse start dispatches from an
  unlocked document snapshot.
  - `_run_sync` reads the document at `api/apps/restful_apis/document_api.py:1622`, stamps RUNNING at `:1669` and
    dispatches at `:1683` from that snapshot. `queue_tasks` splits the work by the snapshot's parser
    (`task_service.py:657-672`), while the executor re-reads the row (`task_service.py:297-299`). A PATCH that changes
    the parser or config between the read and the dispatch gives tasks split for one configuration and run with
    another.
  - Worse with `enable_vision_rag` or `apply_kb` (`document_api.py:1663-1669,1675-1682`): `_run_sync` writes the stale
    snapshot's config back, so a concurrent PATCH's new settings are lost, not just mismatched (RC-120 design review
    r2, G6).
  - Same class on the PATCH side: a parse that stamps RUNNING between the PATCH route's read (`document_api.py:290-300`)
    and the reset's first row write is overwritten by that write's unconditional `run=UNSTART`
    (`document_api_service.py:172`). This is identical before and after the RC-120 fix.
  - Lab: not reachable. The ingestor takes the run lease (`ingestion_service.go:584`) before it loads the row and the
    config (`fork_document.go:230`, `runner.go:265`).
  - **Solution direction:** in `_run_sync`, lock and re-read the row, stamp RUNNING and dispatch from the locked read.
    Optionally make the reset's first row write a lock-and-check too (refuse RUNNING/SCHEDULE).
  - **Production status:** open; confirmed by the prod session by code reading at `dc0f8ec53` (read `:1621`, write
    `:1669`, dispatch `:1680-1681`, `apply_kb` write-back `:1679`; the PATCH-side `run=UNSTART` at
    `document_api_service.py:172`). Not covered by the RC-120 OK; the fix waits for its own design.
- **RC-123 (lab RC-120 astra pass, 2026-11-07; fork and lab; pre-existing):** a document PATCH without a reset takes no
  run lease, so it races a concurrent resetting PATCH or a running parse.
  - (a) VERIFIED in the lab: PATCH B carries only meta_fields, so it has no reset and no lease
    (`internal/service/document/fork_document_update.go:148-156`). If B's metadata write lands before PATCH A's reset
    purge, A's purge (`internal/ingestion/forkrun/purge.go:484`, `DeleteMetadata`) deletes it after B has already
    returned success. This is the RC-121 class across two requests.
  - (b) SUSPECTED: a rename without a reset holds no lease (`document_dataset_update.go:891/916`), so a running parse
    can read the old name. The Python fork is the same.
  - (c) SUSPECTED: the reset decision uses the planning snapshot (`forksettings/document.go:547`,
    `parser_config.go:390`). A no-reset PATCH B can write its OCR override after A's reset was admitted and the parse
    read A's value.
  - Prod (prod session, code reading at `dc0f8ec53`): all three present.
    - (a) The PATCH's metadata write holds `document_metadata_lock` (`document_api.py:362`), but
      `delete_document_metadata` (`doc_metadata_service.py:696`) takes no lock, so the lock only serializes writers.
    - (b) `update_document_name_only` (`document_api_service.py:54-90`) writes the row, the File row and doc-store
      `docnm_kwd`/`title_tks` with no lock and no run check.
    - (c) The config-only PATCH's triggers come from its unlocked read (`:318, :338-343`), and it writes at `:377`
      without a lock.
  - Broader, intent unverified: even run one after the other, every reset or `delete: true` re-parse deletes the user's
    `meta_fields` by design (doc-meta delete in the reset and in `_delete_document_indexes_for_reparse`). Check
    upstream intent before treating that as a defect.
  - **Solution direction:** every document PATCH that writes meta_fields, name or parser config takes the document's
    run lease (lab), or a row lock that the reset and the parse start also take (prod). Pin: concurrent meta-only and
    resetting PATCHes keep both effects.
  - **Production status:** open; confirmed by the prod session by code reading. Not covered by the RC-120 OK.
- **RC-124 (lab P5 run 2 pids review, 2026-11-07; fork; pre-existing; code reading on both sides):** the OCR and layout
  ONNX sessions ignore their `SessionOptions`. `deepdoc/vision/ocr.py:123,130` (production and the vendored lab copy,
  identical) call `ort.InferenceSession(model_file_path, options=options, …)`, but the parameter is `sess_options`
  (onnxruntime `onnxruntime_inference_collection.py:428`). `options` lands in `**kwargs`, which reads only
  `enable_fallback` (`:463`), so it is silently dropped.
  - Effect: `intra_op_num_threads`/`inter_op_num_threads` (`OCR_INTRA_OP_NUM_THREADS`/`OCR_INTER_OP_NUM_THREADS`,
    default 2), `enable_cpu_mem_arena = False` and `ORT_SEQUENTIAL` (`ocr.py:95-100`) never apply. Every session runs
    ONNX Runtime's default per-core thread pools and memory arena: CPU oversubscription across workers, more threads
    per process and more resident memory than intended.
  - Lab context: the ingestor hit its cgroup `pids.max` 512 during P5 run 2 (TCM doc `16c0ee6c` failed with
    `RuntimeError` from `threading`), see `handover_r72_readiness.md`. This defect adds to that thread count; the lab
    mitigation is the ingestor `pids_limit` raise (`docker/compose.go-app.yml`).
  - **Fix:** `sess_options=options` at both calls, and drop the CPU branch's `"cpu"` arena-shrink run entry (with the
    arena really off it fails every run). Pin: real CPU sessions run inference with the configured options. Measure
    parse time before and after (the defaults may be faster on an idle host).
  - **Measured (lab, 2026-11-09):** the fix alone is slower. One 6-page native-text range (`fb0d696d` pages 600-606,
    one process, idle host): 43 s with the bug (onnxruntime's default thread pools), 65 s with the options applied at
    the default 2 threads. The thread count must be chosen with the fix, measured with the workers running at once.
  - **Production status:** open. Lab: fix written (`lab/p5-bounds` `21018c7df`, `9c37b000e`; sol r2 SHIP) and reverted
    before the merge (`4f950971a`, `fd421a026`) until the thread count is measured.
- **RC-125 (ragflow_p1 slice S-B B2a review, Codex sol F1, 2026-11-07; fork; pre-existing; code reading + a stubbed
  repro in `ragflow_test`):** the grounder spec builder can stop enumerating pages while budget is left.
  `_build_prompt_image_specs` (`api/db/services/vision_pipeline.py`, the fairness loop over `page_idx`) breaks at
  `if not progressed …` after a page round in which no new spec was added. A round whose only emissions are
  duplicates of an already-sent page (two chunks on one page) is therefore taken as the end, and a later page of a
  multi-page chunk (a continuation page) is never sent, even though `max_images` has room.
  - Effect: a multi-page table or figure loses its continuation page from the grounder's images on the bounded build
    (today's single-call routes R2/R2X and the batched enumeration at `est_region_images`).
  - Fix: in the fork, invariant 231 slice S-B B2a (ragflow_p1, this date) fixes it on the unbounded/unit path (pin
    `test_merge_only_round_does_not_end_the_enumeration`); the bounded path keeps today's stop. After B2b no grounder
    route builds on the bounded path. If one still does, the fix is to stop only when no chunk has pages left.
  - **Production status:** open (B2a/B2b not deployed). Lab: its Go path ports the invariant 231 builder; check it
    there.
- **RC-126 (lab D16 v1.0.0 merge, silent-blend hunt S1, 2026-11-07; fork; pre-existing; code reading on both sides):**
  a dataset rename leaves the dataset's file-manager folder `.knowledgebase/<old name>` behind. The fork's
  `update_dataset` (`api/apps/services/dataset_api_service.py:684ff`) writes the new name through
  `KnowledgebaseService.update_by_id` and never touches the folder. The next upload looks the folder up by the current
  name (`document_api.py:682-683,741-744`, `FileService.new_a_file_from_kb`) and creates a second folder; the dataset
  delete removes only the folder named like the dataset now (`dataset_api_service.py:563`), so the old one and its
  file links stay orphaned in the file manager.
  - Lab: upstream v1.0.0 renames the folder in its own dataset update (`internal/service/dataset/update.go`), but on the
    qdrant engine every dataset update goes to `UpdateForkDataset` (`internal/handler/dataset.go`), which has no rename,
    so the lab has the fork's behaviour.
  - **Fix:** rename the dataset's `.knowledgebase` folder in the same transaction as the name write (as upstream Go
    does), in the fork route and in the lab's `UpdateForkDataset`. Pin: rename, upload, delete leaves no
    `.knowledgebase` folder of the dataset.
  - **Production status:** **FIXED in the fork 2026-11-27** in `8d891d91b` (invariants 266-270): the rename and the
    folders go in one transaction. The fork has one dataset folder per uploading user, so folders are selected by
    identity (tenant, name, kb folder), not as a child of `.knowledgebase`. The repair script was not run (prod has 1
    empty orphan). **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`). Merged with recorded gaps; the last review
    was DO NOT SHIP at the cap, and two later fixes were not re-reviewed.
    - G-3 (the upload that read the old name creates its folder outside the kb lock after the rename enumerated the
      folders; astra F3, Medium): **FIXED in the fork** at `885f5be66` (invariant 288, record
      `rc126_g3_upload_rename_20261128.md`): `FileService.dataset_folder` resolves or creates the dataset folder under
      the KB row lock, all upload paths use it, and a deleted dataset gets no folder (this also closes the
      folder-recreation half of RC-172 G-4). **DEPLOYED 2026-11-28** (batch 2).
  - Lab: fixed by `e75cdd144` (F-R, 2026-11-17: `updateForkDatasetPass` renames the folder through upstream's
    `renameDatasetFolder` in the update's transaction; rebase L56), in the deployed line by ancestry. Pins completed
    2026-11-27/28 on `lab/rc126-fix` (`20fdcf86b`, `cec7400a8`; merged `0f2c6f9c5`): R9-R13 (vision second pass,
    embedding re-run, refusal before the vision steps, rollback), MySQL rename-upload-delete (I1, case-only I2), the
    fork-route link race (three runs, all "link victim"; the rename-victim arm is unexercised). sol r1 SHIP WITH FIXES
    folded; sol r2 (cap) SHIP WITH FIXES: N1 (nil-safe I1/I2 assert) and N2 (R13 asserts the guard's refusal text)
    fixed by the main session on `spike/go-qdrant-rc1` (tests only; unit and MySQL tier green). 0 orphaned
    `.knowledgebase` folders in the lab data (checked 2026-11-27). Residual (test-only): the owner-only and held-pass
    refusals after a written rename are not pinned (rolled back by construction); R13 binds nothing R8/R10 do not; the
    race test's rename-victim branch has never run (6 of 6 runs: link victim).
- **RC-127 (ragflow_p1 slice S-B B2b-1 design review, Codex sol F2, 2026-11-08; fork; pre-existing; code reading):** the
  Stage-2 merge splits evidence at an `[Evidence N, …]` literal anywhere in a block body. `_merge_grounded_parts`
  (`api/db/services/vision_pipeline.py`, through `_collect_indexed_blocks` since B2b-1) slices each grounded part at
  every match of `_INDEXED_EVIDENCE_HEADER_RE` (`\[Evidence\s+(\d+),\s*([^\]]+)\]`, not line-anchored). A stored chunk
  text that contains such a literal (for example a document that quotes this format) reaches the merge through the
  retrieved-text fallback (`_fallback_evidence_blocks`, `dialog_service.py` `_ground_one_batch`); its tail is then
  filed under the quoted index, which is another chunk or none, and the answer cites it there.
  - Effect: rare (needs the literal in stored text); misattributed or orphaned evidence text, no crash.
  - Fix direction: split only at headers the pipeline wrote (line-start anchoring where every writer puts headers on
    their own line, or carry the blocks keyed instead of re-parsing a string). The fork's new fallback per position
    run (`fallback_run_blocks`, B2b-1) is keyed and never re-parsed; the old path is unchanged.
  - **Production status:** **FIXED in the fork 2026-11-27** (invariant 271), option (a): a line-anchored header regex
    plus a keyed merge of the stored-text fallback; **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`). The
    sibling unanchored evidence-header readers stay open as RC-295 (prod gate blocks 190 and 254 held stale signature
    literals from this fix and from R-10; fixed in the fork at `166e6f57d` and `6d2e529ec`, update any lab mirror of
    those gate lines the same way). Lab (2026-11-28): no Go equivalent (no Go code parses or writes `[Evidence N, …]`
    headers). The vendored sidecar copy still has the defect, reproduced on `_merge_grounded_parts`
    (`vision_sidecar/vendor/api/db/services/vision_pipeline.py:5156/5322`, via `dialog_service.py:2834-2842`); it closes
    with a re-vendor of `vision_pipeline.py` and `dialog_service.py` at fork `32e0cbfe3` (invariant 271; vendor them
    together with RC-265's `think_log.py`). Open in the lab until that re-vendor. The sibling readers (RC-295) are
    vendored only.
    Lab **FIXED and DEPLOYED 2026-11-28 15:35Z**: `vision_pipeline.py`, `dialog_service.py`, `think_log.py` re-vendored
    at fork `317a1ee02` with the pin `test_evidence_header_anchor_rc127.py` (merge `ee4d944a8`, binary `7ffbd6af`,
    record `audits/vendor_1128_20261128/`).
- **RC-128 (lab P5 run 2 parse tail, 2026-11-09; upstream code in the fork; pre-existing; measured in the lab image,
  same line in production):** DeepDOC drops the text layer of a mostly-English PDF and OCRs every text box.
  `deepdoc/parser/pdf_parser.py:1722` (production and the vendored lab copy, identical; upstream since 2025-03)
  passes `chars = self.page_chars[i] if not self.is_english else []` to `__ocr`, so for a document whose sampled pages
  are mostly English no page character is merged into a detected box and every box goes to text recognition.
  - Evidence: `fb0d696d` ("International Complete Collection", 1,006 born-digital pages, 2,000-3,000 pdfplumber
    characters per page): pages 600-603 had 76, 77 and 85 boxes detected and 76, 77 and 85 recognised; no garble
    fallback fired. Pages 600-606 parsed in 43 s, 37 s of it OCR. Lab parse of the book about 6.6 h (ranges in order);
    production 4,190 s over its executors (2026-10-10).
  - Effect: English born-digital PDFs pay full OCR cost per page, and their chunk text is OCR output (recognition
    errors) instead of the PDF's own characters.
  - Comparison (lab, 6 born-digital TCM books, 6 middle pages each): OCR loses word spaces (Sun: 12 % of words not in
    the text layer, "medicationmust"); simply passing the characters halves the time but loses 20-27 % of the words on
    three books, because `__ocr` fits the characters into OCR-detected boxes and drops those outside
    (`lefted_chars`). The one-line flip is therefore not the fix.
  - Second defect on the same path: a non-English scanned PDF that carries an OCR text layer keeps that layer (its
    characters are merged like typeset text); the operator's experience is that such layers are mostly bad OCR.
  - **Fix (operator decision 2026-11-09):** per page, born-digital text uses the PDF's own text layer, built from the
    layer itself so no character is lost; a page carrying an OCR layer is re-OCRed; a page without characters is
    OCRed as today. Then reparse every PDF parsed under the old rule.
  - **Lab fix (2026-11-09, `audits/vision_critical_path_20261018/rc128/`: design v3, sol design rounds 1-2, sol code
    review SHIP WITH FIXES, all fixed):**
    - `text_provenance.page_text_source` decides per page from the content stream, not the document language:
      rotated raster, no chars, or a hidden layer → OCR. Hidden = string bytes shown in render mode 3/7, under
      fill alpha 0, or before opaque images that together cover ≥ 0.8 of the CropBox (text painted under a scan). The
      old font-count signal is not used: ABBYY FineReader books in the lab draw VISIBLE OCR text over a background
      whose text was erased (checked by extracting the image), so re-OCR would read the OCR text back; those keep
      their layer. A hidden layer the CJK+Latin recogniser cannot spell (Cyrillic, Greek) is kept, as the fork does
      today for boxes (operator decision pending; default unchanged).
    - `pdf_parser.__ocr`: each char goes to the smallest detection box holding its centre; chars outside every
      detection become their own boxes (no `lefted_chars`, nothing dropped); words spaced in reading order; boxes
      without chars (raster or vector text) and garbled boxes are recognised. Chars shifted into the CropBox frame
      (pdfplumber renders the CropBox, reports chars in the MediaBox frame).
    - Measured (`rc128/measurement.md`, 6 middle pages each): seven born-digital books (EN, DE) read 100 % of their
      layer characters with 100 % precision and recognise nothing, 4-9× faster (fb0d696d pages 503-509: 35.4 s →
      8.2 s); the old code read 96.4-99.7 %. CID-garbled layers still go to OCR.
    - Pins `vision_sidecar/test_pdf_text_layer.py` (30), mutants killed (`rc128/mutation.md`).
  - **Production fix steps:**
    1. Port the two lab changes to `deepdoc/parser/pdf_parser.py` and `deepdoc/parser/text_provenance.py` (the
       manifest's `lab_change.fork_sha256` is the fork base they apply to) with `test_pdf_text_layer`'s cells as
       fork tests.
    2. Reparse every PDF parsed with DeepDOC (7,406 with `layout_recognize: DeepDOC`, plus the 44 without one if the
       default resolves to DeepDOC; read 2026-11-09). No document carries a stored `text_provenance` verdict
       (`meta_fields`), so the old rule's victims cannot be narrowed further from metadata: English born-digital PDFs
       were OCRed, and non-English pages lost the chars that fell outside detections.
  - **Correction (2026-11-09, after the fix):** the `fb0d696d` evidence above was measured with a script that forced
    `layout_recognize: DeepDOC`. That book, like every TCM and Psychology PDF in production and in the lab, is
    configured for Docling (`document.parser_config` / lab `fork_document_config`), and `DoclingParser` overrides
    `__images__` and never reaches `__ocr`. So RC-128 does not explain the lab TCM parse time; that cause is open.
    RC-128 itself stands: production parses 7,406 PDFs with DeepDOC (plus 44 with no `layout_recognize`, which take
    the parser default), lab music 7. The production reparse is those PDFs, not every PDF.
  - **Production status:** open. Lab: fixed and deployed (`d8bec8312`, word-space fix `0b75f3e2e`, pins 31); the 7
    music DeepDOC PDFs reparsed 2026-11-09 (7/7 COMPLETED, 640 → 681 chunks, German umlauts and word spaces restored;
    `rc128/reparse/record.md`). Production step 2 must recreate the app processes after the port (a vendored change
    rewrites `manifest.json`), and reparse with a real vision model, or figure descriptions are lost.
- **RC-129 (lab RC-128 code review F3, 2026-11-09; upstream code in the fork; pre-existing):** `_text_merge` joins
  same-line boxes of one column and layout by plain concatenation (`bxs[i]["text"] += b_["text"]`,
  `deepdoc/parser/pdf_parser.py`), so a line the detector splits into two boxes loses the word space at the split
  ("hello" + "world" → "helloworld"). Affects the OCR path (recognised box text carries no trailing space) and,
  since RC-128, text-layer boxes. Fix direction: join with a space unless both sides are CJK. Not fixed in the lab or
  the fork.
  - Lab (2026-11-28): open. A character rule at the join was implemented in the Go port (`567f32054`) and reverted
    (`8288b0697`, branch `lab/rc129-fix`, not merged: net tree unchanged) after the fork showed such a rule spaces
    real mid-token splits (`(1+2)` → `(1 2)`). Go `TextMerge` and the vendored `_text_merge` stay plain concatenation.
    A Go measured-gap rule needs its own measurement (detect-box vs char-extent geometry; no harness). Go hazard for
    any future join rule: `Dehyphenate` (`lineBreakHyphenRE`) would turn "self-" + " " + "contained" into
    "selfcontained". New Go root candidate: RC-329.
  - Production status (2026-11-28): the measured-gap join rule is **BLOCKED by data** (fork `f40b69876`, prod record
    `rc129_measured_gap_20261128.md`; the work is kept in a stash on the prod side), so RC-129 itself stays open. The
    root candidate found on the way was fixed instead as RC-285 (`11db0f569`, invariant 286, deployed 2026-11-28).
- **RC-130 (lab RC-128 design review R1-14, 2026-11-09; upstream code in the fork; pre-existing):** the zero-box
  retry at the end of `RAGFlowPdfParser.__images__` (`if len(self.boxes) == 0 and zoomin < 9`) never fires, because
  every page contributes a (possibly empty) box list; for bytes input it would also reopen a temp file that
  `__images__` already deleted. Dead code; fix direction: per-page recovery or deletion. Not fixed.
- **RC-131 (fork S-D design review, invariant 231 §4.6a, 2026-11-09; fork code; pre-existing):** chunk feedback gives
  a chunk with no retrieval signal the largest possible weight. `_allocate_deltas_relevance`
  (`api/db/services/chunk_feedback_service.py:115-129`) weights each chunk by `_retrieval_signal` (the best of its
  score keys, 0 if none) and maps a non-positive signal to `1.0`, while scored chunks weigh their score (a similarity, normally below 1).
  Scenario: a turn whose prompt chunks include one with missing or zeroed scores (a ledger reconstruction, or a prior
  copy whose scores were reset) gives that chunk the largest share of the thumbs-up/down delta. Fix direction: weight
  an unscored chunk by the mean (or minimum) of the scored ones, or equally only when none is scored. Fork S-D keeps
  prior scores (mark only, O-s) so it does not widen this. Production status: **FIXED in the fork 2026-11-27** at
  `d2cc87e96` (invariant 265): an unscored chunk weighs `min(mean(scored), max(scored))`, equal weights only when none
  is scored; 34 tests passed. **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`). Prod reach none
  (`CHUNK_FEEDBACK_ENABLED` unset). Lab: Go `allocateFeedbackDeltas` (`internal/service/chat_session.go`, route
    `PUT …/messages/:msg_id/feedback`) had the same `signal = 1` shape; fixed 2026-11-28 on `lab/rc127-fix`
    (`cf6fafd08`) with the fork's rule; pins `TestAllocateFeedbackDeltas_RelevanceShapes`, 8 mutants killed; sol SHIP
    (notes: a vote flipped across the rule change undoes with the new weights; float overflow only at scores ~1e308;
    bool/hex score parsing differs from Python, unreachable). Merged `caa01359d`, deployed 2026-11-28 09:02Z (binary
    `06dbb076`). The vendored `chunk_feedback_service.py` keeps the old rule until re-vendored at
    `d2cc87e96`. Vendored half **FIXED and DEPLOYED 2026-11-28 15:35Z**: re-vendored at `317a1ee02` with the pin
    `test_chunk_feedback_unscored_rc131.py` (merge `ee4d944a8`, record `audits/vendor_1128_20261128/`).
- **RC-132..RC-136 (fork answer review, 2026-11-12; operator test turns on TCM Test dialog `844279ca`; fork code;
  pre-existing):** answers got broader and showed formatting and annotation defects. Design and fix plan: fork
  `docs/develop/rfc_answer_scope_and_postprocessing.md` (invariant 234). Every defect was reproduced offline, with no
  model call.
  - **RC-132 (answer scope):** the answer contracts (`rag/prompts/vision_grounded_answer.md`,
    `rag/prompts/answer_contract_suffix.md`) ask for comprehensive synthesis and never bound it to the asked aspect.
    Since invariant 162's section groups and the continuation pull-in, the package is about twice the size (the same
    question: 54-60 prompt chunks on 09-25, 100 of 103 on 11-12). So "composition of formula X" also returns
    functions, indications, contraindications and a second dose list (790-890 chars before, 1,226-1,556 now). Fix
    direction: an asked-aspect rule; other aspects at most one sentence of context.
  - **RC-133 (stated constraint ignored):** "What can I do against insomnia with acupuncture?" (shape `enumerate`,
    catalog mode) listed about 13 herbs first and the acupuncture-related items last, and never said the evidence on
    the constraint was thin. Fix direction: a constraint in the question binds which items count; if few qualify, say
    so first.
  - **RC-134 (list glue, D1):** `_normalize_markdown_structure` (`api/db/services/vision_pipeline.py:413`). Its
    inline-bullet and inline-heading splitters require `[A-Z]` right after `- ` or `### ` (`:317-318`, `:344`), so
    `- **Bold**`, digits, lowercase and non-ASCII starts stay glued. Step 6 (`:509-514`) then places the blank line
    after the glued first bullet. A paragraph that follows the last bullet's citation markers is never split off
    (`[ID:21] This formula …`). Also reaches `async_ask` (`dialog_service.py:5108`).
  - **RC-135 (duplicated or nested annotation, D2 and D4):** `SymbolLexicon.annotate`
    (`rag/utils/symbol_lexicon.py:940`, inserts at `:1018-1020`), reached through `_format_domain_symbols`
    (`vision_pipeline.py:178`). It never checks the text next to a hit, giving `Fu Ling (Poria) (Poria)`,
    `Zusanli (ST 36) (ST 36)` and `Pericardium 6 (Neiguan (PC 6))`. Its alias dedupe compares by casefold only
    (`:1007-1013`), so an OCR-spaced evidence spelling becomes an "alias": `Ye Jiao Teng (Ye Jiao T eng)`.
  - **RC-136 (label injected for a citation, D3):** `_select_artifact_label_for_clause`
    (`api/db/services/citation_attribution.py:238`) returns a one-label record's label unconditionally (`:241-242`).
    `preserve_artifact_labels` therefore writes it into every clause that cites the record: `… wrist area [ID:18]
    [ID:60].` became `… wrist area Appendix 4 [ID:60].` (paid smoke B arm, 2026-11-11), and a `Table 3` record
    labels every bullet that cites it.
  - **Production status:**
    - RC-134, RC-135, RC-136: fixed in the fork, `20f1a44f6` (invariant 234; sol diff review: 7 findings, all
      applied). 21/21 mutants killed; verify gate EXIT=0. **Deployed 2026-11-12 10:01 UTC** (operator OK; the
      `ragflow_test` restart; fork audit "Deploy of fork 20f1a44f6"; 0 errors in the logs since the restart).
    - RC-132, RC-133: open. The prompt scope rules failed their A/B (no effect on Q1 or Q2, one runaway answer on the
      control) and were reverted (fork RFC §7). The next approach is the operator's decision.
    - RC-132, RC-133 (ragflow_p1 session, 2026-11-14): unit T (fork RFC §13, soft restriction in two parts, never
      drop) FAILED its delivery A/B (§13.4; fork commit `ecd8aaf7f`).
      - Passed: nothing lost (E5/E33/E34 listed under Related in 9/9 Q2 runs); main-part leakage 0 in 9/9 (median 19
        with no block); every fixture and Q3 gate.
      - Failed: repetition loops in 4 of 21 T runs, caused by the exhaustive related part (RC-144); invented links in 4
        of 21 T runs, which also occur without the block (RC-145).
      - T is closed: the fourth failed approach (P, S, R, T). The next step is the operator's decision. Production is
        unchanged; nothing deployed.
    - Lab: the lab session re-vendors `20f1a44f6` (operator, 2026-11-12).
    - Lab, RC-135 (2026-11-14, branch `lab/inv234-revendor`, not merged, not deployed): the stopgap `bbecac5b5`
      (the two fork blobs of `20f1a44f6` recorded as lab changes) is superseded. Manifest format 2 records the fork
      commit per file; `rag/utils/symbol_lexicon.py` and `test/unit_test/rag/utils/test_symbol_lexicon.py` are plain
      entries at `20f1a44f6` over base `22bb643` (`1ec4ce2d1`, `provenance --source` passes). Recorded test run
      (`vendor_per_file_commit/rc135_forktest_*.txt`): 59 `tests_required` files (58 before code review r1 F5 added
      `test_llm_setting_penalties_round3.py`: 11 passed); 58 collect (1,253 tests), `test_symbol_lexicon.py` 68 passed;
      19 failures in 3 files need MySQL, the doc-store config or the unvendored Jina runtime script and are identical in
      the control run with the pair at `22bb643` (that control covers the 57 files that ran together, not the
      collection error). One file does not collect: `test_sse_producer_liveness.py`, `KeyError: 'hosts'`, because
      `api/apps/__init__.py:41` builds the Elasticsearch pool at import; it was never compared with a control.
      Branch merged (`4b761f28d`), not deployed. Re-run of the 4 environment-bound files with lab services
      (`harness/forktest.sh --lab-services`, throwaway MySQL database and Qdrant; branch `lab/forktest-net`, merged
      `1eade2052`, 2026-11-14; `vendor_per_file_commit/rc135_forktest_lab_services_*.txt`): round3 12/12,
      `test_structure_rows_excluded_inv229.py` 27/28 (RC-142), `test_cross_modal_rerank.py` 43/44 (the Jina runtime
      script is not vendored); `test_sse_producer_liveness.py` now gets past the doc-store import and stops at
      collection with `NameError: manager` (RC-142). The control with the pair at `22bb643` gives the same results, so
      the pair changes none of the 4 files.
    - Lab, RC-134/RC-136: not taken. The static-import closure names the inv-231 evidence-unit slice as their
      prerequisite (`vendor_per_file_commit_design.md` §4.2 worked example); per-file update or the next whole-tree
      re-vendor is the operator's decision.
    - Lab, RC-134/RC-136 (2026-11-19, re-check): fixed in the lab since the RC-144 port (merge `3de45dbf8`, deployed
      2026-11-18). That closure moved `vision_pipeline.py` and `citation_attribution.py` to fork `488e7379c`, which
      contains `20f1a44f6`. RC-134's pin file `test_normalize_markdown_structure.py` had stayed at the base. It is
      now vendored at `488e7379c` with four other stale pin files (record `audits/rc134_136_pins_20261119/`, rebase
      prompt L73).
      - Fork tests on the six files: 224/224 pass (before: 194 passed, 19 failed in the two stale dialog tests).
        RC-136's pins (`test_one_label_*` in `test_citation_attribution.py`) were already at `488e7379c` and pass.
      - Live, stub only: RC-134 passes. A glued `- **bold**` item and a heading glued to a cited bold item come
        out split, non-stream and stream (chat `966f337e`). RC-136 is not verified live: the stub turn has no
        one-label record.
      - Merged `4bc1af13b` and deployed 2026-11-19 08:04Z (recreate; verify in all 3 containers, smoke 3/3, logs
        clean). Follow-up RC-216 (fork tests of moved code still missing or stale in the vendor).
  - Operator decision on RC-132 for Q2 (relayed by the ragflow_p1 session, 2026-11-17): the short tail of non-point
    adjunct items is acceptable. Answers lead with point methods; the tail is median 4 items, mostly framed "with
    acupuncture". No leakage unit will be opened.
- **RC-137..RC-139 (fork unit S design reviews, sol r1/r2, 2026-11-12; fork code; pre-existing; not fixed):**
  - **RC-137 (answer-shape drift):** the invariant 158 classifier (`classify_answer_shape`, temperature 0) labelled the
    same question "What can I do against Insomnia with accupuncture?" `enumerate` live (11-12 07:49) and `focused` in
    the paid B recording (11-12), on different packages. That switches catalog against ranked evidence selection. Fix
    direction: measure the label's stability per question before relying on it. Open.
  - **RC-138 (restrictions lost on follow-up rewrite):** the follow-up planner rewrites a short follow-up into one
    retrieval question (`follow_up_retrieval_questions`, `follow_up.py:1903`, used at `dialog_service.py:1487`). A
    restriction stated only in an earlier turn is not guaranteed to survive into the rewrite, so the answer prompt's
    "User question" can lose it. Open; unit S (fork RFC §9) explicitly does not cover it.
  - **RC-139 (budget and delivery render different questions):** the answer-budget render (`dialog_service.py:2888`,
    `question_text`) and the delivery render (`:3387`, `pre_translation_question or question_text`) see different
    strings when `cross_languages` or `keyword` is on, because `:1507` appends keywords after `:1497`. The evidence
    budget is computed for a prompt that is not the one sent. Open.
    Lab (P-XLANG U2, 2026-12-01): fixed in the vendored `dialog_service.py`. The budget render (now `:2925`) takes
    `pre_translation_question or question_text`, the same expression as the delivery render (`:3423`). It is pinned by
    `test_rc139_budget_render_takes_the_delivery_question_under_cross_languages` in the vendored
    `test_dialog_service_final_answer.py`; the pin fails with the old line. The budget only feeds a log line, so evidence
    packing is unchanged. Recorded as a manifest lab change and as rebase prompt L103. Merged as `4646465c4`. Deployed
    2026-12-01 23:37Z with the api, ingestor and admin recreate; the sidecar digests inside all three containers match
    the repo. Prod fix: apply the same one-line change at the fork's budget render (`:2888`).
    Prod (relayed by the prod session, 2026-12-02): fixed as `0b46fcc67` on `feat/artifact-enrichment-p1`. The budget
    render (prod `:2925`) takes `pre_translation_question or question_text`, the same as the delivery render (`:3423`).
    The lab pin was ported verbatim; it fails on the old line, and `test_dialog_service_final_answer.py` passes 98/98 in
    `ragflow_test`. Recorded as invariant 293, gate block 293 and the audit entry "2026-12-02 — RC-139".
    Live on prod `ragflow_test` since the 2026-12-02 16:41Z restart, with the operator's OK (relayed by the prod
    session; records commit `43d23e923`, audit entry LIVE bullet). Preflight showed 0 running parses. After the
    restart: healthz 200 with all components ok, the executor set unchanged, the live md5 sums matching the repo, and
    the fixed literal present in the live file. No new ERROR or Traceback. The full gate was not re-run after the
    restart; block 293 passed before it.
- **RC-140 (Mistral OCR import of an undefined function; lab vendor design review, sol r1, 2026-11-12; fork code;
  pre-existing; not fixed):** `rag/app/naive.py:541-543` and `rag/flow/parser/parser.py:584-586` import and call
  `ensure_mistral_ocr_from_env` from `api/db/joint_services/tenant_model_service.py`, which defines no such function
  at `22bb643`, `20f1a44f6` or HEAD `461a80e72` (its siblings `ensure_mineru_from_env`, `ensure_paddleocr_from_env` and
  others exist). Choosing the Mistral OCR layout path therefore raises `ImportError` at parse time. Fix direction: add
  the function beside its siblings, or remove the branch. Open.
  Lab: the same two sites are vendored at `22bb643`; the vendor tool's closure check keeps them as recorded residue
  (`CLOSURE_RESIDUE` in `vision_sidecar/test_vendor.py`), so a re-vendor of the fix shows up as a resolved key.
- **RC-141 (RAPTOR constructor keywords in skill generation; lab vendor closure check, 2026-11-14; fork code from
  upstream; pre-existing; not fixed):** `rag/svr/task_executor_refactor/dataset_skill_generator.py:547-556` builds its
  `Raptor` (`RecursiveAbstractiveProcessing4TreeOrganizedRetrieval`) with `clustering_threshold=0.1,
  clustering_ratio=0.5`; the constructor (`rag/advanced_rag/knowlege_compile/raptor.py:169-183` at HEAD `221fc94ea`)
  has neither parameter. A skill-generation task (reached from `task_handler.py`) therefore raises `TypeError` when
  it builds its first `Raptor`. Same at `22bb643`. Which commit dropped the parameters was not traced (upstream
  `502921159` added the keywords against a constructor that still had them). Fix direction: map the two settings to
  the current constructor (`threshold`, clustering method) or drop them. Open.
  - Production status (2026-12-04, relayed by the prod session from its RC-443 plan r2, prod `4e4bdce99`): confirmed,
    and the origin is now traced. Upstream added the two keywords in `3e7cfbe05` (#17614), and the skill call used them
    in `502921159` (#17859). The v0.27.1 merge `bab0de076` (2026-09-03) took upstream's generator but kept the fork's
    `raptor.py`, a merge-collision case. Every skill task with at least one document fails in Phase 0 with TypeError
    and ends at -1, so RC-443's swallow is unreachable until this is fixed. Prod has no skill task rows, so no stored
    data is affected. The fix is planned inside prod's RC-443 unit (invariant 308). Prod first relayed it as new; it
    is this entry, not a new RC.
  - Lab (2026-12-04 check): the vendored `dataset_skill_generator.py` and `raptor.py` are byte-identical to prod
    `4e4bdce99`, so the mismatch is there. `vision_sidecar/test_vendor.py` `CLOSURE_RESIDUE` pins it ("keyword
    clustering_threshold is not a parameter"), so the re-vendor that takes prod's fix must drop that residue line.
    Class D: no canonical mode reaches the skill generator (RC-442's lab half).
  - **Fixed in prod 2026-12-04** (`4f3484646`, with RC-443, invariant 308; live after the 23:59 UTC executor restart):
    `run_corpus2skill` builds `Raptor` with `threshold=0.1`. Re-vendor: drop the `CLOSURE_RESIDUE` line (see
    RC-443).
- **RC-142 (`api.apps` import order; lab fork-test runner `--lab-services`, 2026-11-14; fork code; pre-existing;
  not fixed):** `api/apps/restful_apis/evaluation_api.py:25` and `coverage_api.py:28` import
  `_resolve_kb_embedding_model_config` from `chunk_api`, whose route decorators use `manager` (`chunk_api.py:312`),
  a name only `register_page` injects (`api/apps/__init__.py:356-372`). The pages are loaded in unsorted `glob` order
  (`:348-351`), so when either file is listed before `chunk_api.py`, importing it imports `chunk_api` as a plain
  module and raises `NameError: manager`: the app fails to start. Directory order decides it (lab tmpfs copy:
  evaluation, coverage, chunk → fails; host checkout: chunk first → passes). Production's deployed tree
  (`ragflow_test:/ragflow/api/apps/restful_apis`) does not yet contain either file; `ragflow_p1` source does since
  `e384d1594` (2026-09-14), so the next production deploy can hit it. Fix direction: move the shared helper out of the
  route module (or sort the load order so `chunk_api` comes first). Open.
  - Production status (ragflow_p1 session, 2026-11-14, read-only check): confirmed.
    - The imports are at `evaluation_api.py:25` and `coverage_api.py:28`, and the unsorted globs at
      `api/apps/__init__.py:348-351`.
    - `ragflow_test:/ragflow/api/apps/restful_apis` holds `chunk_api.py` but neither of the two files, so the running
      server (`python3 api/ragflow_server.py`) is not affected.
    - Every deploy that ships them is exposed, so the fix lands in ragflow_p1 before or with that deploy.
    - Not yet explained: why the 2026-11-12 deploy of `20f1a44f6` left them out of `/ragflow`, although the fork has
      had them since `e384d1594`. To check before the next deploy.
- **RC-143 (fork test needs a live MySQL; same run; fork test code; pre-existing; not fixed):**
  `test/unit_test/api/db/services/test_dialog_service_chat_tail_round3.py` `_text_turn` does not patch
  `vision_pipeline._detect_symbol_domains` (unlike `test_dialog_service_final_answer.py:85`), so the unit test calls
  `KnowledgebaseService.get_by_id` against a real MySQL with the fork schema (10 of 12 fail without one; 12/12 pass
  under the lab runner's throwaway database). Fix direction: patch the call like its sibling. Open.
  - Production status (ragflow_p1 session, 2026-11-14): test-only, with no production effect. In ragflow_p1 the
    file runs in `ragflow_test`, which reaches the live MySQL, so the test passes there against production data. That
    is a test-isolation defect; fix it with the sibling's patch.
- **RC-144 (runaway repetition on long enumerations at temperature 0; fork unit T A/B, 2026-11-14, reported by the
  ragflow_p1 session; fork answer path; pre-existing; not investigated):** the grounded answer call (TCM dialog
  `844279ca`, `qwen/qwen3-vl-235b-a22b-instruct` via OpenRouter; recorded `gen_conf` temperature 0, top_p 0.75, no
  presence or frequency penalty) lists items, then re-emits earlier blocks until the output is cut off.
  - Seen with the production prompt and no added block: 57,045 characters on the "Insomnia with moxibustion?" fixture
    (fork RFC `docs/develop/rfc_answer_scope_and_postprocessing.md` §12.5). More often under the unit T block: 4 of 21
    runs, 22k-107k characters (§13.4).
  - RC-26 (penalties): the recorded `gen_conf` carries no penalty, but see the 2026-11-18 correction below. The
    penalties are stripped, not absent.
  - Evidence: `ragflow_test:/tmp/eu_smoke/inv235/T_answers.json` (blinded ids A5823, A4097, A3045, A9097, key in
    `T_key.json`) and `R_answers.json` (the §12.5 no-block run).
  - Production reach unverified: the A/B harness calls the model directly (`LLMBundle.async_chat`), bypassing the
    streaming path, the post-processing, the faithfulness check and any dialog-level completion cap; the §12.5 57k
    loop came from the same harness. Whether a looped answer reaches a user in production is not measured.
  - **Production reach, step 1 enumeration (reported by the ragflow_p1 session 2026-11-18):**
    - Source: fork commit `2ba9a1147`, `docs/develop/audits/prodbug_round4_20261025/rc144_enumeration_20261118.md`.
      Read-only probes, no model call. Sol r1 APPROVE WITH CHANGES, applied.
    - **No completion cap is sent.**
      - TCM Test uses `OpenAI_APIChat` (factory OpenAI-API-Compatible, OpenRouter base URL). Its `_clean_conf`
        (`rag/llm/chat_model.py:1401-1417`) sends `max_tokens` only when `gen_conf` has one, and the dialog stores
        none.
      - Every recorded loop ends with `LENGTH_NOTIFICATION`, that is, the provider's `finish_reason=length`.
      - Side note, not measured: on LiteLLMBase factories other than DeepSeek, `_clean_conf` (`:2361`) drops a
        dialog's `max_tokens`.
    - **Correction to the penalty line above.** The recorded `gen_conf` has no penalty because `strip_answer_penalties`
      (`dialog_service.py:478`, RC-26) removes them for cited answers. The dialog stores frequency 0.5 and presence
      0.5. That the strip raises loop risk is an untested hypothesis.
    - **The production dedupe** (`_dedupe_repetitive_answer` plus `_sentences`, run in isolation) does not stop the
      loops:
      - The only production-prompt loop (§12.5 R #35, 57,045 chars, one item group repeated inline on a single line)
        comes out unchanged (ratio 1.000).
      - The T-block loops A5823, A4097 and A3045 shrink to 10-13% but keep 9k-13k chars.
      - A9097 is a runaway list of distinct items, not exact repetition (zlib 0.177, no length notice, dedupe ratio
        0.917).
      - The faithfulness check judges the answer before dedupe (`answer_before_annotation`,
        `dialog_service.py:3873`).
    - **Delivery.** Streaming is suppressed only on multimodal turns that have the faithfulness check (or structured
      attribution, or multiple windows) enabled (`:4172-4178`). Every other turn streams the raw deltas live until
      the final event replaces them (web `logic-hooks.ts:375-381`). No live turn was traced.
    - **Stored history** (prod DB, read-only):
      - 0 of 1,147 assistant messages carry the length notice (875 in Conversation, 272 in API4Conversation).
      - The 11 answers over 15k chars are not loops: zlib 0.117-0.41, against 0.029-0.038 for the known loops.
      - Not covered: abandoned turns and the deltas users saw live.
  - Lab relevance: the lab's answer path (vision sidecar) carries the same functions.
  - **Production status: fixed and deployed 2026-11-18** (fork `5077773b8`, invariant 242; reported by the ragflow_p1
    session). Follow-up `488e7379c`, deployed 21:45:22Z: inside `_async_chat_guarded` only, a mid-body httpx
    `ReadError`/`ReadTimeout` is retried, and a fire at completion keeps the usage chunk.
    - Deploy: `ragflow_test` restarted 21:02:42Z and healthz answered 200 at 21:03:10Z. The visual_graph executor
      was restarted. The server log has 0 ERROR or Traceback lines since then. A read-only smoke shows dialog
      `844279ca` resolving to `OpenAI_APIChat`, with the guard active on the chat and stream paths.
    - Fix: a structural detector stops the answer inside the model attempt. It looks for consecutive verbatim
      copies, where the redundant part is at least the kept part and the primitive root passes the dedupe word floor.
      There is no length cap.
      - Only `OpenAI_APIChat` opts in, through a per-method capability check.
      - 14 answer sites trim the answer and add a notice (`rag/prompts/section_note_units.md`, kind
        `repetition_stopped`). A revision that loops is rejected as `revision_repetition`.
      - Every Base stream now keeps the provider's status code for an error sent inside the stream
        (`stream_reply_error`).
    - Evidence: design `docs/develop/audits/prodbug_round4_20261025/design_RC144.md` in ragflow_p1 (sol r1 and r2
      REJECT; R1-R9 binding; the operator chose option 1).
      - Free control: 4 of 4 recorded loops fire (3.6k-13k kept of 57k-107k raw), and 0 of 1,147 stored messages
        fire.
      - 40 pins, 11 of 11 mutants killed, verify gate EXIT=0.
    - Named limitations:
      - The other adapters (CV, MWS, Google, Replicate, Baidu, LiteLLM) still run to the provider limit. The site
        trim still applies to an exact repeated tail.
      - The agent/tools path is not guarded.
      - A runaway list of distinct items is not a repetition, so nothing stops it.
    - Follow-ups found during the fix: RC-209, RC-210 and RC-211. RC-189 was observed again.
  - **Lab status: fixed and deployed 2026-11-19** (merge `3de45dbf8`; record
    `audits/rc144_lab_port_20261118/port.md`; rebase prompt L71):
    - What moved: 34 vendored files at fork `488e7379c`, a per-file closure over base `22bb64331`. It includes
      the drift RC-144 builds on: call-kind labels, slices A, S-B and S-C, and the inv-231 evidence units.
    - Live check (chat stub only, no paid call): a looping answer now ends with "The answer was stopped because it
      began repeating the same text; it may be incomplete." Non-stream and stream, 0 gateway refusals.
    - The guarded attempt is engaged: the non-stream answer call now reaches the model as a stream. Where the stop
      fired (in the attempt, or only the answer-site trim) is not observable with the stub; the vendored pins
      cover the in-attempt fire.
    - Side effect, production's behaviour: when grounding fails, the turn now stays multimodal on stored-text
      fallback evidence (S-B B2b-2a, `6165e7991`), so an uncited answer gets citation-fallback markers.
    - Not exercised live: the grounding success path and ingest after the deploy (record "Deploy result").
    - Lab follow-ups: RC-214 (fixtures the vendor tool cannot carry). Re-check RC-134/RC-136, whose prerequisite
      evidence-unit slice is now vendored.
- **RC-145 (claims the cited evidence does not make; fork unit T A/B, 2026-11-14, reported by the ragflow_p1 session;
  fork answer path; pre-existing; not fixed):** the answer attributes a use or a link to an item that its cited evidence
  does not support. Examples, checked against the frozen prompt:
  - Yin Chen Hao Tang "for late-stage dysentery": Evidence 3 says that of the herb Da Huang;
  - Ai Ye "commonly used in moxibustion": no moxibustion text in the evidence;
  - He Shou Wu or Dan Shen offered as oral, non-injection insomnia options: the evidence gives injection.
  - Rate across all arms, the production prompt included (fork RFC §13.4 table): no block 6/21 runs, R2 block 4/9,
    T block 4/21.
  - Production status: open. Whether the faithfulness check catches these was not measured.
  - Clean reproduction with no scope block (ragflow_p1 session with its operator's direct OK, 2026-11-17; fork RFC
    `rfc_answer_scope_and_postprocessing.md` §14.4, commits `9405adefd`, `61f4c7b6e`).
    - Setup: TCM Test dialog Q2 replayed on qwen3-vl-235b (provider pinned to DeepInfra), temperature 0, no
      answer-scope block, 9 scored runs, blinded readers. Kit: `prodbug_round4_20261025/q14_step3/` (fork).
    - Result: 7 of 9 runs carry an unsupported claim (9 items in all), and none cites an invalid id.
      - Wrong block cited, 4 times: the Yongquan massage text is in evidence 15 but cited to `[ID:21]`.
      - Misread count: "31 of 36 cases improved", where evidence 15 reports 24 + 9, and 31 is the medication count.
    - Conclusion: RC-145 is the model's own attribution and reading error, not something the blocks cause.
- **RC-146 ("link to datasets" creates unparseable documents for files uploaded into a dataset; reported by the
  ragflow_p1 session, 2026-11-14; fork code from upstream; pre-existing; fixed, live 2026-11-16):** `POST
  /api/v1/files/link-to-datasets` (`api/apps/restful_apis/file2document_api.py` `_convert_files`) inserts a new
  Document in the target dataset with the source file's `location` and writes no blob.
  - Storage resolution: `File2DocumentService.get_storage_address` (`api/db/services/file2document_service.py:83-96`)
    returns `(file.parent_id, file.location)` only for LOCAL-source files; every other source falls through to
    `(doc.kb_id, doc.location)`. A file uploaded through a dataset is not LOCAL, so the linked document resolves to
    the TARGET dataset's bucket, where no blob exists.
  - Symptom: parsing fails at once. Task planning (`task_service.py:740-742`) gets no blob and 0 pages; the document
    goes to FAIL with "Nothing to parse: the document has no readable pages or rows in the configured range." No task
    rows are created.
  - Observed 2026-11-14 in production on 12 acupuncture books linked from TCM (`415b04a6…`) to TCM Test (`476a19c4…`),
    operator-directed. Read-only diagnosis (`ragflow_test:/tmp/eu_smoke/acu_diag.py`): linked doc `7194a4b2` → bucket
    `476a19c4`, blob None, 0 ranges; its source doc `08afb5a5` → bucket `415b04a6`, 318 pages, 27 ranges.
  - Related: the endpoint's default mode is "replace", which unlinks the file from every other dataset; a caller that
    omits `?mode=add` moves the book instead of adding it.
  - Production workaround (operator-approved data operation, no code change): each blob copied into TCM Test's bucket
    under the same location (`/tmp/eu_smoke/acu_copy.py`, byte-verified), then the 12 documents re-parsed. Duplicates
    about 300 MB of storage.
  - Production status: fixed and live since 2026-11-16 07:52 UTC (`c05eedf06`; the fix and window are under RC-147's
    "Production fix"). To check: whether upstream has the same fallthrough.
  - Lab: same fallthrough. `FileService.GetStorageAddress` (`internal/service/file/file_content.go:50-74`) is a port of
    the Python function (LOCAL → `parent_id`, otherwise the document's `kb_id`). Route `POST /files/link-to-datasets`
    (`internal/router/router.go:471`, `handler/file.go:593` `LinkToDatasets`). Not fixed. Traced 2026-11-14
    (`audits/rc146_147_linked_files_20261114/enumeration.md`): the lab writes the same shape (`convertFiles`,
    `internal/service/document/file2document.go:262-279`: target kb_id, the file's location, no blob copy), and the
    same rule is copied in `GetDocumentStorageAddress` (`document_crud.go:24-56`; parse check, preview, download, fork
    source bytes) and `ResolveDocumentStorage` (`ingestion/component/document_storage.go:74-110`; parse input, vision
    crops). Upstream Go has all three unchanged. Lab RC-147 sites: dataset delete and also `RebuildConnector`
    (`internal/dao/connector.go:333-337`, File rows deleted with no link check).
  - Worse than a missing blob (lab enumeration review r1 F1, verified 2026-11-14): an upload's location only has to be
    free in its own bucket, and the link keeps the source location. When the target dataset already holds its own
    object at that location, the linked document reads THAT document's bytes (parse, preview, download), and deleting
    the linked document as the last link removes the target dataset's own blob. Lab: `document_upload.go:88-93`,
    `document_crud.go:634`; upstream Go the same. Fork: same pattern by reading (`file_service.py:648-650` probes only
    the dataset's own bucket; `file2document_api.py:85` copies `file.location`); not traced further in the fork. In
    production, the 14 TCM Test copies made by the RC-146 workaround were written under the source locations: a
    collision with an existing TCM Test object at the same key would have been overwritten or served instead.
    - Production check (ragflow_p1 session, read-only, 2026-11-14, `ragflow_test:/tmp/eu_smoke/acu_collide.py`): no
      collision. Storage resolved for all 20 TCM Test documents: no key shared between the 14 linked documents and any
      other TCM Test document, no duplicate (bucket, location) among the 20, and each copy's bytes in `476a19c4…`
      match its TCM source by md5. Nothing could have been overwritten: the copy scripts (`acu_copy.py`, `acu_swap.py`
      add) write only when the target key does not exist, and none reported one. Not scanned: other datasets with
      linked documents.
  - Lab fix (2026-11-14, merged `e32df0429`, deployed 21:33Z as binary `7317bb77`, live e2e 12/12
    `rc146_live_e2e.out`; design `audits/rc146_147_linked_files_20261114/design.md`
    v1.2, sol design reviews r1+r2, code review r1 SHIP): linking a `knowledgebase` file copies the owner document's
    object server-side into the target bucket at a key that is neither an object nor named by a target document, and
    the copy gets its own Document, File row and mapping (`convertFiles` → `linkDatasetFile` →
    `copyDocumentToDataset`); the source must be the File's single mapping created no later than the File, with no
    other document of its dataset naming its key. S3 `Copy` creates a missing destination bucket. Pins P1-P16 (all
    mutation-checked). Open: existing linked rows need the one-time repair (unit U4, dry run for the operator first);
    labdata import (U5). Production fix direction: the same change in `_convert_files`.
  - Production check for the lab export (ragflow_p1 session, read-only, 2026-11-14,
    `ragflow_test:/tmp/eu_smoke/acu_exportcheck.py`): every File2Document link on a multi-linked file, 28 links over 14
    files, has its `(doc.kb_id, doc.location)` object: TCM Test 14/14 (present only because of the RC-146 workaround
    copies), TCM 14/14; no other dataset holds a multi-linked file. TCM Test docs: 437a0a1e, 437b60da, 718e170a,
    7192e6ea, 7194a4b2, 7196517c, 719824ac, 7199d4be, 719b8c78, 719d2e5c, 719ed496, 71a0821e, 71a2171e, 71a3b7b8.
    Two of them (719d2e5c Ching, 71a3b7b8 Clinical Practice) are cancelled and will be removed by hand (doc, link, copied
    object), leaving 12.
- **RC-147 (deleting a linked document destroys the file other datasets still use; reported by the ragflow_p1
  session, 2026-11-14, same family as RC-146; fork code from upstream; pre-existing; not triggered; fixed, live
  2026-11-16, except RC-152):**
  `FileService.delete_docs` (`api/db/services/file_service.py:782-788`, behind `DELETE
  /api/v1/datasets/<id>/documents`) runs `FileService.filter_delete([File.source_type == KNOWLEDGEBASE, File.id ==
  f2d[0].file_id])` without checking whether other File2Document links to that file remain, then removes the blob at
  the deleted document's storage address.
  - Effect: deleting a linked copy from dataset B deletes the shared File row. The original document in dataset A keeps
    a File2Document row pointing at a missing File, so `get_storage_address` fails for it; for a document linked from
    the same bucket the blob goes too.
  - Found by reading the code before a delete on 2026-11-14 (the operator swapped 2 of the 12 RC-146 books). Not
    triggered: the two TCM Test copies were removed by hand instead (remove_document + unlink + rm of the copied blob,
    asserting the shared File row and the TCM source stay intact; `ragflow_test:/tmp/eu_smoke/acu_swap.py`).
  - Production status: fixed and live since 2026-11-16 07:52 UTC (`c05eedf06`, see "Production fix" below), except the
    owned-tenant step of user delete (RC-152). Upstream check pending (ragflow_p1 session).
  - Fork, all sites (ragflow_p1 session, read-only, 2026-11-14): three sites delete a `knowledgebase`-source File
    without checking for remaining File2Document links:
    1. dataset delete, `api/apps/services/dataset_api_service.py:540-547` (File row only, no blob removal);
    2. document delete, `api/db/services/file_service.py:782-788` (File row, then the blob);
    3. orphaned-document discard, `api/db/services/file_service.py:566-572` (File row, then the blob).
    The file-manager delete (`api/apps/services/file_api_service.py:469`) skips `knowledgebase`-source files and is
    safe.
  - Live exposure: TCM Test (`476a19c4…`) holds 14 documents linked from TCM's files. Deleting that dataset, or any of
    those documents through the API, deletes File rows that TCM's 14 originals still reference. The operator is told
    not to until the fix lands.
  - Lab, document delete: not affected. `cleanupFileReferences` (`internal/service/document/document_crud.go:607-615`)
    deletes the File row and blob only when no File2Document link remains.
  - Lab, dataset delete: affected. `deleteDatasetData` (`internal/service/dataset/crud.go:598-611`) collects the file
    ids of the dataset's documents and deletes every `knowledgebase`-source File among them, with no check for links
    from other datasets: deleting dataset B removes the File row that dataset A's original document still maps to.
    Found 2026-11-14 while checking this entry. Also `RebuildConnector` (`internal/dao/connector.go:333-337`).
  - Lab fix (2026-11-14, merged `e32df0429`, deployed 21:33Z as `7317bb77`; same design): dataset delete and connector rebuild delete a
    `knowledgebase` File row only when no mapping to it remains (plain read, then delete by id); document delete and
    user delete remove an object only when no remaining document of that dataset names its key (a failed lookup keeps
    the object). Pins P17-P25, mutation-checked. With the RC-146 copy, new links no longer share rows; the predicates
    protect rows linked before the fix until the U4 repair runs. Excluded: OSS shared-bucket mode (design §8).
  - Fork, fourth site (ragflow_p1 session, read in source, 2026-11-15, port enumeration): user delete, step 2.1.1
    (`api/db/joint_services/user_account_service.py:252-260`), for documents the user created in teams they joined.
    - It loads those documents' File rows, removes each object (`STORAGE_IMPL.rm(f.parent_id, f.location)`), then
      calls `FileService.delete_by_ids` and `File2DocumentService.delete_by_document_ids_or_file_ids`, which also
      deletes by file id.
    - Nothing checks for other File2Document links, so a File shared with another dataset's document loses its row,
      its mappings and its object.
    - Also: `delete_docs` (`file_service.py:782-785`, site 2) serves both the API document delete and the connector
      rebuild/prune path.
    - Mappings (port enumeration review, verified by the ragflow_p1 session): user delete removes File2Document rows
      by document ids OR file ids (`file2document_service.py:61-67`; `user_account_service.py:191-200, 252-263`). For
      a shared File it also deletes the surviving document's mapping, leaving a live Document with no File2Document.
  - Production fix: port of the lab design (`audits/rc146_147_linked_files_20261114/design.md` v1.2, U0, US, U1-U4),
    in progress in the ragflow_p1 session. The operator approved the port on 2026-11-15. The fork enumeration is under
    sol review; no code change and no restart until the TCM Test parse drains and the operator authorises it.
  - Open design question, shared with the lab (design §9, 2026-11-15): a linked copy does not carry the source
    document's per-document overrides. In TCM Test, the linked Stux got the dataset's auto OCR in place of the
    operator's explicit `en` override and failed with `OCR_REVIEW_REQUIRED`. The ragflow_p1 session re-set the override
    by PATCH and re-parsed; no code change.
    - Operator decision (2026-11-15, binding for both sides): a linked copy carries the source document's
      `ocr_override` only. Every other key comes from the target dataset, as for an upload, as a deep copy.
    - Lab unit: U6, design §10. Fork: part of the port (ragflow_p1 `956263252`,
      `docs/develop/rfc_rc146_147_linked_files_port.md`, final after sol r2). The operator also accepted for the fork:
      the lab's three behaviour changes; team permission through a linked document attaching to the copy's own File;
      and one object copy per link.
    - Implementation started 2026-11-15. No restart until the operator authorises it.
  - Production fix: LIVE since 2026-11-16 07:52 UTC (ragflow_p1 `c05eedf06`, invariant 235; committed 2026-11-15).
    - U1, `FileService.link_dataset_file`: a verified object copy, then Document, doc_num, its own File row and the
      mapping in one transaction with model-level writes. It carries only an active `ocr_override`.
    - U0, `DocumentService.key_named_by_other_document`: LOCAL-linked documents excluded.
    - U2 and U3, `release_document_file`: at `delete_docs`, the orphan discard and dataset delete.
      `release_files_of_deleted_user_documents` covers user delete step 2. Both keep any File that is still mapped,
      LOCAL ones included, but at user delete only in step 2 (joined tenants). Step 1 (owned tenant) is RC-152.
    - U4a, `scripts/repair_linked_files.py`: report by default. Apply runs only with the app stopped, on adopted pairs
      only, and writes rows only.
    - Verification:
      - 41 pins and 12 named mutants killed.
      - Code review r1 ran in-model (Codex terra unavailable) and found one regression, now fixed: a LOCAL file shared
        with a surviving document lost its row.
      - Review r2 (sol) found one pin gap, closed.
      - `verify_vision_rebase.sh` EXIT=0.
    - Production repair report (read-only, 2026-11-15): 12 adopted, no dangling mappings, no unmapped files.
    - Maintenance window 2026-11-16 07:47-07:52 UTC, operator approved, run by the ragflow_p1 session:
      - The 4 looping enrichment tasks (RC-154) were cancelled first.
      - Repair `--apply`: 12 adopted, 12 repaired, and the re-report is empty. All 24 documents (12 owners, 12 copies)
        have one mapping and one File each, and their objects exist.
      - Restart at 07:52 on `c05eedf06`: no errors in the server or executor logs. Enrichment was re-queued.
    - Live check of RFC §9 (ragflow_p1 session, 2026-11-16 07:55-08:44 UTC): 19/19 PASS. It ran through the HTTP API
      with an API key on throwaway datasets `rc146_live_A/B_20261116075508`, and both datasets were deleted afterwards.
      - An upload to A gives a `knowledgebase` File.
      - Linking it into B gives B its own File row, mapping and object; A's File keeps exactly one mapping.
      - B parses to DONE, and its preview returns A's bytes (HTTP 200, 664 B).
      - Deleting B's document removes B's object; A's File row, mapping and preview stay.
      - Deleting A's document removes A's object and File row.
      - Fork record: `fb972ca9c` (audit entry; RFC §9 "Met"). RFC §2 records the operator's LOCAL-link OCR decision:
        the fork already builds those documents from `kb.parser_config` (`file2document_api.py:93`), so no code change.
  - Lab gap, same family (recorded 2026-11-15; lab design §8 named it out of scope "needs its own design and register
    entry", and that entry was missing until now): user delete in the lab removes a deleted user's LOCAL file-manager
    Files even when other users' surviving documents still map them.
    - `admin/user_delete.go:262-270` loads every File the user created, or of the owned tenant.
    - `:985-988` deletes the File2Document rows by document id AND by file id.
    - `:1025` deletes the File rows.
    - `:349-361` removes the LOCAL objects.
    - A document in another tenant's surviving dataset, linked from such a File, keeps its row but loses its mapping,
      its File and its source object, so parse, preview and download fail.
    - The production fork keeps any still-mapped File, LOCAL included, but only in step 2 (RC-152). The lab now
      keeps them too (below).
    - Design §8's reason for excluding it: removing those documents would put another tenant's RUNNING parse in the
      way of the delete (`lockDeletedTasks`). Keeping the File avoids that question, and is the fork's choice.
    - Lab: fixed and merged `cf7697442` (2026-11-15), deployed 2026-11-15 20:26Z (binary `7d404394`; live check on
      throwaway users 13/13 PASS, and `owner-gone` applied live). The design is `user_delete_keep_design.md`
      (v3.1). Code review sol r1 and r2 are folded in. Pins K1-K26 are each mutation-checked. The one rule covers owned
      and joined Files, and keeps an object while any File outside the delete names it. The repair state `owner-gone`
      releases the Files left behind once nothing maps them.
- **RC-148 (dataset delete removes every same-named dataset folder in every tenant; found by the ragflow_p1 session in
  the RC-146/147 port enumeration, 2026-11-15, read in source; fork code, upstream Python not checked; pre-existing;
  not known to have triggered; not fixed):** the dataset delete's folder cleanup
  (`api/apps/services/dataset_api_service.py:563`) runs
  `FileService.filter_delete([File.source_type == KNOWLEDGEBASE, File.type == "folder", File.name == kb.name])`.
  - The filter has no tenant and no parent condition, so deleting one dataset deletes the `knowledgebase` folder File
    rows of every dataset with the same name in every tenant.
  - Effect, by reading (not traced further): another tenant's dataset folder row disappears, while its document File
    rows stay under a missing parent.
  - Lab: narrower. `deleteDataset` (`internal/service/dataset/crud.go:622-627`) also filters on `tenant_id`, but has no
    parent filter, so within one tenant it still deletes any `knowledgebase` folder of that name. Dataset names are
    unique per tenant (`dedupeDatasetName`), so no second match is known to be possible.
  - Production status: open; the fix direction is to add tenant and parent filters. It is not designed yet, and
    whether it joins the RC-146/147 port is for the ragflow_p1 session and the operator.
  - Production status update (2026-11-27): the cross-tenant folder part is **FIXED in the fork** in `8d891d91b`
    (invariants 266-270; the RC-126 folder-identity selection by tenant, name and kb folder) and **DEPLOYED
    2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`).
- **RC-149 (security: the file-commit API authorises the folder, not the files it changes; found by sol in the
  ragflow_p1 port enumeration review r1, code read verified by the ragflow_p1 session 2026-11-15; upstream Python
  code carried unchanged by the fork; pre-existing; not exploited or exercised; not fixed in the fork):**
  - `_resolve` (`api/apps/restful_apis/file_commit_api.py:103-116`) runs `check_file_team_permission` only on the
    folder (`:109-112`). On the datasets prefix it runs only `KnowledgebaseService.accessible` and uses the dataset id
    as the folder id (`:113-116`, `_resolve_dataset_folder :64-85`). Neither helper distinguishes read from write.
  - `FileCommitService.create_commit` (`api/db/services/file_commit_service.py:277-313, 342-355, 377, 390`) then acts
    on each caller-supplied `file_id`, with no check that the file is in that folder, of what source type, or in which
    tenant:
    - add/modify: `File.update(location, size).where(File.id == file_id)`, writing the blob under the authorised
      folder's bucket;
    - delete: a soft delete;
    - rename: a rename.
  - Effect, by reading: an authenticated user who can write any folder of their own could likely repoint, rename or
    soft-delete any File row by id, including another tenant's and including `knowledgebase` Files behind documents.
    The document keeps the old location, so its storage resolution diverges (RC-146 family).
  - Upstream: fixed in upstream Go by `33806977d` "fix(file): scope commit changes to the target folder tree"
    (#21795, 2026-11-03).
    - `authorizeCommitFiles` locks the commit folder and the files, and requires every non-delete file's parent chain
      to reach the folder (`ensureFilesInFolder`).
    - A delete-only change must name a file in the folder's previous tree state.
    - Upstream Python not checked.
  - Lab: has that fix (it is in `spike/go-qdrant-rc1`; `internal/service/file/file_commit.go:351-510`). Residual, by
    reading, not traced: there is no source-type check. A commit on a folder whose subtree holds `knowledgebase`-source
    Files (a dataset folder, or an ancestor of it) can still modify or rename them, which breaks RC-146 invariant I1
    (blob at `(doc.kb_id, doc.location)`). Whether a user can address such a folder through the route is not checked.
  - Fix direction (not designed): port upstream Go's ancestry check to the fork, and refuse `knowledgebase`-source
    Files in both trees.
  - Fork plan (ragflow_p1 session, 2026-11-15): its own unit after the RC-146/147 port, designed on `33806977d`.
  - Lab residual fixed 2026-11-16, merged in `ed8fcf9e9` (RC-153 unit 1), deployed 21:12Z. G5 refuses a commit target
    whose source type is not LOCAL (`ErrCommitTargetNotLocal`, HTTP 200 with app code BadRequest). Pins: P6-P8, P15,
    P22. Mutation results: `audits/rc153_commit_authz_20261116/mutation_results.md`. Production: the fork unit is
    still open.
  - **Prod interim block deployed 2026-11-17** (operator OK; ragflow_p1 `3ca662f3a`, invariant 240):
    - `POST /api/v1/{workspaces,datasets}/<id>/commits` answers 103 "Creating commits is temporarily disabled."
      before any resolve or service call. Reads are unchanged, and wiki history (`record_page_edit`) is unaffected.
    - `ragflow_test` restarted 21:33:21Z, healthz 200 at 21:33:47Z; the visual_graph typed executor was restarted.
    - Verified: an unauthenticated POST answers 401. An authenticated live probe was not run.
    - The fork plan was delivered (ragflow_p1 `10fb64fe7`, under sol review). RC-149 stays open until the plan's
      units U1-U7 land.
    - Plan sol r1: REVISE. The commit model is sound; the FAILs are an RC-156 move-destination bypass and the
      owner-check mutation pins (ragflow_p1 `plan_review_sol_r1.md`). The prod session does the revisions; no Mythos
      until 2026-11-21.
  - **Fork fix implemented 2026-11-17** (ragflow_p1 session; invariant 241, which replaces the invariant 240 interim
    block). It is in the ragflow_p1 working tree, not committed and not deployed; the deploy needs the operator's OK.
    It covers RC-149, RC-156 and RC-157 together.
    - Plan: `rc149_file_commit_authz/plan.md` r2, with the sol r2 fold-ins (§13) and implementation notes (§14).
    - Code review: `code_review_sol_r1.md` SHIP WITH FIXES; F1-F3 fixed. The mutation re-check was running.
    - Pins: 116 real-model pins and 50 route tests pass (`test_file_commit_authz_rc149.py`,
      `test_file_manager_container_rc156.py`).
    - Mutation: 82 killed; 2 survivors were test gaps, now fixed; 1 invalid anchor was fixed.
    - Prod facts, read-only 2026-11-17:
      - 0 File rows whose tenant differs from their parent's (OP2);
      - 0 `file_commit` and 0 `file_commit_item` rows;
      - 0 File rows under a non-folder parent;
      - REPEATABLE-READ isolation; `file.name` collation `utf8mb4_0900_ai_ci`;
      - the prod container runs Python only, so upstream Go's FileCommit writer is not live.
    - Gaps the unit records: RC-193 to RC-200.
- **RC-150 (folder de-duplication fails inside its own transaction, so duplicate folders would break upload and
  listing; found by the ragflow_p1 session 2026-11-15, mechanism reproduced; fork code of upstream shape, upstream
  Python not checked; pre-existing; latent, not triggered; not fixed):**
  - Sites: the three folder de-duplication blocks in `api/db/services/file_service.py` call `cls.delete_by_id(dup.id)`
    inside `with DB.atomic():`:
    - `:333-336` (`new_a_file_from_kb`);
    - `:371-374` (`init_skills_folder`);
    - `:410-413` (`init_knowledgebase_docs`).
  - Mechanism: `delete_by_id` is decorated `@DB.connection_context()`, whose exit calls `DB.close()`. Peewee raises
    `OperationalError: Attempting to close database while transaction is open`. The ragflow_p1 session reproduced
    this in `ragflow_test` with peewee's pooled DB: a `connection_context` function called inside `atomic()` raises
    that error.
  - Effect: once duplicate folders exist, upload, file listing and dataset-folder creation raise, and the
    de-duplication rolls back. The duplicates stay, so every later call through those paths fails the same way.
  - Not triggered: production has no duplicate folders. A `GROUP BY (parent_id, name) HAVING count > 1` over folders
    returns nothing.
  - All three fork blocks already re-parent the duplicate's children first, in the same `atomic()`: `:334-335` with
    `File.update(parent_id=keep_id)`, `:373-374` and `:412-413` with `cls.model.update(...)` (checked by the
    ragflow_p1 session). Today the failing close rolls the re-parent back too, so nothing is orphaned; the call only
    fails.
  - Fix direction: replace `cls.delete_by_id(dup.id)` with
    `cls.model.delete().where(cls.model.id == dup.id).execute()` inside the transaction. Nothing else changes.
  - Lab: not affected. The Go de-duplication runs plain GORM statements: `reparentAndDeleteFolder`
    (`internal/dao/file.go:514-528`, from `InitDatasetDocs` and `newAFileFromDataset`) and the skills-folder block
    (`internal/service/file/file_folder.go:215-233`). Both re-parent and then delete.
- **RC-151 (storage artifact GC treats every document's source object as an orphan; `--apply` would delete them;
  found by the ragflow_p1 session 2026-11-15, confirmed by reading the code; fork-only tool, `481516806` and
  `94ed8f3c4`, 2026-04-16; pre-existing; destructive if run; not known to have run with `--apply`; not fixed):**
  - Mechanism, in `api/db/services/storage_artifact_gc.py`:
    - `collect_stored_kb_artifacts` (`:170-210`) adds every object in the dataset's bucket
      (`STORAGE_IMPL.iter_objects(bucket=kb_id)`);
    - `collect_referenced_artifacts` (`:138-165`) counts as referenced only chunk `img_id`s, from the text index and
      the Qdrant vision collections;
    - `orphan_objects = stored - referenced` (`:233`);
    - `apply_kb_artifact_gc_cleanup` (`:247-330`) removes each orphan older than `--min-age-seconds` (default 7 days),
      with no exclusion.
  - Effect of `scripts/storage_artifact_gc.py --kb-id X --apply`: it deletes:
    - every document's source object `(kb_id, document.location)`;
    - every `thumbnail_<doc_id>.png`;
    - wiki and commit content under the dataset bucket.

    Re-parse, preview and download then fail for every document of the dataset. The report mode counts the same
    objects, so its output reads as "everything is an orphan".
  - Evidence: a report-only run on TCM Test (about 100k chunks) stopped at its 75-minute limit, with nothing deleted.
    The defect is confirmed by reading the code, not by the run.
  - Production status: `--apply` must not be run until fixed; the ragflow_p1 session has told the operator.
  - Fix direction (production side, small): add to the referenced set every `Document.location` and
    `Document.thumbnail` of the dataset, plus the wiki and commit content keys. Pin: an apply on a fixture dataset
    keeps the source and thumbnail objects.
  - Lab: the module is vendored unchanged (`vision_sidecar/vendor/api/db/services/storage_artifact_gc.py`, manifest
    entry, with its unit test). There is no entry script (`scripts/storage_artifact_gc.py` is not vendored), no
    caller, and no Go port. So it cannot run in the lab. The vendor copy follows the fork fix on the next sidecar
    re-vendor.
- **RC-152 (user delete step 1, the owned tenant, drops another tenant's document's File; found by the lab session
  2026-11-15 reading ragflow_p1 `c05eedf06`, confirmed by the ragflow_p1 session by reading, not run; inherited from
  upstream; pre-existing: `c05eedf06` neither caused nor closed it; not fixed):**
  - Where: `api/db/joint_services/user_account_service.py:195-201`, inside `if kb_ids:`.
  - What it does:
    1. `FileService.get_all_file_ids_by_tenant_id(usr.id)`;
    2. `FileService.delete_by_ids`, on every File of the owner's tenant;
    3. `File2DocumentService.delete_by_document_ids_or_file_ids(doc_ids, file_ids)`, which also deletes mappings by
       file id.
  - Who is hit: a LOCAL File owned by X that another user's document in another tenant maps. The other user can link it
    once X's File is linked into a team dataset they can read. That document survives, but loses its mapping and its
    File row; the object stays.
  - Effect: `get_storage_address` falls back to `(doc.kb_id, location)`, so preview, download and parse fail for the
    surviving document.
  - Not hit: `knowledgebase` Files. Since `c05eedf06` a linked copy's File has the target dataset's tenant, and pre-fix
    shared rows are fixed by the U4a repair.
  - Fix direction: one rule for owned and joined Files.
    - Delete X's documents' mappings by document id.
    - Then remove only the Files that no surviving document still maps, as `release_files_of_deleted_user_documents`
      does.
    - Separate unit, not started.
  - Production steps: none until fixed. Do not delete a user whose LOCAL files are linked into other tenants' datasets.
  - Lab: fixed. The Go user delete had the same gap in owned and joined Files alike; `lab/userdel-keep` (merged
    `cf7697442`, tip `0dda58868`, both ancestors of the deployed tree; deployed 2026-11-15 20:26Z, see the RC-146/147
    lab-gap line above) keeps every File a surviving document outside the delete still maps, one rule for both.
    Design `docs/develop/audits/rc146_147_linked_files_20261114/user_delete_keep_design.md`. (Register hygiene
    2026-11-27.) Production: open, as above.
  - **Production status update (2026-11-27): FIXED in the fork** in `8d891d91b` (invariants 266-270): step 1 keeps the
    Files a surviving document maps and releases the others through the File-locked row step (astra lock review F1
    fixed). **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`).
- **RC-153 (file commits: three defects in the file-manager commit subsystem; found by the lab's sol code review of
  the user-delete keep unit, 2026-11-15; confirmed by reading the lab Go code, upstream origin (`file_commit.go`,
  upstream PRs #21795, #21796); not run; production's Python `api/apps/restful_apis/file_commit_api.py` not checked;
  pre-existing; not fixed):**
  1. **Subfolder content goes to the wrong bucket.**
     - `CreateCommit` stores the content at `(commit folder, .objects/<sha256>)` (`internal/service/file/file_commit.go:212`).
     - It sets `location` on Files anywhere in the folder's tree (`ensureFilesInFolder`).
     - The live read uses `(file.parent_id, location)` (`file_content.go:50-57`), so a committed File in a subfolder
       reads a missing object.
  2. **Authorisation is folder Read only.**
     - `folderAccessible` (`handler/file_commit.go:137-147`) checks Read on the commit folder.
     - `authorizeCommitFiles` (`file_commit.go:351-406`) checks only that each File is in the folder's tree.
     - So a member with Read can rewrite the `location` and `size` of any File in the tree, with no per-File Update
       check. The defect is confirmed in the code; its severity is suspected.
     - **Lab fixed 2026-11-16, merged in `ed8fcf9e9` (unit 1, branch `lab/rc153-commit-authz`), deployed 21:12Z.**
       - Order: the service runs G0 identity, then G1 Update on the commit folder, then per target G2 tenant, G3
         Update (every batch), G4 not a folder, G5 LOCAL source, then G6 rename collision.
       - Responses: a denial looks like NotFound; a kind refusal is BadRequest.
       - Checks: sol code review r1 accepted with fixes (F1-F4 done). 45 of 45 mutants killed
         (`audits/rc153_commit_authz_20261116/mutation_results.md`). Unit tests pass for `service/file`, `handler` and
         `entity`.
       - Deployed 2026-11-16 21:12Z, binary `c6add195`. Live check 12/12 PASS
         (`audits/rc153_commit_authz_20261116/rc153u1_live_e2e.out`).
       - Items 1 and 3 remain open.
  3. **Moving a File can delete an object other Files still use.**
     - Commit content is content-addressed, so several Files of one folder can name one object.
     - `MoveFiles` moves through storage copy-then-delete (`file_folder.go:805`), which deletes an object that sibling
       Files still name. Suspected, by reading.
  - Related: the same sharing made user delete remove objects that other Files still name. It is fixed in the lab unit
    `lab/userdel-keep` (pins K23-K26).
  - Fix direction: not designed. Each item needs its own lab design unit; then check production's Python commit API
    for the same shapes.
  - Items 1 and 3, enumeration 2026-11-16 (`audits/rc153_items13_20261116/enumeration.md` r2 `51f8faf87`, sol r1
    `59fb4885e`): both confirmed by reading. The Put is now at `file_commit.go:226`, and the primary live read at
    `handler/file.go:543`; `file_content.go:50-57` is only the fallback. Item 3 is wider than stated: a move removes
    the source object even with no sibling, which breaks history reads. Related defects: RC-164. Design next; it
    waits on the operator for enumeration Q1 (bucket rule).
  - **Items 1 and 3 fixed in the lab** (unit 3, merged `dee088cc0`, deployed 2026-11-17 00:33Z, live check 17/17;
    `audits/rc153_items13_20261116/`). Bucket = the File's parent (operator Q1). One lifetime predicate, with release
    after the rows. Fork steps: design §8.
- **RC-154 (an artifact-enrichment resource failure restarts the whole document with no back-off; reported by the
  ragflow_p1 session, observed live 2026-11-15/16; fork code; pre-existing, not caused by `c05eedf06`; not fixed):**
  - Where: `rag/svr/task_executor_refactor/task_handler.py` `_run_artifact_enrichment`, plus the settle sweep that
    re-queues documents without a completion stamp.
  - Observed:
    - `jina-hf-runtime` ran out of CUDA memory (RC-155), so each encode timed out:
      `HTTPConnectionPool(host='jina-hf-runtime', port=8080): Read timed out. (read timeout=120)`.
    - The task ended at -1, and the sweep re-created it within minutes. The new task started again from discovery.
    - 4 TCM Test books ran 53-63 attempts each over about 11 h. All work was redone each time, the GPU stayed busy,
      and nothing converged.
  - Side effect seen from the lab (2026-11-15 20:30-21:00Z): the shared `jina-hf-runtime` serves one request at a
    time. 14 encodes of about 2 minutes each, all from `ragflow_test`, held the queue, and the lab's TCM vision query
    timed out at 120 s in 3 of 3 smoke runs (ledger, user-delete deploy).
  - Fix direction (design needed, no numeric caps):
    - classify a transient resource failure apart from a content failure;
    - back off, or hold the re-queue while the resource is unhealthy;
    - possibly resume the GROUP writing instead of restarting it.
  - Lab, enumeration 2026-11-17 (`audits/rc154_155_lab_20261117/enumeration.md` r2 `1c573d0b9`, sol r1 `eaa1268ea`):
    the same shape, with the sweep bounded to 3 retries but real executions uncounted (broker redelivery, nacked
    terminal writes).
    - Defects L1-L6: deterministic errors labelled retryable; no back-off or health hold; no same-version recovery;
      lane `error` never retried; executions uncounted; the heading-prefix refusal.
    - No loop observed: one row per document. Design next (unit 4).
  - Production steps: none needed now. It was resolved operationally by freeing VRAM, and the looping tasks were
    cancelled in the RC-146/147 window.
- **RC-155 (an idle task executor keeps about 6.5 GB of VRAM after parsing; reported by the ragflow_p1 session,
  observed live 2026-11-15/16; fork code; pre-existing; not fixed):**
  - Where: the common task executor in `ragflow_test` (pid 65, up 3 d 21 h). It held 6.57 GB with no parse running.
    The most likely cause is docling/OCR CUDA models loaded by an earlier parse and never released (suspected, not
    traced).
  - Effect: with the vLLM reranker at 7.1 GB and `jina-hf-runtime` at 8.9 GB, the GPU had 0.9 GB free. jina needed
    1.22 GB and ran out of memory, which triggered RC-154.
  - The operator rule of 2026-10-29 (restart an executor that holds VRAM) is a workaround, not a fix.
  - Fix direction: release the CUDA models after a parse finishes, or run GPU parsing in a short-lived subprocess.
  - Lab, unit 4 enumeration 2026-11-17: no counterpart by architecture. Sidecar children are per-call and SIGKILLed as a
    process group. One idle probe found no lab process holding CUDA memory. Release right after an OCR-heavy run is
    unverified.
- **RC-156 (security: the fork's file-manager write routes do not authorise the target folder; found by the lab
  RC-153 enumeration 2026-11-16 (`audits/rc153_commit_authz_20261116/enumeration.md` §8), verified by the ragflow_p1
  session by reading `fb972ca9c`, not run; fork code of upstream shape, upstream Python not checked; pre-existing;
  not known to be exploited; not fixed). Belongs with RC-149; planned through `Mythos_session`:**
  - Where: `api/apps/services/file_api_service.py`, called from `api/apps/restful_apis/file_api.py:79, :89, :252`.
    The routes add no check: they pass `tenant_id` and the body ids straight through.
    1. `upload_file` checks only that `pf_id` exists (`:47-49`, `FileService.get_by_id`). It then creates sub-folders
       under it (`:64-76`), writes the object to bucket `last_folder.id` (`:80-84`), and inserts a File with
       `parent_id = last_folder.id` and the caller's `tenant_id` (`:85-95`).
    2. `create_folder` checks only `is_parent_folder_exist(pf_id)` (`:121-122`) before inserting a folder under it.
    3. `move_files` checks the sources with `check_file_team_permission` (`:507-514`), but the destination only for
       existence (`:517-520`). So a permitted File can be moved into any folder by id.
  - Effect, by reading: an authenticated user (JWT or API key) who knows another tenant's folder id can plant Files,
    folders or moved items in it. They carry the caller's `tenant_id` but sit in the other tenant's tree and bucket.
    Folder ids are UUIDs, so exposure depends on an id leaking, but there is no authorisation boundary.
  - Fix direction: one shared rule with RC-149 and lab RC-153 item 2: every file-manager write authorises the target
    folder with a write permission for the caller, not only its existence. Upload, create-folder, the move destination
    and the file commit use the same check.
  - Production steps: none until fixed.
  - Lab: not affected, by reading (main session, 2026-11-16).
    - `UploadFile` requires the parent folder's tenant to be the caller's, plus Create on it
      (`internal/service/file/file_upload.go:52-57`).
    - `CreateFolder` does the same (`file_folder.go:480-485`).
    - `MoveFiles` checks Create on the destination (`file_folder.go:573-575`) and Update on every source.
  - **Fork fix implemented 2026-11-17 with RC-149** (invariant 241; not committed, not deployed; see RC-149). The
    unit defers the move and delete of mixed-tenant descendants to O6 (RC-194).
- **RC-157 (the uncommitted-changes scan recurses without bound on a tenant root folder; found by the sol review of the
  lab RC-153 enumeration 2026-11-16, confirmed by the lab session reading both trees; not run; upstream origin
  (file-commit PRs); pre-existing; not fixed):**
  - Mechanism: a tenant root folder is its own parent (`parent_id = id`, `type = folder`).
    - Lab: `collectAllFilesRecursive` (`internal/service/file/file_commit.go:1189-1206`) recurses into every row that
      `ListFolderByParentID` returns (`internal/dao/file.go:378-382`).
    - That query has no `id != parent_id` filter, unlike `ListNonFolderByParentID` (`:372-375`). So for the root it
      returns the root itself, and the recursion never ends. Errors are swallowed.
  - Lab effect, by reading: `GET /api/v1/folders/<root>/changes` or `/workspaces/<root>/changes` (`router.go:492,
    :505`; `GetUncommittedChanges`, `file_commit.go:1137`) recurses until the context is cancelled or the goroutine
    stack is exhausted. Stack exhaustion is fatal in Go and takes down the API process.
    - Any authenticated user can reach it on their own root folder; any tenant member can reach it on the tenant's
      root (folder Read).
    - Likely a single-request crash of the lab API. Not reproduced: builds and test runs were blocked by the P5 U2 gate.
  - Fork: same shape in `_collect_all_files_under` (`api/db/services/file_commit_service.py:191-212`, from
    `get_uncommitted_changes :572-588`). There `RecursionError` is caught by `except Exception: pass` at each level.
    So a call on a root folder (workspaces prefix) runs about a thousand levels of queries, two per level, and may
    return an incomplete list. It degrades and does not crash. Read by the lab session, not run.
    - Confirmed by the ragflow_p1 session by reading `fb972ca9c`, not run.
      - The direct-file query excludes the folder (`File.id != folder_id`, `:201`); the sub-folder query (`:206-209`)
        does not.
      - Fork fix: add `File.id != folder_id` to the sub-folder query, folded into the fork RC-149 unit (same file and
        API). It is not a security item, so it needs no Mythos plan; one pin per input cell still applies.
  - Fix direction: exclude the self-parented row in the sub-folder query (or walk with a visited set). One pin per tree:
    the changes scan on a root folder terminates and lists files of nested sub-folders.
  - Production steps: none until fixed.
  - **Fork fix implemented 2026-11-17 with RC-149** (invariant 241; not committed, not deployed; see RC-149).
  - **Lab FIXED 2026-12-01, not deployed** (class A; commit `9e7a1818b`, merge `e1d5b22ad`; rebase prompt L102):
    `ListFolderByParentID` binds `id != parent_id` like its sibling listings. Pins
    `TestFileDAO_ListFolderByParentID_ExcludesSelfParentedRoot` and `TestUncommittedChanges_RootFolderScanTerminates` /
    `…OrdinaryFolderScanUnchanged` (sqlite unit tier; mutants "filter removed" and `parent_id != ?` both killed); sol
    diff review APPROVE. Not run on MySQL; route not exercised end to end. Upstream `753c8f94e` (2026-12-01) moves
    the whole file-commit feature to the enterprise edition, so the next merge deletes this caller from the tree.
    Longer folder cycles (A → B → A, corrupt data only) still recurse; pre-existing, not part of this entry.
  - **Lab DEPLOYED 2026-12-01 23:37Z** in Go binary `23c090b5` (P-XLANG deploy; record
    `audits/p_xlang_20261201/deploy/README.md`). Runtime-path check on MySQL, with the tcm-copy token on its own
    tenant root `18ae69f2`:
    - `GET /folders/<root>/changes` and `/workspaces/<root>/changes` both return 200 in 0.01 s.
    - The list has 91 entries, all unique. That equals the tenant's 91 non-folder `file` rows, and the root is not
      listed.
    - Another tenant's root returns HTTP 200 with envelope `code: 404` ("Workspace not found").
    - The api stays at 0 restarts.
- **RC-158 (concurrent file commits on one folder lose each other's tree state; found by the RC-153 unit 1 design
  (`Mythos_session`, design §7 S1) 2026-11-16, confirmed by the lab session reading; not run; upstream origin;
  pre-existing; not fixed):**
  - Lab: `CreateCommit` reads the latest commit and its `tree_state` with `dao.DB` before the transaction opens
    (`internal/service/file/file_commit.go:139-148`). The transaction starts at `:169`.
  - Two commits on one folder can therefore build on the same parent. Each writes a full `tree_state` derived from
    that base, so the later one drops the earlier one's entries from the folder history (lost update).
  - File rows are written by both, so live data stays consistent. The loss is in history, diffs and the
    uncommitted-changes view.
  - Fork: not checked (`file_commit_service.py:220-404`).
  - Fix direction: read the latest commit inside the transaction, under a lock on the folder row
    (`authorizeCommitFiles` already locks it), or serialise on the parent id.
  - Fork (FD2, ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed)): no row locks in the fork's commit, move, delete or user delete, so RC-158 is present in the
    fork. This answers the RC-153 unit 3 design §8 lock question: no.
  - **Fork, with RC-149 (2026-11-17; invariant 241; not committed, not deployed):**
    - A new commit takes `create_time = max(now, head + 1)`, read after the folder lock and written with
      `ModelInsert`.
    - The head is read strictly on the write path.
    - The residual is RC-198: rows that already share a `create_time` keep an unordered head. Prod has 0 commit rows.
  - **Lab: fixed and deployed 2026-11-27** (record `audits/rc158_171_172_tx_20261127/`, design U1, rebase prompt L83;
    merge `6e38808aa`, binary `c441ccdb`), the fork's shape: the pre-transaction head read is discovery only (it picks
    the delete IDs to walk; its error fails the commit instead of starting a new root); after the last locking read
    the head is read again on the transaction, strictly, and is the parent, the tree of the delete rules and the tree
    the commit builds on; a live delete ID that entered the tree after discovery is refused `ErrCommitFolderChanged`
    (`CodeConflict`) after the folder permission; a batch with a delete ID the discovery tree lacks walks no delete
    ancestry (astra F1); the four timestamps are `max(now, head + 1)`. No lock on `file_commit` (sol r2 R2-1/R2-2).
    Pins H1-H8, MySQL two-folder pin; mutants u1a-u1j killed. Live: two commits chain, `create_time` increasing.
    Residual as the fork's RC-198.
  - **Production status update (2026-11-27): no reach in prod.** The fork locks no delete ancestry, so the
    cross-folder cycle cannot occur there (read by the ragflow_p1 session).
- **RC-159 (a commit rename does not rename the documents linked to the File; found by the RC-153 unit 1 design (S2)
  2026-11-16, confirmed by the lab session reading; not run; upstream origin; pre-existing; not fixed):**
  - Lab: the commit rename updates only `file.name` (`file_commit.go:295`). The file manager's rename
    (`MoveFiles`, `file_folder.go:671-674`) also calls `renameLinkedDocuments`.
  - So a LOCAL File linked into datasets keeps its old document names after a commit rename.
  - Fork: not checked.
  - Fix direction: one rename path for both writers. The RC-153 unit 1 design decides whether commit rename stays
    (open decision O4/O8).
- **RC-160 (access policy questions for the operator, found by the RC-153 unit 1 enumeration and review 2026-11-16;
  confirmed by reading; upstream origin; pre-existing; decision needed before a fix):**
  1. F3: a dataset-linked share grants the dataset's owner and, for a team dataset, its tenant members every owner
     operation (Update, Delete, Share) on the uploader's LOCAL File. Lab: `fileResource` gives shared access
     `OwnerOperations` (`internal/permission/database_source.go:1226-1268`, `policy.go:765-767`). Fork:
     `check_file_team_permission` has no read/write distinction at all (`api/common/check_team_permission.py:40-59`).
  2. F11: a former tenant member keeps every owner operation on the folders and Files they created, because ownership
     is checked before membership (`policy.go:590-597`).
  3. S7 (review R6): Read on the tenant root, which every member has, exposes the commit history, trees and committed
     content at the root, although file listing filters by per-File Read (`handler/file_commit.go:256-629`).
  - Recorded as decisions O1, O2 and O9 in `audits/rc153_commit_authz_20261116/design.md` §8.
  - Operator, 2026-11-16: unchanged in RC-153 unit 1. RC-160 gets its own unit after unit 1, enumeration first, with
    its plan by Claude-Mythos-5-2 (security).
- **RC-161 (a production dataset's vision model needs `colpali_engine`, which is not installed; found by the lab's
  deprecated-modules enumeration 2026-11-16; live rows and image read-only; effect inferred from the code, not run;
  fork; pre-existing; not fixed):**
  - Production state:
    - Dataset `qdrant_vision_test` (`ba42fce0238111f1a455316f5d372c04`, 1 document, valid, updated 2026-10-26) has the
      vision model `vidore/colqwen2.5-v0.2@default@huggingface` in its `parser_config`.
    - Four tenants (`18ae692a…`, `70fa9bbd…`, `72d7ab0b…`, `233713647b…`) register it as `vision_retrieval`, with
      `used_tokens` 0.
  - Mechanism, by reading:
    - The name does not end in `-hf`, and the PEFT repo carries no `model_type`, so `_TransformersRetrievalAdapter`
      (`rag/llm/vision_retrieval_model.py:438-455`) does not claim it.
    - `_ColPaliEngineAdapter` matches `colqwen2.5` (`:527-535`) and imports `colpali_engine.models` (`:595-596`).
    - colpali-engine is declared in no dependency file, and `/ragflow-src/.venv` in `ragflow_test` cannot import it.
    - So that dataset's in-process vision encoder fails to load.
  - colpali-engine is deprecated upstream (operator rule: no deprecated modules,
    `audits/deprecated_colpali_20261116/enumeration.md`).
  - Fix direction, an operator decision ("migrate, don't shim"): either load ColQwen2.5 through Sentence Transformers
    v6 `MultiVectorEncoder` (supported per its model card), or remove the four model rows and the test dataset. Then
    delete `_ColPaliEngineAdapter` in both trees.
  - Lab: no row and no dataset names a ColQwen/ColPali model (lab SQL, 2026-11-16). The adapter code is identical in
    `vision_sidecar/vendor`.
  - Operator decision (2026-11-16): keep the model. Load the ColQwen/ColPali family through Sentence Transformers v6
    `MultiVectorEncoder` and delete `_ColPaliEngineAdapter` in both trees. Design:
    `audits/deprecated_colpali_20261116/design.md`.
  - Production steps: after the fork change, re-parse `qdrant_vision_test` so its vectors come from the new runtime.
- **RC-162 (in-process jina-embeddings-v4 and nemotron vision models cannot load; found by the deprecated-modules
  design 2026-11-16, confirmed by the lab session reading the fork at `fb972ca9c`; not run; fork, introduced by
  `a83a5f024` (2026-07-27); latent; not fixed):**
  - `_CachedVisionResources.resources()` (`rag/llm/vision_retrieval_model.py:951-954`) raises "disposed while in use"
    when `processor is None`.
  - `_JinaEmbeddingsV4Adapter.load` (`:325`) and `_NemotronColEmbedAdapter.load` (`:413`) return `(model, None)`.
  - Effect: a local `HuggingFace` jina-v4 or nemotron vision model fails on its first encode.
  - Why it never showed: production serves jina-v4 through `jina-hf-runtime` over HTTP, which takes another path.
  - Fix direction: detect disposal by `adapter is None` alone. Unit U1 of
    `audits/deprecated_colpali_20261116/design.md`; pinned by its P9. U1 alone fixes nemotron only; jina-v4 also needs
    the second blocker below fixed (design §11, U0b).
  - Lab: identical vendor copy; same latent defect.
  - Second blocker for jina-v4, found by the lab session 2026-11-16 (static reading + read-only probes, not run): its
    remote code at revision `853c867b` (`qwen2_5_vl.py:878-887`) looks up `ROPE_INIT_FUNCTIONS["default"]`. The main
    image has transformers 5.8.1, whose table has no `"default"` key (probe in `ragflow_test`:
    `['dynamic', 'linear', 'llama3', 'longrope', 'proportional', 'yarn']`); 5.23.0 likewise. So in-process jina-v4
    raises `KeyError` while building the model, before the U1 defect is reached. `jina-hf-runtime` (transformers
    4.57.6, which still has `"default"`) is unaffected. Consequence for the U0 transformers bump: see
    `audits/deprecated_colpali_20261116/design.md` §11.
  - Production steps: none; latent.
- **RC-163 (a file commit with two changes on one File fails after storing its objects, so they are orphaned; found by
  the RC-153 unit 1 implementer 2026-11-16, confirmed by the lab session reading both trees; not run; upstream
  origin; pre-existing; not fixed):**
  - `file_commit_item` has a unique `(commit_id, file_id)` index. Go: `uniqueIndex:idx_commit_file`
    (`internal/entity/file_commit.go:50-51`). Peewee: `indexes = ((("commit_id", "file_id"), True),)`
    (`api/db/db_models.py:1433-1435`).
  - Lab mechanism: `CreateCommit` calls `storage.Put` for each add/modify (`internal/service/file/file_commit.go:212`)
    and inserts the item afterwards (`:312`). A second change on the same file id, e.g. modify then rename, fails the
    item insert. The transaction rolls back, and the objects already Put remain.
  - Effect: the request fails with a 500. Orphan objects stay under `.objects/<sha256>` in the folder bucket. The API
    accepts such commits, so a client can send them.
  - Fork: same index. `create_commit` writes items per change (`file_commit_service.py:397`); the order of its Puts was
    not checked.
  - Fix direction: refuse duplicate file ids before any Put (caller input, 400), or merge them into one item. The RC-153
    unit 1 guard runs before the loop, so the duplicate check belongs next to it. Not in unit 1's reviewed scope.
  - Second trigger, same orphan class (sol code review r1 of RC-153 unit 1, 2026-11-16; confirmed by the lab session
    reading `ragflow_go-rc153` `file_commit.go`; not run): an add or modify followed in the same commit by a delete of a
    File that is still live Puts the first object (`:226`) and then fails with `ErrDeleteLiveFile` (`:295`); the
    transaction rolls back and the object stays. Same fix direction: run the live-file delete check with the guard,
    before the first Put.
  - Lab fixed 2026-11-17 (RC-153 unit 3 U2, merged `dee088cc0`, deployed). Duplicate file ids are refused
    (`ErrDuplicateCommitFile`, 400). The live-delete check runs with the guard, before the first Put. Both triggers are
    pinned, and the live check refuses a duplicate with 400.
  - Production steps: none.
  - Fork (FD7, ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed)): the RC-163 shape is present. Puts run before the item insert, a duplicate file_id hits the
    unique (commit_id, file_id) index, and nothing compensates.
- **RC-164 (file-manager storage paths lose or strand content-addressed and re-parented objects; found by the RC-153
  unit 3 enumeration 2026-11-16 (`audits/rc153_items13_20261116/enumeration.md` §7, D1-D9), sol review r1 confirmed
  each by reading (`enumeration_review_r1_sol.md`); lab code of upstream shape; not run; fork move and delete paths not
  checked (enumeration Q8); pre-existing; not fixed):**
  - D1: `DeleteFiles` removes a `.objects/<sha>` object that sibling Files and commit history still name. It is
    reached from `DELETE /api/v1/files` and skill-space delete. Same class as RC-153 item 3.
  - D2: user delete and the owner-gone linked-file repair count sharing only among Files with the same `parent_id`.
    Commit items of other authors, and subfolder Files committed through an ancestor, are not counted.
  - D3: the changes view (`computeLiveFileHash`) reads `(commit folder, location)`. A root File whose history is
    rename-only shows `modify` forever, and subfolder entries read the wrong bucket.
  - D4: with nested commit folders, a commit through B leaves F's changes view blind to it when the new hash is absent
    from F's bucket.
  - D5: a folder move, or a rename sent with an explicit destination equal to the parent, re-creates the folder with a
    new id and orphans its commit history.
  - D6: a folder move or multi-source move that fails part-way is not rolled back. `MoveFiles` holds no row lock and
    runs outside a transaction.
  - D7b: pre-commit upload objects and RC-163 rollback objects are never removed.
  - D7c: after a folder delete or move, commit rows and history objects are unreachable.
  - D7a, the lifetime of objects named only by history, is a policy question, not a defect yet.
  - D8: `moveEntryRecursive` moves the object before the row update (`file_folder.go:805-821`). A failed update
    leaves the File naming a removed object.
  - D9: the folder dedup paths (`initSkillsFolder` `file_folder.go:221-231`; `reparentAndDeleteFolder`
    `dao/file.go:514-524`) re-parent direct non-folder children without moving their objects. Not commit-specific.
  - Fix direction: the RC-153 unit 3 design, from the enumeration's Q1-Q9 (one bucket rule for every reader and for
    history, object lifetime, move and delete ordering, recovery).
  - Fork parity (Q8, ragflow_p1 session 2026-11-16, reading `bc722ac6b`; the lab session spot-checked M5): the fork has
    the same shapes, in `api/apps/services/file_api_service.py`.
    - Move:
      - `_move_entry_recursive` (`:578-603`) moves the object with no sibling or history check, and moves it before
        `update_by_id`, with no rollback (item 3, D8).
      - A folder move inserts a new folder row and deletes the source (`:550-575`, D5).
      - Sources move one at a time with no rollback (`:614-617`, D6).
    - Delete:
      - `_delete_single_file` removes the object with no sharing check (`:346-348`, D1).
      - **Worse than the lab:** `_delete_folder_recursive` calls `remove_bucket(folder.id)` (`:444-447`). In
        single-bucket mode that removes every key under the folder prefix (`rag/utils/minio_conn.py:258-279`,
        `use_default_bucket` passes the folder id as the prefix). So history objects are destroyed, not stranded, and
        `file_commit` rows survive naming them (D7c).
    - D9: three dedup sites in `file_service.py` (`:338`, `:376`, `:415`).
    - User delete:
      - Joined tenants: `release_files_of_deleted_user_documents` (`file_service.py:704`) removes objects of Files
        that no surviving document maps, with no commit-item check (D2 class, narrower).
      - Owned tenant: no folder-bucket object removal was seen (D7b class, not exhaustive).
    - The commit writer has the same layout as the lab (`file_commit_service.py:297-313`).
  - Production data (Q7, scan by the ragflow_p1 session under `timeout`): MinIO runs in single-bucket mode with 1,093,407
    keys, 0 of them containing `.objects`. 0 Files have an `.objects/` location. The 4 `file_commit` rows are wiki
    page edits (RC-165, RC-166). No file-commit repair is needed in production.
  - Lab fixed 2026-11-17 (RC-153 unit 3, merged `dee088cc0`, deployed). In scope: D1-D6, D8, D7c, plus the F5
    writers. Not in scope: D7a (policy: history retains), D7b superseded upload objects (RC-168 item 7), D9 object
    move (RC-168 item 2). Fork steps: unit 3 design §8.
  - Production steps: none until the fork unit is designed. The fork fix follows the lab unit 3 design.
- **RC-165 (a wiki page edit commits a row naming content that was never stored; found by the ragflow_p1 session
  2026-11-16 during the RC-164 Q7 scan; the lab session confirmed it by reading `bc722ac6b`; fork code; pre-existing;
  not fixed):**
  - Where: `record_page_edit` (`api/db/services/file_commit_service.py:96-105`) catches a failed
    `storage.put(kb_id, .wiki_commits/<sha>)` with `logging.exception` only. It still returns
    `("minio", location)`, so the caller writes a commit item naming a missing object.
  - Observed: in production, the 4 wiki commit items name `(kb1, .wiki_commits/b5bea41b…)`, `obj_exist` is False for
    all 4, and there are 0 `.wiki_commits` keys anywhere.
  - Fix direction: fail the edit, or do not record the commit, when the put fails.
  - Lab: not checked (the wiki commit store `.wiki_commits` is outside the RC-153 unit 3 scope).
  - Production steps: none until fixed.
- **RC-166 (test-fixture residue in the production database, 2026-10-24; found by the ragflow_p1 session 2026-11-16,
  read-only; cause not traced):**
  - What: 4 `file_commit` rows created at 2026-10-24 18:58:16:
    - folder_id is `kb1`, with no knowledgebase row;
    - author_id is `''`, with no user row;
    - message "Regenerated by artifact compilation ";
    - their objects are missing (RC-165).
  - Reading: a test (artifact-compilation path) wrote to the production DB, with storage stubbed or failing. That is a
    test-isolation leak.
  - Fix direction: trace which test or run wrote the rows on 2026-10-24, and close the leak.
  - Production: the rows were deleted 2026-11-16 with the operator's "Proceed" (ragflow_p1 session, fork commit
    `f49881567`). All 8 rows were backed up first (`prodbug_round4_20261025/rc166_backup_20261116.json`). One
    transaction with count assertions: before (4, 4), after (0, 0).
  - Probable origin, by fixture match only: `kb1` and the same slugs appear in
    `test/unit_test/rag/advanced_rag/knowlege_compile/test_wiki_incremental.py`.
  - The test-isolation leak is still open.
  - Root cause fixed in the fork (invariant 237). The unit tree can no longer reach production: a driver refusal plus
    a peewee offline MySQL connection, and every refusal fails its test.
    - Before the fix, about 197 tests in 19 files read production: all SELECT, about 810 statements, including
      locking reads through `credit_task_chunks` and `reset_chunk_counts`. The writes behind those reads never ran,
      because the ids were fake.
    - All 19 files are ported. Full tree: 9,130 passed, 0 refusals.
    - Gaps: Redis, MinIO and the doc engines; subprocess tests; the `test/testcases` and `test/benchmark` trees; runs
      with `--confcutdir` or `--noconftest`.
- **RC-167 (OSS shared-bucket mode: content-addressed commit objects of different folders share one physical key;
  found by the RC-153 unit 3 code review r1 (astra), 2026-11-17, by reading; lab code of upstream shape; pre-existing;
  not run; not fixed):**
  - Where: with `oss.bucket` set, `internal/storage/oss.go:98-109` maps every logical bucket into one physical bucket
    without the bucket in the key. So `(F, .objects/h)` and `(G, .objects/h)` are the same object.
  - The unit 3 lifetime check (`internal/dao/file_object.go`) counts naming rows per logical bucket. Releasing F's
    last namer therefore removes bytes that G's rows still name.
  - Lab: runs MinIO, which is not affected (its single-bucket mode prefixes the logical bucket).
  - Fork: its MinIO single-bucket mode prefixes `orig_bucket` (`rag/utils/minio_conn.py:53-66`). OSS was not checked.
  - Fix direction:
    - either put the logical bucket into the OSS key, which needs a key migration for existing objects;
    - or refuse folder-bucket commits when OSS shared mode is configured.
  - Production steps: none, unless production uses OSS (it uses MinIO).
- **RC-168 (file-manager residue from the RC-153 unit 3 enumeration, design and review, 2026-11-16/17; lab code of
  upstream shape; by reading; pre-existing; not fixed):**
  1. Knowledgebase folder and File inserts take no parent lock: `newAFileFromKB`, `newAFileFromDataset`
     (`document_upload.go:292`, `dao/file.go:604`) and the repair's `moveToOwnFileRow`
     (`linked_file_repair.go:788`). A concurrent folder delete can leave orphan rows. These rows are non-LOCAL, so no
     object is involved (design R11).
  2. Folder dedup (`MergeDuplicateFolders`) re-parents direct LOCAL children without moving their objects, so they
     read a bucket that does not hold them. This is RC-164 D9, deferred in unit 3.
  3. A commit rename accepts `/` in a name. A File named `.objects/<h>` is then moved onto that key.
  4. The mover's key can exceed the 255-byte storage key limit.
  5. `CreateCommit` resets an unreadable previous `tree_state` to empty and continues (`file_commit.go`).
  6. An empty object fails `Download` (enumeration S27).
  7. Superseded pre-commit upload objects and crash leftovers are never removed (RC-164 D7b, deferred; GC needs a
     bucket-listing design).
  - Fix direction: one small unit for items 3-6. Item 1 joins the parent-lock protocol of unit 3 U8. Items 2 and 7 each
    need their own design.
  - Fork: not checked.
- **RC-169 (lab: the fork dataset create skips upstream's quota, tenant/feature and owner-grant checks; found by the
  unit 7 enumeration 2026-11-17, `audits/unit7_create_form_20261117/enumeration.md` D4; by reading; not run; not
  fixed):**
  - The fork create branch returns before the handler's billing quota check (`handler/dataset.go:254-266` against
    `:319-337`). `CreateForkDataset` runs no `CheckTenant`, no `CheckFeature("dataset", write)` and no
    `GrantResourceOwner`; upstream's create runs all three (`crud.go:85-92, 264`; `fork_routes.go:201-318`).
  - Effect: likely none in the open-source build, where these are no-ops for a policy without grants. In an `ee` build,
    a fork dataset would skip billing, feature gating and the owner grant.
  - Fix direction: the fork create calls the same checks as upstream's create, in the same order, before its own
    writes.
  - Lab fixed 2026-11-17 (unit 5, merged `7f2cdac23`, deployed). Pins C1-C4; the quota call has no open-source pin
    because billing is an `ee` stub.
  - Production: the fork is Python; its create path was not checked.
- **RC-170 (lab: the fork dataset rename does not rename the dataset folder; found by the unit 5 implementer
  2026-11-17, by reading; not run):**
  - `UpdateForkDataset` (`updateForkDatasetPass`, `updates["name"]`) renames the knowledgebase row only.
  - The next `ensureKBFolder` / `newAFileFromKB` looks the folder up by the new name and creates a second one. The old
    folder keeps the File rows.
  - Lab fixed 2026-11-17 (unit 5, merged `7f2cdac23`, deployed; live check: folder renamed in place, no second
    folder).
  - Production: the fork's rename path was not checked.
- **RC-171 (lab: file delete reads its mappings before its row transaction; found by the unit 5 implementer
  2026-11-17, by reading; residual of the unit 5 LOCAL-link fix):**
  - A link that commits between the read and the delete's row transaction leaves a mapping to the deleted File.
  - Fix direction: read the mappings under the File row lock inside the delete's transaction (RC-153 unit 3 U5 path).
  - **Lab: fixed and deployed 2026-11-27** (record `audits/rc158_171_172_tx_20261127/`, design U2, rebase prompt L83):
    the delete removes only the mappings it read (`DeleteByIDs`; `DeleteByFileID` also removed a link that committed
    during the per-document cleanup, whose document then survived unmapped), and `deleteFileRow` counts the file's
    links as the first plain read after the File lock: any → `ErrFileLinked` (`CodeConflict`), the file and the late
    link stay. Pins L1-L5, mutants killed. Known gap RC-277 (async skill-space delete). Fork: not checked.
  - **Production status: FIXED in the fork 2026-11-27** in `8d891d91b` (invariants 266-270): the file delete and the
    LOCAL link serialise on the File row. **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`).
- **RC-172 (lab: dataset delete reads its document list outside its row transaction; found by the unit 5 code review r1
  (astra) 2026-11-17, VERIFIED by reading; pre-existing; not fixed):**
  - `crud.go:516` reads the documents, then `:596-626` deletes by that list and removes the folder by name.
  - A link or upload that commits in between leaves a Document whose dataset is gone, and a File row under the deleted
    folder.
  - Fix direction: read the dataset's documents and folder children under the dataset folder lock inside the row
    transaction, in unit 3's lock order.
  - Production: the fork's dataset delete was not checked.
  - **Lab: fixed and deployed 2026-11-27** (record `audits/rc158_171_172_tx_20261127/`, design U3, rebase prompt L83):
    the row transaction locks the dataset folder rows by id first (ids read with the existing predicate before it;
    the predicate's own locking footprint is data-dependent), keeps the mapping and File steps next, then reads the
    dataset's documents `FOR UPDATE`: an id outside the snapshot → `ErrDatasetChanged` (`CodeConflict`), rolled back.
    Row-transaction errors keep their cause (`%w`), so a lock conflict answers `CodeConflict`. An upload in flight
    now makes the delete refuse (it used to orphan the uploaded document); one started after the locking read waits
    and rolls back on the gone knowledgebase (MySQL pin). Accepted inverses: `apply_parser_config`, dataset rename,
    fork update, and the admin user delete (sol r2 R2-4). Residual: a rename between the name lookup and the
    transaction leaves the renamed folder unlocked (RC-148's folder identity).
  - **Residual (open, Low):** the refusal comes after the pre-transaction cleanup (purge, objects, `RemoveBucket` of
    the whole bucket, engine data of the snapshot documents, vision drop), so a refused delete leaves the dataset
    listed but hollowed, and the late document's row without its object (its chunks stay). A repeat delete finishes it.
  - **Production status: FIXED in the fork 2026-11-27** in `8d891d91b` (invariants 266-270): an upload writes the
    document, the counter, the File and the mapping in one transaction; the dataset delete locks the kb row and
    refuses when a document is present. **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`). Recorded gaps:
    - G-1 (dataset names unique only by an unlocked check): **FIXED** at `885f5be66` (invariant 287, record
      `rc172_g1_dataset_name_unique_20261128.md`; **DEPLOYED 2026-11-28**, batch 2). Create and rename lock the tenant
      row `FOR UPDATE`, check after the lock and write in the same transaction; the own row is excluded by id (a
      rename Cafe to Café was refused before). Recorded gap: a rename duplicate that appears inside the window is
      refused after the pagerank and vision store steps ran (the class of RC-126 G-2).
    - G-2 (open): an upload committed and parsed during the index drop leaves the dataset kept but its chunks gone.
    - G-4 (half closed): the folder-recreation half is closed by RC-126 G-3 (`885f5be66`, invariant 288, deployed
      2026-11-28); the other half stays open.
    Before the fix that window orphaned the late document under a deleted dataset. Fix direction (design needed): take
    the document snapshot under the row locks before the irreversible cleanup, or make the cleanup per locked document.
- **RC-277 (lab, pre-existing, Low, candidate: the async skill-space delete marks the space deleted after two failed
  folder deletes, whatever the error; found 2026-11-27 by the RC-171/172 plan review sol r1 F5):**
  - Where: `internal/service/skill_space.go:603-611`: `DeleteFiles` fails twice (any error, including
    `ErrFolderNotEmpty`, `ErrFileLinked` or a lock conflict), the space is still marked deleted and its folder rows
    and objects stay.
  - Fix direction: keep the space in the deleting state on a retryable error (conflict class), as the `actingUserID`
    branch above it already does; a repeat delete re-drives the cleanup.
  - Production status: not applicable (Go lab path). Lab: fixed 2026-11-27, merged `bb2d5cfbf` (branch
    `lab/rc277-fix`: `682d9b2f3`, `fcb3e5bcf`, `5878c57a6`); deployed 2026-11-28 09:02Z (binary `06dbb076`). A folder delete that
    fails twice, or a panic in the cleanup, leaves the space at "2" whatever the error (class-free on purpose: a space
    at "0" has no re-drive). A repeat `DELETE /spaces/:id`, or a same-name create by a caller who may delete the space,
    re-drives the cleanup; that create is refused and names the id (no id for a caller without delete). One cleanup
    per space runs at a time in a process (`spaceCleanupRunning` claim); the lab runs one api process. Pins
    `internal/service/skill_space_delete_retry_test.go` (14 cells), 10 mutants killed. Reviews: astra r1 SHIP WITH
    FIXES (F1 same-name create stranded the name after a transient failure, a regression of the first commit; F2 panic
    recovery marked deleted; F3 concurrent cleanups), all folded; astra r2 SHIP.
    - Residual (not defects): a re-drive launched while a cleanup runs is dropped (the next request re-drives); a
      permanent `DeleteFiles` error strands the name at "2" until the cause is fixed; a failed index drop still ends at
      deleted (pre-existing); with more than one api process two cleanups of one space could still run, and the later
      one's `DeletePermanentByName` (`dao/skill_space.go:130`) would hard-delete the row the earlier one set to "0"
      (no functional harm found; fix direction: a claim on the row).
- **RC-173 (production venv carries dependency drift that `uv sync` would disturb; reported by the ragflow_p1 session
  during the U0a deploy, 2026-11-17; fork environment; pre-existing; not fixed):**
  - The production venv is the bind-mounted `/ragflow-src/.venv`. It holds a hand-placed cp39 xgboost 1.6.0 wheel that
    `uv sync` would rebuild, so U0a was applied with `uv pip install --no-deps` of the four locked versions.
  - `uv pip check` reports 4 incompatibilities, all present before U0a:
    - the xgboost platform tag;
    - infinity-emb requires numpy<2;
    - infinity-sdk requires numpy<2;
    - moodlepy's attrs bound.
  - Effect: the venv is not reproducible from `uv.lock`, and a routine `uv sync` would change xgboost. Under the operator's
    no-deprecated-modules rule, each of these is a migration candidate: drop or replace the package, or move to a
    supported version.
  - Fix direction: an enumeration of the four packages (who imports them, whether the import is live, a supported
    replacement), then one lock change so that `uv sync` reproduces the venv.
  - Lab: the lab runtime was provisioned from a copy of production's packages. Not checked for the same four.
- U0a (colpali design §8 Track A): deployed in production 2026-11-17 12:44Z (fork `7d4af3d86`, invariant 236, operator
  OK). Before and after: docling markdown md5 identical on 4 PDFs; 104 consumer tests with the same pass/fail set. No
  fork `snapshot_download` passes `revision=`. `jina-hf-runtime` is unchanged and waits for U0b.
- **RC-174 (lab: Dify retrieval answers a mixed fork and upstream dataset selection with HTTP 500; found by the unit 7
  design 2026-11-17, by reading; not run):** `dify_retrieval_handler.go:274`. Fix direction: refuse a mixed selection
  by name, with a 4xx, as the other routes do (unit 7 Q9 keeps mixed selections refused).
  - Lab: fixed 2026-11-27/28, merged `f9017b637` (branch `lab/rc174-fix`: `fa1b4272f`, `dec63a8f5`, `9e78a9e32`); deployed
    2026-11-28 09:02Z (binary `06dbb076`, web `dist-5fac413c6`). The Dify route answers a mixed classification 400 / `CodeDataError` with
    `dao.ErrForkMixedRetrieval`, and `dao.ErrForkRetrieval` (fork dataset, query workers off, also from the adapter)
    400 instead of 500. Pins in `internal/handler/dify_retrieval_fork_test.go`. Production: not applicable (Go path).
- **RC-175 (lab: dialog and search-app saves accept a mixed fork and upstream dataset set and fail only at question time;
  found by the unit 7 design 2026-11-17, by reading):** Fix direction: validate the dataset kinds when saving, using
  the same rule as the question-time refusal. It becomes reachable only once unit 7 lets upstream datasets exist.
  - Lab: fixed 2026-11-27/28 with RC-174 (merged `f9017b637`); deployed 2026-11-28 (live check: an unknown id is refused, a rename
    with an empty config saves). `forkprofile.RefuseMixed` refuses a
    mixed set on chat create, PUT and PATCH and on the search-app update, after the per-dataset access checks and
    only for submitted ids; a stored mixed set stays editable and still fails at question time. The search-app update
    now checks `OperationUse` on every submitted id (an unknown id is refused like an inaccessible one, one answer),
    normalises checker errors as the chat validators do, and stores the ids trimmed (the shared Ask route's exact-id
    lookup failed on untrimmed ids). The web list rename (`web/src/pages/next-searches/hooks.ts`) sends an empty
    `search_config`, so a stale dataset id cannot refuse a rename. Pins `internal/handler/fork_mixed_save_test.go`; 16
    mutants killed. Reviews: sol r1 SHIP WITH FIXES (folded), r2 SHIP WITH FIXES (both fixed by the main session, cap
    reached). Residual: the save refusal is named `fork_profile_mixed`, question time `fork_profile` /
    `dataset_id_spelling`; a single id matching only under collation says "cannot mix".
- **RC-176 (fork: every file commit that contains a delete fails with AttributeError; ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed); not fixed):** the
  delete path sets `File.status`, a field the fork's File model does not have. It raises after any earlier puts, so
  those objects are orphaned. Reproduced on a standalone peewee model, not on the real path. The fork's unit test
  passes only because its stub model has `status`. This contradicts the RC-149 note "soft-deletes the live row".
- **RC-177 (fork, production: owned-tenant user delete is broken in single-bucket mode; ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed); not fixed):**
  `user_account_service.delete_user_data` calls `bucket_exists`, which raises TypeError in single-bucket mode (shown
  with a fake connection). It also never removes folder objects or commit rows. This affects production user delete
  today. Fix direction: in the fork's RC-152 user-delete unit.
- **RC-178 (fork: a dataset-route commit stores into the dataset bucket, so the File's reads miss; ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed)):**
  `POST /datasets/<kb>/commits` puts `.objects/*` into the dataset bucket. In the lab, unit 1's G5 refuses
  knowledgebase targets.
- **RC-179 (fork: MinIO put, rm, remove_bucket and move never raise; ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed)):** failures are swallowed, so release and
  compensation must verify with `obj_exist`. This is a cross-cutting precondition for the fork's port of RC-153 unit 3.
- **RC-180 (fork: a folder move onto a same-named non-folder File merges the folder's children under that File;
  ragflow_p1 session's fork RC-153/164 enumeration (`ragflow_p1/docs/develop/audits/rc153_fork_20261117/enumeration.md`, at `7d4af3d86`, 2026-11-17; not yet reviewed)):** the merge lookup has no type filter.
- Fork note (X2, UNVERIFIED): `scripts/storage_artifact_gc.py --apply` may treat document source objects and
  `.wiki_commits` objects as orphans; its filter was not traced. The standing rule never to run it with `--apply`
  holds.
- **RC-181 (lab/upstream: compile `SearchSimilar` sends `min_score`, which no engine reads, so KNN eligibility there is
  enforced nowhere; found by the unit 7 C0 enumeration 2026-11-17, `reader.go:544`):** upstream PR candidate.
- **RC-182 (lab/upstream: the `list_chunks` deep read needs a regexp engine even for a match-all listing; unit 7 C0,
  `grep_service.go:64-79`):** unit 7 fixes it generally in `ListByDocIDs`.
- **RC-183 (lab/upstream: the Go tree has no writer of `parser_config.field_map`, so the Go table pipeline gives no
  text-to-SQL on any engine; unit 7 C0, reader `dao/kb.go:483-500`):** a parity gap against the fork's Python table
  chunker. It needs a design.
  - Lab (2026-11-28): design v2 `docs/develop/audits/rc183_field_map_20261127/design.md` (`98d0210ae`; v1 sol plan
    review REVISE F1-F10). v2 sol r2 (2026-11-28, `audits/rc183_field_map_20261127/review_sol_r2.md`): REVISE; F1, F7,
    F9, F10 resolved, F4 not resolved, the rest partial. High: R2-1 the holder rule keys on a `document.run` the Go
    tree lacks (run = latest `ingestion_task`) and on `parser_id = table` (canvas documents have `parser_id ""`);
    R2-2 connector rebuild does not stop a running parse, so a merge after the reset rewrites a map with no holder.
    Review cap reached. Operator 2026-11-29: PARKED (no lab reach); R2-1..R2-8 are binding on any v3. The gap is wider than the writer: the Go table
    pipeline stores no row data. Fix = row data + `field_map` merge under the knowledgebase row lock after the index
    write + carry on every dataset config writer + holder-based reset (DONE/RUNNING table documents, aligned with fork
    RC-280) in every output remover, behind an explicit text-to-SQL capability (Elasticsearch, Infinity,
    OceanBase/seekdb). No reach in the deployed lab (qdrant). Not implemented.
- **RC-184 (lab: engines may disagree on the dense score scale; unit 7 design v3, UNVERIFIED):** Qdrant and OceanBase
  return raw cosine. If Elasticsearch returns `(1+cos)/2` (recalled, not checked), the fixed thresholds (e.g.
  navigation merge 0.80) mean different things per engine. Fix direction: one documented check of Elasticsearch's
  scale, then one convention.
  - Update 2026-11-17: the unit 7 sol review confirmed from Elastic's documentation that Elasticsearch rescales cosine
    to `(1+cos)/2`. Not measured in the lab. The lab ChunkStore uses raw cosine (unit 7 design U6).
- **RC-186 (lab/upstream: `QueryBuilder.Question`'s Chinese branch writes term weights with `%v`, so a weight below
  1e-4 prints as an exponent boost such as `9e-05`; found by the unit 7 C2 implementer 2026-11-17, by reading):**
  Lucene's `query_string` NUMBER grammar (`digits[.digits]`, recalled, not checked) may refuse that boost on
  Elasticsearch. The lab's Qdrant ChunkStore accepts exponent boosts (coordinator decision). Fix direction: format
  weights with a fixed-point verb in `query_builder.go`; this is an upstream PR candidate.
- **RC-187 (upstream web, pre-existing: `useUpdateKnowledge` puts the global `window.name` in its body; found by the
  unit 7 enumeration (D5) and code review 2026-11-17):** `web/src/hooks/use-knowledge-request.ts:385` (upstream v1.0.0,
  restored byte-identical in the lab) uses `name` without destructuring it. It is harmless today, because every caller
  passes `name` and the later spread overrides it. Fix direction: destructure `name`; this is an upstream PR candidate.
- **RC-188 (lab web: three Jest suites fail on the lab branch independent of unit 7; found by the unit 7 G1 run
  2026-11-17):**
  - `src/pages/dataset/components/metedata/hooks/__tests__/use-manage-values-modal.test.ts`: Babel type-import
    transform error.
  - `src/pages/dataset/setting/index.test.tsx`: the suite fails to run (i18next init).
  - `src/pages/dataset/dataset/change-parser-dialog.test.tsx`: one `parser_config` assertion.
  - They fail the same way on branches without unit 7's web changes. Their last changes came from upstream merges
    (`eb7b95f5f`, `0aef34f67`). Fix direction: one small web unit.
  - **Status: fixed in the lab (test-only), merged `ea83083f8` 2026-11-17; not a production defect.** Causes:
    - upstream test drift: #21606 (`77b81f2a3`) moved the apply dialog to `ConfirmDeleteDialog`, and `2d82fe3a1`
      moved the version list to `use-pipeline-version-request`. Neither updated these tests, and upstream `main`
      (2026-11-13) carries the same stale tests;
    - the fork's dataset-detail lookup in `DatasetSetting` pulled `locales/config` into the settings suite;
    - esbuild-jest's babel pass rejects an imported binding used in type annotations.
  - Fix: mocks aligned; the dialog tests pin the current `ConfirmDeleteDialog`: No before Yes, initial focus on No,
    X as No, one apply and no cancel while applying. Sol r1 PASS WITH FIXES, folded. Six mutants killed.
  - Remaining: RC-191 (Escape) and RC-192 (11 environment-dependent suites).
- **RC-191 (lab web, from upstream #21606: Escape no longer dismisses the "apply parser settings" dialog; found
  2026-11-17 while fixing RC-188):** `ApplyParserConfigDialog` passes no `onOpenChange` to `ConfirmDeleteDialog`, so
  Radix's Escape close is dropped and the dialog stays open. The X and No buttons work. Before #21606, Escape counted
  as No.
  - **Status: fixed in the lab, merged `2abf7a4ef` 2026-11-18 (sol SHIP); not a production defect.** ragflow_p1's
    `web/src` has no apply-parser-settings dialog.
  - Fix:
    - every Radix close (`onOpenChange(false)`) maps to `handleCancel`;
    - Yes calls `preventDefault()` on its click, so Radix does not close the dialog. A pending apply is not
      cancelled, and a failed apply stays visible for a retry.
  - Pins in `web/src/pages/dataset/setting/index.test.tsx`:
    - Escape counts as No;
    - Escape after a failure counts as No and clears the error;
    - Escape is a no-op while applying.
  - Four mutants killed: no `onOpenChange`, no `preventDefault`, cancel without the `isPending` guard, cancel without
    `reset()`.
- **RC-192 (lab web: 11 Jest suites fail in the lab's node 24 + shared `node_modules` environment; found 2026-11-17
  during RC-188):**
  - Suites: chat, file-util (jsdom `Blob.arrayBuffer` missing), version-dialog, pipeline-connection,
    highlight-markdown, local-llm-configs, switch-fom-field, title-input, compilation-templates utils,
    parser-config-validation and source-locate.
  - They fail identically on a clean unit 7 tree, so they predate RC-188.
  - The unit 7 G1 run reported only RC-188's three suites. Correction 2026-11-18: G1 was the wire-goldens unit
    (`audits/unit7_create_form_20261117/design.md`), and it ran its own suites, not the full web suite. Its
    environment does not differ; the triage found 0 ENV causes.
  - **Triage 2026-11-18 (`audits/rc192_web_jest_20261118/units.md`, sol PASS WITH FIXES, folded): the environment
    hypothesis is refuted.**
    - 29 tests: 13 FORK-LOST, 16 TEST-DRIFT, 0 ENV.
    - FORK-LOST means ragflow_p1 fixed the source, test or harness and the lab carries upstream's version: chat.ts
      `preprocessLaTeX` (fork `4c682b97c`), the file-util test with the `jest-setup.ts` Blob polyfill, and the
      highlight-markdown DOMPurify pass (RC-202).
    - TEST-DRIFT means upstream changed behaviour deliberately and the test is stale.
    - Not a production defect. Upstream CI does not run web Jest.
    - Fix: units A (tests), B (chat.ts back to the fork behaviour) and C (RC-202).
  - **Status: fixed in the lab 2026-11-18.** Unit A merged `e4a03174b`; units B and C merged `284c07a14`.
    - Reviews: sol, unit A SHIP WITH FIXES (F1, the moved `sortSectionNames` test, folded); unit B SHIP; unit C SHIP
      WITH FIXES (replay loads the real allow-list, folded).
    - Full web Jest on the merged tree: 217/217 suites, 1606/1606 tests (`jest_after_summary.txt`).
    - Rebase prompt L67 and L68. Follow-ups: RC-206 (transformer), RC-201, RC-203, RC-204, RC-207, RC-208.
- **RC-201 (prod + lab web: inner LaTeX commands stay double-escaped; found 2026-11-18 during the RC-192 triage):**
  - `preprocessLaTeX` collapses doubled backslashes only before the delimiters.
  - A model answer `\\(\\Delta = b^2\\)` becomes `$\\Delta = b^2$`, which KaTeX renders as a row break followed by
    "Delta".
  - Same in ragflow_p1 (`web/src/utils/chat.ts`, generic de-escape at :79) and in the lab.
  - A related defect shared by both: `\\[2pt]` (a row break with spacing) collapses to `\[2pt]`.
  - **Lab: fixed and deployed 2026-11-19** (merge `c91758fe2`, rebase prompt L67 amended, record
    `audits/rc201_latex_20261119/`):
    - The global collapse is gone. The delimiter regexes capture the opening backslash run (n), and
      `unescapeEquation` divides the inner runs by n only when n ≥ 2, every inner run is a multiple of n and some run
      precedes a two-letter command name. In block math a run of exactly n before whitespace or `[` stays a row break.
    - Design and diff reviewed by sol (SHIP WITH FIXES, folded; then SHIP). 18 pins, 8/8 mutants killed; full web
      Jest 218/218 suites, 1632 tests.
    - KaTeX render replay through the real pipeline: before 6/8 shapes wrong, after 0/8. Browser check at `:13000`
      through the stub chat: 0 KaTeX errors, Δ rendered, aligned and matrix 2 rows each.
    - Accepted residual (pinned): a row break directly before a multi-letter token in a fully doubled formula
      (`\\[ a \\xy \\]`) is read as a command. Gaps with the same output as before: a doubled formula with only
      control symbols (`\\(\\{x\\}\\)`), and an opener run that differs from the body's doubling.
  - **Production steps:** port `preprocessLaTeX`, `unescapeEquation` and the `preprocessLaTeX` pins from the lab's
    `web/src/utils/chat.ts` and `chat.test.ts` (merge `c91758fe2`) into `ragflow_p1/web/src/utils/chat.ts`; the
    function there is the same fork form (`4c682b97c`). Production status (2026-11-19): **fixed in code, fork
    `91a3ad1de` (invariant 244), NOT deployed** (web/dist not rebuilt; needs the operator's OK). Prod's `chat.ts`
    region is byte-identical to lab `c91758fe2`; pins P2–P17; full web Jest 635/635.
  - **Production status: deployed 2026-11-19** (operator OK; deploy record fork `3683072f4`, reported by the ragflow_p1
    session). The gate's frontend build wrote `web/dist` at 12:09:46Z; the served `chunk/js/navigate-hooks-*.js`
    carries the new `(\\+)\[([\s\S]*?)\\+\]` regex and not the old `\\{2,}(` collapse. `verify_vision_rebase.sh` EXIT=0
    (invariant 244 block included). Not checked live in a browser.
- **RC-202 (lab web: highlight-markdown lost the fork's DOMPurify pass; found 2026-11-18 during the RC-192 triage):**
  - ragflow_p1 restored `DOMPurify.sanitize` after `preprocessLaTeX` on top of upstream #16449 (`ca17808f1`), which
    had removed it while keeping `rehypeRaw`. The lab's `web/src/components/highlight-markdown/index.tsx` carries
    upstream's version without it. The rehype tree sanitizer is still in place, so no live XSS is shown.
  - The test's XSS pins fail without the pass.
  - Sibling sweep: no other lab render sink lost a DOMPurify pass (`units.md`, "Checks").
  - **Resolution 2026-11-18: the pass is NOT restored.** This is a deliberate deviation from ragflow_p1 (rebase
    prompt L68).
    - ragflow_p1 restored the pass on 2026-07-27 (`bd14c4698`). Upstream's tree sanitizer (`c7f22d49c`,
      GHSA-jv5f-3mqh-cxwf) arrived on 2026-08-20 and closes the same gap.
    - Running the real lab pipeline without the pass (`audits/rc192_web_jest_20261118/pipeline_replay.mjs`) gives
      0 surviving payloads, raw or entity-encoded, and keeps code-fence text.
    - The string pass strips HTML inside code fences (RC-205).
    - Unit C re-pinned the test: plugin order, code text unchanged, entities decoded.
  - Gap: no Jest suite executes the real rehype-sanitize allow-list, because react-markdown is ESM-only and every
    suite mocks it. The replay script is the executable check.
- **RC-205 (prod web: the embed dialog's code snippet renders empty; found 2026-11-18 during RC-192 unit C):**
  - ragflow_p1's `HighLightMarkdown` (`web/src/components/highlight-markdown/index.tsx`, `bd14c4698`) runs
    `DOMPurify.sanitize` on the markdown string after `preprocessLaTeX`. The pass removes HTML elements wherever
    they appear in the text, including inside code fences and inline code.
  - `web/src/pages/next-search/embed-app-modal.tsx:75-81,129` renders the "embed into site" snippet, a fenced
    `<iframe …></iframe>` block, through `HighLightMarkdown`. DOMPurify turns it into an empty fence
    (```` ```html\n\n``` ````).
  - Inline code also loses generic types (`a < b && <T>(y)` becomes `a &lt; b &amp;&amp; (y)`).
  - The other `HighLightMarkdown` callers (the agent log and webhook timelines, `PromptDialog`) can show the same
    loss for code that contains HTML.
  - Evidence: replayed at string level with jsdom and DOMPurify
    (`audits/rc192_web_jest_20261118/dompurify_string_replay.cjs` and `.out`; usage
    `node dompurify_string_replay.cjs <web/node_modules>`). Not observed in a browser.
  - Prod fix steps: remove the string pass. Upstream's tree sanitizer (`RehypeSanitizeAssistantMarkdown` after
    `rehypeRaw`, already present in prod) covers the payloads. Port the lab's unit C pins and run
    `pipeline_replay.mjs` against prod's `node_modules` before removing the pass.
  - Lab: not affected (unit C).
- **RC-206 (lab web harness: `jest-esbuild-transformer.cjs` sends unrelated files to babel; found 2026-11-18 by sol
  during RC-192 unit A):**
  - `web/jest-esbuild-transformer.cjs:22` routes every file whose text contains `ock(` through esbuild-jest's babel
    path. That includes ordinary calls such as `setCurrentBlock(` and `setCodeBlock(` in
    `src/lib/editor/plugins/floating-selection-toolbar.tsx:68,386,392`.
  - Babel then rejects an `import type` binding used in an annotation, so any suite whose imports reach that file
    fails to run.
  - RC-192 unit A worked around it in `parser-config-validation.test.ts` by mocking `@/components/markdown-editor`.
  - ragflow_p1 already has the fix: its transformer (`HEAD:web/jest-esbuild-transformer.cjs:21`) uses babel only
    for files that contain `jest.mock(`, with its own config (jest-hoist and preset-typescript). A fork fix that
    never reached the lab.
  - Not a production defect.
  - **Fixed in the lab 2026-11-18** (`audits/rc206_jest_transformer_20261118/`, rebase prompt L70):
    - ragflow_p1's transformer is ported. `parser-config-validation.test.ts` now mocks only `mermaid`; it fails
      under the old transformer with the `HeadingTagType` error and passes under the new one.
    - The full web Jest suite stays green (217/217 suites, 1606 tests, `--no-cache`).
    - A probe showed that the "no imported types in annotations" rationale in comments of 16 lab test files no
      longer holds. Those comments were removed (the jest-hoist `mock`-prefix rule stays); the workaround code (local types, `any`, `createElement`) stays.
    - Lab unit 2 (same day, operator: "if something has no use, it goes"; evidence README "Unit 2"):
      `esbuild-jest` is removed and the transformer's requires are declared. The lockfile is now `dd5208c0…`
      (147 packages removed, nothing else changed); the install is `deps-dd5208c0`.
    - The latent gaps found by sol (F2–F4) are fixed in the lab, with 9 pins
      (`web/jest-esbuild-transformer.test.ts`; 4 fail before the fix): `.ts` with JSX plus `jest.mock(`, files that
      only call `jest.unmock`, bare class fields, `.js` value imports, and generic or split `jest.mock` calls. Full
      suite 218/218. Review r2: sol, SHIP WITH FIXES, all folded.
    - Production status: the same F2–F4 gaps are latent in ragflow_p1's transformer, and `esbuild-jest` is still
      declared there. Open; test tooling only.
- **RC-207 (upstream web, prod + lab, low: the markdown allow-list keeps any `className`; found 2026-11-18 by sol
  during RC-192 unit C):**
  - `MarkdownSanitizeSchema` (`web/src/constants/markdown-rehype-plugins.ts:29` in the lab; the same upstream file
    in ragflow_p1, which also has `c7f22d49c`) allows `className` on every tag.
  - Model or prompt text such as `<div class="fixed inset-0 z-50 bg-white">…</div>` survives as a full-screen
    overlay: UI redressing, not script execution.
  - ragflow_p1's DOMPurify string pass keeps `class` too, so it does not help either.
  - Evidence: replayed through the real pipeline by the reviewer. Not observed in a browser.
  - Fix direction: restrict `className` to the classes the renderers need. An upstream PR candidate.
  - **Lab: fixed and deployed 2026-11-19** (merge `26f6b8fcf`, lab web `dist-26f6b8fcf`, record
    `audits/web_upstream_small_20261119/`): the wildcard is gone; `details` allows `think`|`retrieving`; the default
    `language-*` on `code` covers fences and rehype-katex (`math-*` proved unnecessary by replay). Replay: 9 legitimate
    shapes byte-identical, 4 attack shapes stripped. Sol SHIP.
  - Production steps: ragflow_p1 has the same upstream schema (`c7f22d49c`); apply the same `attributes` change and
    the replay. Production status: open.
  - **Production status: ported in code 2026-11-19, NOT deployed** (fork `91cb0cd9b`, invariant 248 with RC-208; record
    `audits/prodbug_round4_20261025/web_ports_20261119/`; reported by the ragflow_p1 session): `markdown-rehype-plugins.ts`
    and its 2 pin files byte-identical to lab `26f6b8fcf`; the RC-203/204 hunks not ported. Replays on prod's tree as
    in the lab: classname BAD=0, RC-226 replay BAD=0/23. Web Jest 109 suites / 685 tests; 5/5 mutants killed. Live
    after the web/dist rebuild, which waits for the operator's OK.
  - **Production status: DEPLOYED 2026-11-20** (reported by the ragflow_p1 session; record prod `b4020531b`): web/dist
    rebuilt from `91cb0cd9b` in `ragflow_test` with the operator's OK (`npm run build` EXIT=0, `dist/index.html`
    07:48:32Z, no restart). Evidence: served index md5 equals dist; the bundle carries the `"think","retrieving"`
    className list. No browser check.
  - **Browser check 2026-11-20: PASS** (operator, after the 13:05Z build; record fork `88a6bade5`): the chat thinking
    block still renders as its styled block.
- **RC-208 (upstream web, prod + lab, low: inline `data:` images never show in `HighLightMarkdown`; found 2026-11-18
  by sol during RC-192 unit C):**
  - The allow-list adds `data` to `protocols.src` for inline images. react-markdown's `defaultUrlTransform` empties
    `data:` URLs before that matters.
  - `SafeImg` then rejects the empty `src`. Reading its code suggests the tag renders as literal text; not rendered.
  - Safe, but it contradicts the schema comment.
  - Evidence: URL stripping verified by replay; the literal-text rendering is suspected.
  - Fix direction: a `urlTransform` that allows `data:image/*` on `img` only.
  - **Lab: fixed and deployed 2026-11-19** (merge `26f6b8fcf`): one `assistantUrlTransform` next to the allow-list
    keeps `data:image/(png|jpe?g|gif|webp|svg+xml);base64,` on `img src` only (upstream #15212's pattern, which only
    `next-markdown-content` had inline; that copy is removed) and is wired into all 5 assistant renderers. Replay: 2 of
    2 data images kept (0 before), 4 unsafe shapes stripped. Sol SHIP.
  - Production steps: the same transform and wiring in ragflow_p1's renderers. Production status: open.
  - **Production status: ported in code 2026-11-19, NOT deployed** (fork `91cb0cd9b`, with RC-207; reported by the
    ragflow_p1 session): the transform wired by hand into prod's 5 renderers; data_img replay BAD=0/6. Live after the
    web/dist rebuild (operator OK pending).
  - **Production status: DEPLOYED 2026-11-20** with RC-207 (same rebuild, record prod `b4020531b`); the bundle carries
    the `data:image` pattern. No browser check.
  - Browser check 2026-11-20 (record fork `88a6bade5`): skipped by the operator; the replay covers it.
- **RC-209 (fork, pre-existing: the OpenAI-compatible SSE adapter drops decorate-time notices; found by sol (r1 F12)
  during RC-144; reported by the ragflow_p1 session 2026-11-18):**
  - Where: `api/apps/restful_apis/openai_api.py:150-202`.
  - Bug: the adapter never sends the final decorated answer as `delta.content`. That answer appears only as
    `final_content`, and only when references are requested.
  - Failure scenario: with references off, every decorate-time notice is lost. That covers the faithfulness notice,
    the unit suffix, and now `repetition_stopped`. Deltas already sent cannot be retracted.
  - Production status: open.
  - **Production status: fixed in code 2026-11-20, NOT live** (fork `b3b6e1438`, invariant 250, design
    `audits/prodbug_round4_20261025/design_RC209.md`; reported by the ragflow_p1 session). Needs a `ragflow_test`
    restart; the operator has not approved one. `decorate_answer(streaming_final=True)` collects the exact text it
    appends after the streamed body (faithfulness notice, unit suffix, repetition notice, invalid-key hint) into a new
    final-event key `answer_tail`. `_stream_chat_completion_sse` sends it as one `delta.content` chunk with
    references on or off and counts it in `completion_tokens`; it still never re-emits the final answer (#15286).
    The returned `answer` is byte-identical; web, SDK, `/v1` and iframe consumers ignore the key. Review facts: the
    faithfulness notice does not depend on `quote`; the unit suffix never reaches the `streaming_final` path
    (`unanswered_units` is written only by the direct-final path, `dialog_service` :3300, and the non-stream windows,
    :4248). Reviews Grok `grok-4.7` read-only: design r1 APPROVE WITH CHANGES (pins only, applied), diff r1 SHIP.
    Pins `test_rc209_answer_tail.py` (P1, P3-P7) and the RC-209 cells of `test_openai_stream_no_duplicate.py`
    (A1-A4, refs off and on); 5 mutants killed; surrounding run 286 passed in `ragflow_test`.
  - **Production status: DEPLOYED 2026-11-20** (reported by the ragflow_p1 session; record fork `5016469c8`): operator
    OK, `docker restart ragflow_test` 14:43:16Z, healthz 200 at 14:43:42Z; server plus common, graphrag and
    visual_graph executors one each (visual_graph restarted). Container md5 of `dialog_service.py` and
    `openai_api.py` equal the repo; log 0 ERROR. Smoke on `/api/v1/openai/<TCM Test>/chat/completions` (stream,
    references off): HTTP 200, no duplicate content, `[DONE]`. Answer content not checked live: OpenRouter credits
    exhausted (402 QUOTA_EXCEEDED on answer and faithfulness calls), so `answer_tail` is verified by pins and mutants
    only.
  - **Live smoke PASS 2026-11-20** (reported by the ragflow_p1 session, after the operator topped up OpenRouter):
    the same route, streamed, references off. HTTP 200, 7,882 chars, 0 error envelopes, body head present once,
    `[DONE]`, 3,973 completion tokens. No notice fired, so `answer_tail` content is still verified by pins only. The
    answer's tail showed RC-232.
  - **Lab: DEPLOYED 2026-11-21** (merge `b20c44085`; both files vendored at fork `606afdaa5` with both pin files,
    rebase prompt L79; record `audits/rc209_232a_vendor_20261121/`). Lab reach: Go owns the OpenAI route and refuses
    fork chats, so the vendored `openai_api.py` runs only in its pins; a streaming final on the fork route may carry
    `answer_tail`, which Go relays opaquely. Not observed live (the stub chat answers on the suppressed-stream path,
    which sets no tail by design). Residual R1 is RC-230.
- **RC-230 (fork, pre-existing, Low-Medium: an OpenAI-compatible stream client never sees a body rewrite made after
  the deltas were sent; residual R1 of RC-209, found 2026-11-20 by the ragflow_p1 session):**
  - Where: `api/apps/restful_apis/openai_api.py` together with `decorate_answer`'s body rewrites after streaming.
  - Bug: with references off, dedupe, the runaway trim, alias annotation, markdown normalisation and the opt-in
    faithfulness revision (`llm_setting.answer_revision_enabled`) change the final answer after its deltas went
    out. Sent deltas cannot be retracted, and `final_content` exists only with references on.
  - Failure scenario: with `answer_revision_enabled`, the stream client receives the unrevised answer with no
    notice, while the web client shows the revised one.
  - Fix direction (needs its own design): suppress the live stream (finished-events shape) when revision is enabled.
  - Production status: **FIXED and LIVE 2026-11-22**, fork `ef1a26db7`, invariant 253 (U1-U3, D-1 (a)).
    - `ragflow_test` was restarted at 13:06Z on the operator's OK. The container's md5 equals the repo's; healthz 200;
      the executors run.
    - A read-only smoke shows the U2 disjunct in the live `async_chat`. Revision is on for 0 of 22 dialogs, so no live
      stream changes today.
    - Prod record: commit `3ff091a9c` (prod message).
  - Lab: FIXED and DEPLOYED 2026-11-22 (see the "Lab vendored" line below).
  - Ownership (confirmed by the operator 2026-11-21, prod message): prod writes the design (`openai_api.py`,
    `decorate_answer`), because the fix sits in prod code. Prod sends the design to the lab for review, and the lab
    vendors the fix. It is queued after RC-231.
  - Status 2026-11-22: prod design r1, awaiting the operator (prod message). File: ragflow_p1
    `docs/develop/audits/prodbug_round4_20261025/design_RC230.md` (fork `1ddafe1b7`, design only); sol r1 APPROVE WITH
    CHANGES, all 10 findings applied.
    - Only one cell lets a revision reach a live stream: stream, final answer not multimodal, faithfulness check on,
      revision on.
    - U1: `answer_revision_enabled` moves into `VisionToggleState`, read with `_coerce_bool`. This changes the
      behaviour for `"false"` and an integer `1`.
    - U2: a second disjunct on `suppress_stream_for_verifier` (faithfulness check and revision both on), so the turn
      takes the finished-events shape for every stream consumer.
    - U3: `_finished_answer_events` speaks `revised_answer`.
    - D-1 (operator): recommended (a), accept strip, alias, dedupe and markdown as a documented wire limitation.
    - Lab: vendor `dialog_service.py` and `vision_toggles.py` (`openai_api.py` only under D-1 (b)). Invariant 253 is
      planned.
  - Status 2026-11-22 (later): **approved, implementation next** (prod message). The operator approved U1-U3, and
    D-1 is (a): the strip, alias, dedupe and markdown rewrites are a documented wire limitation, and `openai_api.py`
    stays unchanged. Recorded in fork `0720e6576`. Prod implements in its next session.
  - Lab review r1 (2026-11-22, sent to prod; no findings against the design):
    - The vendored `dialog_service.py`, `vision_toggles.py`, `llm_service.py` and `openai_api.py` are byte-identical
      to prod at `ffb3a2d4f`, the commit the design was read at.
    - In the lab, the vendored `async_chat` serves fork dialogs only through chat REST session completions. That route
      runs the sidecar copy of the route, `run_turn` (`canonical_answer.py:637-664`, legacy and non-legacy), and Go
      `forkRelay` relays it. The OpenAI route, the bot/iframe and channels refuse fork dialogs
      (`chat_pipeline.go:280-296`, `bot_completion.go:318-331`, `chat_channel.go:362`). The adapter cell of RC-230
      therefore does not exist in the lab. U2's suppressed shape [delta, final] goes through both `run_turn` branches.
    - The lab web has no control for `answer_revision_enabled`. The key is pinned as API-only
      (`chat-settings-save.test.tsx:148, :278`). No lab golden or harness sets it, and the chat stub serves stream and
      non-stream bodies alike (`chat_stub.py:458-464`), so no lab pin moves.
    - Lab vendoring: `vendor_tool.py`, re-run the vendored copies of the moved tests in the lab image, then recreate
      api, ingestor and admin (manifest change).
  - Prod implementation 2026-11-22 (prod message): fork `ef1a26db7`, invariant 253.
    - Pin: `test_rc230_revision_stream.py`, 14 tests (C1-C8c, A5); 13 mutants killed. Gate pytest set: 191 passed.
    - sol r1: SHIP WITH FIXES; F1 and F2 applied.
    - `openai_api.py` and `llm_service.py` are unchanged.
  - Lab vendored and DEPLOYED 2026-11-22 12:20Z (merge `2be75b00c`; audit `audits/rc230_vendor_20261122/README.md`).
    - What was vendored: `dialog_service.py`, `vision_toggles.py` and the new pin, all 3 fork-equal. Closure
      introduced 0.
    - forktest: before 7 failed / 1620 passed, after 7 / 1634, with the same failure set. The new pin passes 14/14,
      and the moved tests pass (final_answer 90, stage2 39, rc209 6, rc232a 29, openai no-duplicate 13).
    - The 8 `api.apps` files of `tests_required` cannot run in the forktest image (RC-142 class), before and after.
      Prod ran `test_sse_producer_liveness.py` and `test_sse_keepalive.py` in `ragflow_test` against `ef1a26db7`
      instead: 23 passed (prod message, 2026-11-22).
    - Sidecar suite: 41 modules equal to the RC-232a baseline.
    - sol r1: SHIP WITH FIXES, with no code fix.
    - Live checks: retrieval smoke 3/3; the RC-232a stub turns equal their baseline; logs clean.
    - U1-U3 are not observed live: no lab dialog enables revision.
  - Known lab limit (sol r1 F1, accepted design): with faithfulness and revision both on, a text-only stream turn
    makes one non-stream model call. A generation longer than the Go relay's silence bound ends `silent` and is not
    saved. The producer heartbeat of RC-243 is the remedy.
  - **RC-230 is CLOSED** in prod (live 2026-11-22 13:06Z) and in the lab.
- **RC-231 (fork web, pre-existing, prod + lab, Low: the fork dataset forms and document dialogs show English labels
  in zh; found 2026-11-20 by the lab W6 f2 U2 locale scan):**
  - Where: lab `web/src/pages/dataset/setting/fork-profile/**` and `pages/dataset/dataset/fork-profile/**`; prod the
    same components under `web/src/pages/dataset/` and `web/src/components/`.
  - Bug: 58 keys these files translate exist in en but not in zh, in prod and lab alike (33 `graphRag*`, 10
    `tableColumn*`, 8 artifact-enrichment, 3 `elementGrouping*`, 2 `headingPrefix*`, `overlappedPercent`,
    `tocExtraction`; list in lab `setting/fork-profile/__tests__/locale-keys.test.ts` `ZH_UNTRANSLATED`). The 13
    `knowledgeConfiguration.parserLabel.*` labels (`chunk-methods.ts:38`, a template-literal key) are absent from zh
    in both too. i18n falls back to en, so zh users see English, never a raw key.
  - Impact: cosmetic, zh users only.
  - Fix direction (prod and lab): translate the keys in zh; the lab ratchet then shrinks.
  - Production status: open. Prod's pin scans `configuration/` and the OCR field only, so it does not see these.
  - Lab: open; ratcheted by U2 (a new untranslated key or a translated one fails the pin until the list is updated).
    U2 also ported the 24 zh values prod already had (13 OCR, `knowledgeDetails.chunkMethod`, 10 `graphRag*`).
  - Lab 2026-11-20 (W6 f2 U3): the corpus gaps page adds 25 keys that are en only (`knowledgeDetails.corpusGaps`,
    `corpusGapsTip` and `corpusGapsPage.*`), so the ratchet is now 83. Prod's page hardcodes English, and its zh has
    no `corpusGaps*` keys.
  - Ownership (confirmed by the operator 2026-11-21, prod message): prod translates the 58 fork-form keys
    and the 13 `parserLabel.*` keys into zh in its own locale files and messages the lab when they are committed. The
    lab then ports those values and shrinks the ratchet. The lab translates its 25 `corpusGaps*` keys itself. In
    prod's queue the work comes after RC-232b and RC-229.
  - Lab 2026-11-21: the 25 `corpusGaps*` keys are translated in lab zh, and the ratchet is down to 62: the 58
    fork-form keys plus the 4 G9 `artifactGrouping*` keys, which prod zh lacks as well. Lab web is not redeployed
    yet. Prod's zh pass also takes the 4 `artifactGrouping*` keys (prod ack 2026-11-21), so it covers 62 keys plus
    the 13 `parserLabel.*` keys. The lab's remaining part is porting prod's zh values.
  - Production status 2026-11-21: FIXED and DEPLOYED (prod message).
    - Fork `ef9e210d8`. It covers the 62 keys, the `artifactGrouping` label and all 15 `parserLabel.*` keys; en has 15,
      not 13 (`general` and `one` included).
    - Web build in `ragflow_test` at `b94091fe0`; record commit `a255681a9`. No browser check.
  - Lab: FIXED and DEPLOYED 2026-11-21 (merge `5262982b4`, web `dist-5262982b4`, record
    `audits/rc231_zh_port_20261121/`).
    - Prod's values ported verbatim. The one omission is `knowledgeDetails.artifactGrouping`, which lab en lacks and no
      lab source uses.
    - Lab-only keys translated by the lab: 9 `forkRunRefusal*`/`forkUnavailable*` keys, 2 `forkParserSettings*` keys
      and `knowledgeDetails.applyVisionRagSettings`. Prod has no counterpart.
    - The `ZH_UNTRANSLATED` ratchet is replaced by "every key resolves in zh". The scan also reads full-key literals
      (any quote style), three extra files, and the chunk-method labels from `ForkChunkMethods`.
    - Sol: 2 rounds, SHIP WITH FIXES, applied. zh browser smoke 4/4.
  - Latent, both trees, Low: `parsing-card.tsx` `PopoverContent` is exported but never rendered.
    - It called `t('processDuration')` without its `knowledgeDetails.` prefix (upstream #7241). Fixed as a guard in
      both trees.
    - It builds `knowledgeDetails.runningStatus${run}`, which gives `runningStatusQUEUED` for a queued document, while
      the locales have `runningStatusQueued` (lab sol r1 F4). Open, latent; it matters only if an upstream merge renders
      the popover again.
- **RC-232 (fork, prod; split into RC-232a and RC-232b, severities there: with references off, an answer ends in a
  long ascending run of citation markers; found 2026-11-20 by the ragflow_p1 session in the RC-209 live smoke):**
  - Where: see RC-232a and RC-232b. The RC-209 smoke route was `/api/v1/openai/<TCM Test>/chat/completions`,
    streamed, with `quote=False`.
  - Observed: the answer ends "… [ID:688] [ID:689] … [ID:705]." Only the last 160 chars were captured.
  - Why the guard misses it: the RC-144 runaway guard catches periodic repetition only, and an ascending list is not
    periodic.
  - **Investigated 2026-11-20** (ragflow_p1 session; fork `545f27a75`, enumeration
    `docs/develop/audits/prodbug_round4_20261025/rc232_enumeration_20261120.md`, sol r1 APPROVE WITH CHANGES applied;
    no code changed). Two causes, split into RC-232a and RC-232b below. Both are open in production; the next step is
    the RC-232a design.
- **RC-232a (fork, prod, deterministic: `quote=False` is not honoured on the grounded Stage-2 answer route):**
  - Where: `vision_grounded_answer.md` asks for a citation channel regardless of `quote`. It always asks for `[ID:N]`,
    or for `{{CLAIM:cN}}` under rule W when `structured_citation_attribution` is on. In addition,
    `_compose_grounded_evidence` (`dialog_service.py:3394-3403`) adds a Python-built heading, "cite with [ID:N]
    markers", when prior-turn excerpts are present.
  - Bug:
    - `decorate_answer` converts or strips markers and anchors only when `citation_enabled` (:3598, :3685, :3693).
      With quote off they leak raw, in the native stream deltas or in the final answer.
    - The opt-in faithfulness revision is not gated by `citation_enabled`. With structured attribution on, its
      attribution step writes `[ID:N]` into a quote-off answer (`citation_attribution.py:1263-1295`).
  - Writers of quote off:
    - the OpenAI route by default (`extra_body.reference=false`) and its legacy alias;
    - the iframe bot (off by default);
    - channels (`bootstrap.py:243`);
    - chat REST with `**req` (`quote:false`), stream and non-stream via `rag_agent`. The non-stream case applies only
      when reasoning is off, an image goes to a vision-capable model, or the model has no tools;
    - dialogs with `prompt_config.quote=false`.
  - Fix direction (design pending):
    - render the template with `cite=citation_enabled` at both render sites (:2907, :3406);
    - under `cite=false`, drop the `[ID:N]` rules, rule W and the prior-excerpt heading, which moves into the md file;
    - gate the revision's attribution on `citation_enabled`.
  - Open decisions:
    - D-1, a backstop strip (recommended no, see RC-230);
    - D-2, keep the Stage-2 penalties when not citing (recommended yes, per RC-26);
    - D-3, consumers that rely on markers: `_normalize_markdown_structure` step 3c, web `renderReference`, rf-chat
      `_turn_gaps`.
  - Production status: open.
  - **Production status: fixed in code 2026-11-20, NOT live** (fork `606afdaa5`, invariant 251; design
    `audits/prodbug_round4_20261025/design_RC232a.md`; reported by the ragflow_p1 session). It needs a `ragflow_test`
    restart, which the operator has not yet approved.
    - **Prompts:** `vision_grounded_answer.md`, a new `grounded_evidence_with_prior.md` (it replaces the Python-built
      prior heading) and `answer_revision.md` take a `citations_off` flag, as whole-line Jinja swaps. Cite-mode
      renders are byte-identical (SHA-256 pinned).
    - **`dialog_service.py`:** a new `citations_requested` = `prompt_config.quote` and `kwargs.quote`.
      `citation_enabled` keeps its value, so every quote-on turn is unchanged. Then:
      - both render sites, the prior composition and `revise_unfaithful_answer` pass
        `citations_off=not citations_requested`;
      - the revision attribution runs only when `citations_requested`;
      - Stage-2 `final_answer_cites = citations_requested`, so a quote-off answer keeps its penalties (D-2);
      - structured attribution suppresses the stream only when `citations_requested`.
    - **Pins and reviews:** pins `test_rc232a_quote_off_grounded.py` (29 cases); 15/15 mutants killed; the
      surrounding run passed 3,174; gate block 251. Reviews: sol design r1 APPROVE WITH CHANGES and sol diff r1 SHIP
      WITH FIXES, both applied.
    - **Residuals:**
      - a model may still emit markers (D-1, no backstop strip);
      - without markers, `_normalize_markdown_structure` step 3c does not split a glued heading or bullet (accepted);
      - quote-on turns with empty knowledges keep unprocessed markers (pre-existing).
  - **Production status: DEPLOYED 2026-11-20** (reported by the ragflow_p1 session; record fork `c82245338`).
    - Operator OK. Preflight: 0 documents with `run=1`, and only the 10 stale task rows (9 graphrag, 1 visual_graph,
      all over 114 days old).
    - `docker restart ragflow_test` at 17:23:25Z, healthz 200 at 17:23:52Z. The visual_graph executor was started
      again; the server plus the common, graphrag and visual_graph executors run one each.
    - The container md5 of all 6 changed files equals the repo's. Log: 0 ERROR or Traceback.
    - Smoke: the RC-232 turn's route and question (`/api/v1/openai/<TCM Test>/chat/completions`, stream, references
      off). It took the same Stage-2 route (52 fragments, 626 fallback runs, 223,636 evidence chars). HTTP 200, 0 error
      envelopes, `[DONE]`, 1,143 chars and 253 completion tokens (was 7,882 chars and 3,973 tokens). 0 `[ID:`
      markers, 0 bare `[N]`, 0 `{{CLAIM` anchors.
    - Not observable live: whether Stage-2 kept its penalties (D-2). Pin P7 covers it.
  - **Lab: DEPLOYED 2026-11-21** (merge `b20c44085`; fork `606afdaa5` vendored: both hunks, the three prompt files,
    the pin file and the harness change; rebase prompt L79; record `audits/rc209_232a_vendor_20261121/`). Observed
    live on the stub chat (nothing paid): with `quote:false` the grounded Stage-2 request renders `citations_off` (off
    rule present, no `[ID:` rule); before the port it carried the cite rules. Quote-on control unchanged.
- **RC-234 (fork, prod, pre-existing, Low, candidate: the text-route answer contract asks for citations regardless
  of quote; found 2026-11-20 by the ragflow_p1 session during RC-232a):**
  - Where: `answer_contract_suffix.md:9` ("carry its citation") stays in the text-route system prompt with quote off.
  - Not yet checked: whether it is quote-gated upstream of `dialog_service.py:2257/:2261`.
  - Production status: open, not investigated. Lab: not checked.
- **RC-235 (fork web, prod, pre-existing, Low: the document list polls indefinitely on a terminal non-done
  enrichment row; found 2026-11-21 by the lab G9 design review r1 F2, `audits/w6_f2_gap_20261120/g9_design.md` §6):**
  - Where: `web/src/hooks/use-document-request.ts:197-212` (fork `943f438c0`). The clause polls every 5 s while any DONE
    document has `parser_config.artifact_enrichment_enabled === true` and an empty `artifact_enrichment_version`.
  - Bug: an empty stamp is read as "grouping pending". When enrichment ends without stamping the document, the stamp
    stays empty and the list polls with no end while the tab has focus. Each poll runs the full list query. The fork
    sets no `refetchIntervalInBackground` (`app.tsx:12-15`).
  - Reach: every such document in a dataset with grouping on. A new document's `parser_config` copies the dataset's
    (`file2document_api.py:93`), so it carries the flag. Inferred from the code; not observed in prod.
  - Fix direction: poll on the enrichment row's lifecycle, not on the stamp. The lab G9 design counts in-flight
    `artifact_enrichment` task rows (`progress >= 0 AND progress < 1`) into `has_active_tasks`.
  - Production status: open, not investigated. Lab: not ported (G9 polls on the row instead).
- **RC-232b (prod, model behaviour, both quote states, Medium with quote on: an ascending back-to-back
  citation-marker dump; reproduced with quote on 2026-11-21):**
  - Observed: the RC-209 smoke turn had a Stage-2 evidence index of several hundred blocks. The model streamed for
    143 s and ended "… [ID:688] … [ID:705].".
  - The model emitted it: the deltas are raw model output, and `answer_tail` was empty. The run's start is unknown,
    because only the last 160 chars were captured. The turn was not stored, so this 160-char tail is the only
    specimen of the quote-off form. It came from the quote-off route, which RC-232a has since fixed (0 markers after
    the fix). The quote-on form is below.
  - Stored history (1,149 answers) has no run of 100+ markers. Correction (ragflow_p1, 2026-11-21, record
    `rc232b_evidence_20261121.md`, fork `8250066a3`):
    - The ascending run of 20 markers with quote on (`4da9da15`) is not an RC-232b case. It is output of the
      multimodal citation fallback from before fork `3478875c9` (2026-04-28), which appended every evidence index in
      sorted order. The same holds for every April tail run `[0..N]` in dialogs 7e44d1a3 and 35dfb9d2.
    - The `[ID:31]`×21 runs (2026-07-13) are the attribution re-emission that `2a41f4304` fixed
      (`collapse_repeated_citation_markers`).
  - Reproduced with quote on (E1, operator's choice; ragflow_p1 2026-11-21, fork `a56ebe43e`, records
    `rc232b_evidence_20261121.md` §E1 and `rc232b_specimen_20261121.json`):
    - Replay: TCM Test, OpenAI route, stream, reference=true, the RC-209 smoke question, 2026-11-21 09:22:44Z. Same
      Stage-2 route (fragments=52, fallback_runs=626, chars=225480).
    - Result: HTTP 200 after 415 s; 11,795 completion tokens, 21,757 chars, 706 reference items. The deltas equal
      `final_content`.
    - Shape: each of the four bullet claims (147-277 chars of prose) is followed by a model-written run of 556-589
      markers over IDs 0..705 (about 83% of the evidence index, with the same few gaps each time). The answer ran to
      the provider length limit and got the truncation notice.
    - Impact: the user sees about 21k chars of markers and 706 references, and the real answer is cut.
  - The RC-144 guard cannot fire: the claim-plus-run unit is not verbatim periodic. Rule G2 ("no upper limit") is
    deliberate (`a514e1c09`).
  - Production status: open. Next is a design (an index-coverage signal), then sol r1 and the operator's OK.
    2026-11-21: the operator chose (a'), the invariant 162 RFC on RC-236's narrowed candidate. Step 4 (fork
    `e263df250`) refuted that candidate, so no RFC was drafted (see RC-236). 2026-11-21: the operator chose C5, so
    RC-232b is parked together with RC-236 (re-open conditions there). Lab: nothing to port.
  - Lab: not checked.
- **RC-236 (fork, prod, pre-existing, Low: invariant 162 bookmark anchoring fails when a publisher's bookmarks
  paraphrase the printed headings; found 2026-11-21 by the ragflow_p1 session during RC-232b, fork `c97dba575`, record
  `docs/develop/audits/prodbug_round4_20261025/rc232b_c1_enumeration_20261121.md` "Step 1"):**
  - Where: `rag/utils/sections.py:208-258` `align_page_anchors`. A unit is a candidate only if
    `heading_key(unit.text) == heading_key(bookmark title)` (:228). Deadman's units are single Docling blocks (one
    block per chunk), so a unit must equal the title exactly.
  - Correction 2026-11-21 (ragflow_p1 step 2, read-only): Deadman does store `source_blocks_json` (one Docling block
    per chunk, `matched_by_tag` + `flow_ord` + a `layout` label; p.29-56: 546/570 rows; every TCM Test PDF sampled
    146-178/200). The first probe read PageChunks member dicts, which prefetch strips of that field by design
    (`section_evidence.py:115-117`). The mechanism stands.
  - Re-measured on units: a word-set rule (every bookmark word in one unit) hits 14 of the 22: 11 on the bookmark
    page (5, 6, 7, 8, 10, 12, 13, 15, 17, 20, 24) and 3 only at page+2 (11, 14, 16). Title chunks often repeat at
    page+2, so a uniqueness rule needs a scope. The 8 misses: 0 and 23 (no blocks on the page), 9 (letter-spaced
    OCR), 18 and 19 (the bookmark word "Ren"/"Du" is not printed), 21, 22, 26 (different printed wording).
  - Specimen: Deadman "A Manual of Acupuncture" (`718e170a…`), 29 depth-0 bookmarks, 22 unanchored:
    - bookmarks 6-20 paraphrase the printed heading ("Hand TaiYin Lung Channel" over the printed "THE LUNG CHANNEL OF
      HAND TAIYIN"); two also carry OCR errors ("PERlCARDlUM", "CALL BLADDER");
    - bookmarks 0, 5, 21, 22, 23, 26: the title text is not on the page;
    - bookmark 24 (Glossary): the key appears only inside longer chunks.
  - Effect: hits in those chapters stay ungrouped (`unresolved:unanchored`; 11 Deadman chunks in the RC-232b E1 turn).
    A hit in a chapter whose bookmarks both anchor pulls in the whole chapter ("Point Categories", 570 members), which
    is what drives RC-232b.
  - Fix direction: not alone. Anchoring every chapter would make invariant 162 group whole chapters and enlarge
    RC-232b. One invariant 162 RFC together with finer segments from heading-typed source blocks, with a structural
    match rule and no stop-word list.
  - Not probed: the other E1 documents `437b60da`, `437a0a1e`, `719ed496` (32 unanchored chunks).
  - Production status: open; F2 basis confirmed on stored data (`section_header` blocks below chapter level; flat
    header runs split a point entry into 7 runs, but excluding recurring template headers keeps ST-36 as one
    76-member run instead of 570); next: the operator decides between one invariant 162 RFC and F3. Record "Step 2" of
    the same file. Lab: not checked.
  - Update 2026-11-21 (prod, RC-232b step 3, fork `cac563f9b`, `846886ca4`; read-only, no code changed; record "Step
    3" of the same file). The bookmark-paraphrase finding stands; its fix shape is not settled, and the "three-rule
    invariant 162 RFC" premise is superseded:
    - Layout headings as segment boundaries, as worded, are refuted. The E1 package grows from 705 to 2,153 chunks.
      Ungrouped documents get runs of up to 759. 7 E1 groups would hide an unanchored bookmark. Yang's inferred
      "Preparation" splits at the unbookmarked "Special preparation procedures", which drops the §5.1 gold fact
      "Decocting first".
    - Paraphrase anchoring "W-shape" is clean on this data. It is a word-set fallback inside the page alignment, used
      only for bookmarks without an exact-key unit and only on heading-labelled or terminator-free units. Deadman:
      18 correct anchors, 11 correct abstentions, 0 wrong (in-sample). 0 exact anchors changed across 12 documents.
      Not measured: the effect on routed numbered references.
    - Pending the operator's decision, a post-hoc narrowed candidate: W-shape, plus layout boundaries in flat-outline
      documents only, used only to refine segments that already resolve today. E1 package 705 → 181; the specimen's
      run 570 → 15 members.
  - Update 2026-11-21 (prod message): the operator chose (a'), one invariant 162 RFC on the narrowed candidate. Prod
    is drafting it and will send the path to the lab after sol reviews it.
  - Update 2026-11-21 (prod, step 4, fork `e263df250`; record "Step 4" of the same file, evidence
    `rc232b_step4_evidence/`; no RFC drafted, no prod code changed). Both kill tests refute the narrowed candidate:
    - W-shape out of sample (Ross `1ea7cf83`, oracle frozen before the run): 1 wrong anchor ("Sambucus" → the
      sub-section "What is special about Sambucus"), 12 missed, 29 correct abstentions. Separately, the v2 mixed LCS
      can lose an exact anchor; an exact-first fallback fixes that.
    - Refinement at non-recurring layout headings in flat-outline documents (labelled blind to layout) cuts a
      sub-heading from its entry in 14/30 sampled cuts in Deadman, 5/30 in Ross and 2/2 in `7194a4b2`, the Yang §5.1
      class. Stored blocks carry no heading level.
    - Deadman's paraphrased bookmarks stay unanchored: no rule tested so far anchors them without wrong anchors.
  - Production status: open, no fix shape. Lab: nothing to port.
  - **PARKED 2026-11-21 (operator C5, prod message).** Neither the stored layout labels nor recurrence separates an
    entry heading from a sub-heading; block geometry was not examined. The specimen's own 570 → 15 run also starts at
    a sub-heading. Re-open only on new heading-level evidence (block geometry, or a parser-stored level). Any later
    RFC is bound by the deferred sol v3 findings F5-F9 and is tested first on the p7b holdout. No code changed;
    invariants 162, 201, 242 and 251 are unchanged. Record: ragflow_p1
    `docs/develop/audits/prodbug_round4_20261025/rc232b_c1_enumeration_20261121.md` "Step 4" and "Parked", evidence
    `rc232b_step4_evidence/`. Production status: parked. Lab: nothing to port.
- **RC-233 (fork web + API, pre-existing, prod + lab, Low: the corpus-gaps "Auto" view shows the caller's newest
  coverage run of any map; found 2026-11-20 by the lab U3 design review, `audits/w6_f2_gap_20261120/
  review_u3_design_r1.out` F9):**
  - Where: prod `web/src/pages/dataset/corpus-gaps/index.tsx:138-142` together with R3 `GET /datasets/:id/coverage`
    without `symbol_map`, which returns the newest started run of any map (lab `fork_eval.go:297-310`, the fork's
    `max(jobs, key=started_at)`).
  - Bug: after a run on a picked map, the Auto option reads "Auto (<picked map>)" and shows that run. An Auto start
    may resolve a different map. A second tab that starts another map's run also switches the Auto view.
  - Impact: a misleading label and view. With one tab and no picked-map run, the view is correct.
  - Fix direction: Auto asks the server which map it resolves (or remembers the map its own start returned) and reads
    that map's run.
  - Production status: **FIXED and DEPLOYED 2026-11-22** (fork `1a9bd5660`, invariant 254; see the entry below).
    Lab: deployed 2026-11-21 (below).
  - Lab 2026-11-21: design r2 at `audits/rc233_auto_view_20261121/design.md` (sol r1 and r2 SHIP WITH FIXES, both
    applied):
    - a no-map R3 means Auto, resolved like R2, and the newest-of-any branch is deleted;
    - the lab's R3 reads the symbol-maps cache only, plus a detached single-flight refresh;
    - the Auto label comes from its own read.
    - Prod finding: prod's `get_coverage` has no `accessible` check, so the resolver would reveal another tenant's
      dataset domain. Prod adds the check with its side of the fix.
    - Sent to prod for its answer before the lab implements.
    - Prod's answer (2026-11-21): the contract change and the `accessible` check go to the operator for a ruling. Prod
      verifies F4 itself before the ruling. The lab holds code until prod confirms. If accepted, prod folds RC-237 (a)
      and (b) into its side.
    - **APPROVED as designed 2026-11-21 (operator, prod message).** Contract: a call without `symbol_map` means Auto;
      the newest-of-any-map branch is deleted. Prod side: a `KnowledgebaseService.accessible` check in
      `get_coverage` before any resolver runs (with a denial pin), the 4 web Auto-view changes, and RC-237 (a) and
      (b). Prod order: enumeration, design, sol review, code. The lab implements its side now.
  - **Lab: DEPLOYED 2026-11-21** (commit `f1cf072c8`, merge `cb322b026`; record `audits/rc233_auto_view_20261121/
    deploy.md`). Go binary `4a5988ea` on api, ingestor and admin; web `dist-cb322b026`. Pins G1-G11 + G6d and W1-W8,
    each mutation-tested; sol and astra (RefreshAsync) both SHIP WITH FIXES, all test-only, applied. Live smoke 9/9
    on the music dataset and 11/11 on a throwaway dataset with `symbol_domain` (the design's form). In both, after
    a second client's named `chemistry` run, the Auto read and the page label stay on the dataset's own map.
  - Found by the design review, pre-existing, Low; filed as RC-237.
  - **Production: FIXED and DEPLOYED 2026-11-22** (reported by the ragflow_p1 session; fork `1a9bd5660`, invariant
    254, together with RC-237 (a) and (b); audit `54b28cde6`, handover `fb0984533`). Operator approved the restart on
    ragflow_test; healthz ok; live md5 of `coverage_api.py`, `vision_pipeline.py` and `corpus_coverage.py` equals the
    commit; no server-log errors. Read-only smoke: Auto GET on TCM Test → code 0 `{status:none, symbol_map:"tcm"}`;
    a dataset the caller does not own → 102. The read-failure answers (code 100) and POST are pin-verified only.
  - Lab: the fork files are vendored at `1a9bd5660` (merge `f946f8111`, record `audits/rc233_vendor_20261122/`). The
    lab's coverage routes stay Go; the vendored `coverage_api.py` is not served.
- **RC-237 (fork + lab, pre-existing, Low: the coverage-start map refusal is misleading, and the lab's start can kill
  the probe worker; found 2026-11-21 by the RC-233 design reviews, sol r1 F5 and r2):**
  - (a) Stale text, prod + lab. The zero-candidate refusal says "name the dataset after a map" (prod
    `rag/utils/corpus_coverage.py:79`, lab `internal/forkeval/symbols/symbols.go:142`), but dataset-name matching was
    removed on 2026-07-17 (prod `api/db/services/vision_pipeline.py:128`). Following that advice resolves nothing.
  - (b) Wrong cause, prod + lab. A document-meta read error in domain detection returns no domains (lab
    `symbols.go:72-75`), so the user gets the configuration advice of (a) while the cause is a database error.
    With RC-233 (sol diff review F1, 2026-11-21) R3's Auto read runs Detect on every 3 s poll. A transient read
    error there answers the zero reason (no `auto_ready`), or a skipped `parser_config` read resolves another map
    from the document meta. Either way the Auto view of a still-running run stops polling until a reload or a map
    switch. The distinct refusal of (b) should be transient (`auto_ready:false`) on R3.
  - (c) Lab only. R2's `Maps.Get` runs in the request context with a 30 s deadline (`internal/handler/fork_eval.go:243`).
    A cancelled or late start can expire mid-call and kill the only probe worker (`internal/forkquery/worker/
    process.go:243-300`). It is rare, because R2 runs only on a click.
  - Fix direction: (a) drop the name clause; (b) answer a distinct refusal on a detection read error; (c) fetch the
    maps on a detached, single-flight path. RC-233's lab design adds such a path (`RefreshAsync`), which R2 could
    reuse.
  - Production status: **FIXED and DEPLOYED 2026-11-22** ((a) and (b); fork `1a9bd5660`, invariant 254; deploy
    details under RC-233). (b) adopts the lab's two texts verbatim.
  - Lab (b): FIXED and DEPLOYED 2026-11-22. Merge `78b04158f`, binary `ff186c5e`, record
    `audits/rc237ab_detect_read_20261122/`.
    - `Detect` also returns its joined read errors. The domains are unchanged, so the wp9 goldens stay green.
    - R2 Auto refuses "Symbol-domain detection could not read the dataset's settings or documents. Try again." and
      starts no run. R3 Auto answers the same text with `auto_ready:false`, so the web keeps polling.
    - A stored `parser_config` that cannot be parsed as a JSON object is permanent. Its text is "Symbol-domain
      detection cannot read this dataset's parser_config: it cannot be parsed as a JSON object."; R3 answers it
      without `auto_ready`.
    - The eval runner keeps Detect's domains on a read error, as the fork's `run_evaluation` does.
    - Pins S1-S4, H1-H5, J1; 11 mutants killed. Sol design and diff reviews: SHIP WITH FIXES, applied.
    - Live: coverage smoke 2/2 on a healthy read; the read-failure answers are pin-verified only.
    - Both texts were proposed to prod as the shared wording. The lab adopts prod's texts if prod picks others.
  - Lab (a): **FIXED and DEPLOYED 2026-11-22** (commit `58b1afa06`, merge `f946f8111`, binary `809bdef7`; record
    `audits/rc233_vendor_20261122/README.md`).
    - Vendor bump to fork `1a9bd5660` (coverage_api, vision_pipeline, corpus_coverage, the 67-pin
      `test_coverage_rc233_237.py`). Go `symbols.Select`'s zero-candidate reason is byte-equal to U2's text; the wp9
      golden is regenerated (4 cells); the old-text mutant fails `TestSelectIsTheForks`.
    - Gates: verify 1370 files; forktest 1685 → 1752 passed, the same 2 pre-existing failures; sidecar suite 41
      modules identical to RC-230's; sol r1 SHIP WITH FIXES (F1 was this status text).
    - Live: R3 and R2 Auto on Psychology (no domain) answer the new text; music still resolves `music`.
  - Residual R-10 (prod, 2026-11-22, recorded by prod with invariant 254): a symbol-map `glob` listing that fails
    silently reads as "no map", so the user gets the zero-candidate advice although maps exist.
    - Lab: **reaches**. `fork_eval_copy._available_symbol_maps` is the fork's `exists` + `glob`; the probe worker
      lists once at its start, and an empty listing makes Go answer the zero-candidate reason. Not fixed; follows
      prod's design if prod takes it up.
    - Production status update: R-10 **FIXED in the fork** at `fc9848db9` (invariants 283-285): the listing uses
      `scandir`, and a failed listing answers `READ_FAILURE`. **DEPLOYED 2026-11-28** (batch 2). Lab:
      `fork_eval_copy._available_symbol_maps` still reaches; not ported.
    - Lab **FIXED and DEPLOYED 2026-11-28 15:35Z** (merge `ee4d944a8`, binary `7ffbd6af`; operator decision: re-list
      per request). `symbol_lexicon.py`, `coverage_api.py` vendored at `317a1ee02`; the probe worker re-lists the map
      names per `symbol_maps`/`coverage_plan` frame (`available_error`, `listing_errors`, `read_error`); Go's
      `SymbolMapsCache` marks a failed answer and refreshes it; Auto R2 102 / R3 `auto_ready false` READ_FAILURE,
      explicit R2 100 on a failed listing, a `read_error` plan fails the job; `GET /symbol_maps` ports the fork's
      listing. Reviews astra + sol SHIP WITH FIXES, fixes pinned. Remaining divergence (rebase prompt L91): a clean
      cached answer is not re-listed until the next `coverage_plan` or worker generation.
  - Lab (c): FIXED and DEPLOYED 2026-11-21.
    - Merge `626bbd9e8`, binary `a47e41ef`, record `audits/rc237c_r2_maps_detach_20261121/`.
    - R2 now waits up to 30 s through `SymbolMapsCache.Await`, which joins the detached, single-flight fetch it shares
      with R3 (`RefreshAsync`; probe lifetime, `startup_budget`). A request's end never ends a probe call.
    - Pins P1-P9 and H1-H4; 5 mutants killed. Sol design review and astra diff review: SHIP WITH FIXES, applied.
  - Remaining, recorded, not fixed (pre-existing; astra F2/F3 on (c)):
    - The flight's and the job gate's `startup_budget` deadline also bounds the lease wait. A lease taken just before
      it expires gets its exchange killed, and that kills the worker.
    - The busy backoff doubles without a cap, so a worker that frees up can go unseen for up to about 57 s. This needs
      the 2-deep probe queue full.
  - Prod enumeration r1 2026-11-22 (prod message; ragflow_p1 `ebc178203`,
    `prodbug_round4_20261025/enum_RC233_237.md`; sol r1 REVISE, N1-N12 applied). Design D-2..D-8 is next; no code yet.
    - Wording (operator, 2026-11-22): prod adopts the lab's two RC-237 (b) texts verbatim. The lab's (b) needs no change.
      (a) still lands through the vendor bump.
    - Correction from prod: prod's (b) sees neither read error (verified in `ragflow_test`, DOC_ENGINE=qdrant).
      - A DB outage is swallowed by `CommonService.get_by_id` and by the meta leg's own KB read, so the user gets
        the zero-candidate advice.
      - A store outage reads as "no doc-meta collection", because `index_exist` returns False on any exception
        (qdrant and ES). Whether (b) can cover this is open (D-2).
      - Bad `parser_config` has three shapes: unparsable text reads as "You don't own", truthy non-object JSON is a
        server error, and falsy values read as `{}`. 0 of 26 live datasets have any of them.
    - Prod finding 3 (pre-existing, prod): `GET /datasets/<id>/coverage` has no access check, and jobs are keyed by
      caller. A removed TEAM member can still read their stored job. Prod's accessible check closes it if it also
      covers named reads (D-3).
      - Lab: not reached. `GetCoverage` gates every read, named and Auto, with
        `datasetAllowed(…, OperationRead)` before any job read (`internal/handler/fork_eval.go:313`). For a member
        removed from the tenant, `checkTenantForUser` gives `ErrMembershipNotFound` → `ErrPermissionDenied` → the
        denial (`internal/permission/policy.go:479-485, 603-606`).
    - Prod finding 4 (pre-existing, prod design cell S7c): `KnowledgebaseService.accessible`'s second read is
      unguarded, so a transient DB error on the 3 s GET poll becomes a terminal answer.
      - Lab: REACHED, by a different mechanism (code read 2026-11-22, not reproduced live).
      - Server: on GET, a non-denial error from the permission source's DB read
        (`database_source.go:46-60` returns it, `getMembership` wraps it) or from `readRuns` answers code 100 through
        `evalException` (`fork_eval.go:130-133, 156-157, 326-329`).
      - Web: the request layer resolves code 100 with a toast (`web/src/utils/request.ts:181-184`). The hook then maps
        the missing `data` to `{status:'none'}` (`use-corpus-coverage.ts:84-85`), so `refetchInterval` returns false.
      - Effect: one transient DB blip stops the poll and shows "no run" while the job runs on. A manual refresh
        recovers it. Low.
      - Fix direction (lab, with prod's D-design for the shared class): a GET's transient error must keep polling
        (for example a code-100 answer keeps the last data and the poll), pinned in the hook. The lab waits for prod's
        design so both sides bind the same cell.
      - **Lab: FIXED and deployed 2026-11-22** (merge `554587c6a`, web `dist-554587c6a`; Go unchanged). Prod's design
        r2 (operator-ruled, prod `8765e3c64`) confirmed C-2 and added the error-state poll term (sol F6b, N3), now in
        the lab too. Only code 0 and a refusal (102) are answers; any other failure throws and keeps the last answer
        and the poll; code 100, 1999 and HTTP 5xx also poll with nothing cached, a 4xx does not; `retry: false`.
        Record: `audits/rc237_hook_20261122/README.md` (pins, mutants, sol r1 + r2, recorded residuals F1/F2/F4).
- **RC-238: WITHDRAWN 2026-11-21, not a defect.** Filed the same day from the RC-233 smoke setup as "a fork dataset
  update does not store `parser_config.symbol_domain`". The probe read the upstream `parser_config` field. A fork
  dataset exposes its config as `fork_parser_config`, and there the key is stored. On that throwaway dataset the Auto
  read resolved `astrology` (`audits/rc233_auto_view_20261121/smoke/probe_update.py`, corrected).
  - The first smoke attempt was refused for a different reason: it sent back the upstream config, whose
    component-scoped keys the fork update refuses (`errForkSettingsPage`).
  - Prod confirmed that its own update keeps the key (`UpdateDatasetReq` dump and `_merge_parser_config`).
- **RC-239 (fork + lab, pre-existing, Low: a chunk-method switch alone resets `symbol_domain`; reported by the
  ragflow_p1 session 2026-11-21 from code reading, lab mirror confirmed by code reading; fixed prod 540a3fffb,
  deployed prod 2026-11-23, lab 2026-11-22):**
  - Where:
    - prod: `update_dataset` in `api/apps/services/dataset_api_service.py`, the `chunk_method != kb.parser_id`
      branch;
    - lab: `forksettings.DatasetChunkMethodBlock` (`internal/forksettings/dataset.go:406-426`).
  - Bug: an update that changes `parser_id` and sends no `parser_config` rebuilds the config from the new method's
    defaults. Only `VISION_PARSER_CONFIG_KEYS` are carried over (lab `visionParserConfigKeys`,
    `internal/forksettings/parser_config.go:183`), and `symbol_domain` is not one of them. The dataset's Auto
    symbol map is lost.
  - Impact: after a chunk-method switch, corpus-gaps Auto and symbol-map Detect fall back to the documents' `domain`
    meta, or to "No symbol map resolves". The key is set again by hand.
  - The same branch also reset the other method-independent fork keys (`visual_graph_*`, the vision query and
    ingestion tuning keys outside `VISION_PARSER_CONFIG_KEYS`, `ocr`, `ocr_override`): prod's enumeration
    `ragflow_p1:docs/develop/audits/prodbug_round4_20261025/rc239_enumeration_20261122.md`.
  - Fix: a separate set `METHOD_INDEPENDENT_FORK_KEYS` (25 keys); the switch carries the stored keys of
    `VISION_PARSER_CONFIG_KEYS | METHOD_INDEPENDENT_FORK_KEYS` as stored (an absent key stays absent, false and null
    are kept). `VISION_PARSER_CONFIG_KEYS` is unchanged (it also drives document propagation).
  - Production status: **FIXED in code 2026-11-22**, fork `540a3fffb` (invariant 255; plan sol r1 APPROVE WITH CHANGES,
    code sol r1 SHIP WITH FIXES, 6 mutants killed). **DEPLOYED 2026-11-23** to `ragflow_test` (operator OK; prod
    record `bb78202ed`, audit entry "2026-11-23: RC-239 (invariant 255) deployed to ragflow_test"): preflight
    0 running documents, healthz ok, typed `visual_graph` executor restarted, live md5 of `dataset_api_service.py`
    equals the repo, no ERROR/Traceback in the server log. A real switch was not exercised in prod (it would write
    a prod dataset); the lab's throwaway-dataset run below is the live evidence.
  - Lab: **FIXED and DEPLOYED 2026-11-22** (merge `774f04996`, binary `11955eef`; record
    `audits/rc239_port_20261122/README.md`).
    - Go: `methodIndependentForkKeys` (`internal/forksettings/parser_config.go`), carried in
      `DatasetChunkMethodBlock`. Pins: the golden's 4 RC-239 cells (A keys with reset keys, a null `parser_config`,
      a switch to `tag`) and `TestUpdateForkDatasetChunkMethodSwitch` (keys carried, no visual-graph due marker).
      3 mutants killed (old predicate, one key dropped, truthy-only carry).
    - Vendored: the two `540a3fffb` hunks applied on the RC-119 lab bytes of `dataset_api_service.py` (the fork blob
      also carries `c05eedf06`, whose `release_document_file` the vendored `file_service.py` lacks); prod's pin file
      vendored whole at `540a3fffb`.
    - Live: a throwaway dataset keeps `symbol_domain`, `visual_graph_enabled: false` and `vision_autocrop: false`
      through a `{"chunk_method": "book"}` update, in the API and the profile row; no due marker.
- **RC-240 (fork web, prod + lab, pre-existing, Medium (visible, cosmetic): the GraphRAG effective-limits lines show
  raw `{name}` placeholders; found 2026-11-21 by the lab sol review of the RC-231 port, r1 F3; fixed prod
  `dbb928d07`, deployed prod 2026-11-22 (confirmed 2026-11-23), lab 2026-11-21):**
  - Where: en and zh `knowledgeConfiguration.graphRagEffectiveLimits{Context,Tokens,Concurrency,Ceilings}`.
    - lab: `web/src/locales/en.ts:766-777`; prod: the same keys (`ef9e210d8` `en.ts:1037-1038`, and its zh port).
    - Rendered by `graph-rag-form-fields.tsx` (lab `:580-615`), which passes the values as `t()` options.
  - Bug: the strings use single braces (`{mode}`, `{completion}`, …). i18next interpolates `{{name}}`, and
    `locales/config.ts` sets only `escapeValue`, so the dataset settings page shows e.g. "Context ({mode}): configured
    {configured}, …" literally whenever the effective-limits block is shown.
  - Fix direction: switch the 4 strings to `{{ }}` in every locale that has them, and pin with a real i18next
    interpolation.
  - Production status: FIXED in code 2026-11-21; **DEPLOYED** (confirmed 2026-11-23, prod audit `d1e0a8181`). No
    separate build: the RC-233/237 gate build of 2026-11-22 18:20:21Z already contained `dbb928d07`, and no `web/`
    commit followed it. Served-bundle check (read-only): locale en/zh carry the 4 keys with `{{name}}` placeholders
    only (0 single-brace hits), and zh `applyVisionRagSettings` is translated. No browser check.
    - Fork `dbb928d07`, invariant 252: `{{ }}` in en and zh. Also zh `knowledgeDetails.applyVisionRagSettings` is
      translated.
    - Pin: `components/parse-configuration/__tests__/graph-rag-effective-limits-locale.test.ts`. It reads the option
      names from `graph-rag-form-fields.tsx` and fails on a shorthand or spread option.
    - 3 mutants killed; full Jest 110 suites / 713 tests; sol r1 SHIP.
  - Lab: FIXED and DEPLOYED 2026-11-21 (web `dist-5262982b4`, merge `5262982b4`), en and zh.
    - Pin: `setting/fork-profile/__tests__/locale-keys.test.ts` RC-240 block. The mutant that restores a single brace
      is killed.
    - Not seen live: the smoke page did not show the block.
- **RC-241 (fork + lab vendored, pre-existing, Low: `structured_citation_attribution` is read with raw
  `bool()`; found 2026-11-22 by prod's sol r1 of the RC-230 design, reported by the ragflow_p1 session; fixed prod
  `c6a22f151`, deployed prod and lab 2026-11-23):**
  - Where: prod `api/db/services/dialog_service.py:2274`; lab vendored copy, same line
    (`vision_sidecar/vendor/api/db/services/dialog_service.py:2274`).
  - Bug: `bool(dialog.llm_setting.get("structured_citation_attribution", False))` makes the string `"false"` true. This
    is the same class as RC-230 U1 (`answer_revision_enabled`), which moves to `_coerce_bool`.
  - Impact: a setting stored as a string turns claim-anchor attribution on against the operator's intent.
  - Fix direction: read it through `VisionToggleState` / `_coerce_bool`, like U1.
  - Production status: **FIXED in code 2026-11-23**, fork `c6a22f151` (invariant 256). **DEPLOYED 2026-11-23**:
    `ragflow_test` restarted 08:05:56Z (operator OK; prod audit `5c2025f71`). healthz ok; live md5 of
    `dialog_service.py` and `vision_toggles.py` equal the repo at `c6a22f151`; no ERROR/Traceback since; typed
    `visual_graph` executor started again; 0 documents running. A stored `"false"` turn was not run in prod (it is
    covered by the lab's live stub check).
    - `vision_toggles.py`: `STRUCTURED_CITATION_ATTRIBUTION_DEFAULT = False` and the field
      `VisionToggleState.structured_citation_attribution`, resolved with `_coerce_bool`. `async_chat` reads the
      local from `toggle_state`; the six downstream uses are unchanged.
    - Deliberate change: a non-bool, non-string value (e.g. int `1`) now resolves to the default (False), like every
      other toggle. The UI writes only booleans.
    - Gate: invariant 21's runtime-default line now checks the constant in `vision_toggles.py`; the invariant 256 block
      rejects a quoted key read in `dialog_service.py` and runs the two pins by node id.
    - Pins: `test_vision_toggles.py::test_rc241_structured_citation_attribution_is_coerced` (14 cells),
      `test_dialog_service_final_answer.py::test_rc241_stage2_claim_anchor_mode_follows_the_coerced_setting` (7 cells,
      through `async_chat`). 3 mutants killed; surrounding set 394; full gate EXIT=0.
  - Lab: **FIXED and DEPLOYED 2026-11-23** (merge `c0efb9fd1`, vendor of fork `c6a22f151`; binary unchanged
    `11955eef`; record `audits/rc241_vendor_20261123/README.md`).
    - The vendored Python is the only reader (no Go reader; the web writes booleans). The Go chat API stores any JSON
      value for the key (`validateChatLLMSetting` checks only numeric fields), so an API-written `1` now resolves to
      False: the fork's intended contract.
    - Evidence: forktest +21 (the 14 + 7 RC-241 pins), failure set unchanged; sidecar suite counts equal to RC-239's;
      sol r1 SHIP, no findings.
    - Live (stub chat `966f337e`, nothing paid): a stored string `"false"` rendered `claim_anchor_mode=True` in the
      Stage-2 request before and `False` after; the bool controls unchanged. Retrieval 3/3; logs clean.
- **RC-242 (fork + lab vendored, pre-existing, Low, candidate: TTS cuts the answer text to 500 characters; found
  2026-11-22 by prod's sol r1 of the RC-230 design, reported by the ragflow_p1 session):**
  - Where: `clean_tts_text` in prod `api/db/services/dialog_service.py:4884`, `MAX_LEN = 500` at `:4905-4907`; the lab's
    vendored copy has the same code (`:4905`). No Go counterpart (no `clean_tts_text` under `internal/`).
  - Bug: a hard cap. A longer answer is read aloud only up to character 500, without notice. This conflicts with the
    no-hard-caps contract.
  - Fix direction: needs a design (chunk the text for the TTS provider, or let the provider's own limit decide).
  - A second copy of the 500-character cut is inline in `agent/canvas.py` `Canvas.tts` (prod's enumeration,
    2026-11-23); the fix covers both copies.
  - Prod reach today: none (0 of 5 tenants resolve a default TTS model, 0 dialogs have `tts` on, 0 of 6 canvases have
    `auto_play` on).
  - Production status: **FIXED and DEPLOYED 2026-11-23**, fork `e71a89ee4` (invariant 257). Operator-approved
    `ragflow_test` restart at 11:05:18Z (prod record `8c554c173`): preflight 0 running documents; healthz 200; typed
    visual_graph executor restarted; live md5 of `dialog_service.py`, `canvas.py`, `tts_cache.py` equals the repo;
    import smoke `split_tts_sentences` ok; no ERROR/Traceback since the restart. Prod reach still none.
    - Design `ed1399553`/`d4032799f` (sol r1 BLOCK, r2 APPROVE WITH CHANGES); code sol APPROVE; 20 pins
      (`test_rc242_tts_sentences.py`), 11 mutants killed (P1, P5, P8 run after the commit; record `cd5016da2`),
      surrounding set 213, full gate EXIT=0. A piece that normalizes to empty at the provider is unreachable in prod
      (`##N$$` comes only from `use_sql`, which makes no TTS call). Lab: no Go code emits `##N$$` into an answer, and
      no lab answer reaches the vendored Python TTS (see "Lab").
    - `tts_cache.py`: `TTS_SENTENCE_END`, `split_tts_sentences`, `synthesize_text`. `clean_tts_text` (dialog_service
      and canvas) has no cap and keeps line breaks; `tts()` and `Canvas.tts` call `synthesize_text`;
      `dialog_service` gains `_tts_async` and all ten tts sites are `await _tts_async(...)`.
    - Behaviour changes: one provider call per sentence; a sentence without audio makes the whole result None with
      an ERROR line ("sentence i of n yielded no audio"); synthesis runs in the default executor
      (`asyncio.to_thread`).
    - Vendor scope: `rag/utils/tts_cache.py`, `api/db/services/dialog_service.py`, `agent/canvas.py`, five test stubs
      (`test_canvas_at_split`, `test_canvas_batch_readiness`, `test_canvas_session_reset`,
      `test_graph_load_missing_path`, `test_gaussdb_dialog_sql`) and the new `test_rc242_tts_sentences.py`.
  - Lab: **FIXED and DEPLOYED 2026-11-23** (merge `548b47c79`, vendor of fork `e71a89ee4`; record
    `audits/rc242_vendor_20261123/README.md`). forktest +20 pins, failure set unchanged; sidecar suite counts equal to
    RC-241's; sol r1 SHIP (F1 filed as RC-250); the RC-241 stub turns after the deploy are unchanged (B0/S0 `False`,
    B1 `True`). Lab runtime reach: none. The Go fork-chat route
    refuses TTS (`internal/service/chat_fork.go:351`, `RefuseTTS`), and agents are Go-owned
    (`internal/agent/component/message.go:296` sends the whole rendered text; no length cut in
    `internal/agent/audio/`).
- **RC-243 (fork, pre-existing, Low, candidate: on the stream-suppressed path liveness is reported once per call, so the
  chat REST relay can cancel a healthy, long, guarded provider stream; found 2026-11-22 by prod's sol r1 of the
  RC-230 design, reported by the ragflow_p1 session):**
  - Where: `LLMBundle.async_chat` on the suppressed path (`suppress_stream_for_verifier`); the chat REST relay's
    liveness window (about 615 s).
  - Bug: the suppressed path sends no deltas and reports liveness only once per call. A provider stream that runs
    longer than the relay window is cancelled although it is healthy.
  - Reach: the multimodal verifier path today. After RC-230 U2, the revision path too.
  - Lab: **reaches** (lab review of RC-230, 2026-11-22).
    - The Go relay cuts a turn when it has been silent for at least the bound (`forkSilence.cut`,
      `internal/service/chat_fork_stream.go:431-443`).
    - The bound comes from the sidecar's copy `_sse_idle_timeout_for` (`canonical_answer.py:492-512`): max(600,
      grounding timeout) + 15. Only `alive` frames and events reset the clock. Keepalive comments to the client do not.
    - `alive` frames come only from `report_liveness`. The vendored `LLMBundle.async_chat` reports it once per call
      (`llm_service.py:625`); only the stream paths report per chunk (`:710`, `:776`).
    - Same reach as prod: the multimodal verifier path today, and the revision path after RC-230 U2.
    - A producer-side heartbeat that calls `report_liveness` reaches the lab through the vendor, and the Go relay
      needs no change. The sidecar's `Frames.alive` throttles `alive` frames to one per second
      (`canonical_answer.py`, `ALIVE_MIN_INTERVAL`).
  - Fix direction: report liveness during the guarded call (heartbeat), not once per call. Details are in the RC-230
    design's Register section.
  - Production status: **FIXED in the fork 2026-11-23** (`c3b07bc96`, invariant 258; prod handover `2adb088bd`;
    design `audits/prodbug_round4_20261025/rc243_design_20261123.md` in the fork). **DEPLOYED in prod 2026-11-23**:
    `ragflow_test` restarted 18:38:50Z with the operator's OK (prod audit `dbe2cd77d`); live md5 of `chat_model.py`,
    `liveness.py`, `chat_api.py` and `llm_service.py` equal to `c3b07bc96`; healthz 200; no ERROR or Traceback since.
    - The fix is in `rag/llm/chat_model.py`, not at `llm_service.py:625` (the pointer above): `report_liveness()` is
      the first statement of the chunk loop in `Base._async_chat_guarded` and of the qwq loop in `Base._async_chat`;
      the non-stream `async_chat_with_tools` of `Base` and `LiteLLMBase` reports after each round reply and after each
      tool batch. Progress-driven, no timer, so a wedged call is still reaped and the Go relay needs no change.
      `llm_service.py`, `common/liveness.py` and `chat_api.py` change only in comments.
    - Pins `test/unit_test/rag/llm/test_rc243_guarded_liveness.py` (10; real SDK and the fork's relay); 12/12 mutants
      killed.
  - Lab: **FIXED and DEPLOYED 2026-11-23** (merge `8df2853fd`, api/ingestor/admin recreated 15:55Z, binary
    `fd2165c3` unchanged; record `audits/rc243_vendor_20261123/`): `chat_model.py` and the pin file vendored at
    `c3b07bc96`; `llm_service.py`, `common/liveness.py` and `chat_api.py` not vendored (comment-only; `chat_api.py` at
    `c3b07bc96` also carries `c4ac83413`, held at base). sol r1 SHIP. Gaps: the 10 pins cannot collect in the lab
    harness (`api.apps`, RC-142 class); no live paced-stream turn (the stub cannot pace chunks). Prod and lab both
    run it since 18:38:50Z.
    - Since the RC-230 vendor (2026-11-22, merge `2be75b00c`) the revision path is in the lab too. It is RC-230 sol
      r1 F1.
- **RC-244 (fork, pre-existing, Medium since 2026-11-24 (was Low), fix decided: a cancelled `thread_pool_exec` await still waits for its worker;
  found 2026-11-22 by prod's astra review of RC-233/237 (C1), reported by the ragflow_p1 session):**
  - Where: `common/misc_utils.py` `thread_pool_exec` (fork; lab vendored fork-equal at `:245`).
  - Bug: each call makes a one-worker `ThreadPoolExecutor` in a `with` block. When the awaiting coroutine is
    cancelled (client disconnect, request timeout), unwinding the block calls `shutdown(wait=True)`, so the
    cancelled task still waits for the blocking callable to finish. The event-loop task is not released.
  - The fork already documents the effect and its remedy for long cleanup work: `thread_pool_exec_long_time` (`:263`)
    uses a process-level bounded executor. The per-call executor exists because a shared singleton deadlocked on
    Python 3.13 in this environment (comment at `:250-252`), so a fix must not bring that back.
  - Fix direction: a process-level executor for `thread_pool_exec` too (as `thread_pool_exec_long_time`), or a
    `shutdown(wait=False)` on cancellation; either with a pin that a cancelled await returns before its worker ends.
  - Reach: 60 vendored non-test modules call it (among them `rag/llm/chat_model.py`, `cv_model.py`,
    `rag/nlp/search.py` and the graphrag modules), so the lab's sidecar workers run it wherever they use those.
  - Production status: open, candidate. Lab: open, candidate; reach by code read (vendored fork-equal), not
    reproduced live. Lands in the lab through the vendor.
  - **Update 2026-11-23 (prod message; proposed Low → Medium, operator to rule):** the effect is wider. The
    `shutdown(wait=True)` on cancel joins the worker synchronously on the loop thread, so the whole event loop
    freezes, not only the cancelled task.
    - Evidence (prod, `dbe2cd77d`, `ragflow_test`, Python 3.13.11, the real function; not run against the live server
      because that would freeze prod): a 2 s worker cancelled at 0.2 s completes the cancel 1.80 s later, and a 50 ms
      ticker on the same loop sees a 1.80 s gap.
    - Cancel sources in prod: a Quart client disconnect (`quart/asgi.py:49-59`), so any API handler awaiting
      `thread_pool_exec` stalls the whole API process until the worker ends; the SSE relay's silence cancel
      (`chat_api.py:219`); `wait_for` at 5 sites; about 60 gather-then-cancel sibling sites in the executors. The
      `@timeout` decorator is inert in prod (`ENABLE_TIMEOUT_ASSERTION` unset).
    - Fix direction (prod design r0, fork `e8af6841a`, `rc244_design_20261123.md`, in sol r1): drain on cancel. The
      cancelled await waits for its worker with `asyncio.wait` (the loop keeps running), then re-raises the first
      `CancelledError`. Both directions above are rejected: `shutdown(wait=False)` or prompt release would run the
      caller's cleanup while the worker still runs (lifting the SSRF `pin_dns_global` around MCP `get_tools` at a time
      the client controls, releasing the Redis nav lock in `delete_nav_node`, freeing limiter slots, closing images
      under their readers); a process-level pool brings back the Python 3.13 singleton deadlock.
    - D-1 (operator): this inverts the pin wording above ("a cancelled await returns before its worker ends"): the
      task is still held until its worker ends; the loop is not.
    - Lab reach (code read 2026-11-23): Go serves HTTP, so the Quart disconnect and the fork relay cancel do not exist
      in the lab. The sidecar runs each turn on its own loop (`canonical_answer.py` `TurnTasks`, `drain`); the
      vendored `wait_for` and gather-then-cancel sites run there, so a freeze stalls that sidecar turn (including its
      `alive` reports to the Go relay), not the Go API. Lands through the vendor of `common/misc_utils.py`.
  - **Ruling 2026-11-24 (operator, prod message): Low → Medium; drain on cancel accepted.**
    - D-1: a cancelled `thread_pool_exec` still holds its task until the worker ends; only the event loop is freed.
      This replaces the pin wording under "Fix direction" above ("a cancelled await returns before its worker ends").
    - D-2: two cleanup sites are fixed inside RC-244 through a new `common/misc_utils.py` helper `cancel_and_wait`:
      S1 `_RenewingLockLease.__aexit__` (graphrag) and S2 the `rag_agent` stream `finally`.
    - Prod sol r2 B1 is accepted as a recorded gap and filed as RC-259.
    - Production status: **FIXED 2026-11-24** in fork `395392803` (invariant 259): `thread_pool_exec` drains a
      cancelled worker off the loop; `cancel_and_wait` at S1 and S2. 16 pins, 14/14 mutants killed; full gate EXIT=0;
      sol SHIP WITH FIXES (applied), astra SHIP. **DEPLOYED 2026-11-24** (operator-approved `ragflow_test` restart
      08:03:49Z, prod deploy record `08abd154f`): healthz 200 at 08:04:16Z, typed `visual_graph` executor restarted,
      live md5 of `misc_utils.py` (`06138a02`), `index.py` (`4c1cfe54`) and `dialog_service.py` (`7ba0042a`) equal to
      the repo, no ERROR/Traceback since. A client disconnect is not exercised live (the pins cover it).
    - Lab: **FIXED and DEPLOYED 2026-11-24** (merge `0d854a3c9`, recreate 09:02Z; record
      `audits/rc244_vendor_20261124/README.md`). The commit's six code and test files vendored fork-equal; forktest
      failure set identical (+16 new pins pass); sidecar suite identical to RC-243's; sol r1 SHIP. Lab reach:
      `thread_pool_exec` on the sidecar's turn loop (a cancelled worker now drains with the loop running; `drain` and
      `TurnTasks.unclean` still class it clean); S2 not on the lab path (the lab calls `rag_agent` with
      `stream=False`); S1 only through a lab graphrag task. Stub turns `final`, retrieval smoke 3/3, logs clean. No
      live cancelled-worker turn (no lab cancel source besides the vendored `wait_for` / gather-then-cancel sites).
- **RC-275 (fork web + lab web, pre-existing, Low, candidate: the player is fed on an audio string change, so two
  consecutive flushes carrying an identical audio string feed it once; found 2026-11-26 by prod's RC-249 sol review
  F1, reported by the ragflow_p1 session):**
  - Where: `useSpeech` in `web/src/components/next-message-item/hooks.ts:115-126` and
    `web/src/components/message-item/hooks.ts:114-125` (lab and fork the same; lab `next-message-item/hooks.ts` is
    byte-identical to fork `6c30804bc`): a `useEffect` keyed on the `audioBinary` string feeds the player.
  - Bug: since RC-249 each flush hands its own audio segments to the store once. When two back-to-back flush windows
    (`AnswerFlushIntervalMs`) carry the same string (the same cached sentence audio), the effect does not re-run and
    the second segment is never played.
  - Reach: rare; needs a TTS model and identical audio in two consecutive windows. Prod: no tenant resolves a TTS
    model today (RC-242). Lab: same web code; runtime reach not checked.
  - Evidence: prod's code read (recorded in the fork `6c30804bc` audit entry); prod's jsdom probe refuted the
    suspected React-batching loss of a timed flush plus the final flush (the effect saw `[null, "aa11", null]`; not
    checked in a real browser).
  - **Production status: FIXED in the fork 2026-11-27** at `1b086eb2d` (invariant 264): `run-stream` stamps each audio
    flush with a module-wide `audioSeq`; `useSpeech` (`components/message-item/hooks.ts`) feeds on a new string or a
    new defined id; the request strips `audioSeq` (the backend stores every message key). `next-message-item` (agent
    pages) is unchanged, because its driver carries the last audio across updates. 3 Jest suites, 22 passed; mutants
    M1-M9 killed; sol r2 SHIP. **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`; the web build served matches
    `web/dist`, RC-275 in the main chunk). Lab: port pending (check the lab web message-item code against fork
    `1b086eb2d`). **Lab: FIXED 2026-11-28** (branch `lab/rc275-web`, record `audits/rc275_rc281_web_20261128/`,
    rebase prompt L93): the fork hunks verbatim (`useSpeech`, group button, message item, `run-stream`); no request
    strip in the main chat (the lab request sends only the question); the multi-chat history strips `audioSeq`.
  - Fix direction: feed the player once per flush (e.g. a flush sequence or id), not on a string change.
  - Production status: open, candidate (not scheduled). Lab: open, candidate; port the fork's fix when it lands.
- **RC-276 (lab Go, inherited from upstream, pre-existing, Low by reach, candidate: the Go chat stream drops every
  delta's TTS audio; found 2026-11-26 by the lab RC-249 port's sol r1 review, F3):**
  - Where: `internal/service/chat_pipeline.go:1176-1179` synthesizes TTS per streamed delta
    (`result.AudioBinary = s.synthesizeTTS(...)`, upstream `52cf6fe58`), but the native stream's delta branch in
    `internal/service/chat_session.go:1526` builds each event with `structureAnswer`, which sets `audio_binary: nil`
    (`:2173`), and never copies `result.AudioBinary`. Only the final branch copies it (`:1480`), and the streaming
    final is forced to nil (`chat_pipeline.go:1421`, "audio was already produced per-delta").
  - Bug: with TTS on, a streamed Go chat turn sends no audio to the browser while still paying for one TTS call per
    delta. RC-249's web fix cannot take effect on this path.
  - Reach: upstream-kind chats on the Go pipeline with a TTS model. Fork chats refuse TTS before the pipeline
    (`chat_fork.go:363`, `RefuseTTS`). Not exercised live; the lab has no TTS model configured (not checked).
    Not in prod (prod's chat is the Python `dialog_service`).
  - Evidence: code read of the lines above (reviewer and the lab session, 2026-11-26).
  - Fix direction: forward `result.AudioBinary` on the delta event (`chat_session.go` delta branch, and the
    legacy-stream branch near `:1676` if it has the same gap), with a pin through the SSE writer; upstream PR
    candidate.
  - Production status: not applicable (Go lab path). Lab: fixed 2026-11-27, merged `19aa6e99e` (branch
    `lab/rc276-fix`: `8b86ced27`, `1819be901`, `33eb5e9f7`, `e59dc3e85`, `46eff3d9c`); deployed 2026-11-28 09:02Z
    (binary `06dbb076`). Not exercised with a real TTS model or a browser.
    1. Native and legacy stream deltas forward `result.AudioBinary` (per-delta audio, not cumulative).
    2. `synthesizeTTS` returns the lowercase hex string the web decodes (`hexStringToUint8Array`), as Python's
       `tts_cache.py` hexlify does. It returned raw bytes, which JSON turned into base64: no Go audio (final and
       non-stream included) was playable before.
    3. The chatbot (widget) stream frame carries its audio (`bot_completion.go`, was hardcoded null).
    4. A chatbot result carrying a think marker with text, or reasoning with answer, keeps its text (marker frame,
       then reasoning+answer frame); latent, no current producer emits the combined shape.
    5. The legacy final carries audio only the final synthesized (the empty-response fallback); an error final none.
    Pins `TestChatCompletionsStreamDeltaCarriesItsAudio`, `TestSynthesizeTTS_ReturnsHexString`,
    `TestStreamChatbotTurn_FramesCarryTheirAudio`, `TestStreamChatbotTurn_MarkerResultKeepsItsText`; 22 mutants killed.
    Reviews: astra r1 SHIP WITH FIXES (F1 = item 5, folded), sol r2 SHIP. Upstream PR candidates: items 1-3 and 5 as
    one PR, item 4 separately.
    - Not fixed here, new entries: RC-281 (widget SSE keeps only the newest audio segment), RC-282 (legacy closing
      frame says `final:false`).
- **RC-272 to RC-274 (lab, pre-existing, Low, candidates; found 2026-11-26 by the RC-247 lab port's reviews, record
  `audits/rc247_lab_port_20261126/README.md`):**
  - **RC-272 (lab Go, a stored infinite `vision_search_stages`):** a profile `parser_config` holding a value Python
    reads as infinity (JSON `1e400`) cannot be decoded by any `entity.JSONMap` read of the row (`GetVisionSettings`,
    `ReadVisionState`); the RC-247 settings planner refuses such a stored value by name (`fork_vision_settings_stages`),
    before V22-8, where the fork's `int()` would raise only after its empty-dataset branch (sol code r1 #1). New values
    are bounded by the validator (2..3); no lab row holds such a value. Fix direction: none needed unless a writer
    other than the validated route appears.
  - **RC-273 (lab test harness, fake gateway gaps):** `vision_sidecar/harness/q1_fake_gateway.py` answers a `sparse`
    query on vision fixture points that carry no sparse vector (sol code r1 #6), so the S19 fallback golden carries
    sparse votes real Qdrant would not give; `harness/gen_retrieval_goldens.py` keeps its own copy of the fake with AND
    semantics and no `has_vector`, which would fail on an S23s body if ever driven at stages 3. Fix direction: one fake,
    vectors honoured per point.
  - **RC-274 (lab vs fork divergence, kept):** a chunk-zero schema change over a per-dataset vision collection that
    still holds points: the fork refuses the update (`drop_vision_idx_if_empty` raises); the lab treats the collection
    as populated (review_f_f finding 4) and lets the other steps decide. No point is lost either way (RC-247 plan sol r2
    R2-1, decided).
  - Production status: not applicable (lab only). Lab: open, candidates; RC-274 a recorded divergence.
- **RC-270 and RC-271 (fork tests, pre-existing, Low, candidates; found 2026-11-25 by prod's per-subtree
  `test/unit_test` sweep for the RC-247 follow-up `121177aa2`, reported by the ragflow_p1 session; neither imports a
  module RC-247 changed):**
  - **RC-270 (stale dtype pin):** `test/unit_test/deepdoc/test_text_provenance.py::test_the_hf_runtime_passes_its_dtype_on_every_device`
    fails with "docker/jina_runtime/server.py no longer sets MODEL_KWARGS['dtype']". Prod's `server.py` no longer
    has `MODEL_KWARGS` at all (last change `9d657566c`, invariant 239, the native jina-v4 loader), so the AST pin
    (test `:180-193`) targets a removed shape. Fix direction: re-target the pin at the new loader's dtype pass, or
    drop it if the loader pins its dtype elsewhere. Lab: the vendored test equals prod's; the vendored `server.py`
    predates `9d657566c` (still sets `MODEL_KWARGS`, 6 hits), so the lab copy fails only once that file is
    re-vendored.
  - **RC-271 (xdist-only failure):** `test/unit_test/rag/test_search_pagination.py` fails under `-n 6` and passes
    alone (123). Likely shared state between workers; not triaged. Lab: file vendored; lab runs are not xdist.
  - Also observed: `test_gaussdb_table_chunk_column_roles.py` 3 collection errors (`cannot import name 'Document'
    from 'api.db.db_models'`, stub drift); already RC-95.
  - Production status: open, candidates, not scheduled. Lab: open, candidates.
  - Production confirms (2026-11-28, batch 2b): `test_the_hf_runtime_passes_its_dtype_on_every_device` fails at
    fork HEAD.
- **RC-266 to RC-269 (fork, candidates; found 2026-11-25 by prod's RC-247 work (invariant 262, fork `7639b5cf2`),
  reported by the ragflow_p1 session):** fork line numbers are prod's; lab reach not yet read (read with the RC-247
  lab port).
  - **RC-266 (R1, multi-KB stages):** a query over several datasets reads `vision_search_stages` from
    `parser_configs[0]` only, so the other datasets' stages are ignored.
  - **RC-267 (R2, check-then-write windows):** the F-SET-17 settings check-then-save window, and the count-then-delete
    window inside `drop_vision_idx_if_empty` (RC-247 sol code r1 #1): a parse admitted after the active-parse check
    can write points between the count and the delete. Qdrant has no conditional delete. After RC-247 the stages step
    also reaches that helper.
  - **RC-268 (R3, legacy migration ignores stages):** `migrate_vision_legacy_collection.py --apply` copies the legacy
    collection's schema whatever the target dataset's stages are.
  - **RC-269 (R4, missing-key asymmetry):** the ingest overlay skips a dataset value of `None`, while the query and the
    U2 read treat a missing `vision_search_stages` as 2.
  - Also observed again during RC-247: RC-189 (2 failures in `test_update_document_name_only.py`).
  - Production status: open, candidates, not scheduled. Lab: open, candidates. Lab reach read 2026-11-26 with the
    RC-247 port (`audits/rc247_lab_port_20261126/plan.md`, U-R): RC-266 reaches (vendored `search.py:524`; its
    conflict guard does not compare stages; after RC-247 harmless per collection). RC-267 does not reach the lab's
    stage step or empty-dataset drop: the settings route holds the tenant index lock exclusively from before planning
    until the save, and every writer of a vision collection holds it (index calls, enrichment group writer, visual
    graph lease), which closes the count-then-drop race. **[Corrected 2026-12-05: false as stated. Delete, purge,
    toggles and the lab-data importer write without the tenant lock, and the visual graph build only reads. See
    RC-479's per-writer verdicts.]** A run admitted before the save read its config and settings
    generation from the same profile row (`forkrun/runner.go:411`, `:453`); the save bumps the generation in its
    transaction (`applyInTx`), and every index call re-checks the generation under the tenant lock before any write
    (`forkrun/sidecar.go:294-299`; enrichment `enrich.go:327`, visual graph `visualgraph.go:190`), so such a run fails
    `ErrSettingsChanged` instead of writing with the old stages. RC-268: no reach (the script is not vendored). RC-269 reaches the sidecar overlay as in prod (the
    lab's null rule covers four keys, not the six); no lab vision dataset has a null six-key.
  - Production status update (2026-11-27/28, fork `b92b6e154`, invariants 278-282; **DEPLOYED 2026-11-28**, batch 2):
    - RC-269 **FIXED** (stages and toolkit mirror the dataset at ingest: `VISION_DATASET_DEFAULTED_KEYS`). Lab: the
      sidecar overlay needs the same `VISION_DATASET_DEFAULTED_KEYS` mirror; not ported.
      Lab **FIXED and DEPLOYED 2026-11-28 15:35Z** (merge `ee4d944a8`): `b92b6e154`'s hunks on the lab bytes of
      `vision_rag.py` and `task_executor.py` (lab changes re-recorded), `canonical_plan.effective_vision_config` mirrors
      the rule (pins in `test_canonical_plan.py`, 6 mutants killed), plus `test_rc269_dataset_defaulted_keys.py`.
      Data check before deploy: every lab dataset that sets `vision_search_stages` also sets `vision_use_toolkit`.
    - RC-266 **FIXED**: a mixed multi-KB selection searches each group with its own stages and merges on its own
      score.
    - RC-268 **FIXED**: the legacy migration skips and exits non-zero for a 3-stage dataset without `vision_global`.
    - RC-267 **PARTIAL**, no code: the writer enumeration and design v1 are written; sol answered REVISE (a lease
      cannot stop an expired holder's in-flight Qdrant call, Qdrant and MySQL fail apart, a settings value is not a
      generation, and the chunk sync and structural backfill are missing). Operator decisions D-A..D-D are pending in
      the prod record `audits/prodbug_round4_20261025/rc267_vision_collection_fence_20261128.md`. Still open.
      Operator decision (relayed by prod 2026-11-28): D-A → (b), the collection generation in the collection name; the
      generation is the D-C revision and adds a knowledgebase column. Not implemented (prod's next session).
    - Prod step 3 (2026-11-28, fork `9d6823345`): name-format golden
      `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` (sha256 `07557b45…2de97f`, checked by the
      lab 2026-11-29): generation 0 `ragflow_{t}_{kb}_vision`, N ≥ 1 `ragflow_{t}_{kb}_g{N}_vision` (0..2147483647,
      no leading zero), legacy `ragflow_{t}_vision` owned by no dataset; open: non-hex id and empty `kb_id` refusal.
    - Prod step 4 (relayed by prod 2026-11-30; fork branch `rc267-step4`, commit `6a21c9db9`, **not deployed**; record
      `audits/prodbug_round4_20261025/rc267_step4_impl_ledger_20261130.md` on that branch): per-dataset vision
      collection generations (invariant 291). Golden v2: `rules.open` empty; decided (1) the encoder does not check
      the id shape, the parser is strict (32-character lowercase hex); (2) an empty `kb_id` is refused with and
      without a generation (new rows R4-empty-kb-without-generation, R5-empty-kb-with-generation), only an absent
      (null) `kb_id` gives the legacy name; encode and encode_refused rows asserted against the fork producer. Lab:
      vendor v2 and bind R4/R5 in Go (pending; RC-267 step 4 of "Waiting on others" is now unblocked). Closes in
      prod with the same deploy: RC-338 and RC-339 (prod C-2/C-3) and RC-342 (C-7). New candidates RC-357, RC-358.
      Lab: not vendored yet. No lab consumer until prod step 4 gives `vision_index_name` a generation; the lab
      vendors the golden and pins the Go name code against it with that step (cross-boundary golden).
    - **Prod step 4 deployed 2026-11-30** (relayed by prod; merge `781ac44d0`, ragflow_p1 HEAD `108911185`, later
      commits `117c2ca31`, `09faf43d6`, `108911185` test/docs only, checked read-only by the lab). Prod ALTER:
      `knowledgebase.vision_generation`, `task.vision_generation` (`int NOT NULL DEFAULT '0'`); gate
      `verify_vision_rebase.sh` EXIT 0; live read-only: all 8 prod vision collections are per-dataset generation-0
      names that round-trip `vision_index_name`, no legacy tenant-wide vision collection, sweep dry run drop 0 / keep 8.
      Golden v2 `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` sha256
      `afdcd4ef27925a74baf035f08620cece716fcc0bf5ab752c77917e030fa6249a` (lab re-checked on HEAD `108911185`; unchanged
      since `6a21c9db9`). RC-306 and RC-346 went live with this deploy. Lab: vendor v2 and bind R4/R5 (next).
- **RC-259 to RC-265 (fork + lab vendored, pre-existing, candidates; found 2026-11-24 by prod's RC-244 work, independent
  of the RC-244 code, reported by the ragflow_p1 session):** fork line numbers are prod's. Lab reach read 2026-11-25
  (status bullet below).
  - **RC-259 (RC-244 sol r2 B1, default-gather early resume):** a parent above `asyncio.gather(return_exceptions=False)`
    resumes when the first child settles (the error path today, the cancel path too after RC-244) while sibling
    `thread_pool_exec` workers still run, so the parent's cleanup can run under live workers. Example:
    `api/apps/restful_apis/agent_api.py:1011` gathers `FileService.upload_info` workers that read request files
    (`file_service.py:1111-1112`), which Quart closes at teardown. About 74 default-gather sites are unclassified. Fix
    direction: enumerate, then gather-and-settle (`return_exceptions=True` plus re-raise) at the parents that hold
    resources.
  - **RC-260 (shared DNS pin):** `pin_dns_global` has no per-holder ownership (`common/ssrf_guard.py:85-91`); a
    concurrent request to the same host removes the pin while another worker still resolves. Fix direction: a
    refcount or a token.
  - **RC-261 (nav lock lease never renewed):** the 30 s `RedisDistributedLock` lease in `delete_nav_node`
    (`api/apps/services/dataset_api_service.py:4291-4357`, `dataset_nav.py:65`) is not renewed during a long delete.
  - **RC-262 (swallowed outer cancel):** `_run_verification` turns an outer `CancelledError` into an error tuple on
    every path (`api/apps/services/provider_api_service.py:885-887`).
  - **RC-263 (RC-244 sol r2 N2, GraphRAG lease precedence):** `_RenewingLockLease.__aexit__`
    (`rag/graphrag/general/index.py`) raises `_lost_error` ahead of a caller cancel (the
    `if self._lost_error is not None: raise` before the `cancelled_while_draining` re-raise), so an enclosing
    `asyncio.timeout` or `gather` sees `GraphRAGExtractionError` instead of `CancelledError` when ownership was also
    lost.
  - **RC-264 (RC-244 sol code review F3, GraphRAG lease tracking reset skipped):** in
    `_RenewingLockLease.__aexit__`, if the renewal task ends with an `Exception` (for example `self._callback` raising
    inside `_renew_loop`'s except handler), `cancel_and_wait` (and the old `await self._renewal_task`) raises it, so
    `_persistent_store_tracking.__exit__` is skipped (it is not in a nested `finally`) and the exception replaces a
    `CancelledError` the owner was unwinding. Prod's sol probe: "S1 progress failure left tracker set: True".
  - **RC-265 (RC-244 sol code review F4, `rag_agent` think-log sink leak):** if the stream generator is closed from a
    different task, `reset_think_log_sink(token)` resets the `ContextVar` token in a foreign context;
    `rag/advanced_rag/think_log.py:92-95` swallows the `ValueError` (`except Exception: pass`), so the sink silently
    stays installed.
  - Production status: open, candidates, not scheduled. Lab: reach read 2026-11-25 (code reads, no lab run; record
    `audits/rc259_265_lab_reach_20261125/README.md`). RC-259: the prod shape (`chunk_post_processor.py:1286`) is
    reached only through `TaskHandler.handle`, which no sidecar entrypoint calls; the chunk path's gathers drain
    siblings on a child raise (not on a child cancel); some vendored sites are unclassified. RC-260, RC-261: no reach
    (Go's DNS check keeps no shared pin; Go's nav delete takes no lease). RC-262: Go's `verifyProviderModel` also
    reports a cancel as a verification failure (or success if a type already passed), but nothing is persisted (same
    cancelled context); Low, no fix.
    RC-263, RC-264, RC-265: code vendored, no reach (no sidecar entrypoint builds GraphRAG; the lab calls `rag_agent`
    with `stream=False`, so no think-log sink is set). The lab follows prod's fixes when vendored.
  - Production status update (2026-11-27/28; invariants 272-276). **DEPLOYED 2026-11-27 19:51:35Z** (batch 1,
    `32e0cbfe3`) unless noted:
    - RC-263 + RC-264 **FIXED** (invariant 272): `_RenewingLockLease.__aexit__` resets tracking in a nested `finally`,
      fails closed on a failed renewal task, and takes the owner's cancel count at entry (`uncancel`) so a caller
      cancel wins over a lost lease. Precedence: caller cancel, then user stop, then lease error. sol and astra SHIP.
      Lab: vendored code, no reach today. Lab vendored copy **FIXED 2026-11-28** (deployed 15:35Z, merge
      `ee4d944a8`): `rag/graphrag/general/index.py`, `rag/graphrag/utils.py`, `common/misc_utils.py` and
      `test_lock_lease.py` at `317a1ee02` (taken with RC-284, whose stub change made the old `test_lock_lease.py` fail).
    - RC-262 **FIXED** (invariant 273): the probe runs as a child task and the caller waits with `asyncio.wait`, so
      only a caller cancel raises `CancelledError`; a self-cancelled probe stays a failure tuple.
    - RC-265 **FIXED** (invariant 274): `context_with_think_log_sink` returns a copied context that only the drive task
      runs in; the token API is removed. Lab: vendor `think_log.py` and `dialog_service.py` together when porting.
      Lab vendored copy **FIXED 2026-11-28** (deployed 15:35Z, merge `ee4d944a8`): both at `317a1ee02` with the pin
      `test_rc265_think_log_sink_context.py`; no lab reach (non-stream `rag_agent`).
    - RC-260 **FIXED** (invariant 275): `_global_dns_pins` maps hostname to `{holder token: ip}`, and the newest live
      holder serves.
    - RC-259 **PARTIAL** (invariant 276): `common/misc_utils.gather_settled` at 8 resource-holding sites
      (`agent_api` `upload_agent_file`, `Canvas._run_batch`, the 4 `chat_model` `_exec_tool` batches, graphrag
      `insert_chunks_bounded`, `chunk_post_processor` `run_document_post_chunking_if_last` with
      `cancel_on_error=False`, and `_run_with_retry` drains tracked store ops). Behaviour change: `Canvas.close()` waits
      for running MCP tool calls on a client disconnect. The soft sites were fixed in `71044b47b` (invariant 276
      amended; record `rc259_soft_sites_20261128.md`): the `set_graph` node and edge batches, the wiki refine and the
      `wiki_incremental` canonical updates wait for every child. **DEPLOYED 2026-11-28** (batch 2). Other
      default-gather sites stay unclassified. Lab 2026-11-28 (merge `ee4d944a8`): partial — `gather_settled` and the
      graphrag sites vendored at `317a1ee02` (pins `test_rc259_gather_settled.py`, `test_rc259_soft_sites_graphrag.py`);
      the `agent_api`, `canvas`, `chat_model` and `chunk_post_processor` sites stay at their older commits
      (`test_rc259_store_ops_settle.py` not vendored).
    - RC-261 **FIXED** (batch 2, fork `b92b6e154`, invariants 278-282): new `rag/utils/lock_lease.py` `RenewingLockLease`
      around `delete_nav_node`, `upsert_dataset_nav_doc` and `remove_dataset_nav_doc`. **DEPLOYED 2026-11-28.**
- **RC-245 (fork, prod only, Low: the prod gate `verify_vision_rebase.sh` failed on stale lines; reported by the
  ragflow_p1 session 2026-11-22):**
  - Bug: two gate blocks failed while the code was correct.
    - Block 191 grepped `final_answer_cites = True`, which invariant 251 (`606afdaa5`, D-2) deliberately changed to
      `final_answer_cites = citations_requested`. The full gate failed at block 191 from 2026-11-20.
    - The repo-wide F821 sweep failed on five RC-232b step-4 evidence probes that run appended after a prelude
      (28 hits, since `8423507eb`).
  - Production status: **FIXED 2026-11-22** (fork `cf6e9ccf7`: block 191 greps the new line, gate EXIT=0;
    `2e2834842`: file-level `noqa` with the reason on the five probes, no behaviour change).
  - Lab: not reached. The lab has no mirror of the gate; `scripts/verify_vision_rebase.sh` is not vendored (pinned as
    not allowlisted in `vision_sidecar/test_vendor.py`).
- **RC-246 (fork + lab, pre-existing, Low, candidate: a chunk-method switch still resets upstream-owned keys that do
  not depend on the method; found 2026-11-22 by prod's RC-239 enumeration (C1), reported by the ragflow_p1 session):**
  - Where: the same switch branch as RC-239 (prod `update_dataset` in `api/apps/services/dataset_api_service.py`; lab
    `forksettings.DatasetChunkMethodBlock`).
  - Keys reset to the new method's defaults: `llm_id`, `tenant_llm_id`, `tag_kb_ids`, `metadata`, `enable_metadata`,
    `built_in_metadata`, `filename_embd_weight`, `overlapped_percent`, `pages`, `compilation_template_group_id`, `ext`,
    `task_page_size`.
  - Not a plain bug: upstream's own HTTP contract resets the config to the method defaults on a switch, so carrying
    these keys changes upstream API behaviour. Needs an operator decision; not folded into RC-239.
  - Production status: **closed, intended behaviour** (operator decision 2026-11-23, prod handover `382cda776`): keep
    upstream's reset on a chunk-method switch; no fix in prod or lab. Lab: closed, intended behaviour (the lab's Go
    branch keeps the same reset).
- **RC-247 (fork + lab vendored, pre-existing, Low/Medium, candidate: six vision ingestion keys outside
  `VISION_PARSER_CONFIG_KEYS` never reach already-uploaded documents; found 2026-11-22 by prod's RC-239 enumeration
  (C2), reported by the ragflow_p1 session):**
  - Keys: `vision_use_toolkit`, `vision_pool_strategy`, `vision_pool_max_rows`, `vision_autocrop`,
    `vision_autocrop_threshold`, `vision_search_stages`.
  - Where (prod): ingestion reads them from the document snapshot via `_effective_vision_parser_config`
    (`rag/svr/task_executor.py:438-470`), which overlays only `VISION_PARSER_CONFIG_KEYS` (readers `:1474-1478`,
    `:1110`, `artifact_enrichment.py:1727`, `:1761`).
  - Bug: a dataset change of these keys never reaches documents that are already uploaded. `vision_search_stages` and
    `vision_use_toolkit` are also read from the dataset at query time (`rag/nlp/search.py:601-602`), so the query side
    can ask for 3-stage or global vectors that old documents were never encoded with. Same class as the old
    `vision_adaptive_scope` drop.
  - Lab reach (confirmed by code read, 2026-11-22): the keys are read from the document snapshot at ingest (Go
    `forkrun` `PlanConfigs` passes the profile only as `kb_parser_config`), and from the dataset at query time
    (vendored `search.py:601-602`). Nuance: a document with no `fork_document_config` row falls back to the profile,
    so it does pick up the change on its next parse.
  - Fix direction: needs a design (propagate these keys to the document snapshots, or overlay them at ingest like
    `VISION_PARSER_CONFIG_KEYS`; the query side must not ask for vectors a document lacks).
  - Production status: open, **fix decided** (operator 2026-11-23, prod handover `382cda776`): ingest overlays the six
    keys from the dataset like `VISION_PARSER_CONFIG_KEYS`, and a query asks only for vectors the document has. Prod
    writes the design; prod order RC-243, RC-244, RC-251, RC-247. Lab: open; reach confirmed in code, not reproduced
    live. The lab ports prod's design; the port must cover Go's ingest path (`forkrun` `PlanConfigs`) and the profile
    fallback for documents without a `fork_document_config` row.
  - Update 2026-11-25: operator ruled D-1..D-4 all (a). Prod: **FIXED, committed, not deployed** (fork `7639b5cf2`,
    invariant 262; design `audits/prodbug_round4_20261025/rc247_design_20261125.md`; pins 30 + 11 + 26, mutants
    28/28, sol code r1 APPROVE WITH CHANGES applied; a `ragflow_test` restart needs the operator's OK). Lab port (from
    prod's message): the six keys in Go `forkrun` `PlanConfigs` from the dataset with the profile fallback; vendor
    `dataset_api_service.py`, `qdrant_conn.py` and the carried `vision_rag.py`, `artifact_enrichment.py` and backfill scripts; Go gateway
    `checkMaxSim`/`parseFilter` admit U3's two-prefetch `has_vector` shape; Go `planForkVisionSteps` gets the U2
    owner-collection table; precondition: no lab dataset at stage 3 on a collection without `vision_global`. Follow-ups
    RC-266..269.
  - Lab precondition read 2026-11-25 (read-only; lab MySQL `fork_dataset_profile`, qdrant-go `172.20.0.2`): two live
    datasets are at stage 3, `a23e8bff…` (`gv-o2-stages3`) and `199eae84…` (`gv-smoke170-stages3`); both per-KB
    `_vision` collections carry `vision_dense`, `vision_global` and `vision_late` (10 points each). Holds; the other 25
    are at 2 or unset. Lab port: open, next unit.
  - Lab: **FIXED and DEPLOYED 2026-11-26** (merge `8f4460622`, binary `475d3e532f4dcfc2`, services restarted
    13:57:22Z; record `audits/rc247_lab_port_20261126/README.md`, rebase prompt L81). Vendor up to `121177aa2`
    (`vision_rag.py` and `dataset_api_service.py` as lab changes with `7639b5cf2`'s hunks); Go key sets follow the six
    keys (no `PlanConfigs` change: the sidecar overlays from the profile); `planForkVisionSteps` stage step on the
    owner's collection with an exact whole-collection count; gateway S23s replaces S23 (shared golden recorded from the
    worker). Live: a populated stage-2 throwaway refused 2→3 with the stage-step text (stages kept 2); a stage-3
    throwaway (collection with `vision_global`) answered a stub turn admitted as `vision_query_S23s`, refusals `[]`;
    retrieval smoke 3/3; logs clean. Kept divergence RC-274; new candidates RC-272, RC-273.
- **RC-248 (fork, pre-existing, Low, candidate: the upstream HTTP chunk-method switch tests are red against the fork;
  found 2026-11-22 by prod's RC-239 enumeration (C4), reported by the ragflow_p1 session):**
  - Where: `test/testcases/test_http_api/test_dataset_management/test_update_dataset.py:795-839` (prod).
  - Bug: the assertions expect exactly 4 keys after a switch. The fork's method defaults also carry 13 vision keys
    (`api/utils/api_utils.py:446-461`), so these tests fail against the fork. RC-239 leaves this unchanged.
  - Evidence: by code read; not run live (needs a server).
  - Production status: **fixed** (test-only, nothing to deploy) in fork `d08d96219` (invariant 255 bullet and gate
    guard; reported by the ragflow_p1 session 2026-11-27). The 3 HTTP-tier switch cells and, with the same cause,
    `restful_api/test_datasets.py::test_dataset_update_parser_config_with_chunk_method_change_contract` (Python branch)
    expect `with_fork_method_defaults` (`test/testcases/configs.py`): upstream's 4 qa keys, 11 fixed vision defaults,
    and `vision_sparse_mode`/`vision_sparse_model_id` from the dataset's stored config (env-driven on the server).
    Pin `test_api_tier_switch_expectation_matches_the_server` (`test_dataset_api_service.py`), mutants M1-M3 killed;
    sol r1 SHIP. The live API-tier run is UNVERIFIED (needs a non-prod server). Review F3 (pre-existing): the HTTP-tier
    cells have no `IS_GO_PROXY` branch and raise `KeyError` under a Go proxy (before: an assertion failure).
  - Lab: no reach (re-checked 2026-11-27): the lab tree carries neither the HTTP-tier file nor a `restful_api` tier;
    its only dataset test tier is `test/testcases/test_sdk_api/` (an older upstream `test_update_dataset.py`, 383
    lines, no chunk-method switch cells).
- **RC-278 (fork, upstream-owned test, pre-existing, Low, candidate: the SDK-tier chunk-method switch cells are red
  against the fork; found 2026-11-27 by prod's RC-248 work, reported by the ragflow_p1 session):**
  - Where: prod `test/testcases/test_sdk_api/test_dataset_mangement/test_update_dataset.py:690-735` compares against
    `DataSet.ParserConfig(client, {image_context_size, table_context_size})`.
  - Bug: the expectation leaves out raptor/graphrag, and the fork SDK's client-side vision defaults
    (`vision_sparse_mode="off"`, `sdk/python/ragflow_sdk/modules/dataset.py:23-47`) differ from the server's
    env-driven values, so the cells fail against the fork for more than the vision keys.
  - Production status: open, candidate (not fixed). Lab: no reach (the lab's SDK-tier file has no switch cells;
    checked 2026-11-27).
  - Production status update: **FIXED in the fork** (test-only) at `fc9848db9` (invariants 283-285); **DEPLOYED
    2026-11-28** (batch 2; nothing runtime changed).
- **RC-279 (fork, upstream-owned tests, pre-existing, Low, candidate: the `DEFAULT_PARSER_CONFIG` equality tests are red
  against the fork; found 2026-11-27 by prod's RC-248 work, reported by the ragflow_p1 session):**
  - Where: prod `test_http_api/.../test_update_dataset.py:781, :792`, `test_create_dataset.py:650-664`, and the SDK and
    restful equivalents compare against `DEFAULT_PARSER_CONFIG`.
  - Bug: the constant leaves out the naive raptor/graphrag defaults and all 13 vision keys and embeds a CI `llm_id`;
    the gap is wider than the fork's keys.
  - Production status: open, candidate (not fixed). Lab: no reach found: `test/testcases/configs.py:48` defines the
    constant, and no lab test reads it (checked 2026-11-27).
  - Production status update: **FIXED in the fork** (test-only) at `fc9848db9` (invariants 283-285); **DEPLOYED
    2026-11-28** (batch 2; nothing runtime changed).
- **RC-280 (fork, pre-existing, Low-Medium, candidate: a document delete drops the dataset's `parser_config.field_map`
  one document early; found 2026-11-27 by the lab RC-183 design's sol plan review, confirmed by reading at ragflow_p1
  `f1fefb0ee`):**
  - Where: `delete_docs` → `remove_document` deletes the row first (`api/db/services/document_service.py:809`,
    `delete_document_and_update_kb_counts`); `count_by_kb_id` then counts the documents that remain and
    `api/db/services/file_service.py:1153-1157` subtracts 1 again. The count also takes DONE documents of every parser,
    not only table ones (`document_service.py:632-646`). Same family: the run reset `document_service.py:2245-2251`.
  - Bug: with two DONE table documents, deleting one drops the map, so text-to-SQL stops for the table that remains;
    conversely a non-table DONE survivor keeps a stale map.
  - Fix direction: drop the map only when no DONE table document remains after the delete, without the second
    decrement. Pins: delete one of two (kept), delete the last (dropped), a non-table DONE document as the only
    survivor (dropped).
  - Production status: open, candidate (sent to the ragflow_p1 session 2026-11-27). Lab: no reach (no Go writer of
    `field_map`, RC-183); the RC-183 design takes the correct count.
  - **Production status update: FIXED in the fork** at `fc9848db9` (invariants 283-285): the `field_map` is dropped
    only when no DONE or RUNNING table document holds it, under the KB row lock, in every deleter, the run reset and
    the account cleanup. Residuals R2 and R3 keep extra columns in narrow sequences. **DEPLOYED 2026-11-28** (batch 2).
- **RC-281 (lab web + fork web, pre-existing, Low, suspected: the shared/widget chat SSE path keeps only the newest
  `audio_binary`; found 2026-11-27 by the RC-276 astra review, F2):**
  - Where: `web/src/hooks/logic-hooks.ts:366-372` (lab) has no per-segment audio buffer like the main chat's
    `mergePendingChunk`; if React batches several frames from one network read into one render, the earlier segments
    are never played. Same class as RC-249 on another path.
  - Effect: suspected, not observed (no TTS model in the lab, no browser run).
  - Fix direction: queue each frame's audio segment as the main chat does. Production status: not checked (the fork's
    shared path has the same hook unless changed). Lab: open, candidate.
  - Production status update (lab code read 2026-11-28): the fork's `useSendMessageWithSse` has the same newest-wins
    `audio_binary` (fork HEAD `logic-hooks.ts`, only the answer-merge differs), so RC-281 applies to the fork; reach:
    the chat share page (stream audio plays there: `showLoudspeaker={false}` hides only the button, `SpeechPlayer`
    falls back to `new Audio()`) and the multi-chat box. Port: the lab fix below. Production status: open, candidate.
  - **Lab: FIXED 2026-11-28** (branch `lab/rc275-web`, record `audits/rc275_rc281_web_20261128/`, rebase prompt L93):
    each audio frame gets a module-wide id and joins a pending buffer; every answer carries the undelivered segments
    under the newest id; a commit with answer text drops them in a layout effect; a send starts with no pending audio,
    no old text and no stale 1 s reset (the last also fixes a text defect: a send within 1 s of the previous stream's
    end merged onto the old text and was blanked mid-stream). Pins: `use-send-message-with-sse-audio.test.tsx` (20),
    `use-send-single-message-audio-seq.test.tsx` (2); mutants M1-M8 killed; sol design r1 and code r1 SHIP WITH FIXES
    (folded). Not exercised with a TTS model or a browser.
  - Residual (pre-existing, Low): two overlapping sends on one hook instance share one answer and one buffer (the
    share page's mount handshake under dev StrictMode, or a handshake racing a user send); the second send's reset
    clears the first's pending audio. The handshake carries no audio. Candidate, not scheduled.
- **RC-282 (lab Go, pre-existing, Low, candidate: the legacy stream's closing frame says `final:false` and carries the
  joined deltas; found 2026-11-27 by the RC-276 sol r2 review):**
  - Where: `internal/service/chat_session.go:~1563`, `:~2188`: the legacy closing frame is built by `structureAnswer`
    (`final:false`) with `fullAnswer`; Python's `final_chunk = {**final_answer, ...}` keeps `final:true` and the final's
    visible answer (`api/apps/restful_apis/chat_api.py:1846-1849`).
  - Effect: a legacy client that applies the final text only when `final:true` misses the decorated answer (client
    impact suspected). Fix direction: the closing frame takes `final:true` and the final answer as Python does, with a
    pin in `chat_session_stream_audio_test.go`. Production status: not applicable (Go path). Lab: **FIXED 2026-11-29**
    (merge `20e75a456`, rebase prompt L95): the closing frame says `final:true`, carries the final's answer as the
    native final sends it (the visible part of the streamed text only when the final has none) and the final's
    `prompt`, `created_at`, `chat_id`; pin `TestChatCompletionsLegacyClosingFrameIsTheFinal`, mutants M1-M6 killed; sol
    r1 SHIP WITH FIXES (F1 folded: no second strip of an authoritative final), r2 SHIP. **DEPLOYED 2026-11-29
    21:08Z** (binary `32d0999d`, record `audits/rc282_344_343_deploy_20261129/`; a stub legacy turn shows the closing
    frame `final:true` on the wire). Kept: the legacy error path's extra `final:false` error frame (upstream). The reasoning strip
    itself is RC-350.
- **RC-283 (lab Go tests, pre-existing, Low, candidate: the link-race MySQL pin checks only counts; found 2026-11-27 by
  the RC-126 sol review, F6):**
  - Where: `internal/service/document/link_race_mysql_integration_test.go:193-199` (`linkRows`) counts documents,
    File rows and mappings, but not that the mapping points at the copied file, that file's parent folder, or that the
    copied object exists. Fix direction: assert those three. Production status: not applicable. Lab: **FIXED
    2026-11-29** (merge `3d8004663`, test-only): `assertLinkWhole` in the rename race checks mapping → copied File row
    (not a folder), its parent = the fixture's dataset folder id, its location = the copy's, and the copy is the only
    object in the target bucket; `-tags integration` on lab MySQL green (both routes hit the link-victim branch);
    production mutants N1 (parent), N2 (mapping), N3b (location), N4 (object elsewhere), N5 (stray second object)
    killed, N3 (`Location=&name`) equivalent in this fixture; sol r1 SHIP WITH FIXES (F1, F2 folded).
- **RC-284 (fork + lab vendored, pre-existing since `36dead2ca`, Low-Medium, candidate fixed in prod: `RedisDistributedLock` built its lock with `thread_local=True`, so a lease acquired or renewed from another thread failed; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `RedisDistributedLock` built a valkey `Lock` with `thread_local=True`; the GraphRAG `_RenewingLockLease`
    acquires and renews through `thread_pool_exec`, so `renew()` answered False off the acquiring thread and the lease
    failed closed at its first renewal; `lock.lock.owned()` likewise. Not observed in prod logs.
  - Production status: **FIXED in the fork 2026-11-28** at `b92b6e154` (`thread_local=False`, invariant 282);
    **DEPLOYED 2026-11-28** (batch 2). Lab: not checked (vendored `redis_conn.py`). Lab 2026-11-28: no reach (the
    sidecar patches `RedisDistributedLock` in both lab users, `canonical_enrich.py`, `canonical_vg.py`); vendored for
    parity at `317a1ee02` with `test_rc284_lock_token_threads.py` (deployed 15:35Z, merge `ee4d944a8`).
- **RC-285 (fork + lab vendored, upstream code in the fork, pre-existing, Medium, root candidate of RC-129: the PDF text-layer encoded word space is dropped after characters outside `[0-9a-zA-Zа-яА-Я]`; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the text-layer join in `deepdoc/parser/pdf_parser.py`. An encoded word space after Ukrainian і/ї/є,
    accented Latin, Greek or closing punctuation was dropped, so words fused.
  - Production status: **FIXED in the fork 2026-11-28** at `11db0f569` (invariant 286): the rule is now Unicode
    Line_Break ID/SA/CJ (record `rc129c1_text_layer_space_20261128.md`); **DEPLOYED 2026-11-28** (batch 2). RC-129's
    measured-gap rule stays blocked by data. Lab (2026-11-28): not affected. The Go port (`LineToTextBox`,
    `layout/chars_boxes.go:248`) and the vendored RC-128 `_chars_text` (`pdf_parser.py:805-836`) keep every encoded
    space; probed for Ukrainian, accented Latin, Greek and closing punctuation. Porting invariant 286 into the vendored
    copy must be reconciled with the RC-128 rewrite (the fork patch targets the old `__ocr` loop); the lab keeps an
    encoded space after Han, which the fork now drops. Report-only: Go's geometric-gap recovery uses a CJK script check
    (`pdf.IsCJK` includes Hangul), not Line_Break; `mergeTwoBoxes` (`layout/layout.go:611`) always inserts a space.
    Lab 2026-11-28: not ported with the `317a1ee02` re-vendor (the patch targets the old `__ocr` loop; porting would
    newly drop the encoded space after Han); deferred to one design with RC-329.
    **Lab: PORTED and DEPLOYED 2026-11-28** with RC-329 (merge `8f4a5ef6d`): the fork's `_keeps_text_layer_space`
    verbatim in the vendored `_chars_text` (on a `" "` glyph; the next geometric gap is suppressed after a drop, else
    the CJK-only geometry guard re-adds a Thai space), and the same rule in Go `LineToTextBox` over a class table
    generated from the lab image's `regex` 2025.11.3 / Unicode 15.1.0 (56 fork vectors + 6 lab cells, one golden on
    both sides). The lab's keep-after-Han was incidental and is gone. Divergences kept (recorded): NBSP/tab outside
    the predicate (the fork appends the glyph itself, the lab one `" "`), Go leading in-box space after a Han
    neighbour.
- **RC-286 (fork, pre-existing, Low, candidate: a user delete races a link or upload into the deleted tenant's still-existing dataset, so the document survives under a missing dataset; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: user delete against the link and upload paths (astra F2 on the RC-171/172/152/126/193 commit `8d891d91b`).
  - Production status: open, candidate. Lab: not checked.
- **RC-287 (fork, pre-existing, Low, candidate: a dangling mapping that the RC-152 row step deletes with its File can be one whose Document a connector sync re-creates meanwhile; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the RC-152 File-locked row step (fork `8d891d91b`).
  - Production status: open, candidate. Lab: not checked.
- **RC-288 (fork, pre-existing, Low, candidate: `new_a_file_from_kb`, `init_knowledgebase_docs` and `init_skills_folder` call `connection_context` inside `DB.atomic` on duplicate folders, and peewee raises, so the dedup never completes; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the three functions named above. Prod has 0 duplicates.
  - Production status: open, candidate. Lab: not checked.
- **RC-289 (fork, pre-existing, Low, candidate: two LOCAL Files in one folder with identical bytes share one object, so removing one breaks the other; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the fork's LOCAL file storage location.
  - Production status: open, candidate. Lab: not checked.
- **RC-290 (fork, pre-existing, Low, candidate, unverified reviewer claim: `delete_user_data` step 1.1.1 in MinIO single-bucket mode raises `TypeError`; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `delete_user_data`, step 1.1.1, MinIO single-bucket mode.
  - Production status: open, candidate (not verified). Lab: not checked.
- **RC-291 (fork, pre-existing, Low, candidate: a dataset delete removes no source object and no bucket; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the fork's dataset delete (`dataset_api_service.py`).
  - Production status: open, candidate. Lab: not checked.
- **RC-292 (fork web, pre-existing, Low, candidate: the agent audio driver and the legacy per-chunk SSE driver also feed identical audio once, and `SpeechPlayer` drops audio present at mount or fed before `sourceopen`; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the same class as RC-275 on the agent audio driver and the legacy SSE driver, and `SpeechPlayer`.
  - Production status: open, candidate. Lab: not checked (see RC-275, RC-281).
  - Lab 2026-11-28 (RC-275/281 sol reviews, F1/F3): the mount gap reaches the lab main chat with a lab-only trigger.
    The lab request sends only the question, so the first flush swaps the placeholder id for the server turn id
    (`chat-stream/store.ts:253-266`); the virtualizer key changes, the row remounts and its feed runs before the
    player exists, so the first audio flush of an answer without reasoning is not played (the fork keeps its client
    id). A streaming row scrolled out of view likewise remounts without a player (fork the same). Fix with the
    player-readiness design (a pending feed retried once the player and `sourceopen` are ready, without replaying a
    fed flush). Lab: open, candidate.
  - Lab **FIXED and DEPLOYED 2026-11-29 10:11Z** (merge `da41bb363`, web `dist-da41bb363`, rollback
    `dist-9bb7ae214`; record `audits/rc292_player_readiness_20261129/`, rebase prompt L94): `useSpeech` queues a flush
    with an id until the player's `init()` resolved and drains it as one feed; a module-level record of fed ids lets
    a remount feed an unplayed flush only while the row is streaming (`MessageItem` `loading`) and skip a played one;
    the unmounting player is destroyed; both drivers draw ids from one sequence. Scope: the lab's id-bearing drivers
    (`run-stream.ts`, the legacy SSE hook); the fork side (agent driver, `next-message-item`) is prod's, and the lab
    design is the shape to mirror. Residuals (design §5): library `destroy()` leaves its append cache on an opened
    player; a fresh row whose first commit already carries the stream end does not play its final flush (as before);
    AudioContext decode order. Pre-existing, not fixed: a `read()` rejection in read-aloud is unhandled.
  - Production status (prod, 2026-11-29): queued after RC-346; prod mirrors lab design v3 on `message-item/hooks.ts`;
    the agent driver's flush id is prod's open decision.
- **RC-293 (fork, pre-existing, Low, candidate: chunk feedback's 0-100 clamp makes a thumb flip non-invertible; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the chunk feedback service clamp (see RC-131). Prod reach none (`CHUNK_FEEDBACK_ENABLED` unset).
  - Production status: open, candidate. Lab: not checked.
- **RC-294 (fork, pre-existing, Low, candidate: `_naive_vertical_merge` always inserts a space (CJK lines, line-end hyphens), and the plain-text table renderer and the `qa.py` answer accumulator glue box texts; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `_naive_vertical_merge`, the plain-text table renderer, the `qa.py` answer accumulator (see RC-129, RC-285).
  - Production status: open, candidate. Lab: not checked.
- **RC-295 (fork, pre-existing, Low, candidate: RC-127 sibling readers parse the evidence header unanchored; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `follow_up.py:106/206/377`, the `dialog_service` catalog gate (~3362), `generator.py:43`,
    `evidence_units.py:237` (collapsed whitespace).
  - Production status: open, candidate. Lab: not checked.
- **RC-296 (fork tests, pre-existing, Low, candidate, test-only: three test-hygiene defects; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `rag/conftest.py` leaks a session-wide `pdf_parser` stub; `test_delete_datasets.py` fails alone (the
    `PipelineTaskType` stub lacks `STRUCTURE_GRAPH`); `test_file_routes.py` has 11 ImportErrors on `owns_file_row`.
  - Production status: open, candidate. Lab: not checked.
- **RC-297 (fork, pre-existing, Medium, candidate: a renew call in flight when `_RenewingLockLease.__aexit__` cancels the renewal task can return False and be dropped, so a phase can report success after ownership was lost; found 2026-11-27 by the ragflow_p1 session's window work, sol review of RC-263/264):**
  - Where: the GraphRAG `_RenewingLockLease` (`rag/graphrag/general/index.py`).
  - Production status: open, candidate. Lab: not checked (vendored code, no reach today per RC-263).
- **RC-298 (fork, pre-existing, Low, candidate: `rag/graphrag/entity_resolution.py:158-163` calls `t.cancel()` on coroutine objects; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `rag/graphrag/entity_resolution.py:158-163`; unreachable today.
  - Production status: open, candidate. Lab: not checked.
- **RC-299 (fork, pre-existing, Low, candidate: RAPTOR's insert path publishes task progress -1 while the structure compile still runs; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: the RAPTOR insert path.
  - Production status: open, candidate. Lab: not checked.
- **RC-300 (fork, pre-existing, Low, candidate: `assert_url_is_safe` resolves through the pin patch, so validation during a live pin does not see current DNS; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `common/ssrf_guard.py` (see RC-260).
  - Production status: open, candidate. Lab: not checked.
- **RC-301 (fork, pre-existing, Low, suspected: `chunk_service.py:287` a replayed image put may finish after the terminal purge; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `chunk_service.py:287`.
  - Production status: open, candidate (suspected). Lab: not checked.
- **RC-302 (fork tests, pre-existing, Low, candidate, test-only: six unit files fail alone on unrelated stub drift and pass batched; found 2026-11-27 by the ragflow_p1 session's window work):**
  - Where: `test_get_agent_session`, `test_attachment_download_missing_blob`, `test_generator_message_fit_in`,
    `test_vision_figure_prompt`, `test_wiki_empty_eligible_message`, `test_pdf_garbled_detection`.
  - Production status: open, candidate. Lab (noted 2026-12-04, RC-408 lab unit): the vendored
    `test_pdf_garbled_detection.py` does not collect in the lab's `forktest.sh` either
    (`ModuleNotFoundError: No module named 'common.constants'; 'common' is not a package`, same at HEAD). Its
    `_spaced` cells were run through a verbatim substitute script (7 of 7). Not classed.
    Lab 2026-12-06 (R1 re-vendor at `de13f98db`): the vendored file now collects and passes alone in `forktest.sh`
    (75 passed); the fork's `a05090c0f` import guard is the change. The other five files are not in R1.
- **RC-303 (fork, pre-existing, Low, candidate: the Replicate stream drain is silent; found 2026-11-28 by the ragflow_p1 session's window work, RC-252..257 family):**
  - Where: the Replicate chat model's stream drain (no liveness report, see RC-252).
  - Production status: open, candidate. Lab: not checked.
- **RC-304 (fork, pre-existing, Low, candidate: Baidu sync `chat_streamly` returns a tuple inside a generator; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `BaiduYiyanChat.chat_streamly` (see RC-252).
  - Production status: open, candidate. Lab: not checked.
- **RC-305 (fork, pre-existing, Low, candidate: Baidu async errors are not logged; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `BaiduYiyanChat.async_chat_streamly` (see RC-252).
  - Production status: open, candidate. Lab: not checked.
- **RC-306 (fork, pre-existing, Low, candidate: Fish Audio TTS runs with `timeout=None`; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `tts_model.py` (see RC-254). Operator decision (relayed by prod 2026-11-28): a bounded timeout.
  - Production status: **FIXED in the fork 2026-11-28** at `1b6c917a6` (invariant 289): `FishAudioTTS._STREAM_TIMEOUT
    = 60`, passed as `timeout=` (httpx scalar: connect/write/pool and per read, not a total deadline); pins
    `test/unit_test/rag/llm/test_rc306_fish_audio_timeout.py` t1-t5 (real local HTTP server, 5/5 mutants killed);
    record `audits/prodbug_round4_20261025/rc306_fish_audio_timeout_20261128.md`. **Deployed 2026-11-30** with the
    RC-267 step 4 restart (merge `781ac44d0`, relayed by prod). Prod reach none (0 Fish Audio `tenant_llm` rows, 0 tenants with a `tts_id`).
  - Lab (2026-11-28): not affected. Go's Fish Audio client bounds every call with a context deadline
    (`internal/entity/models/fishaudio.go:139/216/280/348/411`); the vendored `rag/llm/tts_model.py` has no sidecar
    caller (Go owns TTS). It follows with the next vendor of that file.
- **RC-307 (fork, pre-existing, Low, candidate: TTS cache hits and the `expand_vision_hits` image load report no liveness; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the TTS cache path and the image load in `expand_vision_hits` (see RC-254, RC-255).
  - Production status: open, candidate. Lab: not checked.
- **RC-308 (fork, pre-existing, Low, candidate: the cv OpenAI clients have no timeout and no `max_retries`; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the cv OpenAI client constructors in `cv_model.py` (see RC-256).
  - Production status: open, candidate. Lab: not checked.
- **RC-309 (fork, pre-existing, Low, candidate: Bedrock rerank pagination is silent; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the Bedrock rerank model (see RC-257).
  - Production status: open, candidate. Lab: not checked.
- **RC-310 (fork, pre-existing, Low, candidate: a slow HuggingFace rerank batch outlives its per-read timeout; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `HuggingfaceRerank.post` (see RC-257).
  - Production status: open, candidate. Lab: not checked.
- **RC-311 (fork, pre-existing, Low, candidate: C-1, a dataset vision config stored as `{}` lets the document snapshots decide; found 2026-11-28 by the ragflow_p1 session's window work, RC-266/267 family):**
  - Where: the dataset vision config read (see RC-266, RC-267).
  - Production status: open, candidate. Lab: not checked.
- **RC-312 (fork, pre-existing, Low, candidate: C-2, a cascade is sent to a vision-off dataset that still has points; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the multi-KB vision query path (see RC-266).
  - Production status: open, candidate. Lab: not checked.
- **RC-313 (fork, pre-existing, Low, candidate: C-3, the prefetch k, threshold, rescore, topk and candidate_k come from the first config; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the multi-KB vision query path (see RC-266).
  - Production status: open, candidate. Lab: not checked.
- **RC-314 (fork, pre-existing, Low, candidate: C-4, duplicate points mix their rank and payload; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the vision query fusion (see RC-266).
  - Production status: open, candidate. Lab: not checked.
- **RC-315 (fork, pre-existing, Low, candidate: C-6, `spin_acquire` blocks the event loop; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `spin_acquire` (see RC-267).
  - Production status: open, candidate. Lab: not checked.
- **RC-316 (fork, pre-existing, Low, candidate: C-7, concurrent dataset config saves lose an update; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the dataset config save (see RC-267, RC-320).
  - Production status: open, candidate. Lab: not checked.
- **RC-317 (fork, pre-existing, Low, candidate: C-8, the legacy vision migration ignores quantization; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `migrate_vision_legacy_collection.py` (see RC-268).
  - Production status: open, candidate. Lab: not checked.
- **RC-318 (fork, pre-existing, Low, candidate: C-9, `delete_nav_node` compares the tenant id against the owner index; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `delete_nav_node` (see RC-261).
  - Production status: open, candidate. Lab: not checked.
- **RC-319 (fork, pre-existing, Low-Medium, candidate: the `field_map` root fix, per-document maps, is not done; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `parser_config.field_map` (RC-280 keeps the dataset-level map correct but its residuals R2 and R3 remain).
  - Production status: open, candidate. Lab: not checked.
- **RC-320 (fork, pre-existing, Low, candidate: unlocked `parser_config` writers; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the writers of the dataset `parser_config` that take no KB row lock (see RC-280, RC-316).
  - Production status: open, candidate. Lab: not checked.
- **RC-321 (fork, pre-existing, Low, candidate: `delete_user_data` and the `doc_num` counter per dataset (reported without detail); found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `delete_user_data` (see RC-152, RC-280).
  - Production status: open, candidate. Lab: not checked.
- **RC-322 (fork, pre-existing, Low, candidate, dead code: `KnowledgebaseService.delete_field_map` is unused; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `KnowledgebaseService.delete_field_map` (see RC-280).
  - Production status: open, candidate. Lab: not checked.
- **RC-323 (fork SDK, pre-existing, Low, candidate: `DataSet.ParserConfig(client, {})` overrides `VISION_SPARSE_MODE`; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `sdk/python/ragflow_sdk/modules/dataset.py` (client-side vision defaults, see RC-278).
  - Production status: open, candidate. Lab: not checked.
- **RC-324 (fork, pre-existing, Low, candidate: `duplicate_name` appends "(n)" ignoring `DATASET_NAME_LIMIT`, so a taken name at the limit fails the INSERT; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `duplicate_name` in `knowledgebase_service` (see RC-172 G-1).
  - Production status: open, candidate. Lab: not checked.
- **RC-325 (fork, pre-existing, Low, candidate: `init_knowledgebase_docs` backfills File and File2Document through the unguarded `add_file_from_kb`, so a dataset delete in between leaves a dangling File and mapping; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `init_knowledgebase_docs`, `add_file_from_kb` (see RC-126 G-3, RC-172).
  - Production status: open, candidate. Lab: not checked.
- **RC-326 (fork, pre-existing, Low, candidate, partly verified: the file manager can rename a dataset folder so it no longer matches the dataset identity; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `file_api_service.py` ~735 (the RC-126 folder identity is tenant, name and kb folder).
  - Production status: open, candidate. Lab: not checked.
- **RC-327 (fork tests, pre-existing, Low, candidate, test-only: unit-test stub drift; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: `test_structure_rows_excluded_inv229.py` and `test_dataset_structure_merger.py` fail with `ImportError 'LLM'
    from agent.component` when run after other files in one process; they pass alone.
  - Production status: open, candidate. Lab: not checked.
- **RC-328 (fork, pre-existing, Low, candidate: further candidates listed in the prod records; found 2026-11-28 by the ragflow_p1 session's window work):**
  - Where: the "Register candidates" sections of `rc259_soft_sites_20261128.md` and `rc129_measured_gap_20261128.md`
    in `/home/jo/rf/ragflow_p1/docs/develop/audits/prodbug_round4_20261025/` (read-only for the lab); not yet split
    into entries.
  - Production status: open, candidates. Lab: not checked.
- **RC-329 (lab Go, pre-existing, Low-Medium, candidate: an encoded space glyph in the gap between two same-line
  detect boxes is dropped, so `TextMerge` fuses the words; found 2026-11-28 by the lab RC-129 unit):**
  - Where: `matchCharsToBoxes` skips a char that overlaps no detect box, and `charsOutsideDetectBoxes`
    (`internal/deepdoc/parser/pdf/parser_ocr.go:367`) skips whitespace chars, so a space in the gap is consumed by
    neither. Probe: `"рукописної па"` split across two boxes → `["рукописної" "па"]`, uncovered 0; a space inside either
    box survives.
  - Fix direction: assign an uncovered space glyph to the adjacent same-line box (restores a space the PDF encodes, so
    it cannot space a mid-token split); its own unit with pins. Do this before any measured-gap rule (RC-129).
  - Production status: the Go half is not applicable (Go-only code); **the vendored copy has the same defect and
    worse** (2026-11-28 probe: a gap glyph is dropped by `_assign_chars` and a box-edge glyph by `_chars_text`'s
    strip, then `_text_merge` concatenates). **Fork checked 2026-11-28 by prod: reaches the fork (source read at
    `355368306`, not reproduced on a PDF; nothing fixed in prod):** `__ocr` (`pdf_parser.py:836-846`) sends a char
    with no overlapping detection to `self.lefted_chars`, never read back into box text, so a gap space is dropped;
    the `" "` branch (`:857`) needs non-empty `b["text"]`, so a leading-edge space is lost (a trailing one is kept);
    `_text_merge` (`:1046`) concatenates. No fork frequency measurement. Fork fix left to the operator (fits RC-129's
    measured-gap work).
  - Lab: **FIXED and DEPLOYED 2026-11-28** in both parsers (merge `8f4a5ef6d`, binary `0d929eb4`, record
    `audits/rc329_rc285_space_20261128/`, rebase prompt L92): the horizontal merge restores one space iff an encoded
    whitespace glyph lies between the two boxes' text extents inside the current band and invariant 286 keeps it;
    Go `Dehyphenate` keeps a hyphen before a merge-restored space. Reparse of the 7 music DeepDOC PDFs: only whitespace
    changed, 559 fused runs split (`могутбытьраспространены` → `могут быть распространены`). Known gaps (behaviour as
    before): Go whole-page OCR boxes get no restored space; Go uncovered runs are outside invariant 286.
- **RC-330 (fork, pre-existing, Low, candidate: `/chat/audio/speech` writes a TTS failure as a JSON frame into the
  HTTP 200 `audio/mpeg` body; found 2026-11-28 by prod's RC-306 sol review F1):**
  - Where: `api/apps/restful_apis/chat_api.py:1563-1568` (fork `1b6c917a6`): `stream_audio` catches any TTS exception
    and yields `data:{json}`; the remaining sentences are skipped and the web player is fed the JSON bytes
    (`web/src/hooks/logic-hooks.ts:458` swallows the `.json()` failure).
  - Production status: open, candidate. Lab: not affected. Go `ChatAudioSpeech` (`internal/handler/chat_audio.go:105-160`)
    skips a failed segment and keeps synthesizing the rest; the audio headers are written only with the first
    synthesized chunk, so a fully failed synthesis answers a JSON error status and no error bytes enter an audio
    body. The vendored `chat_api.py` is not served (Go owns the route).
- **RC-331..RC-336 (fork, pre-existing, candidates found by prod's RC-267 v2 round-2 review, 2026-11-28; source
  `docs/develop/audits/prodbug_round4_20261025/rc267_vision_collection_fence_20261128.md` "v2 round-2 review" at fork
  `ece79380e`; prod has changed no code for these). Production status of each: open, candidate. Lab: not checked.**
  - **RC-331 (SUSPECTED):** the settle loop decides DONE from tasks it read before the document lock, so a concurrent
    re-parse can be settled DONE from the old tasks (root of the RC-267 design's N-A; the interleaving is unconfirmed).
  - **RC-332:** the non-empty-dataset refusal cuts the vision model id at `@` (`dataset_api_service.py:855-861`), so
    a model change that differs only after `@` is not refused.
  - **RC-333:** stage 3→2→3 is allowed on a collection that kept the global vector while the stage-2 points lack it
    (`qdrant_conn.py:1150-1171`, `dataset_api_service.py:412`).
  - Lab reach re-read 2026-12-05 by call path (`audits/prc267_go_enum_20261205/ENUMERATION.md` §6, lab `377b42f6f`).
    Both stay class B in P-RC267.
    - RC-332 **reaches** in Go: `forksettings/dataset.go:337` (`stripProvider`, cut at the first `@`, `:380-383`)
      and `fork_vision_settings.go:460` (`modelName`, `:471-474`).
    - RC-333 **reaches**, with the premise traced:
      - the raise to 3 passes the empty `case s.hasGlobal:` (`fork_vision_settings.go:428`), which checks the schema
        only;
      - a stage-2 ingest writes no global vector (vendored `task_executor.py:1555`, via `canonical_index.py:954`);
      - the gateway accepts such points (`visiongateway.go:309-311`).
  - **RC-334:** a redelivered completed task runs again: collect rejects only `progress<0`
    (`task_executor.py:349-353`) and the ACK comes after execution (`:3555`).
  - **RC-335:** dataset delete drops the vision collection (`dataset_api_service.py:669-672`) before the row-locked
    delete refusal (`file_service.py:918-933`), so a refused delete still loses the collection.
  - **RC-336 (SUSPECTED):** a document-level `vision_sparse_*` survives a None dataset key
    (`validation_utils.py:597-598`, `task_executor.py:449-462`).
- **RC-337..RC-341 (fork, pre-existing, candidates found by prod's RC-267 step-2 writer enumeration, 2026-11-28;
  source `docs/develop/audits/prodbug_round4_20261025/rc267_step2_enumeration_20261128.md` "New register candidates",
  fork `674a95a49`, post-cap author checks `dc0412514`; prod has changed no code for these). Production status of each: open, candidate. Lab: not checked; prod points at
  the Go analogues of RC-338/339 (full-config `parser_config` writers `internal/dao/kb.go:491`, `:505`; `document.run`
  pass-throughs `document_ingest.go:128`, `document_crud.go:128`), not analysed.**
  - **RC-337:** `run_vision_sidecar` runs the document-wide `cleanup_partial_document_index` from one page task on
    failure and cancel (`task_executor.py:1770`, `:1779`) while sibling page tasks may still write, which
    `task_handler.py:229-233` forbids; leftovers go only if every task drains and the final purge succeeds.
  - **RC-338:** canvas rerun (`canvas_app.py:360`) and agent rerun (`agent_api.py:1320`) write back the whole
    document dict read earlier, including `run`, so a stale DONE/RUNNING can overwrite the current status.
  - **RC-339:** the upload refresh of an existing document (`file_service.py:1106`) writes back `doc.to_dict()`
    including `run`: a lost update against a concurrent parse.
  - **RC-340 (SUSPECTED dead code):** `queue_per_doc_raptor_task` (`document_service.py:2363`) has no callers
    (codegraph 0, grep 0).
  - **RC-341 (dead code):** `KnowledgebaseService.delete_field_map` (`knowledgebase_service.py:445`) has no callers
    and writes the full config.
- **RC-342 (fork, pre-existing, candidate: the vision reuse gate in `_queue_tasks` fails open; found 2026-11-28 by
  prod's RC-267 step-2 work, fork `674a95a49` / `dc0412514`):**
  - Where: `task_service.py:795-796`: when the dataset read fails the gate only logs "defaulting to reuse", so a
    vision document can reuse prior task rows at progress 1.0 — the all-or-nothing case the gate exists to prevent
    (invariant 170, the 2026-07-02 DONE-with-partial-index incident).
  - Production status: open, candidate; prod notes RC-267's strict dataset read at queue time closes it for the
    generation design. Lab: not checked.
  - Prod 2026-11-30: closed by RC-267 step 4 (fork branch `rc267-step4`, `6a21c9db9`, not deployed; T1 one strict read
    gives stamp and reuse gate). RC-338 and RC-339 (prod C-2/C-3, whole-row `run` write-backs) are closed by the same
    commit per prod; status changes to FIXED with the prod deploy.
  - **Production status 2026-11-30: RC-338, RC-339 and RC-342 FIXED, deployed in prod with RC-267 step 4 (merge
    `781ac44d0`, relayed by prod; the lab checked read-only that ragflow_p1 HEAD `108911185` contains it and that the
    later commits change tests and docs only).** Lab: RC-338/339 Go analogues still not analysed; RC-342 not checked.
    Lab 2026-12-05 (`audits/prc267_go_enum_20261205/ENUMERATION.md` §§4, 6):
    - RC-342 **does not reach**: plan mode's `get_tasks` returns None (`canonical_plan.py:184-191`), so there is
      nothing to reuse. After the P-RC267 re-vendor, the T1 strict read replaces the gate.
    - RC-338/339: the 11-28 Go line numbers are lines in **prod's** Go tree. In the lab:
      - `kb.go:483,506` are readers;
      - `document_ingest.go` has no `run` write;
      - `UpdateDocument` writes only the name (`document_crud.go:145`).

      No lab whole-row writer of `run`/`parser_config` was found.
- **RC-343..RC-345 (lab Go and vendored, pre-existing, Low, candidates found by the lab RC-329/RC-285 unit,
  2026-11-28; record `audits/rc329_rc285_space_20261128/`). Production status: RC-343 and RC-345 not applicable (Go
  upstream code); RC-344 reaches the fork (below).**
  - **RC-343:** Go `cleanIntraWordHyphens` (`layout/dehyphen.go`) rejoins a same-line encoded `pre- and post-`
    inside one text-layer box into `preand post-` (upstream `02b668c1d`, "temporary workaround"); the rule is meant
    for OCR line-break text. Since RC-329 a merge-restored space is exempt; the in-box encoded case is pinned as today
    (`TestDehyphenateRestoredSpaces`). Fix direction: physical line-break evidence per box.
    **Lab FIXED and DEPLOYED 2026-11-29** (merge `040580447`, binary `32d0999d` 21:08Z; a throwaway parse keeps
    `pre- and post-`; design `audits/rc343_inbox_hyphen_20261129/design.md`
    v3, sol r1 REVISE, r2 REVISE/SHIP WITH FIXES, v3 withdrew the join-edge rule; code sol r1 SHIP WITH FIXES folded;
    rebase prompt L97): `LineToTextBox` records same-line whitespace in `SameLineSpaces` (renamed from
    `RestoredSpaces`), and `Dehyphenate` keeps a hyphen before it. Mutants H1-H8 killed. Residuals, unchanged from
    before: OCR in-box `pre- and` (no geometry), and whitespace at a box edge at a TextMerge join (TextMerge compares
    box centres, not the glyphs at the join), both still rejoined. `cgo && manual` exact goldens not run.
  - **RC-344:** geometric word-space recovery inserts spaces between glyphs of scripts written without word spaces
    other than CJK (Thai, Lao, Khmer, Myanmar: Line_Break SA): the guards are `_CJK_PATTERN` (vendored
    `pdf_parser.py`) and `pdf.IsCJK` (Go). Fix direction: the invariant-286 class table as the guard. **Fork checked
    2026-11-28 by prod: reaches the fork (source read at `355368306`, not reproduced):** `_insert_word_spaces`
    (`pdf_parser.py:236-260`, called from `__img_ocr` `:1742` before `__ocr` on every page) is guarded only by
    `_CJK_PATTERN` (`:233`) and appends `" "` to the glyph text (`"x "`), which `__ocr` adds verbatim (`:861`), so
    `_keeps_text_layer_space` never sees it. The lab's second clause (a dropped encoded space suppresses the next
    geometric gap) is UNVERIFIED for the fork: its pair test already skips a pair touching a space glyph, so it may
    matter only when glyph order differs from x-order.
    **Lab Go FIXED and DEPLOYED 2026-11-29** (merge `125e4ab06`, binary `32d0999d` 21:08Z; rebase prompt L96; sol r1 SHIP WITH FIXES, r2 SHIP WITH FIXES,
    both folded): `LineToTextBox`'s
    geometric gap guard is `hasUnspacedScript` = `pdf.IsCJK` OR the class table's `unspaced` (ID|SA|CJ), on both
    glyphs. Decided (sol r1 F1-F3): the whole `unspaced` class, not SA alone, so a geometric gap next to an ID
    pictograph (e.g. U+2615) or a fullwidth form is no longer a space either, and a script/Latin boundary is guarded on
    both sides (as Han already was); invariant 286 drops an encoded space after the same runes. **For the fork fix:**
    make the same choice (`_UNSPACED_SCRIPT_CHAR` or `_CJK_PATTERN` on either glyph) so the two parsers agree. Pins
    `TestLineToTextBoxGapGuardByScript` (23 cells; corrected 2026-12-03, the entry said 25), mutants S1-S4 killed.
    Vendored `pdf_parser.py:867/:875` unchanged (vendor update after the fork fix).
    - **Prod step 1 (enumeration) relayed 2026-12-03:** ragflow_p1 `4a3ba55e2`,
      `rc344_enumeration_20261203.md` (sol r1 REVISE, all 9 applied).
      - Prod reach, **corrected by prod 2026-12-03** (ragflow_p1 `72c5c9c5d`; the first figures were wrong):
        - Of 693,047 text points, 0 chunks hold an SA script and 0 hold Hangul.
        - The non-CJK ID runes sit in 4 DeepDOC PDFs with 19 chunks in all (naive, DeepDOC layout: three German books
          and one English). The other 6 documents first counted are Docling PDF, DOCX and EPUB files, which never
          reach the writer.
        - None of the 739 `＆` is in a DeepDOC PDF, and 737 of them have a space on both sides.
        - The DeepDOC hits are `－` used as a dash between Latin words (`jetzt － wie`, 18) and `ＴHE·EARＬY` (2).
        - Deciding probe: pdfplumber on the 4 stored PDFs finds 0 non-CJK unspaced runes in their text layers. The
          runes come from OCR, which never passes through `_insert_word_spaces`. So no current prod document changes
          under any D1 option.
      - **D1 decided 2026-12-03 (prod advisor): option (a), no lab change.**
        - The lab guard drops a geometric gap on either glyph of the whole unspaced class, wide punctuation
          included. Invariant 286 judges only the left glyph and skips wide punctuation for encoded spaces.
        - Rationale: an encoded space is evidence from the PDF, while a geometric gap is only an inference, so the
          gap rule may be stricter. Invariant 296 states this asymmetry explicitly.
        - Not part of the rationale: the lab's "fullwidth side bearing" argument, because pdfplumber's x0/x1 may be
          advance boxes. Prod's synthetic PDF D5 will measure real gaps in a fullwidth run.
        - Accepted cost: a geometric gap around `－` used as a dash between Latin words fuses it (`jetzt－wie`).
        - Decision pins to mirror in Go at the re-vendor:
          - no space for A+＆, ＆+A, Ａ+＆, A+－ and －+A;
          - a space for ，+A (U+FF0C is LB=CL, the class boundary; Go gives a space today: neither `IsCJK` nor the
            unspaced class).
          - A mutant implementing (b), a wide-punctuation skip or a left-only check, must fail them.
      - RC-351 is not folded in; see its entry. RC-408 is queued directly after this unit on the prod side.
    - **Fork FIXED in source 2026-12-03 (relayed), not live:** ragflow_p1 `a05090c0f` on `feat/artifact-enrichment-p1`,
      invariant 296; the executor restart awaits the operator's OK.
      - `_insert_word_spaces` now guards both glyphs with `_has_unspaced_script` = `_CJK_PATTERN` or
        `_UNSPACED_SCRIPT_CHAR`, which is D1 (a) and the Go `hasUnspacedScript` shape. Hangul stays guarded.
      - Pins: `test_rc344_geometric_word_space.py`, with the 23 Go cells under the same names, fork cells, the D1
        decision cells and an AST call-site pin. 16/16 mutants killed. Record:
        `rc344_design_plan_20261203.md` (prod audits, `prodbug_round4_20261025/`).
      - Class identity, probed by prod: the fork's `_UNSPACED_SCRIPT_CHAR` equals the lab's
        `text_layer_space_classes.json` `unspaced` table, code point for code point (173,378 each).
      - Residual Go-vs-fork gap (invariant 296), only beside a spaced glyph. Go `IsCJK` covers these and the fork
        does not: U+3005, U+302E-302F, U+303B, Hangul Jamo Ext-A U+A960-A97C, Ext-B U+D7B0-D7C6 and U+D7CB-D7FB,
        U+16FE2-16FE3, U+16FF0-16FF3, U+1AFF0-1AFF3, U+1AFF5-1AFFB, U+1AFFD-1AFFE. The fork covers these and Go does
        not: U+3099-309C, U+30A0, U+30FB. `_CJK_PATTERN` changes only together with the lab (RC-351 re-open).
    - **Lab sidecar twin, reached (2026-12-03): a re-vendor does NOT fix it.** The vendored `pdf_parser.py` has no
      `_insert_word_spaces`. The lab's own geometric writer `_chars_text` (`:839`, lab changes RC-128/285/329,
      `manifest.json:2318`) still guards the gap with `_CJK_PATTERN` only, at `:867`.
      - Reach by call path: canonical mode admits a naive or general PDF (`canonical.py:181-182`); DeepDOC layout
        then runs `__images__` → `__ocr` (`:1917`) → `_chars_text` (`:961`) on every page. So fork-profile datasets
        do not get the Go fix, which covers only Go-native parsing.
      - Fix: the lab ports the predicate into `_chars_text` `:867` (`_UNSPACED_SCRIPT_CHAR` is already in the vendored
        file at `:235`), with the 23 Go cells and the D1 decision cells as sidecar pins. The CJK-only line join at
        `:875` is a separate writer; assess it with RC-408.
      - Class B, carried by P-PARSERS. Trigger corrected: a lab edit of `_chars_text`, not the next re-vendor.
      - **Lab sidecar twin FIXED and DEPLOYED 2026-12-04** (merge `dc630a3e3` of `p-parsers/rc344`: `3e7cae753`,
        `2ae8daf04`, `9f78e6a4a`; api, ingestor and admin recreated 09:43Z; record
        `audits/p_parsers_20261202/rc344_deploy/README.md`):
        - The vendored `_chars_text` gap test calls `_has_unspaced_script` (the fork's `a05090c0f` body) on both glyphs.
          The manifest lab change for `deepdoc/parser/pdf_parser.py` names RC-344.
        - Pins `vision_sidecar/test_rc344_gap_guard.py`: the 23 Go cells, the fork's multi-char cells, 8 D1 decision
          cells (with `A`+`，` → `A ，`, sol r1 F2) and a dropped-space `suppress` cell (`ก，|␠|A` → `ก，A`, sol r1 F3:
          since RC-344 the RC-329 pins no longer reach that branch). Go `TestLineToTextBoxGapGuardByScript` gains the same
          8 decision cells (31). 13 mutants killed (sidecar M1-M8, Go G1-G5).
        - Review: one sol pass, APPROVE WITH CHANGES; F1 (this bullet), F2 and F3 fixed.
        - The fork pins `A`+`，` too since ragflow_p1 `1d9c712e9` (test-only).
        - The line join (`:888` now) is unchanged: RC-408.
  - **RC-345:** `cleanIntraWordHyphens` returns early unless the text holds U+FFFD, U+00AD or `-`, so a line-break
    hyphen written only as U+2010/U+2011/U+2043 is never rejoined (pinned as today in `dehyphen_inbox_test.go`).
- **RC-346 (fork, pre-existing, candidate: `knowledgebase.parser_config` lost update, RC-267 D-D prerequisite; number
  assigned 2026-11-29 on prod's request, prod design `audits/prodbug_round4_20261025/dd_parser_config_patch_20261129.md`
  in sol r1, no code):**
  - Where: fork writers P3, P5, P6 (RC-341's `delete_field_map`, routed through the helper), P7-P10 (RAPTOR/GraphRAG
    setup, refactored and legacy) and P12 (`repair_parser_config_ext.py` apply/restore): each reads the row unlocked
    and writes the whole JSON back later, so a save committed in between is lost (RC-267 v1 table row R5, step 2 §4).
  - Fix direction (prod): `KnowledgebaseService.patch_parser_config(kb_id, mutate)`, a `FOR UPDATE` primary-key lock,
    a pure mutator on the locked config, one write; P3 off the event loop. P1/P2 (settings route) stay with RC-267
    step 4's bump transaction; until then the route can still overwrite a patch.
  - Vendor: touches `knowledgebase_service.py`, `dataset_api_service.py`, `task_handler.py`, `task_executor.py` and
    the script; lab vendors with the whole-tree update.
  - Lab Go analogue (read 2026-11-29 for RC-183 sol r2): `internal/dao/kb.go:491`/`:505` (as cited in the RC-338
    bullet) are now the `GetFieldMap` reader and a name lookup, not writers; `KnowledgebaseDAO.Update` is unused. The
    whole-value writers of an existing dataset's `parser_config` are `UpdateDataset` (reads under a row lock,
    `dataset/update.go:187`) and `UpdateMetadataConfig` (`dataset/metadata.go:112-175`, unlocked read-modify-write of
    the whole column: the same lost-update class; RC-183 F1 planned the locked RMW, parked). Lab: open, candidate.
  - Production status (prod, 2026-11-29): **FIXED in the fork `c65a0ec7a`** (checked by the lab, read-only), invariant
    290, gate block 290; not live until a `ragflow_test` restart. `KnowledgebaseService.patch_parser_config` locks the
    row, applies a pure mutator, writes once; it refuses inside an open transaction and returns `(rows, config)`
    (`config` None only for a missing row). Writers rebuilt on it: `update_parser_config`, `delete_field_map`,
    `dataset_api_service.update_auto_metadata`, `task_handler._enable_on_locked_config`,
    `task_executor._enable_on_locked_config_recorded`; `repair_parser_config_ext.py` `--journal` replaces `--backup`
    (old backups refused). Pins `test_parser_config_patch_rc346.py` (42, SQLite harness; no live-MySQL blocking check).
    The settings route still overwrites a patch until RC-267 step 4.
  - **Live in prod 2026-11-30** with the RC-267 step 4 deploy (merge `781ac44d0`, relayed by prod).
  - Lab: vendored `knowledgebase_service.py`, `dataset_api_service.py`, `task_handler.py`, `task_executor.py` take the
    change with the whole-tree vendor update (the script is not vendored). Go `UpdateMetadataConfig` is the P3
    analogue (confirmed by prod); lab open.
- **RC-348 (fork, pre-existing, Low, candidate: `update_parser_config`'s set union (P5) drops the column order
  `table.py` builds; found 2026-11-29 by prod's RC-346 work):** presentation order only. Production status: open,
  candidate. Lab: vendored, not checked.
- **RC-349 (fork, pre-existing, candidate: other `document.parser_config` writers read, modify and write without a
  lock, e.g. `document_service.py:1538`; found 2026-11-29 by prod's RC-346 work):** the RC-346 class on the document
  row. Production status: open, candidate. Lab: vendored `document_service.py` present; Go document writers not
  checked.
- **RC-350 (lab Go, pre-existing, Low-Medium, candidate: Go `ExtractVisibleAnswer` strips the reasoning block the
  fork's final answer keeps; found 2026-11-29 by the RC-282 sol r1 review, F1):**
  - Where: `internal/service/think_tag.go:370` drops everything up to the last `</think>`; the fork's
    `_extract_visible_answer` (`api/db/services/dialog_service.py:4973-4986`) returns `<think>T</think>\n\nA` (thought
    trimmed, blank line so a following pipe table is not glued to the `<details>` block). The Go pipeline final
    (`chat_pipeline.go:1417`, `extractVisibleAnswer` at `:3320` says it mirrors Python) therefore carries no reasoning
    on any reasoning turn, native and legacy stream and non-stream alike.
  - Reach: five callers (`ChatCompletions` legacy fallback, `OpenAIChatCompletions`, `AskService.run`,
    `AsyncChatSolo`, the pipeline final); the OpenAI route may want the stripped form, so the fix needs a caller
    enumeration first (own unit). Same unit: the solo pipeline falls back to the raw streamed text when the visible
    answer is empty (`chat_pipeline.go:1842-1845`; RC-282 sol r2, R2-1), and the authoritative (agentic) final
    forwards its raw `<think>` markup without the fork's `\n\n` normalization. Production status: not applicable
    (fork keeps it). Lab: open, candidate.
  - Enumeration 2026-11-30 (`audits/rc350_visible_answer_20261130/enumeration.md` r2, sol r1 INCOMPLETE folded):
    six sites, not five (the OpenAI route has two: stream `final_content` and non-stream `content`, both only on an
    authoritative final). Corrections to the entry above: the fork's non-stream answer carries no reasoning
    (`LLMBundle.async_chat` strips it), so C5 stripping matches the fork; the Ask final glues untagged reasoning to
    the answer for inline thinkers (markers never reach `fullAnswer`); the tool-path stream final is decorated from
    an empty `thinkState.fullText`. Design next.
  - Fixed and deployed in the lab 2026-11-30 (Go `c9522190`, `audits/rc350_deploy_20261130/`, smoke 26/26): design r3 (`audits/rc350_visible_answer_20261130/design.md`, sol
    r1 and r2 folded, operator chose "implement r3"), merge `9fb8c04a5` (`153d9f0c9`, `b41c631cc`, `3db60aa67`,
    `ee19799c6`). New `ForkVisibleAnswer` (fork `_extract_visible_answer`) on the stream, solo, legacy-fallback, Ask
    and agentic finals; `RemoveReasoningContent` (fork `_remove_reasoning_content`) on the non-stream tool loop and
    the five `**ERROR**` checks; citations on the body only (fork split rule); native and OpenAI non-stream answers
    stripped, OpenAI stream `final_content` = the final as sent; Ask reads the parser's raw text. The tool-path empty
    final is fixed but has no production route (tools need a Go `ToolCallSession`). Sol code review r1: no runtime
    defect, two test cells added. 30/32 mutants killed (pins); M6b (agentic call site) and M8f (authoritative OpenAI
    stream final) need an agentic end-to-end turn. Recorded divergences (by decision, G3): OpenAI `final_content`
    on solo turns carries the think block (fork: body only) and regular turns carry the `\n\n` the fork omits.
  - Agentic residual checked at runtime 2026-11-30 (Go `27e0bc2b`, `audits/rc350_agentic_20261130/`): stub turns on
    the agentic route (`prompt_config.reasoning` 5, each turn proven by its `agentic turn done` log line), reasoning
    channel and inline cells, 28/28 PASS each. The native stream final and the OpenAI stream `final_content` are in
    the fork form (trimmed thought, `</think>\n\n`), and the stored content equals the final. Native and OpenAI
    non-stream are the body only. These are runtime observations; no mutant was built, and the M6b/M8f definitions
    were not recorded. Lab: closed.
- **RC-352 (lab Go, pre-existing, Low-Medium, candidate: the Go OpenAI-compatible stream sends inline reasoning as
  `content`; found 2026-11-30 by the RC-350 enumeration sol r1 review, E4):**
  - Where: `OpenAIChatCompletions` routes only `result.Reasoning` to `reasoning_content`
    (`internal/service/openai_chat.go:415-425`) and ignores the start/end think markers; the regular no-tool and solo
    streams carry reasoning as `Answer` between markers (`chat_pipeline.go:1295-1305`, `:1725-1738`), so it reaches the
    client as `delta.content`. The fork routes by the markers (`api/apps/restful_apis/openai_api.py:172-186`).
  - Production status: not applicable (fork routes by markers). Lab: open, candidate; confirmed at runtime
    2026-11-30 (`audits/rc350_deploy_20261130/smoke/openai_stream_frames.json`: the joined content deltas carry
    `<think>…</think>`, `reasoning_content` empty in every chunk).
  - Second cause (design r1, 2026-11-30): that evidence came from an inline-tag reply. The plain streams sent content
    through `BufferAnswerDelta`, which never parsed tags, so an inline thinker got no markers at all and its tags
    reached every consumer as answer text; the fork parses the driver's merged stream, so inline tags are markers
    there. Marker routing alone would not have fixed the captured symptom.
  - Fixed and deployed in the lab 2026-11-30 (Go `518a61da`, merge `0b545337d`; `audits/rc352_deploy_20261130/`,
    design `audits/rc352_openai_think_routing_20261130/design.md` r2; sol design r1, code r1 + r2 folded, review cap
    reached): `plainThinkStream` parses both channels through one state and forwards every marker; reasoning entry
    and exit behave like the fork driver's `<think>`/`</think>` chunks; `openAIStreamEvents` routes Answer between
    the markers to `reasoning_content`; native marker frames carry the flag only (the web merge appended the tag a
    second time); chat channels read the flags. Acceptance `smoke_rc352.py` in both stub modes (inline tags and
    `reasoning_channel`): every RC-352 check passes, N/L/O finals unchanged; the 2 FAILs are RC-370 (Ask). Baseline
    on the old binary: 12 FAILs (`baseline_b2d3bc7c/`). Residual gaps: RC-369, RC-371.
- **RC-353 (lab Go, pre-existing, Medium, confirmed: the Ask / search final never gets citations; found 2026-11-30 by
  the RC-350 enumeration sol r1 review, E1):**
  - Where: `internal/server/api/server.go:323` builds `NewAskService(chunkService, nil, 0, 0)` with a nil embedder and
    nothing sets it later, so `AskService.run` skips `InsertCitations` (`ask_service.go:281-286`); the fork's
    `async_ask` `decorate_answer` inserts citations (`dialog_service.py:5217-5223`). Consumers: `handler/search.go:408`,
    `handler/searchbot.go:333`.
  - Confirmed at runtime 2026-11-30 (`audits/rc353_ask_citations_20261130/`, `out/probe.log`, `baseline_c9522190/`):
    an Ask whose stub answer quotes a kept chunk verbatim has no `[ID:n]`, on TCM (fork-profile) and on an
    upstream-kind throwaway dataset; `doc_aggs` lists every retrieved doc (fork: cited docs only).
  - Wiring the embedder alone is not enough (design r3, two sol rounds): the Go citation core scored cosine-only
    (the fork scores `hybrid_similarity`, 0.7 token / 0.3 vector for Ask), its sentence splitter differed from the
    fork's (ASCII `,`/`.` in place of U+060C/U+06D4, unanchored fix-up, byte length; CJK markers landed mid-word),
    there was no `strip_markup` port for the citation text, and Ask cited against all retrieved chunks rather than
    the prompt-kept ones. Fix: design r3 units U1 (citation core) + U2 (Ask) + U3 (chat call site, RC-360).
  - Production status: not applicable (fork inserts them; see RC-359 for what the fork actually scores). Lab: fixed
    (merge `faec18cc0`, deployed 2026-11-30 as Go `b2d3bc7c`, `audits/rc353_deploy_20261130/`): TCM Ask, upstream-kind
    Ask and chat put `[ID:n]` on the quoted kept chunk at runtime. Behaviour change (fork-faithful): at 0.7/0.3 a
    pure vector match scores ≤ 0.3, so Ask on ES/Infinity no longer cites a sentence sharing no token with a chunk.
    Residual gaps of the last review round: RC-367, RC-368.
- **RC-354 (lab Go, pre-existing, Low, candidate: the Go tool stream sends no tool-progress notices and drops the
  last call's answer at the round limit; found 2026-11-30 by the RC-350 design sol r2 review):**
  - Where: the `AsyncChat` tool stream path (`internal/service/chat_pipeline.go`, `ChatStreamlyWithTools` callback)
    versus the fork's tool stream, which yields "Running the X tool…" notices. Latent: no production route binds tools
    (binding needs a Go `ToolCallSession` value, `chat_pipeline.go:418-426`; JSON cannot produce one).
  - Production status: not applicable. Lab: open, candidate; reviewer claim, not re-read in source.
- **RC-355 (lab Go, pre-existing, Low, candidate: Go chat and Ask finals skip the fork's markdown normalizer; found
  2026-11-30 by the RC-350 design sol r2 review, G6):**
  - Where: the fork's Ask runs `_normalize_markdown_structure` (ends with `.strip()`, `vision_pipeline.py:576`, used
    from `dialog_service.py:5217`); Go has no equivalent, so e.g. a reasoning-only Ask final keeps a trailing `\n\n`.
  - Production status: not applicable. Lab: open, candidate.
- **RC-356 (lab Go, pre-existing, Low-Medium, candidate: a stored Go stream turn may lack the final's citation
  markers; found 2026-11-30 by the RC-350 design, O2):**
  - Where: Go stores the accumulated stream text unless it is empty or the final is authoritative
    (`internal/service/chat_session.go:1401-1405`); the fork replaces the stored turn with the final answer when it is
    non-empty (`conversation_service.py:213-217`), which carries the inserted citations.
  - Production status: not applicable. Lab: open, **confirmed at runtime 2026-11-30** for one cell (upstream-kind
    dataset, plain non-tool stream, no think stretch; `audits/rc356_stored_citations_20261130/probe.py`, `run1/`): the
    stream sent the stub sentence, the final carried it plus ` [ID:0]`, and the reloaded session stored the sentence
    without the marker. The think cells (inline tags, reasoning channel) showed the same, and also lacked the fork's
    `\n\n` after `</think>` (`before_think/`, `before_channel/`).
  - **Fixed and deployed in the lab 2026-11-30** (Go `27e0bc2b`, merge `374c19669`; `audits/rc356_deploy_20261130/`,
    design `audits/rc356_stored_citations_20261130/design.md` r2; sol design r1 + code r2, both FIX-THEN-SHIP, folded;
    review cap reached): the retrieval stream final is `AnswerIsAuthoritative`, so the writer stores it; solo stays on
    the deltas (the fork's solo stream has no final); an authoritative empty final no longer stores `""` or blanks the
    legacy closing frame's fallback (found while pinning). Acceptance FAILS 0 in plain, think and channel cells.
    Accepted divergence: the legacy route stores the visible fork form (the fork's legacy route stores the raw
    `think + answer`, no `\n\n`). Residuals: RC-372.
- **RC-357 (fork, pre-existing, Medium, candidate: a rename retry can leave an in-place vision quantization applied
  while the dataset row keeps the old value; found by prod's RC-267 step-4 sol r2 review, R2-5, relayed
  2026-11-30):**
  - Where: `FileService.update_dataset_and_rename_folders` carries a deadlock-retry decorator that re-runs the whole
    body, including the vision decision; when the retries run out, a Qdrant in-place quantization update already
    applied stays applied while the MySQL row keeps the old setting (Qdrant and MySQL fail apart).
  - Production status: open, candidate (record `rc267_step4_impl_ledger_20261130.md` on fork branch `rc267-step4`).
    Lab: not checked (the lab settings route runs under the tenant index lock; the Go rename path not analysed).
  - Widened by prod's enumeration (relayed 2026-11-30, ragflow_p1 `3696baef7`,
    `docs/develop/audits/prodbug_round4_20261025/rc357_enumeration_20261130.md`, sol r1 APPROVE WITH CHANGES
    applied). Invariant: vision collection quantization == dataset row `vision_quantization`; nine windows, both
    directions. Collection new, row old (W1-W6): `set_vision_quantization` (`dataset_api_service.py:496`) runs inside the
    row transaction, which then does not commit: retry exhaustion (rename path), a later attempt's refusal or error,
    any non-retryable DB error (both paths), a past-deadline abandoned call on the shared 4-worker executor landing
    late and unordered, a lost reply, a dead process. Row new, collection old: W7 `index_exist` swallows a
    `collection_exists` error and `applied=False` is only logged, and `update_collection`'s result is ignored; W8 no
    store call while vision is off (`_vision_off_change_is_inert` `:461`) or being enabled (`:493` reads the old
    config), with points at `chunk_num` 0. Without a failure: W9 `_effective_vision_parser_config`
    (`task_executor.py:474-497`) keeps the document snapshot's `vision_quantization` when the row has no key
    (`vision_quantization` is not in `VISION_DATASET_DEFAULTED_KEYS`), so `create_vision_idx` builds the current
    generation with the document's mode (no wider than a row without the key: every task carries the row config as
    `kb_parser_config`, `task_service.py:249`, `:332`). Prod reach (read-only): 8/8 vision collections match their rows
    (6 none, 2 int8); dataset `92a55eb4` (vision on, no key, no collection) can reach W9. Lab: Go rename path and
    `internal/service/dataset/*` not analysed.
  - Correction (prod `3313b899b`, record corrected in place): W10 withdrawn, nine windows remain (W1-W9).
    `scripts/backfill_vision_structural.py` only works on documents scrolled out of an existing current-generation
    collection holding points (`:182-192`, `:873`, `:961`) and re-checks the generation at apply (`:510-521`), so
    `create_vision_idx` never creates a collection there. Direction-A severity: the installed `qdrant_client` documents
    an unset rescore as "qdrant decides automatically" and oversampling defaults to 1.0 (prod sends 2.0 when
    quantized); the server's actual choice is UNVERIFIED.
  - Step 2 design (relayed by prod 2026-11-30, ragflow_p1 `242c7e876`,
    `docs/develop/audits/prodbug_round4_20261025/rc357_design_20261130.md`; sol r2, review cap reached; no code):
    - D1: the settings save makes no Qdrant write before its row commits; `set_vision_quantization` moves out of
      `_vision_save_decision`. After the commit the row-writer's thread submits a converge step C on its own pool.
    - C is state-triggered. It compares the current generation's collection quantization with the committed row, using a
      new strict reader over both vectors (`on_disk` None counts as false), and ends with a read after its last write. A
      stall rule ends it without an iteration cap, and the route's await never cancels it.
    - D5: `vision_quantization` joins `VISION_DATASET_DEFAULTED_KEYS`, which closes W9.
    - Open operator decisions:
      - D2: the row is authoritative.
      - D3: the failure response is "saved, could not be confirmed, save again".
      - D2a: `sweep_vision_generations` reports quantization splits, and `--apply` converges them.
    - Named residuals: a Qdrant write applied after its worker's last read; process death; a lost commit reply (no C);
      the C-8 migration creator; a false UNCONVERGED alarm (no split).
    - UNVERIFIED: whether `get_collection` shows the new quantization right after `update_collection`; rescore on an
      unquantized collection. Prod asked for a lab throwaway-collection probe of both (not run yet).
    - D6 (lab): the lab settings route runs the in-place call under the tenant index lock. The Go rename path and
      `internal/service/dataset/*` are still not analysed.
    - Production status: open, design reviewed, operator decisions pending. Lab: not checked.
    - Operator decisions 2026-12-01 (relayed by prod; ragflow_p1 `3437effca`, design record "Operator decisions"):
      - D2: the dataset row is authoritative. The collection quantization is derived state, and C brings it to the
        row after every committed save.
      - D3: if C ends UNCONVERGED or UNKNOWN, the save returns a failure: the settings were saved, but the quantization
        could not be confirmed, so save again. If the 10 s deadline passes, the save returns "saved; not confirmed
        within 10 s, continues in the background". "Report success and only log" was rejected.
      - D2a: `sweep_vision_generations.py` reports current-generation quantization splits and read failures in its dry
        run. With `--apply` it runs C on them.
      - Prod next: implementation plan, then a sol review.
    - Both UNVERIFIED items settled by the lab probe 2026-12-01 (`audits/rc357_qdrant_probe_20261201/`; the same
      Qdrant 1.19.0 commit as prod, single node on both):
      - A GET right after prod's `update_collection` diff shows the new `quantization_config` and `on_disk` (60/60
        transitions). The status is still `yellow` then: the index is rebuilt after the config is visible. Back to
        none, `on_disk` reads false.
      - `rescore` with `oversampling` 2.0 on an unquantized collection is accepted. It returns the same ids and scores
        as without params, in the 2-stage and 3-stage shapes, including during the yellow window.
      - Prod took this into the design (ragflow_p1 `052fff38f`): C confirms the mode by reading the config back. It does
        not wait for the collection `status`, because no reader depends on the index rebuild. Lab: no action.
  - **Production status: deployed 2026-12-02** in `ragflow_test` (relayed by prod 2026-12-02). Merge commit
    `59397b03e` (branch `rc357-converge`, code `59f92c557`; A1 sol r2 SHIP, `4cc1ac6d2`). Prod checks: healthz ok,
    md5 sums match 21/21, sweep dry run keep 8 with quantization `[]` and exit 0, full gate exit 0 (block 292: 93
    passed). A1 sol r2 found no defects. Recorded only (Low): a cancelled pool future would give an empty reason, not
    a crash, and no cancel path reaches the pool.
    - Lab: class B in P-RC267, unchanged. The port takes RC-267 step 4 together with the RC-357 settings code (D2,
      D3, D2a, D5), as agreed with prod.
- **RC-358 (fork, pre-existing, Low, candidate: the dataset settings route ignored a failed PageRank doc-store write;
  found by prod's RC-267 step-4 review, relayed 2026-11-30):**
  - Where: the settings route's PageRank (ES) doc-store update returned `False` without the route reporting it.
  - Production status: **FIXED, deployed 2026-11-30** with RC-267 step 4 (now reported; F-E / R2-1 in the step-4
    ledger; merge `781ac44d0`). Lab: not checked.
- **RC-359 (fork, pre-existing, Medium, candidate: citation vector hydration never runs, so chat and Ask citations
  score on the token term only; found 2026-11-30 by the RC-353 design sol r2 review, N1, verified in fork source):**
  - Where: `rag/nlp/search.py` `search()` sets `retrieval_vector_field = None` (`:1716`) and passes it on unchanged
    (`:1848`); ranked chunks take that column (`:392`, `:1165` → `_build_ranked_chunk`, `:348-362`), so every chunk
    carries `vector: []`. `_hydrate_chunk_vectors` (`api/db/services/dialog_service.py:276-316`) derives its dim from
    the chunks, finds 0 and returns before fetching. `insert_citations` then zero-fills every chunk vector
    (`search.py:1902-1911`) and `hybrid_similarity` falls back to the raw token similarity (`query.py:179-180`). Both
    chat (`dialog_service.py:3684-3692`) and Ask (`:5220-5223`) are affected; the code comments say hydration exists
    because retrieval stopped shipping vectors.
  - Fix direction: give `_hydrate_chunk_vectors` the embedding dim (from `embd_mdl` or the query vector) instead of
    reading it from the chunks. This moves which citations appear in prod (token term → 0.7/0.3 or vsw blend), so it
    needs an operator decision and an A/B on gold questions. Production status: open, candidate. Lab: fork-profile
    datasets mirror prod (token term only); upstream-kind datasets hydrate and blend (RC-353 design r3).
- **RC-360 (lab Go, pre-existing, Medium, candidate: Go chat citations scored cosine-only, hydration was dead on the lab
  engine, and no chunk vector meant no citations at all; found 2026-11-30 by the RC-353 design sol r1 review, F1/F9):**
  - Where: `internal/service/chat_pipeline.go` `decorateAnswer`: `InsertCitations` was cosine-only (fork:
    `tkweight = 1 - vsw`, `vtweight = vsw`, `dialog_service.py:3688-3689`); `HydrateChunkVectors` got `nil` kbIDs
    (`:3117`), which the lab router refuses (`engine/fork_qdrant_router.go:257-263`); the `dim > 0` gate
    (`:3128-3141`) skipped citations when no chunk carried a vector (the fork zero-fills and still scores tokens).
    Runtime: an upstream-kind stub chat turn quoting a kept chunk verbatim had no marker
    (`audits/rc353_ask_citations_20261130/baseline_c9522190/`).
  - Production status: not applicable. Lab: fixed with RC-353 (merge `faec18cc0`, Go `b2d3bc7c`; an upstream-kind
    stub chat turn cites the quoted chunk at runtime); fork-profile chats are refused before this pipeline, so only
    upstream-kind datasets and non-lab engines are reached. The hydration dim is still read from the first chunk
    (RC-365).
- **RC-361 (fork + lab Go, pre-existing, Low, candidate: the hybrid similarity's zero-vector fallback condition
  differs; found 2026-11-30 by the RC-353 design sol r1 review, F5):**
  - Where: the fork returns the token similarity alone when the cosine similarities SUM to 0 (`rag/nlp/query.py:179`);
    Go `nlp.HybridSimilarity` when every one is 0 (`internal/service/nlp/reranker.go:285-297`). They differ only when
    cosines cancel (negative similarities). Reaches Go retrieval reranking (`RerankStandard`) and citations.
  - Production status: n/a (the fork is the reference). Lab: open, candidate.
- **RC-362 (lab Go, pre-existing, Medium, candidate: Go `KbPrompt` is a budget prefix, not the fork's `kb_prompt`;
  found 2026-11-30 by the RC-353 design sol r1 review, F7):**
  - Where: the fork's `kb_prompt` (`rag/prompts/generator.py:677-740`) drops navigation chunks, dedupes, caps two
    chunks per document and trims oversized chunks; Go `KbPrompt` (`internal/service/kb_prompt.go:69-88`) keeps a
    budget prefix. The chunks the model reads, can cite and gets back as reference differ from the fork's (Ask; check
    the chat path's equivalent). The Ask budget also differs (`DefaultAskTokenBudget` vs `derive_prompt_budget`).
  - Production status: n/a. Lab: open, candidate.
- **RC-363 (lab Go, pre-existing, Low, candidate: RetrievalTest binds the embedding model by base name only; found
  2026-11-30 by the RC-353 design sol r2 review, N3):**
  - Where: `internal/service/chunk/chunk.go:231-239` resolves the datasets' embedding model from `embd_id` names; the
    fork resolves `tenant_embd_id` first (`_resolve_shared_kb_model_config`, `dialog_service.py:604-617`). On datasets
    that mix a tenant model id and a legacy name, retrieval and Ask citations (RC-353 resolver) can bind different
    models; the result is a dim mismatch and token-only citations, not a wrong answer.
  - Production status: n/a. Lab: open, candidate.
- **RC-364 (lab Go, pre-existing, Low, candidate: Go chat keeps the citation-rebuilt text only when something was
  cited; found 2026-11-30 by the RC-353 design sol r2 review, N5):**
  - Where: the fork returns `insert_citations`' rebuilt text unconditionally (e.g. a `\n` after a fenced block,
    `rag/nlp/search.py:1867-1880,1930`); Go chat adopts it only when `len(cited) > 0`
    (`internal/service/chat_pipeline.go:3137-3139`). Ask adopts it unconditionally under RC-353.
  - Production status: n/a. Lab: open, candidate.
- **RC-365 (lab Go, pre-existing, Low, candidate: the RetrievalTest vector hydrator never hydrates, and promoted
  parents carry a 1024-wide zero vector; found 2026-11-30 by the RC-353 design sol r2 review, N8):**
  - Where: `internal/service/chunk/chunk.go:604` reads `id`, but the shaped chunks carry `chunk_id`
    (`internal/service/nlp/retrieval.go:326`); `RetrievalByChildren` gives a parent without a child vector a fixed
    1024 zero placeholder (`nlp/retrieval.go:1142,1222`), whatever the dataset's dim. RC-353 takes its hydration dim
    from the embedder, not from the chunks. Go chat (`decorateAnswer`, `chat_pipeline.go:3117-3127`) still takes its
    hydration dim from the first chunk, so a promoted parent (`chat_pipeline.go:848`) makes it request the wrong
    `q_<dim>_vec` on a non-1024 model (RC-353 code review r1, finding 3).
  - Production status: n/a. Lab: open, candidate.
- **RC-366 (lab Go, pre-existing, Low, candidate: Go's OceanBase engine family includes seekdb, the fork's
  `DOC_ENGINE_OCEANBASE` does not; found 2026-11-30 by the RC-353 implementation):**
  - Where: Go `engine.IsOceanBaseFamily` counts seekdb as OceanBase; the fork's `settings.DOC_ENGINE_OCEANBASE` is
    `oceanbase` only. The RC-353 hydration skip follows the fork's three names (infinity, oceanbase, serenedb), so
    seekdb hydrates. Other `IsOceanBaseFamily` call sites may diverge from the fork the same way (not swept).
  - Production status: n/a. Lab: open, candidate (no lab deployment runs seekdb).
- **RC-367 (lab Go, pre-existing, Low, candidate: SereneDB returns chunk vectors as array text, so citation vector
  hydration gets zeros; found 2026-11-30 by the RC-353 code review r2, A):**
  - Where: SereneDB stores `q_<dim>_vec` as `FLOAT[n]`; `decodeValue` splits only `arraySet` columns
    (`internal/engine/serenedb/common.go:188,313-316`, `chunk.go:48`), so the vector arrives as `"{1,0}"` and
    `FetchChunkVectors` (`internal/service/nlp/retrieval.go:1435-1444`) parses it as tab-separated → zero vector. Chat
    and Ask citations on SereneDB score on tokens only (chat already did before RC-353).
  - Production status: n/a. Lab: open, candidate (the lab runs Qdrant).
- **RC-368 (lab Go, new with RC-353, Low, candidate: Ask citation residuals of the last review round; found
  2026-11-30 by the RC-353 code review r2, B/C/D):**
  - `pyUnescape` (`internal/service/citation_text.go:98-140`) still decodes numeric references with Go's decoder:
    `&#4294967361;` → `A` and `&#x110000000b;` → `\v` (CPython: U+FFFD), `a&#9b` stays literal (CPython: tab), and the
    html5-only named reference `&nGt;` stays literal. Only the token side of citation scoring for such chunk text.
    Fix: decode numeric refs in CPython's order (`_invalid_charrefs`, U+FFFD for surrogates / > 0x10FFFF, drop set).
  - A deleted or inactive dataset the caller once owned now answers `retrieval failed` (the use check refuses first,
    as before RC-353); the fork says `The selected KB is not valid` after its own access check. Kept: it closes the
    existence oracle the binding opened.
  - The resolver repeats the per-dataset permission reads RetrievalTest and the saved-search completion already make
    (about 2 SQL reads per dataset per Ask); not measured.
  - Production status: n/a. Lab: open, candidate.
- **RC-369 (fork + lab Go, pre-existing, Low, candidate: the think parser's cumulative-prefix check cuts a delta that
  starts with all the text so far; found 2026-11-30 by the RC-352 design and code reviews):**
  - Where: fork `_think_delta_events` (`api/db/services/dialog_service.py:5025-5031`: `chunk.startswith(
    last_model_full)` keeps only the suffix) over `async_chat_streamly_delta`, which yields deltas, not cumulative
    text; Go `NextThinkDelta` (`internal/service/think_tag.go`, same rule), which since RC-352 also parses the chat
    content. Deltas `The`, `There` stream and finalize as `There` (`TheThere` sent by the model); `1`, `1` becomes
    `1`. Only the first chunks can hit it (a later delta would have to start with everything already sent).
  - Fix direction (both sides): diff only when the driver is cumulative, or drop the check for delta drivers; pin the
    `The`/`There` cell. Production status: open, candidate. Lab: open, candidate (Go Ask and chat).
  - Prod step 1 enumeration (relayed by the prod session, 2026-12-02; prod commit `a66642141`, record
    `audits/prodbug_round4_20261025/rc369_enumeration_20261202.md`, sol r1 changes applied, no code changed):
    - Where, corrected: `_think_delta_events` (prod `dialog_service.py:5026-5034`). The check came from upstream
      `1996aa0da` (#12453); upstream main has no Python `dialog_service` any more, so the check is fork-owned.
    - Observed in `ragflow_test`: the pairs `The`,`There` and `1`,`1` finalize as `There` and `1` (cells C1, C2).
      Trigger unchanged: only early chunks, a delta that starts with everything sent so far.
    - All six production callers take deltas from `LLMBundle.async_chat_streamly_delta`; no producer yields cumulative
      text on a normal path.
    - The check is load-bearing on one path: the GeminiCV mid-stream error tail is the accumulated text plus the error
      (C5), so dropping the check alone would regress it.
    - Related producer defect, same fix: on an error, cv `Base`, `Zhipu4V` and `OllamaCV` re-send their last delta in
      the error tail, so `Hel`,`lo` shows as `Hellolo` (C6).
    - Recommended fix D-A (not yet designed): the parser treats every chunk as a delta, and each CV error tail carries
      only text not yet yielded, plus the error. cv `Base` can raise before yielding its last delta (C9, observed), so
      its tail keeps that delta.
    - Prod proposes class B (fork code, Low; parser and producers). Prod next: D-A design, sol review, implementation.
  - Lab: class C unchanged; its trigger ("prod fixes RC-369") is now firing. When the prod fix lands, the lab re-vendors
    `dialog_service.py` and the CV producers and mirrors D-A in Go `NextThinkDelta` (`internal/service/think_tag.go`)
    in the same unit. Go `NextThinkDelta` is the lab's side.
  - **Fixed in production 2026-12-03 (relayed by the prod session).**
    - D-A is live in `ragflow_test` since the restart at 07:04:14Z. Prod commits: `59b000647` and `2cdc84e35`;
      LIVE note `56a5c5a6d`. Prod contract: invariant 294, pinned by `test/unit_test/rag/llm/test_rc369_stream_deltas.py`
      (21 cases).
    - Post-restart checks (prod): healthz 200; the typed `visual_graph` executor started again; the executor set is
      unchanged; live md5 equals the repo for `dialog_service.py`, `cv_model.py` and `verify_vision_rebase.sh`; no
      ERROR or Traceback in the logs.
  - **The lab trigger has fired.** Lab actions, in one unit:
    1. Mirror D-A in Go `NextThinkDelta`: every chunk is a delta. Drop the cumulative-prefix (`startswith`) check and
       its `last_model_full` state.
    2. Re-vendor `rag/llm/cv_model.py`. In cv `Base`, `Zhipu4V` and `OllamaCV`, `ans` resets to `""` after each
       yield, so the error tail is the unsent text plus `"\n**ERROR**: …"`. In `GeminiCV` the tail is the error alone.
    3. Re-vendor `dialog_service.py`.

    Not yet scheduled in the lab work order.
- **RC-384 (fork + lab vendored, pre-existing, Low-Medium, candidate: cv `Base.async_chat_streamly` turns a finished
  answer into an error when the stop chunk has content and `usage=None`; found 2026-12-02 by the prod RC-369 sol r1,
  checked locally by the prod session, relayed):**
  - Where: prod `rag/llm/cv_model.py:339-340`; lab vendored `:350`. `tk_count += resp.usage.total_tokens` runs on
    `finish_reason == "stop"` without a `usage` check, so `AttributeError` reaches the `except` and the stream ends with
    `**ERROR**`.
  - Observed in `ragflow_test` with a stub. Every OpenAI-compatible CV class that inherits `Base` streaming is exposed.
  - Production status: open, candidate. Lab: class C. Trigger: a lab streaming image-model call (answer or chat path)
    ends on a stop chunk with content and no usage, or the prod RC-369 unit touches this method (fix in the same
    re-vendor). Lab reach not traced.
  - Rides with RC-369 (operator decision 2026-12-02, relayed by the prod session; prod commit `cce544197`): cv `Base`
    gets a None-safe usage read, like `Zhipu4V`'s `total_token_count_from_response`, in the same method as RC-369's
    error-tail change. That closes RC-369's C9 gap at its cause; the C9 pin stays. Lab: follows RC-369's re-vendor
    (the trigger above).
  - **Closed in production 2026-12-03** with RC-369 (relayed). cv `Base` reads the stop-chunk usage None-safe:
    `tk_count += resp.usage.total_tokens if resp.usage is not None else 0`. Lab: the trigger has fired; it lands with
    RC-369's `cv_model.py` re-vendor.
- **RC-385 (fork + lab vendored, pre-existing, Medium, candidate: `AnthropicCV` streaming is broken; found 2026-12-02
  by the prod RC-369 sol r1, checked locally by the prod session, relayed):**
  - Where: prod `cv_model.py:1297`; lab vendored `:1312`. `self.async_client.messages.create(...)` is not awaited.
    `AsyncAnthropic` returns a coroutine, so `async for` raises `TypeError`, and every call yields only the error.
  - Second defect behind it: `think` is never reset (prod `:1313-1314`; lab `:1328-1329`). After a thinking block,
    every text delta becomes `</think>`.
  - Effect: image2text streaming via Anthropic does not work.
  - Production status: open, candidate. Lab: class C. Trigger: a tenant configures an Anthropic image model for a
    streaming path, or the prod RC-369 unit touches this method. Lab reach not traced.
- **RC-386 (fork + lab vendored, pre-existing, Low, candidate: the `GoogleCV` claude route cannot stream; found
  2026-12-02 by the prod RC-369 sol r1, checked locally by the prod session, relayed):**
  - Where: prod `cv_model.py:1357-1368`; lab vendored `:1381-1388`. For a `claude` model, `__init__` builds only a
    sync `AnthropicVertex` client and no `async_client`. `async_chat_streamly` (lab `:1421-1424`) delegates to
    `AnthropicCV.async_chat_streamly`, which reads `self.async_client`, so the stream always errors.
  - Production status: open, candidate. Lab: class C. Trigger: a tenant configures a Vertex claude image model for a
    streaming path, or RC-385 is fixed (the same method). Lab reach not traced.
- **RC-387 (lab Go, pre-existing, Low, candidate: Go `decodeExtra` resolves model rows whose `extra` the fork cannot
  read; found 2026-12-02 by the P-PARSERS T1 implementer, partly corrected by the lead):**
  - Where: `internal/ingestion/forkrun/visionmodel.go:213-225` `decodeExtra`, shared by the chat, image2text, vision
    and image-default lanes. It returns `{}` for a whitespace-only `extra` and for JSON `null`.
  - The fork reads `json.loads(x) if x else {}` (vendored `tenant_model_service.py:659-660`; the provider-instance
    step catches only a bad model `extra`, `:581-584`). An empty string matches Go. A whitespace-only value raises
    `JSONDecodeError`. JSON `null` yields `None`, and the later `.get` raises `AttributeError`. The implementer probed
    six such cases on the fork, and it raised in every one.
  - Effect: Go resolves a model the fork refuses or skips. On the image lane (P-PARSERS T1), figures are described
    where production silently skips them.
  - Production status: n/a (Go only). Lab: class C. Trigger: a lab or go-live `tenant_model` or provider-instance row
    has a whitespace-only or `null` `extra`, or the next change to `decodeExtra`. Lab reach not counted.
- **RC-388 (lab Go, pre-existing, Low, candidate: API admission turns a store read error into a document refusal;
  found 2026-12-02 by the P-PARSERS T1 design sol r1, F4; registered on the operator's instruction, 2026-12-02):**
  - Where: `internal/ingestion/forkrun/admit.go:332-337` `admitResources`. Every `admitModels` error except
    `context.Canceled` and `context.DeadlineExceeded` becomes the document's refusal reason (`return err.Error(),
    nil`). That covers the vision, chat/TOC, embedding and (with T1) image lanes.
  - Bug: a transient store read error (MySQL) is reported as a refusal of the document, not as a failed request. The
    resolvers classify it as a store failure (`isStoreFailure`/`storeReadError`), so a run would fail it instead.
  - Effect: low. Nothing is purged, because admission comes before the purge, and a retry works. The client sees a
    refusal with a database error text.
  - T1 records it as a deliberate deviation shared with the existing lanes, pinned by A11 (`T1_DESIGN.md` D2).
  - Production status: n/a (Go only). Lab: class C. Trigger: a store read error is observed refusing a document in the
    lab or at go-live, or the next change to `admitResources`.
- **RC-389 (fork + lab vendored, pre-existing, Medium, candidate: DeepDOC figure positions on later pages are stored
  with a page-1 index, so the figure description gets the wrong page's context; found 2026-12-02 by the P-PARSERS T1
  U8 oracle):**
  - Where: the vendored DeepDOC figure path (`deepdoc/parser/figure_parser.py` with the PDF parser's figure crop and
    position output). Production runs the same code. The exact line is not yet traced.
  - Observed (fixture `oracle_t1/t1-figures.pdf`, a figure on page 1 and one on page 2): the page-2 figure's point
    has `position_int` `[[1, 104, 522, 1768, 2004], [2, 72, 379, 458, 469]]`. Its first box carries page index 1
    with page 2's cumulative y. Its description prompt therefore takes page 1's text as context, and the beta chart
    is described with the alpha section's text. The fork oracle and the lab produce the same `position_int` and
    payloads (`oracle_t1/o1e/{oracle,lab}/text_points.json`, compared with `oracle_compare.py`; the lead printed
    both sides).
  - Second observation, lab runs only and not compared with the fork (`oracle_t1/README.md` finding 2):
    - On a letter page with both charts (`fitness/o1b`, `o1d`), DeepDOC's layout step returned only the second
      chart, with the first chart's caption attached.
    - On a tall page (`o1c`), both charts were detected but their prompts carried no context.
    - The fork runs the same vendored code, but this is INFERRED, not observed on the fork.
  - Effect: on multi-page PDFs, figure descriptions can be grounded on the wrong page's text. That applies to
    production too, because the fork oracle shows it. The dropped chart is lab-observed only. Across the 7,771
    active `figure_description` documents, the reach is not counted.
  - Production status: open, candidate. Received by the prod session on 2026-12-02; the decision to fix is pending
    with the operator. Lab: class C, at parity with the fork (T1 lifted
    `figure_description` on exactly this behaviour). Trigger: the Phase 8 re-ingest is scheduled (it re-describes the
    figures, a paid run, so fix first if the fix is cheap), or the prod session fixes it.
  - Prod update (relayed 2026-12-03): the operator approved fixing RC-389 in production. Prod step 1 is an
    enumeration of the figure position writers and readers, plus a fork check of the dropped-chart case, reviewed
    before any code.
  - **Prod step 1 done (relayed 2026-12-03).** Prod commit `0f2335521`; record
    `audits/prodbug_round4_20261025/rc389_enumeration_20261203.md`.
    - **Root cause** (fork-observed):
      - DeepDOC placeholder boxes for figures and equations without text keep the layout's 0-based
        `page_number`.
      - The writers are `deepdoc/vision/layout_recognizer.py:94` → `:144-154` (`LayoutRecognizer.__call__`,
        inherited by prod's default `LayoutRecognizer4YOLOv10`) and the Ascend recognizer `:403` → `:466-476`.
      - OCR boxes are 1-based (`pdf_parser.py:828`, `:1748`). The cumulation at `pdf_parser.py:927` therefore puts
        a figure on page N onto page N-1, and a figure on page 1 past the last page (`page_cum_height[-1]`).
    - **Observed in `ragflow_test`** with a read-only probe (ONNX OCR and layout only, no LLM) on `t1-figures.pdf`
      (sha `0f6d883a…`). The lab's `position_int` is reproduced.
      - Caption 2 attaches to the page-1 placeholder, and that crop holds no chart (mean grey 9.1).
      - The page-2 chart is never cropped: its placeholder snaps to page 1's alpha chart.
      - Both contexts come from page 1.
      - So the crops are wrong too, not only the context.
    - **Correction:** the dropped chart is now FORK-OBSERVED, on a generated page with two charts. Both placeholders
      get the key `0-figure-*`, all captions attach to one of them, and the one without text is dropped at
      `pdf_parser.py:1498-1500`.
    - **Extra mechanism** (prod sol r1, code-verified): placeholders share the `{ty}-{i}` `layoutno` namespace with
      OCR-tagged figures. A text-less `figure-i` on page N therefore merges with page N-1's text-bearing `figure-i`.
    - **Sibling W3** (prod sol r1, code-verified, not observed):
      - The rotated-table re-OCR at `pdf_parser.py:747` writes `page_number = page_index + page_from` with a
        0-based `page_index`, and the selector at `:709` compares against the same value.
      - `TABLE_AUTO_ROTATE` defaults to true.
      - Prod recommends folding W3 into RC-389; the operator decides.
    - **Fix direction D-A:** `pn + 1` on the placeholder copy at both writers, and `page_index + 1` at `:747`/`:709`
      if W3 is folded in. Not fixed yet; the design is next.
    - **Operator decision 2026-12-03:** W3 is folded into RC-389 (relayed to the prod session).
    - **Lab:** class C unchanged. The lab follows the prod fix with a vendored `deepdoc` re-vendor. The T1 oracle
      fixture is the shared reproducer.
  - **FIXED in prod source 2026-12-03 (relayed): prod commit `43ec98994`, invariant 295. Not live: the
    `ragflow_test` restart waits for the operator's OK.** The same commit fixes W3 and RC-394, and RC-393's second
    source.
    - RC-389: the placeholder figure and equation boxes take `page_number = pn + 1`, in both the YOLOv10 and the
      Ascend layout recognizer.
    - W3: the selector and the writer use `page_index + 1`. The original boxes are restored at their own indices,
      also when no re-OCR result passes the confidence floor.
    - Evidence:
      - 55 pins, each mutation-tested against its own line. Sol code review: APPROVE.
      - Read-only probe in `ragflow_test`:
        - C1: each chart gets its own caption, page and crop, and the page-2 chart is no longer lost.
        - C2: both charts are kept.
        - Rotated tables at `from_page` 0: before the fix, 22 original boxes stayed next to 40 re-OCR'd copies with
          pages off by one. After it, no original stays and the copies carry the correct pages.
    - Records (prod): `rc389_design_plan_20261203.md` and the audit entry "RC-389 + W3 + RC-394 …".
    - Stored chunks are not repaired. A re-parse needs the operator's authorization.
    - **Lab trigger FIRED:** re-vendor the fixed `deepdoc`, `rag/nlp` and `rag/app` files from `43ec98994` (vendor
      manifest change, recreate). Do this before the Phase 8 re-describe. Then re-run the T1 oracle fixture.
  - **LIVE in prod 2026-12-03** (relayed): `ragflow_test` restarted at 15:19:09Z with the operator's OK. This covers
    RC-389, W3, RC-394 and RC-393's second source.
    - Preflight: 0 running parses, only the 10 known stale task rows.
    - After the restart:
      - healthz returns 200 and the typed visual_graph executor was started again.
      - The live md5 of all 9 unit files equals HEAD.
      - The server, common and visual_graph logs have 0 ERROR or Traceback lines.
    - Prod audit entry "RC-389 + W3 + RC-394 + RC-393b LIVE", commit `314883c44`.
    - Chunks stored before the restart keep the old page bases until a re-parse, which needs the operator's OK.
  - **Lab evidence 2026-12-04 (T3a paid smoke, `audits/p_parsers_20261202/t3_smoke/README.md`):**
    - The lab is still on the unfixed vendor. With a real VLM (qwen3-vl-235b), the page-2 figure of `t1-figures.pdf`
      (`position_int` unchanged) is described as "entirely black except for a white text caption".
    - The wrong crop is therefore billed, not only mis-contexted. The lab re-vendor must precede the Phase 8
      re-describe.
  - **Lab: FIXED and deployed 2026-12-06 (R1 re-vendor from `de13f98db`, `audits/r1_revendor_20261206/README.md`).**
    RC-389/393/394 come in through the 17 component-P files; `pdf_parser.py` re-ported by the §3 resolution rule
    (`check_f1_resolution.py` passes, all 18 lines of `43ec98994` present). Spike `69bbc96e3`, recreated 14:46Z.
    T1 oracle re-run on the deployed lab 2026-12-06 (`audits/r1_revendor_20261206/t1_rerun/README.md`): **the fix
    holds and the lab equals the fork oracle on O1-O3.**
    - The beta figure's `position_int` is now `[[2, 104, 520, 181, 420]]`. Pre-R1 it was
      `[[1, 104, 522, 1768, 2004], [2, …]]`.
    - In O1/O2, each figure's prompt carries only its own page's section, and the beta chunk holds the beta
      description.
    - The beta request sends the 5-bar beta chart. Pre-R1 it sent a near-black crop with only the beta caption.
    - O4 fails without a hang. The bite checks bite.
    - The stub keys moved to the section phrases: after the fix, the 32-token window cuts the leading `BETAMARK.`.
- **RC-393 (fork + lab vendored, pre-existing, Medium, candidate: `VisionFigureParser` figure contexts go out of
  step after a skipped figure; found 2026-12-03 by the prod RC-389 sol r1, code-verified with stubbed repros,
  relayed):**
  - Where:
    - `_extract_figures_info` skips a figure when `ensure_pil_image` returns `None`
      (`deepdoc/parser/figure_parser.py:257-258`, `:264-266`).
    - `figure_contexts` is still indexed by position in the unfiltered `figures_data` (`:295-296`), so every later
      figure gets the wrong context.
    - SUSPECTED second source: `append_context2table_image4pdf` may append two contexts for one item
      (`rag/nlp/__init__.py:1630`, then `:1633-1637`).
  - Not observed on a PDF. Production status: open, candidate. Lab: class C, at parity (T1 runs this path).
    Trigger: the RC-389 fix unit (same figure-context code), or a lab parse with an undecodable figure image.
  - **Update 2026-12-03 (prod, relayed):** the second source is confirmed by code trace and folded into the RC-389
    unit; the first source stays open.
    - Confirmed: `append_context2table_image4pdf` (`rag/nlp/__init__.py:1617`, `:1630`, then `:1633-1637`) appends two
      contexts for one media item when its upper and lower contexts are both empty, because `_tb == tb` still holds.
      `VisionFigureParser` indexes contexts by ordinal (`figure_parser.py:295-296`), so every later figure gets the
      previous figure's context.
    - Fix, in the RC-389 unit: a `found` flag, so the fallback runs only when the loop appended nothing.
    - Why it is folded in: RC-394's manual context view would add a new trigger, manual × ODL with an uncaptioned
      figure alone on its page.
    - Still open in RC-393: the first source. A figure that `ensure_pil_image` skips in `_extract_figures_info`
      shifts the index.
    - Design record (prod): `docs/develop/audits/prodbug_round4_20261025/rc389_design_plan_20261203.md` (`e0bf0e824`;
      sol r1 REVISE applied, sol r2 running).
  - **Second source FIXED and LIVE in prod 2026-12-03** (`43ec98994`, restart 15:19:09Z; one context per media item;
    see RC-389). The first
    source stays open. Lab: the second source rides with the RC-389 re-vendor.
- **RC-394 (fork + lab vendored, pre-existing, Medium, candidate: figure context is taken from the wrong page when
  `from_page > 0`; found 2026-12-03 by the prod RC-389 sol r1, code-verified with stubbed repros, relayed):**
  - Where:
    - Crop positions are global (`pdf_parser.py:1471`, `pn + page_from`).
    - The DeepDOC section tags are local and 1-based, and naive returns them unshifted (`naive.py:917`, `:924`).
    - `section_page_offset` is applied only on the MinerU path (`naive.py:1307`); `figure_parser.py:144` never
      passes it.
    - So for a window starting after page 1, the context comes from the wrong page, or is empty, or is the window's
      tail.
  - Lab reach (INFERRED, not traced): parse mode runs per page range, so every range after the first should have
    `from_page > 0`. Not observed on a
    PDF. Production status: open, candidate. Lab: class C, at parity. Trigger: the RC-389 fix unit, or a lab
    multi-range figure document is checked for context.
  - **Operator decision 2026-12-03** (given to the prod session, relayed): RC-394 is folded into the RC-389 unit.
    - Prod first runs a short RC-394 enumeration. It covers the page base of sections versus media, per parser and
      per app chunker, at `append_context2table_image4pdf` and `vision_figure_parser_pdf_wrapper`.
    - The scope is wider than the figure wrapper: `manual.py:249` converts to local pages, and `naive.py:1307`
      offsets only MinerU.
    - The design follows the enumeration.
  - **FIXED and LIVE in prod 2026-12-03** (`43ec98994`, with RC-389; restart 15:19:09Z).
    - The context page offset now comes from the parser object, through `context_section_page_offset(pdf_parser,
      from_page)` with opt-in methods, never from `name`.
    - manual passes a separate page view to the figure wrapper.
    - Lab: rides with the RC-389 re-vendor.
  - **Prod enumeration done (relayed 2026-12-03).** Prod commit `665630c78`; record
    `audits/prodbug_round4_20261025/rc394_enumeration_20261203.md`, sol r1 applied.
    - DeepDOC sections are task-local and 1-based (`_line_tag`); media are global and 0-based (`cropout`,
      `pn + page_from`). No caller passes an offset.
    - Affected: `naive.py:1303` and `figure_parser.py:144`, through naive, book and paper. Only MinerU's offset
      (`naive.py:1307`) is right.
    - manual × DeepDOC uses `get_position` (L1 list). It is one page early even at `from_page` 0, and right only when
      `from_page == 1`.
    - Rows synthesized at `manual.py:249` (`G0 + 1 − from_page`) add a second page base inside one sections list. So
      the fix normalizes each section to G0 rather than applying one offset per list.
    - Prod reach is small: 13 of 9,430 PDFs have `image_context_size > 0` (2 of them naive × DeepDOC), and there is
      1 manual/paper PDF.
    - Lab reach: the lab parse admits only naive/general PDF with DeepDOC or Docling (`canonical.py:30`), so the
      naive × DeepDOC cell is in reach and manual/paper are not yet. Parser branches lifted later (census order)
      inherit the rest.
- **RC-399 (fork + lab vendored, pre-existing, Medium, candidate: with a tenant vision model, Docling pictures under
  manual and paper are silently dropped; found 2026-12-03 by the prod RC-394 enumeration, code-verified, stubbed
  probe):**
  - Where:
    - Docling pictures are 3-tuples `((img, [captions]), positions, meta)` (`deepdoc/parser/docling_parser.py:1099`),
      and `is_figure_item` accepts them.
    - `VisionFigureParser._extract_figures_info` handles only 2-tuples. `ensure_pil_image((img, captions))` returns
      `None`, so the item is skipped (`figure_parser.py:264-266`).
    - The wrapper then drops all figure items (`:159-161`).
  - Production status: open, candidate; prod reach is 0 today. The operator decides whether it joins the RC-389 unit;
    prod recommends registering it, not folding it in.
  - Lab: class C. Not in reach until the manual or paper parser branch is lifted. Trigger: that lift, or the RC-389
    unit takes it.
- **RC-400 (fork + lab vendored, pre-existing, Low, candidate: `source_blocks_json` page base depends on the
  writer; found 2026-12-03 by the prod RC-394 enumeration):**
  - Where: DeepDOC tag-derived blocks are local; Docling and ODL blocks are global (`rag/nlp/__init__.py:490-507`,
    `:987`). The consumers were not checked.
  - Production status: open, candidate. Lab: class C. Lab reach: naive PDF with DeepDOC and with Docling are both
    admitted, so mixed bases are reachable across documents. Trigger: the RC-389/RC-394 unit, or a
    `source_blocks_json` consumer is traced.
- **RC-401 (fork + lab vendored, pre-existing, Low, candidate: manual `tag()` writes 0-based pages into a 1-based
  tag for Docling, ODL and the Docling→MinerU fallback; found 2026-12-03 by the prod RC-394 enumeration):**
  - Where: `rag/app/manual.py:251-258`.
  - Production status: open, candidate. Lab: class C. Not in reach until the manual branch is lifted. Trigger: that
    lift.
- **RC-402 (fork + lab vendored, pre-existing, Low, candidate: VisionParser tags are global while `crop()` indexes
  the local slice; found 2026-12-03 by the prod RC-394 enumeration):**
  - Where: `deepdoc/parser/pdf_parser.py:2218`.
  - Production status: open, candidate. Lab: class C. Not in reach until the VLM layout is lifted (non-local
    layouts, census item 6). Trigger: that lift.
- **RC-403 (fork + lab vendored, pre-existing, Low, candidate: TCADP PDF tables are bare HTML strings, so
  `unpack_table_artifact` raises; found 2026-12-03 by the prod RC-394 enumeration):**
  - Where: `deepdoc/parser/tcadp_parser.py:376`; `rag/nlp/__init__.py:1103`.
  - Production status: open, candidate. Lab: class C. Not in reach (TCADP is not a local layout). Trigger: a TCADP
    layout is lifted or used.
- **RC-404 (fork + lab vendored, pre-existing, Low, candidate: OpenDataLoader, PaddleOCR, SoMark and TCADP re-parse
  the whole document for every task window; found 2026-12-03 by the prod RC-394 enumeration):**
  - Where: `rag/app/naive.py:406-412`, `:459-465`.
  - Also INFERRED: MonkeyOCRv2's normalized name is not in `PARSERS`, so it falls through to `by_plaintext`.
  - Production status: open, candidate. Lab: class C. Not in reach (non-local layouts). Trigger: one of these layouts
    is lifted.
- **RC-405 (fork + lab vendored, pre-existing, Low, candidate: manual × Docling→MinerU fallback crashes on a text
  section with more than one tag; found 2026-12-03 by the prod RC-389 design review sol r2, relayed):**
  - Where: `rag/app/manual.py` `_normalize_section` (`:195-202`) unwraps only the `[pn]` of `poss[0]`. Later entries
    keep the list pages that MinerU's `extract_positions` produces (`mineru_parser.py:564-569`). `tag()` (`:251`,
    called at `:265`) then computes `pn + left` with `pn` still a list and raises `TypeError`, before the vision
    wrapper at `:285` runs.
  - MinerU writes several tags per line (`mineru_parser.py:424-425`). Codex reproduced the crash with the real
    extractor, `_normalize_section` and `tag()` on a section with two tags. The prod session verified the code path.
  - Fix shape: unwrap every entry in `_normalize_section`.
  - Production status: open, candidate. It needs manual × Docling with a rejected PDF that falls back to MinerU. Prod
    has about one manual or paper document today, so reach is likely near 0 (not counted). It is not part of RC-389.
  - Lab: class C. Not in reach until the manual branch is lifted, together with a MinerU fallback. Trigger: that lift.
- **RC-406 (fork + lab vendored, pre-existing, Low-Medium, candidate: a table rotated 90° is evaluated as 180°, so
  its cells come out in reverse order; found 2026-12-03 by the prod RC-389 rotated-table probe, relayed):**
  - Where: `deepdoc/parser/pdf_parser.py` `_evaluate_table_orientation`. Seen both at HEAD and at the RC-389 fix, on
    one synthetic PDF only (probe `rc389_rot_probe.py`).
  - Production status: open, candidate; reach unknown (`TABLE_AUTO_ROTATE` defaults to true).
  - Lab: class C, at parity (the vendored DeepDOC path runs it). Trigger: a real rotated table is checked, or the
    table-rotation code is touched.
- **RC-407 (fork, pre-existing, Low, test infrastructure, candidate: unit tests leak module mocks; found 2026-12-03
  by the prod RC-389 unit, relayed):**
  - `test/unit_test/deepdoc/parser/test_html_parser.py:51-58` leaves MagicMock modules (`rag`, `rag.nlp`,
    `deepdoc.vision`) in `sys.modules`. When that file is collected first, 9 tests in `test_mineru_parser.py` and
    the new RC-389 pins error.
  - Separately, running `test_mineru_parser.py` and `test_naive_dispatch.py` together fails 1 test, because
    `_StubPdfParser` has no `extract_positions`. Reproduced at HEAD.
  - Production status: open, candidate; tests only, no runtime effect. Lab: class D, closed for the lab. Both files are vendored
    (`vision_sidecar/vendor/test/unit_test/deepdoc/parser/`), but no lab suite runs them: the lab sidecar suite is
    `vision_sidecar/test_*.py`, one module per process.
- **RC-408 (fork + lab vendored + lab Go, pre-existing, Low, candidate: wrapped lines are joined with a space in every
  script, so two wrapped Thai boxes become `กข คง`; found 2026-12-03 by the prod RC-344 enumeration, relayed):**
  - Fork: `_naive_vertical_merge` joins with `" "` (`pdf_parser.py:1147`, corrected by prod 2026-12-04 at `159c67c1e`;
    the entry first said `:1131`). It is live through `_parse_loaded_window_into_bboxes` (`:1913-1915`, via the flow
    DeepDOC parser) and rag/app naive (`:927`, the default else branch), laws (`:140`) and book (`:61`). This is the
    defect class of RC-344, on a separate code path, and the RC-344 fix does not cover it.
  - **Prod step 1 (enumeration) relayed 2026-12-04:** ragflow_p1 `159c67c1e`,
    `prodbug_round4_20261025/rc408_enumeration_20261204.md` (sol r1 APPROVE WITH CHANGES, 14 findings, all applied;
    no code changed).
    - Scope is wider than SA: the join writes `" "` in every script. Observed on synthetic PDFs in `ragflow_test`:
      `区 第`, `す に`, `ธ น`, `， 第` get an invented space; Hangul `에 산` keeps one, which is right at a word-boundary
      wrap.
    - Origin: upstream #10475 (`520071144`) replaced plain concatenation with `" "`. Upstream later removed the Python
      parser, and Go `mergeTwoBoxes` keeps `" "`. A fork fix is a divergence from upstream and gets an invariant
      (next free: 297).
    - Go parity holds only for the `" "` write. Pair eligibility differs: Go runs `Dehyphenate` first, rejects figure
      pairs, groups by column and handles empty boxes apart.
    - Lab sidecar `_chars_text`'s line join (`:875` at main `11f4f6588`, `:888` after the RC-344 lab port), assessed
      by prod on request: `_CJK_PATTERN` only, so SA line pairs get a space; both sides must match, so Han|Latin pairs
      get a space; Hangul is guarded (no space); CJK punctuation (U+FF0C, U+3001, U+3002, U+FF08, U+FF09, U+300C) is
      outside the pattern, so `，|Han` and `。|Han` get a space. Prod's recommendation: `:875` and the box join apply
      one rule.
    - Prod reach (read-only): of the stored text, 24 DeepDOC PDFs, with 2 unspaced-rune␠unspaced-rune pairs in 1
      OCR-garbled document; all 2,046 other such pairs are in Docling PDFs, which never reach the join. Queue: 7,426
      unparsed DeepDOC-routed PDFs; a sample of 120 has 0 with Han, kana or SA text layers (37 scanned).
    - Next on the prod side: the step-2 design. Its D1 is the separator rule: (a) RC-344 parity, no space if either
      boundary rune is unspaced; (b) as (a), but Hangul keeps the space; (c) no space only when both sides are
      unspaced. Prod relays the decided rule; Go `mergeTwoBoxes` and the sidecar line join then take the same one.
    - Table and figure boxes joined by the same path: registered apart as RC-409.
  - **Fork FIXED in source 2026-12-04 (relayed), not live:** ragflow_p1 `e167b23bc`, invariant 297; the executor
    restart awaits the operator's OK. Record `prodbug_round4_20261025/rc408_design_plan_20261204.md` (cells 1-26 with
    10d, two sol reviews).
    - Rule, D1 = (b): at a wrap, `sep = ""` when `_keeps_text_layer_space(left)` is False, or when `right` is non-empty
      and `right[0]` matches `_UNSPACED_SCRIPT_CHAR` (Line_Break ID/SA/CJ); otherwise `" "`. `left` is the upper line
      after rstrip, `right` the lower line after lstrip. The left side reuses invariant 286 (skips marks, Cf and wide
      punctuation to the last base character); the right side judges its first character only, with no skip. Only the
      boundary characters are judged.
    - Hangul syllables and conjoining jamo keep the wrap space (unchanged; RC-351 owns it); compatibility jamo are LB
      ID and get none. Known gaps shared with 286: `ゝ`, `々`, U+309B are outside the class.
    - Decision cells for the lab to mirror: `区|English` → `区English`; `text|然后` → `text然后`; `，|第` → `，第`;
      `区，|English` → `区，English`; `English，|more` → `English， more`; `，|A` → `， A`; `text|（中` → `text （中`;
      `A|１` → `A１`; `가|A` → `가 A`; `가|中` → `가中`.
  - Lab: moved C → B on 2026-12-04 (P-PARSERS carries it, as it did RC-344: the sidecar join is reached on the same
    canonical-mode path, `__ocr` → `_chars_text`).
    - **Correction (2026-12-04, lab design `audits/p_parsers_20261202/rc408_lab/DESIGN.md`):** there are three lab
      writers, not two. The vendored `_naive_vertical_merge` join (`pdf_parser.py:1263`, the fork's own writer) is
      reached in canonical mode by call path: `canonical.py:182-183` → `canonical_bootstrap.py:687`
      `ChunkService.build_chunks` → `chunk_builder.py:53-54` → `naive.chunk` → `_dispatch_pdf_parser` (`naive.py:1372`)
      → `by_deepdoc` (`:270-271`, no caller passes `pdf_cls`) → `Pdf.__call__` (`:992`, `separate_tables_figures`
      default False) → `:1019`. The lab unit ports both fork hunks byte-for-byte and the line join calls the same
      `_wrap_separator`. Line breaks inside one Go detect box are a different defect: RC-411.
    - To port: the same rule in Go `mergeTwoBoxes` (only the separator write; `Dehyphenate`,
      the figure-pair rejection and the column grouping stay) and in the sidecar `_chars_text` line join (`:888`),
      which today differs three ways: a CJK-only class (SA gets a space), both sides required (Han|Latin gets a
      space), and Hangul dropped. The Hangul wrap space follows the fork's rule (kept).
  - Lab Go twin (read 2026-12-03): `NaiveVerticalMerge` → `mergeColumnBoxes` → `mergeTwoBoxes` joins with `" "` too
    (`internal/deepdoc/parser/pdf/layout/layout.go:701`). It is used on the Go-native DeepDOC path.
  - Also noted by prod, out of scope: `_text_merge` (`:1071`) joins with no separator;
    `table_structure_recognizer.py:373` and `:413` use `" ".join`; `_concat_downward`'s separator code (`:1273`) is
    dead, because the function returns at `:1183` (line numbers corrected by prod 2026-12-04).
  - Production status: FIXED and LIVE 2026-12-04 (relayed): `ragflow_test` restarted 10:50:17Z with the operator's
    OK, together with RC-344; prod audit entry "RC-344 + RC-408 LIVE" (`be561dac2`). No re-parse: stored chunks keep
    their old text until they are parsed again. No prod reach before the fix (0 SA-script chunks).
  - Lab: class C until 2026-12-04, then B (below), then **DONE in the lab 2026-12-04**: merge `a481822de`
    (`p-parsers/rc408`), Go binary `20682f601fa5d373`, deployed 10:55Z. All three writers take the fork rule; Go
    `mergeTwoBoxes` also trims with the `str.isspace` set, as the fork's `str.strip` (sol diff r1 F1). Record:
    `audits/p_parsers_20261202/rc408_lab/` (DESIGN, IMPLEMENTATION, three sol reviews, README). The leftover
    `TrimSpace` calls in `shouldMergeBoxes`/`mergeColumnBoxes` are RC-412. The trailing sentence "Trigger: the prod
    test suite is next run as one collection." stood here and belongs to no part of this entry (an editing slip; its
    origin was not traced).
    - Runtime check (2026-12-04, `rc408_lab/README.md` "Runtime check", record `rc408_lab/runtime2/`): PASS on both
      kinds. A 475 pt column fixture, which the RC-417 detector leaves upright, gave 10 of 10 wraps by the fork rule on
      a fork-profile dataset. Its chunk is byte-equal to the offline live parse. The pre-RC-344 tree puts `" "` at
      its 6 Han and Thai wraps, so the fixture reaches the changed code. The upstream kind (Go) also gave 10 of 10.
      On this fixture the fork wraps are joined by `_naive_vertical_merge` only. The `_chars_text` line join is
      covered by its pins, not at runtime.
- **RC-409 (fork, pre-existing, Low, candidate: table and figure boxes are joined into the text by the line join in laws
  and the flow path; found 2026-12-04 by the prod RC-408 enumeration, cell 12, relayed; code read only, not
  reproduced):**
  - Where: `_naive_vertical_merge` (`pdf_parser.py:1147`) as called from rag/app laws (`:140`) and from
    `_parse_loaded_window_into_bboxes` (`:1913-1915`, flow DeepDOC parser). On these paths table and figure boxes are
    still in `self.boxes` when the join runs, so they can be merged with a neighbouring text box.
  - Production status: open, candidate (prod enumeration, code read).
  - Lab: class C pending a reach check by call path (canonical mode admits naive or general PDFs,
    `canonical.py:181-182`; whether the flow path or laws is reached is not checked). Lab Go `mergeTwoBoxes` rejects
    figure pairs (prod's parity note under RC-408); tables not checked.
- **RC-410 (fork + lab vendored, pre-existing, Low, candidate: a task's `docs` list follows the completion order of
  concurrent uploads, so LLM-extracted metadata changes from run to run: a list key's order, and by code read a
  string scalar's value; found 2026-12-04 by the P-PARSERS T2 oracle O3):**
  - Where (two copies of the same pattern):
    - Refactored path, the one the lab runs and the oracle's `TaskHandler` runs: `ChunkService._prepare_docs_and_upload`
      appends each chunk to `docs` inside its own `upload_to_minio` task (vendored
      `rag/svr/task_executor_refactor/chunk_service.py:277`, gathered at `:285-287`). Lab reach by call path: canonical
      parse mode → `canonical_bootstrap.py:687` `ChunkService(context).build_chunks` → `_prepare_docs_and_upload`. The
      metadata merge walks `docs` in that order (`chunk_post_processor.py:255-263`, `update_metadata_to`).
    - Legacy path: `build_chunks` in `rag/svr/task_executor.py` (fork `:2000`, lab vendored `:2038`, gathered at
      `:2044-2048`), merge at vendored `:2190-2203`. Which path prod's executor runs was not checked here.
  - Consequences, from `update_metadata_to` (`common/metadata_utils.py`):
    - A list key: `dedupe_list` keeps first-seen order (`:343-352`), so the stored order varies. **Observed.**
    - A string scalar already present is replaced (`metadata[k] = v`, `:451`), so within one range the stored value is
      the last chunk's in completion order and can vary. **Code read only, not observed:** range B's `region` came out
      `region-p14` in all 6 runs, but that range has only 2 chunks. Across ranges the later range wins
      (`merge_extracted_metadata`).
  - Evidence: two fork oracle runs on identical O3 inputs (same seed, stub digest `532fe07f…` both) stored `tags` in
    different orders within range A (`tag-p9, tag-p7, …` vs `tag-p6, tag-p3, …`). The lab's order differs again and
    varies between its own runs (o3, o3s, o4b). The multiset and the order of the ranges are the same in all of them
    (`audits/p_parsers_20261202/oracle_t2/README.md`, `runs/o3r/`).
  - **Prod enumeration, step 1 (relayed 2026-12-04; ragflow_p1 `922deb1fb`, record
    `prodbug_round4_20261025/rc410_enumeration_20261204.md`, sol r1 REVISE with all 8 findings applied):**
    - Prod path: the refactored executor. `TE_RUN_MODE` is unset, so the default `"0"` applies; the legacy
      `build_chunks` runs only under `TE_RUN_MODE=1`.
    - Shape: every prod naive-PDF chunk carries an `img_id` and suspends in `upload_to_minio`, so the whole list
      returned at `task_handler.py:1041` is in thread-completion order. A chunk without an image is appended
      synchronously, in creation order. In a mixed list, the text-only chunks come first in creation order, then
      the image chunks in completion order.
    - Widest reach: vision page points. `_build_vision_units` fills `page_chunks` in list order, and
      `vision_page_text` joins in that order. On 10 recent prod documents, 26 of 39 multi-source page points store
      `source_chunk_ids_kwd` out of creation order. The stored page text and the sparse input follow that order.
      The source ids also feed search hydration (cited text), the answer-time tie-break, the heading pick and patch
      snapping.
    - Second cause (sol F1): creation order is the parser's emit order, and naive emits tables and figures first
      (`naive.py:1321`, then `:1571`). Fixing the append (D1) alone does not give page order, so the page units need
      their own page-order rule (D1b).
    - Metadata: no prod reach (extraction is enabled for 0 of 11,241 documents). Across sibling page-range tasks the
      last task to finish wins the scalars, which D1 cannot change.
    - Other order-sensitive consumers: the TOC builder on ties, the embedding title (`docs[0].docnm_kwd`, when an
      embedded file's chunk lands first), table metadata aggregation, mother-chunk geometry, `apply_tags` with 2 or
      fewer examples, and the `task.chunk_ids` string.
    - Prod's severity view: above Low for prod (vision page text and sparse vectors on most multi-source page
      points).
  - **Prod design, step 2 (relayed 2026-12-04; ragflow_p1 `01608c113`, record
    `prodbug_round4_20261025/rc410_design_plan_20261204.md`, review `rc410_design_sol_r1.md`: approved with changes,
    7 findings applied; invariant 298; no code yet, U1-U5 next):**
    - D1, both executor paths: `_prepare_docs_and_upload` pre-sizes `docs = [None]*len(cks)`, and each task writes
      `docs[index] = d`, with the integer index passed apart from the `from_page:index` id string. Any failure
      raises as today, so no partial list escapes. The returned order is creation (emit) order. The legacy
      `build_chunks` gets the same change. Lab mirror: the vendored ChunkService and the Go twin.
    - D1b: a pure helper `vision_page_order(chunks)` in `rag/utils/vision_rag.py`, called once per page in
      `_build_vision_units` before the `rendered_units` loop. The page text and `VISION_SOURCE_CHUNK_IDS_FIELD` both
      come from that one list. The rule is a stable sort on (chunk_ordinal, sub-ordinal; a missing sub-ordinal counts
      as 0), applied only when every chunk on the page has an ordinal (`rag/utils/sections.py` chunk_ordinal,
      numeric, 0 counts as present). Otherwise the whole page keeps creation order; a mixed page is never half-sorted.
      The guarantee is chunk-start flow order, not exact reading order. `vision_page_text` stays order-preserving,
      because the edit resync replays the stored id order. Lab mirror only if the lab builds page points from the
      `docs` list (lab re-check below).
    - Evidence (prod read-only, 25 Docling documents): ordinals on all sources of 88/88 multi-source page points,
      0 ties. Per-page geometry (top, x0) disagrees with the ordinal on 30/88 pages, so geometry was rejected as a
      fallback.
    - D3: a later operator rebuild script for stored page points (U6). It dry-runs by default and applies only with
      the operator's OK. It must coordinate with chunk edits, write the reordered ids to every collection (legacy
      ones without sparse), restore creation order (`create_timestamp_flt`) before the helper runs, and name the
      empty-SPLADE outcome (RC-415).
    - Pages without full ordinals keep emit order: RC-414.
  - **Prod step 3, U1-U5 (relayed 2026-12-04): FIXED in prod source, ragflow_p1 `5166002f3`, invariant 298. Not
    live: the `ragflow_test` restart waits for the operator's OK.**
    - D1/D2: `docs = [None] * len(cks)`; `upload_to_minio(document, chunk, index, ordinal)` writes `docs[index] = d`,
      in both `ChunkService._prepare_docs_and_upload` and the legacy `build_chunks`.
    - D1b: `vision_page_order(chunks)` in `rag/utils/vision_rag.py`; `_build_vision_units` rebinds
      `page_chunks = {p: vision_page_order(l) ...}` once, before the page loop.
    - Choices the design left open (prod's, for the lab mirror): a sub-ordinal that is missing, None or an empty list
      counts as 0; a list-wrapped sub-ordinal is read as its first value; a present sub-ordinal that is unparseable,
      `""` or non-finite makes the whole page fall back; `chunk_ordinal` (`sections.py`) also catches
      `OverflowError`. These differ on purpose from `artifact_enrichment.has_required_ordinals` (a missing
      sub-ordinal means no position there); writers set both ordinals together, so no stored chunk reaches the
      difference.
    - Pins: `test/unit_test/rag/svr/test_rc410_chunk_order.py`, 38 tests, 17 mutants killed. Diff sol r1 APPROVE WITH
      CHANGES, 6 nits applied (`audits/prodbug_round4_20261025/rc410_diff_sol_r1.md`).
    - Next on prod: U6, the D3 stored page-point rebuild, under its own plan (sol F1/F2/F3/F6 bind it; F6 is RC-415).
  - Production status: fixed in source (`5166002f3`). **LIVE** in `ragflow_test` since 14:12Z 2026-12-04, after an
    operator-approved restart (relayed; record ragflow_p1 `d7080024a`, audit entry "RC-410 LIVE": healthz 200, md5s
    equal to HEAD, 0 ERROR lines). Points already stored are unchanged until U6 (the D3 rebuild, under its own plan),
    which is still open. Prod's fix order after U6: RC-417 (with a pin on `rc408_wraps.pdf`), then RC-420/421 and
    RC-419.
  - **Lab: class A (C → A, 2026-12-04, lab reach re-check).** The metadata case alone would stay C; the vision case
    reaches a census-used lab path, and once prod's fix is live the lab's page text, sparse input and source-id order
    are worse than prod's.
    - Reach, by call path (fork-profile vision datasets; the only writer of `_vision` collections is the fork run):
      parse mode `canonical.py:562` `build` → `canonical_bootstrap.py:687` `ChunkService.build_chunks` →
      `_prepare_docs_and_upload` (vendored `chunk_service.py:277` `docs.append`, completion order) →
      `serialize_result` (`canonical.py:498`, list order) → Go `canonicalRange` (no reorder) → `indexRange`
      `IndexRequest.Chunks: canonical.Chunks` (`internal/ingestion/forkrun/runner.go:966`) → index mode
      `canonical_index.py:910` (deep copy, same order) → `:954` `run_vision_sidecar` → `build_vision_points` →
      `_build_vision_units` (`task_executor.py:1452-1457` fills `page_chunks` in list order) → `:1497`
      `vision_page_text`.
    - Observed half: the lab's `docs` order varies between its own runs (O3 oracle runs o3, o3s, o4b, above).
    - The gateway does not constrain the order: `checkVisionUpsert` admits `source_chunk_ids_kwd` by membership in
      the attempt's chunks (`internal/ingestion/forkindex/visiongateway.go:313-320`), so a D1b-ordered list passes
      unchanged. No Go twin builds page points (upstream-kind datasets write no vision collection); the "Go twin" of
      the design plan is therefore void for the lab.
    - Fix (lab mirror): re-vendor prod `5166002f3`'s `rag/svr/task_executor_refactor/chunk_service.py`,
      `rag/svr/task_executor.py`, `rag/utils/vision_rag.py`, `rag/utils/sections.py` and the pin file (manifest
      change, recreate). RC-389's re-vendor (`43ec98994`) covers only `deepdoc`, `rag/nlp` and `rag/app`, so this is
      its own unit; doing both in one re-vendor pass is allowed. Land it before go-live ingest and Phase 8: the lab
      is a fresh deployment, so no D3 rebuild of lab page points is then needed.
  - **Lab: FIXED and deployed 2026-12-06 (R1 re-vendor, `audits/r1_revendor_20261206/README.md`).** Prod
    `5166002f3`'s hunks for `task_executor.py` and `vision_rag.py` were applied onto the lab bytes (no fuzz),
    `chunk_service.py` and `sections.py` vendored at `de13f98db`, pin `test_rc410_chunk_order.py` vendored as a lab
    change (12 tests; mutant M5 killed). Spike `69bbc96e3`, api/ingestor/admin recreated 14:46Z.
- **RC-411 (lab Go, pre-existing, severity open, candidate: line breaks inside one Go detect box follow the geometric
  gap rule, not a wrap separator; found 2026-12-04 by the RC-408 lab design sol r1, F1; code read, not reproduced):**
  - Where: Go-native DeepDOC path. `processPageBoxes` (`internal/deepdoc/parser/pdf/parser.go:310`) sends every page
    with clean embedded chars to `ocrMergeChars` (`:319`, `:338`) → `buildTextBoxes` (`parser_ocr.go:342`), which
    sorts a detect box's glyphs Y-first and builds its text with one `LineToTextBox` call (`parser_ocr.go:676-678`).
    `LineToTextBox` has no line segmentation: the separator at a line break comes from the gap test
    (`chars_boxes.go:300-305`). The sidecar twin `_chars_text` splits lines (`_char_lines`) and joins them apart.
  - Consequences (inferred from the gap arithmetic):
    - A Latin wrap whose second line starts left of the first line's end has a negative gap: `lazy`/`dog` → `lazydog`.
    - A Hangul wrap always fuses (`hasUnspacedScript` includes Hangul), while the box merge (RC-408) keeps the space.
    - An indented second line gets a space in every script, Han included.
    The existing pin `TestSameLineSpacesMultiLineDetectBox` (`sameline_spaces_test.go:15`) covers only the
    encoded-space and indented cases (`re- covery`); RC-343's `SameLineSpaces` and the `Dehyphenate` rejoin depend on
    this path, so a fix touches them.
  - Not checked: how often an OCR detect box spans more than one text line on real PDFs (the detector is usually
    line-level). That frequency sets the class.
  - Production status: n/a (Go only).
  - Lab: class B (P-PARSERS, which rewrites this parser path), provisional: its enumeration (frequency on lab PDFs,
    writer list, the RC-343 interplay) runs next in P-PARSERS; if detect boxes spanning lines do not occur on real
    PDFs, it moves to C with that evidence as its trigger.
  - Enumeration done 2026-12-04 (`audits/p_parsers_20261202/rc411_enum/ENUMERATION.md`; design sol r1 REVISE,
    r2 APPROVE WITH CHANGES). The offline probe used the real DeepDOC analyzer.
    - Result: 0 multi-line boxes out of 148 glyph-carrying detect boxes (86 from real producers, 62 generated).
      The effective real-producer sample is 49 boxes on 3 pages; the other 37 are single-line pages. The generated boxes
      include 14 pt type at leading 12. The positive and negative controls behave as designed.
    - The real-producer denominator is thin: 3 dense pages, and the rest one box per page.
    - The writer and reader list, including the RC-343 `SameLineSpaces`/`Dehyphenate` interplay, is in the
      enumeration.
  - Lab: stays **B, provisional**. Trigger to move it to C: a larger real-producer census with the same result. The
    probe and its fixtures are reusable.
- **RC-412 (lab Go, pre-existing, Low, candidate: the Go vertical merge decides with `strings.TrimSpace`, the fork
  with `str.strip`, so U+001C..U+001F at a box edge changes merge decisions; found 2026-12-04 by the RC-408 lab diff
  review sol r2, R2-1 and R2-4; code read, not reproduced):**
  - Where: `internal/deepdoc/parser/pdf/layout/layout.go`. `shouldMergeBoxes` (`:674-675`) runs its punctuation
    checks on `TrimSpace` text, and the fork's on `.strip()` text (`pdf_parser.py:1262`). `mergeColumnBoxes` (`:786`)
    tests for an empty box with `TrimSpace`, and the fork with `not .strip()`. `TrimSpace` keeps U+001C..U+001F,
    which `str.isspace` counts as whitespace.
  - Effect: `A。\x1f` above `B`: the fork keeps two boxes, Go merges them into `A。 B`. A box of only U+001C..1F is
    skipped by the fork but merged or appended by Go (box count and geometry differ).
  - Fix shape: `strings.TrimFunc(s, IsTextLayerSpace)`, as `mergeTwoBoxes` does since RC-408, plus one cell per
    site.
  - Production status: n/a (Go only). Lab: class C. Trigger: a U+001C..1F character observed in lab PDF text, or
    the next P-PARSERS unit that touches `layout.go`'s merge (fold it in there).
- **RC-413 (lab Go tests, pre-existing, Low, test-only, candidate: `TestSnapshotStageComparison` cannot run, because its
  fixtures are not in the repository; found 2026-12-04 by the RC-408 lab implementer):**
  - Where: `internal/deepdoc/parser/pdf/snapshot_test.go:27` (`//go:build manual`) reads
    `testdata/snapshots/01_english_simple.json` (and 02, 04). `internal/deepdoc/parser/pdf/testdata/` does not exist
    in the main checkout.
  - Effect: the manual tier's snapshot stage comparison is a dead test; no RC-408 or later separator change is
    compared against it.
  - Production status: n/a (Go only). Lab: class C. Trigger: the next P-PARSERS parity unit. It either regenerates
    the fixtures or deletes the test (AGENTS.md: no dead tests).
- **RC-414 (fork, pre-existing, severity open, candidate: vision page text on pages without full chunk ordinals
  keeps parser emit order, tables and figures first; found 2026-12-04 by the prod RC-410 design, relayed):**
  - Where: naive emits tables and figures before text (`naive.py:1321`, then `:1571`). RC-410's D1b sorts a page
    only when every chunk on it has an ordinal. Pages that lack them keep emit order: every non-Docling parser
    (DeepDOC stores no ordinals) and Docling with `children_delimiter` (child splits leave both ordinals unset,
    `rag/nlp/__init__.py:1008-1016`).
  - A fix needs a reading-order signal that DeepDOC does not store today. Per-page geometry was rejected for D1b
    (it disagrees with the ordinal on 30/88 Docling pages).
  - Production status: open, candidate. Prod reach includes the 7,426 queued DeepDOC PDFs; vision reach was not
    measured.
  - **Lab: class C (settled 2026-12-04, RC-410 lab reach re-check).** Reach: the same call path as RC-410's vision
    case (vendored `_build_vision_units` on fork-profile vision datasets; lab DeepDOC and Docling-with-delimiter
    chunks lack full ordinals). Today the lab stores completion order, not emit order; this symptom appears only
    once RC-410's D1 mirror lands. A fix needs a reading-order signal prod has not designed. Trigger: prod designs
    an RC-414 fix (re-vendor it), or the vision-quality measurement against `vision_rag_goal.md` attributes a
    retrieval loss to page-text order.
  - **Lab reach live since 2026-12-06:** RC-410's D1 mirror is deployed (R1), so lab vision pages without full
    ordinals now keep emit order and this symptom can appear. Class unchanged.
- **RC-415 (fork, pre-existing, Low, candidate: an empty SPLADE encoding leaves the old sparse vector next to new
  text; found 2026-12-04 by the prod RC-410 design, relayed):**
  - Where: an empty SPLADE encoding drops the sparse field (`rag/utils/sparse_vector.py:124-128`), and a Qdrant
    payload update never clears vectors (`qdrant_conn.py:1919-1930`). The point keeps its previous sparse vector
    while its text changes. The edit resync behaves the same today; RC-410's D3 rebuild must name this outcome.
  - Production status: open, candidate (code read by prod).
  - **Lab: class D (settled 2026-12-04, RC-410 lab reach re-check), reopened by its trigger.** No lab path updates a
    vision point's text apart from its vectors:
    - The forkindex gateway admits on a `_vision` collection only the full point upsert `PUT /points`
      (`checkVisionUpsert`; a Qdrant upsert replaces every vector) and `points/delete`
      (`internal/ingestion/forkindex/gateway.go:659-665`). The payload routes `points/payload` and
      `points/payload/delete` are enrichment-only and admit exactly the group stamp fields (`checkPayloadSet`,
      `enrichment.go:325-336`).
    - The fork's edit resync `DocumentService.sync_vision_points_to_chunk` is called only from
      `api/apps/restful_apis/chunk_api.py:1490`, which no canonical mode reaches; the Go chunk edit
      (`ChunkService.UpdateChunk`, `internal/service/chunk/chunk.go:1180`) has no vision resync (RC-416).
    - The other Go writer, `DeleteSparseVectorsByDataset` (vision settings change, `fork_vision_settings.go:497`),
      removes sparse vectors; it does not keep a stale one beside new text.
    - Trigger (reopens it): the lab gains a vision resync (RC-416's fix) or a mirror of prod's D3 rebuild.
- **RC-416 (lab Go, pre-existing, severity open, candidate: a chunk edit on a fork-profile vision document leaves its
  vision page and region points on the old text, and the ledger's "refused by name" is not in code; found 2026-12-04
  by the RC-410 lab reach re-check; code read, not reproduced):**
  - Where: `PATCH /api/v1/datasets/:dataset_id/documents/:document_id/chunks/:chunk_id` (`internal/router/router.go:437`)
    → `ChunkHandler.UpdateChunk` (`internal/handler/chunk.go:366`) → `ChunkService.UpdateChunk`
    (`internal/service/chunk/chunk.go:1180`). It reads and writes the chunk in `ragflow_<tenant>`, the fork's text
    collection. Its callees (codegraph) include no vision step, and neither the handler, the service nor the router
    group checks the dataset's profile or vision state.
  - The fork resyncs after an edit: `chunk_api.py:1490` → `DocumentService.sync_vision_points_to_chunk`
    (`document_service.py:229`) rewrites the region point's text and the page point's `vision_page_text` and sparse
    vector. The lab has no counterpart, so after an edit the vision points keep the old text and sparse vector, and
    vision retrieval and cited page text disagree with the edited chunk.
  - The ledger's deferred-refusal list (`go_migration_execution.md`, "Deferred refusals", 2026-10-08) names "chunk
    edits on vision documents" as refused by name; no such refusal exists in the current route.
  - Not checked: whether the Go text update itself succeeds on a fork text collection (its schema is the fork's,
    not the Go chunk store's), and how often prod users edit chunks on vision datasets.
  - Production status: n/a (Go route; the fork's own route resyncs, with RC-415's empty-SPLADE caveat).
  - Lab: class C, provisional, with RC-83's trigger: the operator puts chunk editing in go-live scope. The fix is then
    a named refusal or a resync mirror, and the ledger's list is corrected either way. If the census shows chunk
    edits on prod vision datasets, it moves to A.
- **RC-417 (fork + lab vendored, pre-existing, severity open (silent text loss, prevalence unknown), candidate: the sideways detector turns an
  upright one-column page 90°, and a DeepDOC parse of it stores one chunk holding only part of one paragraph; found
  2026-12-04 by the RC-408 runtime check; reproduced offline the same day):**
  - Observed: fixture `audits/p_parsers_20261202/rc408_lab/runtime/rc408_wraps.pdf` (Latin, Han, Thai paragraphs in
    a 170 pt column). A fork-profile dataset (DeepDOC, vision off, no extras) parsed it COMPLETED with one chunk, which
    holds only part of the Han paragraph: lines out of order, line ends lost or split off, no Latin or Thai
    text. Its positions (`x 511-607`) do not fit the column, and 607 exceeds the 595 pt page width. The same file on
    an upstream-kind dataset (Go DeepDOC) gives all three paragraphs. Record: `rc408_lab/README.md`, "Runtime
    check".
  - Control (2026-12-04, `rc408_lab/rc417_control/README.md`): **pre-existing, not a regression.**
    - The vendored `naive.chunk` was run offline on the fixture (one-off lab container, network none).
    - The live tree gives the deployed chunk byte for byte. `dc630a3e3^` (before RC-344) and `fe590f30e` (RC-344
      only) give the same chunk. RC-344 and RC-408 stay closed.
  - Where: fork `rag/utils/page_orientation.py` `sideways_line_structure`, called by `deepdoc/parser/landscape.py`
    `upright_sideways_raster` in `RAGFlowPdfParser.__images__`. Vendored at `vision_sidecar/vendor/` (fork
    `9b5b74784`, invariant 208); both files are byte-identical to prod `5166002f3`.
  - Bug: the detector calls a raster sideways when its column-ink variance exceeds its row-ink variance.
    - A single narrow text column puts all its ink in one vertical band. On the upright fixture page this gives row
      2872 < column 4133 at 216 dpi, so the page is turned 90°.
    - In the lab, the vendored RC-128 `page_text_source` then sends the page to OCR (`page_sources`:
      `ocr`/`raster_rotated`; without the turn, `text`/`visible_text_layer`).
    - OCR reads the turned page. Latin comes out correct and Thai garbled.
    - The layout model labels both `table caption`, and `_extract_table_figure` drops them. The Latin loss therefore
      comes from the layout label, not from recognition.
    - Shuffled Han lines survive in turned coordinates.
    - The document still ends COMPLETED. The text loss is silent.
  - Evidence: with only that decision bypassed (patched offline call), the same parse gives all three paragraphs.
  - Vision: with `measure_frames` (frame parsers), the page render reads the same decision.
    - Path: `_render_vision_units` (`task_executor.py:1063`) → `render_pdf_pages_isolated` → `_render_with_geometry` →
      `render_pdf_page_range` → `_page_geometry` (`rag/utils/pdf_render_isolated.py:107`).
    - The stored image stays unturned. The page gets no vision frame: the no-frame reason is
      `sideways raster (DeepDoc uprights it before OCR)` (`rag/utils/vision_frame.py:59-60`).
    - Lab reach from a canonical mode was not traced.
  - Production status: open, **confirmed in prod** (read-only probe, 2026-12-04; record ragflow_p1 `9a0fb6cc1`,
    `docs/develop/audits/prodbug_round4_20261025/rc417_prod_probe_20261204.md`; live parse code since `e167b23bc`).
    - Detector on the fixture: True, with the same row/column variance; the raster comes out 2526x1786.
    - The deployed DeepDOC naive parse loses the text by the same mechanism. Prod has no RC-128 handoff (the box text
      comes from OCR), but the outcome is identical: one shuffled Han chunk at x 511-607.
    - Two kinds of reach:
      - DeepDOC parses lose text.
      - For every parser, the vision frame is dropped on such pages (invariant 208).
    - Prevalence: the `→ rotate` log line is not usable, because prod's retained logs hold only one DeepDOC
      `__images__` call. The vision frame records the same decision:
      - The 2026-10-27 frame backfill: 1,395 of 26,726 page points (5.2%) across 4 vision collections.
      - Two more documents in the 11-15 executor logs.
      - In a text-layer sample of those two documents, all 49 fires with at least 50 chars were false positives:
        100% upright chars, often near-tie variances.
  - Lab: class **A** (prod's probe makes the prevalence not low).
    - Reach is shown at runtime on the canonical fork-profile parse. The effect is silent text loss on a COMPLETED
      document.
    - Fix: prod fixes the fork code (the prod session owns the fix order), and the lab re-vendors it, possibly in the
      RC-389/RC-410 pass.
    - Scheduled 2026-12-05: at the lab's request prod takes RC-417 as its next unit after the RC-464 strict-probe
      commit (Unit 1), ahead of RC-472 and RC-463. Deliverables: the source commit plus the `rc408_wraps.pdf` pin. U6 (the
      page-point order rebuild, paused PARTIAL) does not gate it (relayed).
    - This fixture could not judge the RC-408 fork-side runtime check. A second fixture with a 475 pt column, which
      the detector leaves upright (row_var 22072 > col_var 3286), closed it on 2026-12-04 (`rc408_lab/runtime2/`).
  - **Prod: FIXED and live (relayed 2026-12-06; commits checked read-only by the lab).**
    - Fix: `cbc680fa2` (invariant 316). A raster counts as sideways only when the variance test and the edge test
      agree, and the frame backfill refuses pages the old test may have turned. Files: `rag/utils/page_orientation.py`,
      `scripts/backfill_vision_frames.py` and the pin `test/unit_test/rag/svr/test_backfill_turned_at_parse_inv316.py`.
      `8188b2d27` changes only a docstring in `deepdoc/parser/landscape.py`.
    - Merged into prod main (`feat/artifact-enrichment-p1`) as `de13f98db`, which is the prod HEAD and has the plan
      pin `55f918263` as an ancestor. Live in `ragflow_test` from 10:55Z (relayed).
    - Pin files at `de13f98db`: `test/unit_test/rag/utils/test_sideways_detector_inv316.py`,
      `test/unit_test/rag/svr/test_backfill_turned_at_parse_inv316.py` and the fixture
      `test/unit_test/rag/utils/fixtures/rc408_wraps.pdf`.
  - **Lab: FIXED and deployed 2026-12-06 (R1 re-vendor from `de13f98db`, `audits/r1_revendor_20261206/README.md`).**
    - Vendored `page_orientation.py` (`cbc680fa2`) and `landscape.py`; spike `69bbc96e3`, api/ingestor/admin
      recreated 14:46Z, in-container md5s equal the repo.
    - `scripts/backfill_vision_frames.py` stays in R2 (correcting the line above that said R1 carries it): the lab
      entry predates RC-267 step 4 (`6a21c9db9`), which lies between it and `cbc680fa2`. No lab path runs the script.
    - Pins: the fork's `test_sideways_detector_inv316.py` (vendored; its P1 cell fails in `forktest.sh` because the
      allowlist cannot take `fixtures/rc408_wraps.pdf`) and the lab module `vision_sidecar/test_rc417_sideways_detector.py`
      with the fixture at `vision_sidecar/testdata/rc417/` (option (i)). Mutant M1 (variance test alone) killed.
    - Runtime: offline control on the R1 tree gives `SIDEWAYS False` and the bypass chunk byte for byte; the deployed
      smoke parse of `rc408_wraps.pdf` on a fork-profile dataset keeps all three paragraphs (RC-419 note for the one
      difference).
- **RC-418 (lab Go, pre-existing, severity open, candidate: the Go text layer drops Thai combining marks; found
  2026-12-04 by the RC-408 runtime check; observed, mechanism not located):**
  - Observed: on an upstream-kind dataset, the same fixture's Thai paragraph keeps 0 of its 17 combining marks
    (`น้ำ` → `นำ`, `ไม้` → `ไม`), while pdfplumber extracts them from the same file. The wraps join correctly
    (RC-408). The second RC-408 fixture (`rc408_lab/runtime2/`) gives the same result: the Go chunk keeps 0 of 70
    marks, and the fork-profile chunk of the same file keeps all 70.
  - Mechanism not located. `dedupeChars` (`internal/deepdoc/parser/pdf/pdfoxide/pdf_oxide_adapter.go:263`) ignores the
    text, but a zero-width mark has no overlap area there and is never a duplicate. Discriminator: the mark count of
    `GetPageChars` against `GetDedupePageChars` on the fixture (pdf_oxide extraction vs dedupe vs a later stage).
    Other scripts with non-spacing marks (Devanagari, Arabic harakat, decomposed Latin accents) may share it.
  - Production status: n/a (Go path).
  - Lab: class C, provisional. Folded into the RC-411 enumeration (P-PARSERS, the same Go text-layer path), which
    sets its class with the census of affected scripts.
  - **Mechanism located 2026-12-04** (RC-411 enumeration, `rc411_enum/ENUMERATION.md`, offline probe with the real
    analyzer):
    - The marks survive extraction and dedupe: 70/70 at the binding, at `GetPageChars`, at `GetDedupePageChars`
      (0 dropped) and at `Engine.ExtractChars`, with the Thai base count constant at 189.
    - pdf_oxide reports every mark with width 0. On the merge path, `matchCharsToBoxes`
      (`internal/deepdoc/parser/pdf/parser_ocr.go:472`) assigns a char only at overlap ≥1e-6. The intersection of a
      zero-width char is 0 (`util/geometry.go:255`), so it is never assigned.
    - `charsOutsideDetectBoxes` then skips it, because `usableNativeChar` (`:389`, `:394`) requires `X0 < X1`. All
      70 marks land in neither path, and the stored chunk keeps 0.
    - The vendored sidecar keeps them: the lab's RC-128 `_assign_chars` (`vendor/deepdoc/parser/pdf_parser.py:912`)
      gives each char to the box that holds its centre, and drops no char. Prod has not taken RC-128, and its twin
      is RC-425.
    - Scope: this is proven on the merge route with at least one detect box. With none, `ocrMergeChars` returns nil
      and `CharsToBoxes` keeps every glyph.
  - Census (generated fixtures, one producer, `run2/` and `run3/`):
    - Every zero-width mark is lost on the merge path: Thai, decomposed Latin (`e`+U+0301), Arabic harakat, and the
      Devanagari Mn signs.
    - Width-bearing Devanagari Mc signs survive (9/9). The rule is geometric, not per script.
    - The Hebrew and Vietnamese census pages are routed off the merge path (RC-424).
  - Lab: **C**, settled on 2026-12-04 from provisional C. It loses text on every merge-route page of a Go DeepDOC
    parse of such a text layer.
    - Class against the census (`audits/readiness_20261107/prod_usage_census.md`): prod parses its 15 DeepDOC
      datasets (naive 8,429 docs, book 1,405) through the fork path, which the lab serves from the vendored sidecar
      and which keeps the marks. The Go DeepDOC path is reached by upstream-kind datasets and by the upstream chunker
      ids. Neither has census use: `paper` has 1 doc, the others 0.
    - Not B yet: no P-PARSERS document plans changes to `matchCharsToBoxes`, `usableNativeChar` or `IsScanNoise`
      (T0, T1 and T2 checked; result review Q4).
    - Triggers: P-PARSERS plans a Go text-layer unit (all three ride along, so B); or Go DeepDOC PDF parsing enters
      go-live use (upstream-kind datasets or the upstream chunker ids on PDF).
    - Fix shape for the design: give a zero-area glyph to the box holding its centre, or to its base glyph's box (the
      RC-128 rule), and pin it per script cell.
- **RC-419 (lab vendored, pre-existing, Low, candidate: a paragraph's final punctuation glyph becomes its own box in
  the fork DeepDOC parse; found 2026-12-04 by the RC-417 control parse; observed offline, mechanism not located):**
  - Observed: on the RC-408 fixture, with RC-417's sideways decision bypassed (`rc408_lab/rc417_control/`,
    `live_nosideways.json`, `base_nosideways.json`):
    - At `__images__`, the paragraph-final `.` (Latin) and `。` (Han) come out as separate boxes. Their coordinates
      are Python floats, where the OCR boxes' are numpy float32, so they have a different origin.
    - The chunk then reads `sunrise .`. The `。` is missing, and the last Han wrap becomes `\n`.
  - Same output on `dc630a3e3^` and the live tree, so it is not RC-344/RC-408.
  - The Go path keeps both marks (`rc408_lab/runtime/chunks_upstream.json`).
  - Production status: open, partly confirmed (prod's RC-417 probe, ragflow_p1 `9a0fb6cc1`; patched control path with
    the sideways decision bypassed):
    - The Latin `.` is missing already at `__images__`. In prod it gets no separate box, unlike the lab.
    - In the deployed (turned) parse, OCR keeps the `.` (`wall before sunrise.`).
    - The `。` is kept through `_concat_downward` and lost in the chunk, so after the parser (the chunker; `。` is a
      delimiter).
    - Mechanisms not located.
  - Lab: class C. Trigger: the RC-389 re-vendor (re-run this fixture after it), or the mark is observed on a real
    document.
  - **Re-run after R1 (2026-12-06, which carries RC-389):** persists, in a changed form.
    - Offline control on the R1 tree: as before (`sunrise .`, `。` missing).
    - Deployed fork-profile parse (`r1_revendor_20261206/deploy/smoke/parse_chunks.json`): `sunrise .` stays; the `。`
      is now kept but stands on its own line at the first Han wrap (`空气里\n。\n充满了`), not after `味道`. The
      deployed path differs from the offline control here (dataset parser config, not traced). Class unchanged; the
      trigger is spent, so the remaining one is a real document.
- **RC-420 (fork, pre-existing, severity open, candidate: a Thai text-layer paragraph is lost at `__images__`;
  found 2026-12-04 by the prod session's RC-417 probe, relayed; observed on a patched control path only):**
  - Observed in prod (ragflow_p1 `9a0fb6cc1`, `rc417_prod_probe_20261204.md`): with the sideways decision bypassed,
    the fixture's Thai paragraph is missing. `page_chars` holds 101 upright Thai chars, but no `__images__` box
    carries Thai. Mechanism not located.
  - Lab: the same control on the vendored tree keeps the Thai paragraph (`rc408_lab/rc417_control/`,
    `live_nosideways.json`). There the page reads its text layer through RC-128 `page_text_source`
    (`text`/`visible_text_layer`), which prod lacks. The vendored deepdoc is older than prod's (RC-389).
  - Production status: open, candidate (patched path; the deployed path loses the page first, RC-417).
  - Lab: class C. Trigger: the RC-389 re-vendor (re-run this fixture after it with the RC-417 bypass), or the RC-417
    fix landing in prod, whichever comes first.
- **RC-421 (fork, pre-existing, severity open, candidate: Latin word spaces are lost at `__images__`; found
  2026-12-04 by the prod session's RC-417 probe, relayed; observed on a patched control path only):**
  - Observed in prod (ragflow_p1 `9a0fb6cc1`): with the sideways decision bypassed, three intra-line spaces of the
    fixture's Latin paragraph are missing at `__images__` (`quickbrown`, `thelazy`, `everyflowerbed`). Mechanism
    not located.
  - Lab: the same control keeps every Latin word space (`live_nosideways.json`, text layer through RC-128).
  - Production status: open, candidate (patched path).
  - Lab: class C, with RC-420's trigger.
  - **RC-420 and RC-421, lab re-run after R1 (2026-12-06):** the bypass is no longer needed, because the R1 detector
    leaves the page upright. Both the offline control and the deployed smoke parse keep the Thai paragraph and every
    Latin word space (`r1_revendor_20261206/README.md` §5, §6). Lab: no defect observed; the class C holds for the
    prod side only (prod lacks RC-128). Trigger for the lab: none left but a real document.
- **RC-422 (fork, pre-existing, severity open, candidate: deleting one chunk deletes the whole vision page point of
  every page that lists it; found 2026-12-04 by the prod session's RC-410 U6 enumeration, relayed; code read in
  prod):**
  - Where (prod): `DocumentService.delete_vision_regions_by_chunk_ids` (`api/db/services/document_service.py:197` in
    ragflow_p1) deletes by `source_chunk_ids_kwd` with `MatchAny`. A page point lists every source chunk on its
    page, so the delete of one chunk removes the page point, image vectors included, until a re-parse.
    `rm_chunk` (`chunk_api.py:1386-1391`) ignores the method's `False` result.
  - Prod record: ragflow_p1 `docs/develop/audits/prodbug_round4_20261025/rc410_u6_enumeration_20261204.md`.
  - Production status: open, candidate.
  - Lab reach, by call path: the lab's chunk delete is Go. The route is `DELETE
    /api/v1/datasets/:dataset_id/documents/:document_id/chunks` (`internal/router/router.go:445`) →
    `ChunkHandler.RemoveChunks` (`internal/handler/chunk.go:509`) → `ChunkService.RemoveChunks`
    (`internal/service/chunk/chunk.go:1366`) → `docEngine.DeleteChunks` on the text index only (`:1413`). No vision
    step, so the over-delete does not reach the lab. The vendored copy (`vision_sidecar/vendor/api/db/services/
    document_service.py:154`, caller `vendor/api/apps/restful_apis/chunk_api.py:1383`) is not on a canonical-mode
    path.
  - Twin check: the Go route has the opposite defect. A deleted chunk's region point stays, and its id stays listed
    in the page point's `source_chunk_ids_kwd`. This is the delete side of RC-416, which covers chunk edits only.
  - Lab: class D for the over-delete. The under-delete twin goes with RC-416 and shares its trigger (chunk editing
    in go-live scope). Reopen if the lab ever serves the vendored `rm_chunk`.
- **RC-423 (fork, pre-existing, severity open, candidate: Docling page points whose sources are all image chunks
  hold page text that contains none of those sources' current text; found 2026-12-04 by the prod session's RC-410
  U6 enumeration, relayed; observed in prod data, cause open):**
  - Observed (prod): 159 page points in 19 documents. Their sources are 169 image chunks, and the stored page text is
    longer than and contains none of the sources' current text. Prod's U6 skips and counts them.
  - Cause, two candidates (prod):
    - image-chunk text rewritten after ingest without a resync;
    - the build's rendered page-text fallback or its dedupe (`task_executor.py:1472` in ragflow_p1:
      `vision_page_text(page_related_chunks) or fallback_page_text`).
  - Prod record: the same U6 enumeration file.
  - Production status: open, observed, mechanism not located.
  - Lab reach, by call path:
    - The vendored build carries the same line (`vision_sidecar/vendor/rag/svr/task_executor.py:1497`). It runs on
      the fork index path that RC-410's entry traces from the canonical index mode.
    - The lab's Go chunk edit does not resync vision points (RC-416), so the rewrite candidate reaches the lab too.
  - Lab: class C, provisional, until prod names the cause. A build-path cause is fixed in prod and re-vendored (A at
    that point). A rewrite cause folds into RC-416.
- **RC-424 (lab Go, pre-existing, severity open, candidate: Go routes a mark-dense text layer to OCR as scan noise;
  found 2026-12-04 by the RC-411 enumeration census; measured offline with the real analyzer):**
  - Where:
    - `processPage` (`internal/deepdoc/parser/pdf/parser.go:187`) computes `util.IsScanNoise`, and a scan-noise page
      skips the merge path (`:317`).
    - `IsScanNoise` (`util/garbled.go:339`) first returns false for fewer than 30 non-space chars or a digit share of
      at least 10%. Otherwise it needs one run of at least 4 lowercase Latin letters, 2 CJK, or 4 non-ASCII letters.
      A combining mark is not a letter, so it resets the run (`:387-393`).
    - `IsGarbledPage` calls it twice: unguarded at `:310`, and behind the `OcrCanRepresent` early return at `:321`.
      `processPage`'s call has no guard.
  - Measured (`audits/p_parsers_20261202/rc411_enum/run3/`):
    - **On paragraph strings of 101-288 runes:** true only for fully pointed Hebrew. Ordinary Hindi, pointed Arabic
      and NFD Vietnamese all pass.
    - **On short one-line census pages:** it trips for pointed Hebrew, Arabic, Devanagari and NFD Vietnamese.
    - **Hebrew** goes to detect+recognize, and the OCR text replaces a clean text layer with garbage:
      `ספור דבר מכתב` → `0977 722 222P`.
    - **Vietnamese** goes to detect+recognize too, and its OCR text loses almost every diacritic (one `é` survives).
    - **Arabic and Devanagari:** detect+recognize returned nothing, so the merge fallback (`parser.go:338`) kept the
      text layer, minus RC-418's marks.
  - Fork twin: none. The vendored parser has no scan-noise route, and RC-128 keeps the text layer.
  - Production status: n/a (Go path).
  - Lab: **C**, with RC-418's census reasoning and triggers (same Go DeepDOC path, no census use).
    - Fix shape for the design: let combining marks continue a letter run. The other option, putting the route
      behind the `OcrCanRepresent` guard, does nothing until RC-428 is fixed: the alphabet never loads, so the guard
      is always true.
    - The real-world rate is not measured: pointed-Hebrew documents and short mark-dense pages. Fully vocalised
      Arabic is not measured either; the test string left `ال` unpointed, and that gave it a run of 4.
- **RC-428 (lab Go, pre-existing, severity open, candidate: the OCR alphabet never loads, so every `OcrCanRepresent`
  guard is always true; found 2026-12-04 by the RC-411 enumeration, advisor check of the probe's `Garbled` flag; code
  read and file absence observed in the lab runtime):**
  - Where: `loadOCRAlphabet` (`internal/deepdoc/parser/pdf/util/garbled.go:221`) reads
    `<GetProjectRoot()>/internal/rag/res/deepdoc/ocr.res` (`:224`). On a read error the alphabet stays empty, and
    `ocrCanRepresent` then returns true (`:249-251`).
    - `GetProjectRoot` (`internal/utility/path.go:28`) uses `RAGFLOW_CONF_DIR`, `RAG_PROJECT_BASE` or
      `RAG_DEPLOY_BASE` if set. Otherwise it looks for the build-time source's `go.mod`, and failing that the
      binary's parent.
  - Observed (2026-12-04): `internal/rag/res/deepdoc/ocr.res` is not in the repo. In `ragflow-go-app-ingestor-1`
    (binary `/ragflow-go/bin/ragflow_server`, no root env set, root `/ragflow-go`) it is not at
    `/ragflow-go/internal/rag/res/deepdoc/` either. The image ships it at `MODEL_DIR=/ragflow-go/rag/res/deepdoc/ocr.res`
    (also `/ragflow/rag/res/deepdoc/` and `/lab-assets/rag/res/deepdoc/`).
    - The path came with upstream `60016b39c` ("move res into internal", #20390). The lab's model dir did not move.
  - Effect: both guards are dead.
    - `IsGarbledPage` (`:315`): a clean text layer in a script the recogniser cannot spell is still sent to OCR on
      font-encoding garbling or scan noise.
    - `buildTextBoxes` (`parser_ocr.go:693`): such a box's native text is cleared and re-OCRed.
    - This is the intended protection for Thai, Hebrew, Arabic and Devanagari text layers, and it makes RC-424
      worse.
  - Fix shape: read the alphabet from the DeepDOC model dir that the analyzer already resolves (`MODEL_DIR` /
    `DEEPDOC_MODEL_DIR`, `common.HasModelFiles` lists `ocr.res`). Pin one load test and one guard cell.
  - Production status: n/a (Go only).
  - Lab: **C**, with RC-418's census reasoning and triggers (same Go DeepDOC path).
- **RC-429 (fork, pre-existing, severity open, candidate: `QdrantConnection.update` can resurrect a point deleted
  between its scroll and its write; found 2026-12-04 by the prod session's RC-410 U6 enumeration §F1 and sol r1 V7,
  relayed; code read, reach not measured):**
  - Where (prod): `QdrantConnection.update` (`rag/utils/qdrant_conn.py:1858` in ragflow_p1) scrolls the matched
    points. It then writes them back, either with `overwrite_payload` or, when a vector or lexical field changed,
    with an upsert of the full `PointStruct` (about `:1958-1997`). Nothing checks between the scroll and the write
    that the point still exists.
  - Effect: a delete in that gap is undone by the upsert. Such deletes include `rm_chunk`'s MatchAny vision delete
    (RC-422), document delete or reparse, and the settle purge.
    - The reach is wider than page points: `update` is also the text-chunk edit path (`chunk_api` `update_chunk` →
      `docStoreConn.update` on `ragflow_<tenant>`). It upserts whenever the lexical source fields change, so a text
      chunk edited while it is being deleted can come back.
    - It needs a concurrent edit and delete, so it is rare.
  - Related, but a different store: RC-280 R4 (unlocked parser_config RMW in MySQL).
  - Prod record: ragflow_p1 `docs/develop/audits/prodbug_round4_20261025/rc410_u6_enumeration_20261204.md` §F1.
  - Production status: open, candidate.
  - Lab reach:
    - The Go chunk update paths have no twin. `ChunkStore.UpdateChunks` (`internal/engine/qdrant/chunkstore_update.go:183`)
      and `DocEngine.UpdateChunks` (`docengine.go:571`) write key-scoped `set_payload` by point id or filter, and
      `PUT /points/vectors`. Neither creates a missing point. The Go metadata twin is RC-426.
    - Sidecar (traced 2026-12-04, `audits/rc429_430_reach_20261204/`, sol r1 APPROVE WITH CHANGES):
      - No canonical-mode path reaches any of the vendored `update` call sites (`update_callers_reach.md`).
      - The guards close it whatever the callers:
        - G4: the payload-only branch's `overwrite_payload` is `PUT …/points/payload` (qdrant_client 1.18.0 in the
          lab image). No forkindex route admits it, so it is refused at `internal/ingestion/forkindex/gateway.go:882`.
        - G5: its upsert is admitted only for the attempt's own points, or for dataset vg1 rows inside the Fence.
      - Prod note from the trace: dataset_nav's remove and split paths pass rows read back through `get()`, which
        carry `q_<dim>_vec`. So membership-only changes take the whole-point upsert branch in prod too.
  - Lab: **D** (2026-12-04, was C provisional), by the guards above.
- **RC-430 (fork, pre-existing, severity open, candidate: no lock excludes any vision page-point writer, so
  concurrent whole-point read-modify-writes overwrite each other's fields; found 2026-12-04 by the prod session's
  RC-410 U6 enumeration §F1, table R1-R6, R5i, S1-S8, relayed; code read):**
  - Where (prod): every page-point writer writes without a lock:
    - the resync;
    - the availability writers (by source ids, by document);
    - `rm_chunk`, document delete and reparse, and dataset delete;
    - the ingest insert;
    - the frames, page-size and navigation-kind backfills.
    - The only lock that exists is the enrichment lock, and its holders never touch page points.
  - Effect: R1 (the resync: text, tokens, sparse), R2 (`available_int` by source ids) and R4 (`available_int` by
    document) are each whole-point RMW through `conn.update`. When two run concurrently, the later write restores
    the fields the earlier one changed. Example: a chunk edit's resync that read before an availability toggle
    writes the old `available_int` back. The deletion-side case is RC-429.
  - Prod's U6 avoids both: it runs in a writers-stopped window and writes key-scoped. It fixes neither.
  - Production status: open, candidate.
  - Lab reach:
    - The Go writers are key-scoped (`set_payload` of only the changed keys; the comment at
      `chunkstore_update.go:241-243` names this race), so a Go write does not restore another writer's fields.
    - The lab has no edit-time resync (RC-416).
    - The sidecar (traced 2026-12-04, `audits/rc429_430_reach_20261204/`) does not reach `update`, and its upserts
      are scoped (RC-429 G4/G5). The whole-point RMW clobber does not occur in the lab.
    - **Lab residual: the insert against the status toggle.**
      - The fork insert reads the document status per insert (text `chunk_service.py:335`, vision
        `task_executor.py:1809`, TOC). The gateway answers it live and admits only points that carry that value
        (`forkindex/state.go:216-234`).
      - Two Go status writers take no run lease: `BatchUpdateDocumentStatus` (`document_dataset_update.go:35-162`)
        and `updateDocumentStatusOnly` (`document_parse.go:997-1025`, called from `UpdateDatasetDocument` and the
        fork PATCH).
      - Nothing re-applies availability after the attempt.
      - So a toggle during a fork parse leaves the new points at the old `available_int`: a disabled document can be
        retrieved, and the reverse.
      - Fix shape: the Go-native pipeline's re-read right before its write (`stampDocumentAvailability`,
        `pipeline_executor.go:646-658`). Either re-apply the live status to the attempt's points at range
        completion, or have the toggle take the run lease.
      - Code read; not reproduced.
    - **Second instance (2026-12-05, P-RC267 Go plan, `audits/prc267_go_plan_20261205/trace_lock_and_prod_bump.md`
      B4): the enrichment group insert against the same lease-free toggles.**
      - The group gateway requires every group point to carry `available_int = 1` (`forkindex/enrichment.go:216`).
      - The loader reads only available members (vendored `artifact_enrichment.py:167,1628`).
      - A toggle that disables the document between the loader read and the group insert therefore leaves the new
        group points available on a disabled document.
      - The toggle under the fork PATCH's reset lease (`fork_document_update.go:203-210`) is excluded.
      - Same fix shape, same class. P-RC267 does not take it: a generation neither causes nor fixes it.
  - Lab: **C, provisional** (2026-12-04, the residual named above; it needs a toggle during a fork parse). It moves
    to A if the go-live review counts disabled-document leakage as release-blocking.
  - Class check 2026-12-05 (A test, read-only): **stays C.**
    - Census use: the census does not measure document toggles, so prod was probed (READ ONLY session, under
      `timeout`; `audits/rc429_430_reach_20261204/rc430_doc_status_probe.py`, output `…_output.txt`): of the live
      datasets' documents, status 1 = 9,965 (244 with chunks), status 0 = 1,276 (0 with chunks; 1,207 updated in
      the last 90 days). Prod disables documents, but no disabled document holds chunks. The probe is a snapshot:
      it cannot see a toggle that was later reverted.
    - Not worse than prod: the lab gateway answers the insert-time status read live
      (`internal/ingestion/forkindex/state.go:214-235`, `serveDocumentStatus`), as prod's per-insert read does.
      Prod's toggle (`api/apps/restful_apis/document_api.py:2170` `batch_update_document_status`, read 2026-12-05)
      writes the document status, then `apply_document_availability_to_stores` (`:2259`), with no lock and
      no parse check. The read-then-write window is the same on both sides.
    - Re-check trigger: a census refresh that shows disabled documents with chunks, or a package that changes the
      Go status writers.
- **RC-431 (lab Go + fork insert, pre-existing, Low, candidate: a chunk delete during a fork parse can be undone for
  a while by the fork insert's upsert retry; found 2026-12-04 by the RC-429/430 reach review, sol r1 F1; code read):**
  - Where:
    - `ChunkService.RemoveChunks` (`internal/service/chunk/chunk.go:1366-1413`) deletes a document's points by doc_id
      (delete_all) or by ids. It takes no fork run lease and has no fork gate.
    - The fork insert retries its upsert (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1755-1767`).
  - Effect:
    - An upsert that committed but lost its response is re-sent after the delete, and the deleted points come back.
    - The retry returns the earlier error, so the attempt fails and its compensation deletes them
      (`forkrun/sidecar.go:366ff`). The resurrection is transient.
    - A chunk delete without a retry, while the parse is still writing, is simply overwritten by the later parse
      output. That is expected.
  - Prod twin: `rm_chunk` during a parse (prod's insert has the same retry). Prod status: candidate, not checked.
  - Lab: **C** (transient, and compensated).
- **RC-432 (lab Go, pre-existing, severity open, candidate: a dataset delete can drop the vision output of a
  document created after its lease snapshot while that document's run is live; found 2026-12-04 by the RC-429/430
  reach review, sol r1 F2; code read, reach PLAUSIBLE):**
  - Where: `deleteDataset` (`internal/service/dataset/crud.go:530-606`) snapshots the document ids (`:533`) and
    leases only those (`:542`). It then calls `DropDatasetVision` (`:599`), before the in-transaction late-document
    recheck (`ErrDatasetChanged`).
  - Effect:
    - A document created after the snapshot, with a live run, is outside the guard, and its vision collection is
      dropped anyway.
    - The recheck then refuses the delete, but the drop cannot be rolled back.
  - Production status: n/a (Go only).
  - Lab: **C, provisional** (it needs an upload and a parse start inside the delete's window). Re-checked
    2026-12-05 with RC-430: stays C; no unit now. Trigger: any package that changes `deleteDataset` (it then rides
    along as B: move `DropDatasetVision` after the late-document recheck, or lease the late documents).
- **RC-433 (fork + lab vendored, pre-existing, Low, fixed in prod (not live): the visual graph's collection probe
  swallowed read errors; found and fixed 2026-12-04 by the prod session (aftermath P1), relayed; lab reach by call
  path):**
  - Where: `_load_vision_points` (`vision_sidecar/vendor/rag/visual_graph.py:1926-1932`) probes the per-dataset
    collection and then the legacy tenant-wide one under `try: … except Exception: continue`.
  - Effect:
    - A read error on the per-dataset collection counts as "absent". With a legacy collection present, the graph is
      built and replaced from the wrong source (kb_id-filtered).
    - Without one, the build ends in the misleading "no vision collection found … is Vision RAG enabled and
      ingested?".
  - Production status: fixed, ragflow_p1 `b3508c03b` (invariant 302). The try/except is removed, so only a clean
    False moves on to the legacy collection. Pins: five `test_aftermath_*` cells in
    `test/unit_test/rag/test_visual_graph.py`, three mutants killed. Record:
    `docs/develop/audits/aftermath_cleanup_20261204/plan_visual_graph_1936.md`. Not live (restart needs the
    operator's OK). Prod reach today is the misleading message only, because prod has no legacy collection.
  - Lab reach (call path): `canonical.py:684` (`fork-vg.v1`) → `run_vg_mode` → `canonical_vg.py:455`
    `TaskHandler._run_visual_graph` → vendored `task_handler.py:678` `run_visual_graph_for_kb` →
    `visual_graph.py:2001` `_load_vision_points`. The alignment refresh (`:2509`) shares the loader.
  - Lab effect today: the misleading message only. `qdrant-go` holds no legacy `ragflow_<tenant>_vision` collection
    (collection list read 2026-12-04), so the wrong-source build is latent. The build fails either way.
  - Prod's reviewer suspected (unchecked) that a Qdrant without the `/collections/{name}/exists` endpoint would raise
    on every probe after the fix. It does not apply here: lab Qdrant is 1.19.0, and the vendored pin is
    `qdrant-client>=1.18.0` (`vendor/pyproject.toml:104`).
  - Lab: **C**. No data loss or wrong answer while no legacy collection exists. Trigger: the next re-vendor of
    `rag/visual_graph.py` carries `b3508c03b` and its pins. Re-pointed 2026-12-05: that file has RC-267 history, so
    it moves in unit R2 of `audits/revendor_enum_20261205/ENUMERATION.md`, not in the RC-417/RC-389 pass (R1).
- **RC-434 (prod gate script, pre-existing, Low, fixed in prod: `scripts/verify_vision_rebase.sh` honoured an
  operator-set `PYTEST_ADDOPTS`; found 2026-12-04 by the prod session, relayed; code read):**
  - Where: `run_pytest` (ragflow_p1 `scripts/verify_vision_rebase.sh:84-87`, read-only) runs pytest in the caller's
    environment.
  - Effect: a `PYTEST_ADDOPTS` set by the operator (for example `-k` or `--deselect`) can deselect any block's pins,
    and the block still passes. Every gate block is affected.
  - Production status: fixed, ragflow_p1 `c2e3baaf6` (invariant 304, relayed 2026-12-04). The script runs one
    `unset PYTEST_ADDOPTS PYTEST_PLUGINS PYTEST_DISABLE_PLUGIN_AUTOLOAD PYTHONOPTIMIZE` right after
    `set -euo pipefail`, and child processes inherit the cleared environment. The fix is at script level, not inside
    `run_pytest`, because the U-A baseline run (`"$PYTHON_BIN" -m pytest` in a git-archive temp dir, `:2258`)
    bypasses `run_pytest`.
    - Scope is wider than `PYTEST_ADDOPTS` (plan sol r1 F5). `PYTEST_PLUGINS` (a plugin that drops items) and
      `PYTHONOPTIMIZE` (stripped asserts) can each pass silently with exit 0; prod measured both in `ragflow_test`
      with pytest 9.0.2. `PYTEST_DISABLE_PLUGIN_AUTOLOAD` instead causes a loud false failure: the async pins fail.
    - Pins: C0-C5 in `test/unit_test/scripts/test_rebase_tooling.py` run the gate's own prologue through the real
      `run_pytest` with sentinel probes. A further pin checks where the `unset` sits in the script. C1-C5 fail on
      the old HEAD, and all six mutants (M1-M6) are killed. Gate block 304, run alone with all four variables set:
      7 passed, EXIT=0. The full gate was not run.
    - Recorded limit: a later command-local assignment (`PYTEST_ADDOPTS=… "$PYTHON_BIN" -m pytest`) would pass
      every check.
    - Records: `audits/aftermath_cleanup_20261204/plan_rc434_pytest_env*.md`, `diff_rc434_sol_r1.md`, audit entry
      "RC-434". No restart is needed because the gate is not a live process.
  - Lab: **D** (no lab reach). The script is not vendored: `scripts/verify_vision_rebase.sh` is refused by the vendor
    path allowlist (`vision_sidecar/test_vendor.py:578-581`), and the lab has no copy (`go_lab_rebase_prompt.md:4034`).
    The lab twin `vision_sidecar/harness/forktest.sh` passes only named variables into its container (`docker run`
    at `:114-122`, plus the lab-mode `-e` list at `:110-111`), so a host `PYTEST_ADDOPTS` does not reach it. Its
    collection step also runs with `-o addopts=` and prints a per-file collected count, and fails on an empty file
    (`:141-149`).
  - Lab twin check for the widened scope (2026-12-04): `PYTEST_PLUGINS`, `PYTHONOPTIMIZE` and
    `PYTEST_DISABLE_PLUGIN_AUTOLOAD` do not reach the container either. `forktest.sh` passes only named `-e`
    variables (`:51`, `:110-111`, `:121-122`), and the `ragflow-go-lab-app:local` image sets none of the four
    (`docker image inspect` Config.Env, read 2026-12-04). No change.
- **RC-435 (upstream Python, pre-existing, severity open, fixed in prod (not live): the structure merge ignores the
  doc-store insert error list; found and fixed 2026-12-04 by the prod session (aftermath P1, invariant 303),
  relayed):**
  - Where: `_struct_doc_storage_dedup_batch` (`rag/advanced_rag/knowlege_compile/structure.py`) ignores the error list
    that `docStoreConn.insert` returns at all four insert sites: the main write, and the stored-, new- and
    merged-relation rewrites. Qdrant and ES return errors as a list and do not raise. `merge_compiled_structures`
    (prod `:3208`) also turned every raise into `inserted=updated=0`, with a successful compile.
  - Effect: a refused main write counted as stored, its entity aliases were published, and relations were rewritten
    to canonical rows that never landed.
  - Production status: fixed, ragflow_p1 `78280760c` + `9129b4870` (invariant 303). A new `_struct_store_insert`
    raises on a non-empty list, the batch writes only through it, and the `:3208` except is removed (the lock
    `finally` is kept). On the task path the document then settles FAIL and `_sync_progress` purges it by doc_id.
    Pins: `test_structure_merge_writes_inv303.py` (17). Gate block 303. Not live (restart needs the operator's OK).
  - Prod call paths: `chunk_post_processor.run_document_structure_compile` → `runner.run_structure_compile_over_batches`
    → `_run_flush` (doc scope) → `merge_compiled_structures`, and `rag/flow/compiler/compiler.py:674`.
  - Lab: **D** (no lab reach, two guards):
    - Task path: the plan refuses `structure_compile` for any configured template group
      (`vision_sidecar/canonical_plan.py:416-418`). The template ids come only from those group ids
      (vendored `chunk_post_processor._parser_config_compilation_template_ids`). No canonical mode calls
      `_run_document_post_chunking_if_last` either.
    - Flow path: vendored `compiler.py:674` runs only inside a `Pipeline`. Two vendored dataflow entries run one:
      `TaskHandler.handle` → `_run_dataflow` (`task_handler.py:283-287`) and the older `task_executor.run_dataflow`
      (`task_executor.py:2523`, `Pipeline` at `:2542-2551`, called only from `do_handle_task` `:3175/:3225`). No
      canonical module calls `handle`, `run_dataflow` or `do_handle_task`. The canonical modes call named steps only:
      index builds chunks with `ChunkService.build_chunks` (`canonical_bootstrap.py:687`) and builds a
      `TaskHandler` only for the TOC thread (`canonical_index.py:923-928`); enrich `canonical_enrich.py:992`; VG
      `canonical_vg.py:455`.
    - Go twin: the Go structure merge works in memory (`MergeIntoStore` on a `common.MemStore`,
      `internal/ingestion/component/knowledge_compiler/structure/merge.go:698`) and returns the dedup and
      relation-rewrite errors (`structure/structure.go:238-249`). The compiler emits its products as plain chunks
      (`knowledge_compiler/component.go:236-247`), and the durable writer returns any `InsertChunks` error before it
      deletes superseded rows (`internal/ingestion/knowledge_compile/writer.go:633-645`). No twin defect.
- **RC-436 (fork, pre-existing, Low, fixed in prod (not live): `QdrantConnection.insert` returns a stale error after
  a successful retry; found and fixed 2026-12-04 by the prod session (invariant 303 diff, sol r1 F1), relayed):**
  - Where: the vendored retry loop (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1755-1767`) sets
    `res = [str(error)]` on a failed attempt and returns `res` after a later successful upsert.
  - Effect: a write that landed is reported as failed. This affects every caller that checks the list: chunk inserts
    (inv213), wiki and artifact_enrichment.
  - Production status: fixed in ragflow_p1 `78280760c` (a successful retry returns `[]`; `9129b4870` is the
    invariant 303 impact doc). Pins: two
    `test_qdrant_conn.py` aftermath pins. Not live.
  - Lab reach: the fork modes use the real vendored `QdrantConnection` on a REST client to the Go gateway
    (`canonical_index.py:607-623`). In index mode, `_insert_main_chunks` raises "Insert chunk error" on a non-empty
    list (vendored `chunk_service.py:489-492`), and the range fails. The Go compensation then deletes its points
    unless a stop or a lost lease intervened, in which case the document purge or the next owner's pre-run purge
    removes them (`forkrun/sidecar.go:366-385`, see RC-431).
  - Lab effect: a parse that succeeded is reported as failed and must be re-run. No data is lost. Enrichment and VG
    callers were not traced.
  - Go twin: none. `ChunkStore.InsertChunks` (`internal/engine/qdrant/chunkstore.go:338`) makes one attempt per batch,
    and `Client.request` (`connector.go:76`) does not retry, so every error it returns is fresh.
  - Lab: **C**. Trigger: the next re-vendor of `rag/utils/qdrant_conn.py` carries `78280760c` and its pins.
- **RC-437 (prod tests, pre-existing, Low, candidate: two order-dependent unit tests; found 2026-12-04 by the prod
  session, relayed):**
  - Observed in prod: `test_rc261_lock_lease.py::test_t10…` and
    `test_compiler_tree_templates.py::test_pipeline_tree_template_preserves_canonical_raptor_knobs` fail in a full
    `rag/svr/task_executor_refactor` + `rag/utils` + `rag/flow` run on the unedited tree, and pass alone. The
    polluting test is not identified.
  - Production status: open.
  - Lab: **C, provisional**, for `test_compiler_tree_templates.py` only. It is vendored (`vision_sidecar/manifest.json:6090`).
    The lab never runs the whole directory, but `vision_sidecar/harness/forktest.sh` runs all its named files in one
    pytest process (`:149`, `$pytest -q -rfE "$@"`), so order pollution there is possible. The polluting test is unknown, so lab exposure is
    unproven. `test_rc261_lock_lease.py` is not vendored: **D** for that test. Trigger: a `forktest.sh` run that
    includes `test_compiler_tree_templates.py` fails, or the re-vendor of that file.
- **RC-438 (upstream Python, pre-existing, Low/candidate per site, prod record rows: remaining knowledge-compile write
  and error-surfacing gaps; found 2026-12-04 by the prod session's aftermath P1 enumeration, relayed; code read in
  prod):**
  - Record: ragflow_p1 `docs/develop/audits/aftermath_cleanup_20261204/enumeration_p1_rest.md`. Prod line numbers;
    the verdicts are prod's:
    - `structure.py:2107` (grouped embed) and `:1575` (`_struct_reembed_payload`), LOW: a merged-row embed failure
      drops the merge (the duplicates and the union of chunk ids), or skips a merged relation's alias rewrite.
    - `:2653` (`_struct_upsert_graph_json`) and `:2712` (`_struct_upsert_tree_graph_rows`), candidate: their
      insert/update results are ignored.
    - `:3233` (graph rebuild in `merge_compiled_structures`), LOW: a rebuild failure is logged, and the graph JSON
      goes stale.
    - `:2192` (relation search in `_struct_doc_storage_dedup_batch`), LOW: the alias rewrite reads at most 10,000
      relations per scope.
    - `runner.py:555` (the final `asyncio.gather` of `run_structure_compile_over_batches`, after `_submit_batches`), LOW: a failed flush surfaces only at the final gather, after later flushes
      and LLM spend. The task path purges the FAIL document; the canvas path has no rollback.
    - `_common.py:321` (`doc_storage_insert`), candidate: another insert that ignores its error list.
  - Production status, per row (split 2026-12-04, relayed by the prod session):
    - `:2653` `_struct_upsert_graph_json` and `:2712` `_struct_upsert_tree_graph_rows`: **fixed** in ragflow_p1
      `49bc3f72b` (invariant 305, not live until an operator-approved restart). Both writers now raise on a refused
      insert (the error list, via `_struct_store_insert`) and on an update that returns False. The callers keep their
      best-effort handlers (log and continue), so the task or canvas still succeeds. The refusal is now logged,
      `merge_compiled_structures` leaves it out of `graphs`, task tree templates skip that template's nav doc, and the
      page-index dataset nav drops that template's summary (prod accepts this cost). Fork caller change:
      `rag/flow/compiler/compiler.py` `_compile_tree_templates` now writes the tree rows in their own `try`, so a
      failed tree-row write (refusal, adapter or embed error) no longer skips the graph JSON (navigation merges the
      blob and the rows, `navigation.py:166-187`). Records: ragflow_p1
      `docs/develop/audits/aftermath_cleanup_20261204/plan_struct_graph_writes.md` (+ `_sol_r1`),
      `diff_struct_graph_writes_sol_r1.md`, audit entry "Aftermath P1: the graph JSON and tree-row writers of
      structure.py fail loudly (invariant 305)".
    - `_common.py:321` `doc_storage_insert`: **left** as it is, because nothing reaches it. Its only caller
      `doc_storage_upsert_one` has no caller (git grep, codegraph: 0). It is upstream code (`3e4c6dfc0`) and was not
      deleted.
    - The remaining rows (`:2107`, `:1575`, `:3233`, `:2192`, `runner.py:555`): open (prod's next units).
    - Follow-on candidates from this unit: RC-440 and RC-441.
  - Lab: **D**. Every structure site is reached only through structure compile or the flow compiler, the same two
    guarded paths as RC-435. The vendored callers are `chunk_post_processor.run_tree_templates` (`:961`, called only
    from `run_document_structure_compile`) and `compiler.py:467/476`, which run only inside a dataflow `Pipeline`
    that no canonical mode starts (RC-435, flow path). `doc_storage_insert` has no non-test caller in the vendor
    tree: its only caller is `doc_storage_upsert_one` (`_common.py:361`), which has none.
  - Go twin: no defect. The Go merge returns its dedup, re-embed and relation-rewrite errors
    (`structure/structure.go:238-249`), and the durable writer returns `InsertChunks` errors
    (`knowledge_compile/writer.go:633-645`); see RC-435's Go twin.
  - Lab twin check of the invariant 305 split (2026-12-04): `structure.py` and `compiler.py` are vendored, but both
    writers are reached only through the two guarded paths above, so the class stays **D**. The fix arrives with
    the next re-vendor of those files. Go has no twin of either writer. The compact graph blob is gone from the Go
    storage model (`knowledge_compiler/structure/structure.go:282-285`, `tree/graph.go:198-199`). Tree and
    structure graphs are emitted as entity/relation products in the pipeline's chunk output
    (`knowledge_compiler/component.go:236-247`). That output is written through `InsertChunks`, whose error is
    returned (`internal/ingestion/task/pipeline_executor.go:130-145`). `WriteMerged` returns its batch insert
    errors (`knowledge_compile/writer.go:296-306`). The `component.go:605` and `tree/graph.go:223` sites prod
    named are row-shaping and embed code: they write nothing and return their errors.
- **RC-440 (upstream Python, pre-existing, Low, candidate: a knowledge compile with a missing graph JSON or
  missing/partial tree rows still succeeds; found 2026-12-04 by the prod session's invariant 305 unit, relayed; code
  read in prod):**
  - Where: the best-effort caller handlers of `_struct_upsert_graph_json` and `_struct_upsert_tree_graph_rows` in
    prod `rag/advanced_rag/knowlege_compile/structure.py` and `rag/flow/compiler/compiler.py`. Since `49bc3f72b`
    (RC-438), these handlers log the writer's raise and continue.
  - Effect: the task or canvas reports success while a template's navigation graph is missing or partial. The
    caller handlers make this non-fatal on purpose.
  - Production status: open, candidate.
  - Lab: **D**. The callers sit on the same two guarded paths as RC-435 and RC-438 (structure compile refused for
    template groups; the flow compiler runs only inside a dataflow `Pipeline` that no canonical mode starts). Go
    twin: none. Go writes no separate graph or tree-row store, and a failed compiled-row insert fails the write
    (see RC-438's lab twin check).
- **RC-441 (upstream Python, pre-existing, Low, candidate: `_struct_upsert_tree_graph_rows` deletes the old tree
  rows before inserting the new ones, with no rollback; found 2026-12-04 by the prod session's invariant 305 unit,
  relayed; code read in prod):**
  - Where: prod `rag/advanced_rag/knowlege_compile/structure.py` `_struct_upsert_tree_graph_rows` (`:2712` before
    `49bc3f72b`).
  - Effect: a failed insert after the delete leaves the template with no tree rows until the next compile.
  - Production status: open, candidate.
  - Lab: **D** (same guarded paths as RC-438). Go twin: none. The Go structure-merge writer inserts first and
    deletes the superseded rows only after every insert succeeded (`knowledge_compile/writer.go:633-645`).
- **RC-442 (upstream Python, pre-existing, severity open, candidate: a cancel is lost when the Redis cancel flag
  expires before the task's next cancel point; found 2026-12-04 by the prod session's cancel scan (`28f97eef8`,
  follow-up `600a3c4d4`), relayed; code read in prod):**
  - Where: every cancel writer sets `REDIS_CONN.set(f"{task_id}-cancel", "x")` with the default `exp=3600`
    (`rag/utils/redis_conn.py:210`). `has_canceled` (`api/db/services/task_service.py:993`) reads only that key.
    The flag writers are `task_api.py:59`, `task_service.py:970/:988`, `document_service.py:1613/:1651/:1666` and
    `dataset_api_service.py:1743/:1802/:1877`.
  - Effect: on the wiki MAP phase (`dataset_wiki_generator.py:1082`, next cancel point `:1154/:1173/:1211`) and on
    skill Phase 1 (next cancel point the `:599` gate), a phase longer than one hour loses the cancel. With
    `respect_stopped`, `_progress_update_condition` (`task_service.py:191-197`) refuses every write over a -1 row,
    so a row that a cancel writer set to -1 stays -1. But REDUCE/REFINE or clustering keep spending LLM calls and
    writing. The flag-only writers (`dataset_api_service.py:1743/:1802/:1877`) were not checked for the row write.
    Prod has 0 wiki or skill task rows. graphrag tasks run up to 270,856 s, so the class may be wider.
  - Production status: open, candidate. Prod plans its own unit at the root: the flag lifetime, or `has_canceled`
    also reading the stopped row.
    - **Plan r3 committed 2026-12-04** (prod `aad0a28cf`, no code yet; relayed): prod
      `docs/develop/audits/aftermath_cleanup_20261204/plan_rc442_lost_cancel.md`, invariant 307.
      - Each executor gets a `CancelFlagKeeper` daemon thread. Every 30 s it re-arms `EXPIRE {id}-cancel 3600` for
        each task id that `handle_task` holds (`with holding(task_id)` around the whole try/finally).
      - The thread has its own valkey client with socket timeouts and never touches `REDIS_CONN`. It stops on its
        own event, set after main's drain gather.
      - No reader or writer changes.
      - Two review rounds (sol and Neon, blind, same turn), every finding verified and applied. Next:
        implementation.
      - The queued, redelivery and outage cases stay open as RC-446 to RC-448 (R4).
    - **Fix committed 2026-12-04** (prod `4a3dfbe46`, invariant 307; handover `2330db80c`; relayed): the plan r3
      keeper, as `rag/svr/cancel_flag_keeper.py`. `EXPIRE` never creates a flag. `rag/utils/redis_conn.py` gains
      `RedisDB.connection_params()`, a pure extraction from `__open__` that the keeper's own client reads; the
      shared `REDIS_CONN` client is not used by the keeper. Prod reports 36 pin cases (stable over 5 runs), 27/27
      code mutants and 14/14 gate-AST mutants killed, and two diff-review rounds (sol and Neon).
      - **Live since 2026-12-04 23:59 UTC:** prod restarted the executors with the operator's OK, together with
        RC-443. Before the restart, a lazy `from rag.svr.task_executor import …` would have loaded the new file
        against the old in-memory `task_service`. No task ran in that window.
      - Side observation (prod, relayed): a pytest run of `test_cancel_flag_keeper*.py` in `ragflow_test` (PID 20287)
        had hung for about 3 h, and the restart ended it. A hang in those pins under some ordering is possible. Not
        reproduced, and not registered: the pins are not vendored in the lab.
      - Lab: the vendored `redis_conn.py` takes the extraction at the next re-vendor; no lab behaviour change
        (class D unchanged).
  - Lab: **D**, two halves.
    - The generators are vendored (`vision_sidecar/vendor/rag/svr/task_executor_refactor/dataset_wiki_generator.py`,
      `dataset_skill_generator.py`, `rag/advanced_rag/knowlege_compile/wiki_incremental.py`), but no canonical mode
      reaches them. They are dispatched by `TaskHandler.handle` (`task_handler.py:304-340`). The bootstrap loads
      `task_handler` only for the TOC step (`canonical_bootstrap.py:737`) and replaces `executor.has_canceled` with
      a constant False (`:728`). `document_service.py:845` imports only the generator's compile_kwd constants.
    - Go twin: no defect. Go's stop also sets the flag with a one-hour TTL
      (`internal/service/ingestion_task_service.go:424`), but `defaultCancelCheck` falls back to the task's
      STOPPING status when the flag is absent (`internal/ingestion/service/ingestion_service.go:1161-1175`), so an
      expired flag does not lose the cancel.
  - The same scan judged four cancel sites. `dataset_skill_generator` `:582/:647`, `dataset_wiki_generator` `:1123`
    and `wiki_incremental` `:3019` are INTENTIONAL: no cancel reaches them. `chunk_post_processor` `:1276` is LOW
    (log label only): `progress_cb(-1)` at `:1299` re-raises the cancel through `set_progress`. The failure swallows
    at skill `:647`, wiki MAP `:1123` and `wiki_incremental` `:3019` were not judged.
  - Prod gate (relayed 2026-12-06): the awk anchors of `verify_vision_rebase.sh` block 209 were broken on prod main
    from this fix (`4a3dfbe46`) on. Pre-existing. Fixed by `0508fbf76` on the C3-F5 branch, which reached prod main with
    the merge `9f3e98352`.
- **RC-443 (upstream Python, pre-existing, severity open, candidate: the skill generator swallows RAPTOR's
  max_errors abort and reports success; found 2026-12-04 by the prod session's cancel scan, follow-up `600a3c4d4`,
  relayed; code read in prod):**
  - Where: prod `rag/svr/task_executor_refactor/dataset_skill_generator.py:582` catches the `RuntimeError` that
    RAPTOR raises at `max_errors`. This is the same shape as `structure.py:3208`.
  - Effect: a run in which every summary fails ends at `progress(1.0, "no doc summaries produced")` (`:595`) as a
    success.
  - Production status: open, candidate. It is its own unit in prod's plan.
  - **Fixed in prod 2026-12-04** (`4f3484646`, invariant 308, with RC-141; live after the 23:59 UTC executor restart;
    relayed). Records: prod audit "RC-443 / RC-141 / invariant 308" and
    `audits/aftermath_cleanup_20261204/diff_rc443_{sol,neon}_r1.md`, `diff_rc443_r2_reviews.md`.
    - `RaptorAbortError(RuntimeError)` and an `error_count`. Both summary handlers re-raise the abort and
      `TaskCanceledException`. Phases 1 and 2 run on `gather_settled`.
    - Zero leaves after failures raises, so the task ends at -1. The post-Phase-1 cancel gate now comes before that
      verdict, so a cancel is not counted as a failure.
    - A layer with a missing bucket summary keeps the current layer. The final message adds "; N summary failure(s)".
    - `TaskHandler._load_chunks_for_doc(raise_errors=False)`; the skill path opts in. RC-457 stays open for the wiki
      and structure-compile callers, and RC-458 for the store layer.
    - Re-vendor needs:
      - drop the RC-141 `CLOSURE_RESIDUE` line in `vision_sidecar/test_vendor.py`;
      - any lab loader injected for `dataset_skill_generator.py` must accept `raise_errors`;
      - the vendor digests of `dataset_skill_generator.py`, `raptor.py` and `task_handler.py` move.
    - Neon's two pre-existing notes from the diff review are registered as RC-460 and RC-461.
  - Lab: **D**. No canonical mode reaches the skill generator (see RC-442's lab half). Go twin: none. Go has no
    skill generator, and Go's RAPTOR returns its abort as an error
    (`internal/ingestion/component/knowledge_compiler/tree/raptor.go:307-308`).
- **RC-444 (prod tooling, pre-existing, Low, candidate: `verify_vision_rebase.sh` syntax-checks only the first of
  six scripts; found 2026-12-04 by the prod session during RC-439, relayed; code read and probed in prod):**
  - Where: ragflow_p1 `scripts/verify_vision_rebase.sh:137-143` runs ONE `bash -n file1 file2 …` over six scripts.
    Bash parses only the first (`rebase_functional_check.sh`) and takes the rest as positional arguments. So
    `rebase_preview.sh`, `rebase_verify_conflicted.sh`, `rebase_rr_snapshot.sh`, `verify_vision_rebase.sh` and
    `lib/rebase_hotspots.sh` are never syntax-checked.
  - Probe (prod): `bash -n good bad` gives rc 0; `bash -n bad good` gives rc 2.
  - Fix shape: one `bash -n` per file.
  - Production status: open, candidate. Prod fixes it.
  - **Fixed in prod 2026-12-04** (`451bec620`, invariant 309; wording corrected in `dfd365bf9`; relayed).
    - The parse step runs `bash -n "$parse_file"` once per file over the same six scripts. A failure prints
      `FAIL: rebase tooling does not parse: <file> (invariant 309, RC-444)`.
    - Pins: `test/unit_test/scripts/test_rebase_tooling.py` `*_inv309`. HEAD fails 13 of 14; mutants X1-X10 are
      killed. The scripts suite: 210 passed. Gate block 309 runs both pins.
    - Recorded limits (sol, not fixed): an `if` that wraps the step outside both cut anchors would skip it with the
      pins green; the structural pin strips full-line comments.
    - `dfd365bf9`: inside the gate, the repo copy of the targeted gate is parsed, and it runs only on unguarded
      paths, where no pytest starts. Its pytest path runs only as a fixture copy inside the invariant 306 pins.
  - Lab: **D** (no lab reach). The script is not vendored (see RC-439's lab entry: only four named operator scripts,
    no shell script under `vision_sidecar/vendor/scripts/`). Twin check: no tracked lab file runs `bash -n` or
    `sh -n` (`git grep`, 2026-12-04).
- **RC-445 (prod tooling, pre-existing, Low, candidate: the documented `PYTEST` override of
  `rebase_verify_conflicted.sh` is word-split, so a hollow command still passes; found 2026-12-04 by the prod
  session as a recorded limit of invariant 306, relayed):**
  - Where: ragflow_p1 `scripts/rebase_verify_conflicted.sh:74`.
  - Effect: `PYTEST='python -m pytest --collect-only'`, `PYTEST=true` or `PYTHON_BIN=true` still prints TARGETED
    GATE: PASS. This is the same class as RC-434 and RC-439, but through the documented interface. It was kept out
    of invariant 306 on purpose.
  - Evidence: code read only (`$PYTEST` unquoted at `:74`). Not run through a fixture (prod note, relayed
    2026-12-04).
  - Production status: open, candidate (recorded, unguarded). Prod fixes it.
  - **Fixed in prod 2026-12-04** (`b2c5cd224`, invariant 310; record corrections in `4dd389ac8`; relayed).
    - Any caller-set `PYTEST`, empty included, now ends the run right after the invariant 306 unset: it prints
      "ENV: PYTEST is set ..." and exits 2.
    - pytest runs as the array `PYTEST_CMD=("$PYTHON_BIN" -m pytest)`
      (`scripts/rebase_verify_conflicted.sh:32-33`, read at `4dd389ac8`), with the `python3` fallback unchanged
      (RC-459).
    - Pins: `test_rebase_tooling.py` `*_inv310` (F1-F5, R1-R5, FB1-FB3, one structural pin). Mutants X1-X16 (18
      variants) are killed. `test/unit_test/scripts`: 224 passed. Gate block 310 alone: exit 0.
    - A real-path run in `ragflow_test`: `PYTEST=` gave rc 2; the default run on `llm_service.py` gave 23 passed and
      PASS.
    - Records: prod `audits/aftermath_cleanup_20261204/{plan_rc445_*,diff_rc445_r1_reviews.md}` and the audit entry
      "RC-445 / invariant 310".
- **RC-459 (prod tooling, pre-existing, Low, candidate: an explicit `PYTHON_BIN` that cannot run is silently replaced
  by `python3` from PATH; found 2026-12-04 by the prod session's RC-445 reviews, relayed; code read in prod):**
  - Where: ragflow_p1 `scripts/rebase_verify_conflicted.sh:32-42` (read at `4dd389ac8`). If `$PYTHON_BIN` is neither
    executable nor on PATH, and `python3` imports pytest, the script runs `python3 -m pytest` with no message. It
    does this whether `PYTHON_BIN` was set by the caller or is the default venv path. RC-445's pin FB1 pins it as
    preserved behaviour.
  - Effect: an operator who asks for one interpreter silently gets another, so the pins run against a different
    environment.
  - Fix direction (prod): fall back only when `PYTHON_BIN` was unset; an explicit value that cannot run exits 2. Both
    RC-445 reviewers put it in its own unit. Prod plans it.
  - Production status: open, candidate.
  - **Fixed in prod 2026-12-05** (`78e44c1e5`, invariant 311; relayed).
    - A non-empty caller `PYTHON_BIN` that cannot run now exits 2 before routing ("ENV: cannot exec
      PYTHON_BIN=... (set by the caller; no python3 fallback, invariant 311)"). Only an unset or empty value keeps
      the `python3` fallback for the default venv path. `_can_exec` now uses `command -v --`, so an option-shaped
      value such as `-v` no longer passes (`scripts/rebase_verify_conflicted.sh:32-51`, read at `78e44c1e5`).
    - Pins: inv311 U1-U8, FB1-FB3 rebuilt on the unset default, R6 (an empty value runs an executable venv). 34
      mutants killed; `test/unit_test/scripts` 233 passed; gate blocks 310 and 311 alone 15 and 11 passed (prod's
      figures, relayed).
    - sol and Neon reviewed the plan and the diff. Records: prod
      `audits/aftermath_cleanup_20261204/{plan_rc459_*,diff_rc459_r1_reviews.md}`.
    - No re-vendor: the lab vendors neither rebase script.
  - Lab: **D** (no lab reach, as for RC-445). The script is not vendored: `vision_sidecar/vendor/scripts/` holds only
    Python scripts.
  - Lab: **D** (no lab reach, the same as RC-439). Twin check: no tracked lab shell script takes a `PYTEST` or
    `PYTHON_BIN` override, and `vision_sidecar/harness/forktest.sh` has none (`git grep`, 2026-12-04).
- **Common lab half of RC-446 to RC-451 (Python side; lab reach checked 2026-12-04).** The fork's task executor,
  `agent_api`, `canvas_service` and the memory task handler run in no canonical mode.
  - The bootstrap replaces `executor.has_canceled` with a constant False (`vision_sidecar/canonical_bootstrap.py:619`,
    `:728`), and `canonical_answer` refuses `api/apps` (RC-442's lab half).
  - Go owns the stop routes, the task dispatch, the memory tasks and the canvas runs.
  - So each Python half is **D**. The Go twin check is in each entry.
- **RC-446 (upstream Python, pre-existing, severity open, candidate: a task cancelled while queued runs anyway when it
  is received more than an hour later, after its cancel flag expired; found 2026-12-04 by the prod session's RC-442
  plan (r3 `aad0a28cf`), relayed; code read in prod):**
  - Where: the flag-only cancel writers (TTL 3600 s, see RC-442).
    - Exposed: KB-level tasks stopped through `_cancel_task`, per-document `artifact_enrichment` and raptor, memory
      tasks and canvas-debug dataflow.
    - Protected at receipt: ingestion tasks (`doc.run`), any row already at -1, and GraphRAG wipes (fence).
  - Prod's correction: `_cancel_task` does not set the row to -1, despite its docstring. It writes only the flag, plus
    `doc.run = CANCEL` for a running document. The fix commit corrects prod `enumeration_p1_rest.md:188-190`.
  - Production status: open, candidate. Fix direction: R4, a durable stop intent, as its own unit. Prod's RC-442 plan
    (a keeper thread that re-arms the flag of every task it holds) does not cover queued tasks.
  - Lab: **D** (common lab half above). Go twin: no defect.
    - A queued Go task is stopped by a durable status move CREATED/SCHEDULED → STOPPED
      (`internal/service/ingestion_task_service.go:401-414`), not by a flag.
    - An `artifact_enrichment` row runs under the document's run lease (`internal/common/task.go:36-41`).
- **RC-447 (upstream Python, pre-existing, severity open, candidate: a task redelivered after its worker died runs
  when its cancel flag expired meanwhile; found 2026-12-04 by the prod session's RC-442 plan, relayed; code read in
  prod):**
  - Where: the same flag-only cancel check (`has_canceled`, see RC-442).
  - Production status: open, candidate. Fix direction: R4.
  - Lab: **D** (common lab half). Go twin: no defect. `defaultCancelCheck` falls back to the task's STOPPING status
    when the flag is absent (`internal/ingestion/service/ingestion_service.go:1162-1175`).
- **RC-448 (upstream Python, pre-existing, severity open, candidate: a Redis outage longer than the flag TTL, or a
  restart without persistence, loses every cancel flag; found 2026-12-04 by the prod session's RC-442 plan, relayed;
  code read in prod):**
  - Production status: open, candidate. Fix direction: R4.
  - Lab: **D** (common lab half). Go twin check:
    - Ingestion: no defect, through the same status fallback as RC-447.
    - Canvas: a local cancel takes effect in-process (`internal/service/agent.go:3349-3366`). Only the cross-instance
      marker depends on Redis.
    - That remaining case is the RC-450 (b) twin.
- **RC-449 (upstream Python, pre-existing, severity open, candidate: a memory task ignores a cancel while it runs;
  found 2026-12-04 by the prod session's RC-442 plan, relayed; code read in prod):**
  - Where: `handle_save_to_memory_task` checks only `progress == -1` at its start
    (prod `memory_message_service.py:468`). The memory branch runs before the handler's cancel check
    (`task_handler.py:258-266`).
  - Production status: open, candidate.
  - Lab: **D** (common lab half). Go twin: no defect of this shape.
    - Go memory tasks are durable `memory_task` rows, claimed under a renewed DB lease
      (`internal/service/memory_extractor.go:131-180`).
    - No Go route stops a memory task (`grep` of `internal/service` and `internal/handler`, 2026-12-04).
- **RC-450 (upstream Python, pre-existing, severity open, candidate: two canvas cancel-flag defects; found 2026-12-04
  by the prod session's RC-442 plan, relayed; code read in prod):**
  - (a) A continuing session can stop at once on a stale flag. `canvas_service.py:374` does not reset the flag, and
    an exception turn within the hour leaves one (`agent_api.py:364`, `:400` `cancel_task`).
  - (b) An API canvas run longer than an hour loses its flag.
  - Production status: open, candidate.
  - Lab: **D** (common lab half). Go twin check:
    - (a) No defect. A new run clears a marker that has no active lease, atomically with its registration
      (`internal/agent/canvas/run_tracker.go:233-253`). Without the tracker, it clears the marker before it starts
      the watcher (`internal/service/agent.go:1837-1843`).
    - (b) The same shape with a longer bound. The marker TTL is 24 h (`internal/agent/canvas/cancel.go`
      `RequestCancelTTL`). Only a cancel sent to another instance depends on it, because a local cancel is
      in-process.
    - Residual: **C**, Low. Trigger: a multi-instance api deployment (P-DEPLOY) with canvas runs over 24 h.
- **RC-451 (upstream Python, pre-existing, severity open, candidate: cancel writers ignore `RedisDB.set` returning
  False, so a failed flag write is reported as a successful stop; found 2026-12-04 by the prod session's RC-442 plan,
  relayed; code read in prod):**
  - Where: prod `task_api.py:59`, `cancel_all_task_of`, `cancel_non_ingestion_tasks_of`, `document_service.py:1613`,
    `Canvas.cancel_task`.
  - Production status: open, candidate.
  - Lab: **D** (common lab half). Go twin check:
    - Ingestion: no defect. Go also drops the flag write's result (`internal/service/ingestion_task_service.go:423-425`),
      but the durable STOPPING move comes first, and the cancel check falls back to it (RC-447).
    - Canvas: no defect. A failed publish is logged, and the local cancel is already effective
      (`internal/service/agent.go:3349-3366`).
- **RC-452 (upstream Python, pre-existing, severity open, candidate: synchronous work blocks the executor's event
  loop; found 2026-12-04 by the prod session's RC-442 plan, relayed; code read in prod):**
  - Where: the skill generator's RAPTOR clustering (prod `dataset_skill_generator.py:620`), and the visual graph's
    `_load_vision_points` and kNN (prod `visual_graph.py:2007-2065`). Both run inside async handlers.
  - Effect in prod: every coroutine of the executor stalls, including cancel checks and the heartbeat.
  - Lab cross-check (vendored `vision_sidecar/vendor/rag/visual_graph.py`): the build lease is 300 s (`:1678`), and
    its renewer is an asyncio task that wakes every 100 s on the same loop (`:1796-1808`). The scroll (`:1950`) and
    the kNN batches (`:2045`) are synchronous. A load plus kNN longer than 300 s therefore lets the lease expire in
    prod, and the build refuses at its next ownership check. This is inferred from code, not measured.
  - Production status: open, candidate.
  - Lab: **D**, two halves.
    - Skill clustering: no canonical mode reaches the skill generator (RC-442's lab half).
    - Visual graph: lab reach is real (`canonical_vg.py:455` → `TaskHandler._run_visual_graph` →
      `run_visual_graph_for_kb`, which calls `_load_vision_points` at `visual_graph.py:2001`). But the lab has no
      effect:
      - the stand-in lease's `extend()` and `owned()` only report Go's own lease, which Go renews
        (`internal/ingestion/forkrun/visualgraph.go:198-199`, `:420-428`);
      - `has_canceled` is the bootstrap's constant;
      - one build runs per sidecar process, so no other coroutine shares the loop.
- **RC-460 (fork Python, pre-existing, Low, provisional candidate: a clustering exception in the skill generator ends the
  tree build uncounted (E8); a note in prod's RC-443 Neon diff review
  (`audits/aftermath_cleanup_20261204/diff_rc443_neon_r1.md:30`, plan row E8), relayed; prod numbered it on request
  2026-12-05):**
  - Where: prod `rag/svr/task_executor_refactor/dataset_skill_generator.py:637-646` (read at `4f3484646`).
    `raptor.clustering(...)` raising goes to `except Exception: logging.exception(...); break`. It is not added to
    `cluster_failures`, `doc_failures` or `error_count`.
  - Effect, provisional: the run keeps the current layer as the top and ends without the "N summary failure(s)"
    suffix, so a failed clustering looks like a normal stop. Whether the stored skill tree is then wrong or only
    shallower is not checked.
  - Production status: open, candidate. Prod verifies it against source before planning.
  - **Fixed in prod 2026-12-05** (`a493df5bb`, invariant 312; relayed). Not live until the executors restart (no
    restart authorised at relay time).
    - Prod's finding: an exception from `raptor.clustering`, or from the `np.asarray` in the same `try`, was logged
      and broke the loop uncounted. The tree kept the last finished layer, so no document was lost, but the run
      ended "skill: built ..." with no note.
    - Fix: the handler records `clustering_failed_at = level`; the final message gains "; clustering failed at layer
      N" (guarded by `is not None`), placed before invariant 308's "; M summary failure(s)". Without a clustering
      error every message is byte-identical.
    - Pins: D1-D4 in `test_skill_raptor_abort_inv308.py`; mutants Y1-Y9 killed; gate block 312 (prod's figures).
    - Records: prod `audits/aftermath_cleanup_20261204/plan_rc460_rc461_skill_clustering_and_loader_recovery.md`
      (U1), `diff_rc460_r1_reviews.md`.
  - Lab: **D** (settled 2026-12-05). The vendored `dataset_skill_generator.py` carries the loop, but no canonical
    mode reaches the skill generator (RC-442's lab half: only `TaskHandler.handle` dispatches it, and the bootstrap
    loads `task_handler` for the TOC step only). The vendored copy takes the fix at the next re-vendor. Go twin:
    none (Go has no RAPTOR clustering).
- **RC-461 (fork Python, pre-existing, Low, provisional candidate, possibly not a defect: the chunk loader runs the
  recovery query when the last primary page comes back empty at an offset above 0; the same Neon note, line 31):**
  - Where: prod `task_handler.py` `TaskHandler._load_chunks_for_doc`, read at `4f3484646`. In the `while True`
    pagination (`:1268-1295`), an empty `field_map` enters the recovery branch (`:1296-1357`) on every offset, not
    only on offset 0. A document whose chunk count is an exact multiple of the batch size reaches the recovery query
    after its last full page. Neon names 64, the skill path's batch size, which was not read here; the default is
    500 (`:1225`).
  - Effect, provisional: one extra recovery query per such document. Under RC-443's `raise_errors=True`, a store
    error there now fails the document, which matches RC-443's D2b. Recovered rows carry `compile_kwd`, which the
    primary query excludes (`:1282`), so they are not yielded twice. Whether the recovery branch is meant to run at
    offset > 0 is for prod to settle; prod reports back if it is not a defect.
  - Production status: open, candidate.
  - **Settled as a defect and fixed in prod 2026-12-05** (`72fd31141`, invariant 313; relayed). Not live until the
    executors restart.
    - Prod's finding: the upstream `wiki_doc_page_source` recovery (from 649b631ca) ran on any empty primary page.
      At an exact multiple of `batch_size` the empty last page started a scan of every available row of the
      document (⌊rows/1000⌋ + 1 queries). With the skill caller's `raise_errors=True`, a store error on that
      needless query failed a document whose chunks were all loaded.
    - Fix: the `if not field_map:` branch starts with `if offset > 0: return`; the first-page recovery is unchanged.
    - Given up: mixed-document recovery at exact multiples. Prod's evidence it is safe: the stamping writer
      3b4a96d42 and 649b631ca entered the fork in the same merge (bab0de076), and prod Qdrant (read-only, 11
      collections, 896,294 points) has `count(must_not IsEmpty(compile_kwd)) == 0`. Positive control (relayed
      2026-12-05): the same filter on `doc_id` finds 288,845 of 693,047 points, so the zero is real.
    - Pins: R1-R7 in `test_loader_recovery_offset_inv313.py`; N1-N4 and N6-N9 killed; gate block 313 (prod's
      figures). Reviews: plan r1 sol REVISE, r2 both APPROVE WITH CHANGES. Records: prod `plan_rc461_r2_reviews.md`,
      `diff_rc461_r1_reviews.md`.
  - Lab: **D** (settled 2026-12-05). The loader is not reached (RC-457: the wiki and skill generators run in no
    canonical mode, and the structure compile is refused, RC-455). The fix arrives with the next re-vendor, not as
    a port, so prod's request to re-check lab data before porting does not apply now. It applies only if a later
    unit makes the loader reachable.
- **RC-462 (fork Python, pre-existing, Low-Medium, candidate: `clear_wiki` ignores a failed mislabel repair and then
  deletes the `wiki_doc_page_source` bucket, so a source row whose repair failed is deleted with it; found 2026-12-05
  by sol in prod's RC-461 plan review, relayed; vendored copy read in the lab):**
  - Where: prod `api/apps/services/dataset_api_service.py` around `:6005-6025`. Its repair loop calls
    `docStoreConn.update` and does not check the result. On Qdrant `update` returns False on failure
    (`rag/utils/qdrant_conn.py:2005`, prod's line). The delete loop over `_WIKI_COMPILE_KWDS` then runs.
  - Effect: data loss on a failure path. An ordinary source chunk that is still mislabeled after a failed repair is
    deleted with the wiki bucket.
  - Production status: open, **confirmed by prod against source** (2026-12-05, relayed): Qdrant `update` returns
    False on an exception (`rag/utils/qdrant_conn.py:2009-2011`), and `clear_wiki` then deletes the
    `_WIKI_COMPILE_KWDS` buckets (`dataset_api_service.py:6023-6030`). Prod's next unit.
  - **Fixed in prod 2026-12-05** (`564fd9a15`, invariant 314; relayed). Not live: `clear_wiki` runs in the API
    server, and no restart was authorised.
    - The repair loop binds each `docStoreConn.update` result and counts the falsy ones. On any failure it returns
      the existing `(False, "Failed to repair legacy Wiki state before clearing")` before any bucket or page-history
      delete. Every row is still attempted on falsy returns; a raised `update` aborts at once (the existing except).
    - Pins: K1-K9 in `test/unit_test/api/apps/services/test_clear_wiki_repair_inv314.py` (K1, K2, K7, K8 failed at
      HEAD). Mutants Z1-Z7 and Z9-Z12 killed. Gate block 314 is an AST check; G1-G11 rejected (prod's figures).
    - Reviews: plan two rounds (sol and Neon), diff one. Records: prod
      `audits/aftermath_cleanup_20261204/plan_rc462_clear_wiki_repair_return.md` (+ `_r1_reviews.md`), audit entry
      "RC-462 / invariant 314".
    - Lab: the code is upstream (649b631ca) and arrives with the next re-vendor of `dataset_api_service.py`. Prod's
      route question checked: the Go router has no `DELETE /datasets/:dataset_id/artifacts`
      (`internal/router/router.go:386-394` serves only HEAD, GET and PUT), so class D stands.
    - Recorded only (prod, no change proposed): the loader's twin site (`task_handler.py:1336-1350`) also ignores
      `update`'s False. It deletes nothing, but it can leave a mixed document whose marked row later loads omit
      (invariant 313's R5). Lab: not reached (RC-457).
  - Lab: **D** (2026-12-05). The vendored copy has the same loop (`vision_sidecar/vendor/api/apps/services/
    dataset_api_service.py:5788` `clear_wiki`, `docStoreConn.update` at about `:5843`). Its only caller is the
    vendored `restful_apis/dataset_api.py:917` route. No non-test sidecar module imports `dataset_api_service` or
    `restful_apis`, and the Go router has no wiki clear route. Go twin: none. Go only reads `wiki_doc_page_source`
    (`internal/forkquery/labdata/`).
- **RC-463 (fork Python, pre-existing, Low, candidate: `raptor.clustering` (UMAP + GMM/AHC, CPU-bound) runs
  synchronously inside the async `run_corpus2skill` and blocks the executor event loop; found 2026-12-05 by the prod
  session during RC-460, relayed):**
  - Where: prod `rag/svr/task_executor_refactor/dataset_skill_generator.py:639`.
  - Effect: a liveness cost while it runs, not a wrong result. Other tasks and heartbeats on the same loop wait.
  - Production status: open, candidate; prod has not planned it.
  - Lab: **D** (2026-12-05). No canonical mode reaches the skill generator (RC-442's lab half). Go twin: none.
- **Common facts for RC-464 to RC-469** (all pre-existing, found 2026-12-05 by the prod session during RC-462,
  relayed; prod line numbers; none fixed). Prod reach of RC-464 to RC-468 is latent: prod Qdrant holds 0
  `compile_kwd` payloads (2026-12-05). Lab reach for RC-464 to RC-468: `clear_wiki` is not reached. The vendored
  copy's only caller is the vendored `restful_apis/dataset_api.py:917` route; no non-test sidecar module imports
  `dataset_api_service`, and the Go router has no DELETE artifacts route (RC-462). The fixes arrive with the
  re-vendor.
- **RC-464 (upstream Python, pre-existing, Medium (latent in prod), candidate: `clear_wiki`'s scan reads a store
  error as "nothing to repair", then deletes the `wiki_doc_page_source` bucket):**
  - Where: `QdrantConnection.index_exist` (`rag/utils/qdrant_conn.py:1408-1413`) turns any exception into False,
    and `search` then returns `_empty_response` (`:1614`, `:1626-1627`). `clear_wiki` repairs nothing and deletes
    the bucket, so damaged source chunks are lost. Same root as RC-458.
  - Fix direction (prod): a strict scan at the store layer; `index_exist` has many callers.
  - Lab: **D** (common facts). The `index_exist` half stays RC-458 (C).
  - Prod's planned direction (2026-12-05, not committed): only the probe inside `QdrantConnection.search` becomes
    strict; `index_exist` keeps its contract. Lab answer to prod's re-vendor question (2026-12-05, code read; no
    refusal in the live api/ingestor logs since the 2026-12-04 20:10 recreate):
    - Query gateway (answer/query modes): a refusal is HTTP 403 + `X-Lab-Refusal`, which the worker transport raises
      as `GatewayRefused`, a `BaseException` (`vision_sidecar/canonical_query.py:67`, `:470-473`). `index_exist`'s
      `except Exception` never turns it into False today, and Go fails the response from the refusal ledger
      (`internal/forkquery/registry.go:10-12`). No refusal is expected in normal operation, so the strict probe
      changes nothing for refusals there. Only a backend failure (HTTP 502, `gateway.go:107-111`) changes, from an
      empty result to a raise.
    - Index gateway (enrich, abstain): Go tolerates refusals the fork swallows (`forkrun/sidecar.go:346-355`), and a
      foreign collection is refused (`forkindex/gateway.go:912-913`). The vendored enrichment's `search` calls name
      only the attempt's text collection and the dataset's own vision collection (`artifact_enrichment.py:172`,
      `:1546-1551`, `:1574`, `:1945-1951`). The gateway admits both (`gateway.go:897-903`, `enrichment.go:170`),
      and the vision sites check `index_exist` first. The visual-graph modules call no `docStoreConn.search`. Not
      enumerated: `search` callers on index mode's vendored insert path.
  - Update 2026-12-05 (relayed): prod's enumeration of `search` callers (prod
    `audits/aftermath_cleanup_20261204/enumeration_rc464_search_callers.md`, `515b432f6`, corrected `db85e270c`;
    unreviewed subagent output, 2 rows spot-checked) classifies 155 sites: 32 destructive when a scan comes back empty, 38 that would error instead of
    degrading, and 76 where a handler gives the same result either way. The strict probe is now only option (a) of RC-458's contract decision, not a settled
    fix: `Dealer.search` has no guard, so prod chat would error for the whole of an outage. That needs the
    operator. Four further leads are unverified; prod will send them as RC entries once verified.
  - **Decision 2026-12-05 (operator, relayed by prod): option (a).** In `QdrantConnection.search` only the probe at
    `:1614` becomes strict, so a `collection_exists` exception propagates; `index_exist` itself is unchanged. A
    missing collection still answers False (prod fact), so new tenants are unaffected. Plan: prod
    `audits/aftermath_cleanup_20261204/plan_rc464_strict_probe.md` (invariant 315). Not committed or live yet.
    Correction (prod, same day): RC-472's reorder is **not** in this commit (sol r1 rejected it); RC-472 is its own
    unit. Prod order: RC-464 Unit 1, RC-417, RC-472, then one restart request (no restart until RC-472 lands or the
    operator accepts the widening). Lab: unchanged, D; the lab takes the fix at the re-vendor (see RC-458).
  - **Fixed in prod source 2026-12-05** (`8bcbe8a28`, invariant 315; docs `381088b73`; relayed). It is **not live**
    as of 18:10Z, but the source is bind-mounted, so any prod process start makes it live while RC-472 is open (the
    U6 resume and a manual visual_graph start included).
    - `QdrantConnection._collection_exists_strict` (retried, raises) is used only by `search`. `index_exist` wraps it
      and still swallows (RC-458's `index_exist` half stays open). A missing collection is still False.
    - Pins: `test_qdrant_strict_probe_inv315.py` P1-P8 and `test_clear_wiki_strict_probe_inv315.py` E1. Mutant M1
      fails exactly P1, P2, P5 and E1 (prod's figures).
    - Lab re-vendor: in R2 of `audits/revendor_enum_20261205/ENUMERATION.md` (`qdrant_conn.py` has RC-267/357
      history). The lab modes' `search` callers were traced there (section 7): no new destructive path.
- **RC-465 (upstream Python, pre-existing, Low, INFERRED race: `clear_wiki`'s offset-paged scan can skip a still-marked
  row, which is then deleted):**
  - Where: the scan pages by offset. A concurrent loader recovery (`task_handler.py:1335-1341`) that strips a marker
    on an earlier page shifts the offsets, so a still-marked row is never scanned.
  - Lab: **D** (common facts; the loader is not reached either, RC-457).
- **RC-466 (upstream Python, pre-existing, High for a SereneDB deployment, not reached in prod: `clear_wiki` on
  SereneDB deletes the whole dataset):**
  - Where: `compile_kwd` is not a column (`rag/utils/serenedb_conn.py:87-125`), and `_get_filters` skips non-column
    keys (`:310-337`). `delete({"compile_kwd": kwd})` becomes a delete by `kb_id` alone (`:633-650`), and the repair
    `update` is a no-op that returns True (`:607-623`).
  - Lab: **D** (common facts). Go twin: no defect. Go's SereneDB engine refuses unrecognized filter keys on update
    and delete (`internal/engine/serenedb/chunk.go:316-317`, `:391-392`).
- **RC-467 (upstream Python, pre-existing, Low, connector limitation: GaussDB cannot remove `compile_kwd`):**
  - Where: `update` raises "unsupported remove target" (`rag/utils/gaussdb_conn.py:1010-1018`) and returns False.
    With RC-462's fix the clear refuses while damaged rows exist, which is safe.
  - Lab: **D** (common facts).
- **RC-468 (upstream Python, pre-existing, Low: `clear_wiki`'s delete loop calls `settings.docStoreConn.delete`
  synchronously in the async route, blocking the API event loop):**
  - Where: `dataset_api_service.py:6040ff` (no `thread_pool_exec`). Same class as RC-463.
  - Lab: **D** (common facts).
- **RC-469 (prod tests, pre-existing, Low: `test_update_document_name_only.py` fails even alone (2 failed)):**
  - Where: `test/unit_test/api/apps/services/test_update_document_name_only.py:86` replaces `api.utils` with a stub
    module, so "No module named 'api.utils.json_encode'". Observed by prod in `ragflow_test`.
  - Lab: **D**. The file is vendored (`manifest.json:4816`) but no lab gate runs the copied unit tests
    (`vision_sidecar/README.md`, "The copied tests have not all been run").
  - **Fixed in prod 2026-12-05** (`404f33dd4`, test only, no invariant; relayed). The harness was stale, not the
    service: two later imports of `document_api_service.py` were never stubbed, `api.db.db_models` (`DB`,
    `Document`; from 1904b91e6) and `knowledgebase_service` (from 6a21c9db9; its package init loads `db_models`).
    The fix stubs both, plus `merge_parser_config`. 2 failed → 2 passed; services + restful_apis 735 passed; mutants
    M1/M2 killed (prod's figures). The vendored copy takes it at the re-vendor.
- **Common facts for RC-470 to RC-472** (all pre-existing, found 2026-12-05 by the prod session from its RC-464
  enumeration (unit 0b, prod `audits/aftermath_cleanup_20261204/enumeration_rc464_search_callers.md`), verified by
  prod against source at ragflow_p1 `3628bf181`, relayed; prod line numbers). Production status for all three: open,
  confirmed in source, not fixed. A strict search probe (RC-458 option (a)) closes none of them. Prod's fourth lead,
  `doc_metadata_service.py:812` `_drop_empty_metadata_table`, is dead code (no caller), so it is not registered.
- **RC-470 (upstream Python, pre-existing, severity open (data loss on a swallowed error), candidate: a GraphRAG
  `get_graph` error replaces the dataset's global graph with one document's graph):**
  - Where: `rag/graphrag/utils.py:590-607` `get_graph` wraps each row's body (the JSON parse of the "graph" row, or
    `rebuild_graph` when `removed_kwd != "N"`) in `except Exception: continue` and returns None.
    `rag/graphrag/general/index.py:1946-1956` `merge_subgraph` reads None as "no graph yet" (`new_graph = subgraph`).
    `set_graph` (`utils.py:761`) then deletes every `knowledge_graph_kwd` graph/subgraph row of the dataset and
    writes only this document's graph and subgraph.
  - Effect: one transient error (a `rebuild_graph` search page, a corrupt row) drops the dataset's global graph and
    every other document's subgraph checkpoint.
  - Lab: **D** (2026-12-05). The GraphRAG build is a task type dispatched by `TaskHandler.handle`, which no canonical
    mode reaches (RC-442's lab half). Index mode imports `rag.graphrag.utils` only to replace its LLM cache
    functions (`vision_sidecar/canonical_index.py:845-854`, `:893-894`). Go twin: no defect. Go's knowledge-graph
    products are built per document from the document's own tree, and the dataset-wide graph blob is gone
    (`internal/ingestion/component/knowledge_compiler/tree/graph.go:194-210`), so there is no read-then-replace.
- **RC-471 (upstream Python, pre-existing, severity open, candidate: the wiki REDUCE persists an empty or partial MAP
  load as a cache hit):**
  - Where: `rag/advanced_rag/knowlege_compile/wiki.py:1492-1508` `_wiki_load_all_map_extracts` catches a failed
    page with `except Exception: break` and returns what it merged so far (empty if page 1 failed, partial
    otherwise). `:1822-1833` computes `current_input_hash` before the load; `:1848-1852` persists the result under
    that real hash. Later runs hit "cache hit (input unchanged)" (`:1828-1830`).
  - Effect: the empty or partial REDUCE stays until the MAP input changes or `force_rerun`.
  - Lab: **D** (2026-12-05). No canonical mode reaches the wiki generator (RC-442's lab half). Go twin: no defect
    found. Go's wiki compiler reduces the MAP extracts of the same run in memory
    (`internal/ingestion/component/knowledge_compiler/wiki/wiki.go:386`). Go's `input_hash_kwd` is only stamped on
    written rows (`internal/ingestion/knowledge_compile/writer.go:249-286`), not a skip cache.
- **RC-472 (upstream Python, pre-existing, severity open, candidate: `_queue_tasks` on a rerun deletes the task rows
  before a fallible chunk read, so a read failure strands the old chunks with no task row recording their ids):**
  - Where: `api/db/services/task_service.py:826` `TaskService.filter_delete` removes the document's task rows.
    Then `:833` `_orphaned_mother_ids` → `settings.retriever.chunk_list` (`retrieve_all` paging) runs before the
    doc-store delete of the previous chunk ids at `:834`. If `chunk_list` raises, `queue_tasks` (`:676-687`) marks
    the document FAIL "Could not start parsing" without purging its chunks, and a later run finds no `prev_tasks`.
  - Effect: old chunks stay in the index. Unverified consequence (prod): a duplicate chunk set after a non-wiping
    rerun (needs one pin). Today a failed probe makes `chunk_list` return empty, so only orphan mother chunks leak.
    Under RC-458 option (a) the probe failure raises instead, so (a) has this as a cost. The operator chose (a)
    on 2026-12-05. Prod's sol r1 rejected folding the reorder into the RC-464 commit: keeping the task rows after a
    failed read breaks `queue_tasks`' F-L-8 contract (`task_service.py:667-675`, a FAIL document without rows gets
    no settle run), and the reparse guards (`document_api.py:1651-1655`, `:1800-1807`) then refuse a retry until
    the settle loop reconciles. Prod confirmed the duplicate consequence: the single-document run route wipes only
    when `delete=true` (`document_api.py:1694-1696`; the bulk route always wipes, `:1821-1822`), so a rerun with
    `delete=false` can add chunks beside the old ones. RC-472 is now prod's own unit (enumeration, plan, strong
    review), after RC-417 (relayed 2026-12-05).
  - Lab: **D** (2026-12-05). Plan mode runs the vendored `queue_tasks` with `get_tasks` answering None, so no reuse,
    `filter_delete` or chunk-id delete runs, and the doc store is denied (`vision_sidecar/canonical_plan.py:183-190`,
    `:237`). Go twin: no defect. The fork runner reads the ledger and stops on a read error before any purge, then
    purges the whole document by document id; a purge that fails after it opened leaves a purge-open row that the
    next run finishes (`internal/ingestion/forkrun/runner.go:399-418`).
  - **Widened 2026-12-05** (prod enumeration closed, ragflow_p1 `fae4357ec`,
    `audits/aftermath_cleanup_20261204/enumeration_rc472_queue_tasks_rows.md` + `_sol_r1.md`, `_sol_r2.md`; relayed):
    - The same "FAIL without rows" state with orphaned artifacts also arises without a raise.
      - `PdfParser.total_page_number` swallows every error and returns None, so the task array is empty, and the
        "Nothing to parse" FAIL follows `task_service.py:826`.
      - Text is deleted, but vision points, images and metadata are left untracked, and the counters go to 0.
      - With `chunk_num <= 0` the GUI reparse dialog hides the delete box and defaults it to false
        (`reparse-dialog.tsx:54,121-128`), so the next GUI rerun skips the wipe.
    - The `:834` Qdrant delete can be partial: batches of 256, then a verification scroll that raises.
    - `:857` `bulk_insert_into_db` commits in atomic batches of 1000. A later batch's raise leaves either RUNNING
      forever (an unfinished committed row) or DONE over the reused subset.
    - Reach: `/documents/ingest` with `delete` false or absent (the API default; the admin CLI sends none), and the
      connector refresh (`duplicate_and_parse`). The parse route, `chunk_api.parse` and the requeue script wipe first.
    - The pre-`:826` "FAIL with surviving rows" state does not heal itself in general. The settle gate never checks
      the index, so it can end DONE over an empty index after a reset, or DONE over old content on a connector
      refresh (see RC-480, RC-486, RC-487).
    - Prod probe (read-only, 2026-12-05): 0 FAIL documents with no rows and `chunk_num > 0`. Zero-counter leaks are
      invisible to that count.
    - Production status: prod fixes it in its own unit (plan next), in the one restart request.
    - Lab: **D, provisional** for the widening (sol r1 F1).
      - Plan mode reaches the zero-task verdict but neither the row delete nor the store (R-plan).
      - The vendored path from `queue_tasks` to `total_page_number` was not traced line by line. The reviewer names
        `canonical_plan.py:498` → vendored `task_service.py:738`; not re-read by the lead.
    - Go twin of the widening: none for parsed documents, provisional for imported ones (sol r1 F2).
      - `ErrNothingToParse` (`forkrun/runner.go:419-429`) follows a full `PurgeDocument` (points, vision points,
        objects, metadata, ledger), but **only when** a prior ledger row or a purge-open row exists (`:404-418`).
      - A parsed document always has one: the ledger is created before any output (`:437-440`).
      - The lab-data importer writes points and a COMPLETED ingestion_task with "no task ledger rows"
        (`internal/forkquery/labdata/columns.go:57`). A zero-range rerun of an imported document would therefore
        skip the purge and fail with its imported points untracked.
      - Whether such a rerun without a wipe is reachable was not traced. Trigger: the lab-data import is used for a
        go-live dataset (`audits/register_c3_relay_20261205/twin_c3_family.md`, item 8).
  - **FIXED in prod source 2026-12-06, not live** (relayed): branch `rc472/queue-swap`, `f406f5400` (code, pins,
    gate and invariant 319) and `a665626d5` (records), base `54fde4bd8`; plan
    `aftermath_cleanup_20261204/plan_rc472_queue_tasks_swap.md` (r3); astra r1 SHIP (notes only). Not merged, no
    restart requested.
    - `_queue_tasks` swaps the task rows in one transaction (`_swap_task_rows`: lock FOR UPDATE, delete, insert)
      before the store delete and the counter reset. It refuses with nothing written when a row appeared after the
      read or a reuse source vanished.
    - A store-phase failure ends with every new row at -1 and the document FAIL in one transaction; the settle loop
      purges.
    - The empty-array path and step 6 are guarded as well; `pages is None` exits before the swap.
    - The remaining items were registered from this relay: RC-512 to RC-520, plus extensions of RC-486 (C1) and
      RC-487 (C2).
    - Prod evidence: the 5 affected pin files 47/47 before and after; a new pin file of 40 tests with 18 mutants
      killed; gate block 319 with 12 mutants killed. Real-MySQL two-connection interleavings are not verified.
    - **Branch head `69e758d86`** (relayed 2026-12-06; test and gate only, code unchanged from `f406f5400`): pins the
      step-6 dispatch both ways (nothing queued → `_fail_unqueued_rows`; a queued sibling → the bare row mark) and
      11b end to end on SQLite, plus a gate-319 check. 43 pins; 20 code and 13 gate mutants killed. Not merged or
      live: a worktree gate copy run and the operator's OK come first.
  - **Lab Go twin of the swap (prod's F1-F3 question, settled 2026-12-06 by the lead's read): none for parsed
    documents.** The fork runner reads the ledger, purges the whole prior run (points, vision points, objects,
    metadata, ledger) through `PurgeDocument`, and only then writes the new ledger (`forkrun/runner.go:404-440`).
    `SQLStore.CreateLedger` inserts every row in one transaction (`forkrun/store.go:51-59`), so a partial ledger
    cannot commit (F3). A failure between the purge and the ledger write leaves nothing untracked: the purge has
    removed the old output, and a purge that fails partway leaves a purge-open row that the next run finishes
    (F1, F2). There is no reuse of prior chunks in Go. The imported-document residual above is unchanged.
- **Common facts for RC-473 and RC-474** (pre-existing, found 2026-12-05 by the sol review r1 of prod's RC-464
  enumeration (unit 0b, "Sol review r1"), verified by prod against source at ragflow_p1 `3ffa4766f`, relayed; prod
  line numbers). Production status: open, confirmed in source, not fixed; severity open. A strict search probe
  closes neither, because an existing guard or handler swallows the error.
- **RC-473 (fork Python, pre-existing, severity open (deletes stored objects on a swallowed error), candidate: the
  artifact GC treats objects referenced only by vision points as orphans when the vision scan fails):**
  - Where: `api/db/services/storage_artifact_gc.py:119-142` `collect_vision_image_ids` skips a collection when
    `index_exist` is False (`:125`; `index_exist` swallows errors, RC-458) and only logs a scan failure (`:136-141`).
    `collect_referenced_artifacts` (`:146+`) then builds the referenced set without that collection's image ids, so
    the cleanup deletes objects referenced only by vision points. The text path (`:81`) is unguarded and raises.
    Entry point: `scripts/storage_artifact_gc.py`.
  - Lab: **D** (2026-12-05). The module is vendored (`vision_sidecar/vendor/api/db/services/storage_artifact_gc.py`),
    but no non-vendored sidecar module imports it. The operator script `scripts/storage_artifact_gc.py` is not
    vendored (`vision_sidecar/vendor/scripts/` has no GC script). Go twin: none found. Go has no reference-set object
    GC: `grep -i "referenced|unreferenced"` over `internal/` finds only the lab-data export's reference check.
- **RC-474 (upstream Python, pre-existing, severity open (duplicates on a swallowed error), candidate: the wiki
  incremental prerequisite loaders return an empty or partial map on error, so entities and pages are duplicated):**
  - Where: `rag/advanced_rag/knowlege_compile/wiki_incremental.py:428-462` `_load_canonical_entities` returns `{}`
    when `index_exist` is False and the partial map when a page fails (`except Exception: return results`). The
    `wiki_page` loader (`:1108-1135`) does the same. With an empty canonical map KNN matching is skipped (`:848`
    `and existing_canonical`), so every unmatched entity is persisted as a new canonical entity. With an empty page
    map routing skips KNN (`:2958` `if not existing_pages`), and every affected entity goes to orphan clustering,
    which creates new pages beside the existing ones. A partial map does the same for what it misses.
  - Lab: **D** (2026-12-05). `wiki_incremental` is reached only through the wiki generator, which no canonical mode
    reaches (RC-442's lab half). Go twin: no defect found. Go's incremental merge returns the KNN error
    (`internal/ingestion/knowledge_compile/consumer.go:1022-1024`; `reader.go:551-553` `SearchSimilar` returns
    `eng.Search`'s error) and does not fall through to "no hit".
- **RC-475 (upstream Python tool, pre-existing, Low, confirmed in source: the ES-to-OceanBase migrator overwrites
  its "completed" checkpoint when the optional verification raises, and `--resume` then overstates
  `migrated_documents`; found 2026-12-04 in the lab's operator audit cleanup `7f0301cc4` (handover (k)), registered
  2026-12-05; code read, not run):**
  - Where: `tools/es-to-oceanbase-migration/src/es_ob_migration/migrator.py` (byte-identical in ragflow_p1).
    - `:175` `mark_completed` runs before the optional verification (`:178-181`). An exception in
      `MigrationVerifier.verify` reaches the generic handler, and `:208-211` `mark_failed` replaces the "completed"
      status with "failed".
    - `progress.py:190-195` `can_resume` admits "failed", so `--resume` loads that checkpoint (`migrator.py:125-128`).
    - `_migrate_data` starts its counter at the saved total (`:248`) and scrolls the index from the start (`:265`),
      so every re-inserted row is counted again.
  - Effect: after a verification error the operator sees a failed migration whose resume re-copies everything and
    reports up to twice the document count. Rows are neither lost nor duplicated (`ob_client.py:346` upserts).
  - Production status: open, not reached. The tool is a standalone offline CLI; prod's store is Qdrant and no prod
    process runs it.
  - Lab: **D** (no reach). No canonical mode, Go mode, compose file or CI job runs the tool (only its own
    `tests/`). Go twin: none; no Go code migrates ES to OceanBase.
- **RC-476 (prod tests, pre-existing, Low: `test_gaussdb_table_chunk_column_roles.py` tc_sql_006/007/008 error even
  when run alone, with "ImportError: cannot import name 'Document' from 'api.db.db_models' (unknown location)";
  observed by prod 2026-12-05 in `ragflow_test`, relayed; not run by the lab):**
  - Where: `test/unit_test/rag/app/test_gaussdb_table_chunk_column_roles.py`. Prod reads it as a stubbed
    `db_models` without `Document`, the same class of fault as RC-469.
    - The lab read the file: its stub window (`:76-83`) replaces `api.db.services.knowledgebase_service` and five
      other modules, and the file names no `api.db.db_models` stub. So the stub prod's error names comes from
      elsewhere (not traced).
  - Production status: open, candidate, test only.
  - Lab: **D**. The vendored copy is byte-identical to prod `55f918263` (`manifest.json` lists it), but no lab gate
    runs the copied unit tests (`vision_sidecar/README.md`, "The copied tests have not all been run"). Go twin: none.
- **RC-477 (fork + lab vendored, pre-existing, severity open (silent text loss on the pages it hits), candidate: after
  the RC-417 fix the sideways detector still turns about 0.6% of upright text pages; found 2026-12-05 by the prod
  session's RC-417 eval, relayed; prod figures, not measured by the lab):**
  - Where: `rag/utils/page_orientation.py` `sideways_line_structure`.
    - Prod's RC-417 plan r2 keeps the old rule (`row_var < col_var`) and adds a per-raster veto (`tv_col > tv_row`,
      the ink-profile total variation per ink pixel).
    - On 80 prod PDFs (about 1,900 sampled pages), false fires on upright text pages fall from 76 to 6 (dev) and from
      86 to 5 (held-out). The 3 real sideways pages stay detected.
    - The residue needs the text layer to settle: chars at both `pdf_parser` call sites and in the render child.
      That is not in RC-417.
  - Production status: open, candidate (prod eval; plan `audits/aftermath_cleanup_20261204/plan_rc417_sideways_detector.md`).
  - Lab: class **C (provisional)**.
    - Reach: the same vendored path as RC-417. Static trace in `audits/revendor_enum_20261205/ENUMERATION.md`
      section 8 (vision frames), plus the DeepDOC parse via `landscape.upright_sideways_raster`.
    - The lab takes RC-417 in re-vendor unit R1. The residue's prevalence is prod's, an order of magnitude under
      RC-417's 5%.
    - Trigger: the R1 fixture re-runs (RC-389 T1, RC-408 with RC-417) or a lab parse shows a residual fire, or prod
      designs the text-layer check (re-vendor it).
    - R1 (deployed 2026-12-06): no residual fire on the RC-417 fixture, upright or turned, at 216 or 648 dpi
      (`test_rc417_sideways_detector.py`), and the deployed fork-profile parse keeps the page upright
      (`r1_revendor_20261206/README.md` §6). Class unchanged.
    - RC-389 T1 re-run 2026-12-06 (`r1_revendor_20261206/t1_rerun/README.md` C7): no residual fire on the T1
      fixture. Both upright pages give `sideways=False` on the parser's 216 dpi raster, and the positive control
      fires on the same pages turned 90°. No rotate line appears in the oracle logs. The lab child discards its logs,
      so the lab side is inferred from lab and oracle text and positions being equal. The last R1 fixture trigger is
      spent; the class is unchanged, and the open triggers are in the trigger list.
    - Go twin: none; Go DeepDOC does not run this detector for fork-profile PDFs.
- **RC-478 (fork + lab vendored, pre-existing, Low, candidate: invariant 208's sideways decision can differ between
  the parse and the vision frame probe, because the parse retries at three times the zoom; found 2026-12-05 by the prod
  session during RC-417, relayed; read in lab source, not observed):**
  - Where (lab vendored lines; prod `pdf_parser.py:1852`):
    - `deepdoc/parser/pdf_parser.py:2028-2029` (lines corrected 2026-12-06): when the first pass finds no boxes and
      `zoomin < 9`, `__images__`
      re-renders at `zoomin * 3` (648 dpi from the default 3).
    - `:1894-1895`: `upright_sideways_raster` decides on that raster.
    - The frame probe decides at `DEEPDOC_RASTER_DPI` = 216 (`rag/utils/vision_frame.py:27`,
      `pdf_render_isolated.py:107`).
  - Effect, if the two decisions differ: a page turned in the parse but framed unturned, or the reverse. That is
    invariant 208's parity. Nothing affected was observed.
  - Regression class added by prod's RC-417 plan (prod sol r2, relayed 2026-12-05; plan r3 `d9228a528`, not
    committed).
    - The new total-variation conjunct (`tv_col > tv_row`) is resolution-dependent. It can split the parse's
      decision at 648 dpi from the frame probe's at 216 dpi, where the old variance-only rule agreed.
    - Only when a document's whole 216 dpi pass yields 0 boxes (prod `pdf_parser.py:1852`, lab `:2015-2016`).
    - The R1 re-vendor of RC-417 takes this with it, so R1 pins or measures the 648/216 parity on its RC-417
      fixtures.
  - inv 143 `choose_landscape_rotation_image` uses the same variance comparison. Prod sees no defect there, so it
    has no entry.
  - Production status: open, candidate.
  - Lab: class **C**.
    - Reach: the vendored parse and frame path (enumeration section 8), only on a document whose first pass yields
      no boxes.
    - Trigger: a lab document takes the 648 dpi retry with vision frames on, or the next change to the frame probe.
    - **Premise corrected 2026-12-06** (R1 sol r1 finding 1, verified by the lead): the retry cannot fire for a
      document with pages. `__images__` sets `self.boxes = [[] for _ in self.page_images]` (vendored
      `pdf_parser.py:2014`; fork `:865`/`:962`), so `len(self.boxes) == 0` (`:2028`, fork `:1852`) holds only for an
      empty window. That is RC-130. No parse path reaches the 648 dpi decision in the lab or the fork. R1 pins the
      detector's 216/648 agreement on the RC-417 fixture anyway (`test_rc417_sideways_detector.py`; all six cells
      upright). Report this to prod.
    - R1 deployed 2026-12-06: the pin `test_rc417_sideways_detector.py` runs in the lab sidecar suite (OK).
    - Detector-level observation, 2026-12-06 (RC-389 T1 re-run, `r1_revendor_20261206/t1_rerun/c7/c7.out`): on
      the two pages of `t1-figures.pdf` turned 90°, the decision is `sideways=True` at 216 dpi and `False` at
      648 dpi. So the 216/648 agreement that R1 pinned on the RC-417 fixture does not hold on this raster. No parse
      path reaches the split (corrected premise above), so the class is unchanged. Relay to prod as input for its
      parity reasoning.
    - Go twin: none.
- **RC-479 (lab Go, pre-existing, Low, candidate: vision-collection writers outside the tenant index lock; found
  2026-12-05 by the P-RC267 Go enumeration and its sol r1/r2 reviews, `audits/prc267_go_enum_20261205/ENUMERATION.md`
  §§2, 9):**
  - Where:
    - **Dataset and user delete.** Dataset delete drops a fork dataset's vision collection, and its points in the legacy
      collection (`DropDatasetVision`, `vision_lifecycle.go:195-200`), under the documents' run leases only.
      - With no documents it holds nothing: `GuardForkDocuments` returns an empty guard (`forkrun/purge.go:337-339`),
        then the drop runs (`service/dataset/crud.go:602`).
      - User delete has the same shape (`admin/user_delete.go:455,471,541-542,578`).
    - **Other writers outside the tenant lock:**
      - document purge holds the run lease only (`purge.go:129`, via `fork_document.go:434,450`);
      - the availability toggles and their rollback hold no tenant lock (`document_dataset_update.go:146,217`,
        `document_parse.go:1019`; a toggle can run under a reset's run lease, `fork_document_update.go:203-210`);
      - the lab-data importer creates, upserts and drops collections with no lock (`labdata/importer.go:1089,1102,
        1140,1339`).
    - The index and enrichment writers and the settings route hold `forkindex_ragflow_{t}` (`forkrun/sidecar.go:117`).
  - Bug: a settings save that plans store steps on the dataset meets a collection dropped under it. A running visual
    graph build is narrower: the purge-token bump comes before the drop (`crud.go:547-561`), so its next fenced
    mutation is refused (`forkrun/visualgraph.go:488-505`). The unlocked toggle, purge and importer writes have not
    been assessed against concurrent index and enrichment writes.
  - Related: RC-335's Go twin is the delete's drop before the row transaction (`crud.go:602` before `:650`). This
    entry is the lock dimension of the same drop, plus the other writers.
  - Production status: n/a (lab Go). Lab: open, candidate. Class **C**.
    - Trigger: the P-RC267 plan changes the delete's drop (it must list and drop every owned generation, enumeration
      §7), or a lab or go-live settings save or ingest fails on a collection dropped under it.
  - **Trigger fired 2026-12-05: the P-RC267 Go plan takes the delete half.** Plan r3: `audits/prc267_go_plan_20261205/
    PLAN.md` D7/U6. Per-writer verdicts: `trace_lock_and_prod_bump.md` B1-B5.
    - **Dataset and user delete: UNSAFE, narrow.** A document created after the delete read its list can end DONE
      with its vision points dropped; the delete then refuses with `ErrDatasetChanged`.
      - Fix (plan D7): list and drop every owned generation after the row transaction, inside the guard (as prod).
    - **Document purge: SAFE.** Run lease, purge token, and its deletes commute with the route's steps.
    - **Toggles:** the group-insert race is filed under RC-430's lab residual (second instance). It is not taken here.
    - **Lab-data import: SAFE** (absent target, collections before rows). Its rollback is UNKNOWN (check-then-delete
      with no lock): not taken, operator runbook.
    - **Visual graph build: not a writer of the vision collection** (it reads only; sol r2 R2-4 confirmed by trace).
    - **The 2026-11-26 RC-267 note's "every writer of a vision collection holds the tenant lock" is false.** The
      index, enrichment and settings writers hold it. Delete, purge, toggles and the importer are fenced by run
      leases, the purge token or target absence, with the gaps above.
    - Class **B in P-RC267** for the delete half from now on. The rest stays C.
- **Common facts for RC-480 to RC-495** (registered 2026-12-05):
  - Source: relayed by the prod session from its C3 work and its C3-F5 work.
    - C3: enumeration `enumeration_c3_reset_keeps_rows.md`; plan `plan_c3_reset_deletes_rows.md` with sol r1/r2
      and astra U6.
    - C3-F5: enumeration `enumeration_c3f5_guarded_deletes.md`, `13c56c2df`; plan `plan_c3f5_guarded_deletes.md`,
      "Closure (r3)", `867d1a384` and `9fa4b7a93`.
    - Prod records are under ragflow_p1 `docs/develop/audits/aftermath_cleanup_20261204/`.
    - Prod lines are as relayed. Descriptions of the pre-C3 code use the pre-fix revision (for example `13c56c2df`).
      At `e08592027`, which is the C3 fix itself, the reset is rewritten (its text delete moves to
      `document_api_service.py:267-268`; sol r1 F8).
  - Lab reach and Go twins:
    - Read-only twin audits, kept in `audits/register_c3_relay_20261205/` (`twin_c3_family.md`, `twin_c3f5_class.md`);
      the lead spot-checked the load-bearing lines.
    - The vendored tree is an older prod snapshot (for example, the vendored `reset_document_for_reparse` is at
      `vendor/api/apps/services/document_api_service.py:140`, and the vendor has no `_settle_done_gate`).
  - Reach shorthand (call paths in `twin_c3_family.md`, "Common lab-reach facts"):
    - **R-route:** the function's only roots are `api.apps` route handlers, and no canonical mode calls into them.
      - Answer refuses `api.apps` (`canonical_answer.py:308-309`); that guard is answer's alone.
      - Validate runs a cut prefix of the vendored `update_document` (`canonical_validate.py:58-75`), which stops
        before any reset or store write.
      - Go owns the route, so each entry carries a Go-twin check (sol r1 F5).
    - **R-settle:** the vendored settle tick, rooted only at `vendor/api/ragflow_server.py:66`.
    - **R-plan:** plan mode's `get_tasks` answers None, and the doc store is denied (`canonical_plan.py:182-190`,
      `:237`).
  - RC-480 to RC-492 are pre-existing prod findings. RC-493 to RC-495 are lab-Go findings of the twin audits.
- **RC-480 (fork/upstream Python, pre-existing, severity high (DONE over an empty index), confirmed: the document reset
  keeps the task rows; prod C3):**
  - Where (prod):
    - `reset_document_for_reparse` (`document_api_service.py:183-259`; the chunk-method, pipeline or config PATCH)
      writes UNSTART with progress 0 and wipes text, vision and metadata, but keeps the task rows.
    - Within one 6 s settle tick (`ragflow_server.py:75`), `_unfinished_docs_query:1151` picks the document up, and
      the gate accepts stored UNSTART: the document ends DONE over an empty index, with no rerun.
    - A tick in the middle of the reset makes `_write_reset_fields` refuse: DONE over an empty index with the old
      config.
  - Widenings:
    - **C3-F2:** a PATCH with an unchanged `pipeline_id` (`document_api.py:373`; `""` on a standard-parser document)
      runs a full reset with an unchanged digest. The next non-wiping parse reuses every prior row
      (`reuse_prev_task_chunks`), giving DONE over an empty index even after an explicit re-parse.
      - The GUI default after the reset hides the delete box at `chunk_num` 0 (`reparse-dialog.tsx:54,121-128`).
      - Saving the chunk-method dialog unchanged on a pipeline document sends the existing `pipeline_id`
        (`change-parser-dialog.tsx:31`, `use-document-request.ts:597-601`).
      - Also `PATCH pipeline_id:"X"` followed by a same-method chunk_method PATCH (`document_api_service.py:137`;
        non-vision documents only).
  - Production status: prod is fixing it, invariant 317. Branch `c3/reset-deletes-rows` (`e08592027`) is committed,
    **not merged and not live**, and it joins one restart request with 315, the RC-417 cutover, C3-F5 and RC-472.
    - The fix: one reset transaction locks the task rows FOR UPDATE, then the document; refuses in-flight ingestion
      rows; and writes UNSTART together with the row delete.
    - `_receive_task` returns None on a 0-row receipt.
    - The computed-RUNNING settle write over a stored UNSTART goes through a new RUNNING gate.
    - Prod's tests: 13 mutants killed; api 3470 passed, rag/svr 1336 passed.
  - Lab: **D** (vendored, R-route + R-settle + R-plan).
    - **Go twin of the core: none.** Prod's reviewer cited `document_parse.go:425-440`, but those lines are the
      RUNNING/STOPPING refusal and the run-lease take, not an UNSTART write.
      - Go has no `document.run`; UNSTART is derived when no ingestion_task row exists (`dao/document.go:165,177`).
      - The Go reset deletes the rows: `resetDocumentTasks` (`document_parse.go:528-563`) supersedes a queued row,
        `DeleteIfTerminal`s a settled one (`dao/ingestion_task.go:316-325`) and fails on RUNNING/STOPPING.
      - Go has no settle tick and no `reuse_prev_task_chunks`.
    - **Go twin of C3-F2: C** (same shape, visible effect).
      - `forksettings/document.go:557-567` adds `StepReset` whenever `pipeline_id` is in the body.
      - In Go the result is UNSTART with the index wiped: a re-parse is needed, but no DONE is shown.
      - Trigger: prod merges a C3-F2 fix (no-op reset on an unchanged `pipeline_id`); port it there.
    - The Go-native purge-before-row-delete order is RC-493.
- **RC-481 (fork Python, pre-existing, Medium, confirmed: reset-vs-parse check-then-act on the document PATCH; prod
  C3 G2):**
  - Where (prod):
    - **Pre-commit half:** `update_document` loads `doc` once (`document_api.py:301`), and `reparse_blocked` checks
      that stale `doc.run` (`document_api_service.py:152`). The reset's UNSTART write is unconditional (`:218`).
      A concurrent `/documents/ingest` that stamps RUNNING and queues rows in between (`document_api.py:1650-1655`,
      `:1693`, `:1708`) gets RUNNING overwritten with UNSTART and its stores wiped under live tasks.
    - **Post-commit half:** a parse started after the reset's UNSTART commit (RUNNING stamp at
      `document_api.py:1693`, or a connector insert `task_service.py:857` + `begin2parse :867`) can write chunks
      before the reset's store deletes (`document_api_service.py:227-252`) wipe them. The reset's step 4 then
      refuses, after the wipe.
  - Production status: the pre-commit half is closed by C3 (RC-480, not merged). The post-commit half is open.
  - Lab: **D** for fork datasets (vendored, R-route).
    - Go twin: none for fork datasets. `CheckReset` re-reads the task under the run lease, which it takes first
      (`fork_document_update.go:302-320`). A worker cannot reach RUNNING without the same lease
      (`ingestion_service.go:577-597`). Purges and `commitReset` run on the lease context, and `commitReset`
      re-checks under a row lock (`:449-470`).
    - **Go residual, upstream-kind datasets: C, provisional (INFERRED).**
      - `clearParseResults` deletes the rows (`document_parse.go:465`) before the chunks (`:491-494`).
      - `POST /ingestion/tasks` (`handler/document.go:1543` → `IngestDocuments`) queues without `lockDocumentParse`.
      - So a task can start between the two and lose its chunks.
      - Trigger: upstream-kind datasets enter the go-live scope, or a partial index after a delete-reparse is
        reported.
- **RC-482 (fork Python, pre-existing, Low to Medium, confirmed: stale document-status writes outside the task row's
  lock; prod C3 G3, S2-1, astra U6):**
  - Where (prod):
    - (a) `TaskService.update_progress(-1)` on an ingestion task writes `run=FAIL, progress=-1`, conditioned only on
      `run != CANCEL` (`task_service.py:613-616`, `:629-635`). The same holds for a stale -1 tick. Across a reset,
      the document ends FAIL over UNSTART with no rows.
    - (b) **S2-1:** a stale RUNNING over a concurrent purge plus FAIL (Medium).
      - An ingestion row writes FAIL while a sibling is unfinished.
      - Settler A reads the rows (it computes RUNNING) and the document (FAIL). The sibling finishes.
      - Settler B purges the task rows (`document_service.py:1886-1891`) and writes FAIL.
      - A's plain write (`:1950-1956`, `run != CANCEL`) then lands RUNNING with no rows. That document is never
        revisited (`:1800-1802`), and `reparse_blocked` refuses RUNNING, so it is stuck until a user cancel.
      - C3's compare-and-set on the stored run does not close this.
    - (c) **astra U6:** the receipt's retry-exhaustion branch runs its task UPDATE (progress -1), then writes FAIL to
      the document by id only (`task_service.py:429-431`). A reset committed in between gives FAIL over UNSTART with
      no rows. This is not a C3 regression.
    - (a) and (c) are recoverable: `reparse_blocked` admits FAIL without rows.
  - Production status: open, not fixed (C3 "Remaining risk").
  - Lab: **D, provisional** (vendored: (b) is R-settle; (c) is the Python worker's receipt, while canonical modes read
    tasks only through adapters (`canonical_index.py:589-596`) and R-plan).
    - For (a), index and bootstrap deny `set_progress` (`canonical_bootstrap.py:607-614,726`; progress goes to
      `ProgressRecorder`, `canonical_index.py:906`).
    - The memory and flow callers of `update_progress` were listed, not walked to their roots, hence provisional.
    - Go twin: none. Status lives on the task row, `markFailed` is a task-id compare-and-set, and Go has no settle
      tick.
    - The one separate document write, `markTerminalProgress` (`ingestion_service.go:997`), runs while the task is
      still RUNNING/STOPPING, under the lease, and every reset refuses that state.
    - The Go-native opposite of (c) is RC-494.
- **RC-483 (fork Python, pre-existing, Medium (untracked chunks), confirmed in source: the executor's DoesNotExist
  rollback is dead):**
  - Where (prod):
    - `TaskService.update_chunk_ids` is a plain UPDATE (`task_service.py:493`) and never raises DoesNotExist. So the
      rollback at `chunk_service.py:500-504` and the legacy `task_executor.py:3112` is dead.
    - A worker whose ingestion row was deleted keeps inserting text and vision. `credit_task_chunks` then raises
      LookupError (`:1357`), and `handle_task` acks with no cleanup (dataflow swallows it at
      `dataflow_service.py:188-191`).
  - Production status: open, not fixed (C3 plan, Decision 4).
  - Lab: **D.** Reached, but neutralised.
    - Path: `canonical_index.py:932-933` → `_update_task_chunk_ids` → the adapter (`:582-585`) → Go
      `SQLTaskCheckpoint.SetChunkIDs` (`forkindex/sql.go:63-75`).
    - A missing ledger row answers "task not found". The sidecar raises `SideEffectDenied("gateway_refused")`
      (`canonical_index.py:283-286`), not DoesNotExist, so the range fails instead of continuing.
    - `CreditLedger.credit` never raises LookupError (`:341-375`).
    - A missing row fails first at the checkpoint read (`forkindex/state.go:151-155`), before `SetChunkIDs`.
    - Go twin: none. Ledger rows are deleted only by `PurgeDocument` under the run lease the worker holds.
      ingestion_task deleters are status-predicated (`dao/ingestion_task.go:139-163`, `:316-325`).
- **RC-484 (upstream Python, pre-existing, Medium (document RUNNING forever), confirmed in source: `queue_dataflow`
  ignores a failed enqueue):**
  - Where (prod):
    - `queue_dataflow` (`task_service.py:1013-1057`) deletes the task rows, runs `begin2parse` (RUNNING, `:1043`) and
      inserts the dataflow row (`:1044`). When `queue_product` fails it returns `(False, "Can't access Redis…")`
      (`:1054`) instead of raising.
    - `DocumentService.run` (`document_service.py:2461`), `canvas_app.py:366` and `agent_api.py:1326` discard that
      return.
    - The orphan dataflow row is never received. A virtual document is never revisited by the tick (`:1139`).
      `reparse_blocked` refuses RUNNING; only CANCEL helps.
  - Production status: open, not in C3 (`plan_c3_reset_deletes_rows.md`, "U2 precondition result", `ee210e8e9`).
  - Lab: **D** (vendored: no canonical root; callers are `api.apps`, the Python syncer and a script).
    - Go twin: none. A failed publish runs `settlePublishFailure` → `markFailed` and returns the error
      (`ingestion_task_service.go:1024-1036`).
    - No RUNNING is written before the publish. A failed FAILED write leaves CREATED, which a restart re-publishes
      (`ScheduleCreatedTasks`, `:998`).
- **RC-485 (fork Python, pre-existing, Low (leaked images), confirmed in source: the reset deletes chunks before
  `delete_chunk_images` scans them, and swallows its error):**
  - Where (prod):
    - `document_api_service.py:267-294`: the reset deletes text and vision chunks before `delete_chunk_images` scans
      them, so their images leak.
    - **S9:** the reset only logs a `delete_chunk_images` error (`:290-294`) and reports success.
    - C3-F5 closure R2-1 (accepted): `delete_chunk_images` deletes the ids it gathered, then re-raises. That is fine
      in the purge, the reset and the executor. In `rm_chunk` delete_all (`chunk_api.py:1352`), after a raise the
      rows keep refs to deleted image objects until a retry (`:1353-1363`), which converges.
  - Production status: open. R2-1's re-raise is in the C3-F5 fix; the scan order is not fixed.
    - Prod relay 2026-12-05: R2-1 is in C3-F5 Phase A U3, committed on `c3f5/guarded-deletes` (`8da920188`), not
      merged and not restarted. It was amended to **R2-1a** (advisor ruling on a valid sol U3 r1 finding):
      - U3 r1 wrapped the whole image-id scan in one try. A probe or scan failure in the generation vision collection
        skipped the legacy scan, and the purge and executor cleanup still deleted the legacy vision points through the
        lenient Phase B probe, so their images leaked beyond recovery.
      - R2-1a probes and scans each collection (text, generation vision, legacy vision) on its own and keeps the ids
        of earlier pages. It deletes every gathered id, then raises the first error. A cleanup failure is logged and
        never masks that error, and a text failure no longer skips the vision scans.
      - Accepted residue: `rm_chunk` delete_all can leave vision points, not only text rows, referring to deleted
        images until the retry, which converges.
      - Pre-existing residue: a failing collection's own images leak if its point delete then succeeds.
    - The scan's stop rule is a separate defect: RC-496.
  - Lab: **D** (vendored: R-route, R-settle; `cleanup_partial_document_index` replaced in index mode,
    `canonical_index.py:533`).
    - Go twin, fork datasets: none. The fork purge reads image refs before any delete (`forkrun/purge.go:88-118`) and
      returns the image-cleanup error.
    - Go twin, non-fork clear: **partial** (sol r1 F3).
      - The images of the visible source rows are scanned before those rows are deleted (`document_parse.go:491` →
        `:494`), and the error is returned.
      - But `deleteDocumentGeneratedChunks` runs first (`:488`). It deletes `available_int: 0` rows
        (`wiki_refresh.go:204-208`, mapped to `< 1` by `chunkstore_filter.go:70-74`), so hidden rows are gone before
        the scan, and their images leak.
      - That residual, and the storage-probe swallow under the scan, are RC-495.
- **RC-486 (fork Python, pre-existing, Medium, confirmed by sol: the connector refresh of an existing document has no
  run-state guard; prod RC-472 candidate C1):**
  - Where (prod): `file_service.py:1105-1130` → `connector_service.py:584-599`. There is no run-state guard, no
    RUNNING stamp and no row delete. A changed-hash refresh of a RUNNING or SCHEDULE document deletes its in-flight
    rows at `_queue_tasks:826`. RC-59 and RC-69 cover only the enrichment flag and the lease window.
  - Production status: open, not fixed.
  - Lab: **D.**
    - Vendored: `duplicate_and_parse` has a single root, the Python syncer (`vendor/rag/svr/sync_data_source.py:284`,
      under the `__main__` block at `:2424`), which no lab compose file starts.
    - Go twin: none. `updateSyncDocument` re-syncs through `StartParseDocuments` with RerunWithDelete
      (`sync_document.go:272-279`), which applies the RUNNING refusal and the fork lease first.
  - **Extended 2026-12-06** (prod RC-472 implementation, sol r1 #9; relayed):
    - After RC-472's swap, row 5 has no FAIL-with-rows guard, so a refresh can swap away a sentinel or a -1 marker
      within one settle tick. The reverse order exists today: the purge deletes a new batch.
    - Astra adds: a stale step-5 compensation, or an old `update_progress(-1)`, can FAIL-stamp the document after
      its task ids were swapped away.
    - Lab: unchanged (**D**). The vendored syncer is not started, and the Go sync re-parses through the guarded
      `StartParseDocuments`.
- **RC-487 (fork Python, pre-existing, Medium, candidate: the connector refresh commits `content_hash` before the
  parse runs, so a failed or skipped run is never retried; prod RC-472 candidate C2):**
  - Where (prod):
    - (i) `file_service.py:1123-1128` writes the hash before the parse is queued. The fingerprint bypass
      (`sync_data_source.py:424-428`) then skips the document, which stays FAIL or DONE over old content.
    - (ii) The same skip follows any later run failure.
    - (iii) The metadata-write `continue` (`connector_service.py:593-595`), and one `run` raise at `:599` (uncaught),
      skips every later document of the batch with their hashes committed.
    - Related to RC-68, not the same.
  - Production status: open, not fixed.
  - Lab: vendored **D** (as RC-486).
    - Go: (i) and (iii) **D**. The hash is committed only after a successful enqueue (`AfterEnqueue`,
      `document_parse.go:189-190`), and per-document errors do not stop the batch (`sync_runner.go:353-358`).
    - Go: (ii) **C** (same shape). A failed run keeps its committed hash, and the sync skips the document through the
      fingerprint (`sync_runner.go:409-411`) and the hash match (`sync_document.go:96-101`).
      `ensureSyncDocumentPostWrite` re-parses only when no task row exists (`:432-440`).
      - The fingerprint is the committed `content_hash` (`sync_document_id_resolver.go:126-135`; sol r1 F11).
      - Trigger: prod decides its C2 rule (hash at run success, or sync re-parses FAILED); port it.
  - **Extended 2026-12-06** (prod RC-472 implementation, P4; relayed): a corrupt new connector blob
    (`pages is None`) now exits before the swap, and settle restores DONE over the old content. This is a new,
    deterministic trigger of C2. Lab: Python **D** as before (the syncer is not started); the Go (ii) residual is
    unchanged.
- **RC-488 (upstream + fork Python store layer, pre-existing, High in prod (deletes skipped silently), confirmed in
  source: a swallowing existence probe makes guarded store deletes skip and report success; prod C3-F5, same root as
  RC-458's `index_exist` half):**
  - Where (prod):
    - `QdrantConnection.index_exist` logs any exception and returns False (`qdrant_conn.py:1413-1418`).
    - About 29 delete sites in about 28 functions (prod units A, B, C, D, E, F, F2, G, G2) guard on it.
      - The reset: text delete `document_api_service.py:231-232`; vision delete `document_service.py:146-147`,
        which skips even with `raise_on_error=True`; metadata `doc_metadata_service.py:727-729`, which returns True.
      - Others: `dataset_api_service.py:603`, `canvas_app.py:344`, `chunk_api.py:265`, `document_api.py:94` and
        `agent_api.py:1303`.
      - The wiki executor resets and the deleted-document cleanup, which become permanent once the run saves its
        state; the skill sweep; the enrichment GC; and the structure pair emptying.
    - **B2:** MinIO `obj_exist` and `rm` swallow (`minio_conn.py:168-172`, `:203-216`). This reaches
      `_delete_image_objects`, the `remove_document` thumbnail rm, and `FileService._remove_verified`, where a probe
      error certifies the removal.
    - **Opposite direction** (deletes live data):
      - F45, the enrichment GC after an empty load (its lab half is RC-489);
      - F51/F52, the structure publish clear with `replace_all`, and a partial pair replace;
      - F59, the skill sweep deleting rows of documents whose stream was cut empty;
      - the scripts F30 (storage GC) and F84 `--requeue`. F84 reads a storage outage as a missing blob, and only
        MinIO has `obj_missing`.
    - **H:** Infinity, SereneDB and GaussDB `delete` swallow inside the delete itself (`infinity_conn_base.py:767-772`,
      `serenedb_conn.py:637-638`, `gaussdb_conn.py:455-462`). Other engines only.
    - **DI:** on Qdrant, `dataset_api_service.py:682` calls `delete_idx(idxnm, kb_id)` with a non-empty `kb_id`, which
      returns None and does nothing (`qdrant_conn.py:1387-1388`), unchecked.
    - **Fact correction (prod, verified live):** on REST, `QdrantConnection.delete` raises on a missing collection,
      because the 404 text does not match its not_found regex (`qdrant_conn.py:2051-2055`).
    - Not reached in prod: Unit I (the memory store raises Unsupported on Qdrant).
  - Production status: prod is fixing the class as its own unit: a raising `index_exist_strict` on every engine, with
    `index_exist` unchanged. The plan is closed (`867d1a384`, R2-1/R2-3 ruled `9fa4b7a93`); not merged.
    - Prod relay 2026-12-05:
      - Phase A U0 (`73a32b6b2`) and U3, the API non-route sites (`8da920188`, 23/23 mutants killed), are
        committed on `c3f5/guarded-deletes`. They are not merged and nothing is restarted. U3 amends R2-1 to R2-1a
        (see RC-485).
      - Cosmetic, recorded only: in U3's S11, when the vision-region delete returns False, `rm_chunk`'s error result
        drops the duplicate-id messages.
      - U4 (the executor sites, F45) is next. It keeps the rule that a real absence in
        `enrichment_ungrouped_by_config` still drops every group, and only a probe failure fails the task.
      - Nothing is in prod main. Everything is held for one operator-approved restart: 315, the RC-417 cutover,
        C3, C3-F5 Phase A and RC-472.
      - **B2, partial:** U3's S8 makes `_delete_image_objects` collect per-id failures and raise once at the end.
        The MinIO `obj_missing`-after-`rm` half stays in B2/U5, so the new raise does almost nothing on prod until U5.
  - Lab, per unit (`twin_c3f5_class.md`):
    - **Vendored, reached through canonical enrich only:**
      - G, the enrichment GC: **C.** Stale GROUP points are kept, which affects ranking only. Trigger: prod's fix taken
        at the re-vendor, or a lab store-outage drill.
      - F45: **RC-489, A, provisional.**
      - F72/F73: RC-490.
      - Path: `canonical_enrich.py:992` → `TaskHandler._run_artifact_enrichment`, over the vendored
        `QdrantConnection` (`:972`), whose `index_exist` swallows (`vendor/rag/utils/qdrant_conn.py:1320-1325`).
    - **Vendored, not reached: D** (chains in the audit's "Vendored call chains"):
      - A, B, B2, C, D (delete half), DI, F2, I and the reset order;
      - E, F and G2: **D, provisional.** Their Go twins rest on reads the audit marks INFERRED: the nav rebuild and
        wiki clears, the wiki readers, and "empty load → replace all" in the structure merge (sol r1 F1);
      - F30: the GC removes through `STORAGE_IMPL.rm` (`storage_artifact_gc.py:301`), and no canonical storage adapter
        has `rm` (audit row B2);
      - F84: its only root is the script's `__main__` (`audit_vision_image_refs.py:148`), with the delete behind
        `--requeue` (`:123-125`);
      - unit I: the vendored message store is `UnsupportedMessageStoreConnection` (`settings.py:486`, `:495`), and
        Go's delete-side guards are `memory.go:987-988` (OceanBase/Vastbase only);
      - H: Qdrant is forced in every store mode;
      - index mode replaces `cleanup_partial_document_index` (`canonical_index.py:515-533`);
      - bootstrap closes the executor's `docStoreConn` and `DocMetadataService` (`canonical_bootstrap.py:601-608`);
      - the forkquery gateway admits no delete (`forkquery/gateway.go:142-158`).
    - **Go Qdrant twin: none.**
      - `CollectionExists` returns its errors (`qdrant/vision.go:39-50`).
      - The Go Qdrant deletes in the chunk, metadata and vision stores probe strictly. They return 0 for an absent
        collection only on a real `exists=false`, and also when nothing matches (`chunkstore_update.go:33-40`).
      - The exception is the skill indexer's `exists, _ :=` (`skill_indexer.go:465`), which is RC-458's Go residual
        (sol r1 F4).
      - No Go code reads a 404 text as "absent" on a delete.
      - `ChunkStore.DropChunkStore` maps a 404 to nil only after a true probe (`chunkstore.go:228-233`), which is
        benign.
      - The gateway relays Qdrant's 404 unchanged (`gateway.go:1051-1055`), so the vendored delete raises as prod's
        does.
    - Go non-Qdrant: Infinity `DeleteChunks` has H's swallow (`infinity/chunk.go:862-866`). **D:** the lab runs
      `doc_engine: qdrant`. Note it if the engine ever changes.
    - Go storage twins of B2: RC-495. Skill-indexer swallows: folded into RC-458's Go residual.
- **RC-489 (fork Python, lab-reached, pre-existing, severity high (deletes live enrichment output and reports done),
  confirmed by call path: an empty enrichment load drives the GC of every GROUP point of the document; prod C3-F5
  F45):**
  - Where (vendored, lab lines):
    - `canonical_enrich.py:992` → `task_handler.py:778`, the loader.
    - `artifact_enrichment.py:160-161` returns `[]` when `index_exist` is False. The vendored probe swallows after
      `_retry` (`qdrant_conn.py:1320-1325`; 2 attempts).
    - `groups` is empty, so the VLM lane and the writer are skipped.
    - `keep_gids = {}` (`task_handler.py:888`), and `gc_stale_group_points` (`:889`) runs unconditionally.
    - If the GC's own probe (`artifact_enrichment.py:1885`) a moment later answers True, every GROUP point of the
      document is deleted, in both the text and vision collections (`:1897-1910`). `gc_stale_member_stamps` then
      clears the ex-members' stamps.
    - The run stamps the version and reports `progress(1.0)`. Nothing on the path checks the chunk or group count.
  - Go coordinator: the gateway admits the GROUP delete (`enrichment.go:376-387`) and the stamp (W8,
    `enrichment.go:541-594`).
    - `ClassifyEnrichment` returns done whenever the stamp equals the expected version, before it reads
      `call.Refusal`/`call.Backend` (`enrich_failure.go:311-328` vs `:353-370`). A done classification sets no requeue
      (`enrichment_run.go:205`).
    - The fork's design re-enriches only on a version change (`task_handler.py:695-702`). So the loss stands until a
      re-parse or a version bump.
  - Precondition: the text-collection probe fails on both attempts (or the gateway refuses it) and the GC probe then
    succeeds. That is a Qdrant or gateway blip during an enrichment run.
  - **A legitimate empty load exists:** `enrichment_ungrouped_by_config` returns `[]` (`artifact_enrichment.py:157-158`),
    and there the GC must drop every group. So a fix cannot treat "no groups" as an error; it must tell a probe failure
    from a real absence.
  - Production status: covered by prod's C3-F5 fix, unit U4: "a probe error fails the task before its save, commit, GC,
    sweep or publish" (`plan_c3f5_guarded_deletes.md`, unit A row). Not merged.
  - Lab: **A, provisional.** It is reached in a live canonical mode, deletes live data, reports success and is never
    retried. Rarity is not a class criterion, and the deploy log scan (`byte drift|traceback|panic`) would not see it.
    - Fix route: re-vendor prod's C3-F5 U4 before go-live enrichment. That becomes B in the re-vendor package that
      takes it. If prod's fix slips, a lab Go guard needs its own design.
    - The audit's narrower Go signature: text point ids known (`enrich.go:294`), `stats.chunks == 0` and
      `gc_removed > 0`. It must spare the ungrouped-by-config case. `firstBackend` is sticky
      (`forkindex/gateway.go:247-252`, `:572-578`), so it is not a safe gate alone.
  - Precision (sol r1 F9): the GC probes each collection separately (`artifact_enrichment.py:1883-1885`), so "text and
    vision" holds for each collection whose probe succeeds.
  - Permanence: `forkrun/enrichment.go:231-233` creates no row when the stored version matches, before the rearm path
    (`:239-243`), and the sweep kinds (`:578-585`) select no done row.
- **RC-490 (fork Python, lab-reached, pre-existing, Low (ranking duplicate), suspected in prod, same shape in the
  vendored copy: the vision twin GROUP survives an enrichment fallback; prod C3-F5 F72/F73):**
  - Where (vendored):
    - `task_handler.py:853` → `build_and_index_vision_groups`.
    - `retrieve_vision_vectors` (`artifact_enrichment.py:1785`) and `get_points_payloads` (`:1796`) return `{}` on a
      False probe or any read error (`qdrant_conn.py:1373-1400`, `:1476-1506`).
    - The group then falls back to an ordinary text GROUP with the same gid (`:1805-1807`; `task_handler.py:857-868`).
    - The vision GROUP of that gid survives: the dedup at `:1841` runs only on the vision branch, and the GC keeps the
      gid. A genuine fallback (a member that lost its late) does the same.
  - Production status: SUSPECTED; in prod's C3-F5 scope.
  - Lab: **C, Low.** Go has no enrichment writer of its own. Trigger: prod confirms it, or a lab A/B shows a doubled
    group citation.
- **RC-491 (fork Python, pre-existing, Medium, open in prod: a re-parse route's cleanup that raises after the RUNNING
  stamp strands the document; prod C3-F5b):**
  - Where (prod):
    - The stamp-then-clean routes: `chunk_api.py:370`, `document_api.py:1695`/`:1821`.
    - A RUNNING → CANCEL compensation leaves an enriched DONE document stuck. Because of `parse_stands`, the settle
      never purges it, and re-parse refuses CANCEL with rows (`document_api.py:1798-1804`).
    - CANCEL from `remove_document` with additive rows (`document_service.py:809-812`) behaves the same.
    - SUSPECTED: the chunk stop admits RUNNING without rows.
  - Production status: open; prod has a compensation enumeration ahead.
  - Lab: **D, provisional** (vendored: R-route, R-settle). The `remove_document` and settle roots were not walked to
    the end (`twin_c3_family.md`, item 9; sol r1 F1).
    - Go twin: none.
      - Go clears before it enqueues (`document_parse.go:160-188`), and only the worker moves a task to RUNNING
        (`ingestion_task_service.go:290-301`).
      - STOPPED and FAILED rows re-queue in place (`:892-916`).
      - Enrichment rows never gate a re-parse, and the purge deletes them (`forkrun/purge.go:151-160`).
    - The one Go way to a refused re-parse is RC-494.
- **RC-492 (fork Python, pre-existing, Low, SUSPECTED in prod: `rm_chunk` delete_all deletes the images of rows it
  keeps; prod C3-F5 closure, `9fa4b7a93`):**
  - Where (prod): `chunk_api.py:1350-1372` runs `delete_chunk_images` over every row of the document, `compile_kwd`
    rows included. Its row delete then excludes those rows (`must_not exists compile_kwd`).
    - Visual-graph figure entities carry `img_id` (`rag/visual_graph.py:200`), so the kept compile rows may point at
      deleted images.
  - Production status: SUSPECTED, not traced, outside C3-F5's scope.
  - Lab: **D.** Vendored `rm_chunk` is a DELETE route handler (`chunk_api.py:1328`), R-route.
    - Go twin: the opposite. `RemoveChunks` (`chunk.go:1366-1426`) deletes every row of the document, compile rows
      included, and touches no image, so the images leak (RC-495).
    - The re-parse path scans visible non-compile rows (`document_parse.go:950-952`) and leaves compile rows alone.
      But it deletes hidden rows before the scan (see RC-485), so their images leak too (RC-495; sol r1 F3).
- **RC-493 (lab Go, pre-existing, Medium, confirmed in source: the fork reset purges the stores before it deletes the
  task rows):**
  - Where:
    - The PATCH runs `e.guard.Purge()` (`fork_document_update.go:405`), then `resetForkDocument` →
      `resetDocumentTasks` (`:408`).
    - The delete-ingest clear runs `forkGuard.Purge()` (`document_parse.go:459`), then `resetDocumentTasks` (`:465`).
  - Bug: if the row reset fails after the purge, the newest ingestion_task row stays COMPLETED. The displayed status is
    then COMPLETED over an emptied fork index. The failure cases:
    - a DB error;
    - a COMPLETED row whose run log does not settle (`:543-549`);
    - the 8-round bound (`:562`);
    - a lost lease.
  - The error reaches the caller, and a PATCH retry re-plans the reset (parser and pipeline are written last,
    `commitReset`). Nothing repairs it without a retry. INFERRED: no sweep flags COMPLETED with an empty ledger
    (`sweepForkPurges` selects FAILED/STOPPED).
  - Lab: **C.** Trigger: a reset failure report, or the next change to the fork reset (the P-RC267 lifecycle purge
    touches `Purge`). Fix shape: delete or settle the rows before `Guard.Purge`, under the same lease.
  - Source: `twin_c3_family.md`, item 1.
- **RC-494 (lab Go, pre-existing, Medium, candidate, provisional (INFERRED: no reconciler found): an ingestion task
  whose broker deliveries run out stays SCHEDULED, RUNNING or STOPPING with no message):**
  - Where:
    - The NATS consumer has `MaxDeliver: 16` (`internal/engine/nats/nats.go:281`). Nacks follow DB or lease-check
      errors (`ingestion_service.go:579-616`). After 16 deliveries the broker stops.
    - `ScheduleCreatedTasks` re-publishes only CREATED rows, and only at startup (`ingestion_task_service.go:998`).
    - A RUNNING row blocks every reset, re-parse and remove (`dao/ingestion_task.go:141-163`;
      `document_parse.go:425-432`).
    - `RequestStop` moves it to STOPPING (`ingestion_task_service.go:415-426`), and only a worker or a redelivery
      finalises STOPPING (`:302-318`). So the document stays stuck.
  - This is the Go-native opposite of RC-482 (c): Go writes nothing when its retries run out.
  - Lab: **C, provisional.** Trigger: a task observed stuck after a broker or DB outage, or a NATS outage drill before go-live. Fix
    shape: a terminal write on the last delivery (`NumDelivered >= MaxDeliver`), or a stale-row reconciler.
  - Source: `twin_c3_family.md`, items 3(c) and 9.
- **RC-495 (lab Go, pre-existing, Low (orphaned objects), confirmed in source: storage-probe swallows and log-only
  removes on Go deletion paths; the Go twins of RC-488 B2):**
  - Where:
    - `MinioStorage.ObjExist` returns false on any stat error (`storage/minio.go:217-235`; S3 `s3base.go:185-197`).
      `Remove` already tolerates a missing object (`minio.go:201-214`), so the guards are redundant.
      - It guards the remove in `deleteDocumentChunkImages` (`document_parse.go:954-959`, upstream-dataset re-parse)
        and in `removeChunkImage` (`chunk.go:2062-2065`, from `UpdateChunk`).
      - A stat error skips the remove, and both return nil: the object leaks.
    - `cleanupFileReferences` (`document_crud.go:655-661`) logs a failed blob remove and reports the document delete
      as successful.
    - Opposite direction: `storeChunkImage` (`chunk.go:1962`) reads a stat error as "no prior image". An append then
      overwrites the old image, and `restoreChunkImage` (`:2030-2033`) removes it on a refused index write.
    - Upload location loops (`document_upload.go:91`, `:419`) pick an occupied key on a stat error, and `Put`
      overwrites it.
    - `RemoveChunks` delete_all (`chunk.go:1366-1426`) removes no image objects (RC-492's twin).
    - The re-parse deletes hidden (`available_int < 1`) rows through `deleteDocumentGeneratedChunks` (`:488`) before
      the image scan, so their images leak (RC-485).
  - Strict `ObjectExists` is already used on dataset delete, linked-file repair, file folders and the fork purge.
  - Lab: **C, Low.** Trigger: a MinIO error drill, or go-live of upstream-dataset re-parse, chunk-image edits, chunk
    delete-all or document delete with KB-owned files. Fix shape: drop the `ObjExist` guards (or use `ObjectExists`),
    and return the blob-remove error or record the orphan.
  - Source: `twin_c3f5_class.md`, rows B2 and RM.
- **RC-496 (fork Python, pre-existing, Low (leaked images), confirmed in source by reading, not reproduced: the
  `delete_chunk_images` scan stops at the first page that has no image fields; relayed by prod from its C3-F5 U3
  work on 2026-12-05):**
  - Where (prod): `QdrantConnection.get_fields` (`rag/utils/qdrant_conn.py:2094-2116` on `c3f5/guarded-deletes`)
    leaves out a hit whose
    `img_id` and `display_img_id` are both absent or None; empty strings survive. The scan loop in
    `delete_chunk_images` (`document_service.py:868-885` on the branch) ends on `if not fields: break` (`:881-882`).
    A full page of 1000 image-free chunks therefore ends the scan, so images on later pages leak while the call
    reports success. On the branch one loop scans the text, generation vision and legacy vision collections, so the
    stop affects all three. The stop rule predates U3: before it (`8da920188^`) the text and vision loops were
    separate, each with the same break (sol r1 F3).
  - Fix shape (prod): stop on an empty raw page, not an empty projection.
  - Production status: open, not in C3-F5.
  - Lab: **D.**
    - Vendored: the same code (`vendor/rag/utils/qdrant_conn.py:1981-2003`; scan loops at
      `vendor/api/db/services/document_service.py:791-825`). Its callers are `reset_document_for_reparse` (R-route),
      `rm_chunk` (route), `_purge_document_chunks` (R-settle) and `cleanup_partial_document_index` (replaced in index
      mode). All four are not reached: `twin_c3f5_class.md`, "Vendored call chains", and RC-485.
    - Go twin: none.
      - The non-fork clear stops on an empty raw page (`document_parse.go:945`) or on `Total` (`:963`). Its request
        has no text or vector query, so the Qdrant `ChunkStore.Search` routes it to `list`
        (`qdrant/chunkstore_search.go:266-268`, `:333-369`), which makes every point a row (sol r1 F1, F2).
      - The fork purge reads text image refs in one `Search` with no projection stop (`forkrun/purge.go:255-271`).
        On fork datasets that `Search` is `qdrant.DocEngine.Search` (`docengine.go:351-417`), which follows the
        scroll cursor and appends one row per point (sol r1 F4). It reads vision ids through a cursor scroll that
        ends on `next_page_offset == nil` (`qdrant/vision_lifecycle.go:31-59`, `:155-176`).
  - Review: sol r1 APPROVE WITH CHANGES, F1-F4 applied (`audits/register_c3_relay_20261205/rc496_sol_r1.md`).
- **RC-497 (lab Go test, pre-existing, Low (an all-tags compile break, no runtime effect), confirmed by compile: the
  e2e test calls the store constructors without their `ctx` argument; found 2026-12-06 in P-RC267 U2's all-tags
  check):**
  - Where (lab): `internal/ingestion/task/pipeline_e2e_test.go:75,99` calls `elasticsearch.NewEngine` and
    `infinity.NewEngine` without the new leading `ctx`. A compile with `-tags …,e2e` fails on it. It fails at base
    `b20d77cfc` too, so it predates P-RC267.
  - Production status: none (lab-only Go test).
  - Lab: **C.** It is a test-only compile break in the `e2e` tier, which CI does not run here. Fix it when the e2e
    tier is next touched, or in any unit whose all-tags check names it.
- **RC-498 (fork Python, lab-reached, pre-existing, Low (stale member stamps; ranking unaffected), confirmed in source
  by reading, not reproduced: a vision-collection error in the remint GC, after the text index's stale GROUP points
  were deleted, loses the removed set, so the ex-members' stamps are never cleared; relayed by prod from its C3-F5 U4
  work on 2026-12-06):**
  - Where (vendored, lab lines; the order is the same in prod):
    - `gc_stale_group_points` (`vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1855-1912`) loops over
      the text index and then the dataset's vision collection (`:1884`).
    - It deletes the text index's stale GROUP points and adds their gids to `removed` (`:1906-1910`) before it touches
      the vision collection.
    - A vision `index_exist`, `search` or `delete` that raises propagates. In prod, `search` checks existence strictly
      at `qdrant_conn.py:1626`; in the lab the Go gateway can also refuse.
    - `removed` is lost with the exception, so `gc_stale_member_stamps` (`:1915`; `task_handler.py:895`) never runs
      for the text-deleted gids.
    - A retry finds no stale GROUP points in the text index any more, so it never recovers those gids.
  - Effect: ex-member chunks keep stale `artifact_group_id`/`artifact_group_ord` stamps. Ranking stays correct through
    the §6-3a fetch-miss collapse (docstring at `:1916-1923`), so the stamp is referential debris. This is wider than
    the remaining risk prod recorded for its R2-4 work ("F48 after a failed search").
  - Production status: open, not in C3-F5. Prod's U4 change `probe_group_gc_indexes` takes both GC probes before the
    first GROUP delete, which narrows the probe half only.
  - Lab: **C.**
    - Reached: canonical enrich mode `canonical_enrich.py:992` → `TaskHandler._run_artifact_enrichment` →
      `task_handler.py:889` (`gc_stale_group_points`), unmodified apart from the stats wrapper (`canonical_enrich.py:861-864`).
    - Not A: no live output is deleted and no ranking changes. It is distinct from RC-489 (an empty load drives a
      full GROUP delete) and RC-473 (the storage GC).
    - P-RC267 note: until the vision name carries the run's generation (P-RC267 U3/U4), a gateway refusal of a
      mismatched vision name is one trigger.
- **RC-499 (fork Python, pre-existing, Low (retained page history), confirmed in source by prod, not reproduced: in the
  wiki incremental run a failed page-history delete is only logged and the run still commits the map; relayed by prod
  from its C3-F5 U4 work on 2026-12-06):**
  - Where (prod): `_wiki_delete_deleted_doc_state` (`rag/svr/task_executor_refactor/dataset_wiki_generator.py` on
    `c3f5/guarded-deletes`). A failed `FileCommitService.delete_page_history` (MySQL) is logged, and the run reaches
    the map commit. The removed pages' version history stays.
  - Production status: open, not in C3-F5.
  - Lab: **C** (`audits/register_c3f5_u4_relay_20261206/wiki_twin.md`).
    - Vendored: not reached. `_wiki_delete_deleted_doc_state` is called only from `run_wiki_incremental`, which is
      reached only through `TaskHandler.handle` → `handle_task` → the `task_executor` worker loop. No canonical mode
      calls `handle`, and the module sits in the manifest's `dynamic_import_files` only.
    - Go twin: the Go wiki port removes a deleted document's pages without the swallow (`knowledge_compile/consumer.go:714-730`;
      `writer.go:158-171` deletes engine rows only). But `FileCommitService` (`internal/service/file/file_commit.go`)
      has no page-history delete at all. So in Go the removed pages' history is always retained: the prod defect's
      effect is Go's default.
    - Whether the lab should delete that history (and fail on a delete error) is a parity decision. It is the reason
      for C rather than D.
    - Related, separate: `recordWikiPageCommits` (`writer.go:401-425`) only warns when `RecordPageEdit` fails. That
      is a missed revision, not an orphan.
- **RC-500 (fork Python, pre-existing, Low (inactive orphan rows), confirmed in source by prod (sol r2), not
  reproduced: a partial marker delete in the wiki reset drops the map-state meta while some map-state rows survive;
  relayed by prod from its C3-F5 U4 work on 2026-12-06):**
  - Where (prod): `_wiki_reset_all_wiki_state` (`dataset_wiki_generator.py` on `c3f5/guarded-deletes`, marker split
    at `:694-708`). The marker delete can fail partway, dropping `wiki_map_state_meta` while some `wiki_map_state` rows
    survive.
    - The retry's full build is correct.
    - The surviving rows stay as inactive orphans, because the next commit has no previous generation to clean.
    - The older single bulk delete had the same state.
  - Production status: open, not in C3-F5.
  - Lab: **D** (`audits/register_c3f5_u4_relay_20261206/wiki_twin.md`).
    - Vendored: not reached; the call chain is RC-499's. The vendored reset is the older one-delete form
      (`vendor/…/dataset_wiki_generator.py:646-676`).
    - Go twin: none.
      - Go has no reset-all path and no `wiki_mode_meta` marker.
      - Its full replace (`knowledge_compiler_wiring.go:340-404`) returns the stale-delete error (`:372-376`) and
        clears the active states with one `DeleteChunks` (`:378-381`) before any put (`:384`).
      - Go keeps one state row per document (`knowledge_compile/wiki_map_store.go:35,85`), so no meta row exists to
        outlive its pages.
- **RC-501 (fork/upstream Python store layer, pre-existing, High on Infinity (the artifact GC deletes referenced
  images), confirmed first-hand by prod's sol F2: Infinity `search` swallows every `get_table` error and returns an
  empty, complete-looking result; relayed by prod from its C3-F5 U6 work on 2026-12-06):**
  - Where (prod): `rag/utils/infinity_conn.py:205-215` returns `(DataFrame(), 0)` on any `get_table` error. The
    artifact GC's text scan reads that as complete, so `--apply` deletes every text-referenced image older than
    `min_age`. Prod's store is Qdrant.
  - Production status: open, not in C3-F5.
  - Prod fixed in U6 (`5013a4380`, not merged), for the Go twin check:
    - F30 (`storage_artifact_gc.py`):
      - a strict vision probe, with the scan `except` removed;
      - `_page_img_ids` raises at `ARTIFACT_GC_MAX_PAGES`;
      - the scan ends on an empty `get_doc_ids` page, not an empty projection. Graph rows carry no `doc_id` or image,
        so a full page of them used to end it.
    - F84 (`iter_refs`): a strict probe, and `main` refuses a non-Qdrant engine.
  - Note (not a defect): the GC cap is now raise-only, so a dataset with more than 1,000,000 rows in one index cannot
    be GC'd.
  - Lab: **C** (`audits/register_c3f5_u4_relay_20261206/u6_store_twin.md`, E1).
    - Vendored: not reached. The sidecar builds `InfinityConnection` only when `DOC_ENGINE=infinity`
      (`vendor/common/settings.py:172,436`), and every canonical mode overwrites `settings.docStoreConn` with the
      gateway connection (`canonical_enrich.py:972`, `canonical_index.py:929`, and the other modes). The GC script is
      not vendored (RC-473).
    - Go twin: `internal/engine/infinity/chunk.go:1167-1180` skips every non-transport `GetTable` error (`continue`;
      `isConnectionLevelError` matches transport markers only). A search over only such tables returns an empty
      result and no error (`:1515-1521`).
    - No Go reference-set GC consumes it; the one deleting consumer found, `replaceDirtyWikiProducts`, then deletes
      nothing. Infinity is not the lab store.
    - The Go guard is C, due if Infinity goes live.
- **RC-502 (fork/upstream Python store layer, pre-existing, Medium, SUSPECTED by prod's sol F3: ES and OpenSearch
  `search` check `timed_out` but never `_shards.failed`, so a partial response reads as complete; relayed by prod on
  2026-12-06):**
  - Where (prod): `rag/utils/es_conn.py:329-336`. A partial response can shorten the artifact GC's reference list.
  - Production status: open, suspected, not in C3-F5.
  - Lab: **C** (`u6_store_twin.md`, E2).
    - Vendored: not reached (RC-501's evidence; OpenSearch only with `DOC_ENGINE=opensearch`).
    - Go twin: `internal/engine/elasticsearch/chunk.go` `searchOneIndex` (`:1759-1801`) and its search-after path read
      neither `timed_out` nor `_shards`; `timed_out` appears only at `:1189`, the delete-by-query. Go has no OpenSearch
      engine.
    - ES is not the lab store. Due if ES goes live.
- **RC-503 (fork Python store layer, pre-existing, Low, SUSPECTED by prod: Qdrant offset paging with an empty
  `OrderByExpr` re-scrolls and slices on every page, so a delete between two page calls shifts rows and one live row
  is skipped; relayed by prod on 2026-12-06):**
  - Where (prod): `rag/utils/qdrant_conn.py:1772`, `:1791`, `:1802`, `:534-536`. In the artifact GC a skipped live
    row's image becomes an orphan candidate once it is older than `min_age`.
  - Production status: open, suspected, not in C3-F5.
  - Lab: **C** (settled 2026-12-06; was C, provisional; `u6_store_twin.md`, E3, and
    `audits/register_c3f5_u4_relay_20261206/rc503_offset_callers.md`).
    - **Settlement (2026-12-06):** every live engine `Search` loop with `Offset > 0` is listed in
      `rc503_offset_callers.md`.
      - A plain listing reaches `ChunkStore.list` only for upstream (no fork-profile) datasets. The router
        (`engine/fork_qdrant_router.go:257-272`, `surfaceOfScope` at `:221-238`) sends fork-profile scopes to the
        bounded engine, which pages by cursor; the lead read these lines.
      - No loop deletes or updates the rows it read and then advances the offset. The mutating loops collect first
        and mutate after the last page, or re-read at offset 0.
      - A skip therefore needs a concurrent delete, reparse or availability flip on the same filter. It costs a leak,
        stale wiki or nav state, or a retryable miss; never a deleted live row. That is C.
      - Residual, inferred and not read:
        - that compile paths run on upstream-kind datasets;
        - that the structure merge runs under the per-dataset write lock (`consumer.go:1728`);
        - that no document lock stops a concurrent reparse on upstream-kind datasets.

        If one of these fails, the class is re-checked.
    - Vendored, reached: the canonical enrich callers page by offset with an empty `OrderByExpr`:
      - `gc_stale_group_points` (`artifact_enrichment.py:1889-1906`);
      - `load_ordered_chunks_for_enrichment` (`:170-197`);
      - `gc_stale_member_stamps` (`:1948-1964`).

      The mechanism is in `vendor/rag/utils/qdrant_conn.py:1671-1672` (a scroll per call) and `:1701-1702` (an
      offset slice).
    - A skip there costs a stale group or a missed member, never a deleted live row.
    - The same-document removals that would shift rows are excluded by the `forkrun_<doc_id>` run lease
      (`forkrun/lease.go:24-39`, taken by enrichment, purge and parse). Availability toggles were not traced against
      it; they are RC-430's lab residual.
    - Go twins:
      - `qdrant.DocEngine.Search` (`docengine.go:351-417`) refuses every multi-key filter. The offset callers found
        use such filters, so they get an error, not a skip.
      - The upstream `ChunkStore.list` (`chunkstore_search.go:333-369`) scrolls `offset+limit` from the start per
        call and windows the rows. **Open:** its live callers with `Offset > 0` have not been listed. If one pages and
        acts on the rows, this becomes A. That is why the class is provisional.
- **RC-504 (upstream Python storage, pre-existing, prod-unreached (prod storage is plain MinIO), confirmed by prod's
  probe: Azure SPN `obj_exist` always returns False; relayed by prod from its C3-F5 U5s storage survey on
  2026-12-06, `plan_c3f5_input_storage_survey.md`):**
  - Where (prod): `rag/utils/azure_spn_conn.py:103-110` calls `self.conn.get_blob_client`. `conn` is a filedatalake
    `FileSystemClient`, which has no such method (probed: `hasattr` is False on azure-storage-file-datalake 12.16.0).
    The `AttributeError` is logged and False returned.
  - Consequences:
    - `_delete_image_objects` (`document_service.py:130`) never removes;
    - the thumbnail removal (`:833`) never runs;
    - `FileService._remove_verified` (`file_service.py:550-561`) always certifies the removal;
    - `blob_exists` reports every image missing.
  - Production status: open, not reached (`STORAGE_IMPL` is unset in every live process).
  - Lab: **D** (`audits/register_c3f5_u4_relay_20261206/u5s_storage_twin.md`, S1).
    - The Azure branch is built only by `init_settings()` with `STORAGE_IMPL=AZURE_SPN` (`vendor/common/settings.py:498-499`).
      No canonical mode calls `init_settings()`, and no lab env sets the variable.
    - Go has no Azure backend (`internal/storage/storage_factory.go:72-83`).
- **RC-505 (upstream Python storage, pre-existing, prod-unreached, confirmed by prod: encrypted storage falls back to
  plain storage when its init raises; relayed 2026-12-06):**
  - Where (prod): `common/settings.py:524-526` logs the error and continues with unencrypted storage.
  - Production status: open, not reached (`RAGFLOW_CRYPTO_ENABLED` is unset).
  - Lab: **D** (S2). The fallback is inside `init_settings()` (`vendor/common/settings.py:516-526`), and no lab env
    sets the flag. Go has no encrypted storage.
- **RC-506 (fork Python operator script, pre-existing, confirmed by prod: `audit_vision_image_refs.py` calls
  `obj_exist(bucket=, filename=)`; on every backend but MinIO and GCS the TypeError reads as "missing" and `--requeue`
  purges; relayed 2026-12-06):**
  - Where (prod): `scripts/audit_vision_image_refs.py:108`.
  - Production status: open; the prod store is MinIO, which accepts the keyword. Deferred to prod U5/U6b.
  - Lab: **D** (S3). The vendored copy (call at `:100`) is listed only by `vendor_tool.py:26` and
    `test_vendor.py:594`. No canonical or Go caller.
- **RC-507 (upstream Python storage, plus a Go twin of the wider shape, pre-existing, confirmed in source; Python part
  relayed by prod from its U5s survey on 2026-12-06, Go part found by the lab twin check the same day):**
  - **Python (prod), the absent-bucket shape:** MinIO `obj_missing` (`rag/utils/minio_conn.py:220-230`) reads a
    missing or misnamed bucket as a missing object, because minio-py maps a 404 on a HEAD with an object name to
    `NoSuchKey` (`minio/api.py:377-383`).
    - Every deletion driven by `obj_missing` then purges: invariant 208's backfill B2 and the planned U5 fix.
    - Library note: minio-py's 409 map has a trailing comma (`api.py:389-393`), so a 409 raises `ValueError`, not
      `S3Error`.
    - Production status: open, reached in prod. Prod's U5 (Phase B) plans B2 around it.
  - **Lab, vendored: D** (S4). `obj_missing` has one caller, `vendor/scripts/backfill_vision_structural.py:769`, a
    CLI script that no lab mode runs.
  - **Lab, Go twin: A, provisional** (S4; the lead read the lines on 2026-12-06).
    - The Go shape is wider: `MinioStorage.ObjExist` (`internal/storage/minio.go:217-236`) returns false for a missing
      bucket **and for any stat error** (transport, timeout, auth), so a store blip reads as "absent". Two live
      routes act on that answer:
      - **Upload** (`service/document/document_upload.go:89-95`, and the same at `:417-423`) probes for a free
        storage path with `ObjExist`. A stat error marks an occupied path free, and `Put` overwrites the object
        stored there, which is another document's source.
      - **Chunk images** (`service/chunk/chunk.go:1962-1973`):
        - In append mode a stat error marks the existing image absent, so `Put` replaces it instead of merging, and
          the prior bytes are not kept.
        - If the index write is then refused, `restoreChunkImage` (`:2027-2033`) sees `prior.existed == false` and
          removes the object.
        - The contract comment at `:1942-1944` already names the hazard ("a backend that answers false on a stat
          error records an existing object as absent").
    - **Smaller:**
      - `Remove` (`minio.go:201-214`) returns nil on `NoSuchBucket`, so a purge against a misnamed bucket
        (`forkrun/purge.go:118-122`) closes with the object left behind: a leak, and a false success.
      - `ObjectExists`, `ObjectSize` and the lab-data `Stat` read a missing bucket as an absent object, but those
        callers only skip work or fail closed.
    - Why A: it is reached on live upload and chunk routes, it overwrites or deletes live objects, and it reports
      success. Rarity (a store blip) is not a class criterion.
    - Provisional: the trigger chain was read, not executed.
    - Fix route: a Go design that makes the existence probe return an error (`ObjectExists`'s three-state shape is
      already there) and moves both routes to it. That needs its own reviewed unit before go-live.
    - **Lab Go half FIXED on 2026-12-06 and deployed to the lab the same day** (partial close). Binary `4c606ffb`,
      03:07Z; record `audits/rc507_go_fix_20261206/deploy/README.md`. The ledger's P1 batch-budget check passed on
      the lab MinIO: a 1590-chunk reparse cleanup took 1.03 s against the 30 s budget per 1000-`Remove` page.
      - Commits: fix `aa788abe1` on `rc507/go`, merged as `1c6a6d7bd`. Rebase rule L104.
      - Records: `audits/rc507_go_fix_20261206/`. The design r3 took two sol rounds; the diff review r1 answered
        SHIP WITH FIXES, with only F1 (L104 wording) applied and F2-F5 recorded as gaps.
      - The fix:
        - `ObjExist` is deleted from the interface and from every backend.
        - All 8 callers move to `ObjectExists`. The three upload placement loops, the chunk-image store and the
          artifact read now fail closed on a probe error.
        - Restore, remove and the reparse image cleanup now call `Remove` unconditionally, with no probe before it.
        - The pins (`existence_probe_test.go` and others) each kill their mutant.
      - The lead re-ran the package tests for `storage`, `service/document` and `service/chunk` on the merged code
        (rc=0; the merge adds no code beyond `rc507/go`). The implementer ran the remaining checks:
        - unit tests: 169 `ok`;
        - all-tags compile: only RC-497 fails;
        - storage integration against the lab MinIO: green;
        - the LLD 20 binary in `build-u2adm/bin-rc507`.
      - Behaviour changes to name at deploy (design D4):
        - uploads now fail on a probe error, including credentials without list permission;
        - C3 and P1 now return `Remove` errors, which adds a trigger for RC-511.
    - **Still open (C, provisional;** the rest of the `PurgeDocument` body, `purge.go:78-150`, was not read; the
      twin file marks it INFERRED**):**
      - `MinioStorage.Remove` returns nil on `NoSuchBucket`, so a purge against a misnamed bucket closes with the
        object left behind: a leak and a false success. That needs a misconfigured bucket name.
      - `ObjectSize` and the lab-data `Stat` read a missing bucket as an absent object.

      Changing `Remove` touches every remover (L44), so it is its own unit.
- **RC-508 (upstream Python storage, pre-existing, reached in prod, frequency UNMEASURED, confirmed in source by prod:
  the upload and move placement probes read a store error as "free" and overwrite the object at that key; relayed
  by prod on 2026-12-06 in answer to RC-507's Go twin):**
  - Where (prod, main tree):
    - `RAGFlowMinio.obj_exist` (`rag/utils/minio_conn.py:202-216`) returns False on any non-`S3Error` exception and
      on a missing bucket. It returns None (falsy) for any other `S3Error` code.
    - Placement loops that take the first falsy location and then write there:
      - upload: `api/apps/restful_apis/document_api.py:697-699`, then `put`;
      - `FileService.upload_document`: `api/db/services/file_service.py:1143-1149`, then `put`;
      - file move: `api/apps/services/file_api_service.py:697-701`, then `STORAGE_IMPL.move`.
    - So a transient stat error plus an occupied key overwrites the object there, which can be another document's
      source.
    - The duplicate path (`file_service.py:635`) is partly mitigated by `DocumentService.key_named_by_other_document`.
  - Production status: open. It is an input to prod's C3-F5 U5 (B2): the strict-storage seam must cover these
    placement probes, not only the delete sites.
  - Lab: **D for the vendored routes**: Go serves the upload, file and move routes, and no canonical mode reaches them.
    - The Go twin was RC-507's Go half (A, provisional): `document_upload.go:91,419` had the same placement loop.
      It was FIXED in the lab on 2026-12-06, not deployed (merge `1c6a6d7bd`): the placement loops now use
      `ObjectExists` and fail closed. `ObjExist` is deleted.
    - The former Go `ObjExist` callers (`service/document/document_upload.go`, `document_artifact.go`,
      `document_parse.go`, `service/chunk/chunk.go`) included no file-move probe. The Go file-folder placement
      (`file_folder.go` `folderObjectKey`) already used `ObjectExists`.
- **RC-509 (fork Python, pre-existing, severity open, SUSPECTED and not traced in prod: two post-chunking loaders keep
  the swallowing `index_exist` probe outside C3-F5's enumeration; relayed by prod on 2026-12-06 with its C3-F5
  Phase A notice (HEAD `275746b85`, unmerged)):**
  - Where (prod): `rag/svr/task_executor_refactor/chunk_post_processor.py:681` (`load_chunks_with_vec`) and `:793`
    (`rechunk_doc_by_tree`). On a failed probe either returns or acts as if the index were absent (RC-458's shape).
    The consequence for the tree rechunk was not traced.
  - Production status: open, suspected. It goes into prod's C3-F5b enumeration questions.
  - Lab: **D.**
    - Vendored (`vendor/…/chunk_post_processor.py:681,793`): reached only through `run_document_structure_compile`
      → `run_document_post_chunking_if_last` → `TaskHandler._run_standard_chunking_impl`
      (`task_handler.py:1017,1131`). No canonical mode calls that method: index calls `_build_toc`, enrich calls
      `_run_artifact_enrichment`, vg calls `_run_visual_graph`.
    - Go twin: the engine's existence probe is `ChunkStoreExists(ctx, …) (bool, error)` (`engine/engine.go:57`), and
      Qdrant's `CollectionExists` is strict (`audits/register_c3_relay_20261205/twin_c3f5_class.md`, "Go twin").
- **RC-510 (lab Go, pre-existing, severity open, confirmed in source by reading, not reproduced: the document metadata
  existence probe reads a lookup failure as "absent", so the replacement-lease check is skipped; found by the lab
  while answering prod's C3-F5 class twin request on 2026-12-06):**
  - Where (lab): `service/document/metadata_lock.go:115-122` `documentMetadataExists` returns false on a
    `SearchMetadata` error (logged: "treating as absent"). Its two callers guard a write with
    `documentMetadataExists(...) && !replacementLeaseValid(...) → ErrMetadataLeaseLost`:
    - `document_metadata.go:65`, followed by `UpdateMetadata`;
    - `:552`, followed by `DeleteDocumentAllMetadata` and `SetDocumentMetadata`.

    So a lookup error skips the lease check, and a writer whose lease lapsed rewrites or replaces the record.
  - The comment cites the fork's update path, which inserts on a failed lookup. That parity covers the insert, not
    skipping the lease guard.
  - Production status: none (Go).
  - Lab: **C, provisional.** It is reached on live metadata routes, but it needs a lost replacement lease and a
    metadata-store lookup error together. Whether a lapsed writer can then clobber a newer record (rather than only
    rewrite its own) was not traced, so the class is provisional.
  - **Settled 2026-12-06 (lead trace, by reading, nothing executed): yes, it can clobber a newer record.** Trace:
    `audits/rc507_go_fix_20261206/rc510_trace.md` (branch `rc507/go`).
    - The lock is fail-open, and `SetDocumentMetadata` is a full overwrite (`doc_state.go:89-91`).
    - So a writer without a lease, whose existence lookup fails, replaces a record that the lease holder wrote after
      this writer's read.
    - `replaceDocumentMetadata` deletes that record and re-inserts it.
    - The loss is metadata only.
  - Class **C** (no longer provisional). It is **folded into the RC-507 Go unit** (design r2 D5): the same defect
    class, fixed and pinned together.
  - **Lab FIXED on 2026-12-06, not deployed** (fix `aa788abe1`, merged as `1c6a6d7bd`; L104).
    - `documentMetadataExists` returns `(bool, error)`. `SetDocumentMetadata` and `replaceDocumentMetadata` return
      the lookup error before the record write it guards (pins P-M1e and P-M2e).
    - Accepted window (design r3, R2-1, pin P-M3e): a failure of the second lookup, after the delete in
      `replaceDocumentMetadata` or `patchDocumentMetadata`, leaves the record deleted until the request is retried.
    - Ingestion logs the error and drops that run's metadata write.
- **RC-511 (lab Go, pre-existing, severity open, confirmed in source by reading, not reproduced: a failed parse
  cleanup loses the document's knowledge-product deletion event on retry; found by the RC-507 design review, sol r1
  F1, 2026-12-06):**
  - Where (lab): `service/document/document_parse.go:459-499` `clearParseResults`, in this order:
    1. it purges fork output, resets tasks and clears counters;
    2. it reads the routing `variants` and `taskTypes` from the generated rows (`documentKnowledgeCompileTypes`,
       `:484`);
    3. it deletes those rows (`deleteDocumentGeneratedChunks`, `:488`);
    4. it runs `deleteDocumentChunkImages` (`:491`) and `deleteSourceChunks` (`:494`), then `PublishDeleted`
       (`:503`).
  - Any error in step 4 (a `Search` or `Remove` error) returns. A retry finds no generated rows, so `variants` is
    empty and the function logs "skip document cleanup event" and returns before `PublishDeleted` (`:496-498`).
  - Effect: the cleanup event for the document's compiled knowledge products (wiki and structure) is never
    published, so products derived from the old parse can stay. This is INFERRED from the event's purpose; its
    consumer was not read.
  - Reach: `StartParseDocuments` (reparse), and the delete-only `Ingest` path (`document_ingest.go:226`).
  - Production status: none (Go).
  - Lab: **C, provisional**. It needs a storage or engine error mid-cleanup, and the loss is stale derived products.
    It stays provisional until the event consumer is read.
  - Fix direction: not designed. Options are to publish before the deletes, or to carry `variants` across a retry.
  - Trigger widened (2026-12-06, RC-507 merge `1c6a6d7bd`): `deleteDocumentChunkImages` now returns any `Remove`
    error. Before, its probe read a storage fault as "absent" and skipped the image. This includes an expired 30 s
    batch context. So step 4 fails on more storage faults than before (RC-507 design r3, R2-2).
- **Common facts for RC-512 to RC-520** (fork Python, found 2026-12-06 by prod's RC-472 implementation and its sol
  r1 / astra r1 reviews, relayed; branch `rc472/queue-swap` `f406f5400`, not live; plan
  `aftermath_cleanup_20261204/plan_rc472_queue_tasks_swap.md`). Production status of each: open unless marked
  accepted; prod line numbers. **Lab, all nine: D, provisional.** The lab's parse and settle paths are Go. The
  vendored `task_service.py` and `document_service.py` are held at older bytes (R2 of
  `audits/revendor_enum_20261205/`), and plan mode runs the vendored `queue_tasks` with `get_tasks` answering None
  and the doc store denied (RC-472's Lab entry), so no row swap, store delete or settle runs in Python. Go twin of
  the swap: none (RC-472). Shared trigger: R2 vendors `task_service.py` at or after `f406f5400`; then re-check plan
  mode's reach per item.
- **RC-512 (fork Python, pre-existing, candidate: the image objects of stale chunks removed by the rerun's id delete
  are never deleted; prod RC-472 sol r1 #10):** on success and on failure, the chunks deleted by id leave their image
  objects. Lab: D, provisional (common facts). Go: `PurgeDocument` removes objects through the object inventory.
- **RC-513 (fork Python, pre-existing, candidate: `DocumentService.run`'s FAIL guard counts additive task rows; P1
  twin):** the guard (`document_service.py` ~2538) counts rows in [0,1) of every type, so an in-flight enrichment row
  suppresses the document's FAIL stamp. Not changed by RC-472. Lab: D, provisional (common facts; the lab run route
  is Go).
- **RC-514 (fork Python, pre-existing, candidate: a document disabled between the -1 commit and the purge leaves the
  settle set; P7 and the non-VALID extension):** until it is re-enabled it stays FAIL with -1 rows, and reparse
  routes 2 and 3 refuse it. Lab: D, provisional (common facts).
- **RC-515 (fork Python, pre-existing, PostgreSQL/GaussDB only, candidate: two concurrent first parses both insert):**
  an empty locking read locks nothing there. Lab: D (the lab database is MySQL; common facts).
- **RC-516 (fork Python, pre-existing, candidate: VIRTUAL standard-parser documents never settle; code reading
  only):** DONE/FAIL is written only by `_sync_progress`, which the periodic loop skips for VIRTUAL, so a successful
  parse stays RUNNING and -1 rows from a `begin2parse` failure are never purged. Prod has 0 VIRTUAL documents. Lab:
  D, provisional (common facts).
- **RC-517 (fork Python, new with RC-472, narrowed and accepted by prod: the step-5 compensation transaction itself
  fails):** for example on a database outage. The new rows stay at 0 and are never queued, and the document stays
  RUNNING; for VIRTUAL that is permanent (RC-516). Astra adds a possible InnoDB index-level cycle in the VIRTUAL
  compensation (the PK delete against a concurrent `doc_id` locking scan), by static reasoning only. Lab: D,
  provisional (common facts).
- **RC-518 (fork Python, new with RC-472, accepted by prod: the all-reused edge):** a settle tick between the swap's
  commit and the store phase can settle DONE and fire the hooks; a later store failure flips the document to FAIL
  and purges. Lab: D, provisional (common facts; Go has no reuse).
- **RC-519 (fork Python, new with RC-472, MySQL only, astra, not verified live: two first parses can deadlock on the
  gap insert):** the victim's swap rolls back, and its guarded stamp sees the winner's committed rows and does not
  stamp. Lab: D, provisional (common facts).
- **RC-520 (fork Python, pre-existing, retained by prod as Decision 3: the empty-array path with no prior rows keeps
  its unguarded FAIL write):** a concurrent parse that inserted after the empty read can be FAIL-stamped. Lab: D,
  provisional (common facts).
- **RC-521 (fork tests, pre-existing, Low, candidate, test-only: `test_doc_sdk_routes_unit.py` fails 10 of 15 run
  alone; found 2026-12-06 by the prod session during the RC-472 gate, relayed):**
  - Where: `test/testcases/test_http_api/test_file_management_within_dataset/test_doc_sdk_routes_unit.py`. With
    `--noconftest` it fails 10 and passes 5, with identical ids on prod main `11e333e46` and the rc472 worktree, for
    example `TestDocRoutesUnit::test_download_and_download_doc_errors`, `test_download_mimetype_from_filename` and
    `test_legacy_chunks_parse_uses_dataset_ow…`. Without `--noconftest` the file exits at conftest on
    `ZHIPU_AI_API_KEY must be set`. The prod gate does not run the file. Not caused by RC-472. Mechanism not located.
  - Production status: open, candidate, test only.
  - Lab: **D, provisional.** The file is not vendored (`vision_sidecar/manifest.json` has no entry), and the lab
    serves document routes from Go. The finding is a stale Python unit test, not a route behaviour, so there is no
    Go twin to check. Trigger: a mechanism that turns out to be a route defect rather than test drift.
- **RC-458 (upstream Python store layer, pre-existing, severity open, candidate: `index_exist` turns a store error
  into False, so an outage looks like "no index"; a lead from the r2 reviews of prod's RC-443 plan, prod r3
  `ff1da2bed`, relayed; lines read in prod):**
  - Where (prod):
    - `TaskHandler._load_chunks_for_doc` returns before either query when `settings.docStoreConn.index_exist(...)` is
      False (`task_handler.py:1240-1242`).
    - Qdrant, the prod store: `rag/utils/qdrant_conn.py:1408-1413` logs the exception and returns False. Its
      `search` builds `existing_indexes` from `index_exist` and returns an empty response when none exists
      (`:1614-1627`).
    - ES: `common/doc_store/es_conn_base.py:216-229` (retries on a timeout, then False).
    - Infinity: `infinity_conn_base.py:708-722`, cited by sol and not read here.
  - Effect: during a store outage the loader, and any `search` caller, cannot tell the outage from an absent index.
    Even with RC-443's `raise_errors=True`, a skill run ends at progress 1.0 with "no doc summaries produced".
  - Production status: open, candidate. Not fixed in RC-443, which records it as remaining risk for the operator.
    The fix needs a store-layer contract: `index_exist` raises on error, or answers in three states. sol rated it
    BLOCKER for RC-443; Neon rated it CHANGE and out of scope.
  - Lab: **C** (the operator confirmed C, 2026-12-05; on 2026-12-04 the vendored-Python trace below had moved it from
    UNSETTLED to C, provisional), three halves.
    - Go store: no twin at the probe. The Qdrant `CollectionExists` returns transport errors, and treats an answer
      with no `exists` flag as an error (`internal/engine/qdrant/vision.go:39-50`). `ChunkStore` and `DocEngine`
      pass the error through (`qdrant/chunkstore.go:210-216`, `qdrant/docengine.go:122-128`, whose comment names
      this Python behaviour), and so does the router (`fork_qdrant_router.go:208-217`). The callers in
      `user_delete`, `purge`, `wiki_map_store`, `memory_message_service`, `skill_search`, `document_dataset_update`,
      `document_parse` and `handler/dataset` check the error.
    - Go residual, C, Low: the skill indexer drops the probe error. `ReindexAll` (`internal/service/skill_indexer.go:465`,
      `exists, _ :=`, any engine; reached from `handler/skill_search.go:237`) treats an error as "absent", skips the
      drop and goes on to create the index. `:182`, `:271` and `:920` drop or only log the error, but are gated to
      Infinity, which the lab does not run.
      - Widened 2026-12-05 (`audits/register_c3_relay_20261205/twin_c3f5_class.md`, row F2):
        - `ReindexAll` only warns on a failed drop (`:467-469`);
        - `deleteSkillByName` swallows every delete error at Debug (`:404-406`), and its callers (`:194`, `:303`,
          `:419`) only log;
        - `:927-929` only warns (Infinity branch);
        - `skill_space.go:251` and `:607` only log; `:284` logs and returns the error (sol r1 F6).
        - Provisional (INFERRED): the feature cannot write on the lab's Qdrant, because `IndexDocument` and
          `DeleteDocument` are unsupported there (`qdrant/docengine.go:88-93`).
        - Trigger for this Go residual: the skill index is enabled for a go-live dataset, or the next change to
          `skill_indexer.go`.
  - **The guarded-delete class (prod C3-F5) is RC-488**, with the same root as this entry's `index_exist` half. Its
    lab-reached GC loss is RC-489 (A, provisional).
    - Vendored Python, reached: **C, provisional.**
      - The answer mode installs the vendored `QdrantConnection` through the Go gateway
        (`canonical_answer.py:340-346`). The abstain, enrich and index modes do the same (`canonical_abstain.py:321`,
        `canonical_enrich.py:972`, `canonical_index.py:929`); their call paths were not traced.
      - The answer path reads document metadata with `get_flatted_meta_by_kbs` (S27) and
        `get_metadata_for_documents` (S28). Both are recorded gateway shapes (`internal/forkquery/shapes.go:38-43`),
        and the doc-meta readers send the existence probe first (`gateway.go:165-174`).
      - The vendored `index_exist` has the same swallow (`vendor/rag/utils/qdrant_conn.py:1320-1325`). The gateway
        relays `GET /exists` to Qdrant (`gateway.go:193-197`), so a Qdrant outage reaches it as an exception and it
        answers False. A gateway refusal does the same.
      - `get_flatted_meta_by_kbs` then skips the tenant (`vendor/api/db/services/doc_metadata_service.py:941-942`,
        `continue`). The answer turn proceeds with "no metadata" instead of failing. The S26 by-id read
        (`get_document_metadata_or_raise`, `:887-912`) does not probe, and raises on a store error.
      - Trigger: prod's store-layer contract fix, taken at the re-vendor; or a lab outage drill. The loader itself
        is not reached (RC-457).
  - Contract decision 2026-12-05 (operator): RC-464 option (a), a strict probe inside `QdrantConnection.search`
    only; `index_exist` keeps its swallow, so the S27 `get_flatted_meta_by_kbs` skip above is not closed by it
    (RC-472's reorder is a separate prod unit, see RC-464).
    Prod fix pending (RC-464 entry). At the re-vendor, re-check this half: a backend failure on the answer
    gateway's `search` then raises instead of returning empty.
- **RC-455 (fork Python, pre-existing, severity open, candidate: the tree-template build swallows every exception,
  including RAPTOR's `max_errors` abort; a lead from the prod session's RC-443 plan r2, prod `4e4bdce99`, relayed;
  lines read in prod):**
  - Where: prod `rag/flow/compiler/compiler.py:455-457` and `rag/svr/task_executor_refactor/chunk_post_processor.py:1033`
    catch `Exception` around the tree build (`max_errors=3`), log it and `continue`.
  - Effect: the template tree is missing for that document, and neither a progress message nor the task status
    reports it.
  - Production status: open, candidate; not in RC-443's unit.
  - Lab: **D**. `canonical_plan.py:414-418` refuses `structure_compile` whenever template groups are configured. The
    flow compiler (`rag/flow/compiler/`) is not reached by any canonical mode. The vendored copies differ from prod's
    HEAD and take the fix at the re-vendor.
- **RC-456 (fork Python, pre-existing, severity open, candidate: inline post-chunking RAPTOR swallows its abort and
  the base parse finishes at 1.0; same relay):**
  - Where: prod `chunk_post_processor.py:1276-1280` (`_maybe_run_raptor`) catches `Exception` around
    `handler._run_raptor(…)` and logs "failed to queue per-doc task", a misleading label for a failed build.
  - Effect: a document configured for RAPTOR ends DONE without its summary layer, and nothing reports it.
  - Production status: open, candidate; not in RC-443's unit.
  - Lab: **D**. `canonical_plan.py:408-412` refuses `raptor` when `parser_config.raptor.do_raptor` is set, or when
    `raptor` is not a dict.
- **RC-457 (fork Python, pre-existing, severity open, candidate: `TaskHandler._load_chunks_for_doc` turns a
  document-store error into "no chunks"; same relay):**
  - Where: prod `task_handler.py:1284-1286` (the primary query) and `:1346-1348` (the recovery query) catch
    `Exception`, log it and `return`, which ends the iteration.
  - Effect: during a store outage, the wiki generator (`dataset_wiki_generator.py:1084`) and the structure compile
    (`chunk_post_processor.py:1184`) see an empty document and go on. RC-443 adds an opt-in `raise_errors` flag for
    the skill path only.
  - Production status: open, candidate; the skill path is covered by RC-443's unit and the other two callers are not.
  - Lab: **D**. No canonical mode reaches the wiki generator (RC-442's lab half), and the structure compile is
    refused (RC-455).
- **RC-454 (prod tests, pre-existing, Low, candidate: three `--noconftest` route unit files fail on stale
  `sys.modules` stubs; found 2026-12-04 by the prod session during RC-442, relayed; not reproduced in the lab):**
  - Where (prod `test/testcases/`):
    - `test_http_api/test_file_management_within_dataset/test_doc_sdk_routes_unit.py`: 10 failed. `api.apps.services`
      is not a package in the stub, and the `document_api_service` stub lacks `reparse_blocked`.
    - `test_web_api/test_agent_app/test_agents_webhook_unit.py`: 17 failed. ImportError `AUTH_JWT` from `api.apps`.
    - `test_web_api/test_canvas_app/test_iteration_runtime_unit.py`: 5 failed. ImportError `gather_settled` from
      `common.misc_utils`.
    - The real modules have these names (`api/apps/__init__.py:101` `AUTH_JWT`, `common/misc_utils.py:361`
      `gather_settled`, `api/apps/services/` a package; read at prod `2330db80c`), so the stubs are stale against the
      code. None of the three files is in the gate; none involves RC-442. Not checked against an older HEAD; not
      bisected.
  - Effect: 32 route tests give false failures; the routes they pin are untested while the stubs are stale.
  - Production status: open, candidate.
  - Lab: **D** (no lab reach). None of the three files is vendored under `vision_sidecar/vendor/test/`, and the
    lab-runtime suite runs only the top-level `vision_sidecar/test_*.py` modules (`vision_sidecar/README.md`,
    "Lab-runtime test suite").
- **RC-453 (prod tests, pre-existing, Low, candidate: three unit tests fail only in a wide sweep, a cross-file order
  or pollution defect; found 2026-12-04 by the prod session, relayed; not reproduced in the lab):**
  - Where: prod `pytest test/unit_test/rag/svr test/unit_test/api/db/services test/unit_test/rag/utils` in
    `ragflow_test` fails:
    - `test_structure_task_anchor_inv230.py::test_end_to_end_first_anchor_deleted_another_enabled_document_remains`
      and `::test_end_to_end_all_anchors_deleted`: ImportError, cannot import `_struct_to_doc_storage_doc` from
      `rag.advanced_rag…` (prod suspects a stubbed module left in `sys.modules`);
    - `test_rc261_lock_lease.py::test_t10_the_renewal_reaches_a_thread_local_token`: LockLeaseLost, could not renew
      the test lock (AttributeError).
  - Each passes in a narrower run (1,572 passed). The same three fail on an unedited HEAD worktree (`aad0a28cf`), so
    the cause predates the RC-442 work. The polluting file is not identified.
  - Effect: a wide sweep reports false failures, which can mask or be mistaken for a real regression.
  - Production status: open, candidate.
  - Lab: **D** (no lab reach). `test_structure_task_anchor_inv230.py` is vendored
    (`vision_sidecar/vendor/test/unit_test/api/db/services/`), `test_rc261_lock_lease.py` is not, and the lab-runtime
    suite runs only the top-level `vision_sidecar/test_*.py` modules, one process per module
    (`vision_sidecar/README.md`, "Lab-runtime test suite"). No shared-process sweep runs the vendored tests.
- **RC-439 (prod tooling, pre-existing, Low, candidate: `scripts/rebase_verify_conflicted.sh` runs pytest in the
  caller's environment, an RC-434 sibling; found 2026-12-04 by the prod session, relayed; code read):**
  - Where: ragflow_p1 `scripts/rebase_verify_conflicted.sh` (read at `1bf27f5e4`). `PYTEST="${PYTEST:-$PYTHON_BIN -m
    pytest}"` (`:22`), with the `python3 -m pytest` fallback (`:26-27`), runs the pinning suites (`$PYTEST -q …` at
    `:70`). The script never unsets the environment.
  - Effect: a caller's `PYTEST_ADDOPTS`, `PYTEST_PLUGINS` or `PYTHONOPTIMIZE` can deselect or hollow out its pins,
    and the script still exits 0. This is the mechanism RC-434 measured; it was not measured on this script.
  - Prod checked `scripts/rebase_functional_check.sh` and found it not affected. It dispatches pytest through
    `docker exec` without `-e` (`:66`, `:204`, `:237`), and `ragflow_test` sets none of the four variables (prod
    read `env`).
  - Production status: **fixed in prod `46fdb3775` (invariant 306), 2026-12-04, relayed.** The script runs the
    invariant-304 line `unset PYTEST_ADDOPTS PYTEST_PLUGINS PYTEST_DISABLE_PLUGIN_AUTOLOAD PYTHONOPTIMIZE` right
    after `set -uo pipefail`. That is before `ROOT_DIR`, the sourced `scripts/lib/rebase_hotspots.sh` and the pytest
    run (now `:74`).
    - Measured at HEAD in `ragflow_test`: `--collect-only`, a partial `--deselect`, an item-dropping
      `PYTEST_PLUGINS` and `PYTHONOPTIMIZE` each printed TARGETED GATE: PASS, with the pins not run or hollow.
      Turning autoload off failed the async probe.
    - Pins C0-C5 and a position pin. Mutants M1-M7 killed.
    - Gate block 306 under all four variables: 7 passed. The full gate (300-306) was not run.
    - Records: prod `docs/develop/audits/aftermath_cleanup_20261204/plan_rc439_targeted_gate_env*.md`.
    
    The word-split `PYTEST` override is left out on purpose: see RC-445.
  - Lab: **D** (no lab reach). The script is not vendored: the vendor allowlist admits only the four named operator
    scripts (`vision_sidecar/test_vendor.py:578-584`), and `vision_sidecar/vendor/scripts/` holds no shell script.
    The lab twin is `forktest.sh`; see RC-434's lab twin check.
- **RC-425 (fork, pre-existing, severity open, candidate: prod DeepDOC drops zero-width combining marks on text-layer
  pages; found 2026-12-04 by the RC-411 enumeration result review, sol F2; code read in prod and widths measured, prod
  output not measured):**
  - Where (ragflow_p1 `56813ae48`, read-only): `__ocr` assigns each char with `Recognizer.find_overlapped`
    (`deepdoc/parser/pdf_parser.py:879`).
    - `overlapped_area` returns 0 when `x1 - x0 == 0` (`deepdoc/vision/recognizer.py:107-123`).
    - An unmatched char goes to `self.lefted_chars` (`:881`, `:886`). Nothing reads that list after it is filled
      (`:1697`), so the char is dropped.
  - Widths: pdfplumber reports every combining mark at width 0 on the lab fixtures. That is 70/70 Thai
    (`rc408_lab/runtime2/rc408_wraps2.pdf`), 25/25 Arabic harakat and 9/9 decomposed Latin (`rc411_enum/run2/`),
    measured in the lab image.
  - Expected effect: these marks are lost on every prod text-layer page that has detect boxes. It is the fork twin
    of the Go RC-418. RC-420 (a Thai paragraph lost on prod's control path) may be related; that is not checked.
  - Production status: open, candidate. Prod confirms it by parsing `rc408_wraps2.pdf` and counting the Thai marks.
    The likely fix is RC-128's open production port (centre-rule `_assign_chars`, `d8bec8312`, `0b75f3e2e` in the
    lab), which keeps every char.
  - Lab: **D**. The vendored sidecar carries RC-128 (`vendor/deepdoc/parser/pdf_parser.py:912`). The fork-profile
    chunk of fixture 2 keeps 70/70 marks (RC-408 runtime check).
- **RC-426 (lab Go, pre-existing, Low, candidate: the Go Qdrant metadata update can resurrect a deleted document's
  metadata point; found 2026-12-04 while checking prod's RMW-resurrection note for the Go connector; code read, not
  reproduced):**
  - Where: `DocEngine.UpdateMetadata` (`internal/engine/qdrant/docengine.go:737`) reads (`getMetadata`), deletes, then
    re-inserts the point with `PUT /points` (`InsertMetadata`, `:690`, `:719`). A document delete that removes the
    metadata point between the read and the insert is undone: the point comes back for a deleted document.
  - The chunk updates are clean. `ChunkStore.UpdateChunks` (`chunkstore_update.go:183`) and `DocEngine.UpdateChunks`
    (`docengine.go:571`) write with key-scoped `set_payload` / payload-by-filter and `PUT /points/vectors`, and none
    of these creates a missing point. This answers prod's question (RC-410 U6, `qdrant_conn.py:1858`): the chunk
    path has no twin.
  - Production status: n/a (Go connector). Prod's whole-point RMW in `conn.update` is its own pre-existing case
    (prod record, RC-410 U6).
  - Lab: class C. Trigger: concurrent metadata edit and document delete in go-live scope, or an orphan metadata point
    observed.
- **RC-427 (fork, pre-existing, Low, candidate: the edit-time vision resync keeps a stale sparse vector when the new
  page text encodes empty; found 2026-12-04 by the prod session's RC-410 U6 review, sol r1 F-10, relayed):**
  - Where (prod): `sync_vision_points_to_chunk` attaches only a non-empty encoding
    (`api/db/services/document_service.py:352-355` in ragflow_p1), and `conn.update` never clears a vector.
    - Ingest stores no sparse vector for an empty encoding (`attach_sparse_vector` pops the field,
      `rag/svr/task_executor.py:1650-1651`). The U6 rebuild does the same (`delete_vectors`).
  - Prod reach: unmeasured, probably near 0. 0 of 1,470 sampled page texts encoded empty.
  - Production status: open, candidate.
  - Lab: **D**. The lab's chunk edit is Go and does no vision resync at all (RC-416). The vendored caller
    (`vendor/api/apps/restful_apis/chunk_api.py:1490`) is not on a canonical-mode path. A lab resync built for
    RC-416 must clear the vector on an empty encoding; RC-416's fix carries that requirement.
- **RC-395 (lab Go, pre-existing, Low, candidate: Go metadata dedupe collapses dicts that Python keeps apart; found
  2026-12-03 by the P-PARSERS T2 sol r1, F3):**
  - Where: `SplitCombinedMetadataValues` (`internal/common/metadata_utils.go:571`, dedupe at `:608` through
    `dedupePythonStr`). The key is `PythonStr`, which sorts map keys (`internal/common/python_str.go:70-80`, per the
    review). The fork's `dedupe_list` keys on `str(item)` in insertion order (`common/metadata_utils.py:343-352`).
  - Effect: `[{"a":1,"b":2},{"b":2,"a":1}]` keeps two items in the fork and one in Go. This applies only to metadata
    list values that hold dicts.
  - Production status: n/a (Go only). Lab: class C. Trigger: P-PARSERS T2's metadata replay (it specifies a
    Python-faithful dedupe; fix this helper in the same unit if it shares the code), or a dict-valued metadata list is
    observed.
- **RC-397 (lab Go, pre-existing, Low, candidate: Go metadata dedupe collapses distinct big integers; found
  2026-12-03 by the P-PARSERS T2 sol r2, F-R2-3):**
  - Where: `PythonStr` (`internal/common/python_str.go`) renders a `json.Number` beyond int64 as a float. The dedupe in
    `SplitCombinedMetadataValues` (`internal/common/metadata_utils.go:608`) therefore keys `9223372036854775808` and
    `9223372036854775809` alike and keeps one of them. The fork's `str(item)` keeps both.
  - Related: the stored record comes back as `float64`/`int64` (`normalizeNumbers`, Qdrant `docengine.go:494-504`).
  - Production status: n/a (Go only). Lab: class C, next to RC-395. Trigger: as RC-395, or a big integer in a
    metadata list is observed.
- **RC-398 (lab Go, pre-existing, Low, candidate: stored metadata floats lose their Python spelling in the dedupe
  key; found 2026-12-03 by the P-PARSERS T2 design r2, X7):**
  - Where: the Qdrant store read returns `float64` for every small number (`normalizeNumbers`, `docengine.go:494-504`),
    so a stored `1.0` renders as `1` in the `PythonStr` dedupe key, where the fork's `str()` gives `1.0`. Values `1`
    and `1.0` in one metadata list therefore collapse in Go and stay apart in the fork.
  - Production status: n/a (Go only). Lab: class C, with RC-395 and RC-397 (T2 `T2_DESIGN.md` §8 X7). Trigger: as
    RC-395.
- **RC-396 (lab Go + sidecar, pre-existing deviation, Low, candidate: the parse-time LiteLLM chat call omits the
  fork's `user` field; found 2026-12-03 by the P-PARSERS T2 sol r1, F9):**
  - Where: the fork's LiteLLM chat path sends `user` from the task's Redis-only `user_id` (`current_llm_user`;
    `rag/llm/chat_model.py:3305-3313`, `rag/svr/task_executor.py:428-431`). The lab's task never carries it. This
    already applies to the TOC lane, and T2 extends it to the chunk extras.
  - Effect: provider-side per-user attribution and rate limiting differ. The stub cannot observe this.
  - Production status: n/a (lab deviation). Lab: class C. Trigger: T3 (cloud egress for parse) decides whether to
    carry it across with a golden or record the deviation.
- **RC-390 (fork + lab vendored, pre-existing, Low, candidate: the non-stream `GptV4.async_chat` reads
  `response.usage.total_tokens` without a guard; found 2026-12-03 by the prod session in code, relayed):**
  - Where: prod `rag/llm/cv_model.py` around `:304`. This is the non-stream sibling of RC-384. With `usage=None`, the
    call raises `AttributeError` after a complete answer.
  - Production status: open, candidate (code reading, not observed). Lab: class C. Trigger: a lab non-stream
    `GptV4`-family image call returns no usage, or RC-369's `cv_model.py` re-vendor (fix it in that unit if prod has
    fixed it by then).
- **RC-391 (fork + lab vendored, pre-existing, Low, candidate: `OllamaCV` yields its token count before the done
  chunk's content, so content on the done chunk is lost; found 2026-12-03 by the prod session, relayed):**
  - Where: `OllamaCV` streaming in `rag/llm/cv_model.py`. The bundle wrappers stop at the first `int` (prod
    `llm_service.py` around `:711` and `:777`).
  - Prod verified the code path with a stub. Whether Ollama sends content on the done chunk is unverified.
  - Production status: open, candidate. Lab: class C. Trigger: a lab or go-live tenant uses an Ollama image model,
    or Ollama is shown to send content on done.
- **RC-392 (fork + lab vendored, pre-existing, Low, candidate: the sync `chat_streamly` twins repeat their last delta
  in the error tail; found 2026-12-03 by the prod session, relayed):**
  - Where: `BaiChuan`, `LocalLLM`, `Mistral` and `GoogleChat` sync `chat_streamly` in `rag/llm/chat_model.py`. This is
    the same defect as RC-369's C6, on paths that no caller reaches (prod reach check).
  - Production status: open, candidate, unreached. Lab: class C. Trigger: a caller of a sync `chat_streamly` twin
    appears, or the next re-vendor of `chat_model.py`.
- **RC-370 (lab Go, pre-existing, Low, candidate: Go Ask disables thinking and drops a reasoning channel the fork keeps;
  found 2026-11-30 by the RC-352 acceptance):**
  - Where: `AskService.run` (`internal/service/ask_service.go:268-273`, upstream `87417d083`) sends `Thinking: false`
    and streams content only, so a model that answers with `reasoning_content` anyway loses it; the fork's `async_ask`
    passes the search's `llm_setting` unchanged (`dialog_service.py:5240-5243`) and its driver yields the reasoning as
    `<think>` text, so the fork Ask final carries the think block. Runtime: `smoke_rc352.py` channel mode, Ask final
    `| a | b |…` without `<think>` (`audits/rc352_deploy_20261130/post_518a61da/result.txt`).
  - Decide: keep the upstream summary-quality choice (record as divergence) or follow the fork. Production status: n/a.
    Lab: open, candidate.
- **RC-371 (lab Go, residuals of RC-352, Low, candidate; found 2026-11-30 by the RC-352 reviews):**
  - The tool stream path recognises only whole `<think>` / `</think>` deltas (`chat_pipeline.go` ChatStreamlyWithTools
    callback); inline tags inside tool-path content stay literal. No production route (tools need a Go
    `ToolCallSession`).
  - `consumeChannelStream` still clears its think state on a literal `</think>` inside reasoning text (tool path puts
    `Reasoning` into the frame's answer), so the rest of that reasoning would show before the end flag. No producer
    seen that writes the tag into reasoning content.
  - The pins test `openAIStreamEvents` but not the OpenAI stream loop itself, and no pin asserts the solo path's TTS
    audio per delta; the RC-352 mutants for those two would survive.
  - The fork's `answer_tail` (RC-209 notices after the streamed body) has no Go OpenAI stream counterpart, and the
    token count is overwritten by the decorated final.
  - Production status: n/a. Lab: open, candidate.
- **RC-372 (lab Go, residuals of RC-356, Low, candidate; found 2026-11-30 by the RC-356 code review r2):**
  - An error final after partial deltas stores nothing (`chat_session.go` stream loop: the store runs on a non-error
    final only); the fork always persists the accumulated turn in `_generate_and_persist`'s `finally`
    (`chat_api.py:1862-1895`).
  - With `quote=false` the reasoning deltas pass the citation filter (markers stripped) while the final, and now the
    stored turn, keeps the think part untouched with its markers. The final's form is fork parity (`decorate_answer`
    leaves the think part as is; pinned by RC-350 "quote off: the think part keeps its marker"); the mismatch with
    the deltas is Go-internal, pre-existing since RC-350.
  - Not pinned: a tool-path final with several think blocks reaching the writer (the fold is pinned at the producer).
  - Production status: n/a. Lab: open, candidate.
- **RC-373 (fork, pre-existing, Low, candidate: a multi-dataset vision search applies the first enabled dataset's
  rescore/oversampling choice to all; found by prod's RC-357 enumeration, relayed 2026-11-30):**
  - Where: `rag/nlp/search.py:536` takes `parser_configs[0]` and uses it at `:616`, so datasets with mixed
    quantization (and the tenant-wide legacy collection) get one setting.
  - Production status: open, candidate. Lab: not checked (vendored sidecar search).
- **RC-374 (lab Go, pre-existing, Low, candidate: the agentic final repeats the answer inside its think block and
  folds a raw inline think block into the thought; found 2026-11-30 by the RC-350 agentic runtime check):**
  - Where: `consumeAgentEvents` streams every assistant turn's content and reasoning as thinking
    (`internal/agentic_rag/agent.go:682`, by design: "everything the loop said ... went out live as thinking"), and
    `Run` then emits the last turn's raw content as the final (`:628`). `agenticFinalAnswer`
    (`agentic_pipeline.go:443`) wraps reasoning + final, so the sent, stored and OpenAI `final_content` answer is
    `<think>T + answer</think>\n\nanswer`. A final that carries inline `<think>T</think>` adds T a second time
    (`audits/rc350_agentic_20261130/run2_think/native_stream_frames.json`).
  - Fork: no agentic route (an upstream Go feature), so there is no fork form to match. Production status: not
    applicable. Lab: open, candidate (observation only, not fixed).
- **RC-375 (fork, pre-existing, Low-Medium, candidate: a failed PageRank store step skips the vision-settings
  propagation to unparsed documents and the connector links, and a resend does not repeat it; found by prod's RC-357
  step 2 work, relayed 2026-11-30):**
  - Where: `dataset_api_service.py` `update_dataset` tail (ragflow_p1 `242c7e876`). The failed PageRank step returns
    early (around `:1008`), before `_propagate_vision_settings_to_unparsed_documents` (`:1018`) and
    `Connector2KbService.link_connectors`.
  - A resend of the same request does not run the propagation again. It compares against the pre-update row, which
    now equals the saved one. Unparsed documents can therefore keep stale vision settings.
  - Production status: open, candidate. Lab: not checked (Go dataset update route and the vendored service).
  - Lab reach read 2026-12-01 (`audits/rc267_step4_lab_enum_20261201/README.md` §7): the propagation to unparsed
    documents runs inside the save transaction (`applyInTx`, `fork_vision_settings.go:514-537`), before the PageRank step
    (`fork_routes.go:745-748`), so the lab propagation does not reach. Connector links were not re-read.
- **RC-376 (lab Go, pre-existing, Medium, candidate: the fork settings route can leave a vision collection's
  quantization or sparse state different from its recorded settings without a refusal; the lab form of RC-357, found
  2026-12-01 by the RC-267 step-4 lab enumeration and its sol r1 review):**
  - W6: the store steps (drop, in-place quantization, sparse wipe) run under the tenant lock before the second pass
    commits. The record and the row commit together (`applyInTx`, `fork_vision_settings.go:514-537`). If the process
    dies after a quantize or wipe step, both stay old. A next run whose plan snapshot matches the old record is admitted
    (`forkrun/sidecar.go:548-566,592-607`), and the vendored `_vision_schema_matches` (`qdrant_conn.py:1150-1175`)
    ignores quantization.
  - W8: `PlanVisionStoreSteps` returns no step while the stored config has vision off (`forksettings/dataset.go:366-369`),
    an enable included. With `chunk_num` 0 over a collection that still holds points (`fork_vision_settings.go:404-415`),
    an enable records the requested quantization without a PATCH.
  - W5: an HTTP error after Qdrant applied the PATCH is refused as "not applied" (`:490-494`). A repeat converges.
  - W9 reaches as in prod (`vision_quantization` not in `VISION_DATASET_DEFAULTED_KEYS`; prod D5).
  - Production status: n/a (prod RC-357 covers the fork). Lab: open, candidate. Its fix goes with RC-357 D2/D3/D5 and
    RC-267 step 4 design.
  - Re-read 2026-12-05 at lab `377b42f6f` against prod's RC-357 code `59f92c557`
    (`audits/prc267_go_enum_20261205/ENUMERATION.md` §5).
    - W5, W6, W8 and W9 still reach.
    - W4 traced: a cancel, timeout or lease lapse aborts the PATCH on the client side, the user sees "not applied",
      and the tenant lock is released (`slot_lock.go:251-264`). Whether Qdrant applied the PATCH is INFERRED.
    - Go has no counterpart of D1, C, the strict read-after-write, D3 or D2a. Go PATCHes before the commit
      (`fork_vision_settings.go:293` before `:296`).
- **RC-377 (lab Go, pre-existing, Low, candidate: the dataset PageRank store write can fail without a repairable
  error; the lab form of RC-358/R2-1, found 2026-12-01 by the RC-267 step-4 lab enumeration and its sol r1 review):**
  - `updateDatasetPagerankChunks` (`service/dataset/update.go:594-609`) swallows `types.ErrIndexNotFound`, which the
    Qdrant doc engine returns when the text collection is absent (`engine/qdrant/docengine.go:615-616`).
  - The row's PageRank commits before the store write (`fork_routes.go:691,745-748`; upstream `update.go:354,518-521`).
    After a store failure, a retry with the same value skips the store (`n != kb.Pagerank`), so it cannot repair.
  - The "nothing else was saved, retry" suffix (`fork_vision_settings.go:302-306`) is also appended to errors raised
    after the commit (`fork_routes.go:745-753`), when the row and record were saved.
  - Production status: RC-358 FIXED in the fork (R2-1). Lab: open, candidate.
  - Re-read 2026-12-05 (`audits/prc267_go_enum_20261205/ENUMERATION.md` §§5-6, 8). All three parts still reach:
    - the swallow (`update.go:603-607`);
    - the retry skip (`fork_routes.go:691`);
    - the overstated suffix (`fork_vision_settings.go:302-306`, appended after the commit at `fork_routes.go:745-752`).

    The trigger fires if the P-RC267 plan adopts a D3-style response text.
  - **Trigger fired 2026-12-05:** the P-RC267 Go plan r3b (`audits/prc267_go_plan_20261205/PLAN.md` D6/U8) takes
    all three parts:
    - the suffix goes with the pre-commit store steps;
    - the swallow and the retry skip are fixed by porting prod's as-built F-E (the PageRank store write after the
      save, with a write-back on failure).

    Class **B in P-RC267**.
- **RC-378 (fork test harness, pre-existing, Low, candidate: `test_update_document_name_only.py` cannot import;
  reported 2026-12-01 by the prod session during RC-357 U6):**
  - Both tests in `test/unit_test/api/apps/services/test_update_document_name_only.py` fail on the prod main tree with
    `ImportError: cannot import name 'merge_parser_config' from 'api.db.services…'`. Stub or test drift; root cause not
    investigated.
  - Lab: the file is vendored (`manifest.json`). Class **C**, lab harness: trigger the next re-vendor or change of
    that test or of the module it imports.
- **RC-379 (fork test harness, pre-existing, Low, candidate: collecting a dataset-service harness reads the configured
  Qdrant; reported 2026-12-01 by the prod session, RC-357 review R2):**
  - A harness that imports the real `api.apps.services.dataset_api_service` (for example `test_rc267_u9_route.py`,
    `test_rc357_route.py`) runs `api/apps/__init__.py` `settings.init_settings()` at collection. That makes one
    read-only `get_collections` call against the configured Qdrant, which is production's inside `ragflow_test`. No
    writes.
  - Lab: `api/apps/__init__.py` and `dataset_api_service.py` are vendored; in the lab image the configured Qdrant is
    `qdrant-go`. Class **C**: trigger a lab or host run whose config resolves Qdrant to production (`localhost:6333`),
    or the next change to that harness.
- **RC-380 (fork, RC-357 code, Low, not live, candidate: a gRPC NOT_FOUND is not read as an absent vision collection;
  reported 2026-12-01 by the prod session, RC-357 review R3):**
  - `vision_quantization_state` and `vision_collection_state` treat only a REST `UnexpectedResponse` 404 as absent. With
    `prefer_grpc: true` a missing collection raises a gRPC NOT_FOUND, and the converge step ends UNKNOWN.
  - Production and lab configs use REST. Lab: the code arrives with the P-RC267 re-vendor of production's RC-357
    settings code. Class **C**: trigger any config setting `prefer_grpc: true`, or production fixing it (then it rides
    with that re-vendor).
- **RC-381 (lab Go, pre-existing, Low, candidate: Go sends the `___OpenAI-API` model-name suffix to the provider;
  found 2026-12-02 by the P-XLANG U3 amendment sol r1 review, R10):**
  - Where: the Go OpenAI-compatible driver passes the stored model name unchanged into the request body
    (`internal/entity/models/openai_api_compatible.go:98`, `buildRequestBody` in `base_model.go:576-579`). The fork
    strips everything from the first `___` before the call (vendored `rag/llm/chat_model.py:1673`,
    `OpenAI_APIChat.__init__`). No `___` strip on the Go chat path was found (lab grep 2026-12-02; only the
    HuggingFace runtime cuts it, `huggingface_runtime.go:72`).
  - Bug: a Go chat path (KB-less chat, the OpenAI route, related questions) on a model stored as
    `qwen-plus___OpenAI-API` sends `"model": "qwen-plus___OpenAI-API"`, and the provider rejects the unknown model.
    The fork's answer workers are not affected.
  - Reach: lab none today. U3-D copies such twins into the lab tenant, but no lab chat points at them.
  - Fix direction: strip the factory suffix the way the fork does, in one place before the driver call, with a pin on
    the request body.
  - Production status: n/a (the fork strips the suffix). Lab: open, candidate. Class **C**: trigger a lab or go-live
    chat that a Go path serves with a `___`-suffixed model.
- **RC-382 (lab Go, pre-existing, Low, candidate: some Go readers lose an instance's `base_url` when its `extra` holds a
  non-string value; found 2026-12-02 by the P-XLANG U3 amendment sol r2 review):**
  - Where: readers decode `tenant_model_instance.extra` into `map[string]string`:
    - `internal/agent/component/llm_credentials.go:160`, which ignores the error;
    - `internal/ingestion/component/dispatch_model.go:288`, which discards the error;
    - `internal/service/model_service.go:373`.
  - Bug: `json.Unmarshal` into `map[string]string` fails as a whole when any value is a number, bool or object, so
    `base_url` and `region` read empty and the call goes to the driver's default URL or fails. Other readers decode
    into `map[string]any` and read `base_url` correctly, so the same instance resolves differently by path.
  - Reach: lab none known. The rows U3-D copies hold string values only (`p_xlang_20261201/queries/xl_q8.out`).
  - Fix direction: one shared decoder into `map[string]any` with a string read of `base_url` and `region`, with a pin
    on an `extra` that mixes types.
  - Production status: n/a (Go only). Lab: open, candidate. Class **C**: trigger an instance whose `extra` holds a
    non-string value.
- **RC-383 (lab vendored, pre-existing, Medium, candidate: the fork's Docling-to-OCR fallback cannot run in canonical
  parse mode; found 2026-12-02 by the P-PARSERS T0 enumeration sol r1 review, F7):**
  - Where: vendored `rag/app/naive.py` `by_docling` (`:424-478`).
    - When Docling rejects a PDF as invalid ("input document", "is not valid", "could not load document"), the fork
      calls `by_mineru`.
    - It tries `by_paddleocr` only if MinerU returns `None` sections. With no MinerU configured, `by_mineru` raises
      `RuntimeError` (`:395`), which ends the loop.
    - `by_mineru` first discovers the tenant's MinerU provider: `get_first_provider_model_name` (`:359`), which reads
      `TenantModelProviderService` (`api/db/joint_services/tenant_model_service.py:256-258`).
    - It then builds the OCR model (`resolve_model_config`, `LLMBundle`, `:365-367`) and, optionally, the VISION
      default (`:375-376`).
  - Bug: in canonical parse mode the provider read hits the ORM deny (`canonical_bootstrap.py:424-426`). That raises
    `SideEffectDenied`, a `BaseException`, which passes the fork's `except Exception` at `:360`.
    - The document fails with `side_effect_denied`. Production instead parses it with MinerU when the tenant has one
      configured, or fails with the fork's `RuntimeError`.
    - The lead and sol r2 verified the chain; it was not executed.
  - Reach: parse `compute` → `build_chunks` → `chunk_builder.py:118` → naive `chunk` (`:1384`) → `by_docling`'s except
    branch.
    - The parse guard admits naive/general PDFs with the Docling layout (`canonical.py:163-171`;
      `canonical_plan.py:396-397`). Production uses Docling on naive PDFs.
    - The fallback is reached only when Docling raises the matching invalid-input error inside `convert`. The lab
      image (ingestor `/lab-python`) and the production venv both carry Docling 2.107.0 (lead, 2026-12-02), so the
      production venv's behaviour applies. How often Docling rejects a PDF this way is unmeasured.
  - Fix direction: add OCR provider discovery and MinerU OCR model construction to the parse-mode model transport that
    P-PARSERS T1 adds (`audits/p_parsers_20261202/ENUMERATION.md`); the VISION slot alone does not cover it. The other
    option is to refuse the fallback by name. Pin: a Docling-rejected PDF reaches the fallback against a stub.
  - Production status: n/a (production runs the fallback). Lab: open, candidate. Class **B**, P-PARSERS, on the
    condition that T1 or a named follow-on carries the fix. Otherwise class C, with the trigger "a lab Docling parse
    fails with a Docling invalid-input error".
  - Reach (P-PARSERS T1 design section 8, production read-only, 2026-12-02): 869 active naive Docling PDFs, all in
    tenant `18ae692a`, which has MinerU configured (instance `mineru-from-env`), so production would fall back and
    succeed where the lab fails. Rejection evidence: 0 traces in the 106 documents parsed so far (3,579 task rows); the
    766 never-parsed documents leave the rate unmeasured. The 1,094 book documents of the same tenant are refused by
    `parser:` and are not on the admitted path.
  - T1 outcome (`audits/p_parsers_20261202/T1_DESIGN.md` D7): refused by name `docling_fallback` since T1.
    `canonical_bootstrap.refuse_docling_fallback` replaces `naive.by_mineru` and `naive.by_paddleocr` (read from the
    module's globals by the fallback loop) with a function that raises `SideEffectDenied("docling_fallback")`; pin
    DF1 (`test_canonical_figure.py`) shows a Docling-rejected PDF failing with that code (without the replacement it
    fails with `side_effect_denied`). Fix in the named follow-on T-OCR (an OCR model slot in parse mode, together
    with the MinerU layout). The class stays **B**.
- **RC-351 (fork + lab Go + lab vendored, pre-existing, Low, candidate: a geometry-only word gap between Hangul
  glyphs never becomes a space; found 2026-11-29 by the RC-344 sol r1 review, F5):**
  - Where: Korean is written with word spaces, but the geometric word-space guard treats Hangul as unspaced: fork and
    vendored `_CJK_PATTERN` (`pdf_parser.py:233`, used at `:867`) and Go `pdf.IsCJK` in `hasUnspacedScript`
    (`layout/chars_boxes.go`). A PDF that separates Korean words only by position yields `오늘날씨` for `오늘 날씨`.
    Invariant 286 keeps an encoded space after Hangul (Hangul is not Line_Break ID/SA/CJ), so only the gap path is
    affected.
  - Fix direction: drop Hangul from the geometric guard on both sides (Go: the class table alone; fork: the
    unspaced-script pattern), with a Korean gap pin; check Korean tracking in a real Korean PDF first. Production
    status: open, candidate. Lab: open, candidate.
  - **2026-12-03 (prod RC-344 enumeration, relayed):** not folded into RC-344. Prod has 0 Hangul chunks to validate
    against, so RC-351 is recorded as unvalidated on both sides. It reopens when a real Korean PDF exists.
    - Added edge: Go `pdf.IsCJK` tests Unicode scripts, while the fork tests fixed ranges. Hangul Jamo Extended-A
      and Extended-B (U+A960, U+D7B0) next to Latin get a geometric space in the fork and none in Go.
- **RC-347 (fork web + lab web, pre-existing, Low, candidate: the speech player's AudioContext fallback is unreachable
  without `MediaSource`; found 2026-11-29 by the lab RC-292 design's sol r1 review, finding 5):**
  - Where: `useSpeech` evaluates `MediaSource.isTypeSupported(...)` for the `mimeType` option before
    `new SpeechPlayer` (lab and fork `components/message-item/hooks.ts:95`, `next-message-item/hooks.ts:87`). With no
    global `MediaSource` (older iOS Safari, the library's documented fallback case) that throws a ReferenceError, an
    unhandled rejection from `initialize`, and no player exists, so streamed and read-aloud audio never play.
  - Fix direction: guard with `typeof MediaSource !== 'undefined'` and let the library pick its fallback.
  - Production status: open, candidate (fork has the same lines, read 2026-11-29); prod queued it with its RC-292
    slice. Lab: open, candidate.
- **RC-249 (fork web + lab web, pre-existing, Low, candidate: the chat stream's flush merge drops a delta's audio when a
  later event in the same flush interval carries `audio_binary: null`; found 2026-11-23 by prod's RC-242 work,
  reported by the ragflow_p1 session):**
  - Where: `web/src/pages/next-chats/chat-stream/run-stream.ts` (prod `:94`, lab `:97`, same code):
    `pendingChunk = pendingChunk ? { ...pendingChunk, ...chunk } : chunk;`.
  - Bug: events that arrive within one flush interval (`AnswerFlushIntervalMs`) are merged by object spread, so a
    later event's `audio_binary: null` overwrites an earlier delta's audio. The backend sends exactly that shape: the
    delta with `tts(...)` audio, then the final with `audio_binary = None` (vendored `dialog_service.py:4187-4189`).
  - Impact: the spoken answer for that delta is lost in the chat UI whenever TTS is on and the final follows within
    the interval.
  - Reach: prod none today (no tenant resolves a TTS model; RC-242). Lab: the same web code; runtime reach (TTS
    configured in the lab) not checked.
  - Fix direction: merge `audio_binary` explicitly (keep or queue a non-null audio instead of overwriting it with
    null), with a pin that streams a delta with audio followed by a null-audio final inside one interval.
  - Production status: **fixed and deployed** in fork `6c30804bc` (invariant 263; `mergePendingChunk` in
    `chat-stream/utils.ts`, pins `run-stream-audio.test.ts` 8 cells, 5 mutants killed), live in ragflow_test through a
    `web/dist` rebuild 2026-11-26 (gate EXIT=0; reported by the ragflow_p1 session).
  - Lab: **fixed and deployed** 2026-11-26 (record `audits/rc249_lab_port_20261126/README.md`, rebase prompt L82):
    the fork's two source hunks, merge `39eb53552`, web `dist-39eb53552` (rollback `dist-554587c6a`). The pin file is
    the fork's plus two cells from the lab sol r1 review (a time-closed window, a final's audio appended; mutants M6,
    M7 survive the fork's 8 cells), adopted by prod in `138d67202` (test-only; 10/10). No live spoken answer: RC-276 drops delta audio on the Go stream.
- **RC-250 (lab only, pre-existing, Low, candidate: the fork-chat refusals are checked on Go's dialog snapshot, and
  the sidecar re-reads the dialog; found 2026-11-23 by the lab sol r1 review of the RC-242 vendor, F1):**
  - Where: Go `forkRefusals` (`internal/service/chat_fork.go:351` for `tts`, the other `prompt_config` refusals
    beside it) runs on Go's dialog copy; the sidecar then reloads the dialog by id
    (`vision_sidecar/canonical_answer.py:594`, `DialogService.get_by_id`), and the vendored `get_models`
    (`dialog_service.py:685`) builds `tts_mdl` from that fresh row.
  - Bug: a time-of-check/time-of-use gap. A chat update that lands between the two reads lets one turn run with a
    setting Go refuses (e.g. TTS: since RC-242, one provider call per sentence on a worker thread). The worker's
    endpoint check still gates model construction.
  - Evidence: verified from source by the lab; no live race exercised.
  - Fix direction: one snapshot — Go passes the dialog it checked to the sidecar, or the sidecar re-applies the
    refusal set on the row it loads. Needs a small design (which refusals depend on the reloaded row).
  - Production status: not applicable (prod has no Go/sidecar split). Lab: **FIXED and DEPLOYED 2026-11-23** (merge
    `7af71ad69`, binary `fd2165c3`; record `audits/rc250_dialog_snapshot_20261123/README.md`).
    - Enumeration r1 (`enum.md`, sol r1 APPROVE WITH CHANGES applied): four dialog columns are read fresh and gate
      refused features (`prompt_config`, `llm_setting`, `meta_data_filter`, `kb_ids`). The body and the dataset rows
      were already one snapshot.
    - Fix (design r1, sol r1 APPROVE WITH CHANGES applied; astra r1 SHIP WITH CHANGES, F1 fixed): Go's refusal read
      `GetDialogWithColumnTexts` returns the four columns' text from the same SELECT; the answer frame carries them
      as `dialog_columns`; `run_turn` sets them on the loaded dialog with the fork model's `python_value` before the
      `llm_id` default and `merge_generation_config`. Shared golden `testdata/answer_dialog_columns.json`. Rebase
      prompt L80.
    - Evidence: Go unit tier 23 packages ok; `test_canonical_answer` 120 OK (host and lab runtime); pyright 0;
      `vendor_tool verify` true; mutation table in the record. Deploy: stub stream and non-stream turns `final`,
      retrieval smoke 3/3, logs clean. The race itself is pinned by unit tests, not exercised live.
- **RC-251 (fork + lab, pre-existing, Low, candidate: the fork's two reasoning predicates disagree, so a body
  `reasoning: false` does not turn off a dialog's reasoning; found 2026-11-23 by the lab sol r1 review of the RC-250
  enumeration, F1):**
  - Where (vendored fork-equal): `rag_agent` (`api/db/services/dialog_service.py:5427-5430`) decides by the body key
    when present, else by the dialog's `prompt_config.reasoning` (truthy and not `"0"`). `async_chat` (`:1565`, `:1897`)
    uses `prompt_config.get("reasoning", False) or kwargs.get("reasoning")`, so a truthy dialog value wins.
  - Bug: a body `reasoning: false` on a dialog with reasoning on still runs `DeepResearcher` in `async_chat`. A dialog
    value `"0"` is off for `rag_agent` but on for `async_chat`. The non-stream path reaches it through `rag_agent`'s
    fallback (`:5429`), the stream path directly.
  - Lab reach: Go's refusal `reasoning` (`internal/service/chat_fork.go:369-375`) uses `rag_agent`'s predicate, so Go
    serves such a turn and the sidecar runs the reasoning branch the lab means to refuse. No race needed.
  - Evidence: verified from source by the lab; not run live.
  - Fix direction: one predicate. Either the fork's `async_chat` reads the same rule as `rag_agent` (prod decides the
    contract; the lab vendors it), or, if the union is the intended contract, Go's refusal checks the union.
  - Production status: open, candidate; **confirmed by prod 2026-11-23** (`rag_agent` `:5427-5428` vs `async_chat`
    `:1565`, `:1897`; `:1897` is the fork's follow-up retry check from `3a2738cca`). Contract decision with the
    operator. Prod's recommendation: `rag_agent`'s rule as the single predicate (the body key wins when present;
    falsy or `"0"` is off), which matches upstream 0.27.x (`:2035`) and the lab's Go refusal. **Contract decided by
    the operator 2026-11-23 (prod message):** `rag_agent`'s rule is the single predicate: the body `reasoning` key wins
    when present, else the dialog's `prompt_config.reasoning`; falsy or `"0"` (stripped, `str()`) is off. Prod fix
    queued after RC-244: one shared helper used at `rag_agent` `:5427`, `async_chat` `:1565` and `:1897`; the lab may
    build on the contract and vendors the fork commit when prod reports it. Prod confirmed that the helper treats a
    body `"0"` as off, with its own pin (prod handover `d7c9cf367`).
  - Production status: **FIXED in the fork and DEPLOYED in prod 2026-11-24 21:30Z** (fork `8985087cc`, docs
    `4ac9f7fa4`, invariant 261). New `dialog_service.reasoning_enabled(prompt_config, kwargs)`: the body value when the
    key is present, else `prompt_config.reasoning` (default 0); on when `bool(value)` and `str(value).strip() != "0"`.
    Used at the `async_chat` `DeepResearcher` branch, the `async_chat` follow-up retry gate and the `rag_agent` entry;
    the old union is gone (the gate checks 0 occurrences). Pins: `test_rc251_reasoning_predicate.py`, 52 cases, each
    through `async_chat` stream and `rag_agent` non-stream (off: body false, `"0"`, None, `" 0 "` over a dialog on;
    body absent over dialog `"0"`; body `"0"` over dialog off; both absent. On: body 1 over off, body `"2"` over
    `"0"`, body absent over on); 8/8 mutants killed. Reviews: sol design r1 REVISE (all applied), sol code r1 SHIP WITH
    FIXES (F1, F2 applied, test and gate only). Behaviour note (not a defect): the web sends
    `reasoning: Number(thinkingLevel)` every turn, so the client toggle now decides web turns even on a dialog with
    reasoning on; prod has 0 dialogs with reasoning on. No new RC entries.
  - Lab: **FIXED and DEPLOYED 2026-11-25** (vendor `cea3c1d05`, Go `e73b8271d` + `7aca9ee4c`, merge `088ac73e3`,
    binary `b2e3405f`, recreate 12:40:45Z; record `audits/rc251_rc258_vendor_20261125/README.md`). `dialog_service.py`
    and the pin file at `8985087cc` (fork-equal); Go's `reasoning` refusal is `reasoning_enabled` (body key when
    present, else the dialog value; on when truthy and not `"0"` after trimming), 19 cells stream/non-stream; six
    mutants on the final pin set each killed (17 of 19 cells have a killer; numeric 0 is off by both guards); sol r1 SHIP WITH CHANGES (record + 6 cells, applied). forktest +52 (the pin file) with an identical
    failure set. Live: on a dialog with reasoning on, a body `reasoning: "0"` is served stream and non-stream with the
    baseline's 5 stub requests and no `DeepResearcher` sufficiency-check prompt in the stub transcripts (no positive
    control: Go refuses every reasoning-on turn); no body key is refused. Divergence in the safe direction: Go's
    `TrimSpace` does not strip U+001C..U+001F (Python does), so Go refuses such a padded `"0"`.
  - Lab unit as planned (kept for the record): Go's refusal differs from the decided rule in one cell. It refuses a body
    `reasoning: "0"` (`chat_fork.go:371-375`, pin `chat_fork_test.go:549`; W0 v2 §6 chose this because today's
    `async_chat` treats `"0"` as on). Under the decided rule a body `"0"` is off, so Go serves it. The Go change must
    deploy together with the vendored fork fix: before the vendor, a served body `"0"` would run `DeepResearcher` in
    `async_chat`. The other cells (body `false` over a dialog with reasoning on; dialog `"0"` without a body key) are
    already served by Go and become correct with the vendor alone.
- **RC-252 to RC-258 (fork + lab vendored, pre-existing, Low, candidates: silent units under the chat REST liveness
  reporter; found 2026-11-23 by prod's sol r1 of the RC-243 code, checked by its reviewer, reported by the ragflow_p1
  session as R1 to R7):** each unit below emits nothing and calls `report_liveness` at most once when it ends, so a
  long one can exceed the relay's silence bound (RC-243's class). Fork line numbers are prod's at `c3b07bc96`. Lab
  reach is by code read on 2026-11-23, not reproduced live. The lab reporter is installed only around a stream turn's
  generation (`canonical_answer.py`, `Frames.reporting`), as in prod.
  - **RC-252 (R1):** `BaiduYiyanChat.async_chat_streamly` drains the whole provider stream in `to_thread` and yields
    once (`chat_model.py` ~`:1995-2022`); errors are swallowed into `"**ERROR**"`. Lab: vendored fork-equal
    (`chat_model.py`, class at `:1947`); reaches only a dialog on a Baidu Yiyan model (none in the lab).
  - **RC-253 (R2):** the streaming tool rounds yield nothing while tool-argument chunks arrive (`chat_model.py`
    ~`:1081-1096`; LiteLLM ~`:3103`, `:3251`). Lab: vendored fork-equal; reaches only a turn with tools bound, which
    in the lab chat route means RC-258.
  - **RC-254 (R3):** `_finished_answer_events` awaits `_tts_async` on the whole answer, one provider call per sentence
    since RC-242, with no report between calls; Fish Audio uses `timeout=None`. Lab: **not reached** on the chat
    route: Go refuses a dialog with `prompt_config.tts` (`internal/service/chat_fork.go:355`). The vendored code is
    fork-equal (`dialog_service.py:4165`, `tts_model.py:174`).
  - **RC-255 (R4):** `expand_vision_hits` makes up to 2 sequential `LLMBundle.describe_with_prompt` calls, and that
    method has no liveness decorator (`vision_pipeline.py` ~`:6289`, `:6312`). Lab: reaches; the vendored
    `vision_pipeline.py` (`expand_vision_hits` at `:6226`) runs on the lab's fork answer path, and
    `describe_with_prompt` (`llm_service.py:394`) is undecorated.
  - **RC-256 (R5):** the `GptV4.async_chat` in-body retry sleeps with no report (`cv_model.py` ~`:293-315`); errors are
    swallowed into `"**ERROR**"`. Lab: reaches; the lab's grounding model runs through `OpenRouterCV(GptV4)`
    (`cv_model.py:808`).
  - **RC-257 (R6):** `HuggingfaceRerank.post` sends batches of 8 one after another (timeout 30 each) inside retrieval,
    which reports only when it exits. Lab: vendored (`rerank_model.py:1133`); reaches only a dataset whose rerank model
    is a HuggingFace one (the lab uses `jina-reranker-m0`).
  - **RC-258 (R7, wire contract):** the chat REST stream route forwards the raw body (`**req`), so `async_chat` binds
    a `toolcall_session` and `tools` the client supplies (`dialog_service.py:1319-1321`; `Base.bind_tools` accepts any
    truthy session). Lab: **reaches** the same way. Go forwards the client's body as the frame's `request`
    (`internal/service/chat_fork.go:239`, `Request: in.body`) and, before RC-258's lab fix, its refusals checked neither key; the
    sidecar passes it as `**req` to `dialog_service.async_chat` (`canonical_answer.py:575`, `:651`, `:685`). A JSON body
    cannot carry a live session object, so a client-supplied session is a plain value.
    **Contract decided by the operator 2026-11-23: refuse.** A chat request whose body carries `tools` or
    `toolcall_session` is rejected with an error at the route (not stripped). Prod: the fork's chat REST route refuses
    the two keys. Lab: Go refuses them by name in `forkRefusals` (`internal/service/chat_fork.go`) before the frame is
    built, with a pin; it can deploy on its own (refusing earlier is safe before or after the fork vendor), and the
    fork's route change is vendored when prod reports it. Prod queued it right after RC-244 (prod handover
    `abf1e487f`); its impact step covers every route that forwards `**req` into `async_chat`, not only
    `chat_api.py:1847`.
    - Lab (RC-258): **FIXED and DEPLOYED 2026-11-24** (commit `eb9c9ed6d`, merge `a91d58cd0`, binary `a5bff5a5`,
      recreate 09:06Z; record `audits/rc258_client_tools_20261124/README.md`). Go refusal `client_tools` in
      `forkRefusals`: either key present in the body, any value (null and `[]` included), refused before any write
      (presence, not truthiness). Pins per input cell, stream and non-stream; mutants M1 (check off) and M2 (truthy)
      killed; sol r1 SHIP WITH CHANGES (rebase prompt, register line, two cells applied). Live probe: a stream body
      with `tools` and a non-stream body with `toolcall_session: null` answer code 102 `lab refused client_tools`, no
      conversation written. The fork's route change was vendored 2026-11-25 (below).
    - Production status (RC-258): **FIXED in the fork 2026-11-24** at `41ef6466e` (invariant 260); **DEPLOYED in prod
      2026-11-24 14:00:27Z** (`ragflow_test` restart, operator-approved; prod audit commit `cac685482`). In-container md5
      equal to the repo (`chat_request_refusals.py` `8a2983a1`, `chat_api.py` `d9cd4a28`, `bot_api.py` `ceb904b6`).
      Live probe: POST `/api/v1/chat/completions`, `/chats/<id>/completions` and `/chatbots/<id>/completions` with
      `stream: true`, `tools: []` and a nonexistent id each answer HTTP 200 JSON code 102 ("`tools` cannot be set in a
      chat request body; tools are bound by the server only."); control: the chatbot body without `tools` passes the
      refusal and stops at the access check. Refusal on key presence (null, `[]`, `{}`, 0 and false included), the
      first statement after `get_request_json()`, before any write or stream setup; code 102, the message names the
      key(s). Routes: `session_completion` (POST `/chat/completions`), its alias
      `backward_compat.deprecated_chat_completions` (`/chats/<id>/completions`) and `bot_api.chatbot_completions`
      (`/chatbots/<id>/completions`). **OpenAI-compatible route: not refused** (operator 2026-11-24, as reported by
      prod: "approved" to both asks, the restart and prod's recommendation; prod read it as accepting the
      recommendation and told the operator it is reversible if only the restart was meant). Reason: `tools` is a
      standard field there and the server passes None for both keys, so the bind is unreachable. The raw sol design r1
      verdict was REVISE with F2 (this route) as a BLOCK (fork docs `6797706dc`). The lab does not refuse on its OpenAI
      route on RC-258's account (that route already refuses fork datasets in `forkGuard`). Vendor set: new
      `api/utils/chat_request_refusals.py`, `chat_api.py` and `bot_api.py` (an import and a 4-line refusal each), new
      `test/unit_test/api/apps/restful_apis/test_rc258_refuse_client_tools.py` (109 cells). Evidence: 7/7 mutants
      killed, full gate EXIT=0, sol design r1 REVISE (F2 BLOCK, the open decision above), code r1 SHIP WITH FIXES (test-only fixes
      applied); design `docs/develop/audits/prodbug_round4_20261025/rc258_design_20261124.md` (fork).
    - Lab vendor note: the lab holds `chat_api.py` at base `22bb64331` on purpose (RC-216 "Remaining, by design");
      the fork's file at `41ef6466e` also carries `c4ac83413` (`vision_section_panel_max_pages` default) and
      `c3b07bc96`. The vendor must carry only RC-258's hunk there (or record why the file stays at base: the lab's
      answer path does not use the fork route, it uses Go plus the sidecar's route copy).
    - Lab vendor (RC-258): **DONE and DEPLOYED 2026-11-25** with RC-251 (vendor `cea3c1d05`, merge `088ac73e3`,
      recreate 12:40:45Z; record `audits/rc251_rc258_vendor_20261125/README.md`). `bot_api.py`,
      `chat_request_refusals.py` and the pin file at `41ef6466e` (fork-equal); `chat_api.py` **held at base** for the
      reason above (its `RouteCopyDriftTests` digest unchanged; `run_turn` does not mirror the refusal, Go refuses
      first). Gap: the pin file imports `api.apps` and cannot collect in the lab harness (RC-142), before and after
      alike. Live re-probe: Go's `client_tools` refusal still answers code 102.
  - Production status (RC-252..257): open, candidates, not scheduled (prod's next unit is RC-258). Lab: open, candidates; each lands through the
    vendor unless noted.
  - Production status update (2026-11-27/28, fork `8a8e9c580`, invariant 277; **DEPLOYED 2026-11-28**, batch 2):
    RC-252 **FIXED** (the Baidu worker reports per chunk; a second defect, that only the last stream delta was kept,
    is fixed by accumulating deltas), RC-254 **FIXED** (`LLMBundle.tts` reports per audio chunk and per call), RC-255
    **FIXED** (`describe_with_prompt` reports in `finally`), RC-256 **FIXED** (cv `Base.async_chat` reports around the
    retry back-off), RC-257 **FIXED** (`HuggingfaceRerank.post` reports per batch). RC-253: **no reach in prod**
    (tools bind only from the body, which RC-258 refuses; `rag_agent` is non-stream; the canvas has no reporter), so no
    change. Lab: open as above; the lab follows when vendored.
- **RC-210 (fork, pre-existing: a mid-stream retry re-sends partial text; found by sol (r1 F2) during RC-144; reported
  by the ragflow_p1 session 2026-11-18):**
  - Where: `Base.async_chat_streamly` in `rag/llm/chat_model.py`, the retry loop around `_async_chat_streamly`.
  - Bug: the loop yields partial deltas, retries from the start without retracting them, then appends the error as a
    delta.
  - Failure scenario: the stream branch of dialog_service (`answer.final.stream`, solo and ask) shows partial text,
    then the partial text again, then `**ERROR**`.
  - The non-stream guarded attempt is not affected.
  - Enumeration (ragflow_p1, 2026-11-19, record `audits/prodbug_round4_20261025/enum_RC210_212.md` in the fork,
    commit `018418b1e`, sol r1 APPROVE WITH CHANGES applied): four retry loops write the deltas,
    `Base.async_chat_streamly` (`chat_model.py:627`), `Base.async_chat_streamly_with_tools` (`:924`),
    `LiteLLMBase.async_chat_streamly` (`:2592`) and `LiteLLMBase.async_chat_streamly_with_tools` (`:2934`). 11
    readers concatenate them (list in the record, E4).
  - The LiteLLM route already shows the bug on every mid-body reset, without an RC-212 fix: see RC-212.
  - Production status (ragflow_p1, 2026-11-19): fixed in code, fork `4fba706e6` (invariant 243). **Deployed 2026-11-19**
    (fork `4fba706e6` + `16c045cda`, deploy record `5e3bec2bb`): `ragflow_test` restarted 09:46:45Z, healthz 200 at
    09:47:12Z, executors common/graphrag/visual_graph running, no server ERROR since. Smoke: one streamed answer on
    TCM Test (OpenAI_APIChat) through `LLMBundle.async_chat_streamly_delta`, 0 error envelopes. The failure paths are
    verified by pins only (28 tests, 8 mutants killed), not live. Gate `verify_vision_rebase.sh` EXIT=0 (invariant
    243 block added). `16c045cda`: C11 reader pins (the give-up envelope passes graphrag
    `is_transient_provider_error`).
    - Contract (operator decision 2026-11-19, fork `design_RC210_212.md` v2): a stream attempt is retried only while
      the call has sent no visible output (a non-empty string) and run no tool. After that, a failure ends the stream
      with an envelope carrying the real error class (no MAX_RETRIES relabel).
    - All four writers: `Base.async_chat_streamly` (inline flag); `Base`/`LiteLLMBase.async_chat_streamly_with_tools`
      and `LiteLLMBase.async_chat_streamly` (a public `_committing` wrapper over new private `_retrying_*`
      generators).
    - Pins `test/unit_test/rag/llm/test_chat_model_rc210_stream_retry.py` (28), 7+1 mutants killed; sol code r1
      SHIP.
    - **Lab: fixed and deployed 2026-11-19** (merge `d04d36fdf`, fork `1d2360ebc` vendored with RC-211/218, rebase prompt L76, record `audits/rc211_vendor_20261119/`): `chat_model.py` and the 28-test pin file at `1d2360ebc`.
- **RC-211 (fork, pre-existing: an outer-yield close finalizes the provider stream late; found by sol (r2 R8) during
  RC-144; reported by the ragflow_p1 session 2026-11-18):**
  - Where: `LLMBundle.async_chat_streamly_delta` and the inner `_async_chat_streamly`.
  - Bug: a consumer, for example a client disconnect, can close the outer generator while it is suspended at an
    outer yield. The inner generator owns the provider stream, and it finalizes only on a later event-loop tick.
    Nothing waits for that close.
  - A guard fire and a cancellation inside the attempt are deterministic.
  - Fix direction (open): `contextlib.aclosing` at each forwarding layer.
  - Enumeration done (ragflow_p1, 2026-11-19; fork record `audits/prodbug_round4_20261025/enum_RC211_218.md`, commits
    `aed5624da` and `82f77be3b`; sol r1 APPROVE WITH CHANGES, all 14 findings applied; no code changed):
    - Mechanism confirmed by a probe (pure asyncio, CPython 3.13 in `ragflow_test`): with plain `async for … yield`
      forwarding, the provider stream's `finally` runs after the consumer's `aclose()` has returned, +3 loop ticks at
      depth 1 and +7 at depth 3. With `contextlib.aclosing` at each layer it runs before `aclose()` returns.
    - Also late: an exception in a forwarding layer's loop body, and a `CancelledError` at an await outside the chain
      (+4 and +5 ticks).
    - **Trigger corrected:** on the main chat SSE route (`chat_api.py` `_generate_and_persist`, a detached task kept in
      `_PENDING_COMPLETION_TASKS`) a client disconnect does not close the chain; generation runs to the end and is
      saved, by design. The disconnect example applies where the generator goes straight to Quart: verified
      `search_api.py:251` and `bot_api.py:342` (`async_ask`); suspected `openai_api`, `canvas_app`, `agent_api`.
    - Other abandon sites: the agent cancel returns inside the loop (`agent/component/llm.py:432`, `message.py:246`,
      `agent_with_tools.py:319/329/346`); provider verification returns True on the first chunk
      (`provider_api_service.py:1050-1058`); `run_agentic_rag`'s `finally: await task` waits for the graph task and
      does not cancel it (`agentic_rag_graph.py:1719-1741`).
    - `aclosing` is used nowhere in `api/`, `agent/`, `rag/` or `common/`. `_KindScopedStream.aclose` exists and
      nothing calls it.
  - Production status: open, enumeration done. Next in prod: a one-page design (Q1–Q6 in the record), sol review,
    operator OK.
  - Design v2 (fork `379231125`, RC-211/218; ragflow_p1 session 2026-11-19) names what it does not cover:
    - a follow-up enumeration of stream close in the canvas and agent-route layers (U14, U14a, U14b, U19; the canvas
      keeps `stream` in an outer closure, `canvas.py:798-826`);
    - U8a: `run_agentic_rag`'s `finally: await task` (`agentic_rag_graph.py:1719-1741`) waits for the graph task
      instead of cancelling it on close; whether that is intended is an operator decision.
  - **Production status: deployed 2026-11-19** together with RC-218's remainder (invariant 245; code `26fd52c1b` +
    `1d2360ebc`, deploy record `9d4ee29b7`; reported by the ragflow_p1 session):
    - `1d2360ebc` is astra r1 F1: litellm 1.84's `CustomStreamWrapper.aclose` runs shielded with `except
      BaseException` and swallowed a `task.cancel()` during the close, so the cancelled task reported success or
      retried. `_close_stream` now compares `current_task().cancelling()` before and after the close and re-raises
      `CancelledError`; new pin `test_p7_a_cancel_swallowed_by_the_sdk_close_is_restored` (failed before the fix).
      Astra on its other questions: no "already running" aclose, no other swallowed exception, no early close, no hang
      (the Google tick residue is the documented limit).
    - Deploy: gate EXIT=0; preflight 0 running docs; restart 13:47:23Z, healthz 200 at 13:47:39Z; executors common,
      graphrag and visual_graph running; md5 match; log clean. Smoke on TCM Test (OpenAI_APIChat): full stream 3 deltas,
      0 error envelopes; consumer close after the first delta: `aclose` in 0.2 ms, no exception. Not verified live: the
      LiteLLM, Google and tools owners, and the agent and provider early exits (pins and mutants only).
    - **Lab follow-up: vendor from fork `1d2360ebc`** (`git diff --name-only 26fd52c1b~1 1d2360ebc`): the 8 code files
      `rag/llm/chat_model.py`, `api/db/services/llm_service.py`, `api/db/services/dialog_service.py`,
      `rag/advanced_rag/harness/stats.py`, `agent/component/{llm,agent_with_tools,message}.py`,
      `api/apps/services/provider_api_service.py`; pins `test/unit_test/rag/llm/test_chat_model_rc211_stream_close.py`
      (35) and `test/unit_test/agent/component/test_stream_close_rc211.py` (6); the lab's equivalent of the gate
      literals (invariant 243 `aclosing(_committing(` and `committed=` at 24 spaces, new invariant 245 block).
  - **Lab: fixed and deployed 2026-11-19** (merge `d04d36fdf`, branch `lab/rc211-vendor`, rebase prompt L76, record
    `audits/rc211_vendor_20261119/`): the 8 code files and 3 pin files at `1d2360ebc` (`PER_FILE_COMMITS`; with
    RC-210/212). The lab has no gate script: the digests and the vendored pins stand in for the gate literals.
    - Gates: closure introduced 0; forktest +69 passed (the 35 + 6 + 28 pins), failure set identical (26 pre-existing);
      sidecar suite equal to the RC-144 run; q1e `llm_service.py` line pins +1.
    - Reviews were the reviewer agent's in-model fallback (Codex unavailable on both accounts): diff SHIP WITH FIXES
      (wording, folded); lab seam (`canonical_answer.py` TurnTasks/drain) SHIP, no outcome change.
    - Deploy: verify ×3, retrieval 3/3, the RC-144 stub turns unchanged (6/6), logs clean. Not live: consumer close,
      mid-stream retry, LiteLLM/Google/tools owners, agent and provider exits (pins only).
  - Earlier status (2026-11-19): fixed in code at fork `26fd52c1b`, not deployed (design v2 operator-approved):
    - `_owned_stream` closes the six owners on every exit (Base tools round and fallback, Google, LiteLLM stream,
      LiteLLM tools round and fallback); the creation call stays outside the try. `_close_stream` prefers `aclose`.
    - `aclosing` at `_committing`, the Base stream per attempt, the three committing wrappers, the Google claude
      branch, both `LLMBundle` stream methods (inside the BaseException try, invariant 189) and both harness wrappers;
      `_stream_with_think_delta` closes its `stream_iter` under the call-kind label.
    - Early-exit closes in agent `llm.py` (U9/U10), `agent_with_tools` (draft, citation loop,
      `_gen_citations_async`), `message.py`, provider `check_streamly` and the `dialog_service` creators.
    - 40 pins; 26 mutants killed (one per site); suites green apart from pre-existing RC-189. A gpt-6-astra async
      review was running at the report; a full gate and restart follow if it ships.
    - Lab follow-up: vendor the 8 Python files and 2 pin files at the final fork commit; the invariant 243 gate
      literals changed shape (`aclosing(_committing…)`, `committed=` at 24 spaces).
- **RC-212 (fork, pre-existing: a mid-body transport error in a Base stream is not retried; found by sol in the RC-144
  post-deploy review; reported by the ragflow_p1 session 2026-11-18):**
  - Where: `Base._async_chat_streamly` (`rag/llm/chat_model.py:535` at fork `2e2bd628c`) reads the provider body
    while it iterates; `Base._classify_error` (:505).
  - Bug: a TCP reset or read timeout arrives as `httpx.ReadError("")` or `ReadTimeout("")`, with an empty message.
    The keyword scan in `_classify_error` returns GENERIC for it, so `async_chat_streamly` does not retry.
  - A non-stream call gets the SDK's `APIConnectionError` or `APITimeoutError` instead, and those are retried.
  - Already fixed in prod for the guarded non-stream attempt only: `_async_chat_guarded` maps
    `httpx.TimeoutException` to `APITimeoutError` and `TransportError` to `APIConnectionError` (pin
    `test_mid_body_transport_error_is_retried`). The plain stream path is not fixed.
  - Related: RC-210 (a stream retry re-sends partial text). A fix would touch the same code.
  - Narrowed by the RC-210/212 enumeration (ragflow_p1, 2026-11-19, fork record `enum_RC210_212.md`, `018418b1e`;
    probe: `_classify_error` on constructed exceptions in `ragflow_test`):
    - OpenAI-SDK paths: an empty-message `httpx.ReadTimeout`, `ReadError` or `WriteError`, or an
      `asyncio.TimeoutError` mid-body, is GENERIC (not retried). `httpx.RemoteProtocolError` "incomplete chunked
      read" is CONNECTION and already retried.
    - aiohttp (`MWSChat`): `ClientPayloadError` is GENERIC, `ServerDisconnectedError` is SERVER.
    - LiteLLM: `CustomStreamWrapper` raises `MidStreamFallbackError` whose message is the mapped
      "litellm.APIConnectionError: …", so the keyword scan says CONNECTION and it is retried today. So RC-210's
      duplicated partial text already occurs on every LiteLLM mid-body reset (`LiteLLMBase.async_chat_streamly` and
      `async_chat_streamly_with_tools`).
    - `Base.async_chat_streamly_with_tools` does not run `stream_reply_error` on an in-body SSE error
      (`chat_model.py:1107`), so an in-stream `{"code": 408}` is GENERIC there, while `Base.async_chat_streamly`
      (`:616-620`) classifies it by status code.
  - Production status (ragflow_p1, 2026-11-19): fixed before the first output only, by operator decision (after
    output no stream is retried, RC-210's contract). Fork `4fba706e6` (invariant 243), **deployed 2026-11-19** with RC-210
    (deploy record `5e3bec2bb`; failure paths pins only).
    - `_stream_body_error` / `_sdk_stream_chunks` convert a body-read `httpx.TimeoutException` or `TransportError`
      to `openai.APITimeoutError` or `APIConnectionError`: Base stream, the guarded path, the Base tools stream rounds
      and fallback.
    - `_transport_error_code` classifies those two SDK types by type in `Base._classify_error` only.
      `litellm.APIConnectionError` subclasses the SDK one but is litellm's catch-all, so `LiteLLMBase` keeps the
      keyword scan.
    - The Base tools stream now also classifies an in-body SSE error by status code (the `:1107` gap).
    - Verified (probe in `ragflow_test`): a real litellm `MidStreamFallbackError` wrapping a mapped connection error
      classifies as CONNECTION_ERROR.
    - **Lab: fixed and deployed 2026-11-19** (merge `d04d36fdf`, fork `1d2360ebc` vendored with RC-211/218, rebase prompt L76, record `audits/rc211_vendor_20261119/`).
    - Remainder: RC-220 (MWS and native Google streams).
- **RC-213 (fork, pre-existing: `_stream_with_think_delta` drops repeated whole-text deltas; found by sol in the
  RC-144 post-deploy review; reported by the ragflow_p1 session 2026-11-18):**
  - Where: `api/db/services/dialog_service.py:4950` at fork `2e2bd628c`,
    `if chunk.startswith(state.last_model_full)`.
  - Bug: the adapter treats any delta that starts with the whole accumulated text as cumulative. While the
    accumulated text still equals the first delta, every later identical delta is dropped as "no new part".
  - Failure scenario: a delta stream whose chunks repeat whole units from the very first chunk reaches the consumer
    as one copy.
  - RC-144 impact: on that shape the stream sites (`answer.final.stream`, solo and ask) see no runaway, so there is
    no trim and no notice. The visible text is already a single copy, so only the notice is missing.
  - Scope: 5 callers, including the agent's `_drive_stream`. A fix must tell a cumulative provider from a delta
    provider some other way.
  - Reach: only when the leading deltas equal the whole accumulated text. Token-sized deltas after the first do not
    hit it.
  - Production status: open.
- **RC-217 (fork, pre-existing: a tools-stream retry can re-run tools; found 2026-11-19 during the RC-210/212
  enumeration; reported by the ragflow_p1 session):**
  - Where: `Base.async_chat_streamly_with_tools` (`rag/llm/chat_model.py:957-1072`) and
    `LiteLLMBase.async_chat_streamly_with_tools` (`:2959` onward).
  - Bug: a retryable error in round k > 1 restarts from the original history (`:958`) with fresh model decisions, so
    tools that already ran can run again. A tool with side effects can run twice. The failed attempt's progress
    lines and `<tool_call>` blocks were already yielded.
  - Production status (2026-11-19): fixed by RC-210's contract (a tool run commits the call; no retry after it),
    fork `4fba706e6`, **deployed 2026-11-19** with RC-210 (deploy record `5e3bec2bb`; pins only, not live).
- **RC-218 (fork, pre-existing: the LiteLLM stream carries state across retry attempts; found 2026-11-19 during the
  RC-210/212 enumeration; reported by the ragflow_p1 session):**
  - Where: `LiteLLMBase.async_chat_streamly` (`rag/llm/chat_model.py:2597-2600`): `answer`, `generated_text`,
    `reasoning_start` and `total_tokens` are set once, before the retry loop at `:2612`.
  - Bug: a retry after reasoning started keeps `reasoning_start=True`, so the next attempt's first content delta
    emits a stray `</think>`. `answer` keeps the failed attempt's text, which affects the language the length notice
    is chosen for. There is also no `finally` that closes the stream (Base has `_close_stream` at `:621-622`);
    whether litellm closes it on an exception is unverified.
  - Production status (2026-11-19, fork `4fba706e6`, **carry-over part deployed 2026-11-19** with RC-210, deploy
    record `5e3bec2bb`; the stream close remains open):
    - The stray `</think>` and the `answer` carry-over are neutralised: the state now only changes with a visible
      yield, which commits the call (pin `test_w3_error_before_output_is_retried_and_starts_clean`).
    - The missing `finally` that closes the stream is STILL OPEN.
  - Remainder enumerated (ragflow_p1, 2026-11-19, with RC-211; record `enum_RC211_218.md`; prod status open):
    - litellm 1.84 `CustomStreamWrapper` has `aclose()` (`streaming_handler.py:204-224`), but its `__anext__`
      exception handlers (`:2231`, `:2248`) never call it, and the module has no `__del__` or `weakref.finalize`.
      Nothing closes it explicitly; it relies on exhaustion or GC.
    - The same no-explicit-close gap: `Base._retrying_chat_streamly_with_tools` (rounds `:1044`, fallback `:1161`),
      `GoogleChat._async_chat_streamly` (`:2327`), the LiteLLM tools rounds and fallback (`:3065`, `:3212`).
    - Their `except` handlers yield the error plus the int sentinel without closing, so after the bundle's sentinel
      `break` the owner can still hold an open stream.
  - **Production status: fully deployed 2026-11-19** (carry-over and stream close; invariant 245, code `26fd52c1b` +
    `1d2360ebc`, deploy record `9d4ee29b7`). LiteLLM streams now get `aclose` through `_owned_stream`. Details and the
    lab follow-up (vendor from `1d2360ebc`) are under RC-211.
  - **Lab: fixed and deployed 2026-11-19** (merge `d04d36fdf`, fork `1d2360ebc` vendored with RC-211/218, rebase prompt L76, record `audits/rc211_vendor_20261119/`).
- **RC-219 (fork, pre-existing: the vision-model streams never retry; found 2026-11-19 during the RC-210/212
  enumeration; reported by the ragflow_p1 session):**
  - Where: `rag/llm/cv_model.py` `async_chat_streamly` in `Base` (`:319`), `Zhipu4V` (`:650`), `OllamaCV` (`:967`),
    `GeminiCV` (`:1139`) and `AnthropicCV` (`:1290`); `GoogleCV` (`:1403`) delegates.
  - Bug: one attempt. Any mid-body error ends the answer with an error delta (`ans + "\n**ERROR**: ..."`;
    `AnthropicCV` sends the error only). This is the RC-212 class on the vision models, outside the RC-210/212 scope.
  - Note from the RC-211/218 design v2 (fork `379231125`): `GoogleCV`'s `async_chat_streamly` wrapper
    (`cv_model.py:1403-1409`) forwards without a close (the RC-211 class).
  - Production status: open.
- **RC-220 (fork, pre-existing: MWS and native Google stream body errors are not type-mapped; found 2026-11-19
  during the RC-210/212 fix; reported by the ragflow_p1 session):**
  - Where: `MWSChat._async_chat_streamly` (`rag/llm/chat_model.py`, about `:1700` after `4fba706e6`) and
    `GoogleChat._async_chat_streamly` (google-genai).
  - Bug: aiohttp `ClientPayloadError` and `asyncio.TimeoutError` classify as GENERIC, so they are not retried. The
    google-genai body error classes are unverified.
  - Both do get the retry-before-output rule through `Base.async_chat_streamly`.
  - Production status: open.
- **RC-221 (fork, pre-existing: the provider test-chat SSE reports a truncated reply as complete; found 2026-11-19;
  reported by the ragflow_p1 session):**
  - Where: `api/apps/restful_apis/provider_api.py:1222` and `api/apps/services/provider_api_service.py:1056`.
  - Bug:
    - `provider_api.py` drops every chunk that contains `**ERROR**`, then sends `data: [DONE]`. C1 yields cumulative
      text, so every chunk after the error contains it.
    - `provider_api_service.py` returns success on the first non-error chunk, so a later failure is never seen.
  - Production status: open.
- **RC-222 (fork, pre-existing, suspected: `dialog_service._drive_stream` can suppress outer text after tool answer
  deltas; found by sol r1 of the RC-210/212 design; reported by the ragflow_p1 session, 2026-11-19):**
  - Where: `api/db/services/dialog_service.py:5623` and `:5657`.
  - Bug: after a tool has supplied answer deltas, outer text can be suppressed, an error envelope included.
  - Not verified further by prod. Production status: open.
- **RC-223 (fork test isolation: two `test_structure_task_anchor_inv230.py` tests fail only in a combined run; found
  2026-11-19 by the ragflow_p1 session):**
  - `test_end_to_end_first_anchor_deleted_another_enabled_document_remains` and `test_end_to_end_all_anchors_deleted`
    fail with `ImportError: cannot import name '_struct_to_doc_storage_doc'`.
    - This happens only in the combined run of `test/unit_test/rag`, `agent` and `api/db/services`: 2 failed, 6460
      passed, also without the new RC-210 pin file.
    - The file alone passes 39/39. The symbol exists at `rag/advanced_rag/knowlege_compile/structure.py:953`.
  - Likely cause: another test stubs that module in `sys.modules`.
  - Lab note: in the lab's full vendored tree this file had 19 failures before RC-216 and none after.
  - Production status: open.
- **RC-224 (fork, pre-existing, prod + lab: `_strip_fallback_answer_text` collapses every paragraph break of a
  referenced answer to a space; found 2026-11-19 during the RC-201 browser check; root-caused; open):**
  - **Root cause (2026-11-19):** `api/db/services/vision_pipeline.py:6350` (`_strip_fallback_answer_text`, unchanged
    since fork `85042461e`, 2026-03-29; identical in ragflow_p1 and the lab vendor at `488e7379c`) ends with
    `re.sub(r"\s{2,}", " ", cleaned).strip()`. `\s{2,}` matches `\n\n`, so every paragraph break becomes one space; a
    single `\n` survives. `decorate_answer` calls it for every answer with references or knowledge
    (`dialog_service.py:3861-3862`), before the faithfulness check, so the stored and displayed final answer is flat.
    - Proof: that regex applied to the stub's answer plus the fallback markers reproduces the stored lab message byte
      for byte. The faithfulness request (stub seq 71) already carries the flat text; the window answers (seq 68–70)
      and the stub (direct probe, stream and non-stream) keep the newlines; `merge_window_answers` joins with `\n\n`.
    - Why prod shows it less since June: `_normalize_markdown_structure` (P10, 2026-05-22, `dialog_service.py:3903`)
      runs after the strip and splits inline headings and inline bullets back onto their own lines with blank lines
      (`vision_pipeline.py:436`). Prose paragraphs, numbered steps without a colon lead-in, and display math
      (`$$…$$` / `\[…\]` blocks) stay flat. That fits the prod data below: since June the flat answers are few and
      mostly carry no structure marks; prod's 0 "single `\n` only" in the recent 40 fits P10's output.
    - Effect: every referenced answer on this path loses its prose paragraph breaks; a display formula renders inline.
  - **Production steps (fix in the fork, then the lab vendors it):** in `_strip_fallback_answer_text` collapse only
    horizontal whitespace, e.g. `re.sub(r"[^\S\n]{2,}", " ", cleaned)`, keeping newlines (optionally fold 3+ newlines
    left by a removed marker to 2). Pins: paragraph breaks kept; a removed fallback marker still leaves single spaces;
    a display-math block keeps its own lines; a marker-only answer still strips to empty. Lab: vendor the fork commit
    (one unit, sol review), recreate api/ingestor/admin, re-run `audits/rc201_latex_20261119/smoke_render.py`.
  - **Production status: deployed 2026-11-19** at fork `3aad236e8` (operator OK; deploy record fork `3683072f4`,
    reported by the ragflow_p1 session): `docker restart ragflow_test` 12:32:17Z, healthz 200 at 12:32:33Z; the
    visual_graph typed executor restarted (server, common, graphrag, visual_graph running); the container's
    `vision_pipeline.py` md5 matches the repo; no ERROR or Traceback since the restart; `verify_vision_rebase.sh`
    EXIT=0 (invariant 246 block included); preflight 0 running docs. Smoke without a model call: the live decorate
    chain gives the expected text (marker removed, paragraph breaks kept, code fence intact). Not verified live: a
    real answer turn stored with `\n\n`. Answers stored before the deploy stay flat.
  - Earlier status (2026-11-19): fixed in code, fork `cdc76e8fb` (invariant 246), NOT deployed (restart needs
    the operator's OK; sol diff review r1 running). Scope correction from prod: the strip runs for every answer with
    reference chunks or knowledges (`dialog_service.py:3862`), not only on the vision path.
    - The fix differs from the suggestion above, which would still flatten code indentation and two-space hard breaks:
      no global collapse; `_marker_gap` replaces only a fallback-marker match plus its surrounding whitespace by the
      stronger break of the two sides (`\n\n`, else `\n`, else a space); the trail takes whole lines only, so the next
      line keeps its indentation; the final `.strip()` removes a gap at either end.
    - Files: `vision_pipeline.py`; pins `test/unit_test/api/db/services/test_strip_fallback_answer_rc224.py` (16; 9 of
      15 failed before); gate block in `scripts/verify_vision_rebase.sh`; record
      `audits/prodbug_round4_20261025/fix_RC224.md`. 4 mutants killed; `api/db/services` tree 1753 passed.
    - Lab: vendor `cdc76e8fb` (plus any review follow-up commit) as one unit.
    - Final fork commit `3aad236e8` (chain `cdc76e8fb` → `061b6b9dc` sol r1 → `3aad236e8` sol r2 closure; review cap
      reached; 34 pins, 15 mutants killed, `api/db/services` 1771 passed). It also changed `_dedupe_repetitive_answer`
      (drops only a substantive, non-heading, non-fence block; before, with breaks restored, it deleted a repeated
      `#### Dosage`, `**Indications:**`, `---` and a closing fence), `_dedupe_repetitive_sentences` (fences, table rows
      and headings verbatim; indentation and hard breaks kept) and `_is_fence_line`.
    - **Lab: vendored and deployed 2026-11-19** (merge `916a35230`, record `audits/rc224_vendor_20261119/`; sol SHIP
      WITH FIXES, record wording only, folded): verify ×3, smoke 3/3, logs clean; the stub-chat answer is stored with
      its `\n\n` breaks and the block formulas render on their own lines.
    - Remaining risk named in invariant 246 (all pre-existing):
      - the dedupes do not track `~~~` fences or fences of another backtick count (sol r2 reproduced text deletion;
        the parent commit has it too);
      - sentence dedupe drops a list line's `- ` bullet with a dropped first sentence;
      - sentence dedupe collapses repeated inner spaces;
      - a short custom `empty_response` (e.g. "not found") is removed from ordinary prose: markers match anywhere;
      - `_sub_outside_table_rows` (`vision_pipeline.py` ~:384) keeps the old `startswith("```")` fence test.
  - Prod invariant numbers (2026-11-19): 244 = RC-201, 245 = reserved for the RC-211/218 design, 246 = RC-224.
- **RC-225 (fork web, FORK-LOST, prod + lab: the fork dataset forms show raw `knowledgeConfiguration.*` keys; found
  2026-11-19 by the RC-204 browser check):**
  - The fork forms (`fork-profile/configuration/common-item.tsx`; prod `pages/dataset/setting/python/configuration/
    common-item.tsx`) translate keys upstream removed: `tocExtraction`/`tocExtractionTip` (the TOC switch label, removed
    with PageIndex in #18429 `cd8b33602`) and `chunkMethodTip` (`ChunkMethodItem` tooltip, removed by the "parsing
    mode" rewording #21408 `4cb2e5abf`).
  - Prod: its locales lack `tocExtraction` too (checked `ragflow_p1/web/src/locales/en.ts`), so the TOC switch label
    shows the raw key there; `chunkMethodTip` is still present in prod.
  - `enableAutoGenerateTip` exists in neither tree, but `EnableAutoGenerateItem` is never rendered (dead code, kept; a
    source-anchor test refers to it).
  - Also: `SymbolDomainItem` and `VisionRagSettings` call `t('common.pleaseSelect')` on the
    `knowledgeConfiguration`-prefixed `t`; i18next 23 returns the literal `knowledgeConfiguration.common.pleaseSelect`,
    so five select placeholders show it. Prod has the same calls (`python/configuration/common-item.tsx:257,364,408`…).
  - **Lab: fixed and deployed 2026-11-19** (branch `lab/rc225-toc-locale`, record `audits/rc225_locale_keys_20261119/`):
    the removed lines are restored verbatim in every locale; the placeholders use `useCommonTranslation`; pin
    `fork-profile/__tests__/locale-keys.test.ts` resolves every key the fork form files translate in its scope. Sol
    SHIP WITH FIXES (pin coverage), folded.
  - Production steps: restore `tocExtraction`/`tocExtractionTip` in prod's `knowledgeConfiguration` locales (text from
    upstream `cd8b33602^`), switch the `common.pleaseSelect` placeholders to `useCommonTranslation`, and add the same
    key pin over `pages/dataset/setting/python/configuration/`. Production status: open.
  - **Production status: ported in code 2026-11-19, NOT deployed** (fork `91cb0cd9b`, invariant 249; reported by the
    ragflow_p1 session): TOC keys restored in 11 locales, placeholders on `useCommonTranslation`, the pin
    byte-identical to the lab's (`python/__tests__/locale-keys.test.ts`). Prod's pin also caught `llmModel` (RC-227);
    prod adds it to en/zh. Live after the web/dist rebuild (operator OK pending).
  - **Production status: DEPLOYED 2026-11-20** with RC-207 (same rebuild, record prod `b4020531b`); the bundle's locales
    carry the `tocExtraction` keys. No browser check.
  - **Browser check 2026-11-20: PASS** (operator, after the 13:05Z build; record fork `88a6bade5`): the TOC switch
    shows "PageIndex", the Vision Model select shows "Please select".
- **RC-226 (fork web, pre-existing, prod + lab: block math renders at inline size; found 2026-11-19 during the RC-224
  browser check; confirmed in prod by the ragflow_p1 session):**
  - `preprocessLaTeX` (`web/src/utils/chat.ts`; prod `:117`, byte-identical since the RC-201 port `91a3ad1de`) turns
    `\[…\]` into `$$…$$` on one line. remark-math 6 reads `$$` math on one line as inline math, so rehype-katex never
    renders it in display mode: the formula is not centred and is set at text size.
  - Evidence (real pipeline, lab sources): `\[\frac{a}{b}\]` → `$$\frac{a}{b}$$` → no `katex-display`; `$$` on its own
    lines → `katex-display`. Browser: `audits/rc224_vendor_20261119/smoke/answer.png`.
  - First fix direction (superseded): emit block math as `\n$$\n…\n$$\n` (own lines). Rejected in the design: a `$$`
    fence without the list indent closes the `<ul>`, and model-written one-line `$$…$$` stays inline.
  - **Fixed in the lab, 2026-11-19** (merge `2d6ede1e7`, lab web `dist-2d6ede1e7`, rebase prompt L75, record
    `audits/rc226_display_math_20261119/`; sol design and diff reviews SHIP WITH FIXES, folded):
    - root cause in full: the sanitizer keeps only `language-*` on `code`, so rehype-katex renders display mode only
      for `pre > code.language-math`, which remark-math emits only for `$$` on its own lines;
    - new `web/src/constants/remark-display-math.ts` `remarkDisplayMath`, in `MarkdownRemarkPlugins` between
      `remarkMath` and `remarkBreaks`: a double-dollar `inlineMath` that is a direct child of a paragraph becomes a
      flow `math` node by splitting the paragraph. Math in phrasing, headings, table cells and paragraphs holding raw
      HTML stays inline; a leading BOM shifts the offsets by 1. `preprocessLaTeX` and the sanitizer are unchanged;
    - evidence: pins D1–D19, 13/13 mutants killed; full web Jest 224/224 suites; tsc 61 = baseline; render replay
      13/23 → 0/23 bad; RC-201 replay 0/8; XSS replay 0 survivors; browser (stub chat, free): 4 display + 1 inline
      formula, 0 KaTeX errors, the list-item formula stays in its `<li>`.
  - **Production steps** (the ragflow_p1 session owns them; `markdown-remark-plugins.ts` is byte-identical in prod):
    1. copy `web/src/constants/remark-display-math.ts` and `web/src/constants/__tests__/remark-display-math.test.ts`
       from lab `2d6ede1e7`;
    2. apply the same `MarkdownRemarkPlugins` change (`remarkDisplayMath` after `remarkMath`);
    3. run the pins and the full web Jest; run `render_replay_rc226.mjs` from the record against prod's tree (args:
       repo, node_modules, `web/src/utils/chat.ts`): expect `BAD=0/23`;
    4. build and deploy the prod web; check one answer holding `\[…\]` in the browser.
  - **Production status: deployed 2026-11-19** (fork `7cfe0ab28`, invariant 247; reported by the ragflow_p1 session).
    The port is byte-identical to lab `2d6ede1e7` (the three files `cmp`-checked by both sessions); pins 18/18; the
    lift-disabled mutant fails 12; `render_replay_rc226.mjs` on prod's tree `BAD=0/23`; full web Jest 106 suites, 653
    tests. Built inside `ragflow_test` at 12:38:09Z; the served `chunk/js/txt-preview-*.js` carries `remarkDisplayMath`
    and its `math-display` node. Not checked in a prod browser. Prod note: a host `npm run build` fails with EACCES
    (`web/dist` is root-owned after the gate's container build); build inside the container.
  - Evidence: the chat stub (script mode) answered three paragraphs separated by `\n\n`; the stub streams the text in
    whitespace-cut pieces that concatenate to it (`vision_sidecar/harness/chat_stub.py` `stream_pieces`). The stored
    session message (`GET /api/v1/chats/966f337e…/sessions`) holds the same text with every newline replaced by one
    space, then ` [ID:0] [ID:1] [ID:2]`. Screenshot `audits/rc201_latex_20261119/smoke/answer.png`: the block
    formulas render inline on the first line.
  - Prod check (ragflow_p1 session, 2026-11-19, read-only, Peewee read of the last 40 conversations, assistant answers
    of at least 400 characters, no content printed): 36 contain `\n\n`, 0 only a single `\n`, 4 none. The 4 flat ones
    (588–1265 characters) show no collapse marks (0 inline ` ## `, 0 inline numbered items, 0 double spaces, 1 weak
    inline-bullet hit), so they read as genuine single paragraphs. Caveat: which of the 40 took the vision answer path
    is not established. So prod generally keeps `\n\n`; the prod vision path specifically is unconfirmed.
  - Prod vision-path check (same session and method; the 11 dialogs over the 9 KBs with
    `parser_config.enable_vision_rag`): the collapse **did occur in prod, historically**. TCM long/flat answers by
    month: 2026-04 30/25, 05 45/25, 06 33/1, 07 36/5, 08 24/2, 09 15/0. `test_qdrant` 2026-03/04 heavily flat with
    inline structure marks (88). Since June the flat answers are few and mostly unmarked. Lead from prod (unverified):
    the drop lines up with claim-anchor attribution going default OFF on 2026-06-20 (fork `0b7099e5b`, `1ac111d14`,
    `84ac43121`).
  - Lab check of that lead (2026-11-19): ruled out as the lab cause. All three commits are ancestors of `488e7379c`;
    the vendored `citation_attribution.py` and `dialog_service.py` are byte-identical to `488e7379c`; and the stub chat
    `966f337e…` has `structured_citation_attribution = False` (`dialog_service.py:2268`). So the lab collapse comes
    from another stage (it is: see the root cause above).
  - Prod follow-up (same session, read-only): the flag is not stored per turn. Both prod "TCM" dialogs have no
    `structured_citation_attribution` key (default OFF since 06-20, no setting history). 9 flat TCM answers since
    June; stored message keys are only content/created_at/id/role. 2 carry a `citation_attribution` block with empty
    verdicts (06-08 `4e880c48`, `fallback_used` false; 07-09 `72d9e18e`, true; alignment by assistant ordinal is
    unverified). 7 of 9 still contain raw `[ID:` markers, as does the lab's collapsed answer (` [ID:0] [ID:1] [ID:2]`
    appended); `ead301a6` has an inline `##`; `4e880c48` (23,237 characters, no newline) predates 06-20. No stored
    evidence ties the post-June flat answers to claim-anchor. Shared trait worth testing first: flat answer + raw
    trailing `[ID:n]` markers.
- **RC-214 (lab vendor tooling: the vendor allowlist cannot carry the fork's test fixtures or scripts; found
  2026-11-18 during the RC-144 lab port):**
  - Where: `vision_sidecar/vendor_tool.py` `safe_name` allows only `.py` under the test roots, plus a fixed `EXACT`
    list of scripts.
  - Effect: vendored fork tests that read fixtures or scripts fail in `harness/forktest.sh`:
    - `test/unit_test/api/db/services/inv231_stub_turn_golden.json` (2 tests; they pass 90/90 when it is added on a
      scratch copy);
    - `test/fixtures/term_weight_oov.json` and `test/fixtures/mineru/bmw_page_chrome_content_list.json`;
    - `scripts/audit_vision_image_refs.py`, `scripts/purge_undeclared_metadata.py` and
      `scripts/backfill_text_provenance.py`;
    - `docker/jina_runtime/server.py`.
    These are 7 baseline failures plus the 2 from the RC-144 port
    (`audits/rc144_lab_port_20261118/forktest_default_*.txt`).
  - The fork test suite then reports failures that are not code defects, and a real regression in those tests stays
    invisible.
  - Fix direction (open, lab only): allowlist test data (for example `*.json` under the test roots and
    `test/fixtures/`), and the scripts the vendored tests execute, with a `test_vendor.py` pin. Then vendor them at
    the commits of the tests that read them.
  - Not a production defect.
  - **Fixed in the lab, 2026-11-19** (rebase prompt L72; record `audits/rc214_vendor_test_data_20261119/`):
    - The JSON test-data rule and 4 `EXACT` names are in.
    - The 7 files are vendored at their readers' commits: 6 at the base, and the golden at `488e7379c`.
    - In the 9 reader files, the default no-network run drops from 22 failures to 10.
    - The remaining 10 are not about missing files:
      - 3 need Redis, which the harness leaves unconfigured;
      - 6 need a config: with `--lab-services`, 5 of them pass, and 1 runs the script in a subprocess that cannot
        see the harness config;
      - 1 is RC-215.
- **RC-215 (fork test isolation: `test/unit_test/rag/conftest.py`'s `_StubPdfParser` breaks a deepdoc test in a
  combined run; found 2026-11-19 in the lab; pre-existing; open):**
  - `test_mineru_parser.py::test_media_context_preserves_image_payload_type` fails with `AttributeError: type object
    '_StubPdfParser' has no attribute 'extract_positions'` (`rag/nlp/__init__.py:1527`). That happens when it runs in
    one pytest session with the `rag/` tests.
  - Run alone, the file passes 41/41 (`audits/rc214_vendor_test_data_20261119/forktest_mineru_alone.txt`).
  - Both files are base blobs (`22bb64331`), so the fork has the same order dependency. Not run in production.
  - Effect: test-only. A combined fork test run reports a failure that is not a code defect.
  - Fix direction: the conftest stub gets `extract_positions` (a staticmethod with the real parser's contract), or
    is scoped to the `rag/` tests.
- **RC-216 (lab vendor coverage: fork tests of moved code are missing or stale in the vendor; found 2026-11-19 by the
  RC-134/RC-136 re-check and its sol diff review (F1, F4); lab only; open):**
  - Where: `vision_sidecar/manifest.json`. Per-file updates (RC-135, RC-144, RC-214, L73) move code to fork
    `488e7379c` but carry only the tests their closure names.
  - Stale: 14 base test files whose only fork change up to `488e7379c` is RC-166's test isolation (`d68f3aa18`),
    listed in `audits/rc134_136_pins_20261119/stale_test_enumeration.txt`. Most hunks are self-contained monkeypatch
    fixtures; `test/unit_test/conftest.py` needs `test/unit_test/_db_isolation.py`, which is not vendored. Without
    them a fork test run reaches for MySQL (the 19 `connection refused` failures in that record's
    `forktest_before.txt` were this shape).
  - Missing: 23 test files under `test/unit_test/` added by the fork up to `488e7379c` are not vendored, among them
    the inv-231 units (`test_evidence_units_inv231.py`, `test_grounding_{admission,fragments,packing,unit_locator,
    waves}_inv231.py`, `test_follow_up_units_inv231.py`, `test_llm_call_kind_inv231.py`), `test_db_isolation_rc166.py`,
    `_db_isolation.py` and tests of code still at the base (RC-146, RC-149, RC-156, RC-120, RC-185). Command:
    `git diff --name-only --diff-filter=A 22bb64331 488e7379c -- test/` against the manifest (35 absent, 12 of them
    `test/benchmark/eu_harness/`, outside the allowlist).
  - Effect: test-only. Vendored code at `488e7379c` runs in the lab without the fork's pins for it.
  - Fix direction: one unit that vendors the tests whose code is at `488e7379c` (per hunk), with `_db_isolation.py`
    and RC-166's conftest hunks, and a fork test run before and after. Tests of code still at the base move with
    that code.
  - Lab status (2026-11-19, merged `2a551f098`, deployed 08:39Z): fixed for the eligible files (record `audits/rc216_fork_tests_20261119/`, rebase prompt
    L74). 24 files at `488e7379c`; the full vendored tree goes from 182 failed, 7869 passed and 5 errors to 81
    failed and 8181 passed: unique failing ids 186 → 81, 0 new, 105 fixed, 0 isolation refusals.
    - Remaining, by design: the tests of code still at the base (`c05eedf06`, `563608d33`, `1904b91e6`,
      `c4ac83413`), `test_grounding_unit_locator_inv231.py`, the benchmark harness, and the RC-185 jina test.
    - Pre-existing: 15 files fail collection in the baseline (mostly `KeyError: 'hosts'`, RC-142's shape) and were
      excluded from both runs, so they were not re-collected after. 81 tests still fail; all of them failed before.
- **RC-203 (upstream web, suspected: `supportsSourceLocate` treats `htm` and `html` differently; found 2026-11-18):**
  - `web/src/utils/source-locate.ts:25` filters out only `'html'`, while `ExceptiveType`
    (`constants/common.ts:211-225`) also contains `'htm'`. So `htm` returns true and `html` returns false.
  - Read, not run in a browser. Production's list predates this code.
  - Fix direction: filter both, or decide that `htm` is locatable. An upstream PR candidate.
  - **Lab: fixed and deployed 2026-11-19** (merge `26f6b8fcf`, record `audits/web_upstream_small_20261119/`): the
    locate drawer renders neither type, so `HtmlExtensions = ['html','htm']` are excluded from locate; the document
    viewer opens both (it was blank for `htm`); review F3: `markdown-content` and `next-markdown-content` did nothing
    for an url-less html/htm citation, now `openCitedDocument` (one shared helper) opens it in the viewer. Sol SHIP.
  - Production: the locate code postdates prod's tree; not applicable until the upstream merge brings it.
- **RC-204 (upstream web, suspected: the Switch `useId` hides `FormLabel htmlFor`; found 2026-11-18):**
  - Upstream `ac4ae3dd4` (#18945) gives `ui/switch.tsx` its own `useId()` id. The `FormLabel` `htmlFor`
    (`ui/form.tsx:109`) then points at no element, so a switch in a form field loses its accessible name.
  - Read, not run. Production predates `ac4ae3dd4`.
  - Fix direction: keep the label from toggling (the purpose of #18945) without breaking the association, for example
    with `aria-labelledby`. An upstream PR candidate.
  - Also found: the forced id dropped every caller id, so `<Switch id><Label htmlFor>` pairs outside and inside forms
    (jsonjoy `boolean-editor`/`array-editor`, `agent-form` `airplane-mode`) lost name and label toggling.
  - **Lab: fixed and deployed 2026-11-19** (merge `26f6b8fcf`): `FormItem` records a mounted `FormLabel`;
    `useFormItemControl()` gives `controlId`/`labelId`; the Switch drops only the `FormControl`-injected id, keeps any
    caller id, and is named by a mounted FormLabel through `aria-labelledby` unless the caller named it. Sol SHIP WITH
    FIXES (F1 dangling IDREF, F2 caller id in forms), folded. Browser: 18/18 switches on the TCM settings page named,
    0 dangling.
  - Production: predates `ac4ae3dd4`; not applicable until the upstream merge brings it.

RC-193 to RC-200 are the gaps the ragflow_p1 fork unit for RC-149/156/157 records (invariant 241; reported by the
ragflow_p1 session 2026-11-17). Evidence for all eight, in ragflow_p1:
- `docs/develop/audits/rc149_file_commit_authz/plan.md` and `code_review_sol_r1.md`;
- the pin files `test/unit_test/api/db/services/test_file_commit_authz_rc149.py` and
  `test/unit_test/api/apps/services/test_file_manager_container_rc156.py`;
- the audit entry "2026-11-17 — RC-149/156/157" in `vision_rag_phase1_audit.md`.

- **RC-193 (fork: a commit target's ancestors between the target and the commit folder are not checked for tenant or
  kind; severity low):**
  - A u1 file under a u2 folder inside the commit folder is accepted. Pin P-T12 documents this as lab parity.
  - It needs a mixed-tenant tree. Prod has 0 such rows (OP2).
  - Fix direction: check tenant and kind on every ancestor up to the commit folder. Apply the same rule to the lab.
  - Lab: fixed 2026-11-27, merged `b97c6f682` (`998ad6134`, branch `lab/rc193-fix`); deployed 2026-11-28 09:02Z
    (binary `06dbb076`; live commit chain in the smoke). `authorizeCommitTargets` (`internal/service/file/file_commit.go`, new G2a `commitAncestorsInTenant`)
    refuses a row-writing target unless every row between it and the commit folder is a folder (`type == folder`) of
    the commit folder's tenant; the answer is the plain denial of a file outside the folder (404). It runs on the rows
    the locking ancestry walk already holds (no added read), after G1 and before G3 and any object write. Not judged:
    an ancestor's `source_type` (fork plan Q3: `.skills`/`.knowledgebase` intermediates stay accepted), the commit
    folder's own ancestors, delete-only IDs. Pins P24 (13 cells × add/modify/rename, SQLite and MySQL), P25, P26; 7
    mutants killed; astra SHIP (no findings). The fork's P-T12 cell is reversed in the lab as cell A4.
    - Answer change (not a new refusal): a commit above a team member's upload chain (member root → `.knowledgebase`
      (member) → dataset folder (owner)) now answers 404 where it answered 400 not-LOCAL; those targets were refused
      before. Fork mirror steps were sent to the ragflow_p1 session 2026-11-27.
  - **Production status:** open (fork track A of the 2026-11-27 window). **FIXED in the fork 2026-11-27** in
    `8d891d91b` (invariants 266-270): the lab's final rule, applied in phase B on the locked rows; the team-upload
    chain answers 102 before and after. **DEPLOYED 2026-11-27 19:51:35Z** (batch 1, `32e0cbfe3`).
- **RC-194 (fork O6: the file-manager move and delete authorise only the top-level sources, and the move compares
  tenants only at the top level):**
  - Descendants of another tenant inside a moved or deleted folder are not authorised.
  - Plan §2 (P5, P6) defers this to the O6 unit. Prod has 0 mixed-tenant rows.
- **RC-195 (fork D10: the file-manager delete silently skips `knowledgebase` and `skill_space` rows instead of
  refusing them):** the caller is not told. Operator question OP4 is undecided.
- **RC-196 (fork: a folder move can stop part-way, pin P-M8):**
  - A move stops with "Name already exists in the destination." when the source holds a same-named file and folder,
    or when a row is created in the destination concurrently.
  - The partial state is the same as today's other mid-move failures. This is a new failure trigger, not an
    authorisation hole.
  - Partial-move recovery belongs to the storage unit (RC-153/164).
- **RC-197 (fork: an upload refusal can come after earlier files of the same request were written; pins P-U11 and
  P-U13):**
  - Under a concurrent writer, the in-loop name refusal can come after earlier files of the same upload are written.
  - The same happens for names that are equal only under `utf8mb4_0900_ai_ci` beyond case and accent folding (for
    example ß and ss).
  - The refused file itself writes nothing.
- **RC-198 (fork, RC-158 residual):** commit rows that already share a `create_time` keep an unordered head; only new
  commits are ordered. Prod has 0 commit rows today.
- **RC-199 (fork: real MySQL locking and deadlocks are not exercised by the RC-149 pins):**
  - The SQLite pins check call order with spies, including a `FOR UPDATE` spy.
  - A residual deadlock candidate: the folder de-duplication blocks in `file_service.py` (around :336, :374 and :413)
    update children by `parent_id`, then delete the duplicate folder. A commit on such a folder can meet them; the
    commit then answers "busy" (103).
  - Fix direction: a MySQL integration pin for the commit against concurrent de-duplication.
- **RC-200 (fork: X7 and X8 from the RC-149 plan, unchanged and still open):**
  - X7: `create_commit` runs on the event loop.
  - X8: the error repr reaches the client through `server_error_response`.
- **RC-189 (fork tests: `test_update_document_name_only.py` (2 tests) fails with ImportError, `merge_parser_config`
  cannot be imported from `api.db.services.document_service`; reported by the ragflow_p1 session 2026-11-17):** stub
  drift, the same with and without the RC-166 guard. Fix direction: point the test at the current module, or delete it
  if the behaviour moved. (Also fixed, for the record: the `_make_pkg_stub` dunder answer that stubbed torch for every
  later test.) Observed again by the ragflow_p1 session on 2026-11-18, during RC-144, with the same error
  (`(unknown location)`). It is identical on a clean HEAD worktree, run alone or in a suite, and was not caused by
  RC-144. Production status: open.
- **RC-190 (fork data: the TCM Test dataset's `knowledgebase.embd_id` (2c388462…) points to a `tenant_llm` row of type
  `ocr` (MinerU), not an embedding model; reported by the ragflow_p1 session 2026-11-17; not chased):** Fix direction:
  trace how the id was written, and which embedding model the dataset's chunks were actually encoded with.
  - Check (ragflow_p1 session, 2026-11-17; read-only plus 4 encodes on the fixed runtime): the text chunks were encoded
    with jina-embeddings-v4 despite the OCR `embd_id`.
    - The stored dense vectors are 2048-d. On 4 chunks created 2026-11-14, cosine against fresh v4 passage encodes was
      0.963, 0.975, 0.991 and 0.995; a different model would score near 0.
    - The vision collection is a 128-d multivector, the v4 multivector shape.
    - The `embd_id` resolves through an untraced fallback, so RC-190 stays a config and display defect.
    - The longer chunks score lower, which fits RC-185's degraded positions. That is not proof.
  - **Status: suspected false positive, pending review** (ragflow_p1 session, 2026-11-17). TCM Test's `embd_id`
    resolves through `tenant_model` to the jina-hf-runtime instance. The "OCR row" match came from comparing the
    `embd_id` string with `tenant_llm.id`: MySQL coerced the string to the integer 2. Evidence:
    ragflow_p1 `docs/develop/audits/rc185_reencode_20261117/enumeration.md` (uncommitted, under sol review). Close it
    once the review confirms.
  - **CLOSED 2026-11-17: false positive.** sol r1 confirmed that `TenantModelService` resolves the UUID first
    (`tenant_model_service.py:618-665`), so the path is jina-hf-runtime. Evidence: ragflow_p1 `7fa0a8794`
    (`docs/develop/audits/rc185_reencode_20261117/enumeration.md`).
- **RC-185 (High; production `jina-hf-runtime` encodes with degraded rotary positions after any CPU fallback; found by
  the lab U0b implementer 2026-11-17, end-to-end on GPU; the lab session confirmed the restore line and the log count,
  read-only; fork code; pre-existing; not fixed):**
  - Where: `docker/jina_runtime/server.py:301`, inside `_encode_with_cpu_fallback`. The restore after a GPU
    out-of-memory error, `MODEL.to(DEVICE, dtype=DTYPE)`, casts every floating buffer to bf16, including the rotary
    `inv_freq` buffers that `from_pretrained` keeps in fp32. The cast to CPU at `:297` sends them through fp32 first.
  - Effect: once a process has fallen back, every later encode uses rounded rotary positions until restart. The vision
    rotary builds `arange(seqlen, dtype=inv_freq.dtype)` in bf16, which rounds patch positions above 256, so image
    tokens drift. Text drifts slightly.
  - Evidence (lab U0b, `audits/deprecated_colpali_20261116/`; harness `tests/e2e_stream.py` in commit `1c8e19225`):
    - A fresh load of production's own image and code is bit-identical to the lab's native loader, end to end.
    - The live runtime's vectors differ from the fresh load: page 0 cosine mean 0.944, min 0.026.
    - A fresh load with only its floating buffers cast to bf16 equals the live vectors bit for bit.
    - The current process started 2026-10-29 13:58:59Z, and its first fallback was 14:08:35Z. `docker logs` holds 424
      fallback lines.
  - Consequence: page and text vectors encoded by production (and by the lab, which uses the same runtime through its
    egress) after the first fallback of each process lifetime are degraded against the model's intended output.
    Stored vectors are expected to be mixed; they were not checked.
  - Fix direction:
    - The restore moves parameters only, or restores each buffer to its original dtype. Add a pin that an
      OOM→CPU→GPU round trip leaves every buffer's dtype and value unchanged.
    - Restart the runtime after the fix.
    - Re-encoding the datasets ingested after a fallback is the operator's decision.
    - The lab's native runtime (U0b) carries the same restore line but runs with `HF_RUNTIME_CPU_FALLBACK=0`. Fix it
      the same way before any production use of U0b.
  - Production fixed 2026-11-17 (ragflow_p1 session, operator OK). `_snapshot_dtypes` records each tensor's dtype at
    load, and `_restore_to_device` restores each tensor with its own dtype, one at a time. 3 pins pass and 4 mutants
    are killed. `jina-hf-runtime` was restarted 16:18:12Z (healthy 16:18:48Z). Not yet proven after a real fallback;
    the lab U0b gate against the fresh process is the end-to-end check. Re-encoding: the operator chose to scope it
    first, and the prod session is counting affected documents.
  - Lab copy fixed in U0b (`eaac42c51`, `_place_model`; pins and mutants X1/X2).
  - Deployed in production (fork `d68f3aa18`, invariant 238). The U0b gate showed 161/161 bit-identical on the fresh
    process.
  - Re-encode scope (read-only, by the ragflow_p1 session): 20 production documents were processed in the degraded
    window, 2026-10-29 14:08:35Z to 2026-11-17 16:18:12Z:
    - TCM Test: 17 documents, 157,522 chunks;
    - TCM: 3 documents, 3,566 chunks.
    The re-encode itself is the operator's decision.
  - Lab: lab ingests in the same window also encoded through the degraded runtime (via the egress). Lab vectors are
    not counted yet.
  - Production adopted the U0b native loader 2026-11-17 19:28:56Z (`rf-jina-native:1269ffd19f75`; fork `9d657566c`,
    invariant 239; revision 853c867b, bf16, batch 1, CPU fallback on; old container kept stopped for rollback).
    Before/after capture: 140/140 arrays bit-identical.
  - Re-encode scope, corrected (ragflow_p1 enumeration 2026-11-17; under sol review): much larger than 20 documents.
    Still only the TCM Test and TCM datasets, but it covers:
    - their chunk, artifact-group and TCM visual-graph text vectors (about 505k);
    - every vision point of both datasets (about 139k).
    The TCM visual graph needs a rebuild, because its edges were chosen with degraded vectors.
  - Final scope (ragflow_p1 `7fa0a8794`, sol r1 corrections applied). Only TCM Test and TCM are affected; a rescan of
    693,047 points found no other dataset.
    - 504,743 text vectors:
      - chunks 158,092 (W6 heading-prefix 117,347, W1 plain 40,745);
      - artifact-group text 29,252;
      - TCM visual-graph entities and relations 317,399.
    - 139,431 vision vectors: TCM Test 132,651 plus 1,055 pooled groups, and TCM 5,725.

Checked and not registered (2026-11-01):
- F-SET-4 F4: the fork recomputes `tenant_embd_id` for an empty `embd_id` on a dataset update, and a fork create
  without `embd_id` stores NULL. Recorded in `r35_3b/fset4a_builtin_design.md` as pre-existing with no effect on data;
  not re-verified in fork code.
- F-SET-4: the fork's own TOCTOU between the 1 + n scrolls of the chunk check route — a read-only consistency race
  with no write; not a defect worth a fix.
- Display-panel stitch failure falling back to OCR-only (`artifact_enrichment.py` ~1496): documented best-effort
  behaviour, logged.
- Connector rebuild purge tenant (D15 silent-blend item 4, 2026-11-03). Fork: `FileService.delete_docs` resolves each
  document's tenant again (`file_service.py:770`), so the purge hits the dataset owner's index. Lab:
  `RebuildConnector` purges with `connector.TenantID` (`internal/service/connector.go:1121`), but the only
  `connector2kb` creator (`internal/dao/connector.go:144`) requires that tenant to equal the dataset's, and
  `internal/admin/user_delete.go` only deletes. A cross-tenant binding is therefore unreachable.
- rc3 metadata summary with empty `doc_ids` reads a whole fork dataset's doc-meta through the Go route
  (`d15_invariant_verification.md` §4). Read-only, the caller is authorised, and it is lab-only, so not a fork defect.
- rc3 `repairDuplicateIngestionTasks` (`internal/dao/migration.go:293`) deletes older terminal duplicates without
  `purgeTaskState`, which leaves their Kvrocks manifests behind. This matches upstream, it is cosmetic and lab-only,
  and the lab DB has no duplicates (2026-11-03).
- Docling temp-file name collision (candidate, 2026-11-06; found by the lab VG slice's U12, mechanism traced in the
  fork, occurrence not observed). `DoclingParser` writes the document bytes to `<output_dir>/<Path(filepath).name>`
  (`deepdoc/parser/docling_parser.py:1363-1374`). `output_dir` is `DOCLING_OUTPUT_DIR`, or `.docling_tmp` under the
  working directory (`rag/app/naive.py:317`), so one directory is shared by every parse in a container. Two documents
  with the same basename, parsed at the same time (in different datasets, or in different folders, as `a/x.pdf` and
  `b/x.pdf`), can overwrite or delete each other's input. Run one after the other, they do not collide: the file is
  deleted after each parse (`DOCLING_DELETE_OUTPUT`, default 1). Fix direction: a per-parse temporary directory. Not
  fixed in the lab or the fork.
- D16 OBS-1 (2026-11-08, `d16_invariant_verification.md` §6): the lab's `common.SuccessNoMessage` writes `data:null` for
  nil data, where the fork's `get_result` omits the key. Lab wire detail, unchanged since rc3, and no known success
  caller passes nil data. Not a fork defect.
- D16 N2 (2026-11-08, `d16_invariant_verification.md` §8): v1.0.0 made the lab file-manager upload rule 255
  characters (was 255 bytes), so a name up to 1020 bytes can be linked into a fork dataset and the sidecar then
  refuses it with `source_name`. The fork's file-manager upload has no byte check either (`file_api_service.py:78`);
  its byte check runs on document upload and URL download only. A lab-boundary refusal assigned to upstream's rule by
  operator decision O-a, not a fork defect.
- Upstream agentic search modes inverted (lab-only, 2026-11-10; found by WP3 U5, confirmed by review r1). Go's
  `NewAgenticSearchTool` (`internal/agent/tool/agentic_search.go:74-79`) passes `vector_search` keyword weight 1.0 and
  `bm25_search` 0.0, but `RetrievalRequest.KeywordsSimilarityWeight` is the keyword weight (`retrieval_nlp.go:295,
  464-473`: 1.0 = keyword-only). So `vector_search` runs keyword-only and `bm25_search` vector-only on plain datasets;
  on fork datasets `vector_search` is refused `lexical_only` and `bm25_search` served dense-only (pinned by
  `TestAgenticSearchToolsOverAForkSet`, which must flip with the fix). Production has no such tools (grep of ragflow_p1
  `agent rag api`), so not a fork defect. Fixed in the lab 2026-11-10: the tool keeps the mode's vector weight and sends
  its complement as the keyword weight (this also moves `hybrid_search` from keyword weight 0.3 to 0.7, the vector
  weight 0.3 its comment names); pins `TestAgenticSearchModeWeights`, `TestAgenticSearchToolsOverAForkSet`; rebase
  invariant L42.
- Agentic `hybrid_search` ignores a missing embedding model (lab-only upstream candidate, 2026-11-10, review of
  09912fafe). Upstream's Python source (`4e78f1f440:rag/advanced_rag/harness/tools/search.py` ~203-213) sets
  `vector_weight = 0.3 if embd_mdl else 0`; the Go tool always sends keyword weight 0.7
  (`internal/agent/tool/agentic_search.go`). Not reached on fork datasets (the route resolves the embedder). Not fixed.
- Fork defect candidate (2026-11-10, WP9 enumeration v2 §9 RC-a, verified in ragflow_p1): corpus coverage reports
  failed probes as corpus gaps. `api/apps/restful_apis/coverage_api.py:124-131` logs and skips every probe exception; a
  concept whose queries all failed keeps `best_rank` 0, is bucketed `absent` (`:172-176`) and the job ends `done`
  (`:195`); GET coverage returns no failure count. An embedding or doc-engine outage reads as missing content in the
  Corpus-gaps tab. Fix direction: count failed queries per concept, give a concept with no successful query its own
  bucket (or fail the job), return the failure count. Not fixed in the fork; the lab port (WP9) must not inherit it.
  Production fix steps (ragflow_p1 `6f41f2088`):
  1. `coverage_api.py` `_probe_concept` (:115-144): count the queries whose `_retrieve` raised (the `except` at
     :127-129) and return them as `failed_queries` in the row.
  2. `_run_coverage_job` (:172-182): bucket a concept with `failed_queries > 0` and no hit at rank ≤
     `COVERAGE_COVERED_RANK` as `unprobed` (its best successful rank kept in the row), never `absent` or `weak`; add
     `summary.unprobed`, `buckets.unprobed` (sorted by concept) and a top-level `failed_queries` to `job["result"]`.
  3. When no probe query of the whole run succeeded, end the job `error` "every probe failed: <first failure>"
     instead of `done` (:195).
  4. Corpus-gaps tab (`web/src/pages/dataset/corpus-gaps/index.tsx` :24-30, :159-174): show the `unprobed` bucket and
     the failure count.
  5. Pin: a retrieval stub that raises for one query of a concept (→ `unprobed`, `failed_queries` 1), for one query
     beside a rank-7 hit (→ `unprobed`, `best_rank` 7) and for every query (→ job `error`); mutate each branch.
  Lab fix: WP9 U8 (`b8d04b5bf`, phase B r1 `961dc9ac1`): `internal/forkeval/jobs` buckets as above and also retries
  transient worker failures before a query counts as failed. Pins `TestCoverageFailedQueries` (J4, J5, J5b),
  `TestCoverageAllUnprobedIsDone` (J5c), `TestCoverageEveryProbeFailed` (J9), `TestCoverageOutputBoundaryIsPerQuery`
  (J7c); mutants U8-7..U8-9 killed (`audits/readiness_20261107/wp9_mutation.md`). Wire change: `wp9_design.md` §8
  items 1 and 8; rebase invariant L43.
- Fork defect candidate (2026-11-10, WP9 enumeration v2 §9 RC-b, verified in ragflow_p1): direct citation feedback
  answers code 100 for a list/object `citation_index`. `api/db/services/eval_feedback_service.py:186` calls
  `int(citation_index)`; the TypeError escapes the route's `except ValueError` (`api/apps/restful_apis/chat_api.py:1536`)
  and the global handler logs a traceback and answers 100. The session-message route validates the same field with
  `except (TypeError, ValueError)` (`:1484-1489`). Fix direction: validate as that route does, answer 102. Not fixed.
  Production fix steps (ragflow_p1 `6f41f2088`):
  1. `chat_api.py` `direct_citation_feedback` (:1511): before `build_direct_feedback_entry` (:1530), coerce
     `citation_index` when it is not `None` with `int()` under `except (TypeError, ValueError, OverflowError)` and
     answer `get_data_error_result(message="citation_index must be an integer")`; pass the int to the builder.
  2. `citation_feedback` (:1484-1489): add `OverflowError` to the same `except`, so a JSON `Infinity` answers 102
     instead of 100.
  3. Pin: R10 with `citation_index` `[1]`, `{}`, `"x"`, `NaN`, `Infinity` → 102 with that message and nothing
     appended; `"2"`, `2.0`, `true` → stored as the int; R9 with `Infinity` → 102.
  Lab fix: WP9 U6 (`8f609cc63`) and U9 (`87f26315f`): the builder and the R10 route coerce as R9 does and answer 102
  "citation_index must be an integer" for a list, object, unparsable string, NaN or ±Infinity; R9 answers the same for
  ±Infinity. Pins `TestDirectFeedbackIsTheForks` (S5, mutant U6-17 killed), `TestCitationFeedbackIsTheForks` (R9
  ±Infinity, D4), `TestDirectCitationFeedback` (R-g)
  (`audits/readiness_20261107/wp9_mutation.md`). Wire change: `wp9_design.md` §8 item 4; rebase invariant L43.
- Fork defect candidate, rf-chat (2026-11-10, WP9 enumeration v2 surprise 8, verified in `/home/jo/rf/rf-chat` HEAD
  f80c0b2): rf-chat reads RAGFlow refusals by HTTP status only, but the fork refuses with HTTP 200 and `code` 102
  (`api/utils/api_utils.py:57-60,123-135`). `_rf_json` returns `resp.status_code` (`rf_chat/web/app.py:308-330`), so a
  refused citation feedback is still cached as accepted (`:1298-1301`), and a refused `gold_cases` read is parsed as an
  empty history instead of `history_status: "incomplete"` (`:1369-1373`). Fix direction: treat a non-zero `code` in the
  JSON body as a failure in `_rf_json` callers. Not fixed.
- Fork defect candidate (2026-11-10, WP9 U10 enumeration v2 S5(a), sol-confirmed, spot-checked in ragflow_p1): the
  abstain export keeps stale records for a re-scanned document that now yields zero candidates.
  `merge_exported_candidates` (`api/db/services/artifact_gold_service.py:197-220`) takes the re-exported documents from
  the fresh records only (`refreshed_docs`, :208) and keeps every prior record of any other document (:210-213), against
  the export's contract "drops candidates whose parse generation is stale" (`scripts/export_abstain_candidates.py:14-15`).
  A reparse that removes the candidates leaves records with a stale generation, stale `crop_img_ids` and human labels,
  which `labelled_records` (:255-258) feeds to `run_abstain_ab.py`. Fix direction: pass the scanned `doc_ids` (export
  :47-53) into the merge and drop prior records of every scanned document without a fresh record; keep unscanned (not
  DONE / deleted) documents as now. Not fixed in the fork.
  Lab fix: WP9 U11 (2026-11-11): the Go merge `abstain.MergeExport` keeps a prior record only when its document was
  not scanned (U11b, 02e29f9f2), and `--fork-abstain=export` passes every document whose discovery ran, zero
  candidates included (U11f, 3130eda12). Pins AE-5 (merge), AX-5b (export end to end). The production fix steps above are unchanged.
- Fork defect candidate (2026-11-10, WP9 U10 enumeration v2 S11, sol-confirmed, spot-checked): the abstain A/B sends
  sorted member ids next to reading-order crops. `build_candidate_record` stores `canonical.member_ids` sorted
  (`artifact_gold_service.py:70`) but `crop_img_ids` in reading order (:187, from `artifact_enrichment.py:684-695`);
  `scripts/run_abstain_ab.py:45` pairs them, and the prompt (`rag/prompts/artifact_group_adjudication.md`) says the ids
  match the crops. Whenever lexical and reading order differ the model is told crop i is the wrong member, so the A/B's
  merge/split measurement runs on misaligned input. The production lane is unaffected (discovery order, :684). Fix
  direction: persist the reading-order member ids in the record (generator_version bump) and build A/B candidates from
  them. Not fixed in the fork.
  Lab fix: WP9 U11 (2026-11-11): the sidecar's abstain export stores `crop_member_ids` (discovery order, right after
  `crop_img_ids`) with `generator_version` `p2-4a-2`, and the A/B builds its candidates from them; a labelled record
  without a valid `crop_member_ids` is refused (U11c, 1bd56996f; U11f, 3130eda12). Pins AX-6 (export record), AB-5 (A/B sends the
  crop-order ids). The field name may diverge from a later fork fix (rebase reconciles it, U12 L43). The production
  fix steps above are unchanged.
- **RC-227 (upstream web, latent, prod + lab: `LLMModelItem` falls back to a locale key that never existed; found
  2026-11-19 by the ragflow_p1 session's RC-225 pin):**
  - Where: lab `web/src/pages/dataset/setting/fork-profile/components/llm-model-item.tsx:76` `label ??
    t('llmModel')` under the `knowledgeConfiguration` prefix (`:54`); `knowledgeConfiguration.llmModel` is in no
    locale (upstream `591ea7a96`). Prod has the same component.
  - Unreachable today: both callers pass `label` (`graph-rag-form-fields.tsx:167`,
    `configuration/common-item.tsx:1910`). A caller without one would show the raw key.
  - The lab pin `fork-profile/__tests__/locale-keys.test.ts` scans `configuration/` only (`:30`), so it cannot see
    `components/`.
  - Production status: fixed in code with RC-225 (`91cb0cd9b`: `llmModel` added to en 'LLM' and zh '大语言模型'), not
    deployed (web/dist rebuild waits for the operator's OK).
  - **Production status: DEPLOYED 2026-11-20** with RC-225 (same rebuild, record prod `b4020531b`); the bundle carries
    `llmModel` "LLM"/"大语言模型". No browser check.
  - **Fixed in the lab, 2026-11-19** (merge `8c871ebcb`, lab web `dist-8c871ebcb`, rebase prompt L77; review in-model
    fallback because Codex was unavailable, SHIP):
    - `llmModel` added to en ('LLM') and zh ('大语言模型'), the same values as prod;
    - the pin now scans `configuration/` and `components/`. It skips `t('key', '<string default>')`: i18next renders
      the default, not the key. A call with an options argument must still resolve. Two shape pins cover this;
    - evidence: before the locale lines the widened pin failed only on `llm-model-item.tsx`
      (`knowledgeConfiguration.llmModel`); after, 33/33. Mutants killed: en key removed, default skip removed. Jest
      `fork-profile` + `locales` 16 suites/121 tests, oxfmt clean, tsc 61 = baseline. The served bundle's en locale
      carries the key.
- **RC-228 (fork web, pre-existing, prod + lab: the Docling OCR options have no locale keys; found 2026-11-19 by the
  RC-227 review):**
  - Where: lab `web/src/pages/dataset/setting/fork-profile/components/ocr-options-form-field.tsx:93-180`, prod
    `web/src/components/ocr-options-form-field.tsx`. The 13 `knowledgeConfiguration.ocr*` labels and tips
    (`ocrModeInherit` … `ocrScanPolicyTip`) are in no locale. Each call passes an English default, so every language
    shows English; no raw key is shown.
  - Impact: cosmetic, zh and other non-en users only, and only when the layout parser is Docling.
  - Fix direction (prod and lab): add the 13 keys to en and zh, then make the RC-225/227 pin treat a string default as
    resolved only when the key exists in en.
  - Production status: open, not started (ragflow_p1 session, 2026-11-20). Prod's pin
    (`python/__tests__/locale-keys.test.ts`) scans `configuration/` only, so it needs no string-default skip yet; if it
    is widened to cover `ocr-options-form-field.tsx`, the lab's skip rule comes with it.
  - Lab: scheduled as W6 f2 unit U2 (`audits/w6_f2_gap_20261120/enumeration.md`).
  - **Lab: FIXED and deployed 2026-11-20** (merge `8a3b1fb93`, lab web `dist-8a3b1fb93`, record
    `audits/w6_f2_gap_20261120/u2_record.md`): the 13 keys in en and zh with prod's values (zh `ocrLanguageModeTip` as
    revised in fork `10bd7a216`); the lab pin has no string-default skip and requires en for every key in both fork
    trees, with a zh ratchet (RC-231). Served locale chunks carry the keys.
  - **Production status: fixed in code 2026-11-20, NOT deployed** (fork `b1f45ee4d`, invariant 249 and its gate block
    extended; reported by the ragflow_p1 session): the 13 `knowledgeConfiguration.ocr*` keys in en (values = the
    component defaults) and zh; prod's `python/__tests__/locale-keys.test.ts` also reads
    `components/ocr-options-form-field.tsx` and requires every key in en and zh, with no string-default skip. Web Jest
    109/688, tsc 0, 2/2 mutants killed; gate block passes on the tree, fails on HEAD. Review in-model fallback (Codex
    unavailable), SHIP. Live after the next web build in `ragflow_test` (operator OK pending). Lab U2 takes prod's zh
    values and drops the string-default skip for this file once the keys exist.
  - **Production status: DEPLOYED 2026-11-20** (reported by the ragflow_p1 session; audit record fork `919be195f`):
    operator OK, `npm run build` in `ragflow_test` at `b1f45ee4d`, EXIT=0, `dist/index.html` 10:29:48Z, no restart.
    Evidence: served index md5 equals dist; locale-en carries `ocrModeInherit:"Use dataset setting"`, locale-zh
    `ocrModeInherit:"使用知识库设置"`. No browser check.
  - **Grok review 2026-11-20** (reported by the ragflow_p1 session): `b1f45ee4d` SHIP WITH FIXES. zh
    `ocrLanguageModeTip` now reads '自动模式会在 OCR 之前识别页面的书写系统，结果不明确时停止处理并等待审核。' (the old
    页面文字 read as "the text on the page", not "page script"); the other 12 zh values are unchanged. Fork `10bd7a216`
    (gate block 248 also now needs `RehypeSanitizeAssistantMarkdown` at least twice per renderer), live with the
    13:05:44Z build (record `2dc630cf7`). Lab U2 takes this value (verified in prod `zh.ts:631-632`).
  - Browser check 2026-11-20 (record fork `88a6bade5`): the zh OCR block was not tested (operator could not, and
    deprioritised it); the evidence stays the Jest pin and the bundle grep.
- **RC-229 (upstream web, pre-existing, prod + lab, Low: `<source srcset>` in assistant markdown keeps any URL scheme;
  found 2026-11-20 by the ragflow_p1 session's Grok review of `91cb0cd9b`):**
  - Where: lab `web/src/constants/markdown-rehype-plugins.ts:18-46` (`MarkdownSanitizeSchema`), prod the same schema.
    It spreads hast-util-sanitize's `defaultSchema`, which allows the `source` tag with `srcSet` (`schema.js:62`) and
    filters protocols only for `src`, `href`, `cite` and similar; react-markdown's `urlTransform` does not see
    `srcset` either. So `data:` and `javascript:` values survive on `<source srcset>` (verified in the lab schema and
    the lab's hast-util-sanitize copy, 2026-11-20).
  - Impact: Grok rates it not a script or navigation sink (an image candidate inside `<picture>`); a `data:` image or
    a remote tracking image can still load from assistant output.
  - Fix direction (prod and lab): drop `srcSet` from `source` in `MarkdownSanitizeSchema`, or give `srcSet` the `src`
    protocol list; pin it in `constants/__tests__/markdown-sanitize-schema.test.ts`.
  - Production status: open; the fix (`source: []` and the pin) is queued and lands after the operator's RC-232b
    decision (prod session, 2026-11-21).
  - **Lab: DEPLOYED 2026-11-21** (merge `7a704da19`, web `dist-7a704da19`; record `audits/rc229_srcset_20261121/`):
    `attributes.source: []` (deletion, not a protocol list: hast splits `srcSet` on commas and `data:` URLs contain
    commas). Pin `markdown-sanitize-schema.test.ts` (mutant killed); real-package replay `srcset_replay.mjs` 5/5
    attack shapes survive before, 0 after. sol r1 SHIP: no other URL attribute of the effective schema escapes both
    the protocol rules and `urlTransform` (`longDesc` on img has the protocol rule only, non-executing). The prod
    schema is the same, so the same one-line change and pin apply.
