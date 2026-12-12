# RC-649 U4 implementer brief (lead, 2026-12-12, session 12d): the fence on the contribution commit

U4 builds §2.4 of `rc649_fix_design_20261211.md` (U-fence, RC-652). It runs under the scripted-steps workflow,
which the operator adopted on 2026-12-12 (`project_scripted_steps_trial.md`), and it is the trial's proof stage.
**Run the fixed command list below in order.** Each command prints `ok` lines or one `STOP step=<name>: <reason>`
with a log path. Go back to reasoning only after a STOP, and then open only the log it names.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief that were
carried out literally. If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so in the report under "Brief challenges". Fix it if the fix stays inside
the SCOPE below; otherwise stop and report it. An empty "Brief challenges" section is a valid answer.

## Hard facts (verified by the lead this session)

- **Worktree and gates.**
  - Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`, HEAD `a3c4b0fe00`. Its non-docs tree equals
    U3c-f1 `0ae737558e`, the gate's `BASE`.
  - `wt_setup.sh` passed this session: clean tree, CodeGraph synced, 24 of 24 anchors (`$S/rc649u4_anchors.txt`).
  - The hard facts of `rc649_u1_implementer_brief.md` still apply: runner, evidence rules, staging rules and the
    repository rules. Never run raw `go test`. Use the gate, which calls `wp17run.sh`.
- **Gate `$S/u4_gate.sh`.** It is Go-only: `go`, `mysql` and `mutants`.
  - Evidence goes to `/home/jo/rf/ragflow-go-lab/build-wp17/rc649u4-evidence/` and patches to `.../mutants/`.
  - The runner also runs the deepdoc native suites as separate `go test` calls. Under the integration tag they fail
    in this runner (13 FAIL lines on the base, all in `internal/deepdoc/native`). The gate therefore reads only the
    knowledge_compile block of each log (`<log>.kc`). Do not chase native failures.
  - Lead dry run on the base:
    - `go` passes the unit tier.
    - `mysql` passes the package, and T4 and T10 PASS. It stops only on the three missing new MySQL pin names.
  - A SKIP counts as missing.
- **The fix.** Both calls of `commitWikiContributions` run outside the fence today:
  - `consumer.go:874` is the retraction-only exit. It is reached only when
    `len(completed) == 0 && len(wikiDiff.affectedKeys) == 0` (`:873`).
  - `consumer.go:1287` follows the `ProjectWikiGraph` locked section (`:1277-1286`).
  - The body is `wiki_contribution.go:442-460`: `Put` or `Delete` per document on the engine-backed store. It writes
    no MySQL, so the commit under the row lock adds no MySQL lock order.

  Wrap each call in `c.withWriteLock(ctx, kb, token, func() error { return c.commitWikiContributions(...) })`
  (`:444-450`). On `errClaimSuperseded`, log at Info in the shape of the neighbouring sites ("batch stale before
  contribution commit, aborting (rewrite barrier)") and return the error. Change nothing else in production code. The
  deferred `flushArtifactVersion` stays unfenced (§2.4 D5).
- **The fence's lock.**
  - `mysqlScheduler.WithDatasetLock` (`scheduler.go:388-404`) holds the dataset row `FOR UPDATE` for the whole
    callback. `claimRow` takes the same row lock.
  - `FakeScheduler.WithDatasetLock` (`:1132-1147`) holds a per-row write mutex that `Claim` does not take. A fake pin
    therefore proves the token check at the site, not the exclusion. K5 proves the exclusion on MySQL.
- **Terminal transition (U3).** At `attempts >= maxClaimAttempts` (3, `scheduler.go:68`), the claim clears the token
  and goes `failed`. In MySQL this is `claimRow` at `:453-460`, with the token cleared at `:455`. In the fake it is
  `Claim` at `:1036-1041`.
- **Design correction, which the lead verified (K2 and K5 fixtures).**
  - §2.4 says "delete-only batch for a dataset with a wiki contribution for d1". That cannot reach `:874`.
  - A deleted document's current contribution is empty, so every page of its stored contribution is affected
    (`wiki_contribution.go:297-305`). The batch then goes on to the merge path and commits at `:1287`.
  - To reach `:874`, d1's stored contribution must be **absent or page-less**. The commit's observable write there
    is `Delete(d1)`.
- **The merge path on fakes (lead probe, evidence `rc649u4-evidence/lead_probe*`).**
  - A `doc_completed` wiki batch reaches `ProjectWikiGraph` and the `:1287` commit when:
    - the reader also implements `LoadDocumentWikiPagesBySlugs` (`documentWikiPageReader`, `reader.go:77`) and
      `LoadMergedWikiPages` (`mergedWikiPageReader`, `:73`);
    - the writer also implements `DeleteMergedWikiPages` (`mergedWikiPageDeleter`, `consumer.go:1480`);
    - the deduper is `NewNoopDeduper()`;
    - the nav service is set (`recordingNavService`, `nav_lifecycle_test.go:26`);
    - the products come from `wikiContributionTestProduct`.
  - Two contents (`"version one body"`, `"version two body"`) gave two different contribution signatures, so a test
    can tell worker 1's write from worker 2's.
  - Without those methods, processBatch fails with "reader does not support Wiki contribution loading" or "scoped
    Wiki cleanup is unsupported". The probe file is evidence only; it is not in the tree.
- **Per-doc reduction.** Within one batch, the last event of a document wins (`consumer.go:711-761`). A folded batch
  `[(d1, doc_deleted), (d1, doc_completed)]` is therefore a completion of d1, which `Put`s its contribution.
- **Reusable harness.**
  - `rc649_exit_test.go` has `exitScheduler`, which embeds `*FakeScheduler`, plus `expireLease` (`:87`), `exitWriter`
    and `newExitHarness` (`:131`).
  - `rc649_order_mysql_integration_test.go` has `openOrderMySQL` (`:28`) and `orderRowWaitQuery` (`:106`), the
    performance_schema read T4 uses to see a statement waiting for the dataset row lock.
  - `memoryWikiContributionStore` is `wiki_contribution.go:209`.
  - The MySQL pins use `newScheduler(db, nil, "<holder>", lease)` on `openOrderMySQL`. No Qdrant and no U7IT pair are
    needed.

## The hold (K1, K2, K4, K5a)

Worker 1 must stop **after the last fenced write before the commit has returned and released its lock, and before
the commit starts**. That point exists on both base and fixed code. Hold earlier and an existing fenced write refuses
worker 1 on base too, so the pin passes on base (design review r2, R2-4). Hold inside the store and, on fixed code,
the hold sits under the lock: worker 2 cannot claim on MySQL, and on the fake worker 1 has already passed the check.

- Build a scheduler wrapper that embeds the **concrete** scheduler pointer (`*FakeScheduler`, or `*mysqlScheduler`
  on MySQL). Do not embed the `Claimer` interface: that would hide the optional methods (`ReleaseClaim`, the
  `rewriteScheduler` set) that the consumer asserts.
- Its `WithDatasetLock` calls the inner one and then, **once per test**, blocks on a release channel when it has been
  armed. Before blocking, it signals `held`.
- Arm it from the double that performs the last fenced write:
  - the writer double's `ProjectWikiGraph`, for the `:1287` path;
  - the nav double's `RemoveDoc`, for the `:874` path, where `removeNavLocked` is the last fenced write before the
    commit.
- The once-guard matters. Worker 2's completion path also calls `ProjectWikiGraph`, and `removeNavLocked` through
  `completedDocsWithoutNavInput`. Only worker 1 may be held.
- Worker 1 runs `processBatch(ctx, tenant, kb, token1, entries, taskTypes)` in a goroutine. Worker 2 is a **second
  `Consumer`** that shares the scheduler wrapper and the contribution store, with its own reader, so it can return
  different content.

## Pins

Names are anchored by the gate. Put the fake pins in `internal/ingestion/knowledge_compile/rc649_fence_test.go` and
the MySQL pins in `rc649_fence_mysql_integration_test.go` (`//go:build integration`).

| Pin | Tier | Fixture | Assert | Base (HEAD before your change) |
|---|---|---|---|---|
| `TestRC649K1CommitAfterTakeoverIsFenced` | fake | Publish and claim `(d1, doc_completed, wiki)`. Worker 1 uses reader content v1 and is held after the `ProjectWikiGraph` lock. Expire the lease and publish `(d1, doc_completed)` again. Worker 2 claims the folded batch, runs with content v2 and commits; snapshot the store. Release worker 1 | worker 1 returns `errors.Is(err, errClaimSuperseded)`; the store still equals the snapshot, which holds d1's v2 contribution; the hold fired | RED: worker 1 returns nil and overwrites with v1 |
| `TestRC649K2DeleteOnlyCommitAfterTakeoverIsFenced` | fake | d1 has no stored contribution, or a page-less one. Claim `(d1, doc_deleted, wiki)`. Worker 1 is held after the `removeNavLocked` lock. Expire the lease and publish `(d1, doc_completed)`. Worker 2 claims the folded batch, which reduces to a completion, and `Put`s d1 v2. Release worker 1 | worker 1 returns `errClaimSuperseded`; the store still holds d1 v2; worker 1 never called its deduper factory, which proves it took the `:874` exit | RED: worker 1 `Delete`s d1 |
| `TestRC649K3CommitsWithoutTakeover` | fake | No takeover, both sites, through `processClaim`: (a) a completion batch; (b) a delete-only batch with a page-less stored d1 contribution | (a) d1's contribution is stored; (b) it is removed; both batches are acked (inflight empty, state `completed`) | GUARD: passes on base |
| `TestRC649K4TerminalMidBatchFencesCommit` | fake | Two claims of `(d1, doc_completed, wiki)` expire unprocessed. The third claim, at attempts 3, is worker 1, held after the `ProjectWikiGraph` lock. Expire the lease. Worker 2 calls `Claim` and gets not acquired: the row is `failed` and its token empty. Release worker 1 | worker 1 returns `errClaimSuperseded`; no d1 contribution is stored | RED: worker 1 stores it |
| `TestRC649K4TerminalMidBatchFencesCommitOnMySQL` | MySQL | Same as K4 on `newScheduler`. You may set the attempts and the lease expiry by a fixture `UPDATE` of `knowledge_compile_docs` instead of waiting | same; also read the row: `state='failed'`, `claim_token=''` | RED |
| `TestRC649K5aTakeoverBeforeCommitOnMySQL` | MySQL | Delete-only batch `(d1, doc_deleted, wiki)`, d1 contribution absent or page-less. The store double records every `Put` and `Delete`. Worker 1 is held after the `removeNavLocked` lock. Expire the lease (fixture `UPDATE`). Worker 2 calls `TryClaim` and acquires; read `claim_token` and assert it is worker 2's token, not worker 1's, **before** worker 1 is released | worker 1 returns `errClaimSuperseded`; the store recorded no `Put` and no `Delete` | RED: one `Delete` recorded |
| `TestRC649K5bClaimWaitsForCommitOnMySQL` | MySQL | Same batch, no wrapper hold. The store double's `Delete` signals `entered` and blocks on a release channel. Expire worker 1's lease (fixture `UPDATE`) before releasing anything. While worker 1 is blocked in `Delete`, start `Claim(ctx, kb)` for worker 2 in a goroutine. Poll `orderRowWaitQuery` until it shows at least one waiter on the row, failing the test if the `Claim` returns first. Then release the store | the claim was observed waiting while worker 1 was held; worker 1 returns nil after one recorded `Delete`; worker 2's `Claim` then returns acquired. Prove the order with a sequence counter, not with sleeps | RED: the claim returns at once, without waiting |

The gate also anchors `TestRC649T4ConcurrentTryClaimCountsOnceOnMySQL` and
`TestRC649T10FailedDatasetDoesNotStarveOnMySQL` as regression guards on the MySQL tier. Do not edit them.

**Run each RED pin on the base first, before step 5's edit.** Record its failure line: that is the pin's base
evidence. A pin that passes on base is wrong. Fix the fixture, not the expectation.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`. Run from any directory.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh /home/jo/rf/ragflow_go-rc649 spike/go-qdrant-rc1 $S/rc649u4_anchors.txt` | no `DONE` line |
| 2 | Impact, in the worktree: `codegraph callers commitWikiContributions` and `codegraph callers withWriteLock` | a caller of `commitWikiContributions` other than `processBatch` at `:874` and `:1287`: report it in the fixed shape and stop |
| 3 | Read only the anchored sites (`$S/rc649u4_anchors.txt`), one `Read` per file and region | none |
| 4 | Write both test files with all seven pins. Run `bash $S/u4_gate.sh go` and `bash $S/u4_gate.sh mysql` on the unchanged production code. Expect STOPs whose FAIL lines are exactly the RED pins (K1, K2, K4, K4m, K5a, K5b), with K3, T4 and T10 passing. Copy each RED pin's failure line to the report | a RED pin passes on base, or K3 fails on base: fix the fixture (at most three cycles), then stop |
| 5 | Edit `consumer.go`: both fences and their Info logs | none |
| 6 | `bash $S/u4_gate.sh go` | STOP: fix, rerun 6 |
| 7 | `bash $S/u4_gate.sh mysql` | STOP: fix, rerun 7 |
| 8 | Commit: one commit, message below. Stage only `consumer.go` and the two test files, by name. Never stage `.codegraph/` or `.serena/` | `git status --porcelain --untracked-files=no` not empty after the commit |
| 9 | Write the mutants below as patches. For each: edit, then `git -C /home/jo/rf/ragflow_go-rc649 diff > /home/jo/rf/ragflow-go-lab/build-wp17/rc649u4-evidence/mutants/<id>.patch`, then `git -C /home/jo/rf/ragflow_go-rc649 checkout -- .`. A patch is a plain `git diff` of tracked files against HEAD | none |
| 10 | `bash $S/u4_gate.sh mutants` | SURVIVED: strengthen the pin, amend, rerun 6-10. INVALID: fix the patch |
| 11 | Report | none |

**Stop rule.** Run at most three fix-and-rerun cycles on one step. After the third failure, stop and report that
step in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate
step itself is wrong, as opposed to your change, report it and stop.

**Mutants.** The id is the file name. Its prefix picks the tier: `go-` runs the fake pins, `my-` the MySQL pins,
`gm-` both.

| id | Mutation | Must fail |
|---|---|---|
| `go-unfenced-1287` | the `:1287` commit back outside the lock | K1, K4 |
| `go-unfenced-874` | the `:874` commit back outside the lock | K2 |
| `go-fence-always-rejects` | the commit's fence returns `errClaimSuperseded` unconditionally, at both sites | K3 |
| `go-fake-terminal-keeps-token` | `FakeScheduler.Claim`'s terminal branch keeps `r.token` | K4 |
| `my-terminal-keeps-token` | `claimRow`'s terminal branch keeps `row.ClaimToken` | K4m |
| `my-unfenced-874` | the `:874` commit back outside the lock | K5a, K5b |
| `my-check-then-commit-874` | at `:874`, check the token in an empty locked callback (`withWriteLock(..., func() error { return nil })`), then commit outside the lock | K5b (K5a passes: the takeover precedes the check) |

**Commit message:**

```
fix(knowledge_compile): RC-649 U4 fence the Wiki contribution commit

Both commitWikiContributions calls in processBatch now run inside
withWriteLock, so a worker whose claim was taken over (or ended by the
attempt cap) writes no contribution and does not ack. On MySQL the commit
holds the dataset row lock, so a new claim waits for it to finish.

Pins K1-K5 (rc649_fix_design_20261211.md §2.4); K2 and K5 use a page-less
prior contribution, the only fixture that reaches the retraction-only exit.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

## Scope

`internal/ingestion/knowledge_compile/consumer.go` (the two call sites and their logs) and the two new test files.
Test doubles live in the new test files. A needed change anywhere else is a design change: stop and report it.

## Report shape

Return the following:

- the commit id;
- the base failure line of each RED pin, from step 4;
- the `ok` lines from steps 6, 7 and 10, verbatim;
- the mutant table (`rc649u4-evidence/mutants.tsv`), with the first-run result per mutant and any rerun;
- "Impact checked" from step 2;
- the number of STOPs per step and what fixed each;
- "Brief challenges": what you found wrong or weak in this brief, or "none".

Never push or merge.
