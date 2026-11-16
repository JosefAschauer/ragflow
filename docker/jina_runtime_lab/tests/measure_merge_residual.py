"""Rounding residual of the load-time LoRA merge in bf16, on the real checkpoint tensors (CPU, no model load).

For every retrieval target: W (bf16 checkpoint), delta = alpha/r * B @ A (bf16 adapter, computed in float32), and
the merged weight the loader stores, round_bf16(W + delta). Reports |round(W + delta) - (W + delta)| against |W| and
against delta, and the share of elements whose delta was lost entirely (round(W + delta) == W). Streams one target
at a time. Run in the native image, network none, HF cache read-only, memory capped:

  docker run --rm --network none --memory 3g -v /home/jo/rf/.cache:/root/.cache/huggingface:ro \
    -v <lab dir>:/lab:ro --entrypoint python ragflow-go-jina-native:local -B /lab/tests/measure_merge_residual.py
"""

import json
import os
import sys

import torch
from safetensors import safe_open

sys.path.insert(0, "/app")
import jina_v4_native as jn  # noqa: E402

SNAPSHOT = "/root/.cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b65b749f3c3c72a06868140d842e04f06"


def checkpoint_key(target: str) -> str:
    # the inverse of transformers 5.23's rename for this class: model.language_model.* was model.* in the checkpoint
    return target.replace("model.language_model.", "model.", 1) + ".weight"


def main() -> None:
    adapter_dir = os.path.join(SNAPSHOT, jn.ADAPTER_DIR)
    adapter_config = json.load(open(os.path.join(adapter_dir, "adapter_config.json")))
    scale = jn.lora_scale(adapter_config)
    adapter_file = os.path.join(adapter_dir, "adapter_model.safetensors")
    with safe_open(adapter_file, framework="pt") as handle:
        pairs = jn.parse_lora_keys(handle.keys())
    weight_map = json.load(open(os.path.join(SNAPSHOT, "model.safetensors.index.json")))["weight_map"]
    rows = []
    totals = {"elements": 0, "lost": 0, "res_abs_sum": 0.0, "w_abs_sum": 0.0, "res_sq": 0.0, "delta_sq": 0.0, "res_max": 0.0}
    with safe_open(adapter_file, framework="pt") as adapter:
        for target, sides in sorted(pairs.items()):
            key = checkpoint_key(target)
            with safe_open(os.path.join(SNAPSHOT, weight_map[key]), framework="pt") as shard:
                w_bf16 = shard.get_tensor(key)
            a = adapter.get_tensor(sides["A"]).to(torch.float32)
            b = adapter.get_tensor(sides["B"]).to(torch.float32)
            w = w_bf16.to(torch.float32)
            delta = scale * (b @ a)
            exact = w + delta
            merged = exact.to(torch.bfloat16)
            residual = merged.to(torch.float32) - exact
            lost = int((merged == w_bf16).logical_and(delta != 0).sum())
            row = {
                "target": target,
                "w_abs_mean": float(w.abs().mean()),
                "delta_abs_mean": float(delta.abs().mean()),
                "res_abs_mean": float(residual.abs().mean()),
                "res_abs_max": float(residual.abs().max()),
                "res_over_delta_norm": float(residual.norm() / delta.norm()),
                "lost_fraction": lost / w.numel(),
            }
            rows.append(row)
            totals["elements"] += w.numel()
            totals["lost"] += lost
            totals["res_abs_sum"] += float(residual.abs().sum())
            totals["w_abs_sum"] += float(w.abs().sum())
            totals["res_sq"] += float(residual.pow(2).sum())
            totals["delta_sq"] += float(delta.pow(2).sum())
            totals["res_max"] = max(totals["res_max"], row["res_abs_max"])
            del w_bf16, a, b, w, delta, exact, merged, residual
    summary = {
        "targets": len(rows),
        "scale": scale,
        "res_abs_max": totals["res_max"],
        "res_abs_mean": totals["res_abs_sum"] / totals["elements"],
        "w_abs_mean": totals["w_abs_sum"] / totals["elements"],
        "res_abs_mean_over_w_abs_mean": totals["res_abs_sum"] / totals["w_abs_sum"],
        "res_norm_over_delta_norm": (totals["res_sq"] / totals["delta_sq"]) ** 0.5,
        "lost_fraction": totals["lost"] / totals["elements"],
        "worst_targets_by_res_over_delta": sorted(rows, key=lambda r: -r["res_over_delta_norm"])[:3],
        "projector": next(r for r in rows if r["target"] == "multi_vector_projector"),
    }
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
