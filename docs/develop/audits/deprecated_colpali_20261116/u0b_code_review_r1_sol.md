# U0b native loader — code review round 1 (sol)

Reviewer: codex gpt-6.1-sol (profile: default). Tier: regular.
Scope: `git -C /home/jo/rf/ragflow_go-u0b diff spike/go-qdrant-rc1...lab/u0b-jina-native` (2e9f99455, 76d4b9b04,
490d4de3c; new files under `docker/jina_runtime_lab/` only). Static review: nothing was built, and no lab container
was run. Read-only probes of production: `docker inspect` and `docker exec jina-hf-runtime pip show`. Codex made no
source edits. `git status` gained an untracked `.serena/` (Serena project config created by Codex's LSP use) and
nothing else. Codex ran the 12 pure gate tests (pass) and did not re-run the 44 CPU pins. The invoking reviewer
re-checked every finding below against the cited lines and added F4-F7.

## Impact checked

- Tools: CodeGraph CLI (worktree index present) for callers, callees and impact; source reads for the remote checkpoint
  code and production `server.py`, which are outside the index.
- `jina_v4_native.load_jina_v4` → `resolve_snapshot`, `load_from_snapshot` → `build_config`, `check_loading_report`,
  `load_projector`, `lora_scale`, `parse_lora_keys`, `check_lora_coverage`, `merge_lora`, `read_lora`,
  `build_processor`. Only caller at runtime: `server.py:94` (module import). Readers: the tests.
- `JinaEmbeddingsV4Native.encode_text` / `encode_image` ← `server._encode_text_batch` / `_encode_image_batch` ←
  `/embed`, `/pooling` (text and messages), `/score` (query, image and passage multivectors). The `.to()` and `.eval()`
  surface ← `server.py:95-97` and the CPU fallback `server.py:287,291`.
- Gate: `u0b_gate.main` → `load_fixtures`, `Endpoint.get/post`, `check_health`, `collect`, `save_vectors`, `evaluate`
  → `multivector_metrics`, `single_metrics`, `maxsim`, `top_k`, `*_ok`. Launcher `run_gate.sh`. Readers:
  `tests/test_gate.py`, `tests/gate_stub.py`.
- Remote reference read: `ckpt/modeling_jina_embeddings_v4.py:36-119,137-371,416-609`,
  `ckpt/custom_lora_module.py` (forward), `ckpt/adapters/adapter_config.json`, `ckpt/config.json`,
  `ckpt/preprocessor_config.json`, `ckpt/qwen2_5_vl.py:1484-1539`.
- Production facts (read-only): `jina-hf-runtime` env has `HF_RUNTIME_ATTN_IMPLEMENTATION=flash_attention_2`,
  `HF_RUNTIME_MAX_BATCH_SIZE=1`, no `HF_RUNTIME_REVISION` and no API key. flash-attn is not installed, so the remote
  code falls back to sdpa (`modeling_jina_embeddings_v4.py:572-573`). transformers is 4.57.6. `refs/main` is
  853c867…, written 2026-10-29 13:59:15, 16 s after the container started (13:58:59), so production resolved
  main = 853c867 at start. The egress alias `model-egress` on `ragflow-go-lab_model-egress` forwards to
  `jina-hf-runtime:8080`.

## Findings

### F1 — The 12 GiB cap cannot hold the CPU fallback's float32 model
- UNIT: `compose.jina-native.yml`
- VERDICT: FAIL (Medium; Codex rated it High)
- REASON: A CUDA OOM makes `server.py` move the whole model to the CPU as float32. That is 3.75 B parameters, about
  15.0 GB (14.0 GiB) before activations, which exceeds `mem_limit`/`memswap_limit` 12g. The kernel then OOM-kills the
  container instead of serving the input on the CPU as production does. In a gate run this surfaces as `GateError`, not
  as a false PASS. That, and the short gate fixtures, are why the reviewer rates it Medium. Still, the instance cannot
  reproduce production's fallback contract, and the compose comment sizes the cap for the bf16 load only.
- EVIDENCE: `compose.jina-native.yml:44-45`; `server.py:287`; parameter count from the checkpoint safetensors headers
  (Codex); bf16 ≈ 7.5 GiB per the README.
- SCOPE: compose memory limits and the README resource note. Either raise the cap above the fp32 footprint plus
  headroom (check host `free -g` first; see the host-OOM memory note) or state in the compose and README that this
  instance has no usable CPU fallback. Do not change `server.py`.
- VERIFIED

### F2 — The gate can PASS by comparing the native instance against itself
- UNIT: `gate/u0b_gate.py` main/check_health, `gate/run_gate.sh`
- VERDICT: FAIL (Medium)
- REASON: Nothing rejects `--reference` resolving to the native instance. `run_gate.sh` appends caller arguments after
  its defaults, so `--reference http://ragflow-go-jina-native:8080` overrides them. `/health` carries no loader
  identity, so `check_health` accepts the two identical bodies, and every cosine is 1.0, so the verdict is PASS.
  Codex reproduced this as PASS with exit 0 by probing `main` with identical URLs and mocked collection.
- EVIDENCE: `u0b_gate.py:258-270,303-304`; `run_gate.sh:18-20`.
- SCOPE: the gate only. Refuse equal URLs as `GateInvalid`. Also return `GateInvalid` when every native output is
  bit-identical to the reference: a 5.23 merged-bf16 run against the 4.57 unmerged run cannot be, and this check
  catches an alias or proxy loop that the URL test misses. Add a pin.
- VERIFIED

### F3 — The default run never compares padded model batches, yet its PASS is the U0b verdict
- UNIT: gate procedure (`README.md` "Gate limits", `run_gate.sh`, `compose.jina-native.yml`)
- VERDICT: FAIL (Medium)
- REASON: Production and the instance both run `HF_RUNTIME_MAX_BATCH_SIZE=1`. `server._batched` therefore splits
  every multi-item request into singleton model batches, and the `*_mv_batch` / `*_sv_batch` cells repeat the singleton
  cells. Design §5 (sol r1 F2) requires batches of unequal-length texts and of different-size pages. Only an optional
  second run (`JINA_NATIVE_MAX_BATCH_SIZE=8` plus `--allow-batch-mismatch`) covers them, and neither the README nor the
  report marks that run as required. As a result, a loader that mishandles padded rows (pooling over pad tokens, 3D
  positions under right padding, the masked multivector list) can pass the default run. Production does not pad
  today, so this is a coverage gap in the design gate, not a live-path defect.
- EVIDENCE: `README.md:93-96`; `compose.jina-native.yml` `HF_RUNTIME_MAX_BATCH_SIZE: "${JINA_NATIVE_MAX_BATCH_SIZE:-1}"`;
  `server.py:175-177`; `u0b_gate.py:39-40,231-236`; design §5.
- SCOPE: README and launcher. Either declare U0b PASS = both runs PASS, recording the native `batch_size` in the
  report and making the verdict refuse a batch-1-only pair, or record in the design that padded batches are out of
  U0b scope while production runs batch 1. No loader change.
- VERIFIED

### F4 — Batched cells have no MaxSim top-5 check
- UNIT: `gate/u0b_gate.py:evaluate`
- VERDICT: FAIL (Low; Codex rated it Medium)
- REASON: The top-5 ranking uses only `query_mv_single` against `page_mv_single`. The batch cells get only per-token
  cosine checks. Codex's probe built near-duplicate page vectors and swapped two batched rows: the verdict was PASS while
  the top-5 order differed. Every batch row must already clear cosine ≥ 0.999 mean and ≥ 0.99 min, so only near-ties
  can flip, which is why the reviewer rates it Low. It becomes material once the padded run from F3 counts toward the
  verdict.
- EVIDENCE: `u0b_gate.py:147-156`.
- SCOPE: `evaluate`: repeat the page top-5 check for `query_mv_batch` × `page_mv_batch`; add a pin.
- VERIFIED

### F5 — A shape or length mismatch in `evaluate` exits 1, the JinaDrift code, with no report
- UNIT: `gate/u0b_gate.py:main`/`evaluate`
- VERDICT: FAIL (Low)
- REASON: The `zip(..., strict=True)` calls raise `ValueError` when the two sides return different item counts, for
  example an endpoint that drops an image in a multi-image message. `main` does not catch it, so the run exits 1, which
  `run_gate.sh` and the docstring define as JinaDrift, and `u0b_gate_report.json` is not written. This is not a false
  PASS. It is a mislabelled failure without its report.
- EVIDENCE: `u0b_gate.py:132,140,157-159,338-343`.
- SCOPE: catch in `main` → verdict `GateError` (exit 3) with the report written; or record a count mismatch as a
  per-fixture failure.
- VERIFIED

### F6 — The base image is the mutable production tag
- UNIT: `Dockerfile`
- VERDICT: FAIL (Low)
- REASON: `FROM rf-jina-hf-runtime:latest` follows whatever production rebuilds under that tag (torch, torchvision,
  fastapi). The README records the digest, but the build does not enforce it, so a later lab rebuild can change the
  torch numerics under a gate PASS recorded against the old base.
- EVIDENCE: `Dockerfile:5`; README table row "Image".
- SCOPE: `FROM rf-jina-hf-runtime@sha256:<digest>` (or a lab-local retag), README.
- VERIFIED

### F7 — The gate does not verify that both sides serve the same revision (precondition only)
- UNIT: gate procedure
- VERDICT: NOTE (Low)
- REASON: Production loads unpinned `main`. It is 853c867 today: `refs/main` was written 16 s after the container
  started. Neither `/health` nor the gate records the revision, and the cache also holds snapshot 737fa5c. A later
  production restart after `main` moves would turn the gate into a cross-revision comparison. That would most likely
  produce a false JinaDrift, not a false PASS.
- EVIDENCE: `docker inspect jina-hf-runtime` (no `HF_RUNTIME_REVISION`); `refs/main` mtime vs `State.StartedAt`;
  `u0b_gate.py:258-270`.
- SCOPE: README runbook step: before the gate, record production's `StartedAt` and `refs/main` in the report or out
  dir. No code change required.
- VERIFIED

## Verified clean

- Q1, numerics path (`jina_v4_native.py` vs `ckpt/modeling_jina_embeddings_v4.py`):
  - R1/R2: native class; config filtered by `JINA_ONLY_CONFIG_KEYS`; `_attn_implementation: flash_attention_2` dropped.
    sdpa matches production, which has no flash-attn.
  - R3: `alpha/r` = 1.0; unsupported variants are refused; the coverage check covers 252 language linears plus the
    projector, with visual excluded by the PEFT fullmatch semantics. Lines 212-219 merge in float32 and round to the
    weight dtype once. Dropout is a no-op in eval.
  - R4: projector read by key, shape-checked, and registered in the module (F5 of r1). `.to()` therefore moves it
    (`test_to_moves_projector_with_backbone`).
  - R5: `backbone.model(**inputs, use_cache=False).last_hidden_state` is post-norm, matching the remote
    `hidden_states[-1]` (`qwen2_5_vl.py:1526-1530`). `mm_token_type_ids` is forwarded, and the rope pin goes through
    the forward and checks the field (`test_jina_v4_native.py:458-468`).
  - R6: image span `vision_start..vision_end` inclusive or a masked text mean, then `normalize`, the same order as
    remote `:226-251`.
  - R7: projector → normalize → × mask. All three return shapes match remote `:357-371`, and
    `return_numpy` is forced off for more than one multivector.
  - R8: `"{Query|Passage}: text"`, padding longest, truncation at min(max_length, 32768).
  - R9: fixed image prompt; the flat `pixel_values` equal the remote's pad-then-unpad result.
  - R10: autocast bf16 around the forward and pooling.
  - Device moves happen per batch through `self.device`.
- Residual (not a finding, the design defers it to the gate, §6 and sol r1 R3): in bf16 the merge rounds `W + Δ`
  once. Where an element of Δ is under half a bf16 ULP of W, the merge drops it, whereas the remote adds a separately
  rounded low-rank branch. `test_bf16_merge_projector_and_forward` asserts the implementation's own formula on tiny
  random weights, so it cannot measure this. If the GPU gate shows JinaDrift that is uniform over all tokens, the first
  suspect is this merge. sol r1's fallback is an unmerged `base(x) + B(A(x))` side path. A CPU-only measurement on the
  real tensors before the GPU window would be cheap: per target, the fraction of elements unchanged by the merge and
  ‖round(W+Δ)−(W+Δ)‖/‖Δ‖.
- Q2: `diff -u` against production `server.py` touches only the import and the model-construction block
  (`:29-33`, `:78-97`). The handlers, request models, auth, `_ensure_serviceable`, the CPU fallback, `/health`,
  `/embed`, `/pooling`, `/score` and the response bodies are unchanged byte for byte. Real response bytes were not
  observed.
- Q3, other gate checks:
  - Thresholds equal design §5: 0.999 / 0.99 / 0.999 and top-5.
  - Failure handling: NaN fails every `>=` or `<=` comparison, a token-count or dim mismatch fails, non-200 responses
    and transport errors give `GateError` (exit 3), a health failure gives `GateInvalid` (exit 2), and fixture page
    hashes are checked.
  - Default endpoints are distinct, and `model-egress` resolves to production through the egress.
  - Production needs no API key.
- Q4: compose.jina-native.yml was checked.
  - Network: own internal network.
  - HF cache: `/home/jo/rf/.cache` bind-mounted read-only, not ragflow_p1.
  - Offline and pinning: `HF_HUB_OFFLINE=1`, the revision pinned to 853c867, and `restart: "no"`.
  - Memory: capped (see F1), with no ragflow_p1 mount.
  - Image: the Dockerfile builds offline from local wheels and runs `pip check`, and the gate container joins only the
    two internal networks.

## Tests touched

None. Codex ran the 12 pure gate tests (pass). The 44 CPU pins in the image were not re-run by the reviewer.

## Verdict

SHIP WITH FIXES. Before the GPU window: F2 (self-comparison guard), and F3 (decide whether the padded run is required
and make the report enforce it), plus F1 (raise the cap or document that the instance has no CPU fallback). F4-F6 are
cheap hardening. F7 is a runbook step. The real-weight GPU gate remains the acceptance criterion for the numerics.
