# Handover 2026-12-09q (lab session): D6 re-review closed (r3), U11 done; next is the U10 implementation

Supersedes 09p.

## Items still open from earlier handovers
- **RC-603** is open. Settle it at U14, or at the next unit that writes `runTask`'s completion tail.
- **Web jest:** the `node_modules` symlink is missing in the wp17 worktree (see 09l).
- **`AGENTS.md`** in the main checkout is modified and is not ours. Leave it unstaged.
- **09o "Carried (binding)":** still binding: the U13 preflight queries, the RV-2 MySQL cell at U14, the F2 option
  and the U14 L29 items. Read them there.

## Status
- **Next free register number: RC-614.** No register change this session.
- **Reviewers:**
  - Codex sol 0.175.0 works.
  - Neon is out until about 2026-12-12 23:00Z.
  - Serena stays ON with an md5 check. Prod corrected the trigger note: any Serena activation can regenerate the
    `project.yml` header, implementer subagents included. Memory `feedback_review_policy.md` is updated, and prod
    was told.
  - Lab md5 at session end:
    - main `.serena/project.yml` 26876eb1f0c84ef9a0595b7e492d5eee;
    - wp17 d6814b433ff906ebda80e2aa1a5791a7.

## Done this session
- **Lab docs** (`spike/go-qdrant-rc1`, nothing pushed):
  - `92a2cdcea`: the D6 amendment;
  - `34b31ce78`: r3 and the reviews;
  - `8c67b8dd1`: the U11 record.
- **D6 re-review.** File: `wp17_merge_plan_v110_20261207/inputs/u10/d6_rereview_amendment.md` (§1-§9). PLAN §1 D6,
  §7 U10 and the §8 note are amended, plus one operator item (D6/C2).
  - **Sol r2** (`review_u10d6_sol_r2.md`): Codex said REVISE. The reviewing agent said APPROVE WITH CHANGES. The lead
    applied r3 (amendment §9). **The cap is reached, and nothing blocks U10 code.**
  - **Ruling:** D6 adopt stands. C1 is closed at source in the lab-only package `engine/qdrant`:
    - in `send`, `StatusError` loses `Body`;
    - a new `RequestError{Method, Path, Class, Err}` with `Unwrap`;
    - `Path` is the operation path, without the base prefix;
    - `chunkstore_update.go:263` `status %q` is redacted;
    - the detail is logged once at the client, Debug for 404/409 and Warn otherwise, with body and cause truncated to
      `logBodyBytes` 4096.
  - **Identifier rule:** reply-decoded values that the lab wrote or mapped stay in the text: point IDs, vector names,
    the schema.
  - **Why the whole transport error goes:** a refused redirect puts the server's `Location` into `url.Error.URL`
    (go1.27.4 `net/http/client.go:736-738`).
  - **C2** (MySQL server text can name paths): no lab redaction; it is an operator item. Upstream DB text reaches S3,
    S14 and S21 anyway.
- **U11 DONE:** `b065f0417` on `wp17/merge-v110` (`applyServerPort`, pins, L108 G1-d bullet, cite shift).
  - Sol diff r1 approved with changes. The lead applied F1-F4, re-ran both surviving mutants (now red), and `./cmd/...`
    is EXIT 0.
  - The integration-tier standalone startup was not run.
  - Recorded and not fixed (tag behaviour): standalone `--port N` sets both the API and the admin port.

## Next, in order
1. **U10 implementation** (implementer, worktree `/home/jo/rf/ragflow_go-wp17`, on top of `b065f0417`).
   - **Brief:** the amendment §2.1, §3 (with r3), §6 (pins Q1-Q9, Q7b, Q7c, Q8 cells, the F5 test rewrite) and
     §7 (impact step, which includes the S1 C2 check and the known `3022` match; the L17 line; the U14 D6 note; verify
     through `inputs/u3/wp17run.sh`, building before the help checks).
   - **Failure states:** PLAN §7 U10 row.
   - **Review:** a sol diff review (regular tier).
   - **After it lands:** RC-611 closes.
   - **If the S1 check finds the lab router is S1's only DB-text producer:** add that fact to the D6/C2 operator item.
2. Then U12 (title boosts ^2, reindex approved), U14, U13a, U13 (deploy; the 09o preflight), U15.
