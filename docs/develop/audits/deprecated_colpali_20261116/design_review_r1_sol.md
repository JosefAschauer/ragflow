# Review r1: docs/develop/audits/deprecated_colpali_20261116/design.md
Reviewer: codex gpt-6.1-sol (profile: default); every finding verified in-model. Source tags: [codex] = Codex found it, [verifier] = found during in-model verification (not by Codex).

## Hard-facts correction
Of the nine files hashed, rag/llm/vision_retrieval_model.py, rag/nlp/search.py, rag/llm/vision_rerank_model.py, rag/utils/vision_sparse.py, rag/svr/task_executor_refactor/artifact_enrichment.py and rag/visual_graph.py are byte-identical between fork fb972ca9c and the lab vendor copy. rag/svr/task_executor.py (md5 95e19919 vs 9aceeec5) and rag/utils/vision_rag.py (c7125e7a vs 236a90c4) and api/db/services/llm_service.py (0bc8c449 vs b3c0bc9e) differ. The design's task_executor citations are correct against the fork (git show fb972ca9c), not against the vendor copy (e.g. "else 128" is fork :1550, vendor ~:1617).

## Impact checked
- _LOCAL_HF_ADAPTERS / _resolve_adapter / _load_cache_entry: CodeGraph explore/impact (codex): only _load_cache_entry -> _acquire_cache_entry.
- _CachedVisionResources.resources: codegraph callers -> single caller _local_resources :1215. grep "processor" over vendor rag/ api/ and git grep '\.processor\b|_CachedVisionResources' at fb972ca9c over scripts tools docker test: no production reader; tests only construct entries or assert processor is None (test_adapter_identity.py:284-289, test_vision_patch_layout_inv206.py:39/46, test_vision_retrieval_cache_lifecycle.py:69/113/145); tools/firecrawl .processor is unrelated.
- encode_visual_query / encode_visual_pages: codegraph callers shows LLMBundle.encode_visual_query (vendor llm_service.py:257, fork :261) with "(no callers)" -> known method-value miss. grep finds thread_pool_exec callers: search.py:588, visual_graph.py:696 and :1172, task_executor ladder :1240 (fork). Serena unavailable for the Python vendor tree (codex: vendor ignored, LS is Go).
- Patch helpers / _FAMILY_RULES / rope_deltas / mask_non_image: git grep at fb972ca9c over test, scripts, docker, tools, api, rag, agent: no reference outside vision_retrieval_model.py.
- Vision vector writers: task_executor ingest (fork :1541-1572) and artifact_enrichment.pool_group_vectors :1718-1737 (group writer, sizes from member lates, dimension-agnostic).
- 128 literals: only huggingface_retrieval_runtime.py:36/238, vision_retrieval_model.py:676/700 (jina-only), search.py:572 (count). Go: 128 only in qdrant connector tests; sizes come from the schema.
- HF hub (read 2026-11-16): vidore/colqwen2.5-v0.2 main has config_sentence_transformers.json (model_type MultiVectorEncoder, prompts {document:"",query:""}, requirements transformers >=5.15), modules.json (Transformer, Dense, Normalize, MultiVectorMask), no config.json. athrael-soju/colqwen3.5-4.5B-v3: MVE config (prompts {}, similarity maxsim, transformers >=5.2.0), config.json model_type qwen3_5, no adapter_config.json. Host cache /home/jo/rf/.hf-cache/hub/models--vidore--colqwen2.5-v0.2 (refs/main 6f6fcdf) has no ST config, no modules.json.

## Findings

### F1 [verifier]
UNIT: §3 dependency / U3, §2.2 step 5, U6/U7
VERDICT: FAIL - High - VERIFIED
REASON: U3 requires the resolution to keep transformers 5.8.x, but the vidore/colqwen2.5-v0.2 ST config declares transformers >=5.15 because "Older versions ignore the key_mapping, which silently randomizes the adapter weights"; nothing in the design would detect that: the §7 pins use a fake sentence_transformers, U6/U7 only check self-consistency (query, page, query), which random weights also pass, and §2.2 step 5 would record adapter_loaded=True for them.
EVIDENCE: design.md:139, :232 ("transformers 5.8.x"); fork uv.lock:10662-10663 transformers 5.8.1; fork pyproject.toml:134 sentence-transformers>=5.3.0,<6.0.0; https://huggingface.co/vidore/colqwen2.5-v0.2/resolve/main/config_sentence_transformers.json requirements.transformers ">=5.15"; PyPI transformers latest 5.23.0 (5.17-5.23 released), so a compliant floor exists.
SCOPE: §3/U3 (floor transformers>=5.15,<6, and the transformers 5.8 -> 5.15+ bump treated as its own reach: every transformers user in the main image, adapters 1 and 3, docling); §2.2 (verify whether ST v6 enforces the `requirements` block; if not, refuse to load below the declared floor); U6/U7 (a live check that the adapter really took effect, e.g. a ViDoRe-style sanity query or a LoRA tensor compared to adapter_model.safetensors, not just self-consistency).

### F2 [verifier]
UNIT: §2.3 / §5 query prompt
VERDICT: FAIL - Medium - VERIFIED (config), SUSPECTED (effect)
REASON: §2.3 and §5 rest on "the ST config supplies the 'Query: ' prompt", but the v0.2 ST config's prompts are {"document": "", "query": ""} and colqwen3.5's are {}.
EVIDENCE: design.md:109-110, :159-161; fetched config_sentence_transformers.json of both repos.
SCOPE: §2.3/§5 text; U7 adds a check that the query token sequence matches the model card's reference usage (wherever ST applies any query template); P8 unchanged.

### F3 [verifier]
UNIT: Q1 claim / U6
VERDICT: PASS WITH NOTE - Low - VERIFIED
REASON: P1-P6 resolve as the table says (v0.2 has no config.json so adapter 3 passes; colqwen3.5 model_type qwen3_5 passes adapters 2-3), but the host HF cache /home/jo/rf/.hf-cache (whether production mounts this cache was not checked) holds a v0.2 snapshot without the ST config; any snapshot like it makes the claim raise :1014 until U6 refreshes it; the lab (U7) needs the same refreshed snapshot.
EVIDENCE: _resolve_snapshot_path :71-75 local-first; host cache listing above; design.md:235.
SCOPE: U6/U7 preconditions (refresh base and adapter snapshots before deploy and before the lab GPU check).

### F4 [verifier]
UNIT: §1.1 callers (Q3)
VERDICT: FAIL - Medium - VERIFIED
REASON: "CodeGraph (lab vendor): no other callers" misses visual_graph.py:696 and :1172 (32-wide concurrent encode_visual_query through thread_pool_exec), the LLMBundle wrappers (fork llm_service.py:253/:261; vendor :249/:257) and the group writer artifact_enrichment.py:1718-1737; this is the documented CodeGraph method-value miss.
EVIDENCE: codegraph callers encode_visual_query -> LLMBundle.encode_visual_query "(no callers)"; visual_graph.py:693-702, :1171-1174.
SCOPE: §1.1 table; U7's rope_deltas check should include concurrent queries (the VG pattern) against the class lock; no code change implied (dimensions are data-derived there).

### F5 [codex, extended by verifier for P1/P2]
UNIT: Q4 pins P1/P2/P4/P6
VERDICT: FAIL - Medium - VERIFIED
REASON: The named mutants are not all killed: with jina first and a dense ST config, P1 passes even if the new adapter claims any ST config or is placed first; P2's nemotron fixture has no MVE config so "order change" survives; P4 passes for "claims any ST file".
EVIDENCE: design.md:213-218; _resolve_adapter :1010-1017 first-match.
SCOPE: §7 only: add cells "unrelated name + dense ST config -> RuntimeError", "unrelated name + sparse ST config -> RuntimeError", "unrelated name + MVE config -> new adapter"; give P1/P2 fixtures an MVE config so the order assertions bite.

### F6 [codex, lock-release cell added by verifier]
UNIT: Q4 pins / OOM ladder (fork task_executor.py:1217-1270)
VERDICT: FAIL - Medium - VERIFIED
REASON: No cell sends an encode_document exception through the new adapter into the ladder; a mutant that swallows the error, returns [] or leaves the class lock held (acquire without finally) passes P7/P12, and the existing ladder tests use _CapacityLimitedVisionModel, bypassing the adapter.
EVIDENCE: design.md:219, :224; vendor test/unit_test/rag/svr/test_task_executor.py:628-672.
SCOPE: §7: one cell where the fake raises above N images through HuggingFaceVisionRetrieval + _encode_visual_batch_resilient: halves, order kept, singleton failure escapes, the lock is free afterwards.

### F7 [codex]
UNIT: Q4 / §4 P10
VERDICT: FAIL - Medium - VERIFIED
REASON: P10 allows signature inspection only and omits SparseEncoder.encode_query, which the search path calls with the same three conversion kwargs.
EVIDENCE: vision_sparse.py:95-100 encode_queries; search.py:676; design.md:222.
SCOPE: §7 P10: real constructor + encode_document + encode_query through the wrapper, asserting SparseVector output.

### F8 [verifier]
UNIT: Q4 / §2.3 output conversion
VERDICT: SUSPECTED - Low
REASON: The §7 fake returns torch tensors, and Base._to_numpy (:733-734) accepts only tensors; the real return type of encode_document/encode_query with convert_to_tensor=False is not on the design's verify list, so the pins cannot catch a numpy/list return.
EVIDENCE: design.md:111, :205-206; :733-734.
SCOPE: §2.3 add to "verify", or accept both types and pin both.

### F9 [verifier]
UNIT: Q2 / U1
VERDICT: PASS WITH NOTE - Low - VERIFIED
REASON: U1 is correct (one caller, nothing else reads the processor; dispose clears adapter first at :1108), but "adapter is None alone" also drops the model/device checks for no gain, and no pin asserts a disposed entry still raises, so deleting the whole check survives P9.
EVIDENCE: :951-954, :1106-1111, :1215; fork test_vision_retrieval_cache_lifecycle.py:9-22 fake asserts processor is not None (old contract; still passes).
SCOPE: U1 (drop only the processor clause), P9 (add a disposed-entry-raises assertion).

### F10 [verifier]
UNIT: Q4 / §6.3 HuggingFaceVisionRerank
VERDICT: PASS WITH NOTE - Low - VERIFIED
REASON: The rerank subclass's cache key starts with cls.__name__ (:1086), so the same ColQwen model used for retrieval and rerank in one process loads twice; §6.3's VRAM count omits that, and no cell covers similarity() through the local MVE adapter.
EVIDENCE: vision_rerank_model.py:34-44; :1086.
SCOPE: §6.3 text; optional §7 cell.

### F11 [verifier]
UNIT: §2.2 step 1
VERDICT: PASS WITH NOTE - Low - VERIFIED
REASON: The PEFT base snapshot is resolved but its path is never passed to MultiVectorEncoder, so it only works as a cache pre-fetch that ST's own local_files_only base lookup must find; no pin covers it.
EVIDENCE: design.md:91-96; adapter_config base_model_name_or_path "vidore/colqwen2.5-base".
SCOPE: §2.2 wording (state it is a pre-fetch) or P9 cell asserting the base resolve call.

### F12 [codex]
UNIT: §2.1 wording
VERDICT: PASS WITH NOTE - Low - VERIFIED (codex)
REASON: "-hf repos stay with adapter 3" is broader than the rule: by name only colpali/colmodernvbert -hf; ColQwen -hf needs model_type colqwen2.
EVIDENCE: :446-455.
SCOPE: §2.1 text.

## Q5 (RemoteVisionRetrieval)
VERIFIED: _DefaultRemoteVisionProfile.validate_multivector returns None (:670-671), so any dimension passes; only jina is checked against 128. The runtime must serve POST {base_url}/pooling for
- query: {"model", "input": <raw query, no prefix>, "task": "token_embed", "encoding_format": "float"} (:1310-1316);
- image: {"model", "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}]}], "task": "token_embed", "encoding_format": "float"} (:1318-1325), one request per image;
- response {"data": [{"data" or "embedding": 2-D float list}]}, optional usage.total_tokens (:1287-1303, _usage_tokens);
- Bearer auth when key != "x"; fixed 60 s timeout, no client retry (the ingest ladder retries; the query path does not);
- /score optional: RemoteVisionRerank falls back to /pooling + MaxSim on any error (pinned: fork test_vision_runtime_providers.py:415-440).
The client L2-normalises every token (:1302); both ST pipelines contain a Normalize module (third of four, before MultiVectorMask), so local and remote vectors are expected to agree (not measured).

## Per question
- Q1 claim rule: P1-P6 resolve as the table says (clean); notes F3, F12; pins that should prove it: F5.
- Q2 U1: correct and complete; no other reader needs processor non-None; note F9.
- Q3 dimensions: no missed 128-d assumption (fork, vendor and Go); no reader of the processor or the patch helpers outside the old adapter; caller list incomplete: F4.
- Q4 pins: bf16 -> float32 is covered by P7; gaps F5, F6 (OOM ladder), F7, F8, F10 (rerank).
- Q5 remote: accepts any dimension (verified); runtime contract above.

## Verdict: ACCEPT WITH FIXES (F1 blocks U3 as written; F2, F4-F7 before U4)
