# Handover 2026-12-09p (lab session): WP17 U10 enumeration hit the D6 fail state; next is the D6 re-review

Supersedes 09o.

## Items still open from earlier handovers
- **RC-603** is open. Settle it at U14, or at the next unit that writes `runTask`'s completion tail.
- **Web jest:** the `node_modules` symlink is missing in the wp17 worktree (see 09l).
- **`AGENTS.md`** in the main checkout is modified and is not ours. Leave it unstaged.
- **09o "Carried (binding)":** still binding: the U13 preflight queries, the RV-2 MySQL cell at U14, the F2 option
  and the U14 L29 items. Read them there.

## Status
- **Next free register number: RC-614.**
- **Reviewers:**
  - Neon is out of quota until about 2026-12-12 23:00Z.
  - Codex sol (0.175.0) works.
  - Serena stays ON for the reviewer, limited to reference lookups, with an md5 check of `.serena/project.yml`
    before and after each run. Today's lab runs left it unchanged. Prod saw the first trigger, now noted in
    `feedback_review_policy.md`.
- **Review rounds:** the U10 enumeration has used sol round 1 of 2. The D6 re-review pass is round 2, the last
  under the cap, so send it complete.

## Done this session (lab `8db439348`, `15256534b`, `d57bc74b9`; nothing pushed)
- **U10 enumeration:** `wp17_merge_plan_v110_20261207/inputs/u10/enum_u10.md`, r2, made consistent in place.
  - Sinks S1-S21 are the response bodies 085 opened, at wp17 `a6ad1c9b9`.
  - Classes C1 and C2.
  - X1-X5: lab exposure that was already open before the merge.
  - §7: the reach of a source-side fix.
  - §8: the open items for the re-review.
- **Evidence:** `trace_g1.md`, `trace_g2.md`, `trace_g3.md` (sonnet explorers), `plus_check.txt`, `brief_common.md`.
- **Sol r1 REVISE:** `review_u10enum_sol_r1.md`. Dispositions: `inputs/u10/review_enum_dispositions_r1.md`.
  - **F1:** the lab Qdrant client prints Qdrant's reply text verbatim, and that text can hold filesystem paths.
    The lead verified the verbatim print and the `fs_err` import; the WAL-to-REST step is PLAUSIBLE.
    **That is the PLAN §7 U10 fail state, so D6 goes back to review. No U10 code was written.**
  - **F2:** the lead's R1 is withdrawn. It kept `*net.OpError`, which still prints `dial tcp ip:port`.
  - **F3-F6:** rows S20 and S21 added, and S1, S3, S4 and S14 amended.
- **Register:**
  - RC-611 (B, the lab Qdrant reply text, rides along in U10);
  - RC-612 (C, the fork's `server_error_response` `repr(e)`; prod live, relayed, and prod acked and queued it after
    RC-521);
  - RC-613 (C, lab delete/move errors print bucket/key).

## Next, in order
1. **D6 re-review.** Write a PLAN amendment: rows §1 D6 and §7 U10, plus a §8 note.
   - Proposal (dispositions, "Input for the D6 re-review"): a source-side fix in lab-only
     `internal/engine/qdrant/connector.go`. It keeps the `StatusError` type and fields and changes only what leaves
     the client:
     - `StatusError.Error()` stops printing `Body`;
     - `Qdrant status %q` (`:131`) and `did not complete: %s` (`:151`) stop printing server text;
     - the full detail is logged once at the client, because ingestion progress messages persist engine errors and
       lose that diagnostic.
   - Reach facts are in enum §7: seven in-package `StatusError` consumers, all branching on `.Status`; no reader of
     `Body`; no test asserts the text.
   - Decide host:port (the transport side), §8 item 2. The lead leans to leave it: upstream DB dial errors put an
     address into the same bodies under D6 (INFERRED).
   - C2 is unredacted, §8 item 3.
   - **Routing:** this is lab-side only, so it stays within "adopt upstream". It is a PLAN amendment with **one sol
     pass**, which is enum round 2 (the last), with §8 as the questions. If the amendment would change the adopt
     ruling itself, the operator decides instead.
   - Then brief the implementer: pins for a closed port, a DNS failure, a body-read cut and a 500 whose body holds a
     path, each with a mutant.
2. **U11** (`--port` fix, depends on U3 only). It can run alongside or before step 1.
3. Then U12 (title boosts ^2, reindex approved), U14, U13a, U13 (deploy; the 09o preflight), U15.
