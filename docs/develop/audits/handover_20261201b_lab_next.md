# Lab handover 2026-12-01 (b) → next lab session

Supersedes `handover_20261201a_lab_next.md`. The runtime is unchanged: api, ingestor and admin run Go `27e0bc2b`; web
`dist-da41bb363`. This session is the only writer of the production bug register.

## Since (2026-12-01 a)

- **Item 1 of the go-live-first order is done.** Register triage pass, commit `db8f33238`, audit
  `audits/register_triage_20261201/`. It went through sol r1 (REVISE, applied) and r2 (APPROVE WITH CHANGES, applied);
  the review cap is reached.
  - The register has a new section, "Lab triage 2026-12-01", above `## Entries`, covering all 392 records:
    - 167 DONE in the lab;
    - A 2: RC-103, RC-157;
    - B 9: P-RC267 RC-266/267/332/333/342/357/376; P-SYNC RC-68; P-XLANG RC-139;
    - C 123, each with a trigger;
    - D 87, each with reach evidence;
    - UNSETTLED 2: RC-97, RC-328.
  - Census Q8 is settled. rf-chat is an API-token client of chats, sessions, completions, datasets/documents,
    images/preview, citation_feedback and gold_cases. It never calls the OpenAI-compatible, Ask/search, retrieval or
    agent routes.
  - Go twins found (class C): RC-100, RC-286, RC-320, RC-335, RC-349.
  - Withdrawn A overrides: RC-255 and RC-256 are C.
  - New memory `feedback_lab_reach_is_call_path.md`: lab reach of vendored code is proven only by a call path from a
    canonical mode, or by a cited guard.
- **Cleanup (operator: "delete 1, 2, 3 and 4 if nothing uses it anymore"; backups first):**
  - **Backups:**
    - `/mnt/backup/ragflow_go_120126/`: the full tree (rsync exit 0, 42 GB), `lab_branches.bundle` (34 heads: the
      current branch, `rc19/detector` and the 32 deleted branches) and `deleted_branches.txt`.
    - `/mnt/backup/ragflow_p1_120126/`: rsync exit 23. 693 root-owned files were unreadable: `.ruff_cache`, three
      `wordnet.zip`, a flask session, an HF cache tree, and 4 `.rebase-audit-backups/*-before-20260904.json`. Those 4
      need `sudo cp` if wanted.
  - **Removed:**
    - 32 merged lab worktrees and their branches (`ragflow_go_rc19_detector` kept);
    - `.codegraph-testb518/`, `u0a_live_parse.out` and the two untracked q1e3 window runs;
    - build roots `build-{budget,p5conc,r36,r72bin,rangepar,rc2,rc3,v100}` (`build/` is live; `build-u2adm` kept);
    - session scratch older than 2026-11-30 18:00.
  - **Left over (root-owned, needs sudo):**
    - `/home/jo/rf/ragflow_go-fq21b-h/.runtime` (36 KB);
    - 4 scratch dirs under `/tmp/claude-1000/-home-jo-rf-ragflow-go/` (about 0.7 GB: 06dd5f99, 7640e619, 8381dfa1,
      bfdc8f57).
  - **Orphan process:** `claude mcp serve` pid 176514 (started 2026-10-17, parent gone) still has the deleted fq21b-h
    directory as its cwd. Not stopped.
  - **Web Jest:** the `ragflow_go-u7w` web `node_modules` is gone. Use `ragflow-go-lab/web/deps-dd5208c0` (memory
    `reference_lab_web_jest.md`).

## Next (lab), the operator's order of 2026-12-01

1. ~~Register triage pass~~ (done).
2. Read-only upstream delta report against the go-live packages. It needs a fetch; origin/main was 327 commits past
   v1.0.0 on 2026-11-23. 39 open entries carry `upstream_recheck` (register triage section).
3. Upstream-quiet packages: rf-chat on the lab (P-RFCHAT), cross-language chat + egress (P-XLANG, carries RC-139), and
   the deployment stack.
4. Parsers and connector sync (P-PARSERS, P-SYNC carrying RC-68), informed by item 2.
5. The class A entries, RC-103 and RC-157, then acceptance (WP14) and Phase 8.
   - Both are small lab-only Go fixes and can be pipelined with an implementer at any point (memory
     `feedback_lead_implementer_pipelining.md`).
   - RC-157: add `id != parent_id` to `ListFolderByParentID`, and pin with a self-parented root.
   - RC-103: a bounded stderr handler, or traceback-free decode logging.

Open from the triage:
- RC-97 (UNSETTLED): does the lab write rows without a document `doc_id` into a fork dataset's store? If yes, it is a
  Go twin of RC-97.
- RC-328: a container entry; production has not split its candidates into entries.
- Register text stale for 15 entries (listed in the triage section): add a lab line when each entry is next edited.

Waiting on others: unchanged from `handover_20261130f_lab_next.md`.
