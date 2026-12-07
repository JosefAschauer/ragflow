# Lab handover 2026-12-07k → next lab session

Supersedes `handover_20261207j_lab_next.md`. The following stay binding in full:
- the facts of 07j and of 07i ("Facts settled from the prod port source");
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

- **U8 implemented, all 8 steps, not yet reviewed.**
  - Worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go` (not pushed), on top of the design `5e32962f4`.
  - Commits:
    - step 1 `cb900f9d0`, step 2 `8202c9939`, step 3 `160775091`, step 4 `b0d15bb44`;
    - step 5 `de696b2eb`, step 6 `1ade0eb07`, record `e8f31b95b`;
    - step 7 `885d11b75`, step 8 `85e6d1eba`, summary `963f93aac`, step 8 pin round `098477b58`.
  - The record is `prc267_go_plan_20261205/u8_implementation.md`, one section per step. Its "U8 complete" section maps every cell to its pin and mutant, gives the lead rulings L1 and L2, and lists the deviations and open risks.
  - Three Opus implementers ran in sequence, each stopping at a step boundary.
  - Reported by the implementers, not rerun by the lead:
    - 100 mutants, all killed;
    - unit tier green (`service/dataset`, `handler`, `forksettings/...`, `dao`, `engine/qdrant`);
    - `service/dataset` integration on qdrant-go: 341 PASS;
    - lab MySQL `…OnMySQL` cells pass;
    - offline build to `build-u2adm/bin-prc267u8` (`ragflow_server` sha256 `be5f39a0d979fc41…`), LLD 20.1.8, help for all four modes.
  - The lead checked these in code:
    - the commits exist and the tree is clean;
    - L2: the goroutine's deferred recover runs before the deferred `close(done)` and the slot release (`fork_vision_converge.go`, `submitForkVisionConverge`);
    - the write-back statement binds every value (`fork_routes.go:859-861`).
- **Lead rulings:**
  - L1: the R7 signature deviation is accepted. `ConvergeResponseText(submitted, outcome, savedConfig, deadline)` and `PostCommitMessage` live in `forksettings`, and the route calls exactly these two.
  - L2: the whole converge goroutine recovers, per design R1; the step 6 version recovered only the rule.
  - b17's worker half was pinned in step 7.
- **Register (main checkout, `spike/go-qdrant-rc1`):**
  - `9c4652dcc` and `dc80c97ee`: RC-545 relayed to prod, operator-approved. Prod queued it behind C3-F5b and re-anchored it at prod `b85e18050`.
  - `e4ac183a3`: RC-548 (C). `common.Error` panics without `InitLogger`; tests only.
  - `b75d3f463`: RC-549 (C). `TestIntegrationForkDatasetRoutesWithTheRealValidator` fails at create on a stale `ext.description` fixture; it fails the same way at baseline `5e32962f4`. The fix shape in the entry is a suggestion and has not been checked.
- **Review policy changed** (operator via prod, 2026-12-07; `feedback_neon_default_reviewer.md`, "Both sessions"):
  - agy Neon (`gemini-4-neon-high`) is the default reviewer in the lab too, replacing sol.
  - Concurrency, lock-order and retry diffs get Neon plus ONE narrow `gpt-6-astra` pass on lock and retry semantics.
  - The Neon brief's tool-limit line must say "do not use web search; every fact comes from the repository" (`reference_agy_neon_headless_review.md`).
  - The operator asked for a report on Neon's quality over its first three runs.

## Next (lab)

1. **U8 diff review**, range `5e32962f4..098477b58`, code only. The record and goldens are context, not review targets.
   - **Neon on the whole diff.** Invocation is in `reference_agy_neon_headless_review.md`. The brief:
     - opens with a hard-facts block: qdrant-go by container IP, `localhost:6333` is prod, how the tests ran, and RC-545/548/549 already registered;
     - asks for impact analysis first and an "Impact checked" section;
     - names the design precedence (§7 > §6 > §1-§5, L1/L2 in the record);
     - forbids web search;
     - has findings written to a named file.
   - **Then one narrow astra pass:**
     - the converge goroutine and the route join (U8-b/c): slot, drain, recover, done-before-outcome ordering, "finished read once", and the timeout orders;
     - the compare-and-set write-back (U8-d): its 5 s detached bound, 0 rows → WARN.
   - Verify every finding in code before acting. Re-review is capped at two rounds.
   - Record how good Neon's findings were (one of its first three runs).
2. **Open risks to carry** (in the record, "U8 complete"):
   - Q6 / d8: a failed write-back is not repaired by the same request.
   - A8 A-B-A residual.
   - The post-commit join waits after the PageRank call.
   - The c1(a) mutant is killed by timing (5 of 5).
   - Serena was not run by any implementer (no tool was callable).
   - The step 1 generator's `sys.modules` plumbing.
   - A vector that is not a JSON object reads `mismatch` where prod would end UNKNOWN; this is unpinned.
   - A panic inside `logForkVisionConvergeRecovered` itself would escape the recover. This is the lead's observation and has not been probed.
3. **Then:** merge, deploy and lab smoke per the ledger. The `--api` binary is in `build-u2adm/bin-prc267u8`. Read `reference_lab_go_binary_deploy.md` and the deploy preflight. After that: U9 (its design takes up RC-544 and R4's lock survey), U10, U12 → U11b → U11. U11's records include Q6 and the A-B-A residual.
4. **Pending from prod:** a commit for each of RC-535, RC-534's rename half, RC-543 and RC-545. When one arrives, set that entry's production status.
