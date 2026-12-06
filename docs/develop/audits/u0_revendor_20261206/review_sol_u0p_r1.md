# Review: U0-P re-pins, `a5dd3cb07` (r1)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, read-only; findings verified by the invoking
reviewer agent against the code (each EVIDENCE below re-read). Scope: `git show a5dd3cb07` on `e7dde84b8`,
worktree `/home/jo/rf/ragflow_go-u0`. No sidecar test module was run; outcomes are the record's.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `canonical_answer.run_turn` | `codegraph callers` / `codegraph impact` | callers `run_turn_sync` (:708), `AnswerWorker.handle` (:350/371); impact adds `main` (:1023). No other reader. |
| `BoundaryError("client_tools")` -> `_boundary_values` -> `answer_boundary` -> `cq.boundary_code` | CodeGraph + read | `boundary_code` accepts any `[a-z_]{1,64}` code; Go's `forkanswer/contract.go:181,214` requires only a non-empty `code` (no allowlist). `client_tools` is already Go's `RefuseClientTools` (`laberror.go:79`) with a reason in `refusalReasons`; Go refuses before dispatch (`chat_fork.go:355-361`, cells `chat_fork_test.go:544-551`). |
| `api.utils.chat_request_refusals.refused_client_chat_keys` | grep (literal) + read | vendored; imports nothing; `api/utils/__init__.py` imports only `importlib`. Lazy import in `run_turn` (:580) resolves under the vendored `api` package already origin-checked by `ANSWER_MODULES`; does not import `api.apps` (guard at :308 unaffected). |
| `test_vendor` constants (`*_COMMIT`, `PER_FILE_COMMITS`) | grep (literal) | no executable user outside `test_vendor.py`; only dated audits mention the names. |
| abstain `Conn.index_exist_strict` | read | `export_run` -> `ca.abstain` -> vendored loader probe. |

## Answers to the brief's questions

1(a). Correct mirror. Fork `session_completion` (`chat_api.py:1703-1706`) refuses `tools`/`toolcall_session` first,
before `_normalize_completion_messages` and the history flags; `run_turn` raises after its own non-dict `request`
check (the fork's predicate returns `[]` for a non-dict, so ordering is equivalent) and before `pass_all_history`,
`no_store_history`, `chat_model_override`. Of the nine pinned route digests only `session_completion` (the 4 RC-258
lines, nothing else: AST diff old vs new) and `_default_sse_idle_timeout` (docstring only) moved. Verified clean.
1(b). Correct. Vendored `qdrant_conn.search` probes via `_collection_exists_strict` (`qdrant_conn.py:1624-1626`),
`index_exist` alone swallows; the new id asserts the fork's raise. Keeping the old id for the relation-scroll half is
right (still a swallow site, `search.py:849-851`). See F3 for the gate bookkeeping.
2. Exact. Script check: 16 `LAB_CHANGES` entries equal the manifest's `lab_change` set, `fork_sha256` and `register`
(0 mismatches); manifest has 1452 files, 0 entries off `source_head` = `de13f98db` = `BASE_COMMIT`; `PER_FILE_COMMITS = {}`
matches. Test-method names identical before/after (77). Removed constants have no remaining users.
3. Yes. Double records `index_exist_strict` under its own name; `probe_failure` cell asserts no `result`, the
`ConnectionError`, `runtime_failure:ConnectionError:` code, and calls == the probe only (no search).
4. Correctly argued against DESIGN §3's precondition (`:986` cannot run on `u0/revendor`: `get_vision_state`
slot). Supporting evidence holds: the four verdict functions plus `is_artifact_heading_prefix_enabled_for_doc` are
byte-identical old vs new; `common/constants.py` digest unchanged, only `vision_rag.py` moved. Carry-forward gaps: F3, F4.
5. See F1, F2.

## Findings

### F1
- UNIT: U0-P line references
- SEVERITY: Low. VERIFIED.
- VERDICT: stale references left behind; the record's §3 claim that the copy's references "now name the U0 lines" is only partly true.
- REASON: the commit re-pointed some `chat_api.py` references but not their neighbours, and left references in files it touched.
- EVIDENCE (current -> at `de13f98db`):
  - `canonical_answer.py:491` `chat_api.py:109` -> `:110`; `:519` `:156` -> `:160`; `:535` `:1682-1683` -> `:1737-1738`;
    `:609` `:1698-1707` (now the decorator) -> `:1749-1762`; `:650` `:1824, :1855` -> `:1878, :1909`; `:775` `:1833-1841` -> `:1888-1892`.
  - `ANSWER.md:99` `chat_api.py:178-237` -> `:182-232`; `:106` `:1824`, `:1855` -> `:1878`, `:1909`; `:110` `:110-144` -> `:111-148`.
  - `QUERY.md:135` `dataset_api_service.py:1797-2019` -> `:2122-2344` (the commit re-pointed the same range in `fork_embedding_check.py` and its test).
  - `test_canonical_query.py:1277` (the test the commit split) `search.py:708-710` -> `:849-851`.
  - `test_vendor.py:164` closure-residue comment "violations the fork carries at 22bb643" -> base is now `de13f98db`.
  - Out of the diff, same drift (U0-B): `CANONICAL.md:353` `task_executor.py:1062-1079`, `:357` `task_handler.py:865-867` (Codex: now `:1168`, `:949`; not re-verified line by line).
- SCOPE: comments/docstrings and the two contract docs only; no code or digest.

### F2
- UNIT: U0-P answer worker comment (pre-existing wording)
- SEVERITY: Low. VERIFIED.
- VERDICT: the re-pointed comment names the wrong handler.
- REASON: `canonical_answer.py:390-391` says the route's outer `try` answers `pop_generation_config` failures with `server_error_response (chat_api.py:1925-1926)`, but the fork calls `pop_generation_config` at `chat_api.py:1722`, before the `try` at `:1724`. The fork's answer is still `server_error_response`, through the app-wide `app.errorhandler(Exception)(server_error_response)` (`api/apps/__init__.py:70`), so behaviour is right and only the pointer is wrong. Same in `ANSWER.md:164` ("inside the route's outer `try`"). Pre-existing (old: pop `:1712`, try `:1714`); not a regression.
- EVIDENCE: `vendor/api/apps/restful_apis/chat_api.py:1722,1724`; `vendor/api/apps/__init__.py:70`.
- SCOPE: the comment and `ANSWER.md:164`.

### F3
- UNIT: U0-P -> U0-X gate bookkeeping
- SEVERITY: Low. VERIFIED.
- VERDICT: two class-(b) ids stay red on `u0/revendor` without an amendment the gate reads.
- REASON: DESIGN §5 says a class-(b) re-pin "must pass on `u0/revendor`" and (d) unexplained = stop. (1) `test_enrichment_golden_sources_are_the_vendored_files` is a §3 (b) row deferred only in `u0p_record.md` §4. (2) `u4_design.md` §1.4 S-QRY (prc267 worktree, `b254a7e9f`) rules `test_backend_failure_at_a_swallow_site_stays_fork_behaviour` (b) as a whole id; after the split that id is red only on its vision half (class (a)), and the (b) half lives under the new id. Neither DESIGN §3/§5 nor the S-QRY row says so.
- EVIDENCE: `DESIGN.md:172,177,211-215`; `u0p_record.md` §1 RC-464 row and §4; `prc267_go_plan_20261205/u4_design.md` §1.4 S-QRY row; `u4_implementation.md` §8.
- SCOPE: DESIGN §3 rows (enrichment: deferred to the `prc267/go` rebase; RC-464: new id (b), old id (a) S-QRY) or the U0-X record's class list; no code.

### F4
- UNIT: U0-P record §4 carry-forward
- SEVERITY: Low. VERIFIED.
- VERDICT: the binding is cited to a handover item that does not carry it, and one count is loose.
- REASON: §4 says the `:986`-then-refresh step is "binding on the `prc267/go` rebase onto U0 (handover item 6)"; `handover_20261206k_lab_next.md:56` item 6 only says "Rebase `prc267/go` onto U0, as in 06j item 5" (the enrichment condition is at `:34`, under U0-P). The next handover/ledger must name it under the rebase step, with the abstain-double binding of §6. Also "all 17 subtests error": the golden has 16 cases (16 subtests) and the 17th error is the opt-out probe outside the loop (`test_canonical_plan.py:1012-1016`).
- EVIDENCE: `docs/develop/audits/handover_20261206k_lab_next.md:34,56` (main checkout `1b4b3f75f`); `testdata/plan_enrichment_golden.json` 16 cases.
- SCOPE: `u0p_record.md` §4 wording and the next handover/ledger entry.

### F5
- UNIT: U0-P RouteCopy pin coverage
- SEVERITY: Low. VERIFIED.
- VERDICT: the record's "at the fork's position" is not pinned.
- REASON: the new cells send `tools: []` / `toolcall_session: null` alone. A mutant moving the check after the `pass_all`/`no_store`/`llm_id` refusals still passes every cell. Go refuses all of these first, so it only changes which code a worker reports; optional.
- EVIDENCE: `test_canonical_answer.py:748-751,853-858`.
- SCOPE: one extra cell (e.g. `{"tools": [], "pass_all_history": "on"}` -> `client_tools`) in `RunTurnTests`.

## Verified clean
- RC-258 mirror: predicate, position, boundary code, Go reader, import boundary (1a above).
- `test_vendor` regenerated from the manifest exactly; constants removal complete.
- Embedding golden: source digest only; `CopyDriftTests` digest of `check_embedding` unchanged (record).
- `q1e_prod` usage line `llm_service.py:421` holds the same text.
- Abstain double and strict-failure cell match DESIGN §3.
- `vendor_tool.py verify` passes (1452 files, Codex run).

## Verdict
APPROVE WITH CHANGES (F1, F3, F4 docs/record; F2, F5 optional; no behaviour change hidden by any re-pin).
