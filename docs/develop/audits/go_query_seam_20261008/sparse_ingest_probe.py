import sys, asyncio, types
import numpy as np
sys.path.insert(0, "/sidecar")
import peewee
from canonical_bootstrap import write_inert_config, deny
peewee.Database.connect = deny
write_inert_config()
from lab_imports import activate
activate(resource_base="/lab-assets")
from common import settings
settings.DOC_ENGINE_QDRANT = True
settings.QDRANT = {"sparse_model": "token", "sparse_vocab_size": 4294967296}
from rag.utils.sparse_vector import get_sparse_embedding_model
from rag.llm.embedding_model import Base
print("token sparse model active:", get_sparse_embedding_model() is not None)
class M(Base):
    max_length = 8192
    def __init__(self): pass
    def encode(self, texts): return np.ones((len(texts), 4)), len(texts)
m = M()
print("model.supports_sparse():", m.supports_sparse())
from rag.svr.task_executor_refactor.embedding_service import EmbeddingService
class L:
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
ctx = types.SimpleNamespace(embed_limiter=L(), progress_cb=None, has_canceled_func=lambda *a: False, id="t", doc_id="d")
svc = EmbeddingService.__new__(EmbeddingService)
svc._task_context = ctx; svc._embedding_batch_size = 16
for k in ("ctx",): pass
docs = [{"docnm_kwd": "a.pdf", "title_tks": "a", "content_with_weight": "alpha beta", "content_ltks": "alpha beta"}]
try:
    asyncio.run(svc.embed_chunks(docs, m, {}))
except Exception as e:
    print("refactored embed raised:", type(e).__name__, e)
print("refactored path keys:", sorted(k for k in docs[0] if "vec" in k))
from rag.svr import task_executor as te
docs2 = [dict(docs[0])]; docs2[0].pop("q_4_vec", None)
