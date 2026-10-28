# Handover: inv-199a implementation, the fork settings UI, F-SET-4 v2 (written 2026-10-28)

Supersedes `handover_r37_3b_designs.md`.

## Hard facts (verified 2026-10-28)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed.
- **Deployed in the lab** (ledger, newest under "Checkpoint 2026-10-27"): F-Q-10 (`35b9b1c09`), slice 5
  (`220e27883`), F-SET-4a (`73002f919`, binary sha256 `9aa4f4d5…`, deployed 10:05 UTC; live acceptance: a
  `bge-m3@Builtin` PUT answers the fork's 102 text). Backups `ragflow-go-lab/backups/ragflow_go_20261028_pre_*`,
  binaries `build/bin/ragflow_server.{52390,acac8,2745d}.bak`.
- Decisions: D24 (`decisions.md`): the lab web gets the fork's **whole** vision settings; order F-SET-4a (done) →
  inv-199a → F-SET-4 v2; F-SET-4 may measure read-only and later use a second jina-v4 tenant_model on a throwaway
  dataset; stream turns keep no total cap; create stores the resolved model id.
- Build: `build.sh --go` in `ragflow-go-lab-builder:local` on the `build-rc2` root (command in
  `docker/README.go-lab-build.md`, root `build-rc2`); help per mode inside `ragflow-go-lab-app:local` (host glibc too
  old); copy into `build/bin`, recreate api/admin/ingestor (`docker compose -f docker/compose.go-app.yml -p
  ragflow-go-app up -d --no-deps --pull never --force-recreate api admin ingestor`), smoke
  `revendor_r34_step3a/datastep/smoke.sh <since>`.
- Runners: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 <pkgs>` (worktree
  mount targets: empty `.cache/`, `bin/`, `internal/binding/cpp/cmake-build-release/`, file
  `ragflow_deps/cl100k_base.tiktoken`); mutants via `BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<path>,readonly"`;
  sidecar `revendor_r35/suite_run.sh <worktree> <modules>`. Brief Codex reviewers with session-unique `/tmp` names.
- `gofmt -l internal/` before every commit (slice 5 slipped one file; fixed in F-SET-4a).

## Next slices (`r35_3b/`)

1. **inv-199a** — frozen design `inv199a_design.md` (read the "Frozen: requirements for the implementation" section
   last; it overrides earlier amendments). Worker (`canonical_answer.py`: copied bound helper with digest pin,
   `bound`/`alive`/`draining` frames, `Frames` lock, reporter at `bound`, closed at `draining`), pool relay
   (answer protocol only), `Answerer`/`Streamer` activity callback, `forkRelay` silence clock on keepalive ticks,
   `WithCancelCause` contexts and the cause precedence, registry deadline under `r.mu` with `Extend`, the 3600 s
   stoppable fallback, `answer.queue_timeout` / `answer.drain_timeout` config keys, ANSWER.md and recorded
   deviations. Stub turns only. Diff review TIER complex, briefed with `review_inv199a_design_r{1,2,3}.md` as the
   checklist. Deploy sidecar + binary together (0 RUNNING).
2. **Fork settings UI (D24)** — enumeration `ui_settings_enumeration.md` (+ review amendments). Next: a design
   (TIER complex): the fork's `python/` settings variant for fork-profile datasets (variant by the detail GET's
   `fork_profile`; a qdrant dataset without a profile row → `errNoForkProfile`), the fork create dialog, the
   document dialogs, the list/chat readers; backend gaps: `vision_retrieval` model type in `/models`
   (`entity/types.go`), the visual-graph "Build now" route, `fork_profile`/`enable_vision_rag` on the dataset list,
   symbol maps / corpus coverage routes. Frontend rules: `web/AGENTS.md`; wiring suite on wire-crossing slices.
3. **F-SET-4 v2** — inputs and measurement in `fset4_design.md` (status + measurement sections): r1 DO NOT SHIP; the
   TCM scroll is 164 pages / ~4 s / ~550 MiB, so memory on the single 3 GiB query worker is the constraint; option
   "Go samples natively, the worker only encodes" to weigh. Then the acceptance with a second jina-v4 tenant_model.
4. **inv-199b** (persist on a cut) after 199a; own enumeration.

## Then

W6 f3: stand up `rf-chat-go` against the lab Go API, starting with `POST /api/v1/chats/:chat_id/completions`.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK (lab container
restarts and throwaway datasets are cleared); `python3 -B` always; no host pytest over `vision_sidecar/`; 0 RUNNING
ingestion before changing `vision_sidecar/` in the main checkout; never touch `ragflow_p1` or its containers
(read-only probes fine); never push; commit reviewed work without asking; do not ask the operator what full fork
parity already answers (memory `feedback-no-asking-obvious-steps`).
