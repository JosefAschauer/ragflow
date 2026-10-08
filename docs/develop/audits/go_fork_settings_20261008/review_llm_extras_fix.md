# Review: llm_extras admission narrowed to the fork's run gates (214e36c71)

Scope: `git show 214e36c71` (vision_sidecar/canonical.py, vision_sidecar/test_canonical_plan.py,
vision_sidecar/CANONICAL.md). Read-only review, 2026-10-08. Findings are written as they are verified.

## Checked and clean (in progress)

- Copy fidelity: `canonical.py:169-178` is line-for-line the body of
  `vendor/common/metadata_utils.py:627-632` (`document_value is False` identity test, KB key-presence
  test, `bool()` coercions). The truth-table pin (`test_canonical_plan.py:249-257`) covers `0` vs `False`,
  missing key, non-dict KB (`None`) and `{}`, which are the branches that differ.
- Gate fidelity: `requests_model_capability` (`canonical.py:181-190`) reads the same keys from the same
  dicts as `vendor/rag/svr/task_executor_refactor/chunk_service.py:199-215` (auto_keywords and
  auto_questions from the task config, metadata toggle + `metadata`/`built_in_metadata` from the task
  config, `tag_kb_ids` from the dataset config). The legacy executor uses the identical gates
  (`vendor/rag/svr/task_executor.py:1817, 1853, 1888, 1982`).
- Which config the fork reads: `TaskContext.parser_config` is `task["parser_config"]`
  (`task_context.py:348-356`), and the task row selects `Document.parser_config` and
  `Knowledgebase.parser_config AS kb_parser_config` (`api/db/services/task_service.py:248, 260`) with no
  merge anywhere in the executor. Dropping the KB-level auto_keywords/auto_questions/metadata keys from
  the check matches the fork.
- Lab inputs: `internal/ingestion/forkrun/runner.go:229-238` passes the document's
  `fork_document_config` row wholesale (replace, not merge) or, when absent, the dataset profile's
  parser_config as `parser_config`, and the dataset profile's config as `kb_parser_config`. The same two
  maps go to the plan request (`runner.go:241`, `planRequest` 556-570) and to every range's task
  (`forkTask` 574-584, call at 291), and canonical mode reads them from that task (`canonical.py:141`),
  so admission and the vendored executor evaluate the same dicts.
- No other model call keyed on these settings in the parse path the lab runs: the only vendored readers of
  `enable_metadata`/`metadata`/`built_in_metadata`/`auto_*`/`tag_kb_ids` outside API code are the two
  executors' gates above and their callees (`chunk_post_processor.py:119, 160, 191-207, 286, 320`);
  `rag/app/tag.py` reads `tag_kb_ids` only at query time. Canonical mode still denies `executor.LLMBundle`
  and the ORM (`canonical_bootstrap.py:270-298`); index mode receives finished chunks and takes a chat
  model only for TOC (`canonical_index.py:86-104`).
- Go applier: fork-profile results never set `AutoMetadataEnabled` (`internal/ingestion/service/fork_document.go:235`),
  so `doc_state.go:73` does not apply built-in fields for a newly admitted `built_in_metadata`-only document,
  matching the fork, which skips `apply_built_in_metadata` behind the same gate (`chunk_service.py:209-211`).

## Findings

| # | Severity | File:Line | Claim | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `vision_sidecar/canonical_plan.py:397` | The plan caller's comment still reads "through canonical mode's stricter shared check". The commit made the shared check exactly the fork's gate, so the comment now contradicts the code and the CANONICAL.md row the commit rewrote (AGENTS.md: drop stale comments). | Reword to "chunk_service.py:199-215, through canonical mode's shared check (the fork's exact gates)." | VERIFIED |
| 2 | Low | `vision_sidecar/test_canonical_plan.py:445-458` | The task-vs-dataset split is only half pinned. The only dataset-side `llm_extras` case is `tag_kb_ids` refused. Nothing asserts that a dataset-only `auto_keywords`/`auto_questions`, a dataset-only `enable_metadata` + schema, or a task-only `tag_kb_ids` is admitted. Codex ran in-memory mutations in the lab container: putting the KB-only auto settings back into the predicate survived the suite, and so did putting the KB-only schema back. M1 ("superset restored") fails only because the full superset also trips the schema-alone case. | Add to `test_refusal_predicates`: `kb_parser_config={"auto_keywords": 3}` -> `[]`; `kb_parser_config={"auto_questions": 2}` -> `[]`; `kb_parser_config={"enable_metadata": True} \| schema` with a bare `pc` -> `[]`; `parser_config=pc \| {"tag_kb_ids": ["tags"]}` -> `[]`. | VERIFIED (code read; mutation survival reported by Codex) |
| 3 | Low | `vision_sidecar/test_canonical.py:45-66`; `vision_sidecar/test_canonical_plan.py:233` | Canonical mode (`read_request`, the second caller) has no case for the narrowed behaviour: the unit tier tests only the refusals (`auto_keywords`, dataset `tag_kb_ids`). Every new case, including the truth-table pin, sits in `ForkPlanTests`, which is `skipUnless(LAB_RUNTIME)`. Outside the lab runtime nothing shows that canonical mode admits a schema-only document or refuses one with `enable_metadata: true`. | Add two `read_request` cases to `test_canonical.py`: a schema-only `parser_config` is accepted, and the same with `enable_metadata: True` raises `unsupported_model_capability`. The copy pin has to stay in the lab tier because it imports the vendored fork. | VERIFIED |

## Context (outside the diff, answers the replace-vs-merge question)

- The Go runner replaces rather than merges. `runner.go:229-232` takes `docConfig.ParserConfig` wholesale.
  `internal/entity/fork_profile.go:28-29` describes the row as "overrides, merged over the dataset's as the
  fork does". The fork itself neither merges nor applies overrides: the document row is a full snapshot that
  the executor reads directly. The entity comment is therefore wrong on both counts. That predates this commit.
- No Go code writes `fork_document_config`. The only references are the read (`dao/fork_profile.go:78`,
  `forkrun/store.go:30`), the deletes, the model registration and the test helpers. `docConfig` is therefore
  always nil today, and every lab plan and task request carries the same dict as both `parser_config` and
  `kb_parser_config`. Two consequences:
  - The predicate's task-vs-dataset split matches the fork but is not exercised in the lab. The only
    observable change is that a document with a schema (or built-in fields) and the toggle off is now
    admitted.
  - When a writer lands it has to store full snapshots, as the fork does. Partial overrides would make the
    executor and this check skip a dataset-level `auto_keywords` together: consistent with each other, but
    not fork parity.

## Validation notes

- Codex ran the two touched tests in `ragflow-go-app-ingestor-1` (`/lab-python`) and both passed.
  Its wider run of 66 tests reported 2 errors, from a read-only `/root/.crawl4ai` and Numba's
  "no locator available" cache failure. Both are side effects of its read-only sandbox and unrelated to the
  diff. The invoker's lab run of the full suite (247 OK, 1 skip) was not repeated here.
- `git status --short` after Codex finished shows only this report as new; the tree was left alone.

## Verdict

SHIP WITH FIXES. The predicate and the copied toggle are exactly the fork's gates on both executors.
They read the same configs the fork reads, and no other vendored stage the lab runs calls a model on
these keys. The fixes are a stale comment and missing pin cases (findings 1-3); none of them changes
behaviour.
