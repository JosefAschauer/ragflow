# U6 design sol r2 findings (2026-12-07)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0, read-only; 95,637 tokens). Round 2 of 2 (cap).
Scope: `u6_design.md` r2 at `5eb49d635` (`git diff 63c2da8ac 5eb49d635`), against `u6_sol_r1_findings.md`.
The reviewer agent opened every cited file:line; all Codex items VERIFIED. U6-R2-04 is the reviewer agent's own
(Codex missed it). Tree left clean (only the pre-existing untracked `.codegraph/`, `.serena/`).

## Impact checked

| Symbol | Tool | Test callers / implementations |
|---|---|---|
| `qdrant.VisionCollectionNames` | `codegraph callers` | `forksettings/golden_test.go:611`, `fork_vision_settings_integration_test.go:68` |
| `DropVisionCollection` (4 defs) | `codegraph callers` | `conformance_integration_test.go:86`, `storage_test.go:373,380`, `fork_vision_settings_integration_test.go:82,311`; fake `visionFakes` (`fork_vision_settings_test.go:98`) |
| `Client.DropDatasetVision` | `codegraph callers` | `vision_lifecycle_test.go:232` |
| `forkrun.DropDatasetVision` | `codegraph callers` | `purge_test.go:495,518,525,532`, `forkrun/forkmode_off_test.go:63`; fake `fakeVision` (`purge_test.go:343`) |
| `VisionDocumentImageIDs` | `codegraph callers` | `vision_lifecycle_test.go:218`; fakes `fakeVision`, `openPurgeVision` |
| `DeleteVisionDocumentPoints` | `codegraph callers` | `vision_lifecycle_test.go:151,169,210`; fakes `fakeVision`, `vgVision`, `openPurgeVision` |
| `SetVisionDocAvailability` (client + forkrun) | `codegraph callers` | `vision_lifecycle_test.go:249-309`, `purge_test.go:492,515,521,529`, `forkrun/forkmode_off_test.go:60`; fake `fakeVision` |
| `Guard.Purge` | `codegraph callers` | seven production callers (ordering table below) |

§0's test-caller bullet (`u6_design.md:32-36`) plus the fakes bullet (`:29-31`) cover every **direct** caller.
Not covered: three indirect behaviour tests that U6 breaks (U6-R2-04).

## Round-1 disposition

| ID | Sev (r1) | VERDICT | REASON | EVIDENCE |
|---|---|---|---|---|
| U6-01 | High/Med | CLOSED | Residual recorded, D7 user-delete claim qualified, register at U11, ruling recorded as record-only. | `u6_design.md:103-109`, `:196` |
| U6-02 | Medium | CLOSED | First-failure return, log-only messages of earlier committed datasets, prod difference; ruling recorded. | `u6_design.md:99-102`, `:196-197` |
| U6-03 | Medium | CLOSED | `engineVision` gate stated; E21 kills the profile-gated mutant; both off-mode tests carried. | `u6_design.md:35-36`, `:77-82`, E21 row |
| U6-04 | Low | CLOSED | Guard targets unjoined, sweep joined + re-checked, runner read; U7 binding; U9 note. See L2 check below. | `u6_design.md:55-67` |
| U6-05 | Medium | PARTIAL | E8b, E10b, E11 (g18), E12 (first sorted), E15u, E16 added; E20 omits `VisionDocumentImageIDs` (U6-R2-01); E1b mutant wording (U6-R2-02). | `u6_design.md:146-160`, `:170` |
| U6-06 | Low | PARTIAL | §4 fixed (`:182-183`), but §0 `:10-11` still says "After U6 the only non-test literal 0 is U10's"; `registry.go:248` remains if U6 lands before U5. | `u6_design.md:10-11`; `forkquery/registry.go:248` |
| U6-07 | Low | PARTIAL | Detached 5-min context stated; the r1 cancelled-request pin is not in §3 (no pin mentions cancellation); neighbour comparison partly wrong (U6-R2-03). | `u6_design.md:96-98`; §3 table |
| U6-08 | Low | CLOSED (for direct callers) | Bullet complete per CodeGraph; indirect behaviour tests split out as U6-R2-04. | `u6_design.md:29-36` |

## L2 "no row" reasoning (r2) — accurate

All seven `Guard.Purge` callers purge under the guard before their row transaction (Codex ordering, spot-checked):
dataset delete `crud.go:542-549` → tx; user delete `user_delete.go:149-154` (purge `:347`) → tx `:161-169`;
document delete full/keep-file `document_crud.go:292-299`, `:357-364`; connector `connector.go:1300-1306`; `Reset`
`fork_document_update.go:400-409` → tx `:494`; `clearParseResults` `document_parse.go:436-459`. For the non-delete
callers the `knowledgebase` row is not theirs to delete, and a concurrent dataset delete needs the same run leases.
`GuardForkDocuments` (`purge.go:337-358`) and user-delete targets (`user_delete.go:540-570`) do not join
`knowledgebase` — r2 now says so correctly. Sweep: `purgeForkDocument` re-runs the joined query under the lease
(`fork_document.go:433-441`) and returns nil on an empty result (`:443-445`), before `ApplyDocCounts` and the purge.
Wording nit (not a finding): that path *skips* a stale candidate rather than "fails closed"; the outcome is safe.

## E21 / E15u buildability

- E21: buildable. `crud_vision_delete_test.go:37-89` (`deleteDatasetWithVision(t, forkProfile bool)`,
  `visionDatasetEngine` with a real `qdrant.Client` on `httptest`), `setup_test.go`. Needs a `GET /collections`
  case in the handler and **32-hex** tenant/kb ids (U6-R2-04).
- E15u: buildable. `admin/user_delete_test.go:449-517` (`qdrantVisionDeletionEngine`, recording fake) plus the
  non-retriable delete-callback failure of `admin/user_delete_retry_test.go:32-55`. Same 32-hex caveat.

## New findings (r2)

### U6-R2-01 Medium — E20 omits the image-id read — VERIFIED
- VERDICT: fix (pins only).
- REASON: E20 covers `DeleteVisionDocumentPoints` and `SetVisionDocAvailability` only. A mutant in
  `VisionDocumentImageIDs` that returns early when `…_g17_vision` is absent skips the legacy collection's image ids;
  the purger uses those ids to remove objects before the points go (`purge.go:101-113`), so the images orphan and no
  pin fails.
- EVIDENCE: `u6_design.md` E20 row; `vision_lifecycle.go:158-192`; `purge.go:101-113`.
- SCOPE: add `VisionDocumentImageIDs` to E20 (absent g17, a legacy point with an `img_id` → the id returned).

### U6-R2-02 Low — E1b mutant not observable as worded — VERIFIED
- VERDICT: fix (mutant text).
- REASON: E1b asserts "no HTTP request"; the listed mutant "builds its request before the encode check" is not
  observable by a request counter. The mutant must *send* a request (or reach `CollectionExists`) before the check.
- EVIDENCE: `u6_design.md:170` (mutant list), E1b row.
- SCOPE: reword the E1b mutant.

### U6-R2-03 Low — context comparison partly wrong; cancelled-context pin missing — VERIFIED
- VERDICT: fix (text + one pin).
- REASON: `crud.go:759` and `user_delete.go:592` are `WithTimeout(WithoutCancel(ctx), 5*time.Minute)`;
  `wipeVisualGraphAfterDelete` (`crud.go:778`) is `WithoutCancel` then `VGFencedTxTimeout` (30 s, `purge.go:206`,
  `crud.go:797`). The chosen 5-min context is right; citing `:778` as the same shape is not. The r1 pin (cancelled
  request context after the commit still drops) is not in §3.
- EVIDENCE: `u6_design.md:96-98`; `crud.go:759`, `:778`, `:797`; `user_delete.go:592`.
- SCOPE: drop `:778` from the comparison; add a cancelled-context pin (dataset delete suffices; user delete optional).

### U6-R2-04 Medium — three existing behaviour tests break and are not named — VERIFIED (reviewer agent)
- VERDICT: fix (§0 list + pin plan).
- REASON: the post-commit drop selects names by `OwnsVisionCollection`, whose parser requires 32-hex ids
  (`vision_name.go:30`, `:109-111`), while `VisionName` encodes any id (`:42-53`). The existing fixtures use
  non-hex ids, and one pins the opposite of the new gate:
  - `service/dataset/crud_vision_delete_test.go:97` `TestDeleteDatasetDropsVisionData` (`tenant-1`/`kb-1`): no owned
    name parses → 0 drops → fails;
  - `crud_vision_delete_test.go:120` `TestDeleteDatasetWithoutForkProfileNeverReachesVision`: asserts zero HTTP for a
    profile-less dataset in fork mode; U6's gate (L4, E21) now lists → fails; it must be inverted into E21, not
    "fixed";
  - `admin/user_delete_test.go:459` `TestDeleteUserDropsOwnedDatasetVision` (`user-1`/`own-kb`, `team`/`team-kb`):
    no owned name parses → fails.
  Their handlers' default branch returns `{"result": true}` for `GET /collections`, which L4 treats as an error
  (missing array). Unnamed, the cheapest green path for an implementer is to gate on the profile or loosen the
  ownership parse — exactly the mutants E21 and E11 exist to kill (the U6-03/U6-08 risk).
- EVIDENCE: files and lines above; `u6_design.md:29-36` (not listed), `:77-82`.
- SCOPE: §0 names the three tests: the two drop tests are re-fixtured to 32-hex ids with a `GET /collections`
  answer (they become E14/E17 carriers), `:120` is replaced by E21. Note in E21/E15u/E17 that fixtures use 32-hex ids.

## Verified clean
- U6-01 and U6-02 rulings recorded as ruled (`:99-109`, `:194-197`).
- E8b, E10b kill the read-error-swallowing mutants; E12 (first sorted name fails, three later drops) kills
  stop-at-first-error; E11 with g18 covers a generation above the row's last value.
- L2 no-row reasoning against `purge.go:337-358`, `user_delete.go:540-570`, `fork_document.go:390`, `:433-445`.

## Tests touched
None run (design review, static).

## Verdict
SHIP WITH FIXES. All four r2 items are design text and pin additions (U6-R2-01, -04 Medium; -02, -03 Low; plus
the §0 `:10-11` sentence of U6-06). None is a regression in the design's behaviour. Remaining risk: pre-existing —
the user-delete late-document residual (U6-01) and Go's first-failure batch semantics (U6-02), both recorded.
Regression risk only if U6-R2-04 is left unnamed and the implementer weakens the gate or the ownership parse.
