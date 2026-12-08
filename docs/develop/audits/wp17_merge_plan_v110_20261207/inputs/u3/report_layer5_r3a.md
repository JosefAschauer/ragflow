# U3 layer 5, round 3a: wiring cluster C46, F-1, D1-H, D1-KC (fresh implementer, saved by the lead)

Brief: `u3-work/l5/r3a/brief.md`. Logs and mutants: `u3-work/l5/r3a/` (`mut/<id>/run.log`).

## Outcome (implementer)
All four items staged, no commit. Final tree `f7dd760d8`; 15 paths vs `fdab4acb0`, +576/−16. Every brief mutant red
with its pin's message. Two extra mutants survive (`f1-c`, `d1h-unch`, below). `knowledge_compile` and `server/api`
compile and pass without the probe overlay.

## Item 1: C46 (tree after staging `844d6eecb`)
- `router/router.go`: HEAD's `fileCommitHandler` field, constructor parameter (after `modelHandler`) and assignment;
  HEAD's four groups verbatim from HEAD `:477-520` (`/workspace-files`, `/folders`, `/workspaces`,
  `/datasets/:dataset_id` + `handler.CommitFolderResolver`), before `registerWikiPageVersionRoutesEE(v1)` (still
  called; stub untouched). The tag comment above the EE call now reads "Wiki page history routes are
  enterprise-only" (was "... and workspace commit routes ..."; false once the lab serves them).
- `server/api/server.go`: `fileCommitHandler := handler.NewFileCommitHandler(file.NewFileCommitService())`, passed to
  `NewRouter` (HEAD `:329,399`). `fork_retrieval_kind_test.go:399` already passed 33 arguments, matching the restored
  signature (an interim wrong arity edit, tree `3a8e3e2f5`, was reverted).
- Pin `TestNewRouterRegistersTheFileCommitGroups` (`router/file_commit_routes_test.go:21`): real
  `NewRouter(...).Setup(gin.New())`; one route per group answers 401 from the group's auth middleware; control path
  `/api/v1/folders/folder-1/unregistered` answers 404.
- Mutants `c46-m1..m4` (each moves one group onto a throwaway engine): all red at `file_commit_routes_test.go:47`
  with status 404.
- Recorded limit: in `ee` the kept `registerWikiPageVersionRoutesEE(v1)` could collide with the restored dataset or
  workspace groups; CE cannot show it.
- Impact: `router.NewRouter` callers `server/api/server.go:227`, `fork_retrieval_kind_test.go:399`, the pin (other
  `NewRouter` are `admin`/`ingestor`/`syncer` types); `CommitFolderResolver`: router and
  `handler/file_commit_test.go:878`.

## Item 2: F-1 (tree after staging `500ac3c93`)
- `server/bootstrap/retrieval.go`: `InitializeRetrievalServices` returns the `*agenttool.NLPRetrievalAdapter` it
  registers (`:65`) and wraps in the bridge (`:89`); nothing else is built.
- `server/bootstrap/agent.go`: `AgentServices.RetrievalAdapter`, set at `:81`.
- `server/api/fork_retrieval.go:96-101`: `wireForkRetrievalEntries(gw, agents, retrievalTest, datasetSearch, dify)`
  picks `agents.RetrievalAdapter` and calls `wireForkRetrieval`; `server.go:218` calls it (replaces the undefined
  `retrievalAdapter`).
- `fork_retrieval_kind_test.go:395`: `InitLocalVariables()` without the error check (tag signature; base and HEAD
  returned `error`, the tag removed it: upstream change).
- Pin `TestRegisteredAgentRetrievalServesForkDatasets` (`server/api/fork_retrieval_agent_test.go:27`): fork mode on,
  sqlite `dao.DB` swapped and restored, `retrievaltest.Seed` (real `route.Shell` + recording worker), real
  `bootstrap.InitializeRetrievalServices` + production `wireForkRetrievalEntries`; searches through
  `runtime.GetRetrievalService()` (the bridge): one chunk, one worker call, the other three entries wired once; five
  registries restored in `t.Cleanup`. `TestRetrievalByKindThroughTheRouter` runs for the first time in this merge
  and passes.
- Mutants red (`fork_retrieval_agent_test.go:61: ... error fork datasets are retrieved by the query workers ...,
  worker calls 0; want the gateway's fork retrieval`): `f1-a1` owner is a copy of the adapter; `f1-a2` agent dropped
  from the owner slice; `f1-b` `InitializeRetrievalServices` returns a fresh adapter.
- **`f1-c` survives:** dropping the assignment at `agent.go:81` leaves `RetrievalAdapter` nil; `SetForkRetrieval`'s
  nil check makes that a silent no-op and agent tools refuse fork datasets. The pin builds the services from
  `InitializeRetrievalServices` directly; a pin through `NewAgentServices()` would install about eight process
  globals that cannot be restored.
- Ruling part (2), mode table (tree lines):

| Mode | Registration (`NewAgentServices`) | Fork owner wired | Agent fork-dataset result |
|---|---|---|---|
| api | yes (`cmd/ragflow_server.go:613,649,659`) | yes when `fork_sidecar.query` is on (`server.go:218`, `fork_retrieval.go:86-93`) | gateway shell |
| ingestor | yes (`:613,649,661`) | no (only production setter `fork_retrieval.go:92`, API only) | fail-closed, `searchFork` → `dao.ErrForkRetrieval` (`retrieval_nlp.go:400-401`) |
| standalone | yes (`:737,739`) | refused under fork mode (`:529`); fork mode off → gateway nil, `wireForkRetrieval` returns (`:86`) | n/a |
| chatter | no (`needTokenizer` excludes it; `chatterpkg.Run` gets no services, `:665,743`) | — | registry default |
| admin, syncer | no | — | — |

  HEAD registered the adapter in API mode only (HEAD `server.go:155,177,201`).
- Impact: `InitializeRetrievalServices` ← `agent.go:81`, `retrieval_test.go:264` (bare call, unchanged), the pin;
  `NewAgentServices` ← `cmd/ragflow_server.go:649`; `wireForkRetrieval` ← `fork_retrieval_wiring_test.go:33,34,41`,
  `wireForkRetrievalEntries`; `SetForkRetrieval` implementers `dataset/service.go:79`, `chunk/chunk.go:151`,
  `retrieval_nlp.go:174`, `dify_retrieval_handler.go:176` (literal grep).

## Item 3: D1-H (tree after staging `3bc7195c5`)
- HEAD had no handler test for the page-edit path (`git grep RecordPageEdit|fileCommitSvc|NewDatasetArtifactHandler
  72032afa8 -- internal/`); the pin is new.
- `handler/dataset_artifact.go`: `fileCommitSvc *file.FileCommitService` field and third constructor parameter;
  inside the existing changed-content block a nil-guarded, best-effort `RecordPageEdit` with HEAD's input (warn on
  error), before the unchanged `recordWikiPageEditVersionEE` call. HEAD's best-effort pre-read was not restored: the
  tag's mandatory pre-read (`:249-257`) already supplies `oldContent` and feeds `checkArtifactWrite`, so a failed read
  refuses the edit (tag behaviour, kept).
- `server.go:224`: `NewDatasetArtifactHandler(datasetartifact.NewDatasetArtifactService(), datasetsService,
  file.NewFileCommitService())`.
- Pin `TestUpdateArtifactRecordsThePageEditCommit` (`handler/dataset_artifact_page_commit_test.go:48`): real
  constructor, real `*file.FileCommitService` (sqlite + memory storage), `datasetartifact.NewWithEngine` over a
  one-page fake engine. Cells: changed → 1 `FileCommit` row; unchanged → 0; recorder error (real: commit tables not
  migrated, `no such table: file_commit_item`) → the edit succeeds. No new interface.
- Mutants: `d1h-skip` red (`:104: page edit commits 0, want 1`); `d1h-fail` red (`:94: edit answer {"code":500,...}
  want success`). The unchanged cell is held by two redundant guards (handler `!= oldContent`, service
  `diffText == ""` at `file_commit.go:874-876`): single-guard mutants `d1h-unch`, `d1h-old` survive; `d1h-both` red
  (`:104: page edit commits 1, want 0`).
- Impact: `NewDatasetArtifactHandler` ← `server.go:224` and the pin; three tests build the struct literal
  (`pagination_test.go:126`, `fork_graph_delete_permission_test.go:34`, `dataset_artifact_topn_test.go:117`),
  unaffected. Writer reached: `RecordPageEdit` writes `file_commit`, `file_commit_item` and the page blob.

## Item 4: D1-KC (tree after staging `f7dd760d8`)
- `knowledge_compile/writer.go`: `commitService pageCommitter` field and interface; in `WriteMerged`, its own
  pre-read `loadWikiPageContent` (warn and skip; text "...for page commits"); `recordWikiPageCommits` after the tag's
  `RecordGenerated` (`:514`); HEAD's helpers verbatim (`wikiPageCommitTarget`, `loadWikiPageContent`,
  `recordWikiPageCommits`, `wikiPageCommitTargetFor{Product,Row}`, `pageEngineString`). Tag's `pageVersionRecorder`
  untouched.
- `consumer.go:117`, `service.go:88`: `commitService: file.NewFileCommitService()` (HEAD).
- `writer_test.go`: HEAD's `recordingPageCommitter` and `TestWriteMergedRecordsGeneratedPageCommitOnly`;
  `deps_failfast_test.go`: HEAD's `loadWikiPageContent` fail-fast cell.
- `knowledge_compile` passes without the overlay (`d1kc_unit.log`, 141 PASS). Mutant `d1kc-skip` red
  (`writer_test.go:54: generated page commits = 0, want 1`). Constructor sites unpinned, as at HEAD.
- New writes reached: `RecordPageEdit` from the ingestor's knowledge-compile consumer
  (`ingestion_service.go:570,572`). `ingestion/service` unit with the known panic test skipped: the same 4 FAIL / 233
  PASS as `r2/b2_ingsvc_skip1.log`.

## Gate (implementer)
- No tag compile-only, no overlay (`pkgs.txt` + `service/...` + `server/...` + `cmd/...`, `g1_notag.log`): 161 ok;
  one FAIL `cmd` (`cmd/fork_abstain_test.go:41:87: args.HelpFlag != ...` mismatched `*bool`; the tag made `HelpFlag`
  a `*bool`; file not in the diff; `cmd/...` was not in round 2's gate).
- `integration`/`manual`/`e2e` compile-only for `router`, `handler`, `server`, `knowledge_compile`, `cmd`: all ok
  except the same `cmd` error.
- Unit `-v` (`g4_unit.log`): router, server/api, knowledge_compile, service/file ok. FAILs: `handler` Dify ×2 + P-M1
  (as r2); `ingestion/task` (as r2); `tools/buildguard` the same 14 rows (byte-identical block to
  `r2/a3_unit_129.log`); `server/bootstrap` `TestWorkflowRetrievalUsesSharedDatasetEmbedding` (`no such table:
  fork_dataset_profile`, fork mode unset; fails identically with round-2 `retrieval.go`/`agent.go` overlaid,
  `f1_bootstrap_baseline_r2.log`; package not in round 2's unit set).
- `wp17run.sh build --go` rc 0 (`g3_build_go.log`); binaries in `build-wp17/bin` replaced. Binary `--help` and
  `ld.lld` not run.
- Confirmation: `git write-tree` `f7dd760d8`, `git diff --quiet` rc 0, unstaged only `?? .codegraph/`.

## Lead check (2026-12-08)
- `git write-tree` = `f7dd760d8`; `git diff --quiet` rc 0; only `?? .codegraph/`; `git diff --cached --stat
  fdab4acb0`: 15 files, +576/−16.
- No-tag compile-only re-run of `router/...`, `handler/...`, `server/...`, `knowledge_compile/...`, `cmd/...`
  (`r3a/lead_notag.log`): all ok except `cmd` with the single `fork_abstain_test.go:41:87` error.
  `cmd/fork_abstain_test.go` is unchanged vs `fdab4acb0`; `v1.1.0:internal/server/bootstrap/args.go:25` declares
  `HelpFlag *bool`: pre-existing, confirmed.
- The five pins re-run (`r3a/lead_pins.log`): all PASS, including `TestRetrievalByKindThroughTheRouter`.
- Production diff of F-1/D1-H read: one adapter instance, selection in `wireForkRetrievalEntries` called by `Run`.
  Mutant log `mut/f1-b/run.log` read: red with the pin's message.
- Binary `--help`: the host cannot run it (`GLIBC_2.38`/`GLIBCXX_3.4.31` not found); it needs the app image.
- **Snapshot:** `refs/wp17/u3-l5r3a` = `c5e410839` (tree `f7dd760d8`, parents `72032afa8`, `v1.1.0`).

## Lead rulings (2026-12-08)
- **C46, F-1, D1-H, D1-KC: accepted** as staged.
- **C46 comment reword: accepted.** The tag text names workspace commit routes as enterprise-only, which is false
  once the lab serves them. Record for U14: the router comment above `registerWikiPageVersionRoutesEE` diverges from
  the tag.
- **D1-H pre-read: accepted** (the tag's mandatory pre-read stays; HEAD's best-effort read is subsumed).
- **`f1-c`: recorded gap, not fixed in 3a.** Binding on the U3 end checks: the lab API smoke (layer 6 or U3 end)
  includes one agent-tool retrieval of a fork dataset through the deployed API binary; that run exercises
  `NewAgentServices` → `RetrievalAdapter` → `wireForkRetrievalEntries` end to end.
- **`d1h-unch`/`d1h-old`: accepted** (two redundant guards; the combined mutant is red).
- **`cmd/fork_abstain_test.go:41`** (tag `HelpFlag *bool`): a layer-6 item (`cmd` wiring); `./cmd/...` joins every
  later sub-round's compile gate as a known FAIL until then.
- **`server/bootstrap` `TestWorkflowRetrievalUsesSharedDatasetEmbedding`:** joins 3b's Q-TT item (same class:
  `forkmodetest.Off` in a tag test of the upstream profile), after reading what the test pins.
- **Chatter registers no retrieval adapter:** finding for layer 6; check what the tag's chatter mode runs that could
  call agent retrieval, then rule.
- **Binary `--help` and `ld.lld`:** carried to the U3 end checks in the app image (`reference_lab_go_binary_deploy`).
