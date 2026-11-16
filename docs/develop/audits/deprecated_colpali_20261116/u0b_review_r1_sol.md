# U0b native loader design — review round 1 (sol)

Reviewer: codex gpt-6.1-sol (profile: default). Scope: `u0b_native_loader_design.md` (whole file) and `design.md` §11.
Option A (Q8) is decided and not re-argued. Static reading only; nothing was installed or run. Codex left the tree
unchanged (`git status --short` identical before and after). Every finding below was re-checked by the invoking
reviewer against the cited lines; findings 3-6 were added during that check.

Paths: `ckpt/` = `/home/jo/rf/.cache/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b65b749f3c3c72a06868140d842e04f06/`;
`tf/` = the unpacked transformers 5.23.0 wheel (session scratchpad `tfwheel/x/transformers/`);
`runtime/` = `/home/jo/rf/ragflow_p1/docker/jina_runtime/` (read-only).

## Impact checked

- CodeGraph/Serena: not applicable. The design touches Python files outside the indexed Go tree (the runtime image and
  checkpoint code), so consumers were enumerated by reading.
- `runtime/server.py` model surface (complete): construction `AutoModel.from_pretrained` + `MODEL.to(DEVICE)` +
  `MODEL.eval()` (`:104-107`); CPU fallback `MODEL.to("cpu", dtype=torch.float32)` and restore
  `MODEL.to(DEVICE, dtype=DTYPE)` (`:297-301`); `MODEL.encode_text(texts=batch, task="retrieval",
  prompt_name="query"|"passage", return_multivector=…, return_numpy=True)` (`:318-324`);
  `MODEL.encode_image(images=batch, task="retrieval", return_multivector=True, return_numpy=True)` (`:341-346`).
  No direct processor or tokenizer use. Output consumed via `_to_numpy` (`:250-253`), which accepts tensors or arrays.
  Endpoints reaching the model: `/embed` (single vector, mode default `passage`, `:116`, `:382`), `/pooling` (query
  multivector `:407`, image multivector `:420`), `/score` (query, image and **passage** multivectors, `:441-478`).
- `server.py` imports (`:17-32`): no `peft`, no `qwen-vl-utils`, no `einops`.
- In-process adapter 1 (`rag/llm/vision_retrieval_model.py`): uses only `from_pretrained`, `eval`, device moves,
  `encode_image`, `encode_text`; out of scope for this step as the design says.
- Remote path read in full: `ckpt/modeling_jina_embeddings_v4.py` (processor, forward, pooling, `_process_batches`,
  `encode_*`, `from_pretrained`), `ckpt/custom_lora_module.py`, `ckpt/adapters/adapter_config.json`,
  `ckpt/config.json`, `ckpt/preprocessor_config.json`, frozen `ckpt/qwen2_5_vl.py` (rotary `:876-887`, text-model
  hidden-state collection `:1484-1539`, `get_rope_index` `:1721-1890`).
- Safetensors headers: adapter 1518 BF16 tensors, 506 per task (36x7 targets x A/B = 504 + projector A/B = 2), no bias
  or embedding/lm_head adapters; base checkpoint 826 keys, `multi_vector_projector.{weight,bias}` BF16, no `lm_head`.

## Findings

### F1 — R5 omits `mm_token_type_ids`; native forward then uses 1D positions for image tokens
- UNIT: R5 and §6 ("Settled by reading").
- VERDICT: FAIL (High).
- REASON: The stated call `model.model(input_ids, attention_mask, pixel_values, image_grid_thw, use_cache=False)`
  does not pass `mm_token_type_ids`, so transformers 5.23 never computes the multimodal 3D RoPE positions.
- EVIDENCE: `tf/models/qwen2_5_vl/modeling_qwen2_5_vl.py:1129-1133` (`can_compute_mrope` requires
  `mm_token_type_ids is not None`), `:1160-1162` (else `position_ids = None`), `:795-798` (text model then uses
  `arange` on all three axes). The 5.23 processor does produce the field: `processing_qwen2_5_vl.py:33`
  (`return_mm_token_type_ids = True`), `processing_utils.py:725-726`. Frozen path computes 3D positions explicitly:
  `ckpt/modeling_jina_embeddings_v4.py:183-197`. For images (t=1) the 5.23 `get_rope_index` (`:1011-1034`) yields the
  same positions as the frozen one, so passing the field is sufficient.
- Failure scenario: every page multivector is encoded with sequential instead of grid positions; the gate would fail
  with `JinaDrift`, but the design currently states this path is settled.
- SCOPE: R5 and §6 text; pass the processor's `mm_token_type_ids` by keyword (or the processor output dict whole);
  add a unit pin that the image forward receives a non-null `mm_token_type_ids` / produces non-sequential positions
  for a 2x2+ grid. Text-only inputs are unaffected (frozen text positions `cumsum(mask)-1` equal `arange` for right
  padding).

### F2 — Equivalence gate does not cover passage text or batched (padded) inputs
- UNIT: §5 equivalence gate.
- VERDICT: FAIL (Medium).
- REASON: "about 20 pages and 20 queries" exercises neither the `Passage:` prefix nor batches with unequal lengths,
  yet production serves both.
- EVIDENCE: design `:68-71`; `runtime/server.py:116,382` (`/embed` defaults to passage), `:474-478` (`/score` passage
  multivectors), `:185-187` (batches of `MAX_BATCH_SIZE`, default 8); prefix selection
  `ckpt/modeling_jina_embeddings_v4.py:33,105-108,385-389`; batch branch `:357-371` (padding rows removed only when
  more than one item), positions per row under padding (`ckpt/qwen2_5_vl.py:1884-1890` vs
  `tf/…/modeling_qwen2_5_vl.py:1000-1037`).
- Failure scenario: a loader that always prefixes `Query:` or mishandles padded rows in a batch passes the gate and
  ships wrong `/embed` passage vectors or wrong `/score` text scores.
- SCOPE: §5 only: add passage fixtures (single vector and multivector), batches of unequal-length texts and of
  different-size pages (batch > 1), and singleton requests.

### F3 — Requirement range admits transformers versions the design never verified
- UNIT: §4.
- VERDICT: FAIL (Medium).
- REASON: `transformers>=5.15,<6` lets a rebuild resolve any 5.x, while every load-bearing fact (rename map, position
  computation, `mm_token_type_ids`, rope "default" handling, hidden-state tying) was read on 5.23.0 only.
- EVIDENCE: design `:55`; `tf/conversion_mapping.py:136-137,1015-1019`; `tf/…/modeling_qwen2_5_vl.py:928-937,1117-1163`;
  `tf/models/qwen2_vl/image_processing_qwen2_vl.py:128-131` (a processor-call path already announced for removal
  "in v5.23" shows this surface moves between minors).
- Failure scenario: an image rebuild picks 5.2x with a changed position or rename path; the runtime loads and drifts
  without the gate having run on that version.
- SCOPE: §4: pin the exact version the equivalence gate passed on (e.g. `transformers==5.23.0`), and state that a
  version bump re-runs the gate.

### F4 — Output contract of `encode_text`/`encode_image` is stated as "numpy arrays in the same shapes"
- UNIT: §3 step 4, R7.
- VERDICT: FAIL (Low).
- REASON: The remote returns three different shapes, and R7's "keeps rows where the mask is true" holds only for the
  non-numpy branch.
- EVIDENCE: `ckpt/modeling_jina_embeddings_v4.py:357-371,455-479,527-556`: single vector + numpy → `[N,2048]`;
  one multivector + numpy → `[1,L,128]` (unfiltered, no padding); several multivectors → `return_numpy` forced False,
  list of `[L_i,128]` tensors with padding rows removed. Outputs are float32 because `F.normalize` under autocast
  promotes; `server.py` `_to_numpy` (`:250-253`) accepts lists of arrays or tensors.
- Failure scenario: an implementation that stacks multivectors into one padded array either fails on unequal lengths
  or returns zero rows into `/pooling`.
- SCOPE: §3/R7 wording; a unit pin on the three return shapes with hand-made tensors.

### F5 — Projector must be a registered submodule of the object `server.py` moves
- UNIT: §3 (loader shape), R4/R10.
- VERDICT: FAIL (Low).
- REASON: The design adds "our own `nn.Linear`" without saying it lives inside the module that `MODEL.to(...)` and
  `MODEL.eval()` act on; the CPU fallback moves the model with a dtype change.
- EVIDENCE: `runtime/server.py:104-107,297-301`; design `:30,47-48`.
- Failure scenario: after an OOM fallback the backbone is on CPU/float32 and the projector stays on CUDA/bf16 →
  device-mismatch error on every fallback request.
- SCOPE: §3: the returned object is one `nn.Module` holding backbone and projector; one unit pin that `.to()` moves both.

### F6 — Key checks must use the loader's report, not a raw key diff; layer diagnosis needs a local reference
- UNIT: §3 step 2, §5 key-map pin and `JinaDrift` diagnosis.
- VERDICT: FAIL (Low).
- REASON: (a) The checkpoint has no `lm_head.weight` (tied, `config.json` `tie_word_embeddings: true`); a raw
  "native keys minus checkpoint keys" check reports it missing, while the transformers loading report removes the tied
  alias. (b) "Diagnose layer by layer" cannot be done through the production HTTP egress, which exposes only final
  embeddings.
- EVIDENCE: checkpoint index (826 keys, no `lm_head`); `tf/modeling_utils.py` tied-key handling (cited by Codex at
  `:2530-2619,4619-4622`, not re-read line by line); `runtime/server.py:372-488` (no intermediate outputs).
- Failure scenario: (a) startup refusal or a red unit pin on a correct load; (b) a `JinaDrift` that cannot be localised.
- SCOPE: §3/§5 wording: the key pin excludes tied aliases (or uses `output_loading_info`); the diagnosis step names
  a local 4.57.6 reference environment (lab-side, not production) for intermediate-layer comparison.

## Verified clean

- R1: 5.23 maps `Qwen2_5_VLForConditionalGeneration` to the Qwen2VL rename (`tf/conversion_mapping.py:136-137,
  1015-1019`); checkpoint layout `model.layers` 432 / `visual.*` 390 matches.
- R2: `Qwen2_5_VLConfig` accepts `rope_scaling` with `rope_type: default` and keeps `mrope_section`; the native rotary
  uses its own default init when `rope_type == "default"` (`tf/…/modeling_qwen2_5_vl.py:496-504`). Keep
  `image_token_id`, `vision_start_token_id`, `vision_end_token_id` (native defaults equal the checkpoint values).
- R3 (Q2): merge `W += (alpha/r)·B@A` is algebraically equal to `MultiAdapterLinear` in eval: scale 32/32 = 1
  (`custom_lora_module.py:153-156`; no rslora/DoRA, empty rank/alpha patterns), dropout 0.1 is identity in eval
  (`_process_batches` calls `self.eval()`, `:339`), `lora_bias: false` and no bias tensors, base bias untouched,
  targets = 252 language linears + projector, visual excluded. Not bit-identical in bf16 (the remote adds a
  separately rounded low-rank term); the design already leaves that to the gate. An exact alternative, if the gate
  misses, is an unmerged side path `base(x) + B(A(x))` without peft.
- R5 hidden state (Q3): frozen copy appends after the final norm (`ckpt/qwen2_5_vl.py:1526-1530`); native
  `last_hidden_state` is post-norm (`:851-854`) and `hidden_states[-1]` is tied to it
  (`tf/utils/output_capturing.py:310-379`). Equivalent once F1 is fixed.
- R6, R8, R9, R10 match the remote (`modeling_jina_embeddings_v4.py:42-119,226-251,341-356,420-453`); pixel-value
  padding is undone before the forward (`:180-184`).
- §11 citations checked: rotary `ROPE_INIT_FUNCTIONS[self.rope_type]` (`ckpt/qwen2_5_vl.py:878-887`),
  `rope_config_validation` (`:230`), sdpa fallback (`modeling_jina_embeddings_v4.py:572-573`).
- §4 resolution: transformers 5.23 requires Python >=3.11 (base image 3.11 ok), torch >=2.6 (cu124 2.6.0 ok),
  huggingface-hub >=1.31,<3, safetensors >=0.8 (existing `<1` range resolves), accelerate >=1.1 (existing range
  resolves). Keep `torchvision` (fast image processor); dropping `peft`, `qwen-vl-utils` (and `einops`) removes nothing
  `server.py` imports.

## Tests touched

None (design review).

## Verdict

ACCEPT WITH FIXES — F1 (High) and F2/F3 (Medium) must be fixed in the design before code; F4-F6 are wording/pin
additions.
