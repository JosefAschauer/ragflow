# Jina runtime, lab copy: native loader on transformers 5.23.0 (U0b)

A lab copy of production's `docker/jina_runtime` (ragflow_p1, read-only reference) that serves
`jinaai/jina-embeddings-v4` without the checkpoint's remote code. Design:
`docs/develop/audits/deprecated_colpali_20261116/u0b_native_loader_design.md` v1.1 (option A of `design.md` section 11).
The HTTP contract (`/health`, `/embed`, `/pooling`, `/score`) is production's, unchanged.

## What differs from production

| | Production (`jina-hf-runtime`) | This copy |
|---|---|---|
| Model construction | `AutoModel.from_pretrained(..., trust_remote_code=True)`: the checkpoint's frozen 4.5x Qwen2.5-VL copy, PEFT task adapters | `jina_v4_native.load_jina_v4`: transformers' own `Qwen2_5_VLForConditionalGeneration`, the `retrieval` LoRA kept as a side path on each target (`LoraLinear`: `base(x) + lora_B(lora_A(x)) * alpha/r`, as the checkpoint's `MultiAdapterLinear` computes it), projector loaded by key and wrapped the same way; no `*.py` is fetched (`ALLOW_PATTERNS`) |
| Revision | `HF_RUNTIME_REVISION` optional (unset in production: loads `main`) | required: unset raises `RevisionMissing` before anything is fetched (Q6) |
| Attention | `HF_RUNTIME_ATTN_IMPLEMENTATION=flash_attention_2` set, flash-attn not installed, remote code silently uses sdpa | sdpa by default; flash-attn is not installed, so asking for it fails at load |
| Vision attention | frozen `Qwen2_5_VLVisionSdpaAttention`: one sdpa call over the whole patch sequence with a boolean block-diagonal mask (4.57 picks it: config `flash_attention_2` is overridden to `sdpa` and propagated to the vision sub-config) | the same form, bound over 5.23's per-window sdpa calls (`use_masked_vision_sdpa`). Both are equal in exact arithmetic, but in bf16 they round differently, and the ViT's residual stream (norms up to ~3e4) amplifies it: the 2026-11-17 gate saw image-token cosines down to 0.0017. With the masked form the bf16 tower is bit-identical to the frozen one on CPU and on CUDA (gate pages 0 and 1, all 32 blocks and the merger; both sides use the mem-efficient sdpa kernel on CUDA; `tests/vision_tower_compare.py`); in fp32 both forms agree to 2e-5. Pinned against a frozen-code bf16 golden (`tests/fixtures/vit_golden.safetensors`) |
| LoRA | PEFT `MultiAdapterLinear`, unmerged | the same unmerged side path. A load-time merge (`W + B @ A` rounded once in bf16) changes the language model from layer 0 on (cosine min 0.9992 at layer 0 on a page sequence) and the 36 layers amplify it into the page drift the second gate run showed; with the side path the first decoder layers are bit-identical to production on CUDA (gate pages 0 and 1, flash sdpa on both sides; `tests/lm_compare.py`) |
| `HF_RUNTIME_DEVICE_MAP` | supported | removed (the loader builds on the CPU, then `server.py` moves the model) |
| transformers / hub / tokenizers | 4.57.6 / 0.36.2 / 0.22.2 | 5.23.0 (exact pin: every load-bearing fact was read on it; a bump re-runs the gate) / 1.33.0 / 0.23.3 |
| peft, qwen-vl-utils, einops | installed (imported only by the remote code) | uninstalled |
| CPU fallback on a GPU OOM | moves the model to the CPU as float32 (about 15 GB of host memory) | off in the lab instance (`HF_RUNTIME_CPU_FALLBACK=0` in the compose file): a GPU OOM answers 503, which the gate reports as `GateError`. The float32 model fits neither the instance's 12 GiB cap nor the host |
| Image | `python:3.11-slim` + cu124 torch at build time, network | base pinned by image ID `sha256:1ba661f0e60e…` (production's `rf-jina-hf-runtime`) through the lab tag `ragflow-go-jina-base:1ba661f0e60e`; `build.sh` refuses any other ID; offline build from `./wheels`, `HF_HUB_OFFLINE=1` |

`server.py` differs from production's only in the model construction block, its import, and the `HF_RUNTIME_CPU_FALLBACK`
switch (default on, as in production; three lines in `_encode_with_cpu_fallback`). It also fixes RC-185 in the
fallback's moves: `_place_model` moves the model and casts parameters only, so buffers keep the dtype they were
loaded with. Production restores with `MODEL.to(DEVICE, dtype=DTYPE)`, which turns the fp32 rotary `inv_freq`
buffers into bf16 for every later request; the U0b diagnosis (`tests/e2e_stream.py`) showed the live production
vectors are exactly a fresh load with that cast.

Facts found while building it:
- `Qwen2_5_VLProcessor.from_pretrained(<snapshot>)` follows the checkpoint's `auto_map` and asks to run remote code;
  the loader builds the processor from its component classes (tokenizer, image and video processor) instead.
- huggingface_hub 1.33's `snapshot_download` does not turn `HF_HUB_OFFLINE` into `local_files_only`: for a commit hash
  it still lists the repo tree (a 1.x tree cache is absent from a cache written by hub 0.36) and fails offline. The
  loader passes `local_files_only` when offline.
- The "incorrect regex pattern" tokenizer warning appears under 4.57.6 as well (the checkpoint's `config.json` has no
  `model_type`); tokenization is identical (processor parity below).

## Build (offline)

```bash
# wheels/ is not committed; fill it with exactly these files (PyPI, sha256 checked against https://pypi.org/pypi/<pkg>/<ver>/json):
docker/jina_runtime_lab/build.sh
```

A local image has no repo digest, so BuildKit cannot resolve `FROM rf-jina-hf-runtime@sha256:…`. `build.sh` tags the
production image as `ragflow-go-jina-base:1ba661f0e60e` only when its image ID is the pinned one, checks the tag's ID
before every build, and refuses otherwise; the Dockerfile builds `FROM` that tag.

| Wheel | sha256 |
|---|---|
| transformers-5.23.0-py3-none-any.whl | 018e82fd07490ad5bb58414f65e31576033dc7f36bed10c574843f69b90991bf |
| huggingface_hub-1.33.0-py3-none-any.whl | 04e434b06e100eddbce9a6e817d72693a7884b10a79bd67ab48080d5c07eb899 |
| tokenizers-0.23.3-cp310-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl | 376851d22bcf9d650a5c3090bb83e6cf9e895fbf0595369fa4cd43c1f69b5f87 |
| hf_xet-1.8.0-cp38-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl | 29dab7c904cd1914a0439c6e1306c12c7497c8bd32290fbe563ebf51ca4b6d6d |
| httpx-0.28.1-py3-none-any.whl | d909fcccc110f8c7faf814ca82a9a4d816bc5a6dbfea25d6591d6985b8ba59ad |
| httpcore-1.0.9-py3-none-any.whl | 2d400746a40668fc9dec9810239072b40b4484b640a8c38fd654a024c7a1bf55 |
| typer-0.29.1-py3-none-any.whl | 00dbc549c13428bec1be55fe1f4d0fb8c6637a310e4f178ef14abe9534ee7b58 |
| shellingham-1.5.4-py2.py3-none-any.whl | 7ecfff8f2fd72616f7481040475a65b2bf8af90a56c89140852d1120324e8686 |
| rich-15.0.0-py3-none-any.whl | 33bd4ef74232fb73fe9279a257718407f169c09b78a87ad3d296f548e27de0bb |
| markdown_it_py-4.3.0-py3-none-any.whl | 7aa1511a46c39138de78d9eba92ce47e63124d8003fc98b3a351909e04239efa |
| mdurl-0.1.2-py3-none-any.whl | 84008a41e51615a49fc9966191ff91509e3c40b939176e643fd50a5c2196b8f8 |
| pygments-2.21.0-py3-none-any.whl | 2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9 |

Everything else (torch 2.6.0+cu124, torchvision 0.21.0+cu124, safetensors 0.8.0, accelerate 1.14.0, fastapi,
uvicorn, numpy, pillow, requests, regex, click, pydantic) comes from the base image; `pip check` runs in the build.

## Tests (CPU, network none, no model download)

```bash
docker/jina_runtime_lab/tests/run_tests.sh            # unit pins for the loader and the gate
```

- `tests/test_jina_v4_native.py`: weights come from a tiny random Qwen2.5-VL saved in the checkpoint's 4.x key layout
  with projector and three task adapters; the real checkpoint contributes its config, key lists and processor files
  (HF cache mounted read-only).
- `tests/fixtures/rope_golden.json`: 3D rope positions from the frozen `get_rope_index` of the checkpoint's code under
  4.57.6, written by `tests/reference_457.py rope-golden` in `rf-jina-hf-runtime:latest` (network none).
- `tests/test_server_e2e.py`: the baked `server.py` over HTTP on the tiny checkpoint (offline, pinned revision,
  batch 3) equals direct loader calls split the same way; the CPU-fallback switch answers a GPU OOM with 503.
- `tests/vision_tower_compare.py` and `tests/lm_compare.py` (diagnosis, not pins): the vision tower and the first
  decoder layers, frozen 4.57 against native 5.23, block by block on CPU or CUDA with identical inputs.
- `tests/measure_merge_residual.py` (evidence for the removed merge, not a pin): the bf16 rounding residual of a load-time merge on the
  real 253 targets, streamed on the CPU. Result 2026-11-16: mean |round(W+Δ) − (W+Δ)| 2.74e-5 = 0.14% of mean |W|
  (0.0194), max 3.8e-3; ‖residual‖/‖Δ‖ 2.6% overall, worst 5.8% (layer 0 `k_proj`), projector 4.7%; 3.3% of elements
  lose their Δ entirely. That residual is why the loader keeps the LoRA unmerged.
- `tests/processor_parity.py`: the 5.23 processor against the 4.57 remote processor on the gate's 40 texts and 20
  pages (dump from `tests/reference_457.py processor-dump`). Result 2026-11-16: identical token ids and grids for all
  inputs, pixel values bit-identical (max abs diff 0.0).

## Second instance and the equivalence gate (needs an operator-granted GPU slot)

```bash
free -g; nvidia-smi            # the load holds the bf16 weights (~7.5 GiB) in host RAM before moving them to the GPU;
                               # the instance is capped at 12 GiB host memory and needs ~8.5 GB of VRAM
docker/jina_runtime_lab/gate/run_gate.sh <out dir>
```

`run_gate.sh` does the whole procedure and stops the instance on exit:
1. records production's `StartedAt` (`docker inspect jina-hf-runtime`) and the host cache's `refs/main` with its mtime
   into `<out>/production_facts.json`, which each report carries (production loads unpinned `main`);
2. starts the instance at `JINA_NATIVE_MAX_BATCH_SIZE=1` (production's batch size, the compose default) and runs the
   gate into `<out>/batch1`: this run is the verdict;
3. restarts it at `JINA_NATIVE_MAX_BATCH_SIZE=8` and runs the gate with `--allow-batch-mismatch` into `<out>/batch8`
   (padded model batches against production singletons): a recorded measurement, not a pass condition. Production
   serves at batch size 1, and bf16 attention over a padded batch rounds differently from the same item alone, so
   padded page multivectors drift from singletons (2026-11-17: token cosine min 0.07, 12 of 20 top-5 lists differ);
4. `u0b_gate.py combine` writes `<out>/u0b_overall.json` with the singleton run's verdict (GateInvalid unless its
   batch sizes are 1/1) and the padded run under `measurements`. The script's exit code is that overall verdict.

`u0b_gate.py reevaluate <run dir> <paired run dir> <out dir>` applies the current rules to a saved run offline; for a
run whose `/health` predates the identity fields, identity comes from a paired run against the same reference URL
at a different native batch size (the native outputs must change, the reference's must stay bit-identical). The
2026-11-17 runs against a freshly started production re-evaluate to PASS with all 161 outputs bit-identical
(`docs/develop/audits/deprecated_colpali_20261116/u0b_gate_20261117d_reeval/`).

`gate/u0b_gate.py` sends the same requests to the instance and to production's runtime through the lab egress
(`model-egress:18080`), checks `/health` on both (same model, dtype, batch size, CUDA), and writes
`u0b_gate_report.json` with per-fixture metrics and a verdict. Fixtures: `gate/texts.json` (20 queries, 20 passages)
and `gate/pages/` (20 pages rendered by `gate/render_pages.py`, sizes 180x270 to 796x1030; four of them, pages 02,
03, 11 and 15, are above the processor's max_pixels of 602112 and get scaled down; sha256 in `pages_manifest.json`).
Besides the verdict, the report splits each page's per-token cosine into image-token and text-token rows and names
the worst token, and `u0b_gate_vectors.npz` keeps both sides' raw outputs for diagnosing a drift offline. The MaxSim
top-5 check runs on the singleton and on the batch cells.

| Verdict | Exit | When |
|---|---|---|
| PASS | 0 | every criterion met |
| JinaDrift | 1 | a criterion missed |
| GateInvalid | 2 | same URL on both sides; `/health` mismatch; runtime identity not proven: the native `/health` must name `loader` (`jina_v4_native`) and `instance` (host:pid:start), and the reference must report neither the native loader nor the same instance. Bit-identical outputs from two proven-distinct runtimes are a PASS |
| GateError | 3 | a request failed (partial data kept), the sides returned different item counts, or the instance did not start |

Gate limits:
- Passage multivectors are observable only through `/score`; the gate's rule there (relative score difference
  <= 1%, identical top-5) is its own, the design sets none.
- The reference requests run on production's shared GPU; an OOM there falls back to its CPU path (float32) and would
  show as drift. A GPU OOM on the instance is a GateError (no CPU fallback there).
- The fixture passages are short (under about 70 tokens); production chunks run far longer.
- server.py's `/score` reports `max(0.0, MaxSim)` (production code, unchanged here).
