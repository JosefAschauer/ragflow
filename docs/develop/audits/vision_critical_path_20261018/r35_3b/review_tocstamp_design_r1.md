# Review: tocstamp_design.md (r1)

Reviewer: codex gpt-6-astra (profile: default), findings checked against the code and extended in-model
(F2-F6 are from the in-model pass). Codex left the tree unchanged: `git status --short` showed only untracked
files from before plus this review and another session's `inv199_enumeration.md`; the `.pyc` count under
vision_sidecar/ stayed 22.

## Impact checked

- codegraph callers/impact (cwd /home/jo/rf/ragflow_go; index initialised): `checkTOCPoint` <- `checkUpsert`
  (gateway.go:802) only; `commitTOC` <- `checkUpsert`, `checkVisionUpsert` (+ the direct test
  `TestCommitRefusesADifferentPointUnderTheAdmittedTOCID`); `checkVisionPoint` <- `checkVisionUpsert`;
  `checkRegionUnit` <- `checkVisionPoint`; `recordRegion` <- `checkRegionUnit` (visiongateway.go:385);
  `validProvenance` <- `checkTOCPoint`; `regionPositions` <- `recordRegion`, `checkTOCPoint`; `regionStamp` built by
  `recordRegion`, stored in `tocEvidence.regions`/`tocState.regions`, moved by `commitTOC` (:122), read only by
  `checkTOCPoint` (:481-486); `tocDigest` <- `recordCanonical` (:130), `checkTOCPoint` (:460).
- Method values CodeGraph misses: `checkUpsert` and `checkVisionUpsert` are the `routes` entry for
  `PUT /collections/{c}/points` (gateway.go:498-499; grep, and Serena find_referencing_symbols in the Codex pass).
  Dispatch picks text vs vision by collection, then check, journal, forward (gateway.go:661, :723).
- Writers the refusal reaches: only non-canonical point ids on the text points route of a chat attempt (without chat,
  `checkTOCPoint` already refuses at :423). The producer is the sidecar's index mode (`ProcessSidecar.Index`,
  forkrun/sidecar.go:211 -> canonical_index.py) through `insert_toc_chunk`, including its insert retries
  (qdrant_conn.py:1720 resends the same points). Canonical text points and vision points never reach it.
- `source_region_provenance` / `provenanceKey` in non-test Go: toc.go only. No Go writer emits the key
  (vision_seam_capture_test.go:149 only counts it). `g.units.regions` (visionunits.go:55, visiongateway.go:310) is a
  different field (the region-unit map) and stays.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | tocstamp_design.md:42-50 (shape table) | The stamp cells are a populated object (T2/T3) and `null` (T4). An implementation that treats `{}` or `""` as absent (an emptiness or truthiness check) passes T2-T4, and `tocDigest` drops the stamp so nothing else catches it. (The `payload[provenanceKey] != nil` slip is killed by T4.) | Add `{}` and `""` rows to `TestTOCPointRefusals` with the stamp reason; name the "non-empty only" and `!= nil` mutants. | VERIFIED (Codex; toc.go:150, :476) |
| 2 | Low | tocstamp_design.md:29-31, 35 and toc.go:150/:460/:476 | The refusal's reason depends on the order the design leaves implicit: it sits after the digest check and fires only because `tocDigest` still deletes the stamp. If the implementer drops the now-dead-looking `delete(rest, provenanceKey)` (AGENTS: delete dead code), a stamped TOC is refused by "equals no admitted canonical row" first, the stamp refusal becomes unreachable for any real point, and T2/T3 fail on the reason substring. Step 3's "unchanged, not verified" hides that coupling. | State it in the design: either keep the deletion in `tocDigest` with the reason (the refusal follows the digest; comments toc.go:74-77/:136-140 updated: on the TOC side the stamp is refused, on canonical rows it is not expected), or move the refusal to the top of `checkTOCPoint` (after the payload read) and then remove the stamp from `tocDigest` and its comments. Either is fine; pick one. | VERIFIED |
| 3 | Low | tocstamp_design.md:3 step 3 / canonical_index.py:771, :788; validate.go:232; gateway.go:817-830 | Step 3 calls "can a canonical row reach the gateway stamped" out of scope, but it is closed by evidence and should be recorded as such: request chunks are a deepcopy of Go's rows (no Go writer of the key), text rows are inserted (:794) before the vision step stamps (:813, task_executor.py:1339), and the vision step writes only to the vision collection (task_executor.py:1708-1712). The boundary does not refuse the key on a canonical row (validate.go keeps open metadata; checkUpsert does not look), so a forged stamped input chunk would yield stamped canonical rows (admitted) and a stamped TOC (refused by the new rule): fail closed on the TOC, not on the row. | Replace step 3's sentence with these facts. A canonical-row refusal would reach every text insert of every attempt; leave it out of this slice and say so (or register it). | VERIFIED |
| 4 | Low | tocstamp_design.md:46, 52-54; toc_test.go:679-684 | Deleting `TestTOCProvenanceEqualsTheSourceChunksRegionUnit` drops its only cell of the real production order: an admitted stamped region unit, then an unstamped TOC, admitted. T5's recorded bodies have no vision upsert (forkBodies: two text bulks + TOC), V1 has no TOC. After step 2 that cell pins that the vision upsert no longer touches TOC state (e.g. a leftover `commitTOC` or `ev` path). | Add V2: stamped region unit admitted via the vision route, then `tocPointFor(... nil)` admitted, `AdmittedTOCID` set. | VERIFIED |
| 5 | Low | tocstamp_design.md:42-50; toc_test.go:977-1024 | No cell exercises the refusal on the fork's real wire body; T2-T4 use the synthetic `textPoint`. | Add an edit "a stamp injected" to `TestGatewayRefusesEditedForkTOCUpserts` (insert `"source_region_provenance":{...}` after `"toc_kwd":"toc"` in the happy TOC body; codes 200, 200, refused; no admitted id). | VERIFIED |
| 6 | Low | vision_sidecar/CANONICAL.md:142-143; toc_test.go:552-553 | CANONICAL.md still says `_build_toc` runs "on the same `chunks` list the text insert mutates" (pre-F-T-2; the code passes a snapshot at canonical_index.py:788). The comment of `TestRefusedBodiesLeaveNoTOCEvidence` names "no region stamp". Both go stale with this slice (CANONICAL.md already is). | Correct CANONICAL.md to the snapshot and to "the gateway refuses a stamped TOC"; drop "region stamp" from the test comment. | VERIFIED |

## Verified clean

- (1) The fork cannot upsert a stamped TOC from correct inputs. The sidecar snapshots `[dict(c) for c in chunks]`
  at canonical_index.py:788, before `create_idx`/`insert_chunks` (:791-795) and the vision step (:813); the argument is
  evaluated eagerly, before the thread starts. The stamp is a top-level key assignment
  (`chunk["source_region_provenance"] = region_provenance(...)`, task_executor.py:1339), so it never reaches the
  shallow copies; nothing mutates a nested stamp object. `_build_toc` deep-copies its source from the snapshot and sets
  only id/content/toc_kwd/available_int/page_num_int and the sparse vector (task_handler.py:1340-1354). The vendored
  task_handler.py:1011 and the older task_executor.py:3255 path snapshot the same way. No other TOC producer:
  reruns rebuild (forkrun/runner.go:257), retries resend built points, canonical-only mode runs no TOC, RAPTOR is
  refused by planning (canonical_plan.py:387) (Codex, spot-checked :3255).
- (2) Writers: as in Impact checked; the refusal changes nothing for vision upserts or canonical text rows.
- (3) The region bookkeeping has one reader, the TOC comparison. The vision `ev` only ever carried regions (no digests,
  no admitted id), so removing its `commitTOC` loses nothing. After deletion nothing validates a region unit's own stamp
  (gateway or boundary); that was already true (`validProvenance` only ran on the TOC copy). Downstream readers
  tolerate it (qdrant_conn.py:1957, search.py:439). Design point 4 records this; no regression.
- (4) T6: another well-shaped sparse vector passes `checkTOCSparse`, is excluded from the digest (toc.go:154-163;
  `TestTOCSparseIsAdmittedByShapeEvenWhenEqualToItsSourceRows`) and keeps the id, so the re-upsert `DeepEqual`
  (:497) is reached. It must differ from `tocSparse()`, e.g. `{"indices":[3],"values":[2.0]}`. Keep the reason
  assertion. The two named mutants are killed by T2-T4 (by reading, not run). Stamped second-TOC and stamped
  re-upsert are refused either way (later guards); add them only if the reason precedence is a contract.
- The deleted settings pin's forwarding half lives on: 403 in `TestVisionSettingsGateCreateAndUpsert`
  (visiongateway_test.go:364-377), 502 in `TestGatewayServesSettingsBackendFailuresAsFailures` (:1141-1170), both
  assert no Qdrant request and an empty vision journal.
- (5) Keeping the stamp deletion in `tocDigest` is safe (no producer of stamped canonical rows; a stamped TOC is refused
  after the digest); see F2 for why the design must say why it stays.

## Tests touched (by the design)

toc_test.go: `TestTOCPointRefusals` (13 shape rows -> stamp rows, plus F1), `TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical`
(T6), deletions of `TestTOCProvenanceMayBePresentOrAbsentButNeverOffShape`, `TestTOCProvenanceEqualsTheSourceChunksRegionUnit`,
`TestRefusedVisionBodyRecordsNoRegionStamp`, `TestSettingsRefusedVisionBodyRecordsNoRegionStamp`; with F4/F5 a V2 cell
and one edit in `TestGatewayRefusesEditedForkTOCUpserts`. Doc: CANONICAL.md (F6).

## Verdict

SHIP WITH FIXES. No runtime defect in the refusal or the deletion. F1, F2, F4 and F5 are pin/design gaps to fold in
before code; F3 and F6 are doc corrections.
