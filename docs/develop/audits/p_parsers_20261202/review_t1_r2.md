# P-PARSERS T1 design review r2 (sol, 2026-12-02; final round, review cap reached)

Reviewer: codex-code-reviewer, TIER regular (gpt-6.2-sol, Codex app 0.173.0). Subject: `T1_DESIGN.md` at
`4f38346ff`, scoped to the r1 changes. Codex said REVISE; the reviewer verified each finding and recommended
**APPROVE WITH CHANGES**: the F1 mechanism is sound, and the defects sit in pin fixtures, U4's recording and wording.
The lead re-checked N1 (sidecar interpreter `/lab-python/bin/python` in the lab ingestor: `openai` 2.41.0,
`DEFAULT_MAX_RETRIES` 2; a first read of 2.29.0 came from the container's system `python3`) and N3 (vendored
`tenant_model_service.py:581-584` catches a bad model `extra` in the provider-instance step; only the id step at
`:658-659` raises). All findings are applied without a third round; the remaining risk is listed below.

## Impact checked (reviewer)
- `PrepareForkReparseWith` ← `PrepareForkReparse` (`document_reparse.go:26`) and `Ingest` (`document_ingest.go:158`).
- `admitResources` ← `admitDocuments` (`admit.go:294`).
- `TenantRow` ← `load_chunk_service` (`canonical_bootstrap.py:470`) and `test_canonical.py:893`.
- `progress` is bound once, in `compute` (`canonical.py:404`). Shared `byID` reaches `ChatConfig` and
  `Image2TextConfig`.

## r1 resolution
F1 mechanism resolved (`TaskCanceledException` subclasses `Exception`, `common/exceptions.py:17`; the loop cancels
pending futures). F2 mostly resolved. F3: R12 resolved, R8c partly (N3). F4 recorded but the D2 table contradicts it
(N7). F5, F9, F11, F12, F13 resolved. F6: L1a resolved, L3 not (N2). F7 resolved with N10. F8 resolved with N9. F10
recorded, modes misstated (N8).

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)
1. **N1, Medium, regression.** Pin L-cancel fails on the correct design: the 500 is keyed to the second request, the
   fork's `OpenAI(...)` client keeps the SDK default of 2 retries on status ≥500, and the retry succeeds, so no carrier
   is raised. Arrival order does not fix completion order. Evidence: `cv_model.py:770-778`, `:451-458`. Scope: fail
   the chosen figure on every attempt (keyed by prompt context) or with a non-retried status; gate the other replies.
2. **N2, Medium.** Pin L3 cannot reach "exit 0, chunks returned": after the `TypeError` the fork keeps the original
   `tbls`, `tokenize_table` joins the non-string row and the parse ends as `parser_failure`. The mutation "fail on any
   progress below 1" fails every DeepDOC parse. Evidence: `figure_parser.py:158-165`, `:322-324`; `naive.py:1416-1417`;
   `rag/nlp/__init__.py:1190-1192`; `chunk_builder.py:123-131`. Scope: a layer-3 trigger whose rows stay strings; assert
   the "Visual model error" message, or state that L3 has no lab branch to mutate.
3. **N3, Medium, regression.** R8c's "model `extra` in the provider-instance step" expects unresolvable, but the fork
   uses `{}` there and returns a config, so the outcome is `ErrChatKeyPayload`. Evidence:
   `tenant_model_service.py:562`, `:582-585` vs `:658-659`; `chatmodel.go:240-246`. Scope: split R8c by step and by
   which `extra`.
4. **N4, Low-Medium, regression.** The latch code is first-wins but `FAILURE_MESSAGE` is overwritten by every
   negative `progress`, so a code and its message can come from different jobs. Evidence: `canonical.py:316-328`,
   `:531-545`; `caller.go:119-121`. Scope: keep the winning code and its message together, without `progress` reading
   the latch.
5. **N5, Low, regression.** Open question 11 / §7.3: under the mutation the loop spins and `main` never returns, so the
   hang pins cannot show the exit join. Scope: reword, or add a variant where the loop exits while a worker stays
   blocked.
6. **N6, Low, regression.** The `Pdf` stand-in must also offer `crop` and `remove_tag` (`naive.py:1661`;
   `rag/nlp/__init__.py:970-972`).
7. **N7, Low, regression.** The D2 table row "store read failed … not a refusal" (`T1_DESIGN.md:169`) contradicts the
   F4 bullet (`:179-185`). Scope: separate the resolver's return from the API's handling.
8. **N8, Low, regression.** F10 is not cloud-only: the stub branch accepts any http URL with a host
   (`chatmodel.go:381-383`) that `_model_endpoint` may reject (`canonical_index.py:71`, e.g. `::1`). Scope: wording.
9. **N9, Low, pre-existing.** §4.1 omits `goodPlan` (`internal/visioncanonical/plan_test.go:17-19`).
10. **N10, Low, pre-existing.** `max_tokens: null` passes the raw check and decodes to 0 in Go (`index.go:43`); Python
    rejects it (`canonical_index.py:119`). Scope: G3 and the raw check require a non-null integer.
11. **N11, Low.** `raise SystemExit(main())` is `canonical.py:554`, not `:557` (the wrong line came from
    `review_t1_r1.md:24`).

## Verified clean
F1 carrier path; L1a, L2-hang, L4-hang and L6 mutations bite; R11, R12; S12, S13; A4 prior-ledger fixture; F8 reparse
entries. No stale "60 s", "next progress call" or `ErrCatalogMaxTokens` text left.

## Remaining risk (binding on implementation)
- Unobserved until run: cancellation timing, the clean child exit, and whether each pin's mutation bites. The
  implementer executes every pin and its mutation.
- Pre-existing, for the register or later units: `admitResources` turning a store read error into a refusal on every
  lane (open question 10), and the Go/sidecar endpoint-rule mismatch (T3).
