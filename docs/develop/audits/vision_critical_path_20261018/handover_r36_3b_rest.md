# Handover: the rest of the 3b slices, then W6 f3 rf-chat-go (written 2026-10-27)

Supersedes `handover_r35_3b_slices.md`. Its `inv-198 (RC-11)` pointer was wrong: the image orphan is register RC-34.

## Hard facts (verified 2026-10-27)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Merged this session (each
  `--no-ff`, records in `r35_3b/`): inv-198 `49dc9f2e4`, A2 `d4a0a4494`, F-T-1 `7c81e0145`, inv-179a/c `ce73d16d7`,
  F-T-2 `774230e71` (merge `8c165dc94`), suite mount `e6eddfdde`. Ledger checkpoint "3b on r35".
- Go all-unit on main: EXIT 0, 147 ok. Binary built into `/home/jo/rf/ragflow-go-lab/build-rc2/bin` (help checked).
  **Not deployed:** the lab api runs `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`. Deploy first, by the r35
  recipe (`revendor_r35.md` §8: DB dump, binary in place, recreate api/admin/ingestor, smoke one retrieval per test
  dataset, log scan `byte drift|traceback|panic`).
- F-T-2 is live already: index mode execs a new sidecar per call (`visioncanonical.CallIndex`), so the merge was the
  deploy for the next ingestion task.
- Worktrees left in place (branches merged; remove when done): `/home/jo/rf/ragflow_go-{inv198,a2,ft1,inv179,ft2}`.
- Test runners: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 <pkgs>`
  (mutants via `BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<path>,readonly"`); sidecar modules via
  `revendor_r35/suite_run.sh <worktree> -v <module>` (now mounts the labdata golden).
- Lab ingestion preflight (read-only): `docker exec ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot
  -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" -N -e "select status, count(*) from ragflow_go.ingestion_task group by status"'`.
- Observed flake: `internal/visioncanonical` `TestCallKillsProcessGroup` failed once under the full parallel run
  ("descendant still running"); passed alone 2/2 and in the merged run.

## Remaining slices (each: impact → enumeration/design reviewed → worktree → pins + mutants → diff review ≤ 2 rounds)

1. **F-Q-10** (TIER complex). Design `r35_3b/fq10_design.md` with review r1 amendments: relax the delegation
   registry (`internal/forkquery/registry.go:184-186`) to "valid and distinct"; the worker checks the exact rule
   (first appearance over kbs in id order) and keeps `tenant_order`; a fork-generated golden with a tenant-A KB
   whose id sorts above `c0ffee02`; a register entry (the fork's "request order" comment is not its behaviour).
2. **F-SET-4** (TIER complex): needs an enumeration first. Go's `CheckEmbedding` samples through a `Search` the
   Qdrant engine refuses (`internal/service/dataset/embedding.go:182` → `docengine.go:354`); the fork samples
   `kb_id`+`available_int=1` by offset (`dataset_api_service.py:1844-1915`) and encodes `question_kwd` or
   `content_with_weight` under the document name, Go `title_tks`/`content_ltks`. Guard target:
   `dataset_api_service.py:814-824`; Go write `internal/service/dataset/fork_routes.go:514-531`.
3. **inv-199** (TIER complex, decided: port). Evidence: W2a paid turns 309-724 s, one cut by the 900 s
   `turn_deadline` (`w2a/paid/step1_findings.md:126-134`); RC-33 raised grounding calls per turn up to ~5x since.
   Fork: per-unit idle bound `max(LLM_TIMEOUT_SECONDS, grounding timeout) + keepalive`, reset by liveness reports
   (`api/apps/restful_apis/chat_api.py:105-145`, `common/liveness.py`). Go: fixed delegation deadline
   (`internal/service/chat_fork_stream.go:25-80`). The port changes the worker→relay contract (liveness frames).
4. **Form slice**: `vision_patch_percentile` + `vision_patch_snap` (fork `web/` files in `revendor_r35_enumeration.md`
   C9); shape table with "create with the knob on → stored `parser_config` carries it" for both and
   `vision_iou_threshold`.
5. **Gateway TOC stamp admission** (`internal/ingestion/forkindex/toc.go:476-487`, pins `toc_test.go:341-362,
   :598-640`): unreachable since F-T-2; removing it is a write guard (one writer, index mode).
6. Residual recorded, not scheduled: `MinioStorage.ObjExist` answers false on a stat error (`internal/storage/minio.go:246-253`),
   so inv-198's restore can remove an image after a transient stat failure.

## Then

W6 f3: stand up `rf-chat-go` against the lab Go API, starting with `POST /api/v1/chats/:chat_id/completions`.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; every lab-data `--apply` needs an operator OK (lab
container restarts are cleared); `python3 -B` always; no host pytest over `vision_sidecar/`; check 0 RUNNING
ingestion before changing `vision_sidecar/` in the main checkout; never change or touch `ragflow_p1` or its
containers (read-only probes are fine); never push; commit reviewed work without asking.
