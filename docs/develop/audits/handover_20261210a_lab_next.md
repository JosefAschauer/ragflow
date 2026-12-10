# Handover 2026-12-10a (lab session): U14-R done; RC-619 found; next is U14-F, then U14-V

Supersedes 09w. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip **`0e2a67c02`** (unchanged this
  session).

## Done this session (U14-R, main checkout `spike/go-qdrant-rc1`)
- **Commits:** `785c4213a` (records), plus the follow-up commit that holds this handover (the RC-619 `KeepFile`
  correction and the dispositions read note).
- **Register:**
  - RC-617 (C; live read-only lab MySQL probe: no `database_version` table, `structure_published` present);
  - RC-618 (C, test-only);
  - **RC-619** (see below);
  - RC-68 re-scoped to connector-internal skips (B stays, P-SYNC; table `inputs/u14/rc68_connectors.md`);
  - RC-494 narrowed (C);
  - RC-614 gains the non-DeepDOC cite;
  - the seven U6 rows answered "defect at the merged tree": RC-129, RC-397, RC-418, RC-458, RC-501 and RC-503 yes;
    RC-499 no. No existing row changed class.
- **Facts:** `inputs/u14/u14r_facts.md`.
- **PLAN:**
  - the U14 row's DONE line;
  - the §8 F1 nil-engine branches;
  - the U13 row gains the RC-617 preflight and an RC-619 smoke;
  - a new **U14-F** row; U13a now depends on U14-F.
- **Ledger:** checkpoint 2026-12-10 at the top. It names the vendored-cite drift for the next re-vendor's cite pass.
- **Review:** `review_u14r_sol_r1.md` (sol, REVISE) and `review_u14r_sol_r1_dispositions.md`. Finding 1 became RC-619;
  findings 2-12 were applied. No round 2.

## RC-619 (A-candidate, merge-introduced, gates U13a; code read only, not probed at runtime)
- Upstream `a18c60ba1`'s `engine.VisitChunkGroups` (`internal/engine/group.go:44`) adds `kb_id` to the filter, and
  Qdrant has no `GroupChunks`.
- The bounded engine's `Search` accepts exactly `{doc_id}` (`qdrant/docengine.go:367-369`). Before the merge,
  `documentKnowledgeCompileTypes` sent `{doc_id}` only.
- `deleteDocumentFull` fails at `document_crud.go:402` after `forkGuard.Purge` (`:385`): the purged document's row
  survives. The re-parse clear fails at `document_parse.go:510`. `RemoveDocumentKeepFile` refuses before its purge.
- The knowledge-compile reader (`reader.go:249`) has the same shape; its reach is not traced.

## Next, in order
1. **U14-F** (code on `wp17/merge-v110`; follow the `production-change` skill):
   1. a red pin through the router on the unfixed tree first. "Gates U13a" rests on a code read;
   2. an enumeration, reviewed before any code: every request shape the merge changed that reaches the bounded engine
      for a fork scope, not only the two callers found. The per-row checks never asked this question;
   3. design (bounded `Search` accepts the scoped `kb_id` equal to `KbIDs[0]`, or the router or caller drops it),
      sol design review, code, pins with killed mutants, sol diff review;
   4. settle the class letter ("A-candidate" is not one), and add the rebase-prompt entry and the L108 pin text in
      wp17.
   - **Gap binding on U14-F's design review:** the RC-619 entry, the U14-F row and the U13 preflight and smoke lines
     had no reviewer pass.
2. **U14-V** (read-only, on the tip after U14-F):
   - the six SUSPECTED engine-delete sites (`knowledge_compile/writer.go:1150,1967,1979,2006`;
     `task/knowledge_compiler_wiring.go:635`; `task/pipeline_executor.go:967`) against L23/L24's engine-delete rule;
   - a re-read of the U14-D post-review hunks (`1e460aeab`, `c7ad78c3c`, `0e2a67c02`, the `cite_check.py` patch);
   - the verifier diff check on the changed sections;
   - the cite check, re-baselined at the new tip: the `0e2a67c02` baseline goes stale once U14-F lands code;
   - record the final SHA for U13a.
3. **Gate:** U13a waits for the operator's U10 answer: merge with amendment §11's gaps (F1, F3, F4), or continue. F4
   binds the next unit that touches `connectionClass`.
4. **U13 (deploy).** Its DONE names:
   - the RC-617 preflight;
   - the RC-619 smoke;
   - the Save-path runtime proof;
   - L68 `pipeline_replay.mjs`;
   - the R32 red-set gate;
   - updating memory `feedback_rc3_server_start_does_not_migrate.md` (a fork column needs a lab-hook step, L30).
5. **Then U15.**

## Carried (binding)
- **Next free register number: RC-620.**
- **`AGENTS.md` in the main checkout is modified and not ours.** Leave it unstaged.
- **md5 of `.serena/project.yml`:** main `26876eb1f0c84ef9a0595b7e492d5eee`; wp17
  `d6814b433ff906ebda80e2aa1a5791a7`. Both are unchanged this session.
- **Reviewers:** Codex sol works. Neon is out until about 2026-12-12 23:00Z. Codex could not open the wp17 CodeGraph
  index (SQLITE_CANTOPEN); the reviewer agent ran the CLI itself.
- **Tooling:** run wp17 tests and builds only through `PLAN dir/inputs/u3/wp17run.sh test|build`.
- **The 09o items:** the U13 preflight queries and the F2 option.
- **Worktree `ragflow_go-u14t`** may be removed with `git worktree remove`.
- **Process slip this session:** one two-cite register fix was made with `sed -i`. The ledger records it. Use Edit
  only on shared files.
