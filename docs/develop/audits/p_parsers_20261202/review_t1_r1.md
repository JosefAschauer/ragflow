# P-PARSERS T1 design review r1 (sol, 2026-12-02)

Reviewer: codex-code-reviewer, TIER regular (gpt-6.2-sol). Subject: `T1_DESIGN.md` at `8fa9119b4`. Codex said REVISE;
the reviewer verified each finding against source and recommended **APPROVE WITH CHANGES** (no redesign). Findings 1,
2, 3 and 6 must be fixed before implementation. The lead re-checked F1 (`figure_parser.py:317-329`, the wait loop's
`except Exception` does not see a BaseException raised by `callback(0.75, "")`) and F2 (the real callback is
`partial(progress, task_id, from_page, to_page)`, `test_canonical.py:319`).

## Impact checked (reviewer)
- `admitModels`: 4 callers (`runner.go:359`, `admit.go:332`, `enrich.go:134`, `visualgraph.go:115`).
- `checkVerdict` ← `CheckAdmitAnswer` (`admit.go:220`), passed to the pool as a callback (Serena).
- `ValidateRequest` ← `Call` (`caller.go:57`) ← `ProcessSidecar.Canonical` (`sidecar.go:222`).
- `validatePlanResult` ← `CallPlan` ← `Sidecar.Plan`; integration tests `admit_integration_test.go:91`,
  `supervisor_test.go:300`.
- `read_request`: `main`, `test_canonical.py` helpers, and the `EPUB_PARSE` script string imported by
  `test_canonical_index_vision.py` (CodeGraph misses it).
- `admission`: `plan`, `judge`. `ChatEndpoint`: `admitModels`, `PrepareEnrich`, abstain `resolveModel`.
- Extra admission entries: `PrepareForkReparseWith` (`document_ingest.go:158`) and the `PrepareForkReparse` method
  value (`chunk.go:846-849`), both → `admitDocuments` → `admitResources` → `admitModels`.

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)
1. **Medium. D6 §7.2:** the latch's raise in `progress` (from the wait loop's `callback(0.75, "")`) skips the fork's
   cancel of pending figure jobs (`figure_parser.py:326-329` catches `Exception` only). Queued jobs still run (provider
   calls), and `SystemExit(main())` (`canonical.py:557`) joins the `shared_executor` workers at interpreter exit; Go
   waits for exit (`caller.go:84-104`). Race timing SUSPECTED, code path VERIFIED. Scope: U4 latch and `progress`; keep
   the escape inside the fork's cancel path or cancel explicitly; pin the interleaving.
2. **Medium. §7.3, §9.5 L2-hang/L4-hang:** pins cannot run as written. A raw `progress(-1, msg)` binds -1 to `task_id`
   (`task_context.py:283-289`). The `canonical: <code>` line and failure document come from `compute`/`main`
   (`canonical.py:400-407`, `:531-545`). Under the mutation L2 still ends via the latch at 0.75, so it bites only
   through the exit join: the child must exit normally, never `os._exit`. §7.1 omits the exit join as a second hang
   point. Scope: §7.1, §7.3, §9.5.
3. **Medium. D2 §4.3 §9.2:** Go checks the key payload (`ErrChatKeyPayload`, `chatmodel.go:169-179`) before decoding
   `extra`; the fork decodes the key first and a malformed `extra` raises `JSONDecodeError` = silent skip
   (`tenant_model_service.py:657-660`). The outcome mapping cannot express `ErrCatalogMaxTokens`; no R-pin. Scope: U2
   resolver order, golden field and pin.
4. **Medium. D2 D8 U5:** `admitResources` (`admit.go:330-338`) turns every `admitModels` error except cancel/deadline
   into a refusal, so an image-lane store read error refuses the document, contrary to D2 (same today for the other
   lanes). Scope: U5 wiring, or record the deviation; add a pin.
5. **Medium. §9.3 A4:** the run purges only with a prior ledger or purge-open row (`runner.go:369-383`); the mutation
   does not bite without one. Scope: A4 fixture.
6. **Medium. §9.5 L3, L1a:** L3's `TypeError` is raised in the chunk-thread join, outside the wrapper; the wrapper's
   `Exception` branch is near-unreachable (`picture.vision_llm_chunk` catches `Exception`). L1a: with no default the
   fork raises "No default" before the lookup (`tenant_model_service.py:458-459`). Scope: choose reachable mutations.
7. **Low. §4.2 G2:** the planned Go slot check (`index.go:247-261`) decodes into a struct, so a null
   `image_model_unresolvable` becomes false and unknown nested keys drop. Only Go-marshalled bytes reach it. Scope:
   `exactObject` on the slot keys, refuse null.
8. **Low. Inventories §4.1 §6 D8:** missing `admit_test.go:244-245` (raw verdict map), `test_canonical_plan.py:146`,
   `:174`, `test_canonical_admit.py:143-148`, `test_canonical.py:770-797`, `test_canonical_index_vision.py:219-221` and
   `EPUB_PARSE` callers, `PrepareForkReparseWith`, `chunk.go:846-849`. All fail loudly. Scope: the lists.
9. **Low. D3:** `read_image_slot` should refuse a truthy `tenant_img2txt_id` on the task (`canonical_bootstrap.py:393-397`);
   such a value would send the fork into its ORM-denied id step.
10. **Low. D8 endpoint:** `ChatEndpoint` cloud check (`chatmodel.go:385-394`) is looser than `_model_endpoint`
    (`canonical_index.py:68-74`); fails after purge. Cloud mode only, chat slot has the same gap. Scope: T3 or one shared
    rule.
11. **Low. §9 cells:** no pin for `image_model_unresolvable: true` with no config on a non-figure task; no positive pin
    for a `tenant_model` id held in `img2txt_id` with `tenant_img2txt_id` unset.
12. **Low. §10 O2:** `TenantModelProvider` unique `(tenant_id, provider_name)` (`db_models.py:1879`); an image block on
    the chat provider name would duplicate it (`oracle_run.py:155`). Collision SUSPECTED. Scope: reuse the provider row,
    add an instance.
13. **Low. §11 U7:** `CANONICAL.md:281-306` (plan-mode Result key list) needs the new key.

Dropped: Codex's "§9.7 lists several pins per cell" (it is a coverage map).

## Verified clean
- D2 order and `model_type` `vision` (`tenant_model_service.py:422-466`, `:552-558`; `figure_parser.py:131`;
  `tenant_llm_service.py:309-313`).
- D3 sound; D4 deviation justified and recorded.
- Layers 2 and 4: once the carrier reaches the wrapper, `TaskCanceledException` propagates
  (`connection_utils.py:39-57`, `figure_parser.py:162-163`); `picture.py:202-203` confirms layer 2.
- D7 consistent (`naive.py:453-456`; `by_docling` not under `@timeout`). D8 consistent (`document_parse.go:447` vs
  `:459`; `runner.go:359` vs `:383`).
- Go readers: `planEnvelope` `len(m) != 11`, `verdictKeys`, `checkVerdict` as described; no reader of the refusal label
  outside the listed sidecar tests.
