# S6 diff review r2 — ragflow_go-enrich 64c721d6a..85b3ff2d7

Reviewer: codex gpt-6.1-sol (profile: default); every claim re-verified in-model against the code. Codex left the tree clean (`git status --short`: only untracked .codegraph/ .serena/). Raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/08a90ed4-dc97-4d06-a697-32c3249e3877/scratchpad/codex_s6_diff_r2.out

## Impact checked
| Symbol | Tool | Callers / readers |
|---|---|---|
| EnrichmentBackfill.ResolveMarker | `codegraph callers` in the worktree (index current) + codex `codegraph impact` | One production caller: Ingestor.sweepForkEnrichmentMarkers (internal/ingestion/service/fork_enrichment.go:273), reached from startForkEnrichmentMarkers <- Ingestor.start. The rest are tests: forkrun/enrichment_marker_test.go (M-series, new M13a) and service/dataset/fork_enrichment_marker_test.go:159 runMarkerPass (fails on any non-nil err; nil err with "changed" is just recorded). |
| EnrichmentMarker.Attempts | grep (field literal) | Written by DueMarkers (enrichment_marker.go:99) and the test helper dueMarker (_test.go:53); read only in ResolveMarker, which now overwrites it from the re-read before every use. |
| HoldRunLease / RunLocks | source | Kvrocks lock "forkrun_<doc_id>" (lease.go:33-38): cross-ingestor, so resolvers of one marker are serialised; the re-read happens after acquisition. |
| MarkerChanged | grep | Returned at :153 (new, nil err), :179 and :192 (with the cause). Consumer switch at fork_enrichment.go:274-286 has no case for it. |

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (doc) | internal/ingestion/forkrun/enrichment_marker.go:125-126 | The MarkerChanged comment still says "a newer write landed during the attempt; it stays for the next pass with its new revision"; it is now also returned before any attempt when the marker was deleted (another resolver finished it) — then nothing stays. | Reword: "the marker was rewritten or removed since the pass read it; a rewritten one stays for the next pass". | VERIFIED. S6 (this commit). |
| 2 | Low (surface) | internal/ingestion/forkrun/enrichment_marker.go:82-85, 99, 155 | EnrichmentMarker.Attempts is now dead input: ResolveMarker always replaces it from the stored row, so the snapshot value is never used. | Optional: drop the field from the snapshot (keep a local `attempts`), per AGENTS.md "reduce surface". Not a behaviour defect. | VERIFIED. S6. |

No Critical, High or Medium finding.

## Answers
1. F1 closed (VERIFIED): the re-read (:147-155) runs under the held lease with `id, task_type, chunk_ids = revision`, and `m.Attempts` comes from the stored retry_count before both the exhaustion test (:170) and the +1 update (:173). Because the lease is a cross-ingestor Kvrocks lock and the retry write is committed before release, serial resolvers count 1, 2, exhausted. F2 closed: M13a reuses one snapshot (Attempts 0) across three failures and checks stored counts 1, 2, then exhaustion, then MarkerChanged with no plan; the dropped-assignment mutant (counts stay 1, never exhausts) fails it.
2. (MarkerChanged, nil) handled correctly (VERIFIED): no switch case matches, so no log line, which is correct (nothing went wrong); there is no outcome counter in the caller to skew; the cursor is advanced before the loop (fork_enrichment.go:267) independent of outcomes; the loop continues with the next marker. A rewritten marker is reached again when the keyset scan wraps; a deleted one needs no work. The dataset test helper runMarkerPass accepts nil err. A re-read DB error returns ("", err): logged with an empty outcome unless context.Canceled (shutdown / lost lease cancel the held ctx, so silent) — same shape as the existing HoldRunLease error path.
3. Nothing new found: the re-read uses `held`; `defer release()` covers the new returns; ID/DocID/Revision of the snapshot stay valid (the revision is what the read and every later write compare); revision mismatch at the re-read skips the plan where the old code planned and then lost the delete (same end state, one plan fewer).

## Verified clean
- Revision guards unchanged on the retry update (:172) and dropMarker (:185).
- Exhaustion threshold `m.Attempts+1 >= MaxEnrichmentRetries` (3) now uses the stored value; no path can store retry_count >= 3 (exhaustion deletes).
- update_time is not part of the guard, as designed (millisecond granularity; revision token per write).

## Tests touched
Not run by this reviewer (read-only); codex could not run Docker (permission denied). Main-agent reported: M13a PASS; mutant killed (M13a FAIL, M13 PASS); full set via docker/go-lab-test.sh rc 0, 43 ok, 0 FAIL.

## Remaining risk
- Lost-lease overlap (lease TTL expires during renew failures; two holders): the retry update is guarded by revision only, so two overlapping resolvers can still write the same count. Pre-existing class (lease semantics, shared with every lease-guarded write); not reachable with one ingestor, which the lab runs.
- MySQL execution of the re-read and marker statements not exercised (SQLite unit tier only). Pre-existing gap (design §6, r1).
- Real multi-ingestor concurrency not exercised; M13a models serialized stale snapshots. Pre-existing gap.
- Findings 1-2 above: S6 regressions of the doc/surface kind only, no behaviour impact.

## Verdict
SHIP (optionally fold the two Low edits into the next commit; no re-review needed).
