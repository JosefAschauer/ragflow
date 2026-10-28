# Handover: 3b designs reviewed, implementations next (written 2026-10-28)

Supersedes `handover_r36_3b_rest.md`.

## Hard facts (verified 2026-10-28)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, HEAD after this file's commit; nothing pushed.
- **Deployed in the lab:** the r35 3b binary (07:42 UTC) and F-Q-10 (`35b9b1c09`, binary + sidecar, 08:12 UTC;
  smoke reranked top 0.8947/0.8406/0.8359, log scan 0). Backups `ragflow-go-lab/backups/ragflow_go_20261028_pre_*`,
  binaries `build/bin/ragflow_server.{52390,acac8}.bak`. Ledger: two entries under "Checkpoint 2026-10-27".
- **Merged, not deployed:** slice 5 (`220e27883`, Go-only: the index gateway refuses a stamped TOC). Goes live with
  the next binary (`build.sh --go` on `build-rc2` in the builder, help per mode inside `ragflow-go-lab-app:local` —
  the host glibc cannot run it — then copy into `build/bin` and recreate api/admin/ingestor).
- Register RC-35 (fork comment "request order" vs PK order) added.
- All 3b worktrees removed; branches `slice/{inv198,a2,ft1,inv179,ft2,fq10,tocstamp}` kept.
- Runners: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 <pkgs>` (a new
  worktree needs empty `.cache/`, `bin/`, `internal/binding/cpp/cmake-build-release/` and a
  `ragflow_deps/cl100k_base.tiktoken` file as mount targets); sidecar modules
  `revendor_r35/suite_run.sh <worktree> <modules>`; pyright in a worktree needs `.runtime` symlinked for the run.
- Concurrent Codex runs collide on `/tmp/ragflow-go-review.patch`: brief reviewers to use session-unique paths.

## State of the slices (`r35_3b/`)

| slice | state | next |
|---|---|---|
| F-SET-4a (fork-profile embedding availability + update `tenant_embd_id` via the fork's resolver) | design r1+r2 done (`fset4a_builtin_design.md`, SHIP WITH FIXES, amended) | implement (TIER regular diff review) |
| inv-199a (silence bound, `bound`/`alive` frames) | design r2 **DO NOT SHIP as written**, cap reached (`inv199a_design.md`, status section) | operator: third pass on F1-F5 or proceed with gaps |
| inv-199b (persist on cut) | not started | own enumeration after 199a |
| F-SET-4 (fork check in the sidecar: check route + PUT guard) | design r1 DO NOT SHIP; v2 inputs recorded (`fset4_design.md` status) | measure the fork sampler on TCM first (read-only), then v2 |
| Form slice | **scope changed**: the lab `web/` carries the fork's `go/` settings variant, which has no vision section (the fork's `python/` has 24 vision fields) | operator decision |
| Residual: `MinioStorage.ObjExist` false on a stat error | recorded, not scheduled | — |

## Operator decisions pending

1. Form slice: port the fork's vision-settings section as its own item, park it (knobs API-only), or after W6 f3.
2. Order: F-SET-4a → inv-199a → F-SET-4 v2 (proposed; handover r36 had F-SET-4 first).
3. inv-199a after the review cap: third amendment pass on F1-F5, or proceed with recorded gaps.
4. D6 reading in inv-199a: stream turns have no total cap (a turn that keeps reporting runs indefinitely, as in the
   fork). Confirm.
5. F-SET-4a create path: assumption (b) — create keeps storing the resolved tenant_model id instead of the fork's
   sentinel `0`. Confirm.
6. F-SET-4: a read-only timing/RSS measurement of the fork sampler on TCM, and later a second jina-v4 tenant_model
   on a throwaway dataset for acceptance (lab data).

## Then

W6 f3: stand up `rf-chat-go` against the lab Go API, starting with `POST /api/v1/chats/:chat_id/completions`.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; every lab-data `--apply` needs an operator OK (lab
container restarts are cleared); `python3 -B` always; no host pytest over `vision_sidecar/`; check 0 RUNNING
ingestion before changing `vision_sidecar/` in the main checkout; deploy sidecar + binary together when a frame
contract changes; never change or touch `ragflow_p1` or its containers (read-only probes are fine); never push;
commit reviewed work without asking.
