"""Embedding check golden (F-SET-4 v2 shape table E1-E8): what the fork's own check_embedding answers.

Prints testdata/embedding_check_golden.json: per case the sample dicts, the stub encoder and the fork's
`(status, result)`. test_fork_embedding_check.py runs the worker's copy (fork_embedding_check.check) on the same
samples with the same encoder and requires the same answer, and regenerates this file and diffs it.

How the fork's function runs here: `check_embedding` is cut by `ast` from the vendored
api/apps/services/dataset_api_service.py (its sha256 is recorded and must equal manifest.json's) with exactly one
statement taken out, the nested `sample_random_chunks_with_vectors` definition, so its call resolves to the case's
sampler (the sample dicts Go builds). Everything else runs as written in one namespace whose outside names are
stubs: KnowledgebaseService (accessible, get_by_id), verify_embedding_availability, resolve_model_config,
settings, and the local imports (LLMBundle = the case's stub encoder, LLMType, OrderByExpr, search); `numpy`,
`random`, `re`, `logging` and `RetCode` (vendored common/constants.py) are the real ones.

Run (lab runtime, or any interpreter with numpy): python -B harness/gen_embedding_check_golden.py
"""
import ast
import builtins
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
import types

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
VENDOR = SIDECAR / "vendor"
SOURCE = "api/apps/services/dataset_api_service.py"
DATASET = "kb-golden"
EMBD_ID = "jina-embeddings-v4@jina-runtime@HuggingFace"


def unit(*values):
    norm = sum(v * v for v in values) ** 0.5
    return [v / norm for v in values]


def sample(chunk_id, vector, content="text", **over):
    """A sample dict as Go builds it (route.EmbeddingCheckSample)."""
    s = {"chunk_id": chunk_id, "kb_id": DATASET, "doc_id": "doc-1", "doc_name": "Doc", "vector_field":
         "q_%d_vec" % len(vector) if vector else None, "vector_dim": len(vector), "vector": vector,
         "page_num_int": [1], "position_int": [[1, 0, 10, 0, 10]], "top_int": [0], "content_with_weight": content,
         "question_kwd": []}
    s.update(over)
    return s


# encoder: {"vectors": {text: vector}} answers encode(texts) with those vectors; {"raises": text} raises
# RuntimeError(text).
CASES = [
    {"name": "E1 compatible: every stored vector reproduced, content only",
     "samples": [sample("c1", unit(1, 2, 3), "alpha"), sample("c2", unit(3, 1, 0), "beta")],
     "encoder": {"vectors": {"Doc": unit(0, 0, 1), "alpha": unit(1, 2, 3), "beta": unit(3, 1, 0)}}},
    {"name": "E1 compatible through the title mix",
     "samples": [sample("c1", unit(1, 1, 0), "alpha")],
     "encoder": {"vectors": {"Doc": unit(1, 0, 0), "alpha": unit(1, 1.3, 0)}}},
    {"name": "E2 incompatible: not_effective with the data",
     "samples": [sample("c1", unit(1, 0, 0), "alpha"), sample("c2", unit(0, 1, 0), "beta")],
     "encoder": {"vectors": {"Doc": unit(0, 0, 1), "alpha": unit(0, 1, 0), "beta": unit(0, 0, 1)}}},
    {"name": "E3 no samples",
     "samples": [], "encoder": {"vectors": {}}},
    {"name": "E4a dimension mismatch",
     "samples": [sample("c1", unit(1, 0), "alpha")],
     "encoder": {"vectors": {"Doc": unit(0, 0, 1), "alpha": unit(1, 0, 0)}}},
    {"name": "E4b encoder raises",
     "samples": [sample("c1", unit(1, 0, 0), "alpha")],
     "encoder": {"raises": "connection refused"}},
    {"name": "E7 every sample without text or without a stored vector",
     "samples": [sample("c1", unit(1, 0, 0), ""), sample("c2", [], "beta"),
                 sample("c3", unit(1, 0, 0), "<table><tr><td></td></tr></table>")],
     "encoder": {"vectors": {}}},
    {"name": "E7 skipped samples next to a valid one stay in the results",
     "samples": [sample("c1", unit(1, 0, 0), ""), sample("c2", unit(1, 2, 2), "beta")],
     "encoder": {"vectors": {"Doc": unit(0, 0, 1), "beta": unit(1, 2, 2)}}},
    {"name": "E8 the 0.9 edge: round(mean, 6) over unrounded similarities",
     "samples": [sample("c1", [1.0, 0.0], "alpha"), sample("c2", [1.0, 0.0], "beta")],
     "encoder": {"vectors": {"Doc": [0.0, 1.0], "alpha": [0.8999996, (1 - 0.8999996 ** 2) ** 0.5],
                             "beta": [0.8999996, (1 - 0.8999996 ** 2) ** 0.5]}}},
    {"name": "E8 just below the edge",
     "samples": [sample("c1", [1.0, 0.0], "alpha")],
     "encoder": {"vectors": {"Doc": [0.0, 1.0], "alpha": [0.899999, (1 - 0.899999 ** 2) ** 0.5]}}},
    {"name": "E8 match_mode is the last valid sample's",
     "samples": [sample("c1", unit(1, 1, 0), "alpha"), sample("c2", unit(1, 2, 3), "beta")],
     "encoder": {"vectors": {"Doc": unit(1, 0, 0), "alpha": unit(1, 1.3, 0), "beta": unit(1, 2, 3)}}},
    {"name": "null fields: title falls back, questions win over content, table tags cleaned",
     "samples": [sample("c1", unit(2, 1, 0), "content", doc_id=None, doc_name=None, vector_field=None,
                        page_num_int=None, position_int=None, top_int=None, question_kwd=["q one", "q two"]),
                 sample("c2", unit(1, 1, 1), "<table><tr><td>cell</td></tr></table>")],
     "encoder": {"vectors": {"Title": unit(0, 0, 1), "q one\nq two": unit(2, 1, 0), "Doc": unit(0, 1, 0),
                             "cell": unit(1, 1, 0.9)}}},
]


def stub_bundle(encoder, np):
    class StubBundle:
        """LLMBundle(kb.tenant_id, config) with the case's encoder."""

        def __init__(self, tenant_id, config):
            self.tenant_id, self.config = tenant_id, config

        def encode(self, texts):
            if "raises" in encoder:
                raise RuntimeError(encoder["raises"])
            return np.array([np.array(encoder["vectors"][t]) for t in texts]), 3 * len(texts)

    return StubBundle


def vendored_function():
    """check_embedding's definition from the vendored file without its nested sampler, and the file's sha256."""
    path = VENDOR / SOURCE
    raw = path.read_bytes()
    manifest = json.loads((SIDECAR / "manifest.json").read_text())
    digest = hashlib.sha256(raw).hexdigest()
    recorded = manifest["files"].get(SOURCE, {}).get("sha256")
    if recorded != digest:
        raise SystemExit("%s: sha256 %s is not manifest.json's %s" % (SOURCE, digest, recorded))
    tree = ast.parse(raw.decode("utf-8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "check_embedding"]
    if len(nodes) != 1:
        raise SystemExit("check_embedding: %d definitions" % len(nodes))
    fn = nodes[0]
    samplers = [n for n in fn.body if isinstance(n, ast.FunctionDef) and n.name == "sample_random_chunks_with_vectors"]
    if len(samplers) != 1:
        raise SystemExit("check_embedding: the nested sampler is no longer one definition")
    fn.body = [n for n in fn.body if n is not samplers[0]]
    return compile(ast.Module(body=[fn], type_ignores=[]), str(VENDOR / SOURCE), "exec"), digest


def fork_answer(code, case):
    import numpy as np
    sys.path.insert(0, str(VENDOR))
    try:
        from common.constants import RetCode
    finally:
        sys.path.remove(str(VENDOR))
    bundle = stub_bundle(case["encoder"], np)
    stubs = {
        "api.db.services.llm_service": {"LLMBundle": bundle},
        "common.constants": {"LLMType": types.SimpleNamespace(EMBEDDING="embedding"), "RetCode": RetCode},
        "common.doc_store.doc_store_base": {"OrderByExpr": object},
        "rag.nlp": {"search": types.SimpleNamespace()},
    }

    def _import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in stubs:
            return types.SimpleNamespace(**stubs[name])
        if name in ("random", "numpy"):
            return builtins.__import__(name, globals, locals, fromlist, level)
        raise ImportError("check_embedding imports %s, which the harness does not stub" % name)

    kb = types.SimpleNamespace(tenant_id="tenant-golden")
    ns = {
        "__builtins__": dict(vars(builtins), __import__=_import),
        "logging": logging, "re": re,
        "KnowledgebaseService": types.SimpleNamespace(accessible=lambda dataset_id, tenant_id: True,
                                                      get_by_id=lambda dataset_id: (True, kb)),
        "verify_embedding_availability": lambda embd_id, tenant_id: (True, None),
        "resolve_model_config": lambda tenant_id, model_type, embd_id: {"llm_name": "stub"},
        "settings": types.SimpleNamespace(docStoreConn=None),
        "sample_random_chunks_with_vectors": lambda conn, tenant_id, kb_id, n: case["samples"],
    }
    exec(code, ns)
    status, result = ns["check_embedding"](DATASET, "tenant-golden", {"embd_id": EMBD_ID})
    return [status, json.loads(json.dumps(result))]


def generate():
    logging.disable(logging.CRITICAL)
    code, digest = vendored_function()
    cases = [dict(case, answer=fork_answer(code, case)) for case in CASES]
    return {"source": SOURCE, "source_sha256": digest, "dataset_id": DATASET, "embd_id": EMBD_ID, "cases": cases}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(generate(), indent=1, sort_keys=True) + "\n")
