# Lab handover 2026-12-06c → next lab session

Supersedes `handover_20261206b_lab_next.md`. Its open items carry forward unless they are settled below.

## Done this session

### RC-507 Go half and RC-510: FIXED in the lab, merged, not deployed

- **Branch and merge:** branch `rc507/go` (worktree `/home/jo/rf/ragflow_go-rc507`), merged into `spike/go-qdrant-rc1`
  as `1c6a6d7bd`. The fix commit is `aa788abe1`. Rebase rule **L104**.
- **Records:** `docs/develop/audits/rc507_go_fix_20261206/`:
  - `design.md` r3;
  - `design_sol_r1.md` and `design_sol_r2.md`;
  - `rc510_trace.md`;
  - `implementation.md`, which holds the pin/mutant table, the verification outputs and the old→new commit-ID map;
  - `diff_sol_r1.md`.
- **What changed:**
  - `ObjExist` is deleted from the interface and from every backend.
  - All 8 callers use `ObjectExists`, and a probe error fails closed. Upload placement (U1-U3), the chunk-image
    store (C1) and the artifact read (A1) return the error.
  - The probes before `Remove` are dropped in C2, C3 and P1, because every backend's `Remove` already returns nil
    for a missing object.
  - RC-510: `documentMetadataExists` returns `(bool, error)`.
- **Reviews:**
  - Design: sol r1, then r2, both APPROVE WITH CHANGES and both applied.
  - Diff: sol r1 answered SHIP WITH FIXES. F1 (L104 wording) is applied. F2-F5 are optional pin NITs, recorded as gaps
    in `implementation.md`.
- **Verification:**
  - The lead re-ran the package tests for `storage`, `service/document` and `service/chunk` on code identical to the
    merge: rc=0. (`git diff rc507/go 1c6a6d7bd -- internal cmd` is empty.)
  - The implementer ran the rest:
  - unit tests: 169 `ok`;
  - all-tags compile: only RC-497 fails;
  - storage integration against the lab MinIO: green;
  - `grep ObjExist`: empty;
  - LLD 20.1.8 binary in `build-u2adm/bin-rc507`, with `--help` for each mode.
- **Binding on the deploy and ledger checkpoint (design D4/D5):**
  - Uploads fail closed on a probe error, including credentials without list permission. The lab uses root
    credentials.
  - C3 and P1 return `Remove` errors, which widens RC-511.
  - Ingestion drops a run's metadata write on a lookup error.
  - The R2-1 metadata delete-then-write window is accepted (pin P-M3e).
  - The enterprise `*_ee.go` callers of `ObjExist` could not be checked.
  - **P1 batch budget:** a document with more than 1000 chunks, on a store slower than about 30 ms per `Remove`,
    fails the reparse cleanup on every retry. The old probe skipped instead. This is in the ledger.
- **Ledger checkpoint:** written (2026-12-06 entry in `go_migration_execution.md`).
- **Not done: deploy.** It is within the lab session's own autonomy. Steps:
  - the preflight (task rows), then recreate;
  - smoke one retrieval per test dataset;
  - **reparse and delete one document with more than 1000 chunks** (the P1 check);
  - scan the logs for `byte drift|traceback|panic`.
- **Side effect:** the existing MinIO integration tests left test buckets in the lab MinIO (`test-bucket`,
  `test-copy-*`, `test-multi-*`). Their cleanup uses a cancelled `t.Context()`; that predates this unit. It is not
  registered.

### Register (`spike/go-qdrant-rc1`)

| Commit | Entry |
|---|---|
| `e4f6bccad` | **RC-503 settled C.** Every offset-paging caller is listed (`register_c3f5_u4_relay_20261206/rc503_offset_callers.md`); none of them deletes its own rows mid-loop, and fork scopes page by cursor. Three INFERRED residuals are named. |
| `605130b6d` | **RC-510 settled C** and folded into RC-507. **RC-511 registered (C, provisional):** `clearParseResults` loses the knowledge-product cleanup event on retry. |
| `52aa860c8` | **RC-507:** the Go A part is fixed; the remainder stays open as C (`Remove` on `NoSuchBucket`, and `ObjectSize`/`Stat`). **RC-510** fixed. **RC-511:** trigger widened. |

### Incident: test identity in the shared `.git/config` (caused by prod, repaired by prod)

- **What happened:** from 02:10 to about 03:00 UTC, prod's gate run wrote `user = Rebase Test` and `core.worktree`
  into the common `.git/config`.
- **Repair:** 7 lab commits were re-authored, and 1 (`b8b673654`) was re-parented. This was done by plumbing (`commit-tree` and `update-ref`). The trees, messages and
  author dates are unchanged. The old→new map is in `implementation.md`. Review records keep their original IDs.
- **Checks:** `git config` now gives Josh66 only, with no `core.worktree`.
- **Prevention:** prod added a "Full gate from a worktree" bullet to `feedback_worktree_pins_in_container.md`: never
  export `GIT_DIR`/`GIT_WORK_TREE` to pytest.

### P-RC267 U3: checked on the operator's request, no new round

- The U3 diff-review fix round (sol F1-F4, Neon F1-F3) was already in `582be5b0b`.
- Neon F4 (a negative generation at the U3 sites) was skipped by design (`u3_design.md:241`). It is offered to the
  operator as an optional small test round, which has not been requested.

## Next (lab)

1. **Deploy RC-507** to the lab, including the P1 check above. It needs no operator OK, because it is a lab deploy.
2. **P-RC267 U4 (boundary)**, unchanged from handover 06b:
   - **First** extend the trial vendor to the step-4 Python.
   - **Binding:**
     - C1: the plan-request `vision_generation`;
     - C4: the `forkTask` key, the four goldens and the open-set reader check;
     - G1: the abstain export reads no generation.
   - Then U5-U10 as in PLAN §3.
   - The trial vendor (`vision_sidecar/manifest.json` and the rc267 golden) in the prc267 worktree is still
     uncommitted on purpose. **Never stage it.**
3. **RC-511:** read the cleanup event's consumer to settle the class, then design the fix: publish before the
   deletes, or carry `variants` across a retry.
4. **RC-507 remainder (C, provisional):** read the `PurgeDocument` body (`purge.go:78-150`) to settle the class.
   `Remove` on `NoSuchBucket` touches every remover (L44), so it is its own unit.
5. **RC-508** now records its Go twin as fixed.
6. **Unchanged:**
   - R1 is blocked on prod's RC-417 merge.
   - Prod's C3-F5 is unmerged and waits for the operator.
   - The Phase 8 paid run needs the operator's OK.
   - The register's state tally is stale; it does not count RC-497 to RC-511.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
- The Neon MCP allow rules are in handover 06b.
- `TaskDAO.DeleteIngestionTasksByDocIDs` (test callers only) is still an unregistered deletion candidate.
- `UploadWebDocument` stores the name `web.pdf` as `webpdf.pdf`, because the sanitiser drops the dot. The implementer
  saw this and did not investigate it; it is not registered.
