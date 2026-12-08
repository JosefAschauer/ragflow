# U3 implementer brief: make the v1.1.0 merge build and pass, one layer at a time

## Hard facts (lead-verified 2026-12-08)
- **Worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`. HEAD is `72032afa8`.
  - `git merge --no-commit --no-ff v1.1.0` is **in progress** (`MERGE_HEAD` = `43ee1ef65`). Every U2 resolution is
    staged.
  - The working tree equals the index (`git diff` is empty).
  - **The edits outside the hunks exist only in the index.** Recovery point: `refs/wp17/u2-snapshot` = `0a16d9d0f`.
- **Plan:** `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md` ("PLAN"). Read:
  - §1 (rulings);
  - §2 (pins);
  - §4 (C-rows; their status is **not** current, see the next point);
  - §7 U3;
  - §8 "U2 done" and "U3 environment".
  Paths below are relative to its `inputs/`.
- **Status of the C-rows:** `u2/report_u2_done.md`, "§4 C-row status after U2". **This table, not §4, is binding:**
  - **never re-apply a `done` row.** C30 is done; a second lock on that non-reentrant mutex deadlocks;
  - its "U3 items not covered by a C-row" list is part of your work;
  - each layer report `u2/report_layer*.md` has a "U3 items" section with the details.
- **Lead rulings already made:**
  - **C10 is closed** (`u3/lead_log.md`). `TestDeleteUserStopsOnStorageCheckError` is obsolete under DX-u: delete it
    in the C24 move.
  - Layer 6: `ServerTypeStandalone` joins `checkForkMode` (with a pin).
  - Layer 4b: the RV-4/L34 hunk (PLAN §1 L34) lands in U3. The `document_dataset_update_test.go` rows take the tag's
    form.
  - The U0 compile breaks: P-M2b's `ownerUserID` (C12) and P-M6c's retarget (`runServer --migrate` →
    `migration.Migrate`, PLAN §2).
- **Build and test environment.** It is not the usual one; see PLAN §8 "U3 environment".
  - Use only `u3/wp17run.sh`:
    - `wp17run.sh build --go` (the server and CLI build);
    - `wp17run.sh test <pkgs> [go test flags]` (`build.sh --test` in the offline builder);
    - `wp17run.sh mysql <go test flags> <pkgs>` (the MySQL integration tier).
  - It sets `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-wp17`, the Go 1.27.4 toolchain and the lock. **Never** use
    `build-u2adm` or the default `build/`: they hold other native pins.
  - Tags go through `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration"`, and the same for `manual` and `e2e`. A bare
    `-tags x` argument replaces `cgo,static`.
  - A compile-only run is `-run '^$'`. A `-run` filter that matches nothing still prints `ok`. Quote the
    `=== RUN`/`--- PASS` lines of every pin with `-v` and anchored names.
  - `wp17run.sh build --go` currently fails at `internal/service/file/file_commit.go:48:21: undefined:
    dao.FileCommitDAO` (C46).
  - `go test`, `go build` and `go vet` run only through the runner, never on the host.
- **Code lookup:**
  - The worktree has its own CodeGraph index (`codegraph … ` in `/home/jo/rf/ragflow_go-wp17`), built after the
    markers were gone. It lags your edits.
  - The main checkout `/home/jo/rf/ragflow_go` holds HEAD's code: use it for the lab side and for
    `codegraph callers|impact`.
  - The tag side: `/usr/bin/git -C /home/jo/rf/ragflow_go-wp17 show v1.1.0:<path>`.
  - Serena `find_referencing_symbols` covers callbacks and method values.
  - Use `/usr/bin/git` and `/usr/bin/grep`; `rtk` hides evidence.
- **Out of bounds:**
  - Do not touch the main checkout `/home/jo/rf/ragflow_go`. Its `vision_sidecar/` is bind-mounted live into the lab.
  - Do not touch any container (no deploy).
  - C47 is U13's and C48 is U4's.

## Rules
- **Git:** never commit, `merge --abort`, `reset`, `checkout`, `restore`, `stash`, `add -A` or `add .`. After you
  edit a file, `git add <that path>`. Delete a file with `git rm <path>`. At the end of each layer, `git diff` must be
  empty and `git status --short` must show nothing unstaged. The lead takes the snapshots and the merge commit.
- **Mutants run only through a read-only overlay.** Write the mutated copy into
  `/tmp/claude-1000/s/554985110159/scratchpad/u3/mut/` and pass
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`. Never edit a worktree file to mutate it.
- **Repository rules (AGENTS.md):**
  - prefer deletion over shims, and converge to one implementation;
  - drop tests that only protect obsolete behaviour;
  - no GORM `Take`/`First` with a string id (bind `"id = ?"`);
  - upstream `stub.go` files stay byte-identical, and there are no new `//go:build !ee` bodies (PLAN §1, the
    capability rule).
- **Scope:** the U3 items and C-rows of the current layer, and the compile and test fixes the merge needs.
  - Anything else you notice is a finding for the report, not a fix.
  - **When a fix needs a ruling** that neither PLAN nor the reports give, stop that item, write down the question and
    go on with the rest.
  - When a third fix-verify cycle on one item fails, stop it and report its output and your hypothesis.
- **Every new or re-targeted pin gets a mutant that goes red.** Keep a cell × mutant table.

## Order: one layer per round, bottom-up along the U2 layers
1. `entity`, `common`, `utility`, `storage`, `config`, `bootstrap`
2. `dao`, `engine` (+ backends), `migration`
3. `service` (top level)
4. `service/{dataset,document,file,chunk,nlp,datasetartifact}` and the rest of `service/*`
5. `ingestion`, `syncer`, `agent`, `agentic_rag`, `handler`, `router`, `admin`, and the other leaf packages (`forkrun`,
   `forkquery`, …)
6. `server`, `cmd`, plus the repo-level files (`docker/compose.go-app.yml` C8, `build.sh`)

The Go web half (layer 7) is a separate brief, after layer 6.

Each layer round:
1. **List the work:** every not-done C-row and every U3 item (from `report_u2_done.md`, the layer reports, and the
   U1 items: `vlm` emitters `model_service.go:2010,2742` and `model_factory.go:511`, `infinity/metadata.go` stale
   comment, `markWikiDirty`'s 5-argument call sites) whose code lives in this layer's packages.
2. Compile the layer's packages, tests included, with no tag and with each of `integration`, `manual` and `e2e`
   (`-run '^$'`). Fix what the merge broke.
3. Apply the listed items. Run `codegraph impact` (or the HEAD-side callers) first for every function you change.
4. Run package-scoped `--test` until green. If an integration pin is in the layer, run the MySQL tier for it.
5. Write the pins, then the mutants.
6. Stage the named paths.
7. Write the report and stop. Wait for the lead's go before the next layer.

## Report
Write each report to `/tmp/claude-1000/s/554985110159/scratchpad/u3/report_layer<N>.md`, then reply with a short
summary. The report holds:
- the work list, each item with done / stopped (and the question) / moved (to which layer, why);
- per file changed, one line of intent;
- the pins with their real test names, `=== RUN`/`--- PASS` evidence, and the mutant table;
- the commands you ran, each with its result line;
- findings outside scope;
- **Impact checked:** the callers of each function you changed.

Failures use the shape UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
