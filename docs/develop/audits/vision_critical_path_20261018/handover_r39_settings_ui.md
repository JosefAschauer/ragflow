# Handover: the fork settings UI design, then F-SET-4 v2 and inv-199b (written 2026-10-28)

Supersedes `handover_r38_3b_impl.md`.

## Hard facts (verified 2026-10-28)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to the
  production bug register on the same branch (`docs/develop/production_bug_register.md`): `git diff` it before staging,
  never stage it with your work.
- **Deployed in the lab:** inv-199a (merge `2cd50cdcd`, binary sha256 `660a637d…`, 11:09 UTC; ledger entry "inv-199a
  deployed"; record `r35_3b/inv199a_impl.md`), on top of F-Q-10, slice 5 and F-SET-4a. Backup
  `ragflow-go-lab/backups/ragflow_go_20261028_pre_inv199a.sql.gz`, previous binary `build/bin/ragflow_server.9aa4f.bak`.
  Live: stub dialog `4fd968f6…` stream and non-stream turns `outcome final`.
- New answer config keys: `fork_sidecar.answer.timeout` 3600 s (outer cap until the worker's `bound`/`draining`),
  `queue_timeout` 900 s, `drain_timeout` 120 s. Contract: `vision_sidecar/ANSWER.md` "Liveness frames"; invariant L37.
- Worktree `/home/jo/rf/ragflow_go-inv199a` (branch `lab/inv199a`, merged) may be removed.
- Build/test/deploy recipe unchanged from r38 (build from a worktree on `build-rc2`, help per mode in the app image,
  merge then recreate at once when the sidecar changes; smoke `revendor_r34_step3a/datastep/smoke.sh <since>`). The lab
  MySQL root password is `$MYSQL_ROOT_PASSWORD_FILE` inside `ragflow-go-stack-mysql-go-1` (pass it as `MYSQL_PWD`).
- A live fork chat acceptance without a paid call: `POST /api/v1/chat/completions` with
  `{"chat_id":"4fd968f6552d4a44b20d842b8af51aa1","question":"How is a major scale built?","stream":…}` under the
  tcm-copy token (as `smoke.sh` reads it), from inside `ragflow-go-app-api-1`.

## Next slices (`r35_3b/`)

1. **Fork settings UI (D24)**: a design, TIER complex, from `ui_settings_enumeration.md` (+ review amendments): the
   fork's `python/` settings variant for fork-profile datasets (variant chosen by the detail GET's `fork_profile`; a
   qdrant dataset without a profile row → `errNoForkProfile`), the fork create dialog, the document dialogs, the
   list/chat readers; backend gaps: `vision_retrieval` model type in `/models` (`entity/types.go`), the visual-graph
   "Build now" route, `fork_profile`/`enable_vision_rag` on the dataset list, symbol maps / corpus coverage routes.
   Frontend rules `web/AGENTS.md`; wiring suite on wire-crossing slices.
2. **F-SET-4 v2**: `fset4_design.md` (status + measurement sections); memory on the single 3 GiB query worker is the
   constraint; option "Go samples natively, the worker only encodes".
3. **inv-199b** (persist the partial answer on a silence cut; needs an in-turn cancel channel in the worker): its own
   enumeration first. Recorded inv-199a deviations to revisit there: no persist on a cut, no 2 s incremental persist,
   a client-side stall reported as `silent`.

## Then

W6 f3: stand up `rf-chat-go` against the lab Go API, starting with `POST /api/v1/chats/:chat_id/completions`.

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine); never push; commit reviewed work without
asking.
