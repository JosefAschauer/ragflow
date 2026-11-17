# U0b design draft: load jina-embeddings-v4 without its remote code (transformers 5)

Status: **v1.1 after sol r1** (`u0b_review_r1_sol.md`, ACCEPT WITH FIXES; F1-F6 folded in). Q8 = A (operator, 2026-11-16).
It implements option A of `design.md` §11. Written 2026-11-16 by the lab session from static
reading of the checkpoint at `853c867b65b749f3c3c72a06868140d842e04f06` (host cache
`/home/jo/rf/.cache/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b…`, hereafter `ckpt/`) and of the
transformers 5.23.0 wheel. Nothing was run.

## 1. Impact checked

- **Consumers of the runtime:** `docker/jina_runtime/server.py` calls only two model methods (fork, read-only):
  - `MODEL.encode_text(texts, task="retrieval", prompt_name="query"|"passage", return_multivector=…, return_numpy=True)`
    (`:312-330`);
  - `MODEL.encode_image(images, task="retrieval", return_multivector=True, return_numpy=True)` (`:333-352`).
  It also moves the model between devices for the CPU fallback (`MODEL.to(...)`, `:300-310`).
- **Lab path:** the lab reaches the runtime over HTTP only (`ragflow-go-egress-jina-egress-1`). No lab code changes;
  the HTTP contract (`/embed`, `/pooling`, `/health`) is unchanged.
- **In-process adapter 1** (`rag/llm/vision_retrieval_model.py:323-325`, fork and vendor) reuses this loader later
  (RC-162). Out of scope for the first step.

## 2. What the remote code does that we must reproduce

Everything below is from `ckpt/modeling_jina_embeddings_v4.py` unless noted.

| # | Behaviour | Source | Native replacement |
|---|---|---|---|
| R1 | Backbone: Qwen2.5-VL-3B, frozen copy of the 4.5x modeling | `qwen2_5_vl.py` | `transformers.Qwen2_5_VLForConditionalGeneration` (5.x). The 4.x key layout of `ckpt/model-*.safetensors` (`model.layers` 432, `visual.blocks` 384) is renamed by 5.23 itself (`conversion_mapping.py:1015-1019`). |
| R2 | Config: `config.json` has no `model_type` and `architectures: ["JinaEmbeddingsV4Model"]` | `config.json` | Build `Qwen2_5_VLConfig.from_dict(json)` explicitly (it has `text_config` and `vision_config`), drop the jina-only keys, set `attn_implementation="sdpa"`. Never `AutoConfig` (that needs `auto_map` → remote code). |
| R3 | Task LoRA: `MultiAdapterLinear` per task (`retrieval`, `text-matching`, `code`), r 32, alpha 32 (scale 1.0), dropout off in eval; targets q/k/v/o/gate/up/down of the language model and `multi_vector_projector`; visual excluded | `custom_lora_module.py`; `ckpt/adapters/adapter_config.json` | Merge the `retrieval` pair at load: `W += (alpha/r) · B_retrieval @ A_retrieval` for every target, computed in float32, stored in the model dtype. Keys: `base_model.model.model.language_model.layers.N.….lora_{A,B}.retrieval.weight` (506 per task) and `base_model.model.multi_vector_projector.lora_{A,B}.retrieval.weight`. Only `retrieval` is used by the runtime. |
| R4 | Projector: `nn.Linear(2048 → 128)` with bias | `:206-216`; keys `multi_vector_projector.{weight,bias}` | Our own `nn.Linear`, loaded from `ckpt/model-*.safetensors` by key (the native class reports them as unexpected keys and drops them, so read them with `safetensors` directly). |
| R5 | Hidden states: `output_hidden_states=True`, take `hidden_states[-1]`; `position_ids, rope_deltas = model.get_rope_index(...)` passed explicitly; `use_cache=False` | `:172-203` | Call the native `model.model(**processor_output, use_cache=False)`, i.e. `input_ids`, `attention_mask`, `pixel_values`, `image_grid_thw` **and `mm_token_type_ids`** (sol r1 F1: without it `can_compute_mrope` is false, `modeling_qwen2_5_vl.py:1129-1133`, positions fall back to `arange` on all three axes, :795-798, and every page is encoded with sequential instead of grid positions; the 5.23 processor returns the field, `processing_qwen2_5_vl.py:33`). Take `last_hidden_state`: in 5.23 that is the output after the final norm (`modeling_qwen2_5_vl.py:851`), and `hidden_states[-1]` is tied to it by default (`utils/output_capturing.py:318-379`), so it matches the frozen copy. Do **not** call `get_rope_index` ourselves: its 5.23 signature requires `mm_token_type_ids` (`modeling_qwen2_5_vl.py:928-937`); let the native forward compute the 3D positions, as the frozen copy's explicit call computed the default ones. |
| R6 | Single vector: masked mean over the image span (`vision_start` … `vision_end`, inclusive) for pages, over the attention mask for text; then L2-normalise. Matryoshka truncation only when `truncate_dim` is set (the runtime never sets it; `config.truncate_dim` is null) | `:226-251`, `:350-356` | Same arithmetic in our code. |
| R7 | Multi vector: projector over all hidden states, L2-normalise, multiply by the attention mask | `:253-265`, `:357-361` | Same, with the remote's three return shapes (sol r1 F4): single vector `[N, 2048]`; one multivector `[1, L, 128]`; several multivectors a list of `[L_i, 128]` with the padding rows removed (the remote forces `return_numpy=False` there). |
| R8 | Text input: `"{Query|Passage}: {text}"`, padding `longest`, truncation at `min(max_length, 32768)` | `:33`, `:95-120`, `encode_text` | Same strings via the tokenizer. |
| R9 | Image input: the fixed prompt `<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>Describe the image.<|im_end|>\n`, `Qwen2VLImageProcessor` with `max_pixels 602112`, `min_pixels 3136`; the processor is loaded with `use_fast=True` | `:42-89`, `ckpt/preprocessor_config.json` | Native `Qwen2_5_VLProcessor` (5.x) built from `ckpt/` with the processor class given explicitly, not through the config's `auto_map`. Per-image `pixel_values` padding (`:67-87`) exists only for batching and is undone again (`:180-184`); the native path passes the flat `pixel_values` and `image_grid_thw` as the processor returns them. |
| R10 | Mixed precision: `torch.autocast(bfloat16)` around the forward | `:342-345` | Same autocast; weights in `HF_RUNTIME_DTYPE`. |

## 3. Loader shape

One module, `jina_v4_native.py`, next to `server.py` in the runtime image (and later shared with adapter 1). It returns
one `nn.Module` that holds the backbone and the projector as registered submodules, so `server.py`'s `MODEL.to(cpu,
float32)` fallback and its restore move both (sol r1 F5):

1. `snapshot_download(repo, revision=HF_RUNTIME_REVISION, allow_patterns=[weights, config, tokenizer, preprocessor,
   adapters/*])`. A revision is required (Q6): startup fails without one.
2. Config (R2), model `from_pretrained(path, config=cfg, dtype=…, attn_implementation="sdpa")`. Startup fails if the
   **loading report** (not a raw key diff) names a missing key, or an unexpected key other than
   `multi_vector_projector.*`. Tied weights (`lm_head`, absent from the checkpoint) are not missing (sol r1 F6a).
3. Projector (R4), LoRA merge (R3). Startup fails if any `retrieval` LoRA key has no target, or a target has no pair.
4. `encode_text` / `encode_image` with the signatures `server.py` calls, returning numpy arrays in the same shapes, so
   `server.py` changes only its model construction (`:81-110`) and `trust_remote_code` disappears.

Named failure states: `KeyMismatch` (step 2/3), `RevisionMissing` (step 1), `JinaDrift` (the equivalence gate).

## 4. Requirements change

`docker/jina_runtime/requirements.txt` (lab copy for the second instance):
- `transformers==5.23.0` (sol r1 F3: every load-bearing fact was read on 5.23.0; a version bump re-runs the gate),
  `huggingface_hub>=1.31,<2`, `tokenizers>=0.23.1,<0.24`, `safetensors>=0.8`;
- keep `torchvision` (the 5.23 image processor needs it);
- drop `peft` (the merge needs only tensors) and `qwen-vl-utils` if nothing else imports them (check `server.py`);
- drop the silent `flash-attn` install line from the Dockerfile; sdpa is what production runs today (§11).
- torch from the cu124 index is 2.6.0 today; check the transformers 5.x torch floor at resolve time.

## 5. Pins and gate

- **Unit (CPU, tiny):** none of the following downloads a model.
  - LoRA merge on a 4×4 linear: merged output equals `base(x) + B(A(x))`.
  - Key-map check: given the key list of `ckpt/model.safetensors.index.json` and the native model's state-dict keys,
    every checkpoint key maps, and the only leftovers are the two projector keys.
  - Single-vector pooling: image-span mask and text mask on hand-made tensors equal the reference formulas.
  - Revision required: no revision → `RevisionMissing`.
- **Equivalence gate (GPU, the §8 U0 check, operator OK):** 4.57 runtime (production, read-only through the egress)
  against the native loader on the second instance, same revision. Fixtures (sol r1 F2): about 20 pages, 20 queries and
  20 passages; passages in both output modes (single vector for `/embed`, multivector for `/score`); batches of
  unequal-length texts and of pages of different sizes (`server.py` sends up to 8), and single-item requests. Equal token counts,
  per-token cosine mean ≥ 0.999 and min ≥ 0.99, single-vector cosine ≥ 0.999, identical MaxSim top-5. A miss is
  `JinaDrift`: diagnose layer by layer (embeddings, first block, last hidden state) before changing anything. The
  production endpoints return final embeddings only, so the layer-by-layer reference is a local transformers 4.57.6
  environment loading the same revision with the remote code (sol r1 F6b), run on CPU outside the production
  container.
- **Position pin (R5, sol r1 F1):** a unit check that the forward receives `mm_token_type_ids` and that the 3D positions
  for one image equal `get_rope_index` of the frozen code on the same input.
- **Shape pin (R7, sol r1 F4)** and **device pin (sol r1 F5):** `.to()` moves the projector with the backbone.
- **Hidden-state pin (R5):** the gate's per-token comparison covers it. A failure localised to the positions of image
  tokens points at the 3D rope positions; a uniform one at the norm.

### 5.1 Gate outcome and amendments (2026-11-17, implementation on `lab/u0b-jina-native`)

- **Batch size.** The U0b verdict is the run at batch size 1, which is what production serves
  (`HF_RUNTIME_MAX_BATCH_SIZE=1`); the native instance defaults to 1 as well. The padded-batch run (native batch size 8
  against production's singletons) is a recorded measurement, not a pass condition: bf16 attention over a padded batch
  rounds differently from the same item alone, so padded page multivectors drift from singletons on any runtime
  (measured 2026-11-17: page multivector token cosine min 0.07, 12 of 20 top-5 lists differ, single vectors ≥ 0.9997).
- **Runtime identity.** The gate decides that the two URLs reach two runtimes by identity: distinct URLs, and the
  native `/health` names its loader and process instance, which the reference must not repeat. Bit-identical outputs
  from two proven-distinct runtimes are a PASS; output equality is recorded, not used as a guard.
- **Changes against R3/R1 found by the gate** (each localised on CUDA, pinned and mutation-checked):
  - R3: the LoRA stays an unmerged side path (`base(x) + lora_B(lora_A(x)) * alpha/r`, as `MultiAdapterLinear`
    computes it). A load-time merge rounds `W + B @ A` once in bf16 and diverges from layer 0.
  - R1: the vision attention runs as one sdpa call over the whole patch sequence with a boolean block-diagonal mask,
    as the frozen sdpa class does; 5.23's per-window calls round differently in bf16.
  - The gate's reference must be in its loaded state: production's CPU-fallback restore cast its fp32 rotary buffers
    to bf16 (RC-185); the first gate runs compared against that degraded state.
- **Result.** Against a freshly started production runtime (0 fallbacks), all 161 native outputs at batch size 1 are
  bit-identical to production (`u0b_gate_20261117d_reeval/`, re-evaluated offline with the identity rule; identity
  proven by the paired batch-8 run, whose native outputs changed while the reference's stayed bit-identical).

## 6. Open points for the review

- Whether 5.x's fast image processor resizes exactly like the 4.57 path used in production (R9). The gate measures it;
  if it differs, choose the processor that matches and record why.
- Settled by reading (R5): `get_rope_index` changed its signature in 5.x, so the loader leaves positions to the native
  forward; the post-norm hidden state is `last_hidden_state`.
- Whether the LoRA merge in bf16 storage costs measurable precision against the unmerged float path; the gate decides.
