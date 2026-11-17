"""jina-embeddings-v4 on transformers' own Qwen2.5-VL class, without the checkpoint's remote code.

The checkpoint ships a frozen copy of the transformers 4.5x Qwen2.5-VL modeling that does not build on
transformers 5. This module loads the same weights into the native `Qwen2_5_VLForConditionalGeneration`,
keeps the `retrieval` LoRA adapter as a side path on its targets, adds the 128-d multi-vector projector,
and reproduces the remote `encode_text` / `encode_image` contract (prompts, pooling, return shapes).
Design: docs/develop/audits/deprecated_colpali_20261116/u0b_native_loader_design.md (v1.1).
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Iterable, Mapping

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from safetensors import safe_open
from torch import nn
from transformers import (
    Qwen2_5_VLConfig,
    Qwen2_5_VLForConditionalGeneration,
    Qwen2_5_VLProcessor,
    Qwen2Tokenizer,
    Qwen2VLImageProcessor,
    Qwen2VLVideoProcessor,
)

TASK = "retrieval"
PREFIX = {"query": "Query", "passage": "Passage"}
TEXT_MAX_LENGTH = 32768
DEFAULT_BATCH_SIZE = 8
IMAGE_PROMPT = "<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>Describe the image.<|im_end|>\n"
PROJECTOR_PREFIX = "multi_vector_projector."
PROJECTOR_KEYS = ("multi_vector_projector.weight", "multi_vector_projector.bias")
ADAPTER_DIR = "adapters"

# Everything the native path reads. No `*.py`: the checkpoint's remote code is never fetched.
ALLOW_PATTERNS = [
    "config.json",
    "model.safetensors.index.json",
    "model-*.safetensors",
    f"{ADAPTER_DIR}/adapter_config.json",
    f"{ADAPTER_DIR}/adapter_model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "added_tokens.json",
    "special_tokens_map.json",
    "preprocessor_config.json",
]

# Keys of the checkpoint's config.json that belong to the remote JinaEmbeddingsV4Config (or name the remote
# classes and the flash-attention request), not to Qwen2_5_VLConfig.
JINA_ONLY_CONFIG_KEYS = frozenset(
    {
        "_name_or_path",
        "architectures",
        "auto_map",
        "task_names",
        "matryoshka_dims",
        "truncate_dim",
        "multi_vector_projector_dim",
        "single_vector_pool_strategy",
        "_attn_implementation",
    }
)

# The processor's output keys that the backbone's forward consumes. `mm_token_type_ids` is what makes the
# native forward compute the 3D (temporal, height, width) rope positions for image tokens.
FORWARD_KEYS = ("input_ids", "attention_mask", "pixel_values", "image_grid_thw", "mm_token_type_ids")

_LORA_KEY = re.compile(r"^base_model\.model\.(?P<target>.+)\.lora_(?P<side>[AB])\.(?P<task>[^.]+)\.weight$")


class RevisionMissing(RuntimeError):
    """No pinned checkpoint revision was given; the runtime refuses to load an unpinned checkpoint."""


class KeyMismatch(RuntimeError):
    """The checkpoint or the adapter does not map onto the native model exactly."""


def resolve_snapshot(repo_id: str, revision: str | None) -> str:
    if not (revision or "").strip():
        raise RevisionMissing(
            f"A pinned revision is required to load {repo_id!r} (set HF_RUNTIME_REVISION to a commit hash)."
        )
    from huggingface_hub import constants, snapshot_download

    # huggingface_hub 1.33's snapshot_download does not turn HF_HUB_OFFLINE into local_files_only: for a commit
    # hash it still lists the repo tree unless a 1.x tree cache exists, and fails offline.
    return snapshot_download(
        repo_id=repo_id,
        revision=revision.strip(),
        allow_patterns=ALLOW_PATTERNS,
        local_files_only=constants.HF_HUB_OFFLINE,
    )


def build_config(raw: Mapping[str, Any]) -> Qwen2_5_VLConfig:
    """Native config from the checkpoint's config.json, never through AutoConfig (that follows auto_map)."""
    return Qwen2_5_VLConfig.from_dict({k: v for k, v in raw.items() if k not in JINA_ONLY_CONFIG_KEYS})


def check_loading_report(info: Mapping[str, Any]) -> None:
    """Refuse a load whose report names anything except the projector, which the native class does not hold."""
    missing = sorted(info.get("missing_keys") or ())
    mismatched = sorted(k[0] for k in (info.get("mismatched_keys") or ()))
    errors = list(info.get("error_msgs") or ())
    unexpected = sorted(k for k in (info.get("unexpected_keys") or ()) if not k.startswith(PROJECTOR_PREFIX))
    if missing or mismatched or errors or unexpected:
        raise KeyMismatch(
            f"checkpoint does not map onto Qwen2_5_VLForConditionalGeneration: missing={missing} "
            f"mismatched={mismatched} unexpected={unexpected} errors={errors}"
        )


def load_projector(snapshot: str, *, in_features: int, out_features: int, dtype: torch.dtype) -> nn.Linear:
    with open(os.path.join(snapshot, "model.safetensors.index.json"), encoding="utf-8") as fh:
        weight_map = json.load(fh)["weight_map"]
    tensors: dict[str, torch.Tensor] = {}
    for key in PROJECTOR_KEYS:
        shard = weight_map.get(key)
        if shard is None:
            raise KeyMismatch(f"checkpoint has no {key}")
        with safe_open(os.path.join(snapshot, shard), framework="pt") as handle:
            tensors[key[len(PROJECTOR_PREFIX):]] = handle.get_tensor(key)
    projector = nn.Linear(in_features, out_features, bias=True, dtype=dtype)
    expected = {"weight": tuple(projector.weight.shape), "bias": tuple(projector.bias.shape)}
    got = {name: tuple(t.shape) for name, t in tensors.items()}
    if got != expected:
        raise KeyMismatch(f"projector shapes {got} != {expected}")
    projector.load_state_dict({name: t.to(dtype) for name, t in tensors.items()}, strict=True)
    return projector


def lora_scale(adapter_config: Mapping[str, Any]) -> float:
    """alpha / r for a plain LoRA; any variant the side path does not reproduce is refused."""
    unsupported = {
        "use_rslora": bool(adapter_config.get("use_rslora")),
        "use_dora": bool(adapter_config.get("use_dora")),
        "lora_bias": bool(adapter_config.get("lora_bias")),
        "fan_in_fan_out": bool(adapter_config.get("fan_in_fan_out")),
        "rank_pattern": bool(adapter_config.get("rank_pattern")),
        "alpha_pattern": bool(adapter_config.get("alpha_pattern")),
        "bias": adapter_config.get("bias", "none") != "none",
        "peft_type": adapter_config.get("peft_type") != "LORA",
    }
    flagged = sorted(name for name, bad in unsupported.items() if bad)
    if flagged:
        raise KeyMismatch(f"adapter config not supported by the LoRA side path: {flagged}")
    return float(adapter_config["lora_alpha"]) / float(adapter_config["r"])


def parse_lora_keys(keys: Iterable[str], task: str = TASK) -> dict[str, dict[str, str]]:
    """Map target module name -> {"A": key, "B": key} for one task; refuse keys of an unknown shape."""
    pairs: dict[str, dict[str, str]] = {}
    for key in keys:
        match = _LORA_KEY.match(key)
        if match is None:
            raise KeyMismatch(f"adapter key of unknown shape: {key}")
        if match["task"] != task:
            continue
        pairs.setdefault(match["target"], {})[match["side"]] = key
    unpaired = sorted(target for target, sides in pairs.items() if set(sides) != {"A", "B"})
    if unpaired:
        raise KeyMismatch(f"LoRA targets without an A/B pair for {task!r}: {unpaired}")
    if not pairs:
        raise KeyMismatch(f"adapter has no {task!r} weights")
    return pairs


def expected_lora_targets(module_names: Iterable[str], adapter_config: Mapping[str, Any]) -> set[str]:
    """The Linear modules the adapter config targets (PEFT matches a string pattern with fullmatch)."""
    target = re.compile(adapter_config["target_modules"])
    exclude_pattern = adapter_config.get("exclude_modules")
    exclude = re.compile(exclude_pattern) if exclude_pattern else None
    return {
        name
        for name in module_names
        if target.fullmatch(name) and not (exclude is not None and exclude.fullmatch(name))
    }


def check_lora_coverage(
    pairs: Mapping[str, Any], modules: Mapping[str, nn.Module], adapter_config: Mapping[str, Any]
) -> None:
    linear_names = [name for name, module in modules.items() if isinstance(module, nn.Linear)]
    expected = expected_lora_targets(linear_names, adapter_config)
    no_target = sorted(set(pairs) - set(linear_names))
    no_pair = sorted(expected - set(pairs))
    not_targeted = sorted(set(pairs) - expected - set(no_target))
    if no_target or no_pair or not_targeted:
        raise KeyMismatch(
            f"LoRA does not cover the targets exactly: no_target={no_target} no_pair={no_pair} "
            f"not_targeted={not_targeted}"
        )


class LoraLinear(nn.Module):
    """A target Linear with the task LoRA kept as a side path, as the checkpoint's MultiAdapterLinear computes it:
    base(x) + lora_B(lora_A(x)) * scaling, each term rounded on its own. Merging B @ A into W rounds W + delta once
    instead; in bf16 that changes the language model's output from layer 0 on, and long image sequences amplify it
    (U0b gate 2026-11-17, tests/lm_compare.py: unmerged is bit-identical to production on CUDA, merged is not)."""

    def __init__(self, base: nn.Linear, lora_a: torch.Tensor, lora_b: torch.Tensor, scaling: float) -> None:
        super().__init__()
        self.base = base
        self.lora_A = nn.Linear(lora_a.shape[1], lora_a.shape[0], bias=False, device=base.weight.device, dtype=base.weight.dtype)
        self.lora_B = nn.Linear(lora_b.shape[1], lora_b.shape[0], bias=False, device=base.weight.device, dtype=base.weight.dtype)
        with torch.no_grad():
            self.lora_A.weight.copy_(lora_a)
            self.lora_B.weight.copy_(lora_b)
        self.scaling = scaling

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        result = self.base(x)
        result_dtype = result.dtype
        x = x.to(self.lora_A.weight.dtype)
        return (result + self.lora_B(self.lora_A(x)) * self.scaling).to(result_dtype)


def attach_lora(root: nn.Module, path: str, lora_a: torch.Tensor, lora_b: torch.Tensor, scaling: float) -> LoraLinear:
    """Replace the Linear at `path` under `root` with its LoRA side-path wrapper."""
    parent_name, _, attr = path.rpartition(".")
    parent = root.get_submodule(parent_name) if parent_name else root
    base = getattr(parent, attr, None)
    if not isinstance(base, nn.Linear):
        raise KeyMismatch(f"LoRA target {path} is not a Linear of the model")
    if lora_a.shape[0] != lora_b.shape[1] or (lora_b.shape[0], lora_a.shape[1]) != tuple(base.weight.shape):
        raise KeyMismatch(
            f"LoRA shapes for {path}: A{tuple(lora_a.shape)} B{tuple(lora_b.shape)} W{tuple(base.weight.shape)}"
        )
    wrapper = LoraLinear(base, lora_a, lora_b, scaling)
    setattr(parent, attr, wrapper)
    return wrapper


def read_lora(adapter_file: str, pairs: Mapping[str, Mapping[str, str]]) -> dict[str, dict[str, torch.Tensor]]:
    with safe_open(adapter_file, framework="pt") as handle:
        return {target: {side: handle.get_tensor(key) for side, key in sides.items()} for target, sides in pairs.items()}


def build_processor(snapshot: str) -> Qwen2_5_VLProcessor:
    """The processor from its component classes; Qwen2_5_VLProcessor.from_pretrained follows auto_map."""
    tokenizer = Qwen2Tokenizer.from_pretrained(snapshot)
    tokenizer.padding_side = "right"
    return Qwen2_5_VLProcessor(
        image_processor=Qwen2VLImageProcessor.from_pretrained(snapshot),
        tokenizer=tokenizer,
        video_processor=Qwen2VLVideoProcessor.from_pretrained(snapshot),
    )


def process_texts(processor, texts: list[str], *, prefix: str, max_length: int = TEXT_MAX_LENGTH):
    return processor(
        text=[f"{prefix}: {text}" for text in texts],
        return_tensors="pt",
        padding="longest",
        max_length=min(max_length, TEXT_MAX_LENGTH),
        truncation=True,
    )


def process_images(processor, images: list[Image.Image]):
    # The remote pads per-image pixel_values for batching and undoes it before the forward; the flat
    # pixel_values the processor returns are what that forward received.
    return processor(text=[IMAGE_PROMPT] * len(images), images=images, padding="longest", return_tensors="pt")


def _masked_vision_sdpa_forward(self, hidden_states, cu_seqlens, position_embeddings=None, **kwargs):
    """The vision attention as the checkpoint's own code computes it under sdpa: one scaled_dot_product_attention
    over the whole patch sequence with a boolean block-diagonal mask built from cu_seqlens, instead of 5.23's one
    call per window chunk. Equal in exact arithmetic; in bf16 the two round differently, and the ViT's residual
    stream (norms up to ~3e4) amplifies that into per-token page multivector differences."""
    from transformers.models.qwen2_5_vl.modeling_qwen2_5_vl import apply_rotary_pos_emb_vision

    seq_length = hidden_states.shape[0]
    q, k, v = self.qkv(hidden_states).reshape(seq_length, 3, self.num_heads, -1).permute(1, 0, 2, 3).unbind(0)
    cos, sin = position_embeddings
    q, k = apply_rotary_pos_emb_vision(q, k, cos, sin)
    mask = torch.zeros([1, seq_length, seq_length], device=q.device, dtype=torch.bool)
    for i in range(1, len(cu_seqlens)):
        mask[..., cu_seqlens[i - 1] : cu_seqlens[i], cu_seqlens[i - 1] : cu_seqlens[i]] = True
    q, k, v = q.transpose(0, 1), k.transpose(0, 1), v.transpose(0, 1)
    out = F.scaled_dot_product_attention(q.unsqueeze(0), k.unsqueeze(0), v.unsqueeze(0), mask, dropout_p=0.0)
    return self.proj(out.squeeze(0).transpose(0, 1).reshape(seq_length, -1))


def use_masked_vision_sdpa(visual: nn.Module) -> int:
    """Bind the masked-sdpa forward to every vision attention module; returns how many were bound."""
    import types

    count = 0
    for block in visual.blocks:
        block.attn.forward = types.MethodType(_masked_vision_sdpa_forward, block.attn)
        count += 1
    return count


def single_vector(
    hidden_states: torch.Tensor,
    attention_mask: torch.Tensor,
    input_ids: torch.Tensor,
    *,
    vision_start_id: int,
    vision_end_id: int,
) -> torch.Tensor:
    """Masked mean over the image span (vision_start..vision_end inclusive) for pages, else over the mask."""
    if vision_start_id in input_ids[0]:
        starts = torch.where(input_ids == vision_start_id)[1]
        ends = torch.where(input_ids == vision_end_id)[1]
        batch_size, seq_len = input_ids.shape
        positions = torch.arange(seq_len, device=input_ids.device).expand(batch_size, -1)
        image_mask = (positions >= starts.unsqueeze(1)) & (positions <= ends.unsqueeze(1))
        pooled = (hidden_states * image_mask.unsqueeze(-1)).sum(dim=1) / image_mask.sum(dim=1, keepdim=True)
    else:
        pooled = torch.sum(hidden_states * attention_mask.unsqueeze(-1), dim=1) / torch.sum(
            attention_mask, dim=1, keepdim=True
        )
    return F.normalize(pooled, dim=-1)


def multi_vector(projector: nn.Module, hidden_states: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
    return F.normalize(projector(hidden_states), dim=-1) * attention_mask.unsqueeze(-1)


def collect(
    batches: list[tuple[torch.Tensor, torch.Tensor]], *, multivector: bool, return_numpy: bool
) -> np.ndarray | list[torch.Tensor]:
    """The remote's three return shapes: [N, 2048]; one multivector [1, L, 128]; else a list of [L_i, 128]."""
    if multivector and not return_numpy:
        return [emb[mask.bool()] for embeddings, attention_mask in batches for emb, mask in zip(embeddings, attention_mask)]
    if return_numpy:
        return np.concatenate([embeddings.detach().cpu().to(torch.float32).numpy() for embeddings, _ in batches], axis=0)
    return [emb for embeddings, _ in batches for emb in torch.unbind(embeddings)]


class JinaEmbeddingsV4Native(nn.Module):
    """Backbone and projector in one module, so `.to()` and `.eval()` act on both."""

    def __init__(
        self,
        backbone: Qwen2_5_VLForConditionalGeneration,
        projector: nn.Linear,
        processor: Qwen2_5_VLProcessor,
    ) -> None:
        super().__init__()
        self.backbone = backbone
        self.multi_vector_projector = projector
        self.processor = processor
        self.vision_start_id = int(backbone.config.vision_start_token_id)
        self.vision_end_id = int(backbone.config.vision_end_token_id)

    @property
    def device(self) -> torch.device:
        return next(self.parameters()).device

    def _embed(self, batch: Mapping[str, torch.Tensor], *, multivector: bool) -> tuple[torch.Tensor, torch.Tensor]:
        unknown = sorted(set(batch) - set(FORWARD_KEYS))
        if unknown:
            raise ValueError(f"processor returned keys the forward does not take: {unknown}")
        device = self.device
        inputs = {key: value.to(device) for key, value in batch.items()}
        with torch.no_grad(), torch.autocast(device_type=device.type, dtype=torch.bfloat16):
            hidden = self.backbone.model(**inputs, use_cache=False).last_hidden_state
            if multivector:
                embeddings = multi_vector(self.multi_vector_projector, hidden, inputs["attention_mask"])
            else:
                embeddings = single_vector(
                    hidden,
                    inputs["attention_mask"],
                    inputs["input_ids"],
                    vision_start_id=self.vision_start_id,
                    vision_end_id=self.vision_end_id,
                )
        return embeddings, inputs["attention_mask"]

    def _encode(self, items: list[Any], process, *, multivector: bool, return_numpy: bool, batch_size: int):
        if multivector and len(items) > 1:
            return_numpy = False
        self.eval()
        batches = [
            self._embed(process(items[start : start + batch_size]), multivector=multivector)
            for start in range(0, len(items), batch_size)
        ]
        return collect(batches, multivector=multivector, return_numpy=return_numpy)

    def encode_text(
        self,
        texts: str | list[str],
        task: str | None = None,
        max_length: int = TEXT_MAX_LENGTH,
        batch_size: int = DEFAULT_BATCH_SIZE,
        return_multivector: bool = False,
        return_numpy: bool = False,
        truncate_dim: int | None = None,
        prompt_name: str | None = None,
    ):
        _check_supported(task, truncate_dim)
        prompt_name = prompt_name or "query"
        if prompt_name not in PREFIX:
            raise ValueError(f"Invalid prompt_name: {prompt_name}. Must be one of {list(PREFIX)}.")
        return_list = isinstance(texts, list)
        items = texts if return_list else [texts]
        result = self._encode(
            items,
            lambda batch: process_texts(self.processor, batch, prefix=PREFIX[prompt_name], max_length=max_length),
            multivector=return_multivector,
            return_numpy=return_numpy,
            batch_size=batch_size,
        )
        return result if return_list else result[0]

    def encode_image(
        self,
        images: Image.Image | list[Image.Image],
        task: str | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        return_multivector: bool = False,
        return_numpy: bool = False,
        truncate_dim: int | None = None,
    ):
        _check_supported(task, truncate_dim)
        return_list = isinstance(images, list)
        items = images if return_list else [images]
        result = self._encode(
            items,
            lambda batch: process_images(self.processor, batch),
            multivector=return_multivector,
            return_numpy=return_numpy,
            batch_size=batch_size,
        )
        return result if return_list else result[0]


def _check_supported(task: str | None, truncate_dim: int | None) -> None:
    # Only the retrieval adapter is loaded, and the runtime never truncates.
    if task != TASK:
        raise ValueError(f"Only task={TASK!r} is loaded, got {task!r}.")
    if truncate_dim is not None:
        raise ValueError("truncate_dim is not supported by the native loader.")


def load_from_snapshot(
    snapshot: str, *, dtype: torch.dtype, attn_implementation: str = "sdpa"
) -> JinaEmbeddingsV4Native:
    with open(os.path.join(snapshot, "config.json"), encoding="utf-8") as fh:
        raw = json.load(fh)
    config = build_config(raw)
    backbone, info = Qwen2_5_VLForConditionalGeneration.from_pretrained(
        snapshot,
        config=config,
        dtype=dtype,
        attn_implementation=attn_implementation,
        output_loading_info=True,
    )
    check_loading_report(info)
    if attn_implementation == "sdpa":
        # Match the checkpoint's own sdpa vision attention, which production runs: bit-identical in bf16, where 5.23's
        # per-window calls are not (U0b gate 2026-11-17, tests/vision_tower_compare.py).
        use_masked_vision_sdpa(backbone.model.visual)
    projector = load_projector(
        snapshot,
        in_features=config.text_config.hidden_size,
        out_features=int(raw["multi_vector_projector_dim"]),
        dtype=dtype,
    )

    adapter_dir = os.path.join(snapshot, ADAPTER_DIR)
    with open(os.path.join(adapter_dir, "adapter_config.json"), encoding="utf-8") as fh:
        adapter_config = json.load(fh)
    scale = lora_scale(adapter_config)
    adapter_file = os.path.join(adapter_dir, "adapter_model.safetensors")
    with safe_open(adapter_file, framework="pt") as handle:
        pairs = parse_lora_keys(handle.keys())
    modules = dict(backbone.named_modules())
    modules["multi_vector_projector"] = projector
    check_lora_coverage(pairs, modules, adapter_config)

    model = JinaEmbeddingsV4Native(backbone, projector, build_processor(snapshot))
    for target, sides in read_lora(adapter_file, pairs).items():
        path = target if target == "multi_vector_projector" else f"backbone.{target}"
        attach_lora(model, path, sides["A"], sides["B"], scale)
    model.eval()
    return model


def load_jina_v4(
    repo_id: str, revision: str | None, *, dtype: torch.dtype, attn_implementation: str = "sdpa"
) -> JinaEmbeddingsV4Native:
    return load_from_snapshot(
        resolve_snapshot(repo_id, revision), dtype=dtype, attn_implementation=attn_implementation
    )
