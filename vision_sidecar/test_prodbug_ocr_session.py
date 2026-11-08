"""RC-124 (production bug register): the OCR and layout ONNX sessions take their SessionOptions.

`deepdoc/vision/ocr.py load_model` builds the options (thread counts from OCR_INTRA_OP_NUM_THREADS /
OCR_INTER_OP_NUM_THREADS, no CPU memory arena, sequential execution) and passes them as `sess_options`; the fork passed
them as `options`, which onnxruntime drops into **kwargs. With the arena really off, the CPU branch's run options carry
no "cpu" arena-shrink entry, which would fail every run. Both branches are pinned: the CPU branch on real sessions that
run inference with the returned run options (the lab's onnxruntime has no CUDA provider), the CUDA branch on the
recorded constructor call. Lab runtime only (the vendored fork and the lab's OCR and layout models)."""
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
MODELS = "/lab-assets/rag/res/deepdoc"
THREADS = {"OCR_INTRA_OP_NUM_THREADS": "3", "OCR_INTER_OP_NUM_THREADS": "1"}
_OCR = None


def ocr():
    global _OCR
    if _OCR is None:
        sys.path.insert(0, str(HERE))
        sys.path.insert(0, str(HERE / "vendor"))
        import canonical_bootstrap
        canonical_bootstrap.write_inert_config()
        from deepdoc.vision import ocr as module
        _OCR = module
    return _OCR


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class OcrSessionOptionsTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(ocr().loaded_models.clear)
        ocr().loaded_models.clear()

    def assert_configured(self, options):
        self.assertEqual(options.intra_op_num_threads, 3)
        self.assertEqual(options.inter_op_num_threads, 1)
        self.assertFalse(options.enable_cpu_mem_arena)
        self.assertEqual(options.execution_mode, ocr().ort.ExecutionMode.ORT_SEQUENTIAL)

    def test_the_cpu_sessions_run_with_the_configured_options(self):
        for name in ("det", "layout"):
            with self.subTest(model=name):
                with mock.patch.dict(os.environ, THREADS):
                    session, run_options = ocr().load_model(MODELS, name)
                self.assertEqual(session.get_providers(), ["CPUExecutionProvider"])
                self.assert_configured(session.get_session_options())
                feed = session.get_inputs()[0]
                shape = [1, 3] + [d if isinstance(d, int) else 32 for d in feed.shape[2:]]
                outputs = session.run(None, {feed.name: np.zeros(shape, np.float32)}, run_options)
                self.assertTrue(outputs)

    def test_the_cuda_session_is_built_with_the_configured_options(self):
        module = ocr()
        calls = []
        torch = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: True, device_count=lambda: 1))
        with mock.patch.dict(os.environ, THREADS), mock.patch.dict(sys.modules, {"torch": torch}), \
                mock.patch.object(module, "pip_install_torch", lambda: None), \
                mock.patch.object(module.ort, "get_available_providers",
                                  lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"]), \
                mock.patch.object(module.ort, "InferenceSession", lambda *a, **kw: calls.append((a, kw)) or object()):
            module.load_model(MODELS, "det")
        [(args, kwargs)] = calls
        self.assertEqual(args, (os.path.join(MODELS, "det.onnx"),))
        self.assertEqual(kwargs["providers"], ["CUDAExecutionProvider"])
        self.assertNotIn("options", kwargs)
        self.assert_configured(kwargs["sess_options"])


if __name__ == "__main__":
    unittest.main()
