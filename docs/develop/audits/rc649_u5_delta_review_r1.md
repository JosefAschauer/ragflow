# RC-649 U5 delta review r1 (2026-12-13)

Reviewer: codex gpt-6.1-terra (profile: default), verified and extended in-model by the codex-code-reviewer agent.
Scope: `docs/develop/audits/rc649_u5_delta_20261213.md`, narrow questions 1-4 only. Code at `spike/go-qdrant-rc1`
f133180327. Read-only; no pins were run (they do not exist yet), RED claims are by code trace.

## Impact checked

- `processBatch` classification and dispatch (`consumer.go:682-1330`): codegraph `explore` (Codex) plus direct reads.
  Readers of a completed entry's `Variants`: `prepareWikiContributionDiff` (`wiki_contribution.go:374`),
  `wikiOnly` (`consumer.go:815-825`), `productsForVariants` (`:943`, `:1681-1696`), `completedDocsWithoutNavInput`
  (`:970`, `:1337-1355`). `disabled[].Variants`: not read (retraction by id, `:804-808`).
- Raw-entry `Variants` readers outside `processBatch`: `taskTypesForEntry` (`dataset_log.go:103`) and the compile-log
  rows (`dataset_log.go:195`), reached from `processClaim` (`consumer.go:297-298`) and `processBatch:690`. Logging only.
- `PublishEnabled` / `PublishDisabled` / `PublishDeleted` (`event.go:122-151`); the status-event variant source
  `documentKnowledgeCompileTypes` (`knowledge_compile_status.go:59-99`).
- Writers of document-level `compile_kwd` rows: the pipeline executor write + `reconcileDocumentCompiledProducts`
  (`internal/ingestion/task/pipeline_executor.go:480-504`, `:936-990`), re-parse cleanup (`document_parse.go:530`,
  `:549`), the dirty Wiki replace (`knowledge_compiler_wiring.go:456`), and the EE-only version restore
  (`internal/service/chunkversion/stub.go`, `//go:build !ee`). `knowledge_compile/writer.go` writes dataset-scope
  rows only. The rest of the `compile_kwd` hits (retrieval, nav, agentic_rag, engines) are readers or schema.

## Findings

### F1 (Low, VERIFIED): R2 understates the empty-product corrective enable

- UNIT: P3 / §4 R2.
- VERDICT: FIX (wording, plus an explicit accept-or-guard decision).
- REASON: R2 says a corrective event for a document without compiled products wakes "a no-op batch". It is not a
  no-op. C2 puts the document in `completed` with nil variants, so `wikiOnly` is false and neither early return fires.
  The batch then builds the deduper (a factory error fails the batch, `consumer.go:915-929`), removes the document's
  navigation (`completedDocsWithoutNavInput`, `:970-974`), runs the structure merge with empty input (`:990`) and
  commits the Wiki contribution (`:1313`). The writes are empty or idempotent, so no data is damaged. But a tenant
  whose deduper factory fails sees this batch fail and use claim attempts, together with any events batched with it.
  The same path is already reachable on base for a completion whose rows vanished before the load, so the class is
  not new. Codex rated this Medium; downgraded because no data changes and the hazard is shared by every completion.
- EVIDENCE: `consumer.go:800-825` (early returns), `:902-930`, `:970`, `:990`, `:1313`; delta `:59-60`, `:78-79`.
- SCOPE: §4 R2 text. Either state the real cost (full empty pass, deduper factory dependency), or add a short-circuit
  for "no retraction, no replaced, every completed document loaded zero products, no affected keys" with one pin. A
  short-circuit must keep the nav removal and contribution commit it would skip safe; R2 wording is the minimal fix.

### F2 (Low, VERIFIED): S13 fixture must seed the previous Wiki contribution for its "no retraction" assertion to bite

- UNIT: S13.
- VERDICT: FIX (fixture wording).
- REASON: On base, `["tree"]` empties the document's current Wiki contribution (`wiki_contribution.go:374-376`). A
  Wiki page is retracted only if the previous contribution (`c.contributions.Get`, `:387-397`) or the merged pages
  (`:403-418`) list d. Without a seeded previous contribution, "no wiki page retraction" holds on base as well. RED
  then rests only on whether the stored contribution for d is empty. Specify the seed (d's stored contribution plus
  one merged Wiki page listing d in `source_doc_ids`). Assert that the page keeps d and that d's stored contribution
  is non-empty.
- EVIDENCE: `wiki_contribution.go:366-418`; delta `:71`.
- SCOPE: S13 (and S14, which is "as S13") fixture text.

### F3 (Info, VERIFIED): A0-4 has stronger evidence than the delta cites

- UNIT: §1 row 4 (A0-4).
- VERDICT: NOTE (no change required).
- REASON: Two facts close most of the SUSPECTED gap. (1) A status event's variants are already the variants of all
  the document's stored compiled rows (`documentKnowledgeCompileTypes`, `IncludeUnavailable: true`,
  `knowledge_compile_status.go:59-99`). So on the success path C2 routes the same set the event would have carried,
  and differs only where rows changed between publish and consume. (2) Every pipeline run, re-parse or not, deletes
  the document's compiled rows that are absent from the new generation before it publishes `doc_completed`
  (`reconcileDocumentCompiledProducts`, `pipeline_executor.go:936-990`, called at `:504`). A run that fails there does
  not publish. The one remaining writer that can resurrect old-variant rows is the chunk-version restore. It is
  EE-only (`chunkversion/stub.go` is `//go:build !ee`), so it is not reachable in this tree. Name it in the
  implementer's writer enumeration as a downstream-repo check (SUSPECTED for the EE build).
- EVIDENCE: as cited.
- SCOPE: §1 row 4 evidence column; the implementer's first-step enumeration.

## Verified clean (per question)

1. Premise (C2 / P3). Every cited line checks out: `event.go:128` (deleted drop), `:136-151`; `consumer.go:743-744`,
   `:804-808`, `:815-825`, `:943`, `:1333-1350`, `:1681-1696`; `wiki_contribution.go:366`, `:374`; `reader.go:188-236`,
   `:282-324`. No reader in `processBatch` needs a status event's original variants. Nil means all loaded products at
   every site. Codex adds a note: "all" means rows that `productFromChunkMap` accepts (`reader.go:500`), not every
   raw row, and that holds equally for base nil-variant events. The raw-entry readers in `dataset_log.go` are task-type
   and log bookkeeping, covered by R1.
2. A0-4. No writer found in this tree that leaves another variant's document-level rows (see F3).
3. S12. C3/C4 match U4b §2.5 (`rc672_u4b_design_20261212.md:222-229`) and §1.1 row 5 (D, E → `replaced`). Row 9
   (D, X, C) has a completion winner and stays under today's classification (`consumer.go:764-777`, `sawDeleted` →
   `replaced`), as the delta's last C-bullet states. For a `doc_disabled` winner after D with status "1" (row 6 shape),
   C3 puts d in `replaced` and in `navRetracted` (`sawDisabled`). `navRetracted` is inert under nil variants: it only
   matters for an exact `["wiki"]` entry. C4: the `disabled` list feeds `retractedDocIDs` (`:804-808`), which runs
   `StripMergedSources`, `DeleteStructureForDocs` and `removeNavLocked` (`:846-895`), a superset of the `replaced`
   strip (`:868-871`).
4. S13 is RED on base given F2's seed. S14 is RED on base, which classifies a `doc_disabled` winner as `disabled`
   without a status read (`:762-763`). S14's mutant bites because the disabled winner's variants are `e.Variants`
   (`:754`), so `["tree"]` would drop the Wiki contribution. Dropping S11 and the `VARIANTS-UNRESOLVED` guard is safe:
   the guard only stopped a corrective event without variants, which C2 now defines as "all products". The consumer
   accepts such events for enable and disable (`event.go:136-151`; disable retracts by id).

## Tests touched

None (plan review).

## Verdict

APPROVE WITH FIXES (F1 R2 wording or guard decision; F2 S13/S14 fixture seed). F3 is optional evidence.
