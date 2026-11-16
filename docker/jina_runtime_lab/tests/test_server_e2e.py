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
        model = self.model
        images = [Image.open(io.BytesIO(p)).convert("RGB") for p in self.pages]

        def text_mv(texts, prompt_name):
            return [np.asarray(model.encode_text([t], task="retrieval", prompt_name=prompt_name, return_multivector=True, return_numpy=True)[0]) for t in texts]

        def text_sv(texts, prompt_name):
            return [model.encode_text([t], task="retrieval", prompt_name=prompt_name, return_numpy=True)[0] for t in texts]

        query_mv = text_mv(self.queries, "query")
        page_mv = [np.asarray(model.encode_image([i], task="retrieval", return_multivector=True, return_numpy=True)[0]) for i in images]
        passage_mv = text_mv(self.passages, "passage")
        return gate.Collected(
            multivectors={"query_mv_single": query_mv, "query_mv_batch": query_mv, "page_mv_single": page_mv, "page_mv_batch": page_mv},
            singles={
                "query_sv_single": text_sv(self.queries, "query"),
                "query_sv_batch": text_sv(self.queries, "query"),
                "passage_sv_single": text_sv(self.passages, "passage"),
                "passage_sv_batch": text_sv(self.passages, "passage"),
            },
            passage_scores=[[gate.maxsim(q, p) for p in passage_mv] for q in query_mv],
        )

    def test_health_reports_the_configured_runtime(self):
        health = self.endpoint.get("/health")
        self.assertEqual((health["model"], health["device"], health["batch_size"], health["status"]), (TINY_REPO, "cpu", SERVER_BATCH, "ok"))

    def test_served_vectors_equal_direct_loader_calls(self):
        direct = self._direct()
        # server.py's /score keeps max(0.0, MaxSim) (production code, unchanged); a random tiny model has negative
        # MaxSim values, real jina vectors do not. Scores are checked here against the clamped direct value with an
        # absolute tolerance (padded server batches under bf16 autocast against singletons); vectors by the gate.
        served_scores = np.asarray(self.served.passage_scores)
        direct_scores = np.maximum(np.asarray(direct.passage_scores), 0.0)
        np.testing.assert_allclose(served_scores, direct_scores, atol=0.02 * max(1.0, float(np.abs(direct_scores).max())))
        direct.passage_scores = self.served.passage_scores
        report = gate.evaluate(self.served, direct)
        self.assertEqual(report["verdict"], "PASS", report["failures"])
        self.assertGreater(report["summary"]["worst_token_cosine_min"], 0.999)
        self.assertEqual(self.served.multivectors["page_mv_single"][0].ndim, 2)
        self.assertEqual(self.served.multivectors["page_mv_single"][0].shape[1], 16)
        self.assertEqual(self.served.singles["passage_sv_single"][0].shape, (64,))


if __name__ == "__main__":
    unittest.main()
