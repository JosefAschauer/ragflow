# RC-710 implementation brief (lab session 13i)

You implement one reviewed design in an existing worktree. Read this whole brief, then the design, then work.
Challenge any fact below that the code contradicts: report it as a STOP instead of working around it.

## Hard facts (verified by the lead, 2026-12-13)

- **Worktree** `/home/jo/rf/ragflow_go-rc710`. Branch `rc710/fix`, created by the lead at `rc710/diag` `4922fafa18`.
  - It has a CodeGraph index: run `codegraph` there. The main checkout `/home/jo/rf/ragflow_go` is a different
    branch: do not edit it, except for the one evidence file named under "Hand-back".
  - Do not run `codegraph init`.
- **Design (binding):** `/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md`.
  - Precedence, highest first: "Round 2 folds" (N1-N5, E1-E3), then "Round 1 folds" (#1-#10, Q3/Q4), then D1/D2 and the
    pin table.
  - D3 is unchanged. D4 is withdrawn (r1 #6): the graph keeps its live status read, so **do not touch
    `ProjectWikiGraph`, `loadActiveDocumentWikiPages` or `enabledDocumentIDs`**.
- **Churn enumeration (binding):** same directory, `rc710_churn_enumeration.md`, reviewed by Terra r1 (three findings
  folded, see its "Review" section).
  - Only two existing assertions reverse: `TestRC653S7_CompletionAndDeletionKeepTheirEventClass/doc_completed_status_0`,
    which is rewritten as the P11 status-0 row, and the slug half of `TestWikiReadersFilterDisabledDocuments`.
  - Allowed additive or compile-only test edits:
    - `recordingStore` gains a delegating `GetMany`;
    - `TestNewWikiContributionStoreWithoutEngineFailsFast` gains a `GetMany` row;
    - `rc710_diag_test.go` becomes the pin file.
  - `prepareWikiContributionDiff` (gains `replaced`, N4) has one caller, `processBatch` (`consumer.go:884`), and no
    test caller.
  - Any other failing or edited test is unlisted churn. STOP and report it with the test name and log line; do not
    edit that test.
  - B4/B5 stay green but no longer guard preservation under fold #5; P13 is the pin for it.
- **Package:** `internal/ingestion/knowledge_compile/`. All of the following line numbers are on `4922fafa18`.
  - `consumer.go`:
    - `processBatch` classification `:797-853`;
    - the early exits `:875`, `:897`, `:977`;
    - the slug-load filter `:1025-1039`;
    - `ProjectWikiGraph` `:1378`, commit `:1387`;
    - `mergeWikiProductsBySlug` `:1463`;
    - `deleteMissingScopedWikiPages` `:1614-1660`.
  - `wiki_contribution.go`: store interface `:48`, implementers `:81` / `:97` / `:214`, `prepareWikiContributionDiff`
    `:341`, `commitWikiContributions` `:442`.
  - `reader.go`: `documentWikiPageReader` `:77`, `LoadDocumentWikiPagesBySlugs` `:447`.
  - `service.go:86-91`: `WithStorage`, the only setter of `c.db`.
- **E1 is a hard constraint.** The status query runs only when the batch has a status winner or a completion winner.
  `newExitHarness` (`rc649_exit_test.go:131-151`) has no `document` table and processes `doc_deleted`-only batches. A
  query issued for every batch with `c.db != nil` fails those tests with "no such table".
- **Qdrant defaults an unset `Limit` to 30** (`internal/engine/qdrant/chunkstore_search.go:44-46`). `GetMany` sets
  `Limit` to the chunk size (r1 #4).
- **Merge LLM in tests.** A two-document group on one slug calls `rewriteMergedWikiPages`, which needs
  `kccommon.ResolveDeps`. Every pin installs a stub through `kccommon.SetDepsResolver` (`internal/ingestion/component/knowledge_compiler/common/deps.go:276`) (N3).
- **Tests run only through the gate below.** Never call raw `go test`/`go build`. The runner mounts the worktree
  read-only and reads it live, and it serialises on a shared lock. Each unit run takes about 1-3 min.
- **Network.** qdrant-go is reached only by its private address, which the gate resolves. `localhost:6333` is
  production's Qdrant: never use it. Never touch any production container or `/home/jo/rf/ragflow_p1`.
- **Repository rules** (`AGENTS.md` digest):
  - Prefer deletion over shims: no dual path, no compatibility wording.
  - The diag file `rc710_diag_test.go` becomes the pin file. Rename or replace it; do not keep the diag cells beside
    the pins.
  - GORM: bind ids (`"id = ?"`), never `Take(&x, id)`.
  - Comments say what the code does now, with no history narrative.

## Step 0: impact analysis (before any edit)

In the worktree, run `codegraph impact` and `codegraph callers` on:
- `processBatch`, `prepareWikiContributionDiff`, `LoadDocumentWikiPagesBySlugs`, `documentStatuses`;
- the `wikiContributionStore` interface and its implementers.

Also grep `_test.go` for each name: CodeGraph misses method values and callbacks. Record the result as the first
section of the report, "Impact checked". Any caller or implementer the enumeration does not list is a STOP.

## What to build

**D1** (`processBatch`): one `documentStatuses` read covers the status winners and the completion winners.
- Apply the D1 table for completion winners: status 0 → disabled; row gone with `doc_deleted` in the batch → deleted;
  row gone without → dropped; anything else (NULL included) → completed with its event Variants.
- `c.db == nil` is unchanged.
- A read error fails the batch even when the only winner is a completion (E2).

**D2:**
- `engineReader.LoadDocumentWikiPagesBySlugs` drops its status filter.
- The consumer filter at `:1025-1039` applies rules 1-4 exactly as the design words them.
- For rule 3, one `GetMany` reads the stored contributions of the loaded documents that are outside the batch.
- For rule 4, one `documentStatuses` call reads the outside-batch documents that have no contribution; with
  `c.db == nil`, those rows are kept.

**`GetMany`** on `wikiContributionStore` (r1 #4, N5):
- engine: one `Search` per chunk of 200 deduplicated state ids, filter `id IN` + `type_kwd` + `available_int 0`,
  `Limit` = the chunk length;
- memory: parity with engine;
- unconfigured: returns `errEngineNotConfigured`;
- the test `recordingStore` (type at `rc649_fence_test.go:180`) delegates and records nothing.
- Empty input returns an empty map with no `Search`.

**Fold #5 / N4:** `replaced` is passed into `prepareWikiContributionDiff`. For each replaced document, every page of
`previousByDoc[doc]` (the legacy-rebuilt previous included) adds `page.Key` to the affected keys and its non-empty
`page.Slug` to the affected slugs.

**Pin harness** (r1 #1, #2, N1, N2, N3):
- `rc710Reader` drops its status filter, keeps the `beforeLoad` hook, and serves the pin writer's live merged pages
  from `LoadMergedWikiPages`. Each served page carries `ID`, `Meta["slug"]`, `Meta["page_type"]` and
  `Meta["source_doc_ids"]`.
- The writer tracks the source documents per key and maps `ID → key`. `DeleteMergedWikiPages` and
  `StripMergedSources` clear their keys.
- The N2 two-direction agreement check runs after every batch in every cell. P13 batch 2 is exempt by construction:
  it asserts the disagreement exists, then agreement after batch 3.

## Pins and mutants

**Pins.** Each pin is a test function named `TestRC710P<id>_<Words>` (P1-P13; cells may be `t.Run` subtests). The gate
requires one `--- PASS: TestRC710P<id>_` line per id. The content of each pin is in the design's pin table, with
these changes:
- P11 gains the E2 row (read error with a completion-only batch fails the batch);
- P12 follows r1 #4 plus N5 (201 ids → 2 `Search` calls with `Limit` 200 and 1; duplicates; empty input; the
  unconfigured row, also added to `TestNewWikiContributionStoreWithoutEngineFailsFast`);
- P13 follows r1 #5.

**Mutants.** Each is one patch file in `$MUT` named `kc-M<n>.patch`, made with `git diff` against your committed fix,
mutating production code only. All must be KILLED by the pins:

| Mutant | What it breaks |
| --- | --- |
| M1 | remove the batch-retracted drop (rule 2) |
| M2 | rule 1 keeps every row of a completed document |
| M3 | classified documents fall back to the status filter in the slug load |
| M4 | completion winners skip the status read |
| M5 | non-batch documents are decided by status, not by their contribution |
| M6 | the rule 4 fallback ignores status |
| M7 | NULL status treated as 0 |
| M8 | completion winners' event Variants replaced by nil |
| M9 | `GetMany` as a per-document `Get` loop (call count) |
| M10 | replaced documents get no forced keys |
| M11 | the status-read error is ignored when no status winner is present |
| M12 (lead-added for N4) | forced keys are added without their slugs; expected killer P13 (the scoped cleanup deletes x's live page, which N1's reader serves) |

If a mutant survives after one honest attempt to strengthen its pin, report it as a pin gap (UNIT / VERDICT / ...). Do
not weaken the mutant.

## Fixed command list (stop on the first failure)

`G=/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_gate.sh` (env defaults:
`WT=/home/jo/rf/ragflow_go-rc710`, `BASE=4922fafa18`, `EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc710-evidence`,
`MUT=$EV/mutants`).

A defect in the gate script itself is a STOP: report it, and do not edit the script or work around it. The `go` and
`mutants` paths have not been dry-run (the pins do not exist yet).

1. `bash $G go`. This runs gofmt, the full `knowledge_compile` unit tier and the 13 pins with `-v`. Iterate until
   it prints `ok step=pins 13/13`. A failure outside the two listed reversals is a STOP (unlisted churn).
2. Commit the fix and the pins on `rc710/fix`. Message: `fix(knowledge_compile): RC-710 …`. End it with the
   trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
   `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3`. Stage named files only, never
   `git add -A` (the untracked `.codegraph/` stays out).
3. Write the 12 mutant patches. Run `bash $G mutants` and expect `ok step=mutants 12/12 killed`.
   - A SURVIVED mutant means a pin is weak. Strengthen the pin, amend the commit, then rerun steps 1 and 3.
4. `bash $G qdrant`: expect `ok step=qdrant` (S8 and the B cells, B4/B5 named).
5. `bash $G mysql`: expect `ok step=mysql-p0 3/3` and `ok step=mysql-f1c 1/1`.
6. `git -C $WT status --short` must show only `?? .codegraph/`.

The lead ran steps 4 and 5 on the unchanged base (2026-12-13): `ok step=qdrant 12 PASS`, `ok step=mysql-p0 3/3`, `ok step=mysql-f1c 1/1`. Logs in
`/home/jo/rf/ragflow-go-lab/build-wp17/rc710-baseline/`.

## Hand-back

Write `/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/res/rc710/impl_report.md` as you go, so
that a session limit cannot lose it. It contains:
- "Impact checked" (step 0);
- the commit SHA;
- the files changed;
- per pin, what it asserts;
- the mutant table (copy of `mutants.tsv`);
- the `ok` lines of steps 1, 3, 4 and 5;
- every STOP and how it was resolved;
- any brief fact you found wrong, with evidence.

Every failure is reported as UNIT / VERDICT / REASON / EVIDENCE (file:line or log line) / SCOPE.
