"""U0b JinaDrift diagnosis: the vision tower alone, frozen 4.57 code against native 5.23, on real gate pages (CPU).

Modes (each in its own image, network none, HF cache read-only, memory capped):
  inputs  <out>          native image: pixel_values / image_grid_thw of gate pages 0 and 1 (processor parity is exact)
  attn    <out>          4.57 image: the ViT attention class the remote's from_pretrained path instantiates
  run     <side> <out>   side frozen (4.57 image, the checkpoint's qwen2_5_vl.py) or native (5.23 image): visual.*
                         weights only; patch_embed, every block and the merger output, in fp32 and in bf16 (bf16 weights
                         under bf16 autocast, as the runtime runs)
  compare <out>          host or either image: per-token cosine and relative error per captured tensor
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np

SNAPSHOT = Path(
    "/root/.cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b65b749f3c3c72a06868140d842e04f06"
)
LAB = Path(__file__).resolve().parent.parent
PAGES = ["page_00.png", "page_01.png"]


def visual_state_dict(torch):
    from safetensors import safe_open

    weight_map = json.loads((SNAPSHOT / "model.safetensors.index.json").read_text())["weight_map"]
    tensors = {}
    for key, shard in weight_map.items():
        if key.startswith("visual."):
            with safe_open(str(SNAPSHOT / shard), framework="pt") as handle:
                tensors[key[len("visual."):]] = handle.get_tensor(key)
    return tensors


def frozen_module():
    spec = importlib.util.spec_from_file_location("frozen_qwen2_5_vl", SNAPSHOT / "qwen2_5_vl.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def inputs(out: str) -> None:
    from PIL import Image

    sys.path.insert(0, "/app")
    import jina_v4_native as jn

    processor = jn.build_processor(str(SNAPSHOT))
    arrays = {}
    for name in PAGES:
        batch = jn.process_images(processor, [Image.open(LAB / "gate" / "pages" / name).convert("RGB")])
        arrays[f"{name}/pixel_values"] = batch["pixel_values"].float().numpy()
        arrays[f"{name}/image_grid_thw"] = batch["image_grid_thw"].numpy()
        print(name, tuple(batch["pixel_values"].shape), batch["image_grid_thw"].tolist())
    np.savez(Path(out) / "inputs.npz", **arrays)


def attn(out: str) -> None:
    import torch
    from transformers import AutoConfig
    from transformers.utils import is_flash_attn_2_available

    config = AutoConfig.from_pretrained(str(SNAPSHOT), trust_remote_code=True)
    before = {"top": config._attn_implementation, "vision": config.vision_config._attn_implementation,
              "text": config.text_config._attn_implementation}
    # The remote's from_pretrained (modeling_jina_embeddings_v4.py:568-575) passes attn_implementation="sdpa" when
    # flash-attn is unavailable; 4.57's from_pretrained assigns it with `config._attn_implementation = ...`.
    requested = "sdpa" if not is_flash_attn_2_available() else "flash_attention_2"
    config._attn_implementation = requested
    after = {"top": config._attn_implementation, "vision": config.vision_config._attn_implementation,
             "text": config.text_config._attn_implementation}
    frozen = frozen_module()
    with torch.device("meta"):
        model = frozen.Qwen2_5_VLForConditionalGeneration(config)
    visual = next(m for name, m in model.named_modules() if name.endswith("visual"))
    result = {"flash_attn_available": is_flash_attn_2_available(), "requested": requested, "config_before": before,
              "config_after": after, "vit_attention_class": type(visual.blocks[0].attn).__name__,
              "vit_config_attn": visual.config._attn_implementation}
    print(json.dumps(result, indent=1))
    (Path(out) / "attn_457.json").write_text(json.dumps(result, indent=1) + "\n")


def build(side: str, torch):
    raw = json.loads((SNAPSHOT / "config.json").read_text())
    if side == "frozen":
        frozen = frozen_module()
        vision_config = frozen.Qwen2_5_VLVisionConfig(**raw["vision_config"])
        vision_config._attn_implementation = os.environ.get("FROZEN_VIT_ATTN", "sdpa")
        model = frozen.Qwen2_5_VisionTransformerPretrainedModel(vision_config)
    else:
        sys.path.insert(0, "/app")
        import jina_v4_native as jn
        from transformers.models.qwen2_5_vl.modeling_qwen2_5_vl import Qwen2_5_VisionTransformerPretrainedModel

        vision_config = jn.build_config(raw).vision_config
        vision_config._attn_implementation = os.environ.get("NATIVE_VIT_ATTN", "sdpa")
        model = Qwen2_5_VisionTransformerPretrainedModel._from_config(vision_config)
    state = visual_state_dict(torch)
    missing, unexpected = model.load_state_dict(state, strict=False)
    missing = [k for k in missing if "inv_freq" not in k]
    if missing or unexpected:
        raise SystemExit(f"{side}: missing {missing} unexpected {unexpected}")
    model.eval()
    if side == "native" and os.environ.get("NATIVE_VIT_MASKED_SDPA") == "1":
        sys.path.insert(0, "/app")
        import jina_v4_native as jn

        jn.use_masked_vision_sdpa(model)
        return model, type(model.blocks[0].attn).__name__ + "+masked_sdpa"
    return model, type(model.blocks[0].attn).__name__


def run(side: str, out: str) -> None:
    import torch

    torch.manual_seed(0)
    data = np.load(Path(out) / "inputs.npz")
    model, attn_class = build(side, torch)
    device = os.environ.get("VIT_DEVICE", "cpu")
    print(side, "attention class", attn_class, "device", device)
    kernels: dict[str, int] = {}
    for precision in os.environ.get("VIT_PRECISIONS", "fp32,bf16").split(","):
        # Parameters only: from_pretrained(dtype=bf16) leaves the rotary inv_freq buffer in fp32, and the frozen code
        # builds its position arange in the buffer's dtype, so casting buffers too would not be what production runs.
        for parameter in model.parameters():
            parameter.data = parameter.data.to(torch.float32 if precision == "fp32" else torch.bfloat16)
        assert all(b.dtype == torch.float32 for n, b in model.named_buffers() if "inv_freq" in n)
        model.to(device)  # like server.py's MODEL.to(DEVICE): device only, buffers keep their dtype
        captured = {}
        hooks = [model.patch_embed.register_forward_hook(lambda m, i, o: captured.__setitem__("patch_embed", o))]
        for index, block in enumerate(model.blocks):
            hooks.append(block.register_forward_hook(lambda m, i, o, index=index: captured.__setitem__(f"block{index:02d}", o)))
        hooks.append(model.merger.register_forward_hook(lambda m, i, o: captured.__setitem__("merger", o)))
        arrays = {}
        for name in PAGES:
            pixel_values = torch.from_numpy(data[f"{name}/pixel_values"]).to(device)
            grid = torch.from_numpy(data[f"{name}/image_grid_thw"]).to(device)
            captured.clear()
            with torch.no_grad(), torch.autocast(torch.device(device).type, dtype=torch.bfloat16, enabled=precision == "bf16"):
                if device.startswith("cuda") and not kernels:
                    from torch.profiler import ProfilerActivity, profile

                    with profile(activities=[ProfilerActivity.CUDA]) as prof:
                        output = model(pixel_values, grid_thw=grid)
                        torch.cuda.synchronize()
                    for event in prof.key_averages():
                        name_l = event.key.lower()
                        if any(t in name_l for t in ("fmha", "flash", "attention", "efficient", "softmax", "sdpa")):
                            kernels[event.key[:140]] = int(event.count)
                else:
                    output = model(pixel_values, grid_thw=grid)
            output = getattr(output, "pooler_output", output)  # 5.23 returns a model output; the merged tokens
            arrays[f"{name}/output"] = output.float().cpu().numpy()
            for key, value in captured.items():
                value = value[0] if isinstance(value, tuple) else value
                value = getattr(value, "last_hidden_state", value)
                arrays[f"{name}/{key}"] = value.float().cpu().numpy()
        for hook in hooks:
            hook.remove()
        tag = side + ("_masked" if side == "native" and os.environ.get("NATIVE_VIT_MASKED_SDPA") == "1" else "")
        suffix = "_cuda" if device.startswith("cuda") else ""
        np.savez(Path(out) / f"{tag}{suffix}_{precision}.npz", **arrays)
        print(side, precision, "saved", len(arrays))
    if kernels:
        print(json.dumps({"side": side, "attention_kernels": kernels}, indent=1))
        (Path(out) / f"kernels_{side}{'_masked' if os.environ.get('NATIVE_VIT_MASKED_SDPA') == '1' else ''}.json").write_text(json.dumps(kernels, indent=1))


def compare(out: str) -> None:
    def cos_rows(a, b):
        a, b = a.astype(np.float64), b.astype(np.float64)
        return (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-30)

    report = {}
    for precision in ("fp32", "bf16"):
        frozen = np.load(Path(out) / f"frozen_{precision}.npz")
        native = np.load(Path(out) / f"native_{precision}.npz")
        for key in sorted(frozen.files):
            if key not in native.files:
                report[f"{precision}/{key}"] = "missing on native"
                continue
            a, b = frozen[key], native[key]
            if a.shape != b.shape:
                report[f"{precision}/{key}"] = f"shape {a.shape} vs {b.shape}"
                continue
            c = cos_rows(a.reshape(-1, a.shape[-1]), b.reshape(-1, b.shape[-1]))
            rel = float(np.linalg.norm(a - b) / max(np.linalg.norm(a), 1e-30))
            report[f"{precision}/{key}"] = {"cos_mean": float(c.mean()), "cos_min": float(c.min()),
                                            "rows_below_0.99": int((c < 0.99).sum()), "rows": int(c.size), "rel_l2": rel}
    (Path(out) / "compare.json").write_text(json.dumps(report, indent=1) + "\n")
    for key, value in report.items():
        if isinstance(value, dict):
            print(f"{key:36s} cos_mean {value['cos_mean']:.6f} cos_min {value['cos_min']:.6f} "
                  f"bad {value['rows_below_0.99']:5d}/{value['rows']:5d} rel_l2 {value['rel_l2']:.2e}")
        else:
            print(key, value)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "run":
        run(sys.argv[2], sys.argv[3])
    else:
        {"inputs": inputs, "attn": attn, "compare": compare}[mode](sys.argv[2])
