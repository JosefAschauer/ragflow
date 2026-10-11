# Review — Gate F-f fix round 3 (coarse null rule)

Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified in-model against the working tree.
Scope: uncommitted working tree (`scratchpad/ff/ff4.diff`), against `f_f_report.md` "Fix round 3" and its
follow-up, and `review_f_f_fix2.md` F1-F3. Design (coarse rule, absent = unset, F2 as known limit) not re-litigated.
Codex left the tree unchanged (`git status`). Tests not run by the reviewer (Codex's `build.sh --test` stopped
at "office_oxide native library not found").

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (Codex: Medium) | `internal/service/dataset/fork_vision_settings.go:112` (also `:171`) | The exception is keyed on the changed-key set (`changed == ["tenant_vision_retrieval_id"]`), not on F13 having made the change. F13 (`verifyForkVisionSelection`, `fork_routes.go:116-118`) rewrites only when the merged `enable_vision_rag` is truthy, so under a null/absent dataset flag the exception can only ever admit a **caller-sent** `tenant_vision_retrieval_id`, never F13's. Scenario: stored `enable_vision_rag: null`; `PUT {"parser_config":{"tenant_vision_retrieval_id":"x"}}` passes the rule, takes the tenant lock, bumps the settings generation and propagates `x` to unparsed fork documents (`applyInTx` -> `propagateForkVisionSettings`). This is outside the operator's "only F13's rewrite" exception. Run impact found: none decisive (a document with its own `enable_vision_rag: true` and no own reference is refused either way, `vision:model_ref` becomes `vision:legacy_model`; with its own reference the tenant id is unused), hence Low. | Apply the exception only when the merged flag is truthy (`forkTruthy(next["enable_vision_rag"])`): F13 always runs then and overwrites any caller-sent id with the resolved one, so the condition equals "F13 made this change". Add the pin below. | VERIFIED |
| 2 | Low (pin gap) | `internal/service/dataset/fork_vision_settings_test.go:308-383` (refusal table), `:226` (rewrite case) | No pin covers "the exception cannot smuggle another key": every refusal case uses the fixture's already-rewritten `tenant_vision_retrieval_id: "tm-1"`, so no refusal case has the tenant id in `changed`. A mutant `slices.Equal` -> `slices.Contains` at `:112` (rewrite + `vision_topk` under a null quantization passes the rule; `rewriteOnly` at `:171` stays false, so store steps run under a null key) is not killed by any listed test; likewise no pin for finding 1's caller-sent id under a null flag. | Add two refusal cases: (a) stored `vision_quantization: null`, `tenant_vision_retrieval_id: null`, body `{"vision_topk":7}` -> `vision_quantization is null or unset`, empty journal; (b) stored `enable_vision_rag: null`, body `{"tenant_vision_retrieval_id":"x"}` -> refused (after fix 1). | VERIFIED (by reading the table; mutant not executed) |

## Verified clean

- Refusal position: `refuseUnsetVisionKeys` runs in `decideForkVision` inside the first pass's `UpdateConfig` callback
  (`fork_routes.go`), which rolls back; the lock (`HoldLease`), `refuseActiveForkRuns`, store calls and
  `WriteVisionState` are reached only through `forkVisionPending` -> `updateForkDatasetVision`. The refusal pins
  assert an empty lock/store journal and unchanged kb row, profile text and vision state.
- Changed-key computation: `VisionKeysChanged` runs on the merged config after F13's rewrite; any additional
  differing key (including null->value and value->null) is in `changed`, so `slices.Equal` rejects it; equal values
  are not changes.
- Rewrite-only path: `planForkVisionSteps` returns before any `CollectionExists`/store call with `keep = true`;
  `rewriteOnly` is part of `forkVisionChange.equal`, so the locked re-plan must agree. Pin `:226` asserts the journal
  `lock, unlock`, generation 1 and the int8 record kept.
- Deleted code: no Go reference to `AnyDocumentVisionEnabled`, `forksettings.Truthy`, `inherit`/`inheritedKeys`,
  `refuseNullVisionKeys` or the `chunkNum`/`docVision` parameters remains. Doc references (`f_f_report.md` round-3
  "Kept: N1" bullet at ~424-428, `go_lab_rebase_prompt.md` L31) are history superseded by the follow-up / state the
  deletion.
- Pins for the rule itself: explicit nulls (enable flag, quantization via ext, adaptive scope via ext), absent
  adaptive scope, F1 (stored null sparse mode + document mode) and the null-flag-with-enabling-document case all
  expect `... is null or unset` with no side effect.
- Document ingest/PATCH vision writes are separate document-config writers, outside this rule (F2 recorded as L31
  known limit).

## Tests touched

`internal/service/dataset/fork_vision_settings_test.go` (refusal table, store-steps rewrite case, fixture). Not run in
this review.

## Verdict

SHIP WITH FIXES — the rule and its before-any-side-effect position are implemented as stated; the exception is
broader than "F13's rewrite only" under a null flag (finding 1, low run impact) and lacks a smuggling pin (finding 2).
