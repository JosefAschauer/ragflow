# Review r2 (final round): revendor_r34_plan.md v2

Reviewer: codex-code-reviewer agent, TIER complex, 2026-10-25. Read-only. Findings appended as verified.

## Findings

Reviewer: codex gpt-6-astra (profile: default), output
`/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/codex_revendor_r34_r2.out`.
Codex findings R2-1..R2-6 re-verified by the agent; R2-7..R2-9 and the scratch pin runs are the agent's own.

### R2-1 High — `record_lab_changes` returns the manifest, it writes nothing (VERIFIED)
Plan :83-86, :110, :123. `vendor_tool.py:277-298` deep-copies the manifest, verifies and returns it; the prior
use writes it itself (`test_q1e3_prodbug.py:762-765`). Followed literally, step 1 leaves `vision_pipeline.py`
drifted from `manifest.json`: `verify` fails, and so does every worker start (R2-7).
Fix: the one-off writes `vendor_tool.render_manifest(new)` to `manifest.json` (as `replace_file` does), then runs
`verify`; correct :123 ("written by `update` and `record_lab_changes`"). Give the `plan` key a value
(`set(info) == {"reason", "register", "plan"}` is required): this plan's path.

### R2-2 Medium — step 1 names the wrong `test_vendor.py` pin (VERIFIED)
Plan :85-86. `LAB_CHANGES` pins `(fork_sha256, register)` per file (`test_vendor.py:38-118`), not the vendored digest,
and asserts the vendored sha256 differs from the fork digest. `record_lab_changes` keeps the existing
`fork_sha256` (`80d86769…`, `vendor_tool.py:291`), which is right for this record. What changes is the register list.
Fix: keep the digest and the file set; change the expected registers of `api/db/services/vision_pipeline.py` to
`["RC-24", "RC-25", "RC-29"]`.

### R2-3 High — step 1's acceptance cannot run "on the deployed api ... on the TCM stub dialog" (VERIFIED)
Plan :94-99. There is no TCM stub dialog on the deployed api. The only deployed stub dialog is the music throwaway
`4fd968f6…` on `chat-stub:18090`, which is strict (a body without a fixture answers HTTP 500), and with a chat-only
stub and an empty tenant `img2txt_id`, `_resolve_grounder_model` returns None, so the turn takes the text-only path
and never builds image specs (`s3d_evidence.md:48-56`). S3b's free TCM run is a one-off container with the endpoint
rewrite to the loopback `answer_stub` (`s3b/compose.record.yml`, `docker/compose.w2a-step0.yml`). In the deployed
worker, fork stdout and stderr go to `/dev/null` (`canonical_answer.py:852-855`), so the "skipped image load
failure" and spec lines that S3b read are not available from api logs.
Fix: run the behavioural acceptance (the 4 keys absent, `kind=stored` for `4dcff8ae`, `kind=page` for the PDFs, no
lookup warning) in the S3b step-0 harness against the step-1 tree, which is the only free path that reaches the
grounder. For the deployed api, use the separate check in R2-4 plus the retrieval smoke. A live TCM turn on the
deployed api is the operator's paid option.

### R2-4 Medium — `manifest_sha256` provenance is not observable on the deployed api (VERIFIED)
Plan :93, :116. The ready frame carries `provenance` (`canonical_answer.py:877-879`) and Go decodes it
(`internal/forkquery/worker/process.go:45`), but the pool's "fork worker ready" log has worker, slot,
import_seconds, rss_bytes and masked only (`internal/forkquery/worker/pool.go:212-218`).
Fix (no code needed): every worker runs `vendor_tool.verify` against `manifest.json` at activation
(`lab_imports.py:37-38`), so "fork worker ready" lines for every pool (validate, admit, query, answer) timestamped
after the recreate, with no `byte drift` in the logs, show that the workers loaded the new tree and that it matched
the manifest. Drop the `manifest_sha256` comparison, or add a provenance log field as its own reviewed change.

### R2-5 Medium — the closure statement and one `test_vendor` pin are off (VERIFIED)
Plan :55-56, :111. At the target the static closure has 2 missing local imports (`layout_recognizer.py:
deepdoc.vision.dla_cli`, `chat_model.py: rag.svr.jina_server`; `document_service.py`'s `mind_map_extractor` is gone),
against 3 today. `test_vendor.py:31-32` asserts `static_dependency_complete` False and `3 ==
len(missing_local_imports)`: the count pin fails after step 3. The 2 are pre-existing, not new.
Fix: correct the plan's statement ("no new missing imports; 3 -> 2"), and add `test_vendor.py:32` to step 3's test
updates (the count depends on the kept `document_service.py` hunks; re-measure after the re-apply).

### R2-6 Medium — rollback does not cover a failure before the batch commit (VERIFIED)
Plan :118-119. `update` writes blob by blob on the live mount, then the manifest (`vendor_tool.py:263-273`). A
failure midway leaves a mixed tree that no `git revert` covers.
Fix: see R2-7 (do the batch off the live mount); otherwise, rollback before the commit =
`git checkout -- vision_sidecar/` plus removal of the new untracked paths (`git clean` limited to the 48 named
paths), then `verify` and the recreates.

### R2-7 Medium — the by-hand windows break live workers (VERIFIED mechanism)
Plan :79-93, :107-119 (new in v2 for step 1; present for step 3 since v1). Every worker verifies the vendor tree against the manifest
when it starts (`lab_imports.py:37-38`), and the pool replaces retiring or failed workers on its own (`pool.go`,
restart with backoff). Between the blob write and the manifest write (step 1), and through all of step 3 (update,
re-applied hunks, `record_lab_changes`, test edits), any replacement worker in api or ingestor fails with byte
drift. Worse, a worker that starts after `update` but before the re-apply loads fork code without the kept lab
hunks. The plan guards only against new ingestion tasks.
Fix: do steps 1 and 3 on a branch in a separate worktree (`/home/jo/rf/ragflow_go-<topic>`, `codegraph init`), run
`verify`, the pins and the lab-image suite there (the suite can mount the worktree's `vision_sidecar` as `/sidecar`),
commit, then bring it into the main checkout in one `git merge` (fast-forward) and recreate api, admin (and the
ingestor for step 3) right after. That also gives the rollback point (revert the merge) and removes R2-6.

### R2-8 Low — the scratch pin runs need the inert environment; both are real (VERIFIED by execution)
Plan :87-91. The vendored fork tests do not import without a service configuration (`common/config_utils.py` OSError
on `conf/service_conf.yaml`). With the `test_vendored_inv171.py` environment (`RAGFLOW_CONFIG` = inert yaml,
`RAG_PROJECT_BASE=/lab-assets`, `NLTK_DATA`, `-B`, `-p no:cacheprovider`) in the lab image, `--network none`, on a
scratch copy of the vendor:
- step-1 tree (vendor + `45395f75a` `vision_pipeline.py` + the two pin files): `test_vision_page_image_docs_inv205.py`
  (12) and
  `test/unit_test/api/db/services/test_llm_setting_penalties_round3.py::test_dialog_generation_config_honours_a_stored_disabled_flag`
  -> **13 passed**;
- current vendor + the same two pin files: **13 failed**. So both bite; the inv-205 pin fails on the current tree
  without a hand-made mutant.
- Regression check on the step-1 tree: `test_dialog_service_prompt_sanitization`, `test_mixed_evidence_grounding`,
  `test_group_grounder_specs`, `test_dialog_service_final_answer`, `test_grounding_table_glue`,
  `test_vision_toggles`: 413 passed, 2 failed, identical on the current tree (the 2 `test_vision_toggles`
  frontend-wiring cells read web files absent from the vendor; pre-existing).
Fix: name the environment and the test id in step 1 (or run them via a `test_vendored_inv171`-style wrapper).

### R2-9 Low — the step-1 record's meaning
Plan :84-85. After step 1 the file equals a fork commit (`45395f75a`, blob `70d176c4…` = the target's blob), but
the record keeps the fork digest `80d86769…` from before RC-24/25. It passes the tests and step 3 erases it. Name
`45395f75a` in `reason` (the plan does) so the record says where the bytes came from.

## R1 dispositions
| R1 | v2 | Status |
|---|---|---|
| F1 mechanism | :23-30, :79-86, :107-110 | Resolved in substance; R2-1 (manifest write) and R2-2 (pin) are new errors in the by-hand step |
| F2 48 files | :45-49, :103, :109 | Resolved; closure wording is off by one count (R2-5) |
| F3 batching | :50-54, :107 | Resolved (one batch, verified per invariant by pins) |
| F4 44 records | :37-44, :101-102, :111 | Resolved; the two `fork_sha256` tests need a new baseline, not just an edit |
| F5 copies / route fixes | :63-67, :104-105, :111 | Resolved as plan items |
| F6 acceptance | :94-99 | Assertions right; where they run is not executable (R2-3, R2-4) |
| F7 restart / preflight | :68-73, :116 | Resolved. `ingestion_task.status` is the right table and column; it returns COMPLETED 112 / FAILED 8 / STOPPED 2 now |
| F8 committed revisions | :17-21 | Resolved |
| F9 rollback | :81, :107, :118-119 | Partial (R2-6, R2-7) |
| F10 inv-195 pin | :90-91 | Resolved; the test id is real and runs (R2-8) |

## Answers to the round-2 questions
- (a) `record_lab_changes` keeps `fork_sha256` `80d86769…` for `vision_pipeline.py` (`vendor_tool.py:291`) and
  returns the manifest without writing it. In `test_vendor.py` only `LAB_CHANGES["api/db/services/vision_pipeline.py"]`
  changes, and only its register list. The two `fork_sha256` tests (`test_prodbug_evidence_text.py:146`,
  `test_prodbug_qdrant_fork.py:29`) are untouched by step 1. They break at step 3, when `update` drops those
  records.
- (b) Yes. Simulated on `git ls-tree 8d064d14a` against the vendor bytes: the 20 identical files match, so they need
  no `--path`. After step 1, `vision_pipeline.py` equals the target blob (`70d176c4…` at both `45395f75a` and
  `8d064d14a`), and keeping it in `--path` is harmless. There are 0 dirty entries, 0 deletions and 0 executable
  modes. The precondition passes, and the 20 records are erased with the rest.
- (c) Yes: `test/unit_test/api/db/services/test_llm_setting_penalties_round3.py::test_dialog_generation_config_honours_a_stored_disabled_flag`.
  It passes on the step-1 tree and fails on the current one (R2-8).
- (d) New in v2: R2-1, R2-2, R2-3 (deployed-stub premise), R2-4 (provenance observable), and the step-1 drift
  window (R2-7).

## Remaining risk
| Item | Regression or pre-existing |
|---|---|
| R2-1, R2-2: a step-1 verify/test failure if followed literally | Regression introduced by the v2 text. Caught by `verify` and `test_vendor` before any restart, so no runtime harm if the gates are run |
| R2-3, R2-4: the inv-205 effect is not observed on the deployed api without a paid turn | Pre-existing harness limitation (S3d F5). The plan's claim is new |
| R2-5: the missing-import count pin | Pre-existing unresolved imports. The pin breaks only because of the batch |
| R2-6, R2-7: live-mount drift windows and pre-commit rollback | Pre-existing exposure of the in-place method. Step 1 by hand adds a new window |
| Route-only fork fixes (inv-197/198/202) still absent from the lab | Pre-existing; recorded gaps after step 2 |
| `canonical_answer` route copies (`session_completion`, `server_error_response`) | Pre-existing drift, surfaced by the batch; step 2 must port it |

## Verdict
**Ready after fixes.** The batch strategy and the tool preconditions hold, and both pins bite. Before execution,
the plan text needs four changes: write the manifest after `record_lab_changes` (R2-1); fix the `test_vendor` pin to
the register list (R2-2); run step 1's behavioural acceptance in the S3b harness and observe the deployed api by
worker ready plus verify (R2-3, R2-4); and do the changes off the live mount and merge them in one step (R2-7,
which also covers R2-6). R2-5 and R2-8 are wording. This was round 2 of 2: the operator decides between applying
these fixes without another review round and continuing.
