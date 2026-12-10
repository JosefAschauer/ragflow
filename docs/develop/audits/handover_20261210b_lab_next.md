# Handover 2026-12-10b (lab session): U14-F done (RC-619 fixed in wp17); next is U14-V

Supersedes 10a. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip **`fde54cfcd`**.
- **Main checkout:** `spike/go-qdrant-rc1`. Its tip is the commit that holds this handover.

## Done this session (U14-F)
- **Fix:** the bounded qdrant `Search` accepts `{doc_id}` plus a `kb_id` that repeats the one dataset (a string or a
  one-element list, which is the oracle's merged condition). It drops that `kb_id` and sends the plain `{doc_id}`
  scroll. The code is `searchFilter` in `internal/engine/qdrant/docengine.go`; `parseChunkCondition` is unchanged.
  - wp17 commits: `3f93dc0a1` (fix) and `fde54cfcd` (diff-review fixes).
  - Rebase prompt: the L17 clause, and the L108 "RC-619" entry, which also records the accepted hint gap from diff
    review finding 1.
- **Order followed:**
  1. Red pins on the unfixed tree.
  2. The enumeration of the bounded surface, reviewed before any code.
  3. The design.
  4. Code and pins, with mutants M1-M7 killed.
  5. The diff review: APPROVE.
  6. The records review: F1-F7 applied, F8 declined.

  Every record is in `inputs/u14/u14f_*.md` and `review_u14f_{enum,design,diff,records}_sol_r1.md`.
- **Checks:**
  - `wp17run.sh test ./internal/engine/... ./internal/service/document/` was green; after the review fix,
    `./internal/service/document/` was green again.
  - `build --go` was green on the fix commit. It was **not re-run** after `fde54cfcd`, which changed only a test file
    and the rebase prompt.
  - The `--api`/`--ingestor` help prints, and the builder's linker is LLD 20.1.8.
- **Register:**
  - RC-619 is **A, FIXED in wp17, not deployed**.
  - **RC-620** is new (C, pre-existing at BASE): any fatal error after the fork purge on delete or keep-file leaves
    the row behind.
- **Pin gap (binding on U13):** the service pins inject the bounded engine on a dataset with no fork profile. So the
  router plus service composition and the order after the purge are first observed in the **U13 RC-619 smoke**. That
  smoke is now concrete in the PLAN U13 row:
  - re-parse with `delete` true;
  - a successful toggle to the opposite status, with no WARN line for that document;
  - a delete in a fork dataset whose collection exists.
- **Re-authored.** A prod gate run (about 07:30Z to 08:30Z) had polluted the shared `.git/config` with "Rebase Test".
  The prod session fixed the config. Seven main and two wp17 commits were rebuilt with `commit-tree` plus a guarded
  `update-ref`, with tip trees checked equal. The old → new map is in the ledger checkpoint. Review records and
  handover 10a keep the old IDs. The prod session has been told.

## Next, in order
1. **U14-V** (read-only, on wp17 `fde54cfcd`):
   - the six SUSPECTED engine-delete sites (`knowledge_compile/writer.go:1150,1967,1979,2006`;
     `task/knowledge_compiler_wiring.go:635`; `task/pipeline_executor.go:967`) against L23/L24's engine-delete rule;
   - a re-read of the U14-D post-review hunks (`1e460aeab`, `c7ad78c3c`, `0e2a67c02`, the `cite_check.py` patch);
   - the verifier diff check on the changed sections, now including L17 and L108 from U14-F;
   - the cite check, **re-baselined at `fde54cfcd`**;
   - record the final SHA for U13a.
2. **Gate:** U13a waits for the operator's U10 answer: merge with amendment §11's gaps (F1, F3, F4), or continue. F4
   binds the next unit that touches `connectionClass`.
3. **U13 (deploy).** Its DONE names:
   - the RC-617 preflight (now `information_schema` first);
   - the RC-619 smoke (as above);
   - the Save-path runtime proof;
   - L68 `pipeline_replay.mjs`;
   - the R32 red-set gate;
   - updating memory `feedback_rc3_server_start_does_not_migrate.md` (L30).
4. **Then U15.**

## Carried (binding)
- **Next free register number: RC-621.**
- **`AGENTS.md` in the main checkout is modified and not ours.** Leave it unstaged. Its hunk adds a "Review
  instructions" section about sabotage patterns, which the records reviewer flagged. Nothing was done with it. The
  operator has been told.
- **md5 of `.serena/project.yml`:** main `26876eb1f0c84ef9a0595b7e492d5eee`; wp17
  `d6814b433ff906ebda80e2aa1a5791a7`. Both are unchanged.
- **Before trusting new commits,** run `git var GIT_AUTHOR_IDENT` (expect Josh66) and check that `core.worktree` is
  unset.
- **Reviewers:** Codex sol works. Codex opened the wp17 CodeGraph index this time. Neon is out until about
  2026-12-12 23:00Z.
- **Tooling:** run wp17 tests and builds only through `PLAN dir/inputs/u3/wp17run.sh test|build`.
- **The 09o items:** the U13 preflight queries and the F2 option.
- **Worktree `ragflow_go-u14t`** may be removed with `git worktree remove`.
- **Process slip this session:** one import line in a wp17 test file was added with a shell script instead of Edit,
  before the first commit. The diff review covered it.
