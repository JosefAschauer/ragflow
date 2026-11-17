"""U0b JinaDrift diagnosis, cycle 2: the language model's first decoder layers on a real page sequence (GPU).

The vision towers are bit-identical on CUDA once the loader uses the masked sdpa form (vision_tower_compare.py), yet
page multivectors still drift. This feeds both language models identical, production-faithful inputs (input
embeddings with the frozen tower's image features scattered in, 3D positions from the frozen get_rope_index) and
compares every layer output. Only the first N_LAYERS decoder layers are loaded (about 0.6 GB in bf16).

Modes:
  inputs <vit npz> <out>        4.57 image (CPU): remote processor + frozen get_rope_index + embed_tokens rows
  run <variant> <out>           variant frozen (4.57 image, unmerged LoRA as MultiAdapterLinear computes it under
                                autocast), native_merged (5.23 image, the loader's merge), native_unmerged (5.23 image,
                                the same unmerged side path as frozen); CUDA, bf16 parameters, bf16 autocast
  compare <out>                 any python with numpy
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
N_LAYERS = int(os.environ.get("LM_LAYERS", "4"))
IMAGE_TOKEN_ID = 151655


def frozen_module():
    spec = importlib.util.spec_from_file_location("frozen_qwen2_5_vl", SNAPSHOT / "qwen2_5_vl.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def checkpoint_tensors(prefixes):
    from safetensors import safe_open

    weight_map = json.loads((SNAPSHOT / "model.safetensors.index.json").read_text())["weight_map"]
    out = {}
    for key, shard in weight_map.items():
        if key.startswith(prefixes):
            with safe_open(str(SNAPSHOT / shard), framework="pt") as handle:
                out[key] = handle.get_tensor(key)
    return out


def inputs(vit_npz: str, out: str) -> None:
    import torch
    from PIL import Image
    from transformers import AutoProcessor

    from types import SimpleNamespace

    processor = AutoProcessor.from_pretrained(str(SNAPSHOT), trust_remote_code=True, use_fast=True)
    frozen = frozen_module()
    owner = next(c for c in vars(frozen).values() if isinstance(c, type) and "get_rope_index" in vars(c))
    raw = json.loads((SNAPSHOT / "config.json").read_text())
    stub = SimpleNamespace(config=SimpleNamespace(vision_config=SimpleNamespace(**raw["vision_config"]),
                                                  image_token_id=raw["image_token_id"], video_token_id=raw["video_token_id"],
                                                  vision_start_token_id=raw["vision_start_token_id"]))
    embed = checkpoint_tensors(("model.embed_tokens.",))["model.embed_tokens.weight"]  # bf16
    vit = np.load(vit_npz)
    arrays = {}
    for name in PAGES:
        batch = processor.process_images([Image.open(LAB / "gate" / "pages" / name).convert("RGB")])
        input_ids = batch["input_ids"]
        position_ids, _ = owner.get_rope_index(stub, input_ids=input_ids, image_grid_thw=batch["image_grid_thw"],
                                               attention_mask=batch["attention_mask"])
        embeds = embed[input_ids[0]].clone()  # bf16, as the embedding lookup returns
        image = torch.from_numpy(vit[f"{name}/output"]).to(torch.bfloat16)
        mask = input_ids[0] == IMAGE_TOKEN_ID
        assert int(mask.sum()) == image.shape[0], (int(mask.sum()), image.shape)
        embeds[mask] = image
        arrays[f"{name}/inputs_embeds"] = embeds.float().numpy()
        arrays[f"{name}/position_ids"] = position_ids.numpy()
        arrays[f"{name}/attention_mask"] = batch["attention_mask"].numpy()
        print(name, tuple(embeds.shape), "image tokens", int(mask.sum()))
    np.savez(Path(out) / "lm_inputs.npz", **arrays)


class UnmergedLora:
    """MultiAdapterLinear's forward for one task under autocast: base(x) + lora_B(lora_A(x)) * scaling."""

    def __init__(self, torch, base, a, b, scaling):
        self.base, self.scaling = base, scaling
        self.a = torch.nn.Linear(a.shape[1], a.shape[0], bias=False)
        self.b = torch.nn.Linear(b.shape[1], b.shape[0], bias=False)
        self.a.weight.data, self.b.weight.data = a.clone(), b.clone()

    def __call__(self, x, *args, **kwargs):
        result = self.base(x)
        dtype = result.dtype
        x = x.to(self.a.weight.dtype)
        return (result + self.b(self.a(x)) * self.scaling).to(dtype)


def lora_pairs(layers):
    from safetensors import safe_open

    path = SNAPSHOT / "adapters" / "adapter_model.safetensors"
    out = {}
    with safe_open(str(path), framework="pt") as handle:
        for key in handle.keys():
            if ".retrieval." not in key or "language_model.layers." not in key:
                continue
            layer = int(key.split("language_model.layers.")[1].split(".")[0])
            if layer >= layers:
                continue
            target = key.split("base_model.model.model.language_model.")[1].split(".lora_")[0]  # layers.N.self_attn.q_proj
            side = "A" if ".lora_A." in key else "B"
            out.setdefault(target, {})[side] = handle.get_tensor(key)
    return out


def build(variant: str, torch):
    raw = json.loads((SNAPSHOT / "config.json").read_text())
    text = dict(raw["text_config"])
    text.update(num_hidden_layers=N_LAYERS, vocab_size=16)  # inputs_embeds are given; no embedding table needed
    if variant == "frozen":
        frozen = frozen_module()
        config = frozen.Qwen2_5_VLTextConfig(**text)
        config._attn_implementation = "sdpa"
        model = frozen.Qwen2_5_VLTextModel(config)
    else:
        sys.path.insert(0, "/app")
        import jina_v4_native as jn
        from transformers.models.qwen2_5_vl.modeling_qwen2_5_vl import Qwen2_5_VLTextModel

        full = dict(raw)
        full["text_config"] = text
        config = jn.build_config(full).text_config
        config._attn_implementation = "sdpa"
        model = Qwen2_5_VLTextModel._from_config(config)
    state = {k[len("model."):]: v for k, v in checkpoint_tensors(("model.layers.", "model.norm.")).items()
             if not k.startswith("model.layers.") or int(k.split(".")[2]) < N_LAYERS}
    missing, unexpected = model.load_state_dict(state, strict=False)
    missing = [k for k in missing if "inv_freq" not in k and not k.startswith("embed_tokens")]
    if missing or unexpected:
        raise SystemExit(f"{variant}: missing {missing} unexpected {unexpected}")
    pairs = lora_pairs(N_LAYERS)
    modules = dict(model.named_modules())
    if variant == "native_merged":
        # the loader's former load-time merge (9f49144aa and earlier): W += B @ A in float32, stored once
        with torch.no_grad():
            for target, ab in pairs.items():
                weight = modules[target].weight
                weight.copy_((weight.float() + ab["B"].float() @ ab["A"].float()).to(weight.dtype))
    elif variant == "native_loader":
        sys.path.insert(0, "/app")
        import jina_v4_native as jn

        for target, ab in pairs.items():  # the loader's own side path (LoraLinear via attach_lora)
            jn.attach_lora(model, target, ab["A"], ab["B"], 1.0)
    else:
        for target, ab in pairs.items():
            parent_name, attr = target.rsplit(".", 1)
            parent = modules[parent_name]
            base = parent._modules.pop(attr)
            wrapper = UnmergedLora(torch, base, ab["A"], ab["B"], 1.0)
            # keep base, A and B registered so the bf16 cast and .to("cuda") reach them; the plain attribute
            # makes the layer call the wrapper
            for suffix, module in (("base", base), ("a", wrapper.a), ("b", wrapper.b)):
                parent.add_module(f"_lora_{attr}_{suffix}", module)
            parent.__dict__[attr] = wrapper
    model.eval()
    return model, type(model.layers[0].self_attn).__name__, len(pairs)


def run(variant: str, out: str) -> None:
    import torch
    from torch.profiler import ProfilerActivity, profile

    data = np.load(Path(out) / "lm_inputs.npz")
    model, attn_class, n_lora = build(variant, torch)
    for parameter in model.parameters():  # from_pretrained(dtype=bf16): parameters bf16, rotary buffer fp32
        parameter.data = parameter.data.to(torch.bfloat16)
    model.to("cuda")
    print(variant, attn_class, "lora targets", n_lora, "rotary", [(n, b.dtype) for n, b in model.named_buffers() if "inv_freq" in n][:1])
    captured, arrays, kernels = {}, {}, {}
    hooks = [layer.register_forward_hook(lambda m, i, o, n=n: captured.__setitem__(f"layer{n:02d}", o[0] if isinstance(o, tuple) else o))
             for n, layer in enumerate(model.layers)]
    hooks.append(model.norm.register_forward_hook(lambda m, i, o: captured.__setitem__("norm", o)))
    for name in PAGES:
        embeds = torch.from_numpy(data[f"{name}/inputs_embeds"]).to(torch.bfloat16)[None].cuda()
        position_ids = torch.from_numpy(data[f"{name}/position_ids"]).cuda()
        attention_mask = torch.from_numpy(data[f"{name}/attention_mask"]).cuda()
        kwargs = dict(inputs_embeds=embeds, attention_mask=attention_mask, position_ids=position_ids, use_cache=False)
        if variant == "frozen":
            kwargs["task_label"] = "retrieval"
        captured.clear()
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
            with profile(activities=[ProfilerActivity.CUDA]) as prof:
                model(**kwargs)
                torch.cuda.synchronize()
        for event in prof.key_averages():
            key = event.key.lower()
            if any(t in key for t in ("fmha", "flash", "attention", "efficient", "softmax")):
                kernels[event.key[:140]] = int(event.count)
        for key, value in captured.items():
            arrays[f"{name}/{key}"] = value.float().cpu().numpy()[0]
    for hook in hooks:
        hook.remove()
    np.savez(Path(out) / f"lm_{variant}.npz", **arrays)
    print(json.dumps({"variant": variant, "attention_kernels": kernels}, indent=1))


def compare(out: str) -> None:
    def cos(a, b):
        a, b = a.astype(np.float64), b.astype(np.float64)
        return (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-30)

    ref = np.load(Path(out) / "lm_frozen.npz")
    image = {}
    inputs_npz = np.load(Path(out) / "lm_inputs.npz")
    for variant in ("native_unmerged", "native_loader", "native_merged"):
        path = Path(out) / f"lm_{variant}.npz"
        if not path.exists():
            continue
        other = np.load(path)
        for key in sorted(ref.files):
            a, b = ref[key], other[key]
            c = cos(a, b)
            print(f"{variant:16s} {key:22s} bitwise {np.array_equal(a, b)!s:5s} max|d| {np.abs(a - b).max():9.3g} "
                  f"cos_min {c.min():.5f} rows<0.999 {(c < 0.999).sum():4d}/{c.size}")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "inputs":
        inputs(sys.argv[2], sys.argv[3])
    elif mode == "run":
        run(sys.argv[2], sys.argv[3])
    else:
        compare(sys.argv[2])
