# Upstream delta report against `v1.1.0`, 2026-12-07: design (r3)

WP17 step 1 (memory `feedback_merge_only_on_releases`: a new GA tag means a delta rerun first, then a merge plan
with an astra review before any hunk). Read-only: no merge, no worktree, no code change. The merge plan is a
separate unit with its own brief.

The 12-01 report (`audits/upstream_delta_20261201/`) is the method and the baseline. This directory adds to it and
leaves it untouched.

## Hard facts (lead, this session, computed with git)

- On 2026-12-07, upstream tagged GA `v1.1.0` = `43ee1ef65` (2026-12-07 19:49 +0800). It was fetched as a single tag;
  local `origin/main` was not moved (it is `f038ee3be`, from 12-03). **Every script, brief and command uses the sha
  `43ee1ef65`**, never `origin/main` or the tag name.
- `git merge-base HEAD 43ee1ef65` = `db1cd5929` = `v1.0.0^{commit}`.
- `v1.0.0..43ee1ef65` holds 716 non-merge commits and 0 merge commits. Every `%h` is 9 characters.
- The 12-01 head `f4ffbe063` is an ancestor of the tag, and **161 non-merge commits** came after it.
- The 12-01 report's lab baseline is `2ce26aad7` (= `099d9c9bf^`).
- The 12-01 report's cited upstream commits are all in the tag (49 checked; the two cited shas outside it are lab
  commits).
- `05c239a8c` (#22506, the `dialog.top_k` type fix, dated 2026-11-19) is in the tag, so RC-555 closes with this
  merge.
- `internal/dao/sync_task.go` is identical on lab `HEAD` and the tag, so `CompleteSyncTask` is
  unchanged. That is the only file checked. The rest of RC-68's path is not checked: `sync_document.go`, which is in
  the 12-01 P-SYNC conflict column, and the new conflicts `dao/connector.go` and `server/syncer/server.go`. U6
  settles it.
- The trial merge conflicts in 117 files (12-01: 106): 104 in both, 2 gone (`internal/server/admin/server.go` and
  `internal/service/dataset_artifact_service.go`, both moved upstream), and 13 new, among them
  `internal/service/datasetartifact/service.go`, a directory upstream added.
  - **Correction (D1/D2, 2026-12-07):** the 2 "gone" files are not gone. Upstream renamed both
    (`internal/server/admin/server.go` → `internal/admin/server.go` R053, `dataset_artifact_service.go` →
    `datasetartifact/`), and the conflicts sit at the new paths. With `--no-renames` tree diffs, `both.txt` holds 258
    files, not 253, and these two are among them (`map_units.py`, commit `936f03fd6`).
- Since `2ce26aad7` the lab has changed 1,622 files (1,076 under `docs/develop`, 192 vendored). That covers P-PARSERS
  T1-T3a, P-XLANG U3, RC-507/510, R1 and the U0 re-vendor, and P-RC267 U1-U10.

## Question

The same as 12-01, asked at the tag:
- For each go-live package (P-PARSERS, P-SYNC, P-RFCHAT, P-XLANG, P-DEPLOY): which upstream commits touch code it
  writes or calls, whether they overlap with or replace the lab's approach, and the verdict (QUIET / ABSORB /
  WAIT/ADOPT) by the `merge.py` rule.
- For each open register row with `upstream=yes`: the U6 question.

New output: the **merge-cost map** for the merge plan (the conflict files grouped by package, with their upstream
shas).

## Approach: full re-exploration at the tag; 12-01 rows are the baseline, not inputs

Neon r1 F1/F3/F5 showed that reusing 12-01 rows cannot be made safe by file intersection, because of three things:
- the lab's lab-only edits since `2ce26aad7`;
- upstream edits, renames and reverts after `f4ffbe063`;
- package-rule drift.

So **every package row in `v1.0.0..43ee1ef65` is explored again, against the lab at `HEAD`**. The 12-01 `merged.tsv`
is used only afterwards, in `rescore_diff.tsv`.
- It lists each (unit, sha) whose `replaces`, `lab_conflict`, `kind` or `packages` changed, and each 12-01 key missing
  from the new `merged.tsv`.
- Both files carry the `replaces` column, because `merge.py` writes it under that name.
- Each change is given one cause: a lab change, an upstream change, or label noise. Label noise is either
  `textual`↔`semantic`, or `textual`↔`none` from the 12-01 U1 explorers counting non-unit files.
- **Every `replaces` flip is adjudicated by the lead in D3.** Where the new explorer erred, a `lead_overrides.jsonl`
  entry corrects it and `merge.py` and `write_sets.py` run again. Otherwise the verified cause is recorded for D5.
- That diff is the control.
- `BRIEF.md` defines `lab_conflict: textual` as an overlap in unit files only.

The 12-01 `lead_overrides.jsonl` is not copied. Its 5 rows are checked again in R-del (below), and each new override
cites its evidence.

## Tooling changes (copies of the 12-01 scripts; each change named)

- `map_units.py`:
  - `TIP` comes from `DELTA_TIP` and is read in `main()`, not at import time, and the abbreviation is pinned
    (`--abbrev=9`).
  - A rule maps `internal/service/datasetartifact/` to U5 and to the P-RFCHAT read set only, the same as the flat
    `dataset_artifact_service.go` (12-01 rows `0976cf30e`, `b305b6561`, `269e16f9a`).
  - D1 also writes `both.txt` and `merge_tree_conflicts.txt`:
    - The conflict list comes from `git merge-tree --write-tree --name-only --no-messages HEAD 43ee1ef65`. Exit 0
      and exit 1 (conflicts) are both accepted.
    - The tree OID on line 1 is stripped, so the file holds paths only.
    - `both.txt` is written before it is read.
  - D1 writes `register_paths.tsv` against `43ee1ef65` for the U6 rows (below).
  - A non-empty residual exits 1.
- `merge.py`: `lead_overrides.jsonl` is optional and schema-checked, and an unknown override key is an error that is
  not applied. The script exits 2 when any package is UNSETTLED, after writing its outputs.
  - **D3 correction (2026-12-07):** the schema check ran on explorer rows before overrides and its errors were never
    cleared, so a corrected row still failed with exit 1. It now runs once on the final row set, after overrides, and
    a key overridden twice is an error (before, the last one won silently). Controls: the 12-01 replay is still
    byte-identical; one `feat` override clears exactly one schema error (39 → 38); a duplicate override is reported.
- `write_sets.py` reads the conflict list as non-empty lines; there is no `[1:]` any more. Its WRITE globs gain the files that P-PARSERS T1-T3a and P-XLANG U3 own, each with its commit.
- New `rescore_diff.py` (12-01 `merged.tsv` vs the new one, columns mapped `replaces`↔`replaces_lab_approach`) and
  new `conflict_map.py`.
- `BRIEF.md` and `BRIEF_U6.md` are rewritten for `43ee1ef65`: no `origin/main`, new counts, and the U6 row list below.
- New `d3_rdel_dellines.py` (07w item 2, part 5). Per commit it lists:
  - the lines deleted from non-stub, non-test Go files that `git blame -C -C` on the parent places at or before
    `db1cd5929`;
  - every `!ee` stub file the commit adds, modifies or deletes, as `STUB-<A|M|D>`. The stub test is the
    `//go:build` line above the `package` clause, which sits below the licence header.

  Non-Go deletions are outside this check. Output: `d3_rdel_dellines.tsv`.
- New `d3_rename_followups.tsv` (part 5): the hand merges of the commits after each rename of a lab-modified path.
- `d3_sites.py` must run from the repository root. Run from the audit directory, git resolves its pathspecs
  relative to that directory, and every `up_stat` comes out as 0, with no error.

## D3 lead adjudication (2026-12-07)

- **Tools.** `d3_overrides.py` builds `lead_overrides.jsonl` from the explorer rows: mechanical patches (kind spelling,
  `lab_conflict` = textual iff the overlap is non-empty) and then `d3_manual.jsonl` (one line per key, each with its
  evidence). `d3_evidence.py` → `d3_evidence.tsv` (per unknown row and unit file: upstream and lab line counts, Go
  functions both touch). `d3_mergefile.py` → `d3_mergefile.tsv` (per-commit `git merge-file` of each lab-modified unit
  file: conflict blocks and the functions they sit in; an approximation, because a commit's pre-image can contain
  earlier upstream commits).
- **`replaces_lab_approach: yes` rule**, applied to every unknown row and to every manual `yes`:
  - R1: upstream deletes, moves to ee, or re-allocates something lab code registers, calls as a capability, or pins
    (a lab site is cited). A signature change that lab callers simply follow is `semantic`, not R1.
  - R2: upstream implements a capability for which the lab has its own lab-authored implementation (a twin).
  - R3: upstream restructures a function in which the lab carries behaviour of its own (lab diff in that function),
    so the lab behaviour must be re-implemented in the new structure. Conflicts that only re-seat lab hunks, and
    restructures of post-v1.0.0 upstream code the lab never had (pre-image not at lab HEAD), are not R3: they are
    merge cost, carried by `lab_conflict`.
  - Not `yes`: upstream changing upstream-authored code that the lab calls unchanged (`semantic` at most), or a new
    upstream capability the lab lacks.
  - **Lab site = lab-written (2026-12-07, D3 part 2), for R2, R3 and R1 pins.** For a twin (R2), a restructured
    function (R3) or a pin (R1), a cited site counts only when the lab wrote it. `d3_sites.py` → `d3_sites.tsv` blames
    each cited `path:line` over `db1cd5929..HEAD`; a line whose commit is an ancestor of `db1cd5929` is v1.0.0 code
    that the lab carries unchanged.
    - For R3, a function name in a hunk header that both sides share is only a pointer. Either the lab's diff is
      inside the function body the commit restructures, or the commit routes the write path around a callee that
      holds lab behaviour (`4572889e8` U5).
    - Control: `d3_labconflict.py` → `d3_labconflict.tsv` lists the per-commit conflict blocks whose ours side holds
      lab-written lines.
  - **Sweep of the `no` rows (2026-12-07, D3 part 2 item 1).**
    - **Key set.** `d3_labconflict.py` covers every row of `commits_U*.tsv`: each commit's unit files that the lab
      modified (735 file lines). Merges run with `--diff3`.
    - **Block table.** `d3_labblocks.tsv` adds one line per lab block, with these columns:
      - `removed`: base lines the commit drops; 0 means it only inserts;
      - `drift`: the block also conflicts with v1.0.0 as ours.
    - **Coverage.** 98 `no` rows have lab blocks:
      - 65 were new and recorded in `d3_sweep.tsv`;
      - 31 have a `d3_manual.jsonl` line;
      - 2 are caused flips.

      After the route-around result, 97 `no` rows have lab blocks: 64 in `d3_sweep.tsv`, 31 manual, 2 caused flips.

      `d3_sweep_check.py` exits 1 on a `no` row with lab blocks that has none of these three records.
    - **Limit of `removed`.** It compares sets of stripped lines. A commit that wraps or reorders existing lines
      around lab lines (a new transaction, closure or `if`) can show 0.
      - **Adjacency recheck (settled, 07x item 0).** `d3_adjacency_check.py` redoes each `adjacency` row's merge and
        requires each lab block's base side to appear in its theirs side as an ordered subsequence of whole,
        unstripped lines, so a re-indent fails.
      - Positive controls fail as they should: every lab block of `d6fd68a88` U4, and 19 of `4572889e8` U5's
        restructured blocks.
      - 22 of the 23 rows pass. `079d05177` U5 failed. Read, it wraps the v1.0.0 `hydrateChunkVectors` call of
        `RetrievalTest` in an openGauss `if`, while the lab's lines in that block (the fork route) stay untouched.
        It is now `re-seat`. Its former evidence ("removed 0") contradicted its own `d3_labblocks.tsv` line
        (removed 2).
      - No new `yes`. The check exits 0.
    - **Result: no new `yes`.** The sweep's classes are adjacency, drift (post-v1.0.0 pre-image), re-seat,
      keep-ours (the lab replaced the code the commit edits), port, convergent and comment.
    - **Package-free rows.** Two are named for D5 as merge cost: `9e73e0ce7` (R3-shaped) and `ceefd3391`
      (R2-shaped). Package-free rows reach no verdict (`merge.py`), so they are recorded, not overridden.
    - **What `drift` does not decide.** `drift = yes` does not rule out R3: `d6fd68a88` U4 drifts and is R3. Read
      every block with `removed` > 0.
    - **Test files.** A block in a `_test.go` file is merge cost. It counts only as an R1 pin that a row cites.
    - **Limit.** The control sees only lines the lab added. A lab deletion inside a restructured function shows no
      block.
    - **Route-around** (commits that add a writer which bypasses a lab guard, which this control cannot see): see
      the route-around result below.
  - **Route-around result (2026-12-07).** `d3_routearound.md` is the explorer's enumeration. For five guard families
    it lists each raw-primitive call site at `43ee1ef65` that is new against HEAD, and attributes it to a commit:
    - L6, metadata lock and lease;
    - L44, folder-bucket object removal;
    - L24, run lease;
    - L30, retrieval refusal;
    - L48, folder row lock.

    None of the lab guards exists at the tag. The lead's adjudication:
    - **New `yes` (R3, route-around).** Both are in `d3_manual.jsonl`, with cause `rule` in `d3_causes.tsv`.
      - `17046f665` U5: the commit moves the STOPPING → STOPPED finalization out of `TransitionTaskToRunning`
        (the call the lab's `handleAndExecute` makes under the L24 lease) into the shared `FinalizeStoppingTask`.
        It then calls that from the new unleased startup `recoverStoppingTasks`: a rerouted existing path.
      - `6810f0447` U5: dataset delete's `stopDatasetIngestionTasks` writes `Update("status", STOPPED)` over
        RUNNING/STOPPING tasks after a timeout (`crud.go:1060`). It is called at `crud.go:501`, before
        `DeleteDatasetTx`, without the lease. Its `d3_sweep.tsv` line is withdrawn.
    - **`no`.**
      - L24: `d913e2dab` `stopIngestionTasks` and `RequestStop` only request a stop, which the leased delivery
        finalizes. `eabd5a2a2` (`retryWithFreshRunIdentity`, FAILED/STOPPED → CREATED) moves no task to RUNNING.
      - L30: `b0398e802`'s two new nlp retrieval callers are covered, because the HEAD refusal (`guardFork`) sits
        inside nlp `Search`, the callee.
    - **Already `yes` on their commits' rows.** The L6, L44 and L48 hits belong to `4572889e8`, `f4d99ab4f`,
      `a4b05638c` and `ef2e601d7`.
    - **Lab divergence, not upstream additions.** Some sites are already present at `db1cd5929`:
      - `22ea6f46d`'s `removeFileObject` (keep-ours in the sweep);
      - the `crud.go` `kb_id` metadata delete.
    - **L48 attribution (settled, 07x item 0).** `git blame 43ee1ef65` gives both lines to `d9e359d48`, which is
      an ancestor of `db1cd5929`:
      - `file_folder.go:813` (`moveEntryRecursive`, base `:818`; HEAD replaced the function with `moveIntoFolder`);
      - `document_upload.go:327` (`addFileFromKB`, base `:255`; HEAD uses `tx` under `LockParentFolder`).

      Both are lab divergence, not upstream additions, so no candidate commit. The three unverified sites:
      - `document/sync_document.go:341` (`updateSyncDocumentFile`) writes the same four keys (`name`, `location`,
        `size`, `type`) as HEAD, with no `parent_id`;
      - `dao/file.go:648` and `:706` sit inside the constructors whose writes are `:660` (`newAFileFromDataset`,
        which is unlocked at HEAD `:605` too) and `:719` (`addFileFromKB`, locked at HEAD `:657`/`:660`); both blame
        to `d9e359d48`, which is base-present.

      The only in-range L48 writer in that file is `:688`, from `a4b05638c`, which is already `yes`.
    After the result: 35 `yes` rows. P-PARSERS 5→7 and P-RFCHAT 15→16; all five packages are still **WAIT/ADOPT**.
    `merge.py`, `rescore_diff.py` (13 flips, each with a cause) and `d3_sweep_check.py` exit 0.
  - **Route-around result 2 (07x item 0): engine chunk mutations, L87, L31.** `d3_routearound2.md` is the explorer's
    enumeration; families 2 and 3 there are partial, and the lead's reads below complete them.
    - **Guard placement at HEAD.** These guards decide coverage.
      - The engine side is the callee. `fork_qdrant_router.go` routes each chunk mutation by dataset profile. The
        bounded `qdrant.DocEngine` then refuses `InsertChunks` (`docengine.go:85`), and any `UpdateChunks` other
        than single-key `available_int` or pagerank (`:571`). A delete condition key outside
        `kb_id`/`doc_id`/`id`/`available_int` is also refused (`parseChunkCondition`, `:177`).
      - `DeleteChunks` passes the text-write fence (`forkindex.TextWriteFence`, `fence.go:19`), which refuses only
        while a lexical migration is active.
      - L23 purge, L87 `RefuseMixed` and L31 routing are on the caller side.
    - **Engine family: no new `yes`.**
      - `807b1c7c0` U5 stays `no`. The fork run reaches `docStateUpdater.apply` (HEAD `fork_document.go:298`). The
        tag's `apply` adds `recordParseVersion` → `removeDroppedChunks` → `DeleteChunks` `{id, kb_id, doc_id}`, a
        shape the bounded engine and the fence admit. But in this tree `chunkversion.OpenChunkIDs` is the `!ee` stub
        that returns nil (`43ee1ef65` `chunkversion/stub.go:17`, `:51`), so `dropped` is always empty. HEAD's
        `forkPipelineResult` also sets no `TenantID`, so `removeDroppedChunks` returns early.
      - **D5:** in an ee build the delete would remove fork rows outside the L23 purge.
      - **D5:** `4572889e8`'s `recordParseVersion` runs for fork documents with an empty kept set. Read: the CE
        stubs `OpenChunkIDs` and `AppendTombstones` do nothing. Not read: its version reservation and version-row
        writes.
      - `72ea8b06d`'s `revertChunkSwitches` (`chunk.go:1367`) writes `{id, available_int}`, two keys, and the
        wiki `UpdateChunks` (`datasetartifact/service.go:557` `UpdateWikiPage`, `:946` `RestoreWikiPage`) write
        content fields. The bounded engine refuses both for fork datasets, because it accepts only a single-key
        `available_int` or pagerank update.
      - The new knowledge-compile deletes are refused by the callee:
        - `72ea8b06d`'s `markerFilter`, `structureFilter`, `navFilter` and `wikiGraphDeleteFilter` (keys
          `scope_kwd`, `compile_kwd`, `knowledge_graph_kwd`, `type_kwd`);
        - `61a7f4ae1`'s link-field `UpdateChunks` (`writer.go:262`), and the `source_doc_ids` update (`:1188`).
      - `datasetartifact` deletes:
        - `DeleteDocumentGraph` (`:1691`) and `DeleteSkills` (`:1852`) are base-present; HEAD has them at
          `dataset_artifact_service.go:985` and `:1110`.
        - `DeleteWikiPages` (`:784`, `72ea8b06d`) has no caller in the community tree at the tag.
      - `fd2e83f30`'s `reconcileDocumentCompiledProducts` (`pipeline_executor.go:978`) and the new `AddChunk`
        inserts are not reached by fork documents:
        - HEAD `ingestion_service.go:1386` returns to `runForkDocument` before the pipeline executor;
        - the bounded engine refuses inserts.
    - **L87: no new saver.** The range's new dataset-id assignments are retrieval-time requests (agent tools,
      `agentic_rag`, `agentic_pipeline`, `dataset/search.go`), not stored sets (lead read). The explorer reports, but
      the lead has not read, that the stored savers (chat create and update, `UpdateSearch`) are base-present and
      that HEAD's `RefuseMixed` sits in them.
      - Limit: the token grep was case-sensitive, and canvas DSL, Dify and memory stored sets were not enumerated
        by guard host. Settled in route-around result 3.
    - **L31: no new `yes`.**
      - **`af492ba97` U4 stays `no`.** The new startup migration `migrateIngestionLegacyConfigs` (target
        `v1.0.0.2`, `database.go:803`) converts and deletes the owned Python flat keys (`layout_recognize`,
        `chunk_token_num`, `delimiter`, ...) of every `knowledgebase` and `document` row that has a built-in
        `parser_id` and no `pipeline_id`. It also normalizes canvas DSLs (`user_canvas`, `user_canvas_version`).
      - It never writes the fork's settings. Those live in `fork_dataset_profile.parser_config` and
        `fork_document_config` (`entity/fork_profile.go:37`, `:51`), which no migration touches.
      - Read-only lab query (2026-12-07):
        - all 27 fork-profile `knowledgebase` rows and their 116 `document` rows carry node-shape `parser_config`
          with none of the owned flat keys, so `migrateParserChunkerTokenizerConfig` returns at `!owned`;
        - all 27 `fork_dataset_profile` rows carry the flat keys.
      - Marker: `mysql_migration.database.version` = `v1.0.0.1`. The v1.0.0.2 migration would run once after the
        merge, over the node mirror only; this is not a present defect.
      - Briefly recorded as `yes` in `c9629aba9`, then reverted after this query, before any later commit used it.
      - `4572889e8`'s new `parser_config` writes sit inside upstream `UpdateDataset`. HEAD routes fork datasets to
        the fork's route before that function, at `handler/dataset.go:574-579`.
      - The `handler/dataset.go` `parser_id` change is in the list-params allowlist; it is not a writer.
    - **Startup migrations as a writer class.** The new migration files and the migrate-path call list differ
      between HEAD and the tag: new are `migrateAgentSessionVersions`, `migrateIngestionLegacyConfigs`,
      `migrateSQLiteStore` and `connector_credentials_migration.go`. Pattern grep of their writes and of the
      changed migrations' added lines (`Model`, `Table`, `Update`, `Exec`) finds these tables:
      - `agent_checkpoint_workflow`;
      - `user_canvas_version`;
      - API rows;
      - connector `config`;
      - the model-group drops;
      - the SQLite schema;
      - the ingestion parser-config pair above.

      None of them is a table that L6, L24, L48, L31 (fork tables) or L87 guards. The grep is pattern-based.
    - **L30 reopened.** Code outside nlp builds `enginetypes.SearchRequest` and calls engine search directly. It
      does not call nlp `Search`, so "L30 is covered by the callee guard" holds only for nlp entry points. Settled in
      route-around result 3. The example named here, `compiled_evidence.go` `claimSearchRows`, is not new: HEAD has
      it at `:511`.

    After result 2: still 35 `yes` rows, unchanged. `merge.py` (738/738, 145 overrides), `rescore_diff.py` (13
    flips, each with a cause), `d3_sweep_check.py` (64 sweep, 31 manual, 2 caused) and `d3_adjacency_check.py` exit
    0. All five packages are still **WAIT/ADOPT**.
  - **Route-around result 3 (07y item 0): L30 raw engine-search callers, L87 by guard host.**
    - **Tool.** `d3_routearound3.py l30|l87` → `d3_routearound3_l30.tsv`, `d3_routearound3_l87.tsv`.
      - It lists the regex hits per enclosing function at the tag, at HEAD and at v1.0.0 (`db1cd5929`). `NEW`
        means no hit at HEAD, `CHANGED` means a different count.
        - Every `NEW` function has 0 base hits, so none is v1.0.0 code that the lab removed (the L48 case).
        - A function can be `NEW` only because it moved to another file: `searchCompiledWithMatch` and
          `graphRowSearch`.
      - Limits: a changed request shape inside a function with the same count is not seen, nor is a call spelled
        outside the regex.
      - L30 excludes `internal/service/nlp` and `internal/engine`.
        - `guardFork` sits only in nlp `Search`. The other raw sites in nlp are `datasetnav.go`
          `findClusterContainingDoc` and `navSearch`, and `retrieval.go` `FetchChunkVectors`, `Retrieval`,
          `searchDenseOnly` and `RetrievalByChildren`. They have the same functions and hit counts at the tag and at
          HEAD (lead run), and the router decides them like any other raw site.
        - The engine package's new top-level helpers were read separately:
          - `walk.go` `WalkRows` and `group.go` `VisitChunkGroups` call `Search`;
          - `probe.go`, `stub.go` and the `backends_*` files do not;
          - the new `metafilter` and `internal` subpackages have no `Search` call.
    - **Premise: the router stays in front of every engine read.**
      - The tag's `DocEngine` interface is unchanged against HEAD (`engine.go`).
      - The tag builds the engine in `newDocEngine` (`backends_default.go:47`), from `f456ecc83`. Its
        `d3_sweep.tsv` line is `re-seat`: the lab's qdrant case moves there with the switch. The desktop variant
        (`backends_desktop.go`) builds Infinity only. This premise also underlies route-around results 1 and 2.
      - No backend constructor is called outside `internal/engine/backends_*`. Services take `engine.Get()` or an
        engine injected from it.
      - The tag has five optional paths found by type assertion. The lead printed their method sets and compared
        them with the router's methods.
        - Tag-new:
          - `ChunkGrouper` (`group.go:33`, `GroupChunks`);
          - `types.RowWalker` (`walk.go:58`, `Walk`);
          - a `ScopeChatSQL` scoper (`chat_pipeline.go:4344`); HEAD has no `ScopeChatSQL`.
        - HEAD-present:
          - `regexpSearchable` (`SearchByRegexp`; HEAD `grep_service.go:53`);
          - `chunkPagerankAdjuster` (`AdjustChunkPagerank`; HEAD `chat_session.go:89`).

        HEAD's `forkQdrantRouter` has none of these five methods. Each caller falls back to router-decided calls:
        - `Search` for the grouper, the walker and the regexp search;
        - `RunSQL` for the chat SQL scoper;
        - for the pagerank adjuster, the HEAD-present `GetChunk` plus single-key `UpdateChunks` (tag
          `chat_session.go:962` ff.).
      - **D5 (trap):** a router that later implements `ChunkGrouper` or `RowWalker` must route them as `Search`
        does. Otherwise the fallbacks below stop being refusals.
    - **L30: no new `yes`.** After the merge, `forkQdrantRouter.Search` (HEAD `fork_qdrant_router.go:257`) decides
      every raw search:
      - a fork-only scope goes to the bounded engine;
      - a mixed scope is refused (`surfaceOfScope`);
      - a dataset index without `kb_ids` is refused.

      The bounded engine (HEAD `docengine.go:355-367`) serves only one index, one dataset, a filter of exactly
      `{doc_id}`, and no match, rank or order expressions. Each new site's shape against that:
      - Refused, because the filter has more keys or no `doc_id`:
        - `storedVectorDimension` (`dataset/embedding.go:345`): `kb_id`, `available_int`;
        - `replaceLockedDirtyWikiProducts` (`knowledge_compiler_wiring.go:469`): `doc_id`, `type_kwd`,
          `available_int`;
        - `removeMergedWikiLinksToPages` (`writer.go:214`): four keys;
        - `loadDocProductsBatch` (`reader.go:339`, through `pageThrough`): `doc_id`, `exists`;
        - `walkCompiled` (`datasetartifact/service.go:144`) adds `kb_id`;
        - `datasetArtifactRows` (`writer.go:1557`). Its callers pass `markerFilter`, `structureFilter`,
          `navFilter`, `wikiGraphDeleteFilter` and the two `datasetArtifactClearIDs` predicates (`kb_id` plus
          `type_kwd` or `scope_kwd`).
      - Refused, because `VisitChunkGroups`' fallback always adds `kb_id` (`group.go:44`):
        - `loadDocProductTypes`;
        - `ListWikiTopics`, `visitReadableSourceGroups`, `GetWikiAlteration` and `SkillSourceDocGroups`;
        - `visitGraphTemplateGroups`.
      - Refused, because they carry match and order expressions and add `kb_id`: `searchCompiledWithMatch` and
        `graphRowSearch`. Both are moved, not new; HEAD has them in `dataset_artifact_service.go:92` and
        `dataset_structure_graph.go:75`.
      - Among the 15 `NEW` functions and the callers they reach, the only site with the served shape is
        `LoadDocProducts` (`reader.go:194`, filter `{doc_id}`). It is a read, and it is at HEAD (`reader.go:159`).
        - At the tag, its only caller is the overflow fallback of the new `LoadDocProductsByDocs` (`reader.go:311`).
          That fallback runs only after `loadDocProductsBatch` has returned without error, and that batch read is
          refused for fork datasets.
        - `LoadDocProductsByDocs`' callers are `RebuildWikiContributionBaselines` (`restore_state.go:116`) and the
          compile consumer's `prepareWikiContributionDiff` (`wiki_contribution.go:366`).
        - HEAD's callers (`consumer.go:495`, `wiki_contribution.go:310`) are on the compile path, which fork
          documents do not reach (HEAD `ingestion_service.go:1386`).
      - The 79 `same` functions' shapes were not read one by one. This does not decide a row: the router and the
        bounded engine decide by request shape, whoever calls. An unseen site is either refused or is the `{doc_id}`
        listing that HEAD already serves. The enumeration feeds D5, not the verdict.
      - `pageThrough`'s other callers (`LoadMergedWikiPages`, the slug read at `reader.go:471`) have
        multi-key filters.
      - `locate_search.go:158` is not an engine caller. It calls `runtime.GetRetrievalService().Search`, which the
        tag's `bootstrap/retrieval.go:87` wires to the NLP adapter. HEAD wires the same adapter
        (`api/server.go:201`). The adapter refuses a mixed set (HEAD `retrieval_nlp.go:253`) and calls nlp
        `Search` (`guardFork`). `simpleRetrievalService` is installed only by tests and demos.
      - **D5:** the new compile, wiki, artifact and embedding-switch reads are refused for fork datasets. These are
        capability limits, not bypasses.
    - **L87: no new saver.** The three guard hosts are the only `RefuseMixed` callers at HEAD:
      - `validateCreateDatasetIDs` (`chat.go:448`);
      - `validateRESTDatasetIDs` (`:1219`);
      - `UpdateSearch` (`search.go:584`).
      - **Callers.** The validators' callers are the same at the tag: chat `Create` `:256` and `updateChatREST`
        `:972`. The handler's `UpdateSearch` call is also unchanged.
      - **Chat savers (lead read).** At the tag, `Create` and `updateChatREST` take `dataset_ids`, or `kb_ids` as
        an alias, only through the validator, and store `req["kb_ids"]` from it (`:251-261`, `:967-977`).
        `buildCreateChatEntity` reads only that key (`:602`). `buildDefaultCompletionDialog` stores an empty set.
      - **Search savers (lead read).** `CreateSearch` stores an empty `search_config`. The tag's `UpdateSearch`
        (`search.go:572`) has HEAD's flow: copy the stored config, merge `req.SearchConfig`, `UpdateByID`. HEAD's
        guard goes before the merge again (merge cost, re-seat). The question path reads only
        `search_config["kb_ids"]`, at both refs (tag `search.go:363`), so no alias key bypasses the guard.
      - **Other hits (`d3_routearound3_l87.tsv`).** None stores a dataset set:
        - `NEW`: CLI requests, `bot_completion` conversation rows, `listByScope`/`ListRecentApps` reads,
          `migrateColumnWidths` (model-reference column widths), `GetAllConfigs`, `groupDatasetsByTenant`, and
          `mcpRetrievalWithDocs`. The last is a retrieval request through `SearchDatasets`, whose mixed refusal
          is HEAD `dataset/search.go:151`.
        - `CHANGED`: `convertFiles` (local variables), `UpdateSearch` (HEAD has the guard's two extra hits), and
          `deleteDatabaseRows` (deletes).
      - **Canvas DSL, Dify, memory.** No save-time host exists at HEAD, so there is nothing to route around.
        - Canvas retrieval and Dify are covered at retrieval time: the agent adapter (`retrieval_nlp.go:253`), nlp
          `guardFork`, and the router's `surfaceOfScope`.
        - Memory stores no dataset set. In the tag's `entity/`, the only `kb_ids` or `dataset_ids` column is
          `dialog.kb_ids`; `search.search_config` is JSON. HEAD's `evaluation.kb_ids` (`entity/evaluation.go:27`)
          is not at the tag and has no save-time host at HEAD.

    After result 3, 35 `yes` rows (unchanged): P-DEPLOY 16, P-PARSERS 7, P-RFCHAT 16, P-SYNC 4, P-XLANG 2. All four
    checks exit 0:
    - `merge.py`: 738/738, 145 overrides, 0 errors;
    - `rescore_diff.py`: 13 flips, all caused;
    - `d3_sweep_check.py`;
    - `d3_adjacency_check.py`: 22 rows, 0 failing blocks.

    `merged.tsv` is byte-identical. All five packages are still **WAIT/ADOPT**.
  - **Explorer `yes` verification (07w item 2, part 1).** All 24 explorer `yes` rows were checked against R1-R3,
    the lab-written-site test and R-del. Each has a `d3_manual.jsonl` line with its evidence. The 11 lead `yes`
    rows already carry manual evidence and were not adjudicated again.
    - **Kept `yes` (7).**
      - R-del: `c451c648a` U2 and `8d301ed26` U2 (registered connectors);
      - R-del: `753c8f94e` U3, U4 and U5. Each row owns part of the removed file-commit capability (the route, the
        deregistration, the service/DAO/handler). The lab carries 10 commits on the deleted files.
      - R3: `92e93c40d` U4 (`parseArgsFrom` and `main` hold the lab's flags) and `18b1637b0` U4 (`InitDB` holds
        `withMigrateLock` and the fork tables).
    - **`yes` → `no` (17).** Each one's commit hunks or its merge against lab HEAD were read. The readings used:
      - **Relocation whose callers the commit updates** (not R1): `682b80f7d` U2 and U4, `6cf8adcca` U4,
        `ef2e601d7` U4. Merging the lab file onto the renamed file gives 3 conflicts, each a lab hunk next to a
        qualifier change (re-seat).
      - **Pre-image not at lab HEAD** (post-v1.0.0 startup code): `c8c79fe6b` (`standaloneRun`, from `e55599b3a`),
        `fa59060d2` (`GetIngestorHostConfig`, from `dd7018cd8`), `b11a9742d`, `d3ab150b0` U2. The lab never
        modified `server/ingestor/server.go`, and its `server/syncer/server.go` diff is a comment.
      - **Superseded at the tag** (new reading): a commit whose lab blocks all sit in files that a later commit in
        range deletes (absent at `43ee1ef65`) brings no structure the lab must re-implement into. The capability
        question is scored on the deleting commit. Rows: `b305b6561` U4 and U5, `bd1ea9daf` U5, superseded by
        `753c8f94e`.
      - **R-del condition 1 fails** (corrected in part 2): `8e3e549a3` U4. v1.0.0 has no community evaluation
        capability, only the entity, its table registration and the user-delete cleanup, and the commit updates
        all of them. The fork's WP9 evaluation has its own store (`forkeval/store`). Its one lab block is
        adjacency.
      - **Twin or site is v1.0.0 code, no lab block with lab behaviour**: `15b2c7888` U5 (the lab-written line is
        a convergent engine accessor) and `03c422f7a` U5. For `03c422f7a`, the canonical sidecar modes stub
        `has_canceled` to `False` (`canonical_bootstrap.py:619,728`), so the vendored `canvas.py:324` flag write is
        on no canonical cancel path.
      - **Own-unit-files test**: `9e73e0ce7` U1 (its unit files are new upstream code; the cited `handler/chunk.go`
        rewrite is on the package-free row) and `551ef9272` U1 (overlap empty over 106 unit files; it updates its
        own callers; lab Go reads no sidecar `output_format`).
      - **Same finding on the other unit row**: `deb00e3c6` U4 (R2 on U3).
    - **Causes.** Six of the 17 flip against 12-01: `8e3e549a3` U4, `b305b6561` U4 and U5, `bd1ea9daf` U5 and
      `ef2e601d7` U4 (`rule`), and `deb00e3c6` U4 (`unit`). The other 11 are keys new since `f4ffbe063`.
    - **D5:** CE user delete stops removing evaluation rows, and the tag keeps those tables
      (`TestAutoMigrateLeavesEnterpriseEvaluationHistoryUntouched`).
    - **After part 1: 18 `yes`**: P-DEPLOY 5, P-PARSERS 4, P-RFCHAT 12, P-SYNC 2, P-XLANG 2. All five packages
      are still **WAIT/ADOPT**; no package lost its last `yes`. Checks, all exit 0:
      - `merge.py`: 738/738, 168 overrides;
      - `rescore_diff.py`: 19 flips, all caused;
      - `d3_sweep_check.py`: 64 sweep, 39 manual, 2 caused;
      - `d3_adjacency_check.py`: 22 rows, 0 failing.
  - **R1 for a v1.0.0 capability that leaves the community build (the R-del test).** Applies when a commit deletes a
    v1.0.0 capability or moves it to ee. The row is `yes` when both hold:
    - no community equivalent remains at the tag;
    - the lab tree reaches the capability on a go-live package path: it registers it, routes to it, or a lab default
      enables it.

    The 12-01 rows `8d301ed26` and `c451c648a` are this case: their connectors are registered in
    `syncer/connector/builtin.go:31,53` (P-SYNC). Not `yes` under this test:
    - a relocation or rename whose callers the commit updates (`8f44fe50c`, `SetInferenceLimit`);
    - a removal that leaves the behaviour the lab configures (`eeeda3604`: every lab template sets the removed option
      to `false`).

    R-del (D2b) applies this test to `rdel_candidates.tsv`. A `d3_manual.jsonl` line marked "R-del pending" keeps
    its value only until R-del rules on its key.
    - **Operational form (07w item 2, part 2).** Both conditions are read at face value, per key:
      1. Nothing in the tag's community build does the job. The CE replacement is a no-op or error stub; a
         relocation or replacement does not count.
      2. A HEAD site that registers, routes or calls the capability lies in a package read set, computed with
         `packages_of()`.
      3. Exclusion (`eeeda3604`): a lab config or lab gate switches the capability off.

      Two things are not part of the test:
      - who wrote the site: the `c451c648a` registration line is v1.0.0 code;
      - production usage: the scope rule keeps unused upstream features; the census orders the work, it does
        not cut it.

      The row that is `yes` is each unit row whose own unit files carry part of the removed capability. A row that
      only deletes or moves stub files is `no`.
  - **R-del result (D2b, 07w item 2, parts 2 and 4).**
    - **Coverage.** `rdel_candidates.tsv` has 67 lines and 65 keys (`8d301ed26` and `c451c648a` are also listed
      as 12-01 rows). `rdel_classes.tsv` gives one class per key, and `d3_rdel_check.py` exits 1 on a missing, extra
      or duplicate key, or on a class that disagrees with `merged.tsv`.
    - **Not closed after part 4; closed in part 5 (below).** 21 keys were `new-hook-unverified`. The stub script
      detects only a same-name move, and it missed `18a0b0b4f`'s inline move. No "R-del pending" line remains.
    - **New `yes` (5 rows, cause `rule`):**
      - `7c032b97e` U4: the v1.0.0 heartbeat sender `StartHeartbeat` goes to ee; the CE stub returns nil.
        - HEAD calls it in every server mode (`api/server.go:542`, `ingestor/server.go:178`,
          `syncer/server.go:66`), and `heartbeat_interval: 3s` leaves it on.
        - The earlier manual line said the heartbeat was post-v1.0.0 code; that was wrong (`db1cd5929`
          `bootstrap/runtime.go:80`).
      - `fc356f03d` U1 and U5: the v1.0.0 pipeline preview (dataflow canvas dry-run) goes to ee; the CE handler
        answers `respondFeatureDisabled`.
        - U1 owns the component and pipeline pieces (the in-memory `binary` path in `file.go`, `DebugChunkCapKey`,
          `parser_page_cap.go`).
        - U5 owns the debug task code and the executor's `IsDebug` branches.
        - HEAD routes it from the agent chat-completions route through `handler/agent.go:1225`.
      - `18a0b0b4f` U4 and U5: the v1.0.0 Timeline compile kind goes to ee.
        - CE has no Timeline kind, and the loader filters out the seeded `timeline.yaml`.
        - HEAD registers the kind in P-RFCHAT files (`compilation_status.go:144,161`,
          `dataset_structure_graph.go:702`) and in P-PARSERS (`common/types.go:38`).
        - The lab feature gate (`1dbf67bc7`) refuses per fork dataset only.
    - **Confirmed `yes`:** `c451c648a` U2, `8d301ed26` U2, `753c8f94e` U3, U4 and U5 (part 1).
    - **`no`, by class:**
      - **New hooks.** The added `!ee` stubs define only functions with no earlier non-stub definition (script
        check against each commit's parent).
        - **Corrected in part 5:** a permissive stub is not harmless by itself. `0976cf30e`'s
          `checkDocumentGraphWrite` returns nil, and that nil replaces a v1.0.0 check, so the row is `yes`.
        - The part 5 results replace the earlier "read so far" list.
        - Rows: `cb130032b`, `fc60ae8e7`, `530fbd88c`, `2a1273a3e`, `5d67f79a2`, `505623d4e`, `dc9b63ea7`,
          `2205244c4`, `ef2e601d7` U3, `0976cf30e` U4 (class `unit` after part 5), `2c15dfcda`, `d913e2dab`, `c556a5909`, `80f3d4759`,
          `4ba8d801e`, `72ea8b06d`, `b11a9742d` U5, `4572889e8` U4, `7ae00b872`;
        - and the test-only stubs of `17f8525e5`, `33a3f1977`, `60d466f44`, `18b1637b0` and `9e73e0ce7` U4.
      - **Relocation or replacement (condition 1 fails).**
        - `6cf8adcca` U1 (`runDeepDoc` → `deepdoc.StartServer`), `8f44fe50c` U1, `682b80f7d` U4, `13c5024ed` U4
          and `df95cdb6b` U1;
        - `a832a8a5b`: a Go SPM vocabulary replaces the cgo one, and `NewSPMVocab` has no caller at HEAD;
        - `fc356f03d` U3 and U4: each deleted stub function moved into `service/stub.go` or `handler/stub.go`
          (traced per function).
        - `fd2e83f30` U5: the no-op knowledge-compile progress-reporter stub is removed (`newKCLLMProgressReporter`,
          `begin`), so no CE behaviour goes with it.
      - **No v1.0.0 CE capability:** `8e3e549a3` U4. `db1cd5929` has no evaluation handler, service or route,
        only the entity, its table registration and the cleanup.
      - **Test-only deletions:** `551ef9272` U1, `c08535b58` U1, `d0fc614ba` U3, `50c63934d` U3 (its engines are
        post-v1.0.0 as well), `0cef432bd` U4, `64bc9f3f4` U4, `a1f71b8fd` U4.
      - **No lab reference:** `98cda4cdd` (`docker/launch_backend_service.sh`: no reference at HEAD) and
        `c08535b58` U5 (`migrationguard` is not in the HEAD tree).
      - **Package-free (no verdict):** `9e73e0ce7` U5, `d3f50ff9a`, `6b3b64324`, `fc60ae8e7` U4, `530fbd88c` U4,
        `d07fa9721`, `dd7018cd8`.
      - **12-01 override rows:** `5e5589ddb` U1 (`no`, cause `unit`), `4572889e8` U1 (`no`; its U5 row is `yes`),
        `085dc5e88` U1 (`no`, 07w).
      - Already `yes` by R3 (the R-del item is moot): `92e93c40d` U4, `18b1637b0` U4, `4572889e8` U5.
    - **D5:** name every capability that leaves CE, whatever its row value: file commits (wiki page history),
      Feishu Wiki, DingTalk AI Table, the heartbeat sender, pipeline preview and the Timeline kind. Also name the
      evaluation-row cleanup that CE user delete drops.
      - Limit: the R-del candidate set holds only commits that add or delete files (D2b unit). Corrected in
        07zzz: the kind trigger is now derived in `d3_rdel_check.py` (see "07w item 3" below). A capability that
        leaves CE through an in-place edit is not in it.
    - **After part 2: 23 `yes`**: P-DEPLOY 6, P-PARSERS 6, P-RFCHAT 14, P-SYNC 2, P-XLANG 2. All five packages
      are still **WAIT/ADOPT**. Checks, all exit 0:
      - `merge.py`: 738/738, 168 overrides;
      - `rescore_diff.py`: 24 flips, all caused;
      - `d3_sweep_check.py`;
      - `d3_adjacency_check.py`: 22 rows, 0 failing.
  - **Overlap-changed rows and the rename gap (07w item 2, part 3).**
    - **The 20 rows whose overlap changed in `936f03fd6`.** Each either has 0 lab blocks or has a `d3_manual.jsonl`,
      `d3_sweep.tsv` or `d3_causes.tsv` record, so their `no` (or `yes`) was judged with the overlap in view.
      - 0 lab blocks: `a851b326b`, `0b1bfafad`, `80f3d4759`, `0976cf30e`, `b1b7205d2`, `58d8fb6d5`, `4cf73f254`,
        `085dc5e88`, `b305b6561` U5.
      - The rest carry one of those records.
    - **Rename gap in the control.** `d3_labconflict.py` merges per path, so a lab-modified file that a commit
      renames is shown as "deleted by the commit", and no block is measured. 11 such lines:
      - **Four renames.** Each was merged by hand: HEAD's file onto the renamed file with `git merge-file --diff3`.
        - `682b80f7d` U2 (`server/syncer/server.go` R095): 3 conflicts. One is an import line. One is the lab's
          L32 comment beside the dropped `syncer.` qualifier (re-seat). One is the startup banner, where the ours
          side is v1.0.0 code with drift.
        - `682b80f7d` U4 (`server/admin/server.go` R094): 1 conflict, the lab's `Bootstrap` hunk beside the
          dropped `adminapi.` qualifier (re-seat).
        - `ef2e601d7` U4 (`admin/user_delete.go` R096): 3 conflicts, each a lab hunk next to a qualifier change
          (part 1).
        - `72ea8b06d` U5 (`dataset_artifact_service.go` R088): 4 conflicts and no lab-written block. Its one text
          match is generic lines; the ours side is v1.0.0 code with drift.
        - No new `yes`.
      - **Seven pure deletes.**
        - Six are `753c8f94e`'s file-commit files (`yes`, R-del).
        - One is `98cda4cdd` `docker/launch_backend_service.sh`. The lab added a migrate step to it
          (`42e8e8195`), but nothing in the lab tree invokes the script, so R-del condition 2 fails: `no`.
        - **D5:** the lab's launcher migrate step goes with the file.
    - **Open limit (closed in part 5).** Only the rename commits themselves were merged. Later commits that touch the new path are
      unmeasured. For example, `deb00e3c6` U3 shows 0 blocks and an empty overlap on `service/user_delete.go`,
      although it is an R2 `yes`. The check: for each renamed lab-modified path, run
      `git log <rename>..43ee1ef65 -- <new path>`, then merge HEAD's old-path file against each commit's parent
      and result.
    - **07w item 2 stayed open after part 4** on that limit and on the 21 `new-hook-unverified` keys. There were
      23 `yes`, and all five packages were still **WAIT/ADOPT**. `merge.py` reported 169 overrides; the other
      checks exited 0 as above.
  - **Part 5: the two limits closed (07w item 2 closed).**
    - **(a) The 21 `new-hook-unverified` keys.**
      - `d3_rdel_dellines.py` runs on their 19 commits. 18 of them delete lines that blame places at v1.0.0 from
        non-stub, non-test Go files. `7ae00b872` deletes none.
      - Four read-only explorers (tables in `d3_rdel_hunks.md`) read, for all 19 commits:
        - every added or changed stub body, classed permissive or restrictive;
        - every deletion hunk with v1.0.0 lines, given one disposition (edit, relocation, hook-replaced or removed).
      - The lead checked the hits. The OUT-unit rows were skipped as package-free: `packages_of()` is empty for
        every one of them, in all three commits that have them (`72ea8b06d`, `2c15dfcda`, `4572889e8`):
        `knowledge_compile/*`, `agent/*`, `agentic_rag/*`, `compilation/extractor/ner.go`,
        `engine/infinity/chunk.go` and `tools/machorename`.
      - The advisor's sweep looked at every deleted line, across the 19 commits, that matches
        `CheckResource|datasetOwner|permission\.|CheckDocument|checkDataset|Allows(`. There are 42 (search
        uncapped). `d3_rdel_permlines.tsv` gives each line its CE counterpart at `43ee1ef65`, with file:line:
        - **36 paired:** 24 paired with a CE check, 11 continuation lines of those pairs, and 1 kept
          (`GrantResourceOwner`).
          - `CheckDocumentWrite`/`CheckDocumentManage` and `PrepareDocumentWriteCheck` run real checks
            (`service/stub.go:87`, `service/document_permission.go:34`).
          - The four handler-level dataset checks of `d913e2dab` `document.go` move into the services that their
            handlers call: `document_ingest.go:60`, `document_parse.go:477,539,650`, `document_metadata.go:798`.
            Each check runs before any write whenever the document list is non-empty.
          - The chat-session hooks run `CheckResource` (`service/stub.go:430,441`). Delete-all checks each listed
            session (`chat_session.go:331`).
          - Memory checks go through `CheckFeature` plus `CheckResourcePermission` (`memory.go:650,696`).
        - **2 operation arguments** (`Update` → `Share`).
        - **2 lines that are not checks** (`UserIDFromContext`).
        - **1 in-place policy change with no CE counterpart:** `d913e2dab` `model_service.go` (credential masks
          shown to every reader). Nothing moves to ee and no stub is involved, so it is outside R-del (D5).
      - The last line yields the one new `yes`:
        - **`0976cf30e` U5_INGEST `yes`** (non-candidate row; `d3_manual.jsonl`; back to its 12-01 value, so it
          leaves `rescore_diff.tsv` and its `d3_causes.tsv` line is dropped).
          - **What changes.** `DeleteDocumentGraph` loses its v1.0.0 dataset Read check (`datasetOwner` →
            `CheckResource`, `db1cd5929` `handler/dataset_artifact.go:72,587`). In its place is the hook
            `checkDocumentGraphWrite`, whose CE stub returns nil (`43ee1ef65`
            `handler/dataset_artifact_permission_stub.go:20`).
          - **At the tag.** The handler (`dataset_artifact.go:796`) checks authentication only. Neither
            `GetKnowledgebaseByID` (`service/dataset/lookup.go:14`) nor the service `DeleteDocumentGraph`
            (`datasetartifact/service.go:1668`) checks the resource. `ToggleDataset` is a feature switch, not a
            permission check.
          - **Condition 2.** HEAD routes it: `router.go:449` (P-RFCHAT) to `handler/dataset_artifact.go:502` (U5,
            P-RFCHAT). No lab gate covers the route.
          - The former `not R3` cause (the lab's `GetWikiGraph` refusal re-seats) still holds for R3.
        - `0976cf30e` U4_DEPLOY becomes class `unit`: its own file is the stub.
      - **The other 20 keys are `new-hook`, each with its evidence in `rdel_classes.tsv`.**
        - **Restrictive stubs** guard only code that does not exist at `db1cd5929`:
          - `PickModelFromGroup` sits behind `ParseGroupModelRef`;
          - `parseDeviceHook` serves a device option;
          - the `4572889e8` edit-version stubs serve `expected_version`;
          - `loginChannels` serves an endpoint new in `2c15dfcda` that is absent at the tag.
        - **Hook-replaced hunks** call hooks whose CE body is the identity: the `compliance` filters
          (`compliance/stub.go:23-39`), `filterLicensedPipelines` and `editionTemplateFS`. CE behaviour is
          unchanged.
        - Every other hunk is an edit or a relocation.
      - **Limits.**
        - Rows with `v100_present` = 0 were skimmed, not read.
        - The `530fbd88c` `chat_pipeline.go` refactor (169 lines) was compared by eye.
    - **(b) Commits after each rename of a lab-modified path** (`d3_rename_followups.tsv`).
      - **Which commits.** `git log <rename>..43ee1ef65 -- <new path>` finds four:
        - on `service/user_delete.go`: `22ea6f46d`, `deb00e3c6` and `753c8f94e`;
        - on `datasetartifact/service.go`: `a18c60ba1`.
        - `admin/server.go`, `syncer/server.go` and `ingestion/ingestor/server.go` have none.
        - The lab does not modify `dataset_structure_graph.go` or `server/ingestor/server.go`.
      - **Hand merges:** HEAD's old-path file against each commit's parent and result.
        - The three `user_delete.go` merges conflict on lab blocks that are already recorded: `22ea6f46d` U3 (`no`,
          manual), `deb00e3c6` U3 (`yes`, R2) and `753c8f94e` (`yes`, R-del).
        - `a18c60ba1` has 2 conflicts, and in both the ours side is empty. `ListWikiTopicsWithSourceAccess` and
          `SkillSourceDocGroups` are absent at `db1cd5929`. The three lab blocks merge cleanly, so U5 stays `no`.
      - No verdict changes. Following renames in `d3_labconflict.py` is not needed, because this list is complete.
    - **After part 5: 24 `yes`**: P-DEPLOY 6, P-PARSERS 6, P-RFCHAT 15, P-SYNC 2, P-XLANG 2. All five packages are
      still **WAIT/ADOPT**. Checks, all exit 0:
      - the `out_*.jsonl` assert;
      - `d3_overrides.py`: 170 overrides;
      - `merge.py`: 738/738, 170 overrides;
      - `rescore_diff.py`: 23 flips, all caused;
      - `d3_sweep_check.py`;
      - `d3_adjacency_check.py`: 22 rows, 0 failing;
      - `d3_rdel_check.py`: 65/65; `new-hook` 20, `rdel-yes` 8, `unit` 1 (the U5 `yes` row is not a candidate
        key, so it is not among the 8);
      - `d3_sites.py` from the repository root: `d3_sites.tsv` unchanged.
    - **D5 additions.**
      - **Must-keep for step 2.** The lab must keep a CE permission check on document-graph delete. Merging
        `0976cf30e` as written leaves the route authenticated only. Reporting it upstream is the operator's call.
      - **Access changes at the tag, named but not R-del:**
        - `2205244c4`:
          - session creation checks chat `Use` instead of `Create`;
          - GetSession checks session `Update`;
          - delete-all drops the permission `Scope` query for an owner filter plus a per-session check;
          - an explorer reports that CE tenant members lose session reads. That is not verified.
        - `d913e2dab`:
          - `findProviderByIDOrNameInCurrentTenant` accepts any same-tenant provider when `includeTenantOwner`
            is set;
          - `ShowProviderInstance` returns credential metadata (masks) to every reader;
          - handler dataset `Run`/`Update` checks move into the service functions (verified, see above), and the
            check runs only when the document list is non-empty;
          - an explorer reports that the AND semantics of `CheckDocumentWrite` refuse cases v1.0.0 allowed. That
            is not verified.
  - **07w item 3: the other 185 changes caused; R-del gap keys (07zzz).**
    - **R-del gap keys.** D2b's trigger includes kind `delete`/`move-to-ee`, but `rdel_candidates.tsv` (`5a0bed23a`)
      holds only commits that add or delete files and the 12-01 override rows. `d3_rdel_check.py` now derives the
      key set: the listed keys, every key whose kind is `delete` or `move-to-ee` in either `merged.tsv`, and every
      row of a sha with an `rdel-yes` class. That adds 13 keys (78 in all), each classed in `rdel_classes.tsv`. Two
      classes are new: `cond3-excluded` (`eeeda3604` U1) and `carrier-no-package` (below).
      - **New `yes`: `64bc9f3f4` U1 and U5 (cause `rule` on U1; U5 returns to its 12-01 `yes`, on a new basis).**
        - The commit deletes outright the v1.0.0 WPS routing (`5b20c9cb6`, an ancestor of `db1cd5929`):
          `.wps/.wpt/.et/.ett/.dps/.dpt` to the doc, xls and ppt office parsers, and `.dps/.dpt` to the
          presentation pipeline.
        - Condition 1: nothing at `43ee1ef65` takes these files (`git grep -i` for wps and dps over Go, the
          templates and web). `utility.RegisterExtensionFileType` (`49d1b629f`) could register them, but it has no
          non-test caller at the tag.
        - Condition 2: HEAD routes them in `component/parser_dispatch.go:257` (U1, P-PARSERS),
          `document_parser_selection.go:45-46` and `document_dataset_update.go:640` (U5), and in
          `ingestion_pipeline_presentation.json:75-76`.
        - Condition 3: no lab config switches them off; the HEAD template still lists dps and dpt. The fork profile
          routes `.dps`/`.dpt` to book (`forksettings/apply_dataset_test.go:36-44`), but that is a per-fork-dataset
          gate, like `18a0b0b4f`'s, and does not exclude.
        - Verified: the lab accepts and routes these files. Unverified: that the office parsers read WPS content
          (`5b20c9cb6` added only the mapping and its tests).
      - **`64bc9f3f4` U4 stays `no`, class `carrier-no-package`.** Its carrier `utility/file.go:116,122,126,181` has
        an empty `packages_of()`. The row's P-DEPLOY comes from the dao migration, which is not WPS. **Rule:** a row
        is `yes` only through a carrier file in one of its packages. This rule was checked only on `7c032b97e` U4
        and `18a0b0b4f` U4, whose carriers are all in P-DEPLOY or P-RFCHAT; the other `rdel-yes` rows are not
        rechecked against it. The merge drops WPS without a conflict in `utility/file.go`,
        `parser_dispatch.go` and `document_parser_selection.go`: none of them is lab-modified, and the U1 row's
        overlap is empty. Only `document_dataset_update.go` is an overlap file (D5).
      - **`test-only` was wrong for four keys**, because those commits also delete v1.0.0 lines in place. The
        deletion scan covered only the part-5 commits; it now covers every R-del sha (`d3_rdel_dellines.tsv`). An
        explorer read the four in-place deletions, and the lead checked each claim at the tag:
        - `551ef9272` U1 → `cond2-fails`. The chunker `output_format` selection is dropped, so markdown, text and
          html payloads are refused. Nothing at HEAD produces them: the v1.0.0 parser always emits json
          (`parser.go:418,433`), and non-json values occur only in testdata.
        - `50c63934d` U3 → `no-ce-capability`. The mode 6 and mode 7 engines are absent at `db1cd5929`; the blame
          hits are copies.
        - `60d466f44` U4 → `relocation`. The v1.0.0 canvas-scoped memory list (canvas Use/Run scope,
          `memory.go:1703-1708`, web `canvas_id`) is replaced by `access_user_id` scoping (`43ee1ef65`
          `memory.go:1723-1728`, `stub.go:189-208`, web `use-memory-request.ts:51`). This is an access change for
          D5.
        - `a1f71b8fd` U4 → `relocation`. pprof and the Serve loops move into `bootstrap` (hunks read).
      - The other gap keys are `no`: dead or commented-out code (`bf8d0dc8d` U3, U4), post-v1.0.0 lines
        (`0cef432bd` U1, `fba32f8b1`, `007e4e450` U4), pass-through hooks (`cb130032b` U3), unreferenced maps
        (`d4ff41a57`). `007e4e450`'s six one-line deletions in U5 files were read: signature and comment lines; the
        v1.0.0 handler read no body either.
      - **Open, binding on D5 (07zzz close review):**
        - **Unclassed in-place rows.** In the scanned shas, 37 (sha, unit) rows outside OUT carry deleted v1.0.0
          lines in their own unit and have no class; `64bc9f3f4` hid this way, keyed on U4 but carried by U1 and
          U5. `d3_rdel_check.py` now requires a class for each of them, so it **exits 1 with 37 open keys** until
          they are read. `60d466f44` comes first: it touches 173 files for cross-user access, only `memory.go`
          was read, and its deleted permission lines are not in `d3_rdel_permlines.tsv`. **Closed in 07zzzz
          (below).**
        - **Commits outside the key set.** A capability that leaves CE through an in-place edit in a commit that
          adds or deletes no file, and has neither trigger kind, is still outside it. A per-sha count of
          `v100_present` > 0 does not discriminate, because any fix to v1.0.0 code deletes v1.0.0 lines. Instead
          use a tree-level difference: what is present at `db1cd5929` and at HEAD but absent from the tag's non-test,
          non-stub tree. Compare routes (method and path), top-level function names, and per-file string literals
          in case labels and lists. Attribute each hit with `git log -S`, then apply the three-item test. Positive
          controls: it must surface `dps`, the Timeline kind and `StartHeartbeat`.
      - **The 37 in-place keys, classed (07zzzz).** `d3_rdel_check.py` exits 0: 115 keys, 115 classed. There is
        **no new `yes`**, so the counts stay at 26 `yes`, and `merged.tsv` and `d3_sites.tsv` are unchanged.
        - **Two new classes.**
          - `in-place-edit` (8): the v1.0.0 lines are rewritten in place (signature, error return,
            instrumentation) and the job stays in CE.
          - `r1-yes` (1): `5e5589ddb` U4 is already `yes` by R1, from the model_type bit collision. Like `r3-yes`,
            it pulls in no siblings.
        - **The three keys already `yes`.** Each kept its basis:
          - `0976cf30e` U5 is `rdel-yes`. Its siblings add no key.
          - `530fbd88c` U3 is `r3-yes`.
          - `5e5589ddb` U4 is `r1-yes`.
        - **Method.**
          - The lead read 25 keys hunk by hunk at the tag.
          - Three explorers paired the five large shas (`085dc5e88`, `60d466f44`, `d913e2dab`, `2c15dfcda`,
            `c556a5909`): 290 hunks, written to `d3_rdel_inplace_pairs.tsv`. That file has a
            `permission_or_scope` and a `stub_body` column, and it takes the place of extending
            `d3_rdel_permlines.tsv`.
          - The explorers returned pairings, not verdicts.
          - **Lead-verified at the tag** (after the close review):
            - every "none" row that is a permission row or a stub row;
            - the `085dc5e88` "none" rows `chunk.go` 590 and `chunk/chunk.go` 1269: message text only;
            - the stub bodies `handler/stub.go:114`, `service/stub.go:82`, `transaction/stub.go:33`,
              `stub.go:146-179` and `ingestion_permission_stub.go:11`;
            - the `60d466f44` model rows:
              - `owner` is the tenant owner on both sides (`tenantOwnerMembership`, v1.0.0 side :717, tag :856), and
                the provider lookup uses `owner.UserID`, so a member still reaches the owner's provider through the
                owner path with real checks;
              - the removed `FilterResources` filtered only the caller's own provider rows.
          - **Mechanical check.** 270 counterpart `file:line` citations exist at the tag. One explorer path was
            stale: `server/admin/server.go`, renamed by `682b80f7d`. The lead fixed it in the file.
          - **Explorer-only:** the rest of the 290 pairing rows, which are non-permission edits. Their mappings
            are not each read by the lead; explorer A marks some as inferred by function context.
        - **`0976cf30e` U5, the other deleted lines (D5 must-keep completeness).** Of the handlers, only
          DeleteDocumentGraph loses its `datasetOwner` dataset check: `h.datasetOwner(c` occurs 18 times at the
          parent and 17 at the commit and the tag; the difference is DeleteDocumentGraph alone.
          - The new hooks only add filters, and each allows everything in CE
            (`dataset_artifact_permission_stub.go:7-21`):
            - `readableArtifactSources` returns all true;
            - `checkArtifactWrite`, `checkDatasetArtifactWrite` and `wikiPageSourceReadable` return true.
          - The service lines are struct fields and select lists, for the new `source_doc_ids`.
          - The must-keep stays the single graph-delete check.
        - **Stub reads that could have been a `0976cf30e` case.** None is:
          - `d913e2dab`'s nil `readableIngestionLogDocuments`: the deleted v1.0.0 call was unscoped as well.
          - `d913e2dab`'s nil `documentOperatorPermissions`: it feeds a new field.
          - `fc60ae8e7`'s license hooks: `checkWPSLicense` returns nil, and no CE file path produces
            `ErrFeatureDisabled`.
          - `60d466f44`'s refusing `authorizeNonOwnerModelConfiguration`: v1.0.0 refused non-owner providers
            too.
          - `6b3b64324`'s `checkSearchUpdatePermission`: its CE body runs the same check.
        - **Mutation controls.** Each exits 1:
          - dropping the `60d466f44` U3 line;
          - `5e5589ddb` U4 `r1-yes` → `relocation`;
          - `0976cf30e` U5 `rdel-yes` → `new-hook`.
        - **Full gate.** Steps 1-7 all exit 0.
        - **D5 additions (access changes at the tag, named but not R-del).** Each is a narrowing or a reshape.
          **Ruling by precedent, for the Neon round to confirm.** The 2205244c4 and d913e2dab rows put changes in
          access semantics into D5, not into R-del `yes`, so each row below is `relocation` or `new-hook`. This is
          not a finding that every path has a replacement: the OR→AND change has none for the creator who lacks
          dataset access.
          - **`60d466f44` U5: `CheckDocumentAccess` goes from OR to AND.**
            - v1.0.0 (`db1cd5929` `document_permission.go:13-31`) let a document's owner (`CreatedBy`) in without
              dataset access; the tag (`:11-22`) needs both checks.
            - The permission resources drop `status = valid`, and the search list drops the `owner_id` query
              alias.
          - **`60d466f44` U2: the connector list narrows.** It was tenant-wide; now it lists the caller's own
            connectors, or another user's through `access_user_id`, within the current tenant.
          - **`60d466f44` U3: the resource owner moves from tenant to user** (dataset, chat, memory, search,
            connector).
          - **`2205244c4` U4: UpdateMemory's check changes.** CheckResource Update becomes CheckFeature memory
            write plus Manage or Owner.
          - **`085dc5e88` (U2-U5): error bodies carry the wrapped internal cause.** Examples: "get connector:
            %w" and "Database operation failed: %w". This reverses v1.0.0's no-leak sentinels.
        - **Found for Next 2 (outside the key set):**
          - `6a449a876` (all four rows `no`) removes the canvas-scoped dataset list (the `canvasID` parameter and
            the `CheckDependency` entry branch of `ListDatasets`).
          - The lab web still sends `canvas_id` (`web/src/hooks/use-knowledge-request.ts:1008`,
            `web/src/services/knowledge-service.ts:356`).
          - It is the dataset twin of `60d466f44` U4's memory case. The three-item test is not applied yet.
          - The tree-level difference must surface it: a fourth positive control, after `dps`, the Timeline kind
            and `StartHeartbeat`.
          - **Corrected (07zzzzz):** the remover is `2caf41445` (#23159, "align shared resource ownership"), not
            `6a449a876`. `git log -S'"canvas_id": true'` and `-S'c.Query("canvas_id")'` on `handler/dataset.go`,
            and `-S'ids []string, canvasID string)'`, each return `2caf41445` alone. `6a449a876` keeps the entry
            branch (`CheckDependencies(checkCtx, *entry, …)`). `2caf41445` is outside the key set as well: it has
            three `merged.tsv` rows and no `rdel_classes.tsv` row.
      - **Tree-level difference, outside the key set (07zzzzz, amended after the close review).** `d3_treediff.py`
        writes `d3_treediff.tsv`, and `d3_treediff_check.py` gates it with `d3_treediff_classes.tsv`.
        - **Result: the check exits 0.**
          - 1,058 hits; 61/61 outside-set removers classed.
          - **No new `yes`.** The counts stay at 26 `yes`, and `merged.tsv` and `d3_sites.tsv` are unchanged.
          - **One new class for D5, `guard-weakened`** (`6a449a876`, below).
        - **Method.**
          - Trees: `db1cd5929`, HEAD (`48cf08a9b`, pinned by the script) and `43ee1ef65`, read with
            `git cat-file --batch`.
          - Go files only: non-test (`_test.go`, `testutil/`, `testdata/`) and non-stub (the `//go:build !ee` test
            of `d3_rdel_dellines.py`, applied in all three trees).
          - Four surfaces, each present at v1.0.0 and at HEAD and absent from the tag:
            - `func`: top-level function or method, keyed (receiver type, name) over the whole tree, so a
              same-name move to another package is not a hit;
            - `decl`: top-level const/var/type, keyed (package dir, name);
            - `route`: `.<METHOD>("path"`, keyed (file, method, path);
            - `lit`: a string literal in a case label, or a list element or map key inside `{…}`, keyed (file,
              literal).
          - The `decl` surface was forced by a control: the Timeline kind survives as the lowercase `"timeline"`
            case label at the tag, and only the const `TaskTypeTimeline` disappears.
          - Declaration keywords count only at the start of a line. Before this fix, `type funcStore func(...) bool`
            was read as the method `value.bool`; the fix removes exactly that hit.
          - File keys follow `git diff -M` renames v1.0.0→tag and v1.0.0→HEAD. `in_tag_elsewhere` is a triage
            column, not a filter.
          - **Remover:** the newest `git log -S<token>` sha whose parent carries the item in the v1.0.0 or tag
            path and which carries it in neither. When no pickaxe sha flips it (the token survives in a comment
            or a call), every commit on those paths is walked; 17 hits needed that walk.
        - **Classes (per hit; the rules live in the checker).**
          - **`rdel-keyed` (480):** the remover is an R-del key sha.
            - A hit in a package file whose (unit, sha) has no key row needs a sibling reason in `RDEL_SIBLING`.
              There are two: `18a0b0b4f` (the Timeline kind, keyed `yes` on U4/U5) and `551ef9272`
              (`output_format`, keyed U1 `cond2-fails`).
          - **`carrier-no-package` (299):** the HEAD file has no package.
            - **Caller rule.** A `func` or `decl` hit referenced at HEAD from a package file needs a class for its
              remover. For an unexported name, only a file in the same directory counts; for an exported name,
              any directory. That covers 7 hits and three removers: `6a449a876`, `8327e7816` and `9fb2f318d`.
            - **Package-free literals** have no caller rule. None outside the key set is in `utility/` or
              `common/`. The table-like ones were read:
              - `engine/global.go`: moved to `engine/backends_default.go:54-56`;
              - `service/nlp/query_builder.go`: title boosts (D5);
              - `dao/memory.go`: query text;
              - `handler/skill_search.go`: the response envelope;
              - `service/nlp/retrieval.go`: the `vector` key.
          - **The rest (279 hits, 59 in-package removers, plus the two caller-rule removers):** one class per
            remover in `d3_treediff_classes.tsv`. Per hit: 166 `relocation`, 37 `replacement`, 74
            `in-place-edit`, 2 `no-ce-capability`.
            - Lead-read: 22 removers.
            - Explorer-paired: 39 removers, 100 rows, each removed item paired to its tag counterpart. All 91
              cited `path:line` exist at the tag (mechanical check).
            - The 14 `none` rows are heuristics dropped inside CE parsers and connectors: the Docling match retry,
              the PaddleOCR aspect tolerance, the RDBMS `ORDER BY` strip and others. The job stays in CE.
            - One pairing is explorer-inferred (`87b3a882d`, `docx_ir.go:48`).
          - **Extension check (`ext_check`).** All 106 extension literals of `5f6d04c8d`/`8f6843186` stay mapped
            at the tag:
            - 96 in `utility.GetFileType`;
            - `avi`/`mkv`/`mp4` in `videoExtensions` (`GetFileType` returns `FileTypeVIDEO`, `file.go:115-117`,
              consumed by `media_dispatch.go:61`);
            - `oggvorbis`/`realaudio`/`vqf` in `parser/parser/audio_parser.go:37-38`;
            - `suffix`, which is the retired setup key.
        - **Controls.**
          - Positive controls, each surfacing with its remover:
            - `dps` (`parser_dispatch.go`, `64bc9f3f4`);
            - `TaskTypeTimeline` (`18a0b0b4f`);
            - `StartHeartbeat` (`7c032b97e`);
            - `canvas_id` (`handler/dataset.go`, `2caf41445`).
          - Negative control: `SetInferenceLimit` (`8f44fe50c`, `deepdoc/native` → `deepdoc/parser/type`) does
            not surface.
          - **Mutation controls**, each exiting 1 (the unmutated run exits 0):
            - drop the `2caf41445` class;
            - drop the `StartHeartbeat` hit;
            - inject a `SetInferenceLimit` hit;
            - use a class outside the allowed set;
            - drop the `6a449a876` class (caller rule);
            - drop the `551ef9272` sibling;
            - inject an unmapped extension literal.
        - **`2caf41445` (three-item test): `relocation`.**
          - The canvas-scoped dataset list is v1.0.0 code (blame `8a95d55d63`, `db1cd5929` `crud.go:641-644`).
          - v1.0.0 granted a dataset through the canvas only when three things held (`policy.go:503-546`):
            - canvas Run;
            - the caller's own dataset Use;
            - the canvas owner's dataset Use.
          - The tag lists on the caller's dataset Read intersected with the access user's Read. The access user
            is the canvas owner from the web context (`ModelResourceAccessUserIdContext`; `accessUserID` from
            `60d466f44`).
          - So the intersection stays; Use becomes Read, and the canvas Run check is dropped.
          - It is the twin of `60d466f44` U4 (memory).
        - **`6a449a876` (caller rule): `guard-weakened`.** By precedent: for Neon to confirm, keep-or-accept is
          the operator's call, and it is a question for the step 2 astra pass.
          - What goes:
            - `NewLockingDatabaseChecker` is deleted (v1.0.0, blame `4c9edbfdf7`: `FOR UPDATE` on the resource
              and membership rows);
            - its three `UpdateDataset` callers use `NewDatabaseChecker`.
          - Why it is not `yes`:
            - the checks still run in the transaction;
            - the dataset row stays locked (`update.go:725`);
            - only serialisation against concurrent membership and canvas changes goes;
            - it is not `0976cf30e`'s shape, because no check stops running.
          - The stub hunks were read: `WithRequestCache` and `documentWriteOperations`, both identity.
          - Lab dependence: the lab-written `fork_routes.go:582` (`eb7b95f5f1`) relies on the dataset-row lock,
            which stays.
          - The other called hits are paired: `CheckDependency` → `CheckDependencies`, `GetOwnerFilterByResourceIDs`
            → `GetOwnerFilterByQuery`, `MemoryDAO.GetByFilter` → `ListByQuery`.
        - **Corrected lead rows:**
          - `c7cd6a090`: `relocation`, to the table-driven `migrateColumnWidths` (`migration.go:162,170-171`).
            Not AutoMigrate.
          - `9fb2f318d`: the sidecar note was added.
        - **D5 additions:**
          - **`2caf41445`.** The lab web sends `canvas_id` (`use-knowledge-request.ts:1008`,
            `knowledge-service.ts:356`), and lab HEAD has no `access_user_id` on `ListDatasets` (`crud.go:862`).
            Take upstream's web path and `60d466f44` together.
          - **`6a449a876`:** the permission row locks in `UpdateDataset` are dropped (above).
          - **`b1366ee70`:** the list body key `total_datasets` becomes the `RespondSuccessList` total key.
          - **`a44bf489e`:** model-group routes go from `/groups/:group_name` to `/groups/:group_id`
            (`router.go:534-537` at the tag; HEAD `:614-617`).
          - **`3b0e4d04e`:**
            - API-key management widens from tenant owner (`currentAPIKeyOwner`) to member
              (`requireAPIKeyMember`);
            - file listing and path resolution take an `accessUserID`, with a `validateFileAccessOwner` check and
              `checkFilePathAccessForOwner`.
          - **`9fb2f318d`:** Go stops carrying `paddleocr_algorithm`.
            - The vendored sidecar still reads it (`vision_sidecar/vendor/rag/llm/ocr_model.py:124`, default
              `PaddleOCR-VL`).
            - Sidecar reach is not traced.
          - **`5e69d088d`:** the `nlp` query-builder title boosts drop from `title_tks^10`/`title_sm_tks^5` to `^2`.
            This is a retrieval-scoring change; the ES/OS boosts move unchanged to `esoscommon/chunkfuncs.go:73`.
        - **Limits.**
          - Non-Go files are outside the scan: templates, YAML, JSON pipelines and web. The `dps` JSON-pipeline
            route and the web `canvas_id` were found by hand.
          - Literals outside case labels and `{…}` lists are outside it: call arguments and `==` comparisons.
            `canvas_id` surfaced through the map key `listDatasetsAllowedParams`.
          - `func` keys are global (receiver, name), so a deletion masked by a same-name survivor elsewhere is
            missed.
          - The caller rule matches by word (`git grep -w`). A collision only adds a class row, as with
            `8327e7816`.
    - **Causes of the other changes.** `d3_change_causes.py` writes `d3_change_causes.tsv`. It gives each change a
      cause by a coded predicate over the row, or from `d3_change_manual.tsv`, and exits 1 on a row that matches
      neither, or both. Its rules (each restated in the script):
      - K1 (57): kind changes with no trigger or verdict kind on either side → `noise`. `merge.py` reads kind only
        for test/no-package.
      - K2 (16): kind changes touching `delete`/`move-to-ee` → `noise`, only when the key has an R-del class.
      - L1 (45): `textual` → `none`/`semantic` with an empty overlap on both sides → `noise` (the 12-01 U1
        explorers).
      - L2 (16): `semantic` → `textual` with a non-empty 12-01 overlap → `noise`. Both BRIEFs define textual as an
        overlap file.
      - L3 (42): `none` → `semantic` where the new effect names a file at HEAD → `lab` (5) when a name that
        resolves to one file changed in `2ce26aad7..HEAD`, otherwise `noise` (37). Bare basenames that match
        several files do not attribute.
      - Manual (9): the 8 `semantic` → `none` rows, each 12-01 finding checked at HEAD: 4 `unit`, 3 `noise`
        (`70ce02bfa`, `ac2293055` and `d48d9455c`, where the 12-01 basis does not hold), 1 `rule` (`d5cef8388`:
        the `Left=='5'` pins are unchanged v1.0.0 code). Also `79dc4c749` U4 → `tooling`: its overlap gained
        `admin/user_delete.go` only through the `--no-renames` rerun.
      - Limit: L3 shows only that the effect names a file, not that the semantic claim is right. `semantic` feeds no
        verdict; it is listed in `verdicts.md`.
    - **`rescore_diff.py` now needs a cause on every change**, not only on `replaces` flips. It takes several
      causes files: `d3_causes.tsv` and `d3_change_causes.tsv`. Controls: with `d3_causes.tsv` alone it exits 1;
      with one `d3_change_causes.tsv` line dropped it exits 1; dropping the `64bc9f3f4` U5 class makes
      `d3_rdel_check.py` exit 1.
    - **After item 3: 26 `yes`**: P-DEPLOY 6, P-PARSERS 8, P-RFCHAT 16, P-SYNC 2, P-XLANG 2. All five packages are
      still **WAIT/ADOPT**.
- **Causes** (`d3_causes.tsv` for `replaces` flips, `d3_change_causes.tsv` for the other changes). `rescore_diff.py`
  takes both files and exits 1 when a change has no cause, when a cause names no listed change, or when a cause is
  outside this list:
  - `lab`: a lab change since `2ce26aad7`.
  - `upstream`: an upstream change after `f4ffbe063`.
  - `noise`: label noise.
  - `rule`: the 12-01 row was judged without R1-R3 or the lab-written-site test.
  - `unit`: the same finding is scored on the sha's other unit row, the one that owns the lab file.
  - `tooling`: the change comes from a D1 tooling change (the `--no-renames` rerun), not from code (07zzz).
  A flip that a new override returns to its 12-01 value leaves the diff. Its evidence stays in `d3_manual.jsonl`.
- **Corrected premise:** the tenant model-group table drop (`dropModelGroupTables`) is upstream v1.0.0 code
  (`db1cd5929` `dao/migration.go:91`), not a lab drop; the lab has no failover code of its own (its `model_factory.go`
  diff is `runtimeModelFields`; `llm.go` is unmodified). The model-group failover family is `no`, except where a row
  meets R3 (`530fbd88c` U3).
- **`18b1637b0` is not a contradiction:** the U4_DEPLOY row (`yes`: `InitDB()` loses its migrate argument, new
  `internal/migration` runner, modes refuse to start without `--migrate`, replacing the lab migrate path and its
  `migrateEnrichmentVerdicts` step) and the U5_INGEST row (`no`: its only unit file is the test helper
  `ingestion/testutil/helpers.go`) score different unit files.
- **Explorer output rewritten after commit:** the U4_DEPLOY_3 explorer of the previous session was still running and
  rewrote `out_U4_DEPLOY_3.jsonl` after `936f03fd6` (8 rows differ: `f9a53a377` and `e5a51b680` `yes`→`no`,
  `80f3d4759` `unknown`→`no`, `64bc9f3f4` `unknown`→`yes`, four label changes). Its hand-back gives evidence for each;
  the lead adopted the rewrite as the explorer's final output, except `64bc9f3f4` U4, overridden to `no` in
  `d3_manual.jsonl`.

## Units

| Unit | Input | Output | Failure state |
|---|---|---|---|
| D1 map | `43ee1ef65`, lab `HEAD` | `commits_U*.tsv`, `files_U*.txt`, `commit_packages.tsv`, `both.txt`, `merge_tree_conflicts.txt`, `batches/`, `code_rows.jsonl` | residual ≠ 0 (exit 1), merge commits ≠ 0, or conflict count ≠ 117: stop and fix |
| D2 explore | `batches/`, `BRIEF.md` | `out_*.jsonl` | sha not read → `read:false` |
| D2b R-del | (unit, sha) rows of `commits_U*.tsv` only: kind `delete`/`move-to-ee`, or the commit deletes a Go, config or script file (`--diff-filter=D`) or adds `*_ee.go`/`*stub*.go`; plus the 5 rows of the 12-01 overrides | `lead_overrides.jsonl` (lead, each with evidence) | a row not settled is overridden to `replaces_lab_approach: unknown`, so its package goes UNSETTLED |
| D3 merge | D1 (`commits_U*.tsv`, `both.txt`, `merge_tree_conflicts.txt`, `code_rows.jsonl`), D2, D2b, 12-01 `merged.tsv` | `merged.tsv`, `verdicts.md`, `write_sets_out.txt`, `rescore_diff.tsv` | `merge.py` exit 1 (coverage or schema) or `write_sets.py` ≠ 0: fix and rerun. Exit 2 (UNSETTLED): the lead settles the row or names it in D5. A `replaces` flip in `rescore_diff.tsv` that is not adjudicated blocks D5 |
| D4 conflict map | `merge_tree_conflicts.txt`, `unit_of()`/`packages_of()`, and `git log --no-merges --abbrev=9 v1.0.0..43ee1ef65 -- <file>` per file | `conflict_map.tsv` (file, unit, packages, upstream shas) | rows ≠ 117, or a file with 0 upstream shas: listed with the reason |
| U6 register | `register_paths.tsv` (D1): all 39 rows of the 12-01 `register_paths.tsv`, whatever their 12-01 upstream count; every open register row (A/B/C/UNSETTLED) with a Go path, added after 12-01; RC-555 unconditionally. `BRIEF_U6.md` takes this concrete list instead of `table.md`, and `defect_on_origin_main` is renamed to `defect_at_tag` | `u6_register.jsonl` | row not settled → `UNSETTLED` with what is missing |
| D5 report | D3, D4, U6, `rescore_diff.tsv` | `REPORT.md` (merge themes are assigned here, from the D3 rows) | an unsettled row or an unexplained `replaces` flip is named, never dropped |

Dependencies:
- D2 and D4 depend on D1, and D2b on D2.
- D3 depends on D2 and D2b.
- U6 depends on D1 and runs in parallel with D2.
- D5 depends on D3, D4 and U6.

## Review

- This design: Neon r1, REVISE, with 7 findings. All were checked by the lead; 6 are valid, and the `%h` drift is not
  live (all 9 characters).
- r2 applies them by dropping the reuse scheme, which answers F1, F3 and F5.1, and through the tooling and units
  changes above (F2, F4, F5.2-6, F6, F7).
- r2: Neon, APPROVE WITH CHANGES, 5 findings (`review_design_neon_r2.md`). All 5 were checked by the lead
  (`write_sets.py:30` `[1:]`, `merge.py:68` writes `replaces`, `PACKAGES` P-PARSERS has no dataset-artifact rule) and
  applied above (r3 text). The design review cap is reached, and the next round is on the report.
- The merge plan (WP17 step 2) gets the astra pass, not this report.
- Report round (2026-12-07): Neon r1 on `REPORT.md` (`review_report_neon_r1.md`), APPROVE WITH CHANGES. All 5
  findings were valid and applied, and both precedent rulings were confirmed. D5 is closed.
