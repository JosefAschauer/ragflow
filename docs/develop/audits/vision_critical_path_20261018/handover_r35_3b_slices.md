# Handover: the 3b slices on top of r35, then W6 f3 rf-chat-go (written 2026-10-27)

Supersedes `handover_r34_3b_slices.md` (its sequencing question is settled by D23; its F5 item is fixed).

## Hard facts (verified 2026-10-27)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, at `cfa17941f` (r35 records); nothing pushed. Worktree
  `/home/jo/rf/ragflow_go-revendor-r35` (branch `revendor/r35`, `13f1e3e83`) is left in place.
  Vendor at fork `9b5b74784` (inv-207 + inv-208), 0 lab changes, deployed 15:33 UTC (`revendor_r35.md` §8). The Go
  binary is unchanged since r34.
- Production runs fork `9b5b74784` since 13:31 UTC; patch grounding is off on its 22 dialogs (inv-207 inert).
- Lab vision points ingested before r35 carry no `vision_frame`: the lab sends no positional crops until B1/B2 (fork
  designs, operator OK; production first).
- Go all-unit `bash docker/go-lab-test.sh -count=1 ./...` (GO_LAB_BUILD=build-rc2) is green (147 ok): F5 is fixed
  (`s3b_classify` build tag; `classify.sh` passes `-tags cgo,static,s3b_classify`).
- Worktree recipe (r35): `git worktree add -b <branch> /home/jo/rf/ragflow_go-<topic>`, copy
  `ragflow_deps/cl100k_base.tiktoken`, `mkdir -p .cache internal/binding/cpp/cmake-build-release bin`, link
  `.runtime/vision` to main's, `codegraph init`. Runners: `revendor_r35/{suite_run,run_modules,pins_run}.sh`.
- Host memory: production `ragflow_test` holds about 24 GiB since its deploy; the TCM harness needs a watchdog
  (`revendor_r35.md` §6).
- Pre-existing lab observation: the ingestor cannot reach the admin (`0.0.0.0:9381` from its own netns).
- Lab test defect (pre-existing, also in r34's gate 4): `test_q1e3_prodbug` n8a reads
  `/internal/forkquery/labdata/textvectors_test.go`, which the suite container does not mount; fix the mount in
  `suite_run.sh` or resolve the path from the repository, as F5 was fixed.

## The 3b slices (`r34_3b_reconciliation.md`; each its own reviewed slice)

Open: inv-179a, inv-179c, F-T-1, F-SET-4 (the fork guards an embedding change, `dataset_api_service.py:812-822`; Go
writes `embd_id` unguarded, `internal/service/dataset/fork_routes.go:514-531`), F-Q-10, inv-198 (RC-11), inv-199, F-T-2
(sidecar, live-mounted: check no RUNNING ingestion), A2, and the form slice, which now carries **both**
`vision_patch_percentile` and `vision_patch_snap` (fork `web/` files listed in `revendor_r35_enumeration.md` C9). Its shape table needs "create with the knob on →
  the stored `parser_config` carries it" for both knobs (and `vision_iou_threshold`): the settings golden hashes
  `ParserConfig` and never runs a create carrying them.
Re-check each against fork `9b5b74784` before its enumeration.

Per slice: impact analysis (CodeGraph + Serena) → enumeration, reviewed → design, reviewed → implement in a worktree
→ pins with a shape table, mutation-tested → `codex-code-reviewer` by tier, at most two rounds → register lab-status
line, ledger checkpoint.

## Then

W6 f3: stand up `rf-chat-go` against the lab Go API, starting with the missing `POST /api/v1/chats/:chat_id/completions`.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; every lab-data `--apply` needs an operator OK (lab
container restarts are cleared); `python3 -B` always; no host pytest over `vision_sidecar/`; never change or touch
`ragflow_p1` or its containers (read-only probes are fine); never push; commit reviewed work without asking.
