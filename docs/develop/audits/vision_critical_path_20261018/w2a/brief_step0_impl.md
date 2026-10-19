# Implementer brief — W2a step 0: answer-mode first slice + step-0 harness (2026-10-19)

Worktree: `/home/jo/rf/ragflow_go-w2a-step0`, branch `lab/w2a-step0` from `fee48ffde` (CodeGraph-indexed). Work and
commit only there. Never touch `/home/jo/rf/ragflow_go` (another session has uncommitted sidecar edits in it), production
(`/home/jo/rf/ragflow_p1`, `ragflow_test`, `rf-*`), or any running lab container. **Do not start, recreate or run
the step-0 container or any harness run**: the main agent runs step 0 after the Codex review. Unit/lab-image test
runs (below) are allowed.

## Hard facts (verified by the main agent this session)

- Reviewed designs you implement, in precedence order: `docs/develop/audits/vision_critical_path_20261018/w2a_design.md`
  ("Step 0 harness" items 1-8, "Variants and inputs"), `w2a/d13_bootstrap_design.md` (the "Review r1 → this version"
  section supersedes its "Change" items), `w0_design_v3.md` §2.1-2.3 (mode, DB access, loader steps 1-9) and §3.3
  (what the worker runs: the reviewed copy of `session_completion`), §7 (RC-21 recorder). Call-site table for the
  stub: `w2a/chat_calls.md` (11 rows + X1, system-message keys, parsers' expected formats).
- Inputs: `w2a/cases.json` (11 cases; per case `question`, `history`, `production_reference`, `prior_reference`
  for the follow-up, `stub.answer_shape` = `focused`, `stub.planner_mode`). Never modify it.
- Lab: MySQL `ragflow-go-stack-mysql-go-1` (db `ragflow_go`); user `golab_answer` exists, `GRANT SELECT ON
  ragflow_go.*` only (INSERT verified denied); password file `/home/jo/rf/config_go/secrets/answer-db-password`
  (0640 jo:jo), to be mounted at `/run/secrets/answer-db-password`. Never print it. Qdrant `qdrant-go:6333`; MinIO
  `ragflow-go-stack-minio-go-1`. Networks: `ragflow-go-lab_qdrant-go-private`, `ragflow-go-lab_model-egress`,
  `ragflow-go-lab_answer-rerank` (all internal); `ragflow-go-lab_answer-chat` is the paid OpenRouter route — the
  step-0 spec must never join it. Rerank host mapping `jina-reranker-m0:172.31.250.18`.
- Operator symbol maps (D13): 7 files at `/home/jo/rf/config_go/symbol_maps` (0444, dir 0555), sha256 in
  `/home/jo/rf/config_go/symbol_maps.sha256`; mounted ro at `/config/symbol_maps` in the api. Query mode never reads
  the lexicon (`canonical_query.py:581-600` passes no `symbol_domains`; `search.py:1374`); the chat path does
  (`dialog_service.py:1417` → `:1531`). `isolate()` clears the environment (`canonical_bootstrap.py:214-224`) and
  the audit hook denies reads outside its roots/`_MODE_READS` with `SideEffectDenied` (a `BaseException`).
- AST pin `test_q1e_prod.py:883-893` compares `isolate()`'s `os.environ.update` keywords with
  `harness/q1e_driver.py:1412` `ISOLATION_ENV`; mutant B26 (`harness/q1e2b_mutation_check.py:277-279`) depends on
  the `env_decisions` body. Set new env keys by subscript.
- TCM: dialog `7e44d1a3…` (lab copy, ids kept), chat model instance `1f41ff0e…` (OpenRouter qwen3-vl-235b, used for
  chat and grounding), rerank `jina-reranker-m0`. The lab has 0 `conversation` rows for the cases.
- Rebind trap: `dialog_service.py:52-57` and `vision_pipeline.py:44` bind model resolvers by name at import, so the
  stub override must sit at the step-8 `LLMBundle` endpoint check, not on the resolvers (design item 2).
- `vision_sidecar/` is bind-mounted live into lab containers from the MAIN checkout; your worktree is not mounted
  anywhere. Lab-image tests: use the README "Lab-runtime test suite" command but replace `--volumes-from
  ragflow-go-app-ingestor-1` with explicit ro mounts and `-v /home/jo/rf/ragflow_go-w2a-step0/vision_sidecar:/sidecar:ro`
  (the other mounts: `/home/jo/rf/ragflow_go/.runtime/vision/{python→/lab-python, site-packages→
  /lab-python/lib/python3.13/site-packages, assets→/lab-assets, rag-res→/lab-assets/rag/res, nltk-data→
  /lab-assets/ragflow_deps/nltk_data, hf-cache→/lab-hf}`, `vision_sidecar/vendor/conf→/lab-assets/conf`,
  `vendor/rag/prompts→/lab-assets/rag/prompts`, from your worktree where they are in-tree), `--network none`.
- Always `python3 -B` / `-B`; bytecode under `vision_sidecar/vendor` is byte drift. `python3 -B
  vision_sidecar/vendor_tool.py verify` must stay green (do not edit vendor files; if one must change, record it in
  `manifest.json` per the tool and say so).
- Rules: CodeGraph first (`codegraph callers|callees|impact|node`, vendor indexed), Serena is Go-only, grep for
  literals. **Impact analysis is your first step** for every symbol you change (`isolate`, `audit`,
  `_MODE_READS`, `LONG_LIVED_MODES`, `_CONNECT_ALLOW`, anything in `canonical_query` you reuse); report it in an
  "Impact checked" section. A new guard ⇒ list every caller it reaches. Mutation-test every pin (break the code,
  show the pin fail, restore). Shape table before pins: one pin per input cell.

## Deliverables

1. `canonical_bootstrap.py`: mode `answer` (long-lived, in `LONG_LIVED_MODES`); its reads = the DB password file +
   the D13 maps via a pure helper `_symbol_map_reads(mountinfo_text, root)` (cells in the D13 fold #4/#6); env
   `RAGFLOW_SYMBOL_MAP_PATHS` by subscript in answer mode only when mounted; DB `host:port` added to the connect
   allow list for answer mode (W0 §2.2); other modes unchanged. Rewrite `q1e_driver.py`'s `ENV_NOT_MIRRORED`
   reason text for `RAGFLOW_SYMBOL_MAP_PATHS` only (body untouched).
2. `canonical_answer.py`, first slice: `load_answer_modules` (W0 §2.3 steps 1-9 exactly, including the
   schema-divergence data descriptors, the by-file-path load of `_generation_params.py`, `settings.docStoreConn`,
   the step-8 endpoint check raising `SideEffectDenied("model_endpoint")` with an optional step-0 rewrite hook
   (design item 2), the RC-21 recorder), plus the §3.3 turn runner as a function the driver calls. Ready
   provenance includes the admitted symbol-map names + sha256. No frames/transport (W2b).
3. `harness/answer_stub.py` (design items 1, 7): OpenAI-compatible `/v1/chat/completions`, stream + non-stream,
   classify by system message per `chat_calls.md`, reply per parser; MISS → recorded + `**ERROR**` reply.
4. `harness/w2a_step0.py` (items 3, 5, 6, 8): recording stand-in in its own process (`/qdrant/*` with
   `q1e_qdrant_proxy.py`'s admit rule, `/documents/exists` via `golab_answer`, `/objects/get` from MinIO read-only),
   the override, the recorders (chat-call stacks, SQL statements, store requests, HTTP attempts), the caps (41st
   chat call, 61st HTTP attempt, 600 s → stop), `current()` bound per turn, the case loop over `cases.json`, and
   the pass-criteria evaluator writing `.txt` evidence under a given output dir.
5. `docker/compose.w2a-step0.yml`: the step-0 container exactly per design item 4 (no `answer-chat`, no
   openrouter mapping, no `*-api-key` secrets; `/config/symbol_maps` ro; answer-db-password secret; MinIO read
   credentials — find how the lab passes them and reuse that file, never copy a secret). Plus a header comment for
   the paid variant's differences; do not write the paid variant.
6. Tests: helper pins per cell; lab-image subprocess tests for `isolate("answer")` with and without the maps mount
   and for `isolate("query")` (unchanged); stub classification pins (one per `chat_calls.md` row + MISS);
   endpoint-check pins (allowed, wrong host, rewrite applied only to `1f41ff0e…`'s base). Run host pytest,
   `pyright --project vision_sidecar/pyrightconfig.lab.json`, `vendor_tool.py verify`, and the full lab-image suite
   (with the new tests added to the README list). Report every command and its result; failures as failures.

Commit in the worktree (end messages with the attribution lines the main agent uses:
`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
`Claude-Session: https://claude.ai/code/session_01A3CusTM29XFt84fBr8x3pg`). Report: commits, Impact checked,
shape table, pins + mutation results, test outputs, deviations from the designs (each with reason), open questions.
