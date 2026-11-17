"""U0b JinaDrift diagnosis, cycle 3: each runtime's REAL loaded model and REAL encode_image call, end to end on CUDA,
with the language model streamed to the GPU one decoder layer at a time (the rest of the model stays on the CPU).

  production <out>   rf-jina-hf-runtime image: AutoModel.from_pretrained with production server.py's kwargs
                     (trust_remote_code, dtype bf16, attn_implementation=flash_attention_2, no revision -> main)
  native <out>       ragflow-go-jina-native image: jina_v4_native.load_jina_v4 as the lab server.py calls it
  compare <out> <gate vectors npz>

Each side decodes the gate page PNG the way server.py does (data URL -> PIL RGB) and calls
MODEL.encode_image(images=[img], task="retrieval", return_multivector=True, return_numpy=True) under
torch.inference_mode, as server._encode_image_batch does. Captured: the model inputs, buffer dtypes, the vision
output, the first layer's input embeddings and rotary cos/sin, every decoder layer output, the norm output, the
projector output and the returned multivector. compare first checks each side's returned vector against its own
gate vector for the page (harness faithfulness), then reports the first diverging tensor.
"""

import base64
import json
import os
import sys
from io import BytesIO
from pathlib import Path

import numpy as np

LAB = Path(__file__).resolve().parent.parent
PAGE = os.environ.get("E2E_PAGE", "page_00.png")
PAGE_INDEX = int(PAGE.split("_")[1].split(".")[0])
REPO = "jinaai/jina-embeddings-v4"
REVISION = "853c867b65b749f3c3c72a06868140d842e04f06"


def server_image():
    from PIL import Image

    url = "data:image/png;base64," + base64.b64encode((LAB / "gate" / "pages" / PAGE).read_bytes()).decode()
    _, b64data = url.split(",", 1)  # server._decode_image_url
    return Image.open(BytesIO(base64.b64decode(b64data))).convert("RGB")


def to_np(value):
    import torch

    if isinstance(value, (tuple, list)):
        value = value[0]
    value = getattr(value, "last_hidden_state", value)
    return value.detach().float().cpu().numpy() if isinstance(value, torch.Tensor) else np.asarray(value)


def stream(model, layers, embed, keep_on_gpu, captured, extra_streamed=()):
    """Keep `keep_on_gpu` resident; move each decoder layer and the embedding to the GPU only for its forward."""
    import torch

    for module in keep_on_gpu:
        module.to("cuda")

    def load(module, *args):
        module.to("cuda")

    def unload(module, *args):
        module.to("cpu")

    def after_layer(index):
        def hook(module, inputs, output):  # must return None: a returned value would replace the output
            captured[f"layer{index:02d}"] = to_np(output)
            unload(module)

        return hook

    def first_layer_inputs(module, args, kwargs):
        captured["layer00_input"] = to_np(args[0] if args else kwargs["hidden_states"])
        captured["rope_cos"] = to_np(kwargs["position_embeddings"][0])
        captured["rope_sin"] = to_np(kwargs["position_embeddings"][1])

    for index, layer in enumerate(layers):
        layer.register_forward_pre_hook(load)
        layer.register_forward_hook(after_layer(index))
    layers[0].register_forward_pre_hook(first_layer_inputs, with_kwargs=True)
    for module in (embed, *extra_streamed):
        module.register_forward_pre_hook(load)
        module.register_forward_hook(lambda m, i, o: unload(m))
    torch.cuda.empty_cache()


def buffers(model):
    return {name: str(buf.dtype) for name, buf in model.named_buffers() if "inv_freq" in name}


def production(out: str) -> None:
    import torch
    from transformers import AutoModel

    kwargs = {"trust_remote_code": True, "dtype": torch.bfloat16, "attn_implementation": "flash_attention_2"}
    model = AutoModel.from_pretrained(REPO, **kwargs)  # server.py: MODEL_KWARGS, no revision (main)
    model.eval()
    if os.environ.get("E2E_FALLBACK_ROUNDTRIP") == "1":
        # What production server.py's CPU fallback leaves behind: MODEL.to("cpu", dtype=float32) then
        # MODEL.to(DEVICE, dtype=DTYPE) casts every floating buffer to bf16 (the bf16 parameters round-trip exactly).
        for module in model.modules():
            for name, buf in list(module._buffers.items()):
                if buf is not None and buf.is_floating_point():
                    module._buffers[name] = buf.to(torch.float32).to(torch.bfloat16)
    jina = model.base_model.model  # PeftModel -> LoraModel -> JinaEmbeddingsV4Model
    named = dict(jina.named_modules())
    layers = next(m for n, m in named.items() if n.endswith("layers") and isinstance(m, torch.nn.ModuleList) and len(m) == 36)
    embed = next(m for n, m in named.items() if n.endswith("embed_tokens"))
    visual = next(m for n, m in named.items() if n.endswith("visual"))
    norm = next(m for n, m in named.items() if n.endswith("language_model.norm") or n == "model.norm")
    rotary = [m for n, m in named.items() if n.endswith("rotary_emb") or n.endswith("rotary_pos_emb")]
    captured = {}
    info = {"revision_loaded": getattr(jina.config, "_commit_hash", None), "buffers": buffers(jina),
            "vit_attn": type(visual.blocks[0].attn).__name__,
            "text_attn": type(layers[0].self_attn).__name__, "visual_dtype": str(visual.dtype)}
    # the frozen forward also computes lm_head logits (unused); lm_head is tied to embed_tokens, so stream it too
    stream(jina, layers, embed, [visual, norm, jina.multi_vector_projector, *rotary], captured, extra_streamed=[jina.lm_head])
    type(jina).device = property(lambda self: torch.device("cuda"))
    jina.register_forward_pre_hook(
        lambda m, args, kwargs: captured.update({f"in/{k}": to_np(v) for k, v in kwargs.items() if isinstance(v, torch.Tensor)}),
        with_kwargs=True,
    )
    visual.register_forward_hook(lambda m, i, o: captured.__setitem__("vision_output", to_np(o)))
    norm.register_forward_hook(lambda m, i, o: captured.__setitem__("norm", to_np(o)))
    jina.multi_vector_projector.register_forward_hook(lambda m, i, o: captured.__setitem__("projector", to_np(o)))
    with torch.inference_mode():
        result = model.encode_image(images=[server_image()], task="retrieval", return_multivector=True, return_numpy=True)
    captured["returned"] = to_np(result)
    finish(out, "production" + ("_roundtrip" if os.environ.get("E2E_FALLBACK_ROUNDTRIP") == "1" else ""), captured, info)


def native(out: str) -> None:
    import torch

    sys.path.insert(0, "/app")
    import jina_v4_native as jn

    model = jn.load_jina_v4(REPO, REVISION, dtype=torch.bfloat16, attn_implementation="sdpa")  # lab server.py
    model.eval()
    inner = model.backbone.model
    layers, embed, visual, norm = inner.language_model.layers, inner.language_model.embed_tokens, inner.visual, inner.language_model.norm
    rotary = [inner.language_model.rotary_emb, visual.rotary_pos_emb]
    captured = {}
    info = {"buffers": buffers(model), "vit_attn_forward": visual.blocks[0].attn.forward.__func__.__name__,
            "text_attn": type(layers[0].self_attn).__name__, "visual_dtype": str(visual.dtype)}
    stream(model, layers, embed, [visual, norm, model.multi_vector_projector, *rotary], captured)
    type(model).device = property(lambda self: torch.device("cuda"))
    inner.register_forward_pre_hook(
        lambda m, args, kwargs: captured.update({f"in/{k}": to_np(v) for k, v in kwargs.items() if isinstance(v, torch.Tensor)}),
        with_kwargs=True,
    )
    visual.register_forward_hook(lambda m, i, o: captured.__setitem__("vision_output", to_np(getattr(o, "pooler_output", o))))
    norm.register_forward_hook(lambda m, i, o: captured.__setitem__("norm", to_np(o)))
    model.multi_vector_projector.register_forward_hook(lambda m, i, o: captured.__setitem__("projector", to_np(o)))
    with torch.inference_mode():
        result = model.encode_image(images=[server_image()], task="retrieval", return_multivector=True, return_numpy=True)
    captured["returned"] = to_np(result)
    finish(out, "native", captured, info)


def finish(out, side, captured, info):
    np.savez(Path(out) / f"e2e_{side}_{PAGE.split('.')[0]}.npz", **captured)
    info["captured"] = {k: list(np.shape(v)) for k, v in captured.items()}
    (Path(out) / f"e2e_{side}_{PAGE.split('.')[0]}.json").write_text(json.dumps(info, indent=1) + "\n")
    print(json.dumps({k: v for k, v in info.items() if k != "captured"}, indent=1))


def compare(out: str, gate_npz: str) -> None:
    def cos(a, b):
        a, b = a.astype(np.float64).reshape(-1, a.shape[-1]), b.astype(np.float64).reshape(-1, b.shape[-1])
        return (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-30)

    tag = PAGE.split(".")[0]
    p = np.load(Path(out) / f"e2e_production_{tag}.npz")
    n = np.load(Path(out) / f"e2e_native_{tag}.npz")
    gate = np.load(gate_npz)
    for side, data, key in (("production", p, "reference"), ("native", n, "native")):
        returned = np.squeeze(data["returned"])
        served = gate[f"{key}/page_mv_single/{PAGE_INDEX}"]
        print(f"harness check {side}: returned == gate {key} vector: {returned.shape == served.shape and np.array_equal(returned.astype(np.float32), served)}"
              f" (max|d| {np.abs(returned - served).max() if returned.shape == served.shape else 'shape ' + str(returned.shape) + ' vs ' + str(served.shape)})")
    print("inputs:")
    for k in sorted(set(p.files) | set(n.files)):
        if not k.startswith("in/"):
            continue
        if k in p.files and k in n.files:
            a, b = p[k], n[k]
            same = a.shape == b.shape and np.array_equal(a, b)
            print(f"  {k:24s} production {a.shape} native {b.shape} equal {same}")
        else:
            print(f"  {k:24s} only on {'production' if k in p.files else 'native'}")
    order = ["vision_output", "layer00_input", "rope_cos", "rope_sin"] + [f"layer{i:02d}" for i in range(36)] + ["norm", "projector", "returned"]
    first = None
    for k in order:
        if k not in p.files or k not in n.files:
            print(f"  {k:14s} missing ({'production' if k not in p.files else 'native'})")
            continue
        a, b = np.squeeze(p[k]), np.squeeze(n[k])
        if a.shape != b.shape:
            print(f"  {k:14s} shape {a.shape} vs {b.shape}")
            first = first or k
            continue
        eq = np.array_equal(a, b)
        c = cos(a, b) if a.ndim >= 1 and a.shape[-1] > 1 else np.array([1.0])
        if not eq and first is None:
            first = k
        print(f"  {k:14s} bitwise {eq!s:5s} max|d| {np.abs(a - b).max():10.3g} cos_min {c.min():.5f} rows<0.999 {(c < 0.999).sum()}")
    print("first diverging:", first)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "compare":
        compare(sys.argv[2], sys.argv[3])
    else:
        {"production": production, "native": native}[mode](sys.argv[2])
