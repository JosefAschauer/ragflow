# RC-258 and RC-251 lab ports: vendor fork `41ef6466e` and `8985087cc`; Go reasoning refusal, 2026-11-25

Register RC-258 (vendor the fork's route change) and RC-251 (vendor the fork fix and move Go's refusal in the same
deploy). Prod deployed RC-258 2026-11-24 14:00:27Z (fork `41ef6466e`, invariant 260) and RC-251 2026-11-24 21:30Z
(fork `8985087cc`, invariant 261). Branch `lab/rc251-rc258-vendor` in the worktree `/home/jo/rf/ragflow_go-rc251`:
`cea3c1d05` (vendor), `e73b8271d` (Go), `7aca9ee4c` (sol F2 pins, evidence); merge `088ac73e3`.

## Units

### RC-258 vendor (`update_41ef6466e.json`)

- `vendor_tool.py update --commit 41ef6466e`: updated `api/apps/restful_apis/bot_api.py`; new
  `api/utils/chat_request_refusals.py` and `test/unit_test/api/apps/restful_apis/test_rc258_refuse_client_tools.py`.
  Before the update the vendored `bot_api.py` equalled the fork's `22bb64331` blob and the fork's only commit on it
  since is `41ef6466e`; after it, all three are sha256-equal to `git show 41ef6466e:<path>`.
- **`chat_api.py` stays at base `22bb64331`** (the register allowed either a hunk-only port or a recorded hold):
  - the fork blob at `41ef6466e` also carries `c4ac83413` and `c3b07bc96`, which the lab holds at base (RC-216
    "Remaining, by design", RC-243 record);
  - the route module is not importable in the lab (`api.apps`); the lab's answer path is Go's `forkRefusals`, which
    refuses `tools`/`toolcall_session` on presence since the lab's RC-258 unit (`a91d58cd0`), then the sidecar's
    reviewed copy `run_turn`;
  - `RouteCopyDriftTests` pins `session_completion` of the vendored file, so its digest is unchanged. `run_turn` does
    not mirror the refusal (as recorded in `audits/rc258_client_tools_20261124/README.md`, "Not changed"): Go is the
    only path that carries a client body to the sidecar and refuses both keys first. The cost is defence in depth
    only (sol r1 Q1).
- Not vendored: the commit's docs and `scripts/verify_vision_rebase.sh` (not allowlisted).
- The Go chatbot route (`bot_completion.go:291`) refuses fork datasets in `forkGuard` (`:322-325`) and never reaches
  the sidecar; the OpenAI-compatible route is not refused on RC-258's account (operator 2026-11-24).

### RC-251 vendor (`update_8985087cc.json`)

- `vendor_tool.py update --commit 8985087cc`: updated `api/db/services/dialog_service.py`; new
  `test/unit_test/api/db/services/test_rc251_reasoning_predicate.py`. Before: the vendored blob equalled the fork's
  `395392803` (RC-244), the fork's only later commit on it is `8985087cc`; after: both sha256-equal to the fork.
- Closure (both updates): introduced 0, resolved 0, residue unchanged (11).
- `test_vendor.py`: new `RC258_COMMIT`, `RC251_COMMIT`; `PER_FILE_COMMITS` moves `dialog_service.py` (from
  `RC244_COMMIT`) and adds the four other files.
- `reasoning` reaches `async_chat`/`rag_agent` kwargs untouched: `run_turn` pops only routing keys, `llm_id` and the
  generation keys (`_generation_params.py`); Go forwards the raw body as the frame's `request`. The sidecar has no
  reasoning rule of its own.

### RC-251 Go (`internal/service/chat_fork.go`)

- The `reasoning` refusal is the fork's `reasoning_enabled`: the body key when present, else the dialog's
  `prompt_config.reasoning`; refused when `pyTruthy` and `strings.TrimSpace(fmt.Sprint(v)) != "0"`. A body
  `reasoning: "0"` is now served (it was refused while `async_chat` treated `"0"` as on, W0 v2 §6).
- Known divergence (safe direction): Python `str.strip()` also strips U+001C..U+001F, Go's `TrimSpace` does not, so
  Go refuses such a padded `"0"` that the fork treats as off.
- `go_lab_rebase_prompt.md`: the refusal list states the rule.
- **Order constraint:** the Go change must never run with the pre-`8985087cc` sidecar (a served body `"0"` would run
  `DeepResearcher` in `async_chat`). The sidecar is bind-mounted, so the merge goes first and the binary with it; a
  rollback restores the binary before or with the revert.
- Failure state: if any check failed, nothing was merged; if the recreate or verify had failed, the binary is restored
  and the merge reverted, then the three services recreated.

## Evidence

| Check | Result | File |
|---|---|---|
| `vendor_tool.py verify` | verified, 1375 files | `verify.txt` |
| `vendor_tool.py provenance --source ragflow_p1` | 1375 checked, 14 lab changes; 3 files at `41ef6466e`, 2 at `8985087cc` | `provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 104 passed, 8 skipped (baseline) | `host_pytest.txt` |
| `go-lab-test.sh ./internal/service/... ./internal/forkanswer/... -v` (final tree) | EXIT 0, 13 packages ok, 0 `--- FAIL`; 19 reasoning cells × stream/non-stream pass | `go_test.txt` |
| Mutants on the 13-cell set (before F2): M1 old body rule, M2 dialog wins, M3 no trim | 8, 10, 4 subtests fail | `mutant_m*.txt` |
| Mutants on the final 19-cell set (`7aca9ee4c`, mutated file overlaid read-only): M1 old body rule, M2 dialog wins (the old `async_chat` union), M3 no trim, M4 check disabled, M5 `"0"` comparison dropped, M6 `pyTruthy` dropped | 8, 12, 4, 14, 12, 6 subtests fail; 17 of 19 cells have a killer | `mutants_final/`, `mutants_final/matrix.md` |
| `forktest.sh` before (main checkout; 76 files) / after (worktree; 77 files) | 5 failed, 1686 passed / 5 failed, 1738 passed; failure set identical; +52 = `test_rc251_reasoning_predicate.py` (52 collected, all pass) | `forktest_before.txt`, `forktest_after.txt`, `*.failed` |
| `forktest.sh --lab-services`, the 10 `api.apps` files one by one, before and after | every file: collection error `NameError: name 'manager' is not defined` (`evaluation_api.py:25` → `chunk_api.py:312`), identical before and after | `labsvc/` |
| Sidecar lab-runtime suite (`rc144_lab_port_20261118/run_sidecar_wt.sh`, worktree) | 41 modules; per-module test counts identical to RC-244's run; only `test_q1e_window` fails (19, pre-existing); `RouteCopyDriftTests` passes | `sidecar_suite/`, `sidecar_suite_run.txt` |
| pyright (lab config), worktree | 6 errors, 10 warnings; identical to RC-244's run (modulo line numbers) | `pyright.txt` |
| Build | from the worktree at `e73b8271d` (`git diff --stat e73b8271d 088ac73e3 -- '*.go'`: only `chat_fork_test.go`, so the Go code equals the merge); `build.sh --go`, offline builder, root `build-u2adm`, output `bin-rc251`; sha256 `b2e3405f060cd5f6`; Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin --help` print usage in `ragflow-go-lab-app:local` | `deploy/build.txt`, `deploy/help-*.txt` |

Notes:

- **forktest file list** (`tests_run.txt`): the union of both updates' `tests_required` (87) minus the 10 files that
  import `api.apps` at module level (`tests_excluded_api_apps.txt`). The before run omits the new pin file
  (`tests_run_before.txt`).
- **The 5 failures** are pre-existing and environmental: `test_settings_prodbug_fixes.py` ×3 and
  `test_text_sparse_inv172.py` ×2.
- **`api.apps` files (sol r1 F1):** the README requires them under `--lab-services`. Run together they also break
  each other's collection; run one by one, each fails collection on RC-142 (the `api.apps` import order, pre-existing,
  registered), before and after alike. So RC-258's pin file cannot run in the lab harness; its route cells for
  `session_completion` would also fail by construction while `chat_api.py` is held at base. Recorded as gap G1.

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP WITH CHANGES, no code defect.
- F1 (Medium, record): the `api.apps` files of `tests_required` were not run under `--lab-services`. Applied: run per
  file, all blocked by RC-142 before and after (above, G1).
- F2 (Low): no cells for numeric `prompt_config` values, list/object body values or `0.0`/`1e21`. Applied: 6 cells
  (`7aca9ee4c`).
- Q2: Go's predicate equals `reasoning_enabled` for every JSON shape (null, bool, numbers incl. `json.Number` and the
  float64 `PromptConfig` decode, strings, lists, objects); NaN/Infinity bodies are rejected by Go's decode; no BLOCK.
- Q3: no lab code keeps the old rule; only the dated `w2d_design.md` and the register's RC-251 lab note (updated with
  this record). Impact checked with the `codegraph` CLI: `forkRefusals` ← `forkTurn` ← `ChatCompletions`.

## Deploy

2026-11-25 12:40Z.

- Preflight at 12:40:26Z (`deploy/preflight.txt`): 0 active `ingestion_task` rows (COMPLETED 142, FAILED 14,
  STOPPED 4); `task` rows below 1 are the 31 `artifact_enrichment` rows and the 3 idle `visual_graph_due` markers.
- Merge `088ac73e3` into the main checkout, then at once: the previous binary (`a5bff5a5`) backed up as
  `ragflow-go-lab/backups/ragflow_server.pre-rc251-20261125T124036`, the new binary written and renamed into
  `build/bin`, api, ingestor and admin recreated with `--no-deps --pull never --force-recreate` (started by
  12:40:45Z).
- In each container (`deploy/containers.txt`): binary `b2e3405f`, `/sidecar/manifest.json` `38395c1b1a056465`
  (= repo), `dialog_service.py` `5c306e4d` and `bot_api.py` `b2cdbf5d` (the fork blobs), 0 restarts; `vendor_tool.py
  verify` in the api container: verified, 1375 files.
- RC-251 live probe (`deploy/rc251_probe.py`, chat `966f337e`, every model call on the chat stub, nothing paid):
  - phase off (dialog `reasoning: false`): a plain stream turn, http 200, 5 stub requests (`probe_off.json`);
  - phase on (dialog `prompt_config.reasoning` set to `true` in the lab MySQL, `dialog_toggle.txt`): body
    `reasoning: "0"` stream and non-stream served, http 200, the stub's text, 5 stub requests each (equal to the
    baseline), and no request in their transcripts carries `DeepResearcher`'s first prompt (`sufficiency_check.md`,
    "information retrieval evaluation expert": 0 hits in all four runs). No positive control exists (Go refuses every
    reasoning-on turn), so the predicate itself rests on the 52 fork pins in forktest; no body key: `lab refused
    reasoning`, 0 stub requests (`probe_on.json`);
  - the dialog restored to `reasoning: false` right after (`dialog_toggle.txt`).
- RC-258 refusal re-probe (`rc258_client_tools_20261124/deploy/refusal_probe.py`): both cases code 102 `lab refused
  client_tools` (`deploy/rc258_refusal_probe.json`).
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 78, ingestor 53, admin 42 lines; 0 `byte drift|traceback|panic`,
  0 error lines; 3 `fork answer turn` lines, outcome `final`, refusals `[]`.
- Rollback: restore the backup into `build/bin` (write and rename) first, then revert the merge, then recreate the
  three services.

## Gaps

- G1: `test_rc258_refuse_client_tools.py` (and the 9 other `api.apps` files of `tests_required`) cannot collect in the
  lab harness (RC-142). RC-258's route change is covered by prod's run of the pins (109 cells, 7/7 mutants killed);
  in the lab only `bot_api.py` carries it, and no lab path imports it.
- G3: the two numeric-0 cells (`body 0`, `config 0`) have no single-point killer: number 0 is off by both guards
  (`pyTruthy` false, and `Sprint` gives `"0"`); only removing both flips them.
- Process: `test_vendor.py` was edited with a heredoc script rather than the editor tool (result verified by host
  pytest 104/8 and the sidecar suite).
- G2: the RC-251 `async_chat` follow-up retry gate (`dialog_service.py:1908`) is covered by prod's pins and the lab
  forktest run of them, not by a live lab turn.
