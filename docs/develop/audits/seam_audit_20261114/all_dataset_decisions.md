# Seam audit: lab changes that affect every dataset (operator decision list, 2026-11-14)

Source: the seam audit enumeration (`enumeration.md`, "Behaviour changes for every dataset"; rows cited per line). Each
change below runs for upstream-profile datasets too, not only for fork datasets. Each one needs one of three outcomes:

- **Keep (general fix)**: upstream has the defect too; keep it for every dataset, give it a rebase-prompt invariant, and
  list it as an upstream PR candidate. It stays in the upstream file, but upstream would absorb it.
- **Fork-only**: fork policy or fork parity; gate it behind the fork predicate and move the body to a fork-owned file,
  so the upstream path stays upstream's.
- **Revert**: no reason to differ; restore upstream's code.

The extra database reads on non-fork paths (the fork predicate) are not listed here; they get one shared design.

| # | Change (where) | What a non-fork dataset sees | Recommendation | Why |
|---|---|---|---|---|
| 1 | Task reset before a re-parse: re-read, supersede or settle, up to 8 rounds (`resetDocumentTasks`, E3 row 7.7) | Re-parse waits for running tasks to settle instead of one settle-and-delete | Keep (general fix) | Race fix for concurrent re-parse; not fork-specific. PR candidate. |
| 2 | Re-parse refused while the document's task is RUNNING or STOPPING (`clearParseResults`, E3 row 7.6) | Re-parse of a running document returns an error | Keep (general fix) | Purging a running task's output is a correctness bug upstream too. Body moves to `document_reparse.go` behind a one-call hook. |
| 3 | Delete-only path clears first, then sets progress 0 (E3 row 5.6) | Same result; a refused clear leaves the document unchanged | Keep (general fix) | Ordering fix (L24); tiny. |
| 4 | Document sync rewrite: plan before purge (`sync_document.go`, E3 section 10, 413 lines) | Connector sync no longer purges before the new plan exists | Keep (general fix), offer upstream first | Prevents data loss on a failed sync. Largest merge cost: if upstream declines it, it is the main candidate for a fork-owned sync file. |
| 5 | Empty-document upload refuses a duplicate name where upstream auto-renames (E3 row 8.2) | Upload of a duplicate name fails instead of becoming "name(1)" | Fork-only | Production policy, not an upstream bug; upstream's auto-rename is a feature to keep. |
| 6 | Request-validation error texts in document PATCH (E3 rows 3.5, 3.7) | Different error messages | Keep, record an invariant | Text parity with the fork's API; one path per AGENTS.md. No behaviour change beyond the text. |
| 7 | `DELETE /sessions` id parsing (`sessionIDsFromValue`, E4 rows 1, 4, 5; reclassified A) | Blank ids kept; a string `ids` iterates by character | Fork-only | Fork parity, not an upstream fix (review r1). Move to a fork-owned file behind the route hook. |
| 8 | Bulk chat delete no longer trims ids or skips blanks (`CheckDuplicateIDs`, E4 finding a) | `" a"` and `"a"` are two ids; `""` is tried as a delete | Revert | The lab matched the fork (no trim); upstream's trim accepts a superset of inputs, so restoring it loses nothing and shrinks the seam. |
| 9 | `RebuildConnector` aborts on an engine delete error (E4 row 4) | A transient engine error stops the rebuild instead of orphaning chunks | Keep (general fix) | Upstream continues and leaves orphaned chunks. PR candidate; needs a register-style record. |
| 10 | Synonym expansion order: WordNet sense order instead of sorted (E4, PB-2) | Different synonym order in query expansion | Keep | Registered (PB-2) and pinned by a golden shared with the sidecar; both engines must rank the same. |
| 11 | Queued-task supersede: row-locked stop (`stopUnstartedTask`, E4 rows 4-5) | No visible change; fewer stale CREATED/SCHEDULED rows | Keep (general fix) | Generic hardening; move to `ingestion_task_supersede.go`. PR candidate. |
| 12 | Per-run counter reset in one transaction (`resetDocumentForRun`, L16) | Dataset counters stay correct on re-run | Keep (general fix) | Counter drift is an upstream bug. The enrichment-stamp line inside it (E4 row 2) is fork-only and moves out. |
| 13 | Chunk image rollback when the index write is refused (inv-198, E4 row 10) | A refused write no longer leaves a replaced image | Keep (general fix) | PR candidate; needs its L-section. |
| 14 | Agent history text in CPython form (`agent.go`, L34) | Agent prompts show the Python text form of values | Keep (general fix) | Parity with upstream's own Python reference; PR candidate. |
| 15 | REST API connector: fallback document id, id text, number coercion, metadata JSON (`rest_api.go`, E5b F8) | Existing REST connectors re-sync under new document ids where the old text differed | Keep (general fix), PR with a migration note | Lab has no existing REST connectors, so no migration is needed here; upstream would need the note. |
| 16 | Searchbot final SSE frame message `""` instead of `"success"` (`searchbot.go:344`, E5b F4) | Last frame text changes | Fork-only | Only the fork client needs it; upstream clients may assert the old text. |
| 17 | Lab web create form is the fork's form for every new dataset (`dataset-creating-dialog.tsx`, E6 row 33, D24A) | Cannot create an upstream-profile dataset (built-in parsers, pipelines) from the web | Fork-only (offer both forms) | Scope is "all upstream features plus fork extras": the upstream create path must stay reachable. Supersedes part of D24A, so it is your ruling. |
| 18 | `useUpdateKnowledge` passes the raw body; settings page dispatch (E6 rows 11, 32) | Upstream-profile save and rename send unnormalized params | Fork-only | Safe today only because the lab has no upstream-profile dataset; follows 17. |
| 19 | Method-not-allowed answers use the fork's exact bytes (`error.go` 71-78, E5b F5, L30) | Three parity routes answer HTTP 200 with the fork body | Keep, invariant exists (L30) | Fork client parity; route-level, not dataset-level. |
| 20 | `llm_setting.model_type` accepted in both vocabularies (`llmSettingModelType`, E4 row 3) | Superset; nothing breaks | Keep (general fix) | Removes two hand-rolled switches; PR candidate. |

Separate decision already asked: `ModelTypeDecision` moved from bit 1<<7 to 1<<9 without a remap of stored values (L38).

**Operator rulings (2026-11-16):**
- #17: offer both create forms (fork and upstream); #18 follows.
- `ModelTypeDecision`: automatic renumbering by `--migrate` from 128 to 512. The design must first find a reliable way
  to tell an upstream-written 128 from a fork-written 128 (vision retrieval). See `../handover_20261116_lab_next.md`,
  units 7 and 8.

**Operator rulings (2026-11-17):**
- Rows 1-16 and 19-20: the recommendations are accepted as listed. That is 14 general fixes, fork-only for rows 5, 7
  and 16, and a revert for row 8.
- Unit 7, Q1 (where upstream-profile datasets index in the lab): add an upstream write/search surface to the Qdrant
  connector, unless its design finds a major downside. That design must report any such downside before code.
- Unit 8 (`ModelTypeDecision`): option (b). Two more read-only checks narrow cell E: no `fork_dataset_profile` table,
  and no 128 row referenced by a dataset's `tenant_vision_retrieval_id`. The rest stays as recorded gaps (a).
- Unit 4, D2: yes. A user's configuration write re-runs a failed enrichment row once, so a failure is not hidden. This
  reverses S6 §3a.
- Upstream PRs (the Qdrant connector, RC-147): not yet.
- Coordinator defaults for the unit 7 design (reversible; the operator may override):
  1. Unit 7 ships without text-to-SQL and GraphRAG search on upstream datasets, both refused by name. Each becomes a
     follow-up connector unit (scope: all upstream features).
  2. A mixed fork and upstream selection stays refused.
  3. A create without `dataset_kind` stays a fork create in fork mode.
  4. An id without a profile row gets upstream's error wording.
  5. An upstream dataset with the table parser is refused at create time on Qdrant, by name, until the text-to-SQL
     unit exists. It is not refused at every chat.
  6. Wiki search over upstream datasets is refused by name, with a follow-up unit.
  7. (2026-11-17, unit 7 design v3) Default 5 is dropped. The Go table parser writes no `field_map`, so such a
     dataset is answered by ordinary retrieval on every engine. Refusing it at create would refuse a dataset that
     works. The `text_to_sql` chat gate stays as the guard for a field map written outside Go.
  8. Navigation keyword search (gap 7) and wiki-graph keyword search (gap 8) over upstream datasets are refused by
     name, like default 6. They share one follow-up unit with wiki search: per-field lexical indexing on Qdrant.

## Effect of the recommendations

Keep (general fix): 1, 2, 3, 4, 6, 9-15, 19, 20. Each needs an invariant (where missing) and an upstream PR record.
Fork-only: 5, 7, 16, 17, 18; each becomes part of an untangle design. Revert: 8.
