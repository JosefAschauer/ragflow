"""The baked server.py on the tiny checkpoint, end to end over HTTP, against direct loader calls.

server.py is started exactly as the image runs it (uvicorn server:app from /app), offline, from a hub-cache layout
with a pinned revision. The gate's own collect() drives /health, /embed, /pooling and /score; every vector must
equal what the loader returns for the same input in-process. This covers server.py's keyword calls into
encode_text / encode_image, its _to_numpy over the loader's return shapes, its batching (HF_RUNTIME_MAX_BATCH_SIZE
3 with padding) and the single-image path production uses.
"""

from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import torch
from PIL import Image

sys.path.insert(0, "/app")
LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB / "gate"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import jina_v4_native as jn  # noqa: E402
import u0b_gate as gate  # noqa: E402
from test_jina_v4_native import build_tiny_snapshot  # noqa: E402

TINY_REPO = "lab/tiny-jina"
TINY_REVISION = "0123456789abcdef0123456789abcdef01234567"
SERVER_BATCH = 3


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ServerEndToEndPin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        home = Path(cls._tmp.name)
        snapshot = home / "hub" / f"models--{TINY_REPO.replace('/', '--')}" / "snapshots" / TINY_REVISION
        snapshot.mkdir(parents=True)
        build_tiny_snapshot(snapshot)
        cls.model = jn.load_from_snapshot(str(snapshot), dtype=torch.float32)
        port = _free_port()
        env = {
            **os.environ,
            "HF_HOME": str(home),
            "HF_HUB_OFFLINE": "1",
            "HF_RUNTIME_MODEL": TINY_REPO,
            "HF_RUNTIME_REVISION": TINY_REVISION,
            "HF_RUNTIME_DEVICE": "cpu",
            "HF_RUNTIME_DTYPE": "float32",
            "HF_RUNTIME_MAX_BATCH_SIZE": str(SERVER_BATCH),
        }
        cls.server = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd="/app", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        deadline = time.time() + 180
        while time.time() < deadline:
            if cls.server.poll() is not None:
                raise RuntimeError("server exited:\n" + cls.server.stdout.read())
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("server did not start")
        cls.endpoint = gate.Endpoint(f"http://127.0.0.1:{port}", "", 300)
        cls.queries, cls.passages, cls.pages, _ = gate.load_fixtures(LAB / "gate")
        cls.served = gate.collect(cls.endpoint, cls.queries, cls.passages, cls.pages)

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)
        cls._tmp.cleanup()

    def _direct(self) -> gate.Collected:
        """The same inputs through the loader in-process, split exactly as server.py splits each request
        (model batches of HF_RUNTIME_MAX_BATCH_SIZE), so padded batches are compared like for like."""
        model = self.model
        images = [Image.open(io.BytesIO(p)).convert("RGB") for p in self.pages]

        def split(indices):
            return [indices[i : i + SERVER_BATCH] for i in range(0, len(indices), SERVER_BATCH)]

        def run(items, encode, requests):
            out = []
            for request in requests:
                for chunk in split(request):
                    result = encode([items[i] for i in chunk])
                    out.extend(np.asarray(r.float() if isinstance(r, torch.Tensor) else r) for r in result)
            return out

        def text_mv(texts, prompt_name, requests):
            return run(texts, lambda b: model.encode_text(b, task="retrieval", prompt_name=prompt_name, return_multivector=True, return_numpy=True), requests)

        def text_sv(texts, prompt_name, requests):
            return run(texts, lambda b: model.encode_text(b, task="retrieval", prompt_name=prompt_name, return_numpy=True), requests)

        def page_mv(requests):
            return run(images, lambda b: model.encode_image(b, task="retrieval", return_multivector=True, return_numpy=True), requests)

        singles = [[i] for i in range(20)]
        query_mv = text_mv(self.queries, "query", singles)
        passage_mv = text_mv(self.passages, "passage", [list(range(20))])  # /score encodes all passages in one request
        return gate.Collected(
            multivectors={
                "query_mv_single": query_mv,
                "query_mv_batch": text_mv(self.queries, "query", gate.TEXT_BATCHES),
                "page_mv_single": page_mv(singles),
                "page_mv_batch": page_mv(gate.PAGE_BATCHES),
            },
            singles={
                "query_sv_single": text_sv(self.queries, "query", singles),
                "query_sv_batch": text_sv(self.queries, "query", gate.TEXT_BATCHES),
                "passage_sv_single": text_sv(self.passages, "passage", singles),
                "passage_sv_batch": text_sv(self.passages, "passage", gate.TEXT_BATCHES),
            },
            passage_scores=[[gate.maxsim(q, p) for p in passage_mv] for q in query_mv],
        )

    def test_health_reports_the_configured_runtime(self):
        health = self.endpoint.get("/health")
        self.assertEqual((health["model"], health["device"], health["batch_size"], health["status"]), (TINY_REPO, "cpu", SERVER_BATCH, "ok"))
        self.assertEqual(health["loader"], "jina_v4_native")
        self.assertRegex(health["instance"], r"^.+:\d+:\d+$")
        self.assertEqual(gate.identity_problems(health, {}), [])

    def test_served_vectors_equal_direct_loader_calls(self):
        direct = self._direct()
        # server.py's /score keeps max(0.0, MaxSim) (production code, unchanged); a random tiny model has negative
        # MaxSim values, real jina vectors do not. Same batching on both sides, so the clamped scores match closely.
        served_scores = np.asarray(self.served.passage_scores)
        direct_scores = np.maximum(np.asarray(direct.passage_scores), 0.0)
        np.testing.assert_allclose(served_scores, direct_scores, rtol=1e-5, atol=1e-5)
        direct.passage_scores = self.served.passage_scores
        report = gate.evaluate(self.served, direct)
        self.assertEqual(report["verdict"], "PASS", report["failures"])
        self.assertGreater(report["summary"]["worst_token_cosine_min"], 0.999)
        self.assertEqual(self.served.multivectors["page_mv_single"][0].ndim, 2)
        self.assertEqual(self.served.multivectors["page_mv_single"][0].shape[1], 16)
        self.assertEqual(self.served.singles["passage_sv_single"][0].shape, (64,))


if __name__ == "__main__":
    unittest.main()


class CpuFallbackPin(unittest.TestCase):
    """Code review r1 F1: with HF_RUNTIME_CPU_FALLBACK=0 a GPU OOM answers 503 and the model is not moved."""

    @classmethod
    def setUpClass(cls):
        import importlib
        from unittest import mock

        moves: list[tuple] = []

        class FakeModel:
            def to(self, *args, **kwargs):
                moves.append((args, kwargs))
                return self

            def eval(self):
                return self

        env = {"HF_RUNTIME_REVISION": "0" * 40, "HF_RUNTIME_DEVICE": "cpu", "HF_RUNTIME_CPU_FALLBACK": "0"}
        with mock.patch.dict(os.environ, env), mock.patch("jina_v4_native.load_jina_v4", return_value=FakeModel()):
            sys.modules.pop("server", None)
            cls.server = importlib.import_module("server")
        cls.moves = moves

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("server", None)

    def _oom(self):
        raise torch.OutOfMemoryError("CUDA out of memory (simulated)")

    def test_env_turns_the_fallback_off(self):
        self.assertFalse(self.server.CPU_FALLBACK)

    def test_gpu_oom_answers_503_without_moving_the_model(self):
        from fastapi import HTTPException
        from unittest import mock

        self.moves.clear()
        with mock.patch.object(self.server, "DEVICE", "cuda"):
            with self.assertRaises(HTTPException) as caught:
                self.server._encode_with_cpu_fallback(self._oom)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.moves, [])
        self.assertIsNone(self.server.RUNTIME_FAULT)

    def test_fallback_on_moves_to_cpu_and_back_through_place_model(self):
        from unittest import mock

        moves = []
        with mock.patch.object(self.server, "DEVICE", "cuda"), mock.patch.object(self.server, "CPU_FALLBACK", True), \
                mock.patch.object(self.server, "_place_model", lambda device, dtype: moves.append((device, dtype))), \
                mock.patch.object(torch.cuda, "empty_cache"):
            calls = iter([self._oom, lambda: "ok"])
            self.assertEqual(self.server._encode_with_cpu_fallback(lambda: next(calls)()), "ok")
        self.assertEqual(moves, [("cpu", torch.float32), ("cuda", self.server.DTYPE)])

    def test_cpu_round_trip_leaves_every_buffer_unchanged(self):
        """RC-185: production's restore, MODEL.to(DEVICE, dtype=DTYPE), cast the fp32 rotary buffers to bf16."""
        from unittest import mock

        model = torch.nn.Module()
        model.linear = torch.nn.Linear(8, 8).to(torch.bfloat16)
        model.rotary = torch.nn.Module()
        inv_freq = 1.0 / (10000 ** (torch.arange(0, 40, 2, dtype=torch.float) / 40))  # fp32, not exact in bf16
        model.rotary.register_buffer("inv_freq", inv_freq.clone(), persistent=False)
        model.register_buffer("positions", torch.arange(300, dtype=torch.float32) + 0.5)
        before = {name: buf.clone() for name, buf in model.named_buffers()}
        self.assertFalse(torch.equal(inv_freq, inv_freq.to(torch.bfloat16).float()))  # the pin can see a cast
        with mock.patch.object(self.server, "MODEL", model):
            self.server._place_model("cpu", torch.float32)
            self.assertEqual(model.linear.weight.dtype, torch.float32)
            self.server._place_model("cpu", torch.bfloat16)  # the restore, on the CPU
        self.assertEqual(model.linear.weight.dtype, torch.bfloat16)
        for name, buf in model.named_buffers():
            self.assertEqual(buf.dtype, before[name].dtype, name)
            self.assertTrue(torch.equal(buf, before[name]), name)
