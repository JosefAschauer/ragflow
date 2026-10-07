# Jina v4 runtime calibration (2026-10-07, production idle)
Operator decision: the lab shares production's `jina-hf-runtime` (via `jina-egress:18080`), one
range at a time. Input: Conquest (O2 source) pages rendered once with pypdfium2 at scale 2
(144 dpi, the fork's `vision_page_dpi` default), RGB, encoded with the vendored
`HuggingFaceRetrievalRuntimeClient.encode_visual_pages` (`/pooling`, `token_embed`) from a
container in the ingestor's network namespace.

Result: identical inputs give bitwise-identical late multivectors.
- Pages 97, 105, 120, five runs of one 3-image request: same token counts (746, 725, 746 × 128),
  minimum per-token cosine 0.99999988 (float32 rounding of a unit dot product), MaxSim ratio 1.0.
- Page 97 alone, again alone, and inside an 8-image batch (pages 97–104): `np.array_equal` true
  for both comparisons.

Consequence for acceptance (plan v2 item 3): for the same rendered page, lab and recording vectors
must be equal exactly; a difference means a different input image (render, crop, orientation) or a
different runtime, not noise. Sparse vectors (SPLADE on CPU) are compared separately.

Scripts:
```python
import sys, json, time, numpy as np, pypdfium2
sys.path.insert(0, "/sidecar/vendor")
import types
for name in ("rag", "rag.llm"):  # bare packages: skip rag/llm/__init__ (it loads the fork config)
    m = types.ModuleType(name); m.__path__ = ["/sidecar/vendor/" + name.replace(".", "/")]; sys.modules[name] = m
from rag.llm.huggingface_retrieval_runtime import HuggingFaceRetrievalRuntimeClient
c = HuggingFaceRetrievalRuntimeClient(key="x", model_name="jinaai/jina-embeddings-v4", base_url="http://jina-egress:18080")
pdf = pypdfium2.PdfDocument("/calib/conquest.pdf")
pages = [97, 105, 120]
imgs = [pdf[p - 1].render(scale=144 / 72).to_pil().convert("RGB") for p in pages]
runs = []
for r in range(5):
    t = time.time(); vecs, _ = c.encode_visual_pages(imgs); runs.append(vecs); print("run", r, round(time.time() - t, 1), "s", [v.shape for v in vecs], flush=True)
out = {}
for i, p in enumerate(pages):
    base = runs[0][i]; tok_min = []; maxsim = []; shape_eq = []
    for r in runs[1:]:
        v = r[i]; shape_eq.append(v.shape == base.shape)
        if v.shape == base.shape:
            tok_min.append(float(np.min(np.sum(v * base, axis=1))))
        s = (v @ base.T).max(axis=1).mean() / (base @ base.T).max(axis=1).mean()
        maxsim.append(float(s))
    pooled = [float(np.dot(r[i].mean(0) / np.linalg.norm(r[i].mean(0)), base.mean(0) / np.linalg.norm(base.mean(0)))) for r in runs[1:]]
    out[p] = dict(tokens=base.shape[0], same_shape=shape_eq, min_token_cos=min(tok_min) if tok_min else None, maxsim_ratio_min=min(maxsim), pooled_cos_min=min(pooled))
print(json.dumps(out, indent=1))
```
```python
import sys, types, numpy as np, pypdfium2, json
sys.path.insert(0, "/sidecar/vendor")
for name in ("rag", "rag.llm"):
    m = types.ModuleType(name); m.__path__ = ["/sidecar/vendor/" + name.replace(".", "/")]; sys.modules[name] = m
from rag.llm.huggingface_retrieval_runtime import HuggingFaceRetrievalRuntimeClient
c = HuggingFaceRetrievalRuntimeClient(key="x", model_name="jinaai/jina-embeddings-v4", base_url="http://jina-egress:18080")
pdf = pypdfium2.PdfDocument("/calib/conquest.pdf")
imgs = [pdf[p - 1].render(scale=2).to_pil().convert("RGB") for p in range(97, 105)]
alone = c.encode_visual_pages([imgs[0]])[0][0]
batch8 = c.encode_visual_pages(imgs)[0][0]
again = c.encode_visual_pages([imgs[0]])[0][0]
f = lambda a, b: (a.shape == b.shape, bool(np.array_equal(a, b)), float(np.min(np.sum(a * b, 1))) if a.shape == b.shape else None)
print(json.dumps({"alone_vs_again": f(alone, again), "alone_vs_batch8": f(alone, batch8)}))
```

## SPLADE on CPU (plan v3 acceptance 3, R2-5)
Fork `SentenceTransformersSparseModel("naver/splade-v3-distilbert")`, lab image, offline, no GPU,
`OMP_NUM_THREADS=2` as `isolate()` sets it. Five texts (including an empty and a long one) encoded in two
separate processes; the pickled outputs are byte-identical. Consequence: lab and recording sparse
vectors must be equal exactly. Production runs SPLADE on CUDA, so its sparse values are compared
by attribution only (acceptance 4).
```python
import sys, types, pickle
sys.path.insert(0, "/sidecar/vendor")
for name in ("rag", "rag.utils"):
    m = types.ModuleType(name); m.__path__ = ["/sidecar/vendor/" + name.replace(".", "/")]; sys.modules[name] = m
from rag.utils.vision_sparse import SentenceTransformersSparseModel
m = SentenceTransformersSparseModel("naver/splade-v3-distilbert")
texts = ["The conquest of civilization: Egypt and the Nile valley.", "Figure 12. Map of the ancient Near East, c. 2500 B.C.",
         "Chapter IV. The Babylonian Age " * 20, "", "Pyramids at Gizeh; the Great Pyramid of Khufu."]
out = m.encode(texts)
pickle.dump(out, open(sys.argv[1], "wb")); print(type(out).__name__, len(out[0]) if isinstance(out, tuple) else len(out))
```
