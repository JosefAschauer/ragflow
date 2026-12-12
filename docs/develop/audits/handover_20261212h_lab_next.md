# Handover 2026-12-12h (lab session): U4b (RC-672) designed, reviewed and folded; implementation next

This handover replaces 12g. The next free register number is **RC-704**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2,
  write and commit the handover, do **not** call the handoff tool, and tell the operator. The last reading was day
  0, 11.0 of 16.7 points.

## Done this session

- **U4b design:** `audits/rc672_u4b_design_20261212.md`, revision r1.
  - The design is in `6fb49a5e44`; the fold, the review file and the register entries are in `894a3e0623`.
  - Sol r1 (`audits/rc672_u4b_design_review_r1.md`) returned APPROVE-WITH-FIXES. Codex itself said REJECT on R1, and
    the reviewer agent downgraded that after checking the code.
  - All of R1-R7 are folded into the "Revision r1" section at the top. **That section overrides §2.1 step 1, §2.2,
    §2.3 and §3 where it says so.**
- **The core of the fix:**
  - `replaced` = documents whose batch holds a `doc_deleted` and whose winner is completed or enabled.
  - Those documents get a new `Writer.StripStructureSources`: structure rows only, a server filter plus a client
    `structureRowType` check, with `knowledge_graph_kwd` selected. This runs before
    `DeleteStructureForDocs(retracted ∪ replaced)` and before the merge.
  - The `:809` early return is blocked while `replaced` is non-empty.
  - Variants: a completed document dispatches the union of its trailing completion run's `Variants`. This also fixes
    RC-700.
  - `c.tombs` and `deletedSet` are removed.
- **Register:**
  - RC-700 (rides U4b), RC-701, RC-702 and RC-703 are added, all pre-existing and class C.
  - The RC-672 entry is updated.
- **No round-2 design review.** The lead's call: the R1 rule change is small, and the diff review covers it. The cap
  is two rounds, and one is still spare.

## Next

1. **Implement U4b** in worktree `/home/jo/rf/ragflow_go-rc649`.
   - It is on `rc699/fold-log`, already merged. Fast-forward or reset it to spike `894a3e0623` first, then run
     `codegraph init`/`sync` there.
   - Use a long-lived implementer with a brief:
     - hard facts = design §0 and the r1 section;
     - the pins of §3 as amended by r1 R7: B1-B11 integration on `qdrant-go` via the rc644 harness, U1-U3 unit;
     - the mutation list.
   - Unit tests: `bash build.sh --test ./internal/ingestion/knowledge_compile/...`. Integration runner: memory
     `reference_go_lab_test_from_worktree`.
2. **Diff review:** `codex-code-reviewer`, TIER regular. Narrow question: classification, the variant union, the
   early return, and the strip predicate against §1.1 (rows #1-#11).
3. **Merge and deploy together with RC-699** (`543c08ae8e`, not deployed). DONE §4 items 3-7, including the
   **required** `a2.sh` re-run and the §4 log scan on the fixed binary:
   - zero old-literal lines;
   - exactly one `claim folded unacked inflight entries to the backlog head` line with `claim_attempts` 1.
4. **RC-672 lab acceptance** (DONE §4 item 5). S (`c6bad93d…`, knowledge_graph, `doc_struct.txt`) has structure
   products, so the acceptance is feasible. Its document is disabled now and must be enabled first. Use the hold
   technique of `a2.sh`.
5. **Then U6 and U5.** U5 must add pin S12 (design §2.5): a status winner whose batch holds a `doc_deleted` and whose
   row is missing is classified deleted. After that, A6 and A8.
6. **Blocked:** U7 stays blocked, and RC-673 waits on prod's RC-643 fix.

## State notes

- **Main checkout:** the md5 of `.serena/project.yml` is `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the
  operator's change; leave it unstaged.
- **Fixture:** W and S are kept. W is `completed`/0 with empty queues. No stub run is open.
- **DB dump** from 12g: `ragflow-go-lab/backups/ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`.
