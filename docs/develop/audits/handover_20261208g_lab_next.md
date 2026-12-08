# Handover 2026-12-08g (lab session): WP17 U3 layer 5 R3-7 done; next is round 3a

## State (unchanged from 08f unless stated)
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, HEAD `72032afa8`,
  `MERGE_HEAD` `43ee1ef65`). The working tree equals the index, which is tree `fdab4acb0`.
- **Current snapshot: `refs/wp17/u3-l5r2` = `96aef0d42`.** R3-7 was read-only, so the tree is unchanged.
- **Red by design until round 3a:**
  - `ingestion/knowledge_compile`: D1-KC (`vectorless_store_test.go:84`).
  - `server/api`: F-1 (`server.go:217`, `fork_retrieval_kind_test.go:395,401`).
  - Probe overlay: `u3-work/l5/r2/probe/` (mounts in `r2/probe_mounts.txt`).
- **Index danger, unchanged:** never run `merge --abort`, `reset`, `checkout`, `restore`, `stash` or `add -A` in the
  worktree. To recover: `git read-tree <snapshot>`.
- **Environment:**
  - Plan §8 "U3 environment".
  - Runner: `inputs/u3/wp17run.sh` (`build` | `test` | `mysql`).
  - Mutant runner: `u3-work/mutate.sh` with `MUT_ROOT=/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5`.
- **HEAD reads:** the main checkout's **production** Go equals `72032afa8`; only 7 U0 test files differ. So the main
  checkout's CodeGraph index answers "HEAD callers". Read HEAD files as `git -C /home/jo/rf/ragflow_go-wp17 show
  72032afa8:<path>`.
- **CodeGraph:**
  - Run `codegraph sync /home/jo/rf/ragflow_go-wp17` before each sub-round's impact checks.
  - **It misses interface dispatch** (R3-7: `writer.go:416` `RecordPageEdit` via `pageCommitter`) and method values.
    Add a Serena `find_referencing_symbols` call or a literal grep.
  - The implementer agent has no Serena; tell it to grep.
- **Records** (`inputs/u3/`): `report_layer5_r1.md`, `report_layer5_r2.md` and **`report_layer5_r3_7.md`**. Their
  "Lead rulings" are binding (r2 supersedes parts of r1, as marked there).
- **Subagents cannot write report files.** Their report is their reply text; the lead saves it into `inputs/u3/`.
- **Brief template:** `u3-work/l5/brief_l5_r2.md` (hard facts, git rules, gate wording), and
  `u3-work/l5/r3_7/brief.md` (read-only form).

## Next, in order
1. **Round 3 as sequential sub-rounds, with a lead snapshot between each.** Write each brief from
   `report_layer5_r2.md` "Lead rulings" and use a fresh implementer when one's context is spent.
   - **3a, wiring:**
     - **F-1 (R3-1):** agent tools get the lab's wrapped fork-retrieval adapter, not the tag's bootstrap one
       (`server/bootstrap/retrieval.go:46`). Pin it with a mutant that keeps the tag's registration. Impact first on
       `wireForkRetrieval` and `InitLocalVariables`.
     - **C46:** HEAD's four route groups (`router.go:479-519`, `CommitFolderResolver` `:510`), the `server/api`
       wiring (`server.go:329,399`) and a pin on the real router.
     - **D1-H:** `fileCommitSvc`, `NewDatasetArtifactHandler`, and `RecordPageEdit` best-effort (HEAD
       `dataset_artifact.go:40,44-45,144-188`, `server.go:349`). Pins: content changed → one commit, unchanged → none,
       recorder error → the edit still succeeds. Mutant: skip the call.
     - **D1-KC:** HEAD `writer.go:130,154-155,216,219,308,313-462`, `consumer.go:115`, `service.go:89`.
   - **3b, `ingestion/service`:**
     - C17, conditional on reading `fork_redelivery` coverage first;
     - the DR cells, with `nil_database_guard_test.go` read first;
     - DZ-a/b, DL ×2, C20, R3-4;
     - R3-5, after a trace;
     - Q-TT `forkmodetest.Off`.
   - **3c:** C1/P-M1, C23, RV-4 (a), R3-2, R3-3, R3-6, Q-TN (U+2018).
   - **3d:** D3b (`deprecatedHTML4Excel`, the migration comment, the CSV and XLSX pins, a log-capture cell) and the
     `ingestion/task` wiki-vectorless fixture.
     - Per R3-7, the `office_table_render.go:97-100` doc comment keeps the **tag's** wording.
     - **Q-HL first** (`report_layer5_r3_7.md` rulings):
       - Find the call path from a canonical lab mode into `vision_sidecar/vendor/rag/app/naive.py` `chunk` with a
         stored `parser_config`; it reads `analyze_hyperlink`/`hyperlink_urls`.
       - Reachable: restore both keys to `ingestionRetiredFlatKeys` (HEAD `dao/ingestion_parser_config_migration.go:220-221`),
         with a pin.
       - Unreachable: take upstream and record the call-path evidence.
   - **3e:** BG-PY last. Reword the 14 comments and leave the guard byte-identical.
   - **`tools/buildguard` is in every sub-round's gate.**
2. **Layer 6, then the rest**, as in handover 08f "Next" item 3. Additions from R3-7:
   - **C46 heartbeat starter:** `service.AdminServiceClient` is gone from the tree. The lab starter builds a local
     `AdminClient` (`NewAdminClient` + `InitHTTPClient` + `SendHeartbeat`). The call sites now sit at api `:379`,
     ingestor `ingestion/ingestor/server.go:209`, syncer `internal/syncer/server.go:133` and chatter `:54`; PLAN §3's
     line numbers have drifted.
   - **New item, not defined in 08e:** check whether the tag pins partial-failure batch status elsewhere, and record
     the result (`TestBatchUpdateDocumentStatusRetainsPartialFailure` went with D8's `60d466f44`). A behaviour with no
     pin left goes to the lead for a ruling.
   - **The U3 diff review** names the upstream commit that moved the bot-history session store
     (`API4Conversation` → `entity.ChatSession`, `bot_completion_history_test.go`). The citation is still open.

## Done this session
- **R3-7, a read-only implementer unit** (`report_layer5_r3_7.md`).
  - The control passed: it found all three known rows.
  - One LOST row, a comment only; the tag's wording stays.
  - Every other reference is ruled or moved.
  - All 128 pattern-only lines were read, and none is unexplained.
  - The lead verified the rows outside the symbol set (all upstream removals) and ruled on them.
- Ledger checkpoint and this handover are in the same docs commit.

## Binding carried forward
- Everything in 08f "Binding carried forward" and "For U14", and the R3-7 rulings.
