# Review r2 (final round): docs/develop/audits/deprecated_colpali_20261116/design.md @ beb9e3c50
Reviewer: codex gpt-6.1-sol (profile: default); every finding verified in-model. [codex] = Codex found it, [verifier] = found during in-model verification.
Note: fork HEAD is 3dcff8b41; everything was read at fb972ca9c via git show. tenant_model_service.py, tenant_llm_service.py and vision_retrieval_model.py are byte-identical fork vs vendor (md5). Codex left the tree untouched (the two modified audit files belong to the GPU queue).

## Impact checked
- runtime_constructor_kwargs (codegraph callers): _vision_model_instance tenant_llm_service.py:248; model_instance :291/:306; verify_api_key provider_api_service.py:1016/:1088/:1124 (the :1124 site builds VISION_RETRIEVAL/RERANK models).
- get_model_config_by_id / get_model_config_from_provider_instance (codegraph callers): resolve_vision_runtime task_executor.py:486 (vendor), get_vision_model_config_by_name :186, dialog/dataset/chunk/memory paths; legacy TenantLLM resolvers _get_legacy_model_config_by_id etc. (:45-81, :148-159; read from source, not CodeGraph). Caller lists of the two builders were truncated by CodeGraph (20 of 46, 20 of 24).
- _resolve_snapshot_path (codegraph callers): _load_local_model :160, _load_cache_entry :1048. _acquire_cache_entry: _local_resources :1202 + tests. HuggingFaceVisionRetrieval.__init__ loads eagerly (:999).
- Lab boundary [codex]: Go VisionModelConfig internal/visioncanonical/index.go:37-46, built at internal/ingestion/forkrun/visionmodel.go:124-131; Python validator canonical_index.py:44-45/:126-135 (exact field set), readers canonical_query.py:217, canonical_vg.py:120, canonical_enrich.py:148.
- jina runtime (codex, codegraph against fork): /embed, /pooling, /score -> _encode_text_batch/_encode_image_batch.
- Serena: unavailable for the Python vendor tree (only the Go LS is active).

## F1-F12 resolution
All RESOLVED (codex and verifier agree): F1 (floor >=5.15,<6 in U0, refusal + P14, U7(a) weight check), F2 (empty prompts, U7(b)), F3 (snapshot refresh in U7 and U6), F4 (callers incl. VG concurrency, U7(d)), F5 (MVE fixtures in P1/P2, P4a-d), F6 (P13; see V5), F7 (P10 real calls doc+query), F8 (P7 both types), F9 (U1 narrowed, P9 disposed entry), F10 (§6.3 second copy, P16 optional), F11 (pre-fetch wording, P4d), F12 (§2.1 wording).

## New findings

UNIT: N2 [codex] §2.2 step 2 custom-code pin / P15
VERDICT: FAIL - High - VERIFIED - regression (new r2 text)
REASON: A pinned snapshot's auto_map may reference code in another repo ("other/repo--module.Class"); transformers loads that with code_revision, which only inherits revision when the repo is the same, so cross-repo custom code runs at main despite the Q2 "pinned revision" guarantee. Reach: neither target checkpoint was shown to use the repo--module.Class form; behaviour read on installed 5.8.1, not the >=5.15 target.
EVIDENCE: design.md:95-100, :233; ragflow_p1/.venv transformers 5.8.1 dynamic_module_utils.py:606-625 ("if code_revision is None and pretrained_model_name_or_path == repo_id: code_revision = revision").
SCOPE: §2.2 step 2 policy + P15: refuse auto_map/modules.json references containing "--" (external repo), or require and verify a separate immutable code revision; add a P15 cell for it.

UNIT: N1 [codex, verifier] §2.2 step 2 revision persistence
VERDICT: FAIL - Medium - VERIFIED - regression
REASON: The design stores the pin in "tenant_llm row extra", but the cited builders (:599, :670) read tenant_model.extra (model_obj = TenantModelService row) and TenantLLM has no extra column; legacy TenantLLM resolvers (:45-81, :148-159) build config separately, so their rows get no revision path.
EVIDENCE: design.md:101; tenant_model_service.py :551-584, :659 (model_obj.extra), :45-81/:148-159 (TenantLLMService.get_by_id); db_models.py:1231-1249 (TenantLLM: profile column, no extra).
SCOPE: §2.2: name tenant_model.extra (and/or instance extra) as the store; state that legacy TenantLLM rows cannot carry a pin (custom code refused there) or extend them; one persistence-to-constructor pin.

UNIT: N3 [codex] §2.2 revision plumbing vs the lab canonical boundary
VERDICT: FAIL - Medium - VERIFIED - regression
REASON: In the lab, vision model config reaches Python from Go via canonical requests; Go's VisionModelConfig has no revision and read_vision_model_config requires the exact field set, so a pin cannot cross the Go canonical boundary and every custom-code checkpoint is refused in the lab (fail-closed). The v0.2 path (no config.json, ST modules only) is unaffected.
EVIDENCE: internal/visioncanonical/index.go:37-46; internal/ingestion/forkrun/visionmodel.go:124-131; vision_sidecar/canonical_index.py:44-45, :126-135, :459-473 (vision_model_lookup answers from the request).
SCOPE: §2.2 + U2: add revision to the Go config construction and VISION_MODEL_FIELDS (optional field) with a cross-boundary golden pin on both sides.

UNIT: V1 [verifier] §2.2 plumbing omits the provider verification constructor
VERDICT: FAIL - Medium - VERIFIED - regression
REASON: verify_api_key constructs vision models through runtime_constructor_kwargs from llm["extra"] (provider_api_service.py:1124) and HuggingFaceVisionRetrieval loads eagerly in __init__ (:999); the design's path lists only LLMBundle (:245-248), so a pinned custom-code model fails "add/verify model" (fail-closed refusal) unless this site also forwards revision.
EVIDENCE: provider_api_service.py:985-991 (runtime_metadata from llm extra), :1110-1126; vision_retrieval_model.py:997-999.
SCOPE: §2.2 path list: include verify_api_key (:1016/:1088/:1124 share the helper); P15 or a separate cell for the verify path.

UNIT: V2 [verifier] P15 does not pin the revision through the constructor and cache key
VERDICT: FAIL - Medium - VERIFIED (pin table) - regression
REASON: P15 exercises adapter.load with _resolve_snapshot_path patched (§7 setup); a mutant that drops revision from the cache key (:1086) survives, so two rows with the same name and different revisions in one process would share an entry (wrong weights, fail-open; the class of bug the comment at :962-966 describes). Also runtime_constructor_kwargs returns early when profile is falsy (tenant_llm_service.py:74-76), so a naive addition drops revision for profile-less rows.
EVIDENCE: design.md:209-212, :233; vision_retrieval_model.py:1086; tenant_llm_service.py:73-85.
SCOPE: §7: one cell model_config{revision} -> runtime_constructor_kwargs (no profile) -> __init__ -> cache key includes revision -> _resolve_snapshot_path(revision=); two revisions give two entries.

UNIT: V3 [verifier] U0 lab equivalence "pin HF_RUNTIME_REVISION in both"
VERDICT: SUSPECTED - Low - regression
REASON: No compose at fb972ca9c defines jina-hf-runtime (deploy doc only suggests HF_RUNTIME_REVISION; Q6 asks whether to require it), so production's container may run unpinned; pinning "both" would then mean recreating production's encoder, contradicting "It only reads".
EVIDENCE: design.md:268-271; server.py:45, :89; docs/develop/jina_huggingface_runtime.md:45; git grep at fb972ca9c finds no compose with jina-hf-runtime. Production container env not inspected (no docker by brief).
SCOPE: U0 text: pin the second instance to the commit the production container already resolved (read its snapshot ref), leave production untouched.

UNIT: V4 [verifier] peft missing from the main-image dependency plan
VERDICT: SUSPECTED - Medium - pre-existing (also absent in r1; not an r2 regression)
REASON: v0.2 is a PEFT LoRA (adapter_config.json); peft is in neither fork pyproject.toml nor uv.lock (only a lazy import at vision_retrieval_model.py:154), and §3/U3 adds only sentence-transformers[image]; whether ST v6 or its [image] extra pulls peft is unverified.
EVIDENCE: fork uv.lock (no "peft" package), pyproject.toml:134; design.md:147-148.
Only pyproject.toml and uv.lock were checked, not the built image. Non-blocking.
SCOPE: §3/U3: verify ST v6 requires-dist; add peft explicitly if not pulled. U7(a) is the live backstop.

UNIT: V5 [verifier] P13 cell cannot assert the single-image failure as worded
VERDICT: PASS WITH NOTE - Low - regression (new pin)
REASON: With the fake failing only above 2 images, single-image calls succeed, so "a single-image failure escapes" needs a second fake mode (always raise) in the same cell.
EVIDENCE: design.md:231; vendor task_executor.py:1276-1328 (single images retried _single_attempts=5, then raise last_exc).
SCOPE: §7 P13 only.

UNIT: V6 [verifier] §2.2 step 1 floor vs P14
VERDICT: PASS WITH NOTE - Low - regression (new text)
REASON: Step 1 makes our own refusal conditional on ST v6 not enforcing the floor, but §7 runs every pin against a fake sentence_transformers; if the verify step finds ST enforces it and our check is omitted, P14 has nothing to bite on.
EVIDENCE: design.md:91-94, :209, :232.
SCOPE: §2.2 step 1: make our floor check unconditional (cheap, and it is what P14 pins).

UNIT: Track A/U0 facts
VERDICT: PASS - VERIFIED
REASON/EVIDENCE: uv.lock:2009 docling-core 2.85.0 (optional "chunking" extra), :2034 docling-ibm-models 3.13.3, :9884 sentence-transformers 5.6.0, :10662 transformers 5.8.1 (the only three dependents); jina requirements.txt:6 huggingface_hub>=0.29,<1, :12 transformers>=4.49,<5; server.py:45/:372/:390 correct; compose.go-egress.yml:66,226 target jina-hf-runtime:8080. Note: jina Dockerfile installs unpinned (torch from cu124 index, no lock), so the rebuilt copy changes more than transformers; the end-to-end equivalence check still covers it; keep the old image tagged for rollback.

## Remaining risk
- Regressions from r2: N2 (High), N1, N3, V1, V2 (Medium), V3, V5, V6 (Low). All sit in the new revision-plumbing/Q2 text and pins; Track A facts are clean.
- Pre-existing: V4 (peft, SUSPECTED); RC-162 until U1 lands; ST API behaviour, numerical equivalence and GPU acceptance remain unexecuted gates by design.

## Verdict: ACCEPT WITH FIXES (N2 blocks the Q2 guarantee; N1/N3/V1/V2 before U2)
