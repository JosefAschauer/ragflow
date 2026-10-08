# Gate F slice F-a fixes — review (commit 5bc8afa18, 2026-10-08)

Reviewer: codex gpt-6.1-sol (profile: default). Every Codex finding was re-verified against the code by the Claude
reviewer agent, which also added findings 3 and 4. Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/codex_fa_fix.out`.
`git status --short` was identical before and after the Codex run: Codex changed no files.

Scope: `git show 5bc8afa18`: `vision_sidecar/harness/gen_fork_settings_golden.py` (rewritten),
`vision_sidecar/test_fork_settings_golden.py`, `vision_sidecar/testdata/fork_settings_golden.json` (regenerated),
`docs/develop/audits/fork_defects_for_production.md` (F-SET-14), `gate_f_plan_v2_3.md` (F-SET-13 lab rule), checked
against `review_f_a.md` findings 1-10 and the vendored fork sources.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `harness/gen_fork_settings_golden.py:314-317`, `:923-924`; vendor `api/apps/services/document_api_service.py:91-104` | The F-SET-11 lab result is computed by raising `LabError` inside `get_parser_config`, which `update_chunk_method` calls only after `reset_document_for_reparse` (fork order: reset at `:93`, defaults at `:103`). The lab run therefore resets and then refuses. `Helper.run` keeps only `{lab_error: F-SET-11}` and drops the calls, so the oracle cannot see that. The lab rule (`DEVIATIONS["F-SET-11"]`: "before any side effect: nothing is written and nothing is reset") is not pinned. Failure: a Go port that resets the document (chunks, vision points and counters purged) and then answers the named error passes `update_chunk_method / switch to audio, no parser_config` and `document PATCH config path / chunk_method only, switch to audio`. | Raise the lab refusal at the lab's precondition point (before the reset: `chunk_method == "audio"` and no truthy `parser_config`), and record the side effects with the refusal (e.g. `lab_exception: {lab_error, calls, stored_after}`), as F-SET-10 does with `lab_output`. Add a test asserting no `reset_document_for_reparse` call in the F-SET-11 lab record. | VERIFIED |
| 2 | Low | `harness/gen_fork_settings_golden.py:100-101`, `:547-548`; `gate_f_plan_v2_3.md:28-30` | The F-SET-13 rule text says a present-but-falsy `raptor` "is an explicit clear and deletes it". The oracle mirrors the fork instead. For `raptor: null` the fork stores `null` and does not delete it (`document_service.py:1424` sets `old[k] = None`, then `:1427` sees no truthy stored value). For `raptor: {}` over a row without `raptor`, the fork stores `{}` (no golden case covers this input). The case `config with null raptor stores null` carries no deviation. Codex confirmed that `parser_config.ext: {"raptor": null}` passes `UpdateDocumentReq` (`ext: dict`) and reaches the merge. Failure: an F-c implementer who follows plan v2.3 deletes the key on `null` and fails the golden, or the reverse. | Make the plan and `DEVIATIONS` text exact, and add a case for `{"raptor": {}}` over a row without `raptor`. Either "a present `raptor` is written exactly as the fork writes it (a falsy dict over a truthy one deletes it; `null` is stored as `null`)", or make the lab delete on `null` and let the generator mark it. | VERIFIED |
| 3 | Low | `harness/gen_fork_settings_golden.py:220-237`, `:552-557`, `:563`, `:687-694`, `:708` | Finding 6 is not closed for stub signature mismatches inside the fork's own `try/except Exception: logging.exception(...)` blocks (trigger, propagation loop, vision store steps). A call whose arguments do not fit a stub raises `TypeError` in the caller's (vendor) frame before any harness frame exists. `harness_error` classifies it as the fork's own exception, and the fork's handler swallows it. Reproduced on a scratch copy with the vendored trigger call changed to `cls._maybe_queue_artifact_enrichment({...}, doc, "config-change")`. Generation exited 0, and six trigger cases silently lost their `_maybe_queue_artifact_enrichment` call ("not queued"). Wrong-arity returns from stubs (`ok, doc = cls.get_by_id(...)`) behave the same way. This contradicts the module docstring (`:33-36`, "stop generation, also when the fork's own `except Exception: logging.exception(...)` swallowed it"). | Make each stub variadic and bind its expected signature in a harness frame (`inspect.signature(expected).bind(*args, **kwargs)`), so that a mismatch raises from harness code. Pin it like `test_a_swallowed_stub_attribute_error_stops_generation`, using an extra positional argument on the queue call. | VERIFIED (reproduced) |
| 4 | Low | `docs/develop/audits/fork_defects_for_production.md:398-409` (F-SET-14) | The entry places the defect on the update path only. `create_dataset` has the same mapping (vendor `dataset_api_service.py:328-343`) and parses with `exclude_unset=False` (`dataset_api.py:148`, `validation_utils.py:115`). On create, any provided `auto_metadata_config`, even `{}`, dumps as `{"metadata": [], "built_in_metadata": []}` (truthy), so it writes `metadata: []` and `enable_metadata: true` (dump confirmed with pydantic 2.11 on the host). The entry's claim about the update path is correct (`exclude_unset=True` there makes `{}` a no-op). Failure: the production fix lands on the update path only. | Add the create call site and the `{}`-on-create effect to the entry's Where/Effect lines. | VERIFIED |

## Review F-a findings 1-10: fix evidence

| F-a # | Fixed? | Evidence |
|---|---|---|
| 1 | Yes | `validate_immutable_fields`, `validate_document_name` and `validate_chunk_method` are extracted whole (`:404-408`). `validate_document_update_fields` is extracted whole (`:418`), and only `DocumentService.query` is a fixture (`docs_from_name`). The PATCH path runs it between the normaliser and the config block (`:790`), and its refusal adjacency is asserted (`:466-470`). The cases include the empty `chunk_method`, VISUAL/AURAL/`.ppt(x)`/`.pages`/`.eml`/`.msg` fixed parsers, the upper-case `.PPTX` miss, name length, extension and duplicates. |
| 2 | Yes | The trigger is extracted whole (`:437-448`). The re-read (`get_by_id`) is the row after the write on the PATCH path, or the `refetched` fixture. `_maybe_queue_artifact_enrichment` is recorded with the re-read row's enrichment keys (`:552-557`). The change test and the DONE gate run verbatim. |
| 3 | Yes | `F-SET-12` is in `DEVIATIONS` (`:92-96`). The lab persists the reset (`:571-574`). The UI reset case runs over `enriched` (`:1642-1645`), and `test_f_set_12_reset_to_inherit` pins both the fork's stale queue decision and the lab result. |
| 4 | Yes | The map was corrected in `9d9d8807f` (`fork_settings_map.md:59`). Propagation is extracted (`:355-356`), and its writes go through the pure part with F-SET-13 (`:704-724`). The metadata PUT write is extracted (`:493-506`). |
| 5 | Yes | The ext + `auto_metadata_config` block (`:362-371`), the vision guard block (`:375-381`) and `apply_kb` (`:508-518`) are extracted, with order and adjacency asserted (`:386-388`, `:514-515`). |
| 6 | Partly | NameError/ImportError, harness-frame raises and AttributeError on stub objects stop generation, also when swallowed (`:220-247`, `:926-932`). Recorded exceptions must be declared (`:942-943`). Gap: finding 3 above. |
| 7 | Yes | Every case runs under all rules, and a mark is set only when the result differs, with `lab_output`/`lab_exception` (`:944-953`). The empty-row F-SET-1 case is unmarked (test-pinned). |
| 8 | Yes | `validated: false` on 4 cases. `ForkValidatorTests` cross-checks them against the vendored request models under pydantic 2.12.5 (lab tier). Reproduced: `/home/jo/.venv/bin/python -B -m unittest test_fork_settings_golden.ForkValidatorTests` (pydantic 2.12.5) OK. |
| 9 | Yes | Config → reparse adjacency asserted (`:477-480`, pinned by a mutation test). `api/utils/validation_utils.py` is digested, and its request models are hashed (`:409-411`). |
| 10 | Yes | `header.case_fields.exception` states class-only matching (`:1736-1738`), and `test_exception_records_are_matched_by_class` checks it. |

## Verified clean

- Extractions are verbatim: whole-line spans, dedented per node (`segment`), executed from `<vendor/...>` code objects.
  New cuts are asserted by exact text where a statement is removed (`ensure_tenant_model_id_for_params`, the metadata
  PUT `except` handler, the `update_parser_config` row read/write). Cuts listed without a text assert are calls inside
  bodies that run whole against stubs (nothing removed). No cut removes `parser_config` logic.
- Lab rules match their texts, except finding 2. F-SET-1 writes `{**defaults, **stored}` at the top level only on
  `update_chunk_method`'s defaults write (`:565-569`, `:766-770`). The defaults are never empty (base defaults), so
  skipping the fork's empty-config early return changes nothing. F-SET-10 returns the refusal with the stored row
  unchanged when the lab probe reaches a reset (`:800-805`). F-SET-12 deletes the reset keys from the re-read row,
  also when the merged config is empty and the fork's early return would skip the write (`:571-574`). F-SET-13
  restores the stored `raptor` only when the written config has no `raptor` key (`:547-548`). The marks equal "the
  lab result differs" (`test_a_deviation_is_exactly_a_case_the_lab_rules_change`): 90 marked cases, every rule used.
- Harness errors in the other direction: a genuine fork exception is never dropped silently. A misclassified one
  (e.g. raised inside a stdlib Python frame, or an `UnboundLocalError`) stops generation loudly instead of being
  recorded. Every currently recorded exception (`KeyError` ×6, `AttributeError` ×3, `LookupError` ×1) comes from a
  vendor frame on a builtin object or a fork `raise`.
- F-SET-14 (update path): confirmed. `AutoMetadataConfig` (`validation_utils.py:482-486`, `extra="forbid"`) carries
  only `metadata`/`built_in_metadata`. The mapping (`dataset_api_service.py:588-601`) reads `fields`/`enabled`, so it
  yields `metadata: []`, `enable_metadata: true`. The golden case "auto_metadata_config with fields and enabled" is
  correctly `validated: false`.
- Determinism: regeneration is byte-identical under `PYTHONHASHSEED` 0 and 1 (generator test).

## Tests touched

`vision_sidecar/test_fork_settings_golden.py`: 22 tests ran on the host (Python 3.10). OK, 1 skipped
(`ForkValidatorTests`, lab tier). Separately, `ForkValidatorTests` passed under `/home/jo/.venv/bin/python` (pydantic 2.12.5). The run covers the three new mutation pins (swallowed NameError, swallowed stub
AttributeError, statement between the config and reparse blocks) and the byte-identical regeneration. No pin covers
finding 1 (F-SET-11 lab side effects) or finding 3 (stub signature).

## Verdict

**SHIP WITH FIXES.** The ten F-a findings are fixed, except for the residual gap in 6 (finding 3). The golden is a
faithful record of the fork. Before F-c consumes the F-SET-11 lab oracle, fix finding 1. Findings 2-4 are text and
hardening fixes.
