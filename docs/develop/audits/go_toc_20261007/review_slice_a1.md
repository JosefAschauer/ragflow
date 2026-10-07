# Review: Gate T slice A1 (dd947e1c7, re-vendor P1 invariant 170)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only codex exec, exit 0, verdict SHIP, no
findings; tree unchanged afterwards (`git status --short`: only untracked `.codegraph/`, `.serena/`).
Every claim below was re-checked independently by the invoking reviewer (git object reads only; no
tests run against `vision_sidecar`, no containers touched).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| A1-1 | Low | `docs/develop/audits/go_toc_20261007/slice_a1_notes.md:3`, `:138-140` | The notes are stale against the committed state: line 3 says "Not committed", and "Not done" says the ledger entry for the L1 exception was not added, but `docs/develop/go_migration_execution.md:126-130` (Gate T paragraph) records it (`2d3c63ea4`, committed blobs, 14 files, later commits need a new decision). A later reader would redo or doubt finding 43's closure. | Drop "Not committed"; replace the ledger bullet with a pointer to `go_migration_execution.md` Gate T. | VERIFIED |
| A1-2 | Low | `vision_sidecar/vendor_tool.py:176-180` (`replace_file`) | A new file gets mode 0644 regardless of its tree mode; a committed `100755` blob would land non-executable (the tree check at `plan_update` admits `100755`). No impact for A1: all 14 blobs are `100644` in both P1 and the lab commit. | Take the new-file mode from the tree entry (`0o755` for `100755`, else `0o644`), or refuse `100755` for new files. | VERIFIED (no current impact) |
| A1-3 | Low | `slice_a1_notes.md` Test runs; review finding 46 | Finding 46 listed `test_document_service_purge.py` as runnable offline; 7 of its 12 tests need MySQL and were not run green (identical failure on the pre-170 bytes). The inv-170 purge behaviour (`remove_document` drain barrier, `reset_chunk_counts` in the failed-doc settle) therefore has no executed vendored pin in the lab. Not a Go-path defect (Go owns purge, L24), but finding 46 is only partly closed. | Record finding 46 as partial in the ledger, or run those 7 against the lab MySQL (`ragflow-go-stack-mysql-go-1`) in a throwaway schema. | VERIFIED |
| A1-4 | Low | `internal/ingestion/forkrun/runner.go:210-218`; `internal/ingestion/service/ingestion_service.go:891-896` | Accepted divergence, recorded (notes decision 3, L19): for a zero-range document the fork writes `document.run="4"`, `progress=-1`, `progress_msg="HH:MM:SS Nothing to parse: ..."`; Go fails the ingestion task and writes the reason only as the terminal event (`Task failed: Nothing to parse: ...`). `markTerminalProgress` (doc progress -1) runs only for cancel/timeout, so `document.progress`/`progress_msg` keep their run-start values. Status shown is FAILED (derived from the task, `internal/dao/document.go:149-195`); counts match. A consumer that reads `document.progress_msg` directly sees no reason. | None required for A1; if parity of the document row is wanted, have the generic failure path call `markTerminalProgress` and write the message (upstream-wide change, needs a decision). | VERIFIED |

No Critical, High or Medium findings.

## Verified clean

1. **Vendor bytes.** For all 14 paths, `git rev-parse dd947e1c7:vision_sidecar/vendor/<p>` equals
   `git -C ragflow_p1 rev-parse 2d3c63ea4:<p>` (blob ids), modes `100644` on both sides. The commit
   changes exactly 14 vendor files. Whole-tree check: the lab vendor tree at dd947e1c7 and P1's
   allowlisted (`safe_name`) tree at `2d3c63ea4` have the same 1233 paths, identical blob ids and modes.
2. **Manifest.** 1233 entries (1231 + 2 new); every entry's `sha256`/`bytes` equals the committed blob,
   `dirty: false` everywhere; `source_head` = `2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae`; only
   `source_head` and `files` changed. `dependencies` unchanged and equal to a fresh
   `vendor_tool.dependencies` over the vendor tree (3 pre-existing `missing_local_imports`), which
   matches the round-3 scratch recompute. Committed `manifest.json` sha256 =
   `e7050632f562...8ca12`, the value pinned in Go.
3. **vendor_tool update.** All git calls go through `git()` with `--no-optional-locks` (audit included);
   `verify` of the current vendor first; dirty old manifest refused; commit resolved to 40 hex;
   listed paths allowlisted and present in the commit tree; blobs from `git show <sha>:<path>` checked
   against the tree's blob id (sha1 of `blob N\0` + bytes); `review_metadata` on them; every unlisted
   allowlisted file must be in the manifest and byte-equal to the commit (unlisted drift and unlisted
   new files refused); vendored files missing from the commit refused; links/special modes refused;
   dependencies recomputed on a scratch copy; all checks before any write; temp-file + rename with the
   target's mode kept.
4. **Plan recorder vs re-vendored `queue_tasks`.** Fork order: `reset_chunk_counts(doc, sum reused)`
   (always 0,0 here: `get_tasks` returns none), then zero-range -> one `update_by_id` with
   `run=FAIL.value`, `progress=-1`, `progress_msg="HH:MM:SS Nothing to parse: ..."` and `return` (no
   insert, no `begin2parse`, no seed, no message); else insert, `begin2parse`, seed inside the try,
   queue. The recorder (`canonical_plan.py` `rows()`) requires exactly `[(0, 0)]`, then exactly one of
   those two shapes (field set, int -1, `TaskStatus.FAIL.value`, full-match regex on the message; queued
   branch: no doc update, one begin, non-empty rows, exact seed sequence). The pre-170 `{"chunk_num": 0}`
   update is refused.
5. **Go zero-range.** `runner.go`: `ErrNothingToParse` is returned after the prior-run purge and before
   `CreateLedger`, canonical, index and progress totals; the error is unwrapped through
   `runForkDocument`, so the terminal event is exactly `Task failed: Nothing to parse: ...` and the task
   is FAILED (`MarkFailed`), acked. The document list derives status from the latest ingestion task
   (`internal/dao/document.go:149-190`), so the document shows FAILED, not RUNNING. Counts: the run start
   (L16) already zeroed the document and moved the KB by the same delta, which is the fork's
   `reset_chunk_counts(doc, 0, 0)`; the test pins doc 0/0 and KB back to the other document's baseline.
   Residual representation difference (accepted by the plan, not a defect): Go does not write
   `document.progress=-1` / `progress_msg` on a plain failure; the reason lives in the terminal event.
6. **GET /task/chunk_ids.** `serveCheckpointRead`: exactly one query key, exactly one `task_id`, equal to
   the attempt's task; reads `g.tasks.ChunkIDs` for the attempt's task only; no fence, no baseline
   save; PUT unchanged (replace, first write saves the prior value). The PUT branch (`state.go:128-152`) checks only the strict `{task_id, chunk_ids}` object and the attempt's task id, not the id list's content, so the fork's de-duplicated main-insert string (`dict.fromkeys`) cannot be refused by a count comparison. Sidecar `task_get_by_id` refuses
   any other task id and quotes the id; the only reachable caller in index mode is the append path
   (`chunk_service._recorded_task_chunk_ids`); executor callers at `task_executor.py:326,341` are not on
   the index path.
7. **CreditLedger vs P1 `credit_task_chunks`.** Same semantics per phase: stores the new
   `[chunk_num, token_num]`, returns new minus stored (0 on an unchanged repeat), phases independent.
   Refuses foreign task/doc/kb ids, phases other than `toc`, non-int or negative counts, invalid
   duration. Index mode never reaches a `chunking` or `raptor` credit (it calls
   `ChunkService.insert_chunks` directly; the `task_handler`/`dataflow_service` credit sites are not on
   the index path). Go `validCredit`: non-empty object, only `toc`, exact keys, int64 >= 0 (floats,
   strings, null rejected; duplicate keys rejected by `inspectJSON`, pinned). Go neither stores nor
   applies the credit; absolute counts unchanged with a credit present (redelivery subtest).
8. **Provenance pins.** The fixture `fork_canonical_docling_outline.json` equals the parent's bytes with
   exactly the two strings substituted (`sed` + `cmp`), one occurrence each. Inv 170 touches no code on
   the canonical chunk path (changes are in queue_tasks, document/task services, insert/credit sites,
   executor startup), so the remaining bytes stay valid; a re-record in the regression run confirms it.
   No Go/Python/JSON file outside `docs/develop/audits` and the vendor tree still carries the old head
   or old manifest hash (remaining hits are dated historical docs).
9. **Pins.** The new Go and Python tests assert the specific behaviours named in the mutation table
   (exact message, no ledger, purge count, scoped GET refusals, baseline untouched, credit rejections,
   no `chunk_credit` column via both migrator and schema). The table's killed/survived claims are
   plausible against the assertions; execution was not re-run here.

## Side effect of this review

The invoking reviewer imported `vision_sidecar/vendor_tool.py` with `python3 -I` (without `-B`) to
recompute the dependency block, which created
`vision_sidecar/__pycache__/vendor_tool.cpython-310.pyc` (mtime 2026-10-07 17:12:56 UTC). It is
outside `vendor/` (`verify` walks only `vendor/`), git-ignored, and harmless to the manifest; left in
place for the caller to decide. No other file outside this review was written.

## Tests touched

Go: `forkindex/gateway_test.go` (3 new), `forkrun/runner_test.go` (renamed + rewritten zero-range),
`service/fork_redelivery_test.go` (credit subtest, zero-range, no-`chunk_credit`),
`visioncanonical/index_test.go` (credit validation). Python: `test_canonical_index.py`,
`test_canonical_index_vision.py`, `test_canonical_plan.py`, `test_vendor.py`; 5 vendored test files
(byte-equal to P1). None run by this review.

## Verdict

SHIP. A1-1 to A1-3 are documentation/tooling follow-ups, none blocks the slice. Before the Gate D /
plan / Gate V regression runs: restart the ingestor (it reads `manifest.json` at runtime) as the notes
say.
