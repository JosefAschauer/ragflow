# P-PARSERS T0 enumeration: review round 2 (final, cap reached)

Reviewer: codex gpt-6.2-sol (profile: default). The 0.173.0 app binary ran read-only, exited 0, and left the tree clean.
The reviewing agent checked every Codex finding at file:line and added its own findings.
Scope: `ENUMERATION.md` at `446277078` (diff `3c65ae944..446277078`) and register entry RC-383.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `admitModels` | codegraph callers | 4 callers, matching the document: `run` runner.go:359, `admitResources` admit.go:332, `PrepareEnrich` enrich.go:134, `VisualGraphInput` visualgraph.go:115 |
| `modelNeeds` | codegraph callers | instantiated in `run` runner.go:360, `PrepareEnrich` enrich.go:122, `VisualGraphInput` visualgraph.go:110, `admitResources` admit.go:333 (`toc: verdict.TOC` read from `AdmitVerdict`) |
| Admit verdict validators | codegraph + source | Python `VERDICT_FIELDS` canonical_admit.py:30, `not_judged` :80, `check_verdict` :105; Go `AdmitVerdict` admit.go:88, `verdictKeys` :199, `checkVerdict` :227 (through `CheckAdmitResult` :174 → `CheckAdmitAnswer` :204) |
| Plan result validators | codegraph + source | `PlanResult` plan.go:94-97; `planEnvelope` plan.go:228; Python `serialize_plan_result` canonical_plan.py:500-511 |
| `read_request` guards | source | canonical.py:163-171: parser, layout, `requests_model_capability`. No `img2txt`/figure check anywhere in canonical.py |
| `builtin_lookup` / `TenantLookup` | source | canonical_bootstrap.py:458-464 / :470-476. Reached through `get_model_config_by_id` (tenant_model_service.py:618) from `resolve_model_config` :518-525 |
| `by_docling` → `by_mineru` → `get_first_provider_model_name` | Codex codegraph trace + source | `build_chunks` → `chunk_builder.py:118` (`tenant_id` passed) → naive `chunk` naive.py:1384 → `by_docling` :399, except branch :424-478 → `by_mineru` :356-395 → tenant_model_service.py:256-258 → `TenantModelProviderService.get_or_none` (tenant_model_provider_service.py:25-29) → peewee `deny` (canonical_bootstrap.py:424-426, canonical.py:46-47) |
| `chunk_post_processor` import-time bindings | source | :35 `DocMetadataService`, :36 `LLMBundle`, :34 `resolve_model_config`, :41 cache functions. The bootstrap patches only `chunk_builder.DocMetadataService` (canonical_bootstrap.py:496) |

## Findings

**R2-1. UNIT** T1 verdict sites (r1 F2) · **VERDICT** incompletely applied · Medium (Codex: High) · VERIFIED · regression in part
- **REASON:** The list names Go `AdmitResult`, but the per-document `toc` field lives on `AdmitVerdict`.
  It also drops the strict-shape validators that r1 named: `VERDICT_FIELDS` and `CheckAdmitResult`.
  Those gates reject any extra key, so a new verdict field fails on both sides unless they change too. The same holds
  for the plan's `planEnvelope`.
  T2's "admitted on the verdict" names no sites of its own.
- **EVIDENCE:** ENUMERATION.md:187-190; admit.go:88, :199, :227; canonical_admit.py:30, :80, :105; plan.go:228.
- **SCOPE:** the T1 and T2 verdict-site lists only (add the validators, `AdmitVerdict`, and the plan/admit result goldens).
- Severity note: downgraded from Codex's High because the omission fails loudly. The strict validators reject the
  new key at the first golden or round-trip test, so nothing ships silently wrong.

**R2-2. UNIT** T0 hard facts / units preamble · **VERDICT** overgeneralised claim · Medium · VERIFIED · regression
- **REASON:**
  - "Every lifted refusal must change both the plan guard and this one" and "every unit changes both admission sites"
    are false for T1. `read_request` has no `figure_description` check.
  - Today the parse side is held closed only by the `builtin_lookup` denial; the bootstrap comment says "Plan admission
    refuses a tenant with a VISION default".
  - T1 therefore adds a parse-side consistency check (the slot is present exactly when the verdict says so). It has
    nothing to lift.
  - `parent_chunks` likewise has an output guard (canonical.py:370-374, the `mom` rows), not a `read_request` guard.
- **EVIDENCE:** ENUMERATION.md:31-33, :181; canonical.py:163-171 (no img2txt/figure check in the file);
  canonical_bootstrap.py:465-469.
- **SCOPE:** the hard-facts bullet and the units preamble.

**R2-3. UNIT** T0 "How the sidecar reaches a model" · **VERDICT** misleading claim · Low · VERIFIED · regression
- **REASON:** ":466-475 ... So `get_tenant_default_model_by_type` either finds the default or reaches its own 'No
  default model' path" is wrong when a default is set. The preceding bullet states the `builtin_lookup` denial, so this
  is an ambiguity rather than a wrong fact, but the consequence below is not stated anywhere.
  - The task carries no `tenant_img2txt_id`, so the fork goes to `resolve_model_config(name)` → `get_model_config_by_id`
    → `TenantModelService.get_by_id` = `builtin_lookup`.
  - That raises `SideEffectDenied("unsupported_model_lookup")`, a BaseException.
  - The BaseException bypasses layer 1's `except Exception`, so the lab outcome is a hard failure, not a silent skip.
  - T1 therefore needs the resolver/lookup adapter as well as the model-construction adapter, not only `TenantService`.
- **EVIDENCE:** tenant_model_service.py:458-466, :518-520, :618; canonical_bootstrap.py:458-464; canonical.py:42.
- **SCOPE:** that bullet and the T1 sidecar bullet (ENUMERATION.md:196-198).

**R2-4. UNIT** T1 failure state (r1 F4/F5) · **VERDICT** self-contradiction · Medium · VERIFIED · regression
- **REASON:**
  - Layer 2 is listed as "`parser_failure`, as today". But the per-figure `callback(-1)` runs inside the `@timeout`
    worker thread, where the lab's `progress` raises `SideEffectDenied`.
  - That is exactly the layer-4 hazard, so on this path layer 2 would hang to the wall deadline rather than end as
    `parser_failure`. The chain is verified; it was not executed, and the plan refuses these documents today, so the
    path is not reached until T1 lifts the refusal.
  - Also, r1 F4 asked for a pin per layer; only layer 4 names one.
- **EVIDENCE:** ENUMERATION.md:131-132, :205, :207; picture.py:202-203; canonical.py:341-345; connection_utils.py:36-61.
- **SCOPE:** the T1 failure-state list (layer 2 inherits layer 4's no-hang requirement; one pin per layer).

**R2-5. UNIT** T0 Docling fallback / RC-383 (r1 F7) · **VERDICT** applied, mechanism and evidence wrong · Medium · VERIFIED (entry hop: see note) · regression
- **REASON:**
  - (a) The first guard the fallback hits is not `builtin_lookup`. It is the peewee `deny`, because
    `get_first_provider_model_name` runs an ORM read and `except Exception` does not catch `SideEffectDenied`. So the
    lab outcome is `SideEffectDenied("side_effect_denied")`, not "either RuntimeError or SideEffectDenied".
  - (b) PaddleOCR is tried only if `by_mineru` returns `None` sections. A tenant without MinerU raises
    `RuntimeError("MinerU model not found ...")` out of the loop. "Then `by_paddleocr`" overstates the fork.
  - (c) RC-383's reach cites "1,095 book ... use Docling". Book PDFs are refused (`parser:`), so they are not on the
    admitted path, and that number is not in the enumeration's census. Only naive/general Docling PDFs count, and how
    often Docling rejects a PDF as invalid is unmeasured.
  - (d) The fix direction "the same transport" as T1 does not cover this path. T1 adds a tenant-default VISION slot.
    The fallback needs OCR provider discovery (an ORM read) and MinerU/PaddleOCR model construction, which T1 does not
    list.
- **EVIDENCE:** naive.py:356-367, :392-395, :424-478; tenant_model_service.py:256-258;
  tenant_model_provider_service.py:25-29; canonical_bootstrap.py:424-426; canonical.py:46-47, :163;
  canonical_plan.py:396-398; production_bug_register.md:6213-6227.
- **Entry-hop note:** the fallback needs Docling to raise an ordinary `Exception` whose message matches. In the docling
  package of the production venv, an invalid input yields a FAILURE result with the error "Input document is not
  valid.". The original `DocumentConverter.convert` (default `raises_on_error=True`) raises `ConversionError("Conversion
  failed ... Errors: Input document is not valid.")`. That happens inside `convert`, before the lab's `checked_convert`
  status check, and the message matches `_is_invalid_input_error` (docling_parser.py:548-553; the retries at :555-594
  re-raise). VERIFIED against that venv (`docling/document_converter.py:522-535`, `datamodel/document.py:340`). The
  docling version inside the lab image was not checked, so that hop is SUSPECTED for the lab.
- **SCOPE:** ENUMERATION.md:140-143 and :210; the RC-383 Where/Bug/Reach/outcome/fix lines.

**R2-6. UNIT** parser follow-ons (r1 F8) · **VERDICT** misclassified · Low · VERIFIED · regression
- **REASON:**
  - `resume.py:1058` builds `LLMBundle(tenant_id, LLMType.CHAT)` but is listed under VISION.
  - Mistral OCR's tenant-default VISION call (`naive.py:651-657`) is folded into "non-local layouts" without saying it
    needs the T1 slot, although r1 F8 named it next to MinerU.
- **EVIDENCE:** ENUMERATION.md:151; resume.py:1058; naive.py:657.
- **SCOPE:** that list.

**R2-7. UNIT** T2 bindings and metadata (r1 F6) · **VERDICT** incomplete · Medium (Codex: High) · VERIFIED · pre-existing gap, not introduced
- **REASON:**
  - `chunk_post_processor` also binds `DocMetadataService` at import (:35). The bootstrap patches only
    `chunk_builder.DocMetadataService`, so the extras' metadata write (`:279`) would reach the real service, whose ORM
    is denied.
  - T2's binding list names only `resolve_model_config` and `LLMBundle`.
  - The parse-mode `MetadataCapture` has `update_document_metadata` (canonical.py:297) but no
    `merge_extracted_metadata`, which the extras path calls (:279). The built-in metadata write (:299) is a further
    writer, per Codex, and was not opened by the reviewing agent (SUSPECTED).
  - Severity note: Medium rather than High, because the unpatched binding fails loudly (the ORM is denied). The T2
    design must list it, but it cannot ship silently.
  - The table's metadata cache is "UNKNOWN", but `:229` and `:236` call `get_llm_cache` and `set_llm_cache`.
- **EVIDENCE:** chunk_post_processor.py:35, :229, :236, :279; canonical_bootstrap.py:496; ENUMERATION.md:125, :217-218.
- **SCOPE:** the T2 needs list and the table row.

**R2-8. UNIT** T1 Go resolution (r1 F3) · **VERDICT** partly applied · Low (Codex: Medium) · VERIFIED · pre-existing omission
- **REASON:** r1 F3's scope named `forkTask` and `planRecords`. The revision names `forkTask` only. `planRecords`
  (runner.go:895-901) writes the plan and admit `chunking_config`.
- **EVIDENCE:** ENUMERATION.md:192-193; runner.go:895-901, :917-927.
- The abbreviated order "the id, then the composite name" omits three things: the fork's non-empty-name precondition,
  the fallback only on `LookupError`, and the provider-instance step inside `resolve_model_config`
  (tenant_model_service.py:458-466, :518-525). r1 F3 stated all three.
- **SCOPE:** the T1 Go bullet; whether plan and admit need the id is a T1 design call.
- Severity note: Low, because the T1 design restates the resolver order against r1 F3 in any case.

**R2-9. UNIT** T3 / network · **VERDICT** wrong description · Low · VERIFIED · regression
- **REASON:** "`l14_probes.sh` has block targets only for the ingestor" is wrong. The api run has expect and block
  targets; the ingestor run has block targets only, with no expects. That last point is the fact r0 stated.
- **EVIDENCE:** ENUMERATION.md:171-172; l14_probes.sh:106-119.
- **SCOPE:** that bullet.

**R2-10. UNIT** citations · **VERDICT** minor line drift · Low · VERIFIED · regression
- `canonical_plan.py:446` → the `naive.py:174` comment is at :445 (ENUMERATION.md:159).
- The `TenantService` assignment is at canonical_bootstrap.py:476 (cited :466-475).
- `compute` is :400-407 (cited :398-407).

## Verified clean

- **Applied as asked:** F1 (parse boundary; dispatch canonical.py:524-527), F5 (layer 4), F9 (key per slot), F10
  (networks, `extra_hosts`, literal IP, live config), F11 (stub text parts), F12 (eligibility upper bound).
- **Stub facts that close ENUMERATION.md:24:** the body limit is `MAX_BODY = 64 MiB` (chat_stub.py:82, checked at
  :449). The request hash is sha256 over the canonical body (:95-100), so image parts change the hash. Whether a real
  T1 request fits the limit is still unmeasured.
- **The four `admitModels` callers** are correct.
- **Other citations hold:** import-time `LLMBundle` bindings (naive.py:36, figure_parser.py:24, picture.py:27,
  chunk_post_processor.py:34-41), `executor.LLMBundle = deny` :453, `retriever = Closed()` :441, `allow_endpoint`
  :104-112, `metadata_conflict` canonical.py:296-299, runner.go:413/:453/:670-681/:695/:702/:900/:917-927,
  plan.go:96, admit.go:333, chatmodel.go:90-114.

## Q3: RC-383 class and reach

- **Class B, P-PARSERS: acceptable.** P-PARSERS rewrites the parse-mode bootstrap the fallback runs through.
- **Reach exists by call path from a canonical mode entry:** parse `main` → `compute` → `build_chunks` →
  `chunk_builder.py:118` → naive `chunk` → `by_docling` except branch → `by_mineru` → ORM `deny`.
- **But:** the entry cites the wrong guard and wrong census evidence (R2-5 a and c).
- **And:** the trigger frequency is unmeasured.
- **Condition for keeping B:** the T1 (or a follow-on) scope names OCR provider discovery and OCR model construction,
  or the design refuses the fallback by name. If neither is in scope, B overstates it: the class should then be C
  with the trigger "a lab Docling parse fails with a Docling invalid-input error".

## Remaining risk

- **Regressions (introduced by the revision), all wording or inventory, no code:**
  - R2-1 (the wrong type name and the dropped validators);
  - R2-2 and R2-3 (wrong parse-side facts that would mislead the T1 design);
  - R2-4 (layer 2 contradicts layer 4);
  - R2-5 (RC-383 mechanism and evidence);
  - R2-6, R2-9 and R2-10.
- **Pre-existing:**
  - R2-7 (the `DocMetadataService` binding and the metadata cache);
  - R2-8 (`planRecords`);
  - the unmeasured Docling-rejection frequency;
  - the live outcome of the figure-worker hang (not executed).
- **None blocks the unit split** (T1 image, T2 chat with `tag_kb` refused, T3 deferred), which stays sound.

## Verdict

**APPROVE WITH CHANGES.** Codex said REVISE.
- **Why the reviewing agent differs:** every residual is a text or inventory correction at named lines. The unit
  split and the parse-boundary premise are correct, and no finding changes the dependency order.
- **Before the T1 design starts:** fix R2-2, R2-4 and R2-5 (and the RC-383 entry).
- **Through the T1/T2 design briefs:** carry R2-1, R2-3, R2-7 and R2-8.
- **The operator decides** between these corrections and another round: this was round 2 of 2.
