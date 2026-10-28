# Review: 3b slice 5 diff `046a8b9a3` (r1)

Reviewer: codex gpt-6.1-sol (profile: default), TIER regular; findings checked against the code in-model. Codex left
the tree unchanged: `git status --short` showed only the untracked `.codegraph/` and `.serena/`; the `.pyc` count
under vision_sidecar/ stayed 0. No pytest and no Go test run by the reviewer (`build.sh --test` writes native-library
links); the record's forkindex run and mutants t1-t3 are the main agent's.

## Impact checked

- codegraph CLI (worktree index initialised): `checkTOCPoint` <- `checkUpsert` only; `checkVisionPoint` <-
  `checkVisionUpsert`; `checkRegionUnit` <- `checkVisionPoint`; `commitTOC` <- `checkUpsert` (+ the direct test
  `TestCommitRefusesADifferentPointUnderTheAdmittedTOCID`), no longer `checkVisionUpsert`; `tocDigest` <-
  `recordCanonical`, `checkTOCPoint`.
- Method values CodeGraph misses: `checkUpsert` / `checkVisionUpsert` are the `routes` entries for
  `PUT /collections/{c}/points` (gateway.go:498-499; rg + Serena find_referencing_symbols), dispatched by `serveQdrant`.
- Writers the refusal reaches: non-canonical text points of a chat attempt only (the sidecar's `insert_toc_chunk`
  through the gateway), as in the design's impact section. Canonical text points and vision points do not reach it.
- Deleted symbols: `rg` over `internal/` for `recordRegion|regionStamp|regionPositions|validProvenance|toc.regions|
  ev.regions|region stamp` finds nothing. `g.units.regions` (visionunits.go) is the region-unit map and stays.
- Imports: `pyInt`, `jsonMaxDepth`, `pyvalue`, `StrictObject`, `reflect`, `json` keep live users; the two imports
  dropped from toc.go (`strings`, `pyvalue`) have none left there.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| - | - | - | No defects found. | - | - |

## Verified clean

- Design step 1: toc.go:383-388 refuses on key presence (covers `null`, `{}`, `""`), placed after the digest and
  vector-shape checks and before the second-TOC checks, with the designed message.
- Design step 2: `tocState.regions`, `tocEvidence.regions`, the commit line, `regionStamp`, `recordRegion`,
  `regionPositions`, `validProvenance` are gone; `checkVisionUpsert` builds no `tocEvidence` and returns nil after
  its point loop; `checkVisionPoint` / `checkRegionUnit` lose `ev`.
- Vision path: its `tocEvidence` only ever held region records (no digests, no admitted id), so the dropped
  `commitTOC` call could not refuse; what is lost is the recording, the lazy `canonical` map init (still done on the
  text path) and one lock acquisition. Admission of vision points is unchanged.
- Coverage of the deleted refused-vision-body tests: visiongateway_test.go:364-377 and :1141-1170 assert that a
  settings-refused (403) or failed (502) vision upsert reaches neither Qdrant nor the vision journal; the
  mixed-body/invalid-point tests assert whole-request refusal without forwarding. With the region bookkeeping gone,
  "records no region stamp" has no remaining state to pin.
- Amendments F1-F6: rows `null`/`{}`/`""` (toc_test.go TestTOCPointRefusals); `tocDigest` comment states the drop
  serves the later refusal; T6 uses another valid sparse vector; `TestTOCWithTheVisionStampIsRefused` pins the
  refusal with a stamped region unit admitted and then the production order (unstamped TOC admitted as the
  attempt's TOC); "the vision stamp injected" added to `TestGatewayRefusesEditedForkTOCUpserts`; the stale test
  comment in `TestRefusedBodiesLeaveNoTOCEvidence` is fixed.
- CANONICAL.md and the toc.go comment match the code: canonical_index.py:788 starts `_build_toc` on
  `[dict(c) for c in chunks]` before `insert_chunks` (:794) and `run_vision_sidecar` (:813), as the vendored
  task_handler.py:1011 does; the stamp is a new key on the original dicts, which the shallow copy does not see.
  The recorded fork TOC bodies carry no `source_region_provenance`.

## Verdict

SHIP.
