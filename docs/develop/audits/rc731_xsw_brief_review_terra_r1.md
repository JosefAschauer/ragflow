# RC-731 X-SW implementer brief + gate review, round 1 (2026-12-14)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default; Codex 0.177.4), read-only sandbox; every
finding re-verified against the code by the invoking agent (Claude), who added X-1 to X-4.
Scope: `rc731_xsw_implementer_brief.md`, `scripted_steps_20261212/xsw_gate.sh` at HEAD 674c72ec16 (design rev 3 is the spec; not re-reviewed).

## Impact checked

- `SwitchChunks` (codegraph callers): route `handler/chunk.go:375` via the `chunkService` interface (`:42`); handler mock
  `handler/chunk_test.go:59`; service tests `chunk_test.go:2771`, `chunk_permissions_test.go:84`. No other caller.
- qdrant `DocEngine.UpdateChunks` (codegraph impact/callers; grep for test literals): router `fork_qdrant_router.go:175-184`;
  unit tests `docengine_test.go:510,521,547,909,912`, `getchunk_missing_test.go:93`, `fork_qdrant_router_test.go:198`,
  `compile_store_test.go:26`. Only `docengine_test.go:532,:536` pin a shape C1 relaxes.
  `TestRouterCoversTheBoundedMethodSet` (`fork_qdrant_router_test.go:445`) reflects on `*qdrant.DocEngine`: C1 adds no
  exported method there, C2 adds to `*qdrant.Client`, so it holds.
- `parseChunkCondition` (codegraph callers): `Search`, `DeleteChunks`, `UpdateChunks`; no direct test.
- `forkrun.SetVisionDocAvailability` (codegraph callers): three document-service paths and forkrun tests.
- `forkrun.VisionLifecycle` (codegraph explore + literal grep of method declarations): only `*qdrant.Client` and
  `fakeVision` (`purge_test.go:340-365`) declare the methods; `generationVision` (`purge_generations_test.go:27`) embeds
  `fakeVision`; `fork_done_gate_test.go:654` and `fork_purge_open_test.go:70` embed the interface. No other package
  implements it. `internal/service/chunk` already imports `forkrun` (`chunk.go`), so C2 adds no import cycle.

## Findings

| ID | Verdict | Reason | Evidence | Scope |
|---|---|---|---|---|
| F1 | BLOCKER | Step 2 expects only S3-S8 GREEN on base and orders "fix the pin" for any other green cell. With the allowed nil-returning stub of `forkrun.SetVisionChunkAvailability`, a correct V3b (fork mode off / nil DB → no call) passes on base, so a correct pin triggers the stop rule or gets weakened. Expected base-GREEN set must be S3-S8 + V3b. | brief:110; design:114; purge.go:347-351 (twin pattern) | brief |
| F2 | MAJOR | W1 must record "the switch maps and the revert maps" from a successful `SwitchChunks`, but under `!ee` `chunkSwitchMoves` is always false, `applied` stays empty and `revertChunkSwitches` returns at once, and a success never reverts anyway. No revert map is observable from the call W1 makes, so the S2 golden's revert half has no real-builder provenance. Fix: W1 also calls `svc.revertChunkSwitches(ctx, idx, ds, doc, []chunkSwitchTarget{{chunkID, existing: row}})` directly (same package) and records those maps. | brief:96-97; design:108; stub.go:47; chunk.go:1402-1420, :1438-1441 | brief |
| F3 | MAJOR | The step-6 guard and the gate's mutants preflight check only tracked changes (`--untracked-files=no`), but the mutant restore runs `git clean -fq -- internal`. A new pin file left unstaged in the "staged by name" commit passes step 6 and the mutants control run, then the first mutant's restore deletes it and every later mutant is INVALID, with the pins lost. Fix: the step-6 guard (or the gate preflight) also requires `git -C $WT ls-files --others --exclude-standard -- internal` to be empty. | brief:114; gate:126, :148 | brief + gate |
| F4 | MINOR | Hard-facts inventory is wrong: `vision_generation_lifecycle_test.go` (qdrant package) neither embeds nor implements `forkrun.VisionLifecycle` (its `fakeVision` is a Qdrant HTTP fixture), and `purge_generations_test.go` embeds `fakeVision`, not the interface. No ALLOW change follows. | brief:53-55; purge_generations_test.go:27; vision_generation_lifecycle_test.go:24 | brief |
| X-1 | MINOR | Fixture preconditions that decide whether three mutants are KILLED are not stated; each is caught only after a SURVIVED cycle (a stop-rule cycle spent). `fr-forkmode-ignored` / `fr-nil-db` (V3b): if the fork-mode-off case has no profile row, or the nil-DB case has fork mode off or no `VisionStore` engine, the mutant returns early and SURVIVES; each V3b case must have every other precondition true. `ch-skip-unmoved` (W4): the engine double's `GetChunk` must return the written `available_int` on the second call (stateful rows), or the target state must already be the row's state; otherwise the skip never fires. `ch-check-after-first-write` (W3d): the valid id must come first. | brief:145,154,152,158; design:110-114; chunk_test.go:2833-2842 (rows are static today) | brief |
| X-2 | MINOR | Citation: brief:3 says the design is "revision 2"; the design and brief:98 are revision 3. | brief:3; design:41-44 | brief |

### Verified clean (questions 1-4)

- Q1: every other code citation in "Hard facts" matches HEAD (= f79ddc2fee for code): chunk.go 1322/1354-1360/1361-1378/1396/1402-1420/1414/1423/1427/1438-1441, 122, 2299-2300; stub.go 47, 57-63; docengine.go 179, 193-200, 208-213, 240-242, 261-283, 600-606, 617, 641; router 175-184; vision_lifecycle.go 209-245; purge.go 28-35, 37, 71-81, 347-361; existing tests chunk_test.go:2715 (`rows` nil → `nil, nil` at :2834), chunk_permissions_test.go:83-85, docengine_test.go:532/:536.
- Q2: all 35 MUT_CELLS ids match the brief's table; each mutation is writable against the post-change code (mutant patches are not ALLOW-checked; `en-router-store` patches `fork_qdrant_router.go`, fine) and, given the design §2 assertions, fails every listed cell, subject to X-1. `ch-getchunk-error-logged` is killed only because W3e also asserts "not the not-found refusal" (rev 3), correct. `ch-mirror-moved-only` is killed because `moved` is empty under `!ee`.
- Q3: no existing test in the five packages pins the old refusals, the GetChunk-tolerant loop, or a row-less switch beyond the two cited; no new implementer of `VisionLifecycle` needs a change outside ALLOW (embedders compile unchanged). ALLOW covers every file the change must touch. S3-S8 GREEN on base is right (base refuses all those shapes; S8 is existing behaviour); missing V3b, see F1.
- Q4: `wt_setup.sh`, `wp17run.sh`, host `gofmt`, `$EV` all exist; worktree `/home/jo/rf/ragflow_go-rc731xsw` is on `rc731/xsw` at f79ddc2fee, clean, and step 1 fast-forwards it to 674c72ec16 (docs-only delta); gate BASE f79ddc2fee excludes `docs/`. `cmake-build-release` and `.cache` created by `go_mounts` are gitignored, so `git clean` leaves them.

## Verdict

SHIP WITH CHANGES (F1 blocks step 2 as written; F2, F3 are one-line brief/gate edits; codex's own verdict was DO NOT SHIP on the
same four findings). Reviewing model: codex gpt-6.1-terra (high).
