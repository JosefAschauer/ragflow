# Handover 2026-12-12i (lab session): U4b (RC-672) implemented, gates green; diff review next

This handover replaces 12h. The next free register number is **RC-705**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2, write
  and commit the handover, do **not** call the handoff tool, and tell the operator. Last reading: day 0, 13.0 of 16.7,
  stop line 15.2.

## Done this session

- **U4b brief, gate and anchors:** `82c1d8dbfe`.
  - Brief: `audits/rc672_u4b_implementer_brief.md`.
  - Gate: `scripted_steps_20261212/u4b_gate.sh`, with `go`, `qdrant` (qdrant-go through its private address,
    `U7IT_*` env, a leftover sweep at exit) and `mutants` (prefixes `go-`, `qd-`, `gq-`).
  - Anchors: `rc672u4b_anchors.txt`, 30/30.
  - The lead dry-ran `qdrant` on the base: 14/14 `TestRC644*` PASS, 0 SKIP. The advisor found 6 brief or gate
    defects, all fixed before the spawn.
- **U4b implemented:** commit **`497351a772`** on branch `rc672/u4b` in worktree `/home/jo/rf/ragflow_go-rc649`
  (parent `82c1d8dbfe`).
  - 5 files, +889/−105: `consumer.go`, `writer.go`, `structure_merge_test.go`, new `rc672_u4b_test.go` (U1-U3) and
    new `rc672_u4b_qdrant_integration_test.go` (B1-B11).
  - Gates, lead-verified: `go` ok; `qdrant` 25/25 PASS, 0 SKIP; `mutants` 19/19 KILLED on the first run.
    Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence/`.
  - Base results matched the brief: every RED and NEW pin failed on the base, every GUARD and `TestRC644*` passed.
  - The implementer's 8 brief challenges are in its report, summarized in `trial_record.md` "U4b result". The
    notable ones:
    - U1 #4 was strengthened, and a 19th mutant `go-union-spans-deleted` was added.
    - `errDatasetStructureUnsupported` is a method, so U3 compares with `DeleteStructureForDocs`'s error.
    - `exitWriter` inherits the method and was not touched.
    - `wt_setup.sh` fast-forwarded the checked-out `rc699/fold-log` to `82c1d8dbfe`. Harmless: docs only, the branch
      is already merged.
    - The gate cannot name failing pins from a log that contains NUL bytes (oracle messages). The verdicts are
      unaffected; use `grep -a`.
- **Scripted-steps trial:** U4b numbers are in `scripted_steps_20261212/trial_record.md` "U4b result".
  - Credits per pin −3 % against U3a; the line is −30 %. Context per turn 148k.
  - Quality: 0 fix cycles, 19/19 first-run kills.
  - The operator asked in this session whether the automation works better. The lead's answer: quality yes; credits
    proven only on the small stage. A re-scope proposal is in the record.
- **RC-704 registered** (`fede7bcfda`): prod relay IMG-1, prod B, lab D. The Go store is strict, `chunk.go:2630`,
  `:2648`; `minio.go:229-240`. Prod acked and will relay LIVE with the inv329 cutover.

## Next

1. **Diff review** of `82c1d8dbfe..497351a772`: `codex-code-reviewer`, TIER regular. Per memory, Terra is the default
   for routine reviews; Sol is allowed.
   - Findings go to `audits/rc672_u4b_diff_review_r1.md`.
   - Narrow questions, per handover 12h and design §4 item 2:
     - (a) the classification and the variant union against §1.1 rows #1-#12, including the implementer's #4
       strengthening;
     - (b) the early return at `:809`;
     - (c) the strip predicate and filter against r1 R4 and R7;
     - (d) the shared `stripSources` helper: `StripMergedSources` behaviour unchanged (filter, fields, history);
     - (e) the removal of `tombs` and `deletedSet`: nothing reads them.
   - Hard facts for the brief: this handover, the brief, the evidence directory, and the report notes above.
2. **Merge to spike and deploy together with RC-699** (`543c08ae8e`). DONE §4 items 3-7:
   - check the ingestor help and `ld.lld`;
   - the **required** `a2.sh` re-run and the §4 log scan on the fixed binary: zero old-literal lines, exactly one
     `claim folded unacked inflight entries to the backlog head` line with `claim_attempts` 1;
   - retrieval smoke and the log scan.
   Deploy recipe: memory `reference_lab_go_binary_deploy`.
3. **RC-672 lab acceptance:** S (`c6bad93d…`, `doc_struct.txt`), using the `a2.sh` hold technique. Enable the document
   first.
4. **Register:** update the RC-672 and RC-700 entries (fix commit, deploy). Add S12 to the U5 binding note.
5. **Then U6 and U5** (U5 adds pin S12), then A6 and A8. U7 stays blocked, and RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` is on `rc672/u4b`, clean.
- **Fixture:** W and S are kept, and no stub run is open. DB dump from 12g:
  `ragflow-go-lab/backups/ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`.
