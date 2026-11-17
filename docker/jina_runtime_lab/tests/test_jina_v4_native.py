"""Unit pins for jina_v4_native (design u0b_native_loader_design.md section 5 and sol r1 F1, F4, F5, F6a).

CPU only, no model download: the real checkpoint contributes only its small files (config, key lists, tokenizer and
preprocessor files from the read-only HF cache); weights come from a tiny random Qwen2.5-VL saved in the
checkpoint's 4.x key layout. Run with tests/run_tests.sh (network none, HF_HUB_OFFLINE=1).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch
from PIL import Image
from safetensors import safe_open
from safetensors.torch import load_file, save_file
from torch import nn

sys.path.insert(0, "/app")
import jina_v4_native as jn  # noqa: E402
from transformers import Qwen2_5_VLConfig, Qwen2_5_VLForConditionalGeneration  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPO_ID = "jinaai/jina-embeddings-v4"
REVISION = "853c867b65b749f3c3c72a06868140d842e04f06"
SNAPSHOT = Path(f"/root/.cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots/{REVISION}")
PROCESSOR_FILES = [
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "added_tokens.json",
    "special_tokens_map.json",
    "preprocessor_config.json",
]
TINY_PROJECTOR_DIM = 16
TINY_R, TINY_ALPHA = 4, 8  # scale 2, so a dropped scale factor shows


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


def _template(key: str) -> str:
    return re.sub(r"\.\d+\.", ".#.", key)


def _tiny_config() -> Qwen2_5_VLConfig:
    return Qwen2_5_VLConfig(
        text_config=dict(
            hidden_size=64,
            intermediate_size=128,
            num_hidden_layers=2,
            num_attention_heads=4,
            num_key_value_heads=2,
            vocab_size=151936,
            rope_scaling={"rope_type": "default", "mrope_section": [2, 3, 3]},
            rope_theta=1000000.0,
            tie_word_embeddings=True,
        ),
        vision_config=dict(
            depth=2, hidden_size=32, num_heads=2, intermediate_size=64, out_hidden_size=64,
            fullatt_block_indexes=[1], window_size=112,
        ),
        image_token_id=151655,
        video_token_id=151656,
        vision_start_token_id=151652,
        vision_end_token_id=151653,
        tie_word_embeddings=True,
    )


def build_tiny_snapshot(root: Path) -> dict:
    """A tiny checkpoint laid out like the real one: 4.x keys plus projector, jina config, task adapters."""
    torch.manual_seed(0)
    config = _tiny_config()
    Qwen2_5_VLForConditionalGeneration(config).save_pretrained(root)
    tensors = load_file(root / "model.safetensors")
    (root / "model.safetensors").unlink()
    tensors["multi_vector_projector.weight"] = torch.randn(TINY_PROJECTOR_DIM, 64)
    tensors["multi_vector_projector.bias"] = torch.randn(TINY_PROJECTOR_DIM)
    shard = "model-00001-of-00001.safetensors"
    save_file(tensors, root / shard, metadata={"format": "pt"})
    (root / "model.safetensors.index.json").write_text(json.dumps({"metadata": {}, "weight_map": {k: shard for k in tensors}}))

    raw = config.to_dict()
    raw.update(
        {
            "architectures": ["JinaEmbeddingsV4Model"],
            "auto_map": {"AutoConfig": "configuration_jina_embeddings_v4.JinaEmbeddingsV4Config"},
            "task_names": ["retrieval", "text-matching", "code"],
            "matryoshka_dims": [16],
            "truncate_dim": None,
            "multi_vector_projector_dim": TINY_PROJECTOR_DIM,
            "single_vector_pool_strategy": "mean",
            "_attn_implementation": "flash_attention_2",
        }
    )
    (root / "config.json").write_text(json.dumps(raw))

    adapter_config = _fixture("adapter_config.json")
    adapter_config.update({"r": TINY_R, "lora_alpha": TINY_ALPHA})
    (root / "adapters").mkdir()
    (root / "adapters" / "adapter_config.json").write_text(json.dumps(adapter_config))
    with torch.device("meta"):
        meta = Qwen2_5_VLForConditionalGeneration(config)
    shapes = {name: (m.in_features, m.out_features) for name, m in meta.named_modules() if isinstance(m, nn.Linear)}
    shapes["multi_vector_projector"] = (64, TINY_PROJECTOR_DIM)
    targets = jn.expected_lora_targets(shapes, adapter_config)
    lora = {}
    for task in ("retrieval", "text-matching", "code"):
        for target in sorted(targets):
            fan_in, fan_out = shapes[target]
            lora[f"base_model.model.{target}.lora_A.{task}.weight"] = torch.randn(TINY_R, fan_in) * 0.1
            lora[f"base_model.model.{target}.lora_B.{task}.weight"] = torch.randn(fan_out, TINY_R) * 0.1
    save_file(lora, root / "adapters" / "adapter_model.safetensors")
    for name in PROCESSOR_FILES:
        shutil.copy(SNAPSHOT / name, root / name)
    return {"base": tensors, "lora": lora, "targets": targets}


class TinyModelCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.snapshot = Path(cls._tmp.name)
        cls.parts = build_tiny_snapshot(cls.snapshot)
        cls.model = jn.load_from_snapshot(str(cls.snapshot), dtype=torch.float32)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


class ConfigPin(unittest.TestCase):
    def test_config_from_checkpoint_keeps_qwen_fields_and_drops_jina_keys(self):
        config = jn.build_config(_fixture("config.json"))
        text, vision = config.text_config, config.vision_config
        self.assertEqual((text.hidden_size, text.num_hidden_layers, text.vocab_size), (2048, 36, 151936))
        self.assertEqual(text.rope_parameters["mrope_section"], [16, 24, 24])
        self.assertEqual(text.rope_parameters["rope_theta"], 1000000.0)
        self.assertEqual((vision.depth, vision.out_hidden_size), (32, 2048))
        self.assertEqual(
            (config.image_token_id, config.vision_start_token_id, config.vision_end_token_id), (151655, 151652, 151653)
        )
        self.assertTrue(config.tie_word_embeddings)
        self.assertNotEqual(config._attn_implementation, "flash_attention_2")
        for key in ("auto_map", "architectures", "task_names", "multi_vector_projector_dim"):
            self.assertFalse(hasattr(config, key) and getattr(config, key) not in (None, []), key)


class RevisionPin(unittest.TestCase):
    def test_no_revision_refuses_before_any_download(self):
        with mock.patch("huggingface_hub.snapshot_download", side_effect=AssertionError("download attempted")):
            for revision in (None, "", "   "):
                with self.assertRaises(jn.RevisionMissing):
                    jn.resolve_snapshot(REPO_ID, revision)

    def test_server_refuses_to_start_without_revision(self):
        env = {k: v for k, v in os.environ.items() if k != "HF_RUNTIME_REVISION"}
        env["HF_RUNTIME_DEVICE"] = "cpu"
        result = subprocess.run(
            [sys.executable, "-B", "-c", "import server"], cwd="/app", env=env, capture_output=True, text=True, timeout=120
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RevisionMissing", result.stderr)

    def test_offline_snapshot_resolves_and_fetches_no_code(self):
        path = jn.resolve_snapshot(REPO_ID, REVISION)
        self.assertEqual(Path(path), SNAPSHOT)
        files = [str(p.relative_to(SNAPSHOT)) for p in SNAPSHOT.rglob("*") if not p.is_dir()]
        allowed = {f for f in files if any(fnmatch.fnmatch(f, pattern) for pattern in jn.ALLOW_PATTERNS)}
        self.assertFalse([f for f in allowed if f.endswith(".py")])
        for pattern in jn.ALLOW_PATTERNS:
            self.assertTrue(any(fnmatch.fnmatch(f, pattern) for f in files), pattern)


class LoadingReportPin(unittest.TestCase):
    CLEAN = {"missing_keys": set(), "unexpected_keys": set(jn.PROJECTOR_KEYS), "mismatched_keys": set(), "error_msgs": []}

    def test_projector_only_unexpected_passes(self):
        jn.check_loading_report(self.CLEAN)

    def test_any_other_finding_refuses(self):
        for change in (
            {"missing_keys": {"model.language_model.norm.weight"}},
            {"unexpected_keys": set(jn.PROJECTOR_KEYS) | {"single_vector_projector.weight"}},
            {"mismatched_keys": {("model.language_model.norm.weight", (2048,), (1024,))}},
            {"error_msgs": ["size mismatch"]},
        ):
            with self.subTest(change=change), self.assertRaises(jn.KeyMismatch):
                jn.check_loading_report({**self.CLEAN, **change})


class KeyMapPin(unittest.TestCase):
    """The real checkpoint has the same key layout as the tiny one, which loads with a clean report."""

    def test_real_checkpoint_layout_equals_tiny_layout(self):
        real = _fixture("checkpoint_keys.json")
        self.assertEqual(len(real), 826)
        with tempfile.TemporaryDirectory() as tmp:
            tiny = build_tiny_snapshot(Path(tmp))["base"]
        self.assertEqual({_template(k) for k in real}, {_template(k) for k in tiny})

    def test_native_model_of_real_config_holds_every_checkpoint_tensor(self):
        config = jn.build_config(_fixture("config.json"))
        with torch.device("meta"):
            native = Qwen2_5_VLForConditionalGeneration(config)
        native_keys = set(native.state_dict())
        real = [k for k in _fixture("checkpoint_keys.json") if not k.startswith(jn.PROJECTOR_PREFIX)]
        # 824 base tensors + the tied lm_head alias, which the checkpoint does not carry.
        self.assertEqual(len(native_keys), len(real) + 1)
        self.assertIn("lm_head.weight", native_keys)
        self.assertEqual(len({_template(k) for k in real}), len({_template(k) for k in native_keys}) - 1)


class TinyLoadPin(TinyModelCase):
    def test_clean_load_with_tied_lm_head(self):
        backbone = self.model.backbone
        self.assertEqual(
            backbone.lm_head.weight.data_ptr(), backbone.model.language_model.embed_tokens.weight.data_ptr()
        )

    def test_missing_or_alien_tensor_refuses(self):
        for mutate in ("drop", "alien"):
            with self.subTest(mutate=mutate), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                build_tiny_snapshot(root)
                shard = root / "model-00001-of-00001.safetensors"
                tensors = load_file(shard)
                if mutate == "drop":
                    tensors.pop("model.norm.weight")
                else:
                    tensors["single_vector_projector.weight"] = torch.zeros(2, 2)
                save_file(tensors, shard, metadata={"format": "pt"})
                index = {"metadata": {}, "weight_map": {k: shard.name for k in tensors}}
                (root / "model.safetensors.index.json").write_text(json.dumps(index))
                with self.assertRaises(jn.KeyMismatch):
                    jn.load_from_snapshot(str(root), dtype=torch.float32)

    def test_projector_loaded_from_checkpoint_with_its_lora_side_path(self):
        projector = self.model.multi_vector_projector
        self.assertIsInstance(projector, jn.LoraLinear)
        base = self.parts["base"]
        lora = self.parts["lora"]
        a = lora["base_model.model.multi_vector_projector.lora_A.retrieval.weight"]
        b = lora["base_model.model.multi_vector_projector.lora_B.retrieval.weight"]
        torch.testing.assert_close(projector.base.weight.data, base["multi_vector_projector.weight"])
        torch.testing.assert_close(projector.base.bias.data, base["multi_vector_projector.bias"])
        x = torch.randn(3, 64)
        expected = projector.base(x) + (TINY_ALPHA / TINY_R) * (x @ a.T @ b.T)
        torch.testing.assert_close(projector(x), expected)

    def test_retrieval_lora_side_path_on_language_linears_only(self):
        target = "model.language_model.layers.1.mlp.down_proj"
        lora = self.parts["lora"]
        module = dict(self.model.backbone.named_modules())[target]
        self.assertIsInstance(module, jn.LoraLinear)
        torch.testing.assert_close(module.base.weight.data, self.parts["base"]["model.layers.1.mlp.down_proj.weight"])
        torch.testing.assert_close(module.lora_A.weight.data, lora[f"base_model.model.{target}.lora_A.retrieval.weight"])
        torch.testing.assert_close(module.lora_B.weight.data, lora[f"base_model.model.{target}.lora_B.retrieval.weight"])
        self.assertEqual(module.scaling, TINY_ALPHA / TINY_R)
        wrapped = [n for n, m in self.model.named_modules() if isinstance(m, jn.LoraLinear)]
        self.assertEqual(len(wrapped), len(self.parts["targets"]))
        visual = dict(self.model.backbone.named_modules())["model.visual.blocks.0.mlp.down_proj"]
        self.assertIs(type(visual), nn.Linear)
        torch.testing.assert_close(visual.weight.data, self.parts["base"]["visual.blocks.0.mlp.down_proj.weight"])


class Bfloat16LoadPin(unittest.TestCase):
    """The instance loads bfloat16: base weights stay as loaded, the LoRA side path is bf16 too, a forward works."""

    def test_bf16_side_path_projector_and_forward(self):
        with tempfile.TemporaryDirectory() as tmp:
            parts = build_tiny_snapshot(Path(tmp))
            model = jn.load_from_snapshot(tmp, dtype=torch.bfloat16)
        target = "model.language_model.layers.0.self_attn.q_proj"
        module = dict(model.backbone.named_modules())[target]
        base = parts["base"]["model.layers.0.self_attn.q_proj.weight"].to(torch.bfloat16)
        self.assertTrue(torch.equal(module.base.weight.data, base))  # not merged: W stays the checkpoint's W
        a = parts["lora"][f"base_model.model.{target}.lora_A.retrieval.weight"].to(torch.bfloat16)
        self.assertTrue(torch.equal(module.lora_A.weight.data, a))
        self.assertEqual(module.lora_B.weight.dtype, torch.bfloat16)
        self.assertEqual(model.multi_vector_projector.base.weight.dtype, torch.bfloat16)
        single = model.encode_text(["a b c", "d"], task="retrieval", return_numpy=True)
        self.assertEqual((single.dtype, single.shape), (np.float32, (2, 64)))
        page = model.encode_image([Image.open(FIXTURES / "rope_1.png").convert("RGB")], task="retrieval", return_multivector=True, return_numpy=True)
        self.assertEqual((page.dtype, page.shape[0], page.shape[2]), (np.float32, 1, TINY_PROJECTOR_DIM))
        self.assertTrue(np.isfinite(page).all() and np.isfinite(single).all())


class LoraPin(unittest.TestCase):
    def test_side_path_on_4x4_linear_equals_base_plus_low_rank(self):
        torch.manual_seed(1)
        base = nn.Linear(4, 4)
        a, b = torch.randn(2, 4), torch.randn(4, 2)
        holder = nn.Module()
        holder.t = base
        wrapper = jn.attach_lora(holder, "t", a, b, 2.0)
        self.assertIs(holder.t, wrapper)
        x = torch.randn(3, 4)
        torch.testing.assert_close(holder.t(x), base(x) + 2.0 * (x @ a.T @ b.T))
        with self.assertRaises(jn.KeyMismatch):
            jn.attach_lora(holder, "t.base", torch.randn(2, 5), b, 2.0)

    def test_side_path_rounds_like_multi_adapter_linear_in_bf16(self):
        """U0b JinaDrift cause 2: the checkpoint's MultiAdapterLinear adds a separately rounded low-rank term,
        `result + lora_B(lora_A(x)) * scaling`. Bit-identical to that expression under bf16 autocast; a merged
        W + B @ A is not (the pin's data is chosen so it differs)."""
        torch.manual_seed(7)
        base = nn.Linear(256, 192).to(torch.bfloat16)
        with torch.no_grad():
            base.weight.mul_(8)
        a = (torch.randn(32, 256) * 0.05).to(torch.bfloat16)
        b = (torch.randn(192, 32) * 0.05).to(torch.bfloat16)
        x = (torch.randn(64, 256) * 30).to(torch.bfloat16)
        holder = nn.Module()
        holder.t = base
        jn.attach_lora(holder, "t", a, b, 1.0)
        F = torch.nn.functional
        with torch.no_grad(), torch.autocast("cpu", dtype=torch.bfloat16):
            got = holder.t(x)
            reference = F.linear(x, base.weight, base.bias) + F.linear(F.linear(x, a), b) * 1.0
            merged = F.linear(x, (base.weight.float() + b.float() @ a.float()).to(torch.bfloat16), base.bias)
        self.assertTrue(torch.equal(got, reference))
        self.assertFalse(torch.equal(merged, reference))

    def test_scale_and_unsupported_variants(self):
        config = _fixture("adapter_config.json")
        self.assertEqual(jn.lora_scale(config), 1.0)
        for key, value in (("use_rslora", True), ("use_dora", True), ("rank_pattern", {"x": 8}), ("bias", "all")):
            with self.subTest(key=key), self.assertRaises(jn.KeyMismatch):
                jn.lora_scale({**config, key: value})

    def test_real_adapter_covers_every_target_exactly(self):
        pairs = jn.parse_lora_keys(_fixture("adapter_keys.json"))
        self.assertEqual(len(pairs), 36 * 7 + 1)
        config = jn.build_config(_fixture("config.json"))
        with torch.device("meta"):
            native = Qwen2_5_VLForConditionalGeneration(config)
            modules = dict(native.named_modules())
            modules["multi_vector_projector"] = nn.Linear(2048, 128)
        adapter_config = _fixture("adapter_config.json")
        jn.check_lora_coverage(pairs, modules, adapter_config)
        self.assertFalse([t for t in pairs if "visual" in t])
        missing_one = dict(pairs)
        missing_one.pop("model.language_model.layers.0.self_attn.q_proj")
        with self.assertRaises(jn.KeyMismatch):
            jn.check_lora_coverage(missing_one, modules, adapter_config)
        alien = {**pairs, "model.visual.blocks.0.mlp.down_proj": pairs["multi_vector_projector"]}
        with self.assertRaises(jn.KeyMismatch):
            jn.check_lora_coverage(alien, modules, adapter_config)
        with self.assertRaises(jn.KeyMismatch):
            jn.parse_lora_keys(["base_model.model.multi_vector_projector.lora_A.retrieval.weight"])


class PoolingPin(unittest.TestCase):
    VS, VE, IMG, PAD = 151652, 151653, 151655, 151643

    def test_image_span_mean_includes_both_markers(self):
        torch.manual_seed(2)
        input_ids = torch.tensor([[7, self.VS, self.IMG, self.IMG, self.VE, 9, self.PAD], [7, self.VS, self.IMG, self.VE, 9, 9, 9]])
        attention_mask = torch.tensor([[1, 1, 1, 1, 1, 1, 0], [1, 1, 1, 1, 1, 1, 1]])
        hidden = torch.randn(2, 7, 5)
        got = jn.single_vector(hidden, attention_mask, input_ids, vision_start_id=self.VS, vision_end_id=self.VE)
        rows = []
        for row in range(2):
            ids = input_ids[row].tolist()
            span = range(ids.index(self.VS), ids.index(self.VE) + 1)
            mean = sum(hidden[row, i] for i in span) / len(span)
            rows.append(mean / mean.norm())
        torch.testing.assert_close(got, torch.stack(rows))

    def test_text_mean_over_attention_mask(self):
        torch.manual_seed(3)
        input_ids = torch.tensor([[5, 6, 7, self.PAD], [5, 6, 7, 8]])
        attention_mask = torch.tensor([[1, 1, 1, 0], [1, 1, 1, 1]])
        hidden = torch.randn(2, 4, 5)
        got = jn.single_vector(hidden, attention_mask, input_ids, vision_start_id=self.VS, vision_end_id=self.VE)
        rows = []
        for row in range(2):
            valid = [i for i in range(4) if attention_mask[row, i]]
            mean = sum(hidden[row, i] for i in valid) / len(valid)
            rows.append(mean / mean.norm())
        torch.testing.assert_close(got, torch.stack(rows))


class ShapePin(TinyModelCase):
    """sol r1 F4: the remote's three return shapes, and what server.py's _to_numpy makes of them."""

    def test_collect_shapes_on_hand_made_tensors(self):
        single = torch.randn(3, 2048)
        out = jn.collect([(single, torch.ones(3, 4))], multivector=False, return_numpy=True)
        self.assertIsInstance(out, np.ndarray)
        self.assertEqual(out.shape, (3, 2048))
        one = torch.randn(1, 6, 128)
        out = jn.collect([(one, torch.ones(1, 6))], multivector=True, return_numpy=True)
        self.assertEqual(out.shape, (1, 6, 128))
        many = torch.randn(2, 6, 128)
        mask = torch.tensor([[1, 1, 1, 1, 0, 0], [1, 1, 1, 1, 1, 1]])
        out = jn.collect([(many, mask)], multivector=True, return_numpy=False)
        self.assertEqual([tuple(t.shape) for t in out], [(4, 128), (6, 128)])
        torch.testing.assert_close(out[0], many[0, :4])

    def test_encode_text_shapes_match_the_remote_contract(self):
        texts = ["short", "a noticeably longer text with several more tokens in it"]
        single = self.model.encode_text(texts, task="retrieval", prompt_name="passage", return_numpy=True)
        self.assertEqual(single.shape, (2, 64))
        many = self.model.encode_text(texts, task="retrieval", return_multivector=True, return_numpy=True)
        lengths = [
            int(jn.process_texts(self.model.processor, [t], prefix="Query")["attention_mask"].sum()) for t in texts
        ]
        self.assertIsInstance(many, list)
        self.assertEqual([tuple(t.shape) for t in many], [(lengths[0], TINY_PROJECTOR_DIM), (lengths[1], TINY_PROJECTOR_DIM)])
        one = self.model.encode_text([texts[0]], task="retrieval", return_multivector=True, return_numpy=True)
        self.assertIsInstance(one, np.ndarray)
        self.assertEqual(one.shape, (1, lengths[0], TINY_PROJECTOR_DIM))
        self.assertEqual([np.asarray(item).shape for item in one], [(lengths[0], TINY_PROJECTOR_DIM)])
        scalar = self.model.encode_text(texts[0], task="retrieval", return_numpy=True)
        self.assertEqual(scalar.shape, (64,))

    def test_more_items_than_batch_size(self):
        texts = ["first text", "the second one is a bit longer", "third"]
        single = self.model.encode_text(texts, task="retrieval", batch_size=2, return_numpy=True)
        self.assertEqual(single.shape, (3, 64))
        alone = np.stack([self.model.encode_text([t], task="retrieval", return_numpy=True)[0] for t in texts])
        cosines = np.sum(single * alone, axis=1) / (np.linalg.norm(single, axis=1) * np.linalg.norm(alone, axis=1))
        self.assertGreater(cosines.min(), 0.999)
        many = self.model.encode_text(texts, task="retrieval", batch_size=2, return_multivector=True)
        lengths = [int(jn.process_texts(self.model.processor, [t], prefix="Query")["attention_mask"].sum()) for t in texts]
        self.assertEqual([t.shape[0] for t in many], lengths)

    def test_unsupported_arguments_refuse(self):
        with self.assertRaises(ValueError):
            self.model.encode_text(["x"], task="code")
        with self.assertRaises(ValueError):
            self.model.encode_text(["x"], task="retrieval", truncate_dim=128)


class DevicePin(TinyModelCase):
    """sol r1 F5: server.py's CPU fallback moves the whole model; the projector must move with it."""

    def test_to_moves_projector_with_backbone(self):
        try:
            self.model.to(dtype=torch.float64)
            self.assertEqual(self.model.multi_vector_projector.base.weight.dtype, torch.float64)
            self.assertEqual(self.model.multi_vector_projector.lora_A.weight.dtype, torch.float64)
            self.assertEqual(self.model.backbone.model.language_model.norm.weight.dtype, torch.float64)
            out = self.model.encode_text(["x"], task="retrieval", return_multivector=True, return_numpy=True)
            self.assertEqual(out.shape[-1], TINY_PROJECTOR_DIM)
        finally:
            self.model.to(dtype=torch.float32)
        self.assertIn("multi_vector_projector.base.weight", dict(self.model.named_parameters()))
        self.assertIn("multi_vector_projector.lora_B.weight", dict(self.model.named_parameters()))


class ForwardInputPin(TinyModelCase):
    """sol r1 F1 and R8: what reaches the native forward."""

    def _capture(self, run):
        seen = {}

        def outer(_module, _args, kwargs):
            seen["outer"] = dict(kwargs)

        def inner(_module, _args, kwargs):
            seen["position_ids"] = kwargs.get("position_ids")

        hooks = [
            self.model.backbone.model.register_forward_pre_hook(outer, with_kwargs=True),
            self.model.backbone.model.language_model.register_forward_pre_hook(inner, with_kwargs=True),
        ]
        try:
            run()
        finally:
            for hook in hooks:
                hook.remove()
        return seen

    def test_image_positions_equal_frozen_get_rope_index(self):
        golden = _fixture("rope_golden.json")
        images = [Image.open(FIXTURES / name).convert("RGB") for name in golden["images"]]
        seen = self._capture(
            lambda: self.model.encode_image(images, task="retrieval", return_multivector=True, return_numpy=True)
        )
        outer = seen["outer"]
        self.assertEqual(outer["input_ids"].tolist(), golden["input_ids"])
        self.assertEqual(outer["image_grid_thw"].tolist(), golden["image_grid_thw"])
        self.assertIsNotNone(outer.get("mm_token_type_ids"))
        self.assertEqual(outer["mm_token_type_ids"].tolist(), (outer["input_ids"] == 151655).int().tolist())
        positions = seen["position_ids"]
        self.assertIsNotNone(positions)
        positions = positions[-3:]
        expected = torch.tensor(golden["position_ids"])
        mask = torch.tensor(golden["attention_mask"]).bool()
        for row in range(mask.shape[0]):
            self.assertEqual(positions[:, row, mask[row]].tolist(), expected[:, row, mask[row]].tolist(), row)

    def test_prefix_and_right_padding_for_texts(self):
        texts = ["one", "two three four five"]
        for prompt_name, prefix in (("query", "Query: "), ("passage", "Passage: ")):
            seen = self._capture(
                lambda: self.model.encode_text(texts, task="retrieval", prompt_name=prompt_name, return_numpy=True)
            )
            outer = seen["outer"]
            decoded = self.model.processor.tokenizer.batch_decode(outer["input_ids"], skip_special_tokens=True)
            self.assertEqual(decoded, [prefix + t for t in texts])
            for row in outer["attention_mask"].tolist():
                self.assertEqual(row, sorted(row, reverse=True))
            self.assertEqual(outer["attention_mask"][0].tolist()[-1], 0)

    def test_unknown_processor_key_refuses(self):
        batch = jn.process_texts(self.model.processor, ["x"], prefix="Query")
        batch["token_type_ids"] = torch.zeros_like(batch["input_ids"])
        with self.assertRaises(ValueError):
            self.model._embed(batch, multivector=False)


class ProcessorPin(unittest.TestCase):
    def test_processor_built_without_remote_code_resolution(self):
        calls = []

        def refuse(*args, **kwargs):
            calls.append(args)
            raise AssertionError("remote code resolution reached")

        patches = [
            mock.patch.object(module, "resolve_trust_remote_code", refuse)
            for name, module in list(sys.modules.items())
            if name.startswith("transformers") and hasattr(module, "resolve_trust_remote_code")
        ]
        for patch in patches:
            patch.start()
        try:
            processor = jn.build_processor(str(SNAPSHOT))
        finally:
            for patch in patches:
                patch.stop()
        self.assertEqual(calls, [])
        self.assertEqual(type(processor.image_processor).__name__, "Qwen2VLImageProcessor")
        self.assertEqual(processor.tokenizer.padding_side, "right")


if __name__ == "__main__":
    unittest.main()


class VisionAttentionPin(TinyModelCase):
    """U0b JinaDrift root cause: production's frozen code runs the ViT attention as one sdpa call over the whole patch
    sequence with a boolean block-diagonal mask; 5.23 calls sdpa once per window. Equal in exact arithmetic, but in
    bf16 they round differently and the ViT's residual stream amplifies it (gate 2026-11-17: image-token cosine down
    to 0.0017). The loader binds the masked form; this pin holds it bit-identical to the frozen code's bf16 output."""

    VIT_TINY = dict(depth=3, hidden_size=64, num_heads=4, intermediate_size=128, out_hidden_size=32,
                    fullatt_block_indexes=[1], window_size=112, patch_size=14, spatial_merge_size=2,
                    temporal_patch_size=2, in_channels=3)

    def _native_tiny_vit(self, golden):
        from transformers import Qwen2_5_VLVisionConfig
        from transformers.models.qwen2_5_vl.modeling_qwen2_5_vl import Qwen2_5_VisionTransformerPretrainedModel

        config = Qwen2_5_VLVisionConfig(**self.VIT_TINY)
        config._attn_implementation = "sdpa"
        model = Qwen2_5_VisionTransformerPretrainedModel._from_config(config).eval()
        state = {k[len("weight."):]: v for k, v in golden.items() if k.startswith("weight.")}
        missing, unexpected = model.load_state_dict(state, strict=False)
        self.assertEqual(([k for k in missing if "inv_freq" not in k], unexpected), ([], []))
        return model

    @staticmethod
    def _run(model, golden, dtype):
        for parameter in model.parameters():  # parameters only: the rotary inv_freq buffer stays fp32, as loaded
            parameter.data = parameter.data.to(dtype)
        with torch.no_grad(), torch.autocast("cpu", dtype=torch.bfloat16, enabled=dtype == torch.bfloat16):
            output = model(golden["pixel_values"], grid_thw=golden["grid_thw"])
        return getattr(output, "pooler_output", output).float()

    def test_loader_binds_the_masked_vision_attention(self):
        for block in self.model.backbone.model.visual.blocks:
            self.assertIs(block.attn.forward.__func__, jn._masked_vision_sdpa_forward)

    def test_masked_vision_attention_is_bit_identical_to_the_frozen_code_in_bf16(self):
        golden = load_file(FIXTURES / "vit_golden.safetensors")
        model = self._native_tiny_vit(golden)
        self.assertEqual(jn.use_masked_vision_sdpa(model), self.VIT_TINY["depth"])
        output = self._run(model, golden, torch.bfloat16)
        self.assertTrue(torch.equal(output, golden["output"]), float((output - golden["output"]).abs().max()))

    def test_masked_vision_attention_equals_the_windowed_one_in_fp32(self):
        golden = load_file(FIXTURES / "vit_golden.safetensors")
        windowed = self._run(self._native_tiny_vit(golden), golden, torch.float32)
        masked_model = self._native_tiny_vit(golden)
        jn.use_masked_vision_sdpa(masked_model)
        masked = self._run(masked_model, golden, torch.float32)
        torch.testing.assert_close(masked, windowed, rtol=1e-4, atol=1e-4)
