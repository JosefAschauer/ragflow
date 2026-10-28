# 3b slice 5: the gateway's TOC stamp admission becomes a refusal (design, 2026-10-28)

Handover item 5 (`handover_r36_3b_rest.md`). Since F-T-2 (`774230e71`, deployed with the sidecar mount) the fork's
TOC is built from `[dict(c) for c in chunks]` (fork `task_handler.py:1011`), a snapshot whose dicts the vision
step's later in-place stamp does not reach, so the TOC upsert never carries `source_region_provenance`
(`vision_sidecar/test_canonical_index_toc.py` `test_the_toc_never_carries_the_vision_stamp`;
`testdata/fork_toc_upserts.json` has no stamped TOC since F-T-2).

## Hard facts (verified this session, main `979b44951`)

- `internal/ingestion/forkindex/toc.go:476-487` (`checkTOCPoint`): a TOC point that carries the stamp is admitted if
  the stamp has the fork's shape (`validProvenance` :353-380) and equals the stamp of every admitted ordinary region
  unit with the same normalised positions (`regionPositions` :306-350, `regionStamp` :288-293).
- That check is the only reader of the region bookkeeping: `tocState.regions` (:83), `tocEvidence.regions` (:94),
  `commitTOC` (:122), `recordRegion` (:298-304, sole caller `visiongateway.go:385` in `checkRegionUnit`), and the
  `ev *tocEvidence` the vision upsert threads through `checkVisionUpsert` → `checkVisionPoint` → `checkRegionUnit`
  (`visiongateway.go:252-258, 261, 311, 368`). `validProvenance` and `regionPositions` have no other caller (grep).
- `tocDigest` (:141-170) drops the stamp from the compared payload, for the TOC point and for canonical rows.

## Impact checked

- Writer the guard reaches: the TOC upsert of index mode only (`checkUpsert`, `gateway.go:803-834`, non-canonical
  point → `checkTOCPoint`), i.e. the fork's `_build_toc` insert run by `vision_sidecar/canonical_index.py` through the
  validating gateway. No Go-native TOC writer goes through `forkindex` (the gateway serves only fork attempts).
- Vision upserts (`checkVisionUpsert`) lose only the region recording; their own admission is unchanged.

## Design

1. `checkTOCPoint`: a TOC point carrying `source_region_provenance` is refused: "TOC point: carries
   source_region_provenance (the fork builds the TOC from a snapshot taken before the vision step)". Placed where
   the stamp block is now (after the vector-shape check, before the second-TOC checks).
2. Delete `validProvenance`, `regionPositions`, `regionStamp`, `recordRegion`, `tocState.regions`,
   `tocEvidence.regions` and their commit; the vision upsert no longer builds a `tocEvidence` (no `ev` parameter in
   `checkVisionPoint`/`checkRegionUnit`, no `commitTOC` call there).
3. `tocDigest` is unchanged (it still drops the stamp from both sides); whether a canonical row can reach the
   gateway stamped is outside this slice and not verified here.
4. Observation, not changed: after step 2 nothing in the gateway checks the shape of a region unit's own stamp
   (`validProvenance` was only applied to the TOC's copy).

## Shape table

| # | TOC point | expected | pin |
|---|---|---|---|
| T1 | no stamp, equals a canonical row | admitted | existing `TestTOCPointMustEqualAnAdmittedCanonicalRow` etc. |
| T2 | stamp of the fork's shape, no region unit | refused (stamp) | `TestTOCPointRefusals` row "provenance present" (replaces the 13 shape rows) |
| T3 | stamp equal to the source chunk's region unit | refused (stamp) | replaces `TestTOCProvenanceEqualsTheSourceChunksRegionUnit` |
| T4 | stamp `null` | refused (stamp: the key is present) | `TestTOCPointRefusals` |
| T5 | the fork's recorded TOC upserts | admitted | `TestGatewayAdmitsTheForksOwnTOCUpserts` (unchanged) |
| T6 | re-upsert of the admitted id with another payload | refused "re-upsert that differs" | `TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical`: the change becomes another valid sparse vector instead of a stamp |
| V1 | vision region unit with a stamp | admitted as before | existing vision gateway tests |

Deleted as obsolete: `TestTOCProvenanceMayBePresentOrAbsentButNeverOffShape`,
`TestTOCProvenanceEqualsTheSourceChunksRegionUnit`, `TestRefusedVisionBodyRecordsNoRegionStamp`,
`TestSettingsRefusedVisionBodyRecordsNoRegionStamp` (they pin the bookkeeping that is removed; T2-T4 cover the stamp).

Mutants: drop the refusal (T2-T4 fail); refuse only a well-shaped stamp (T4 fails).

Verification: `go-lab-test.sh -count=1 ./internal/ingestion/forkindex/...`, then all-unit. No sidecar change; no
deploy step beyond the next binary.

## Amendments after review r1 (`review_tocstamp_design_r1.md`, gpt-6-astra, SHIP WITH FIXES; all verified)

1. (F1) Refusal rows for a stamp `{}` and `""`; mutants "refuse only non-nil" (killed by `null`) and "refuse only a
   non-empty stamp" (killed by `null`, `{}`, `""`).
2. (F2) `tocDigest` keeps dropping the stamp, so the stamp refusal after the digest comparison answers its own reason;
   the `tocDigest` comment says so.
3. (F3) Step 3 settled by the code (review F3): Go never writes the key, text rows are inserted before the vision
   step stamps them (`canonical_index.py:788, :794, :813`), and the vision step writes only to the vision collection.
   A refusal on canonical rows would reach every text insert: not in this slice.
4. (F4) `TestTOCWithTheVisionStampIsRefused` also pins the production order: a stamped region unit, then the
   unstamped TOC, admitted as the attempt's TOC.
5. (F5) `TestGatewayRefusesEditedForkTOCUpserts` gains "the vision stamp injected" on the fork's recorded body.
6. (F6) `vision_sidecar/CANONICAL.md` describes the snapshot; the stale "region stamp" test comment is fixed.

## Record (2026-10-28, worktree `/home/jo/rf/ragflow_go-tocstamp`)

- `go-lab-test.sh -count=1 ./internal/ingestion/forkindex/...` ok; all-unit EXIT 0, 147 ok (before the r1 test
  additions; forkindex re-run ok after them).
- Mutants (`-run 'TestTOC|TestGatewayRefusesEditedForkTOCUpserts'`): t1 drop the refusal → 8 failures (all stamp
  rows, the stamped-region cell, the injected fork body); t2 non-nil only → `provenance null`; t3 non-empty only →
  `null`, `{}`, `""`. All killed.
