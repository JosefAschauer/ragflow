# colpali_engine removal and Sentence Transformers v6: enumeration (2026-11-16)

Operator rule 2026-11-16: no deprecated modules, in production (ragflow_p1) or the lab (ragflow_go, including
`vision_sidecar/vendor`). `colpali-engine` is the first case: its README says "`colpali-engine` is now deprecated" and
recommends `sentence-transformers[image]>=6.0.0` (https://github.com/illuin-tech/colpali, read 2026-11-16; the
deprecation date is not shown).

The work was read-only: explorer agents covered both trees, plus a web pass. Tags: READ = span read; TRACED = followed
by grep; INFERRED = reasoned from config/docs, not from a live database. Fork at `fb972ca9c`. The lab vendor file
`rag/llm/vision_retrieval_model.py` is byte-identical to the fork's (diff empty).

## 1. Verdict

- `colpali_engine` has exactly one use: `_ColPaliEngineAdapter` (`rag/llm/vision_retrieval_model.py:517-`). It imports
  `colpali_engine.models` dynamically (`:595-596`, through `_resolve_module_attr :121-128`). READ.
- **It is not installed anywhere:** colpali-engine is declared in no dependency file of either tree (fork
  `pyproject.toml`, `uv.lock`, `requirements*`, `docker/`, `Dockerfile*`; lab vendor `pyproject.toml`, lab Dockerfiles).
  TRACED. Selecting the adapter would raise `ModuleNotFoundError`, so the path is dead and cannot run as declared.
- **No configured model reaches it:**
  - Production and the lab use jina-embeddings-v4. They reach it remotely through the `jina-hf-runtime` container
    (`rag/llm/huggingface_retrieval_runtime.py:39-49`), or locally through `_JinaEmbeddingsV4Adapter`, which comes
    first in adapter order (`:299-325`, `:645-650`). INFERRED from configuration and audit records; the live tenant
    records were not queried.
- The Sentence Transformers 5→6 bump reaches one runtime call in the main process:
  `SparseEncoder(model_name, device=..., backend="torch")` (`rag/utils/vision_sparse.py:42-51`), used when
  `vision_sparse_mode == "sentence_transformers"` (`vision_rag.py:87`). READ. The v6 release lists no
  SparseEncoder-specific break apart from `SparseTripletEvaluator`, which we don't use (web).
- Dependency floors of v6 (`transformers>=5,<6`, `huggingface-hub>=1.3,<2`, `torch>=2.2`, Python >= 3.10) are already
  met. The fork lock resolves transformers 5.8.1 and huggingface-hub 1.21.0. READ.

## 2. Adapter dispatch (READ, `vision_retrieval_model.py`)

Order `_LOCAL_HF_ADAPTERS :645-650`, first match wins (`_resolve_adapter :1010-1017`; no match raises RuntimeError):

| # | Adapter | Claims | Runtime |
|---|---|---|---|
| 1 | `_JinaEmbeddingsV4Adapter :299-325` | name contains `jina-embeddings-v4` | transformers `AutoModel`, `trust_remote_code` |
| 2 | `_NemotronColEmbedAdapter :384-` | `nemotron-colembed` / `qwen3_vl_nemotron_embed` | transformers, `trust_remote_code` |
| 3 | `_TransformersRetrievalAdapter :438-` | model_type colpali/colqwen2/colmodernvbert, or `-hf` colpali/colmodernvbert repos | transformers-native classes |
| 4 | `_ColPaliEngineAdapter :517-` | `_FAMILY_RULES :527-535`: colqwen3.5, colqwen3, colqwen2.5omni, colqwen2.5, colqwen2, colmodernvbert, colpali (non-`-hf`) | **colpali_engine (deprecated, not installed)** |

The remote gate sends only the explicit jina-v4 profile, or a `base_url` with model name in
`{jinaai/jina-embeddings-v4, jinaai/jina-embeddings-v4-vllm-retrieval}`, to `jina-hf-runtime`
(`retrieval_runtime_profile.py:23-26`).

## 3. Other places that name it

- Test stubs (module-prefix lists, not imports), the same three files in both trees:
  - `test/unit_test/api/db/services/conftest.py:145`
  - `test/unit_test/api/utils/test_api_utils_parser_config.py:94`
  - `test/unit_test/api/utils/test_tenant_utils.py:95`
- `visual-rag-toolkit` 0.2.0 depends on neither colpali-engine nor sentence-transformers (fork `uv.lock:11054-11070`).
- `jina-hf-runtime` (fork `docker/jina_runtime/`): FastAPI + `transformers.AutoModel` (`server.py:32`).
  `requirements.txt` pins `transformers>=4.49,<5`, with no colpali-engine or sentence-transformers. It is a separate
  image; its transformers 4.x line is superseded, not marked deprecated. Recorded, out of scope here.

## 4. Web facts used (sources in the session record; v6 date only from a secondary source)

- Sentence Transformers v6 `MultiVectorEncoder`:
  - `encode_query` / `encode_document`;
  - a list of `(tokens, dim)` tensors;
  - `similarity` = MaxSim;
  - images through `encode_document`.
- It loads ColQwen2.5 (`vidore/colqwen2.5-v0.2`), `athrael-soju/colqwen3.5-4.5B-v3` (320-d, needs transformers >= 5.2)
  and `TomoroAI/tomoro-colqwen3-embed-4b`.
- jina-embeddings-v4: the Sentence Transformers path gives dense output only. Multi-vector output needs the raw
  transformers path (`return_multivector=True`), which is what adapter 1 and `jina-hf-runtime` use. Under transformers 5
  its remote code is untested in-process; `jina-hf-runtime` stays on 4.x.

## 5. Consequences for the design (no design here)

1. Delete `_ColPaliEngineAdapter`, its `_FAMILY_RULES` and the three test stub prefixes (AGENTS.md: prefer deletion;
   nothing reaches it, nothing installs it).
2. Bump `sentence-transformers` to `>=6.0.0,<7.0.0` in the fork `pyproject.toml`/`uv.lock` (lab vendor follows by
   re-vendor). Pin `SparseEncoder` construction and one encode on v6.
3. Whether to add a Sentence Transformers v6 `MultiVectorEncoder` adapter for the ColQwen3/3.5 family belongs to the
   "ColQwen3.5 on new datasets" decision. That splits text and vision encoders (operator, 2026-11-16) and is its own
   design, not part of the removal.
4. Ownership: the fork change is the ragflow_p1 session's. The lab re-vendors from that commit (manifest + `vendor_tool.py
   verify`); the API, ingestor and admin containers must be recreated after a manifest change.
5. Live check (2026-11-16, read-only):
   - **Lab:** no `tenant_llm` row and no dataset names a ColQwen/ColPali model.
   - **Production:** 4 `tenant_llm` rows (`HuggingFace` / `vidore/colqwen2.5-v0.2`, `vision_retrieval`, `used_tokens`
     0, registered 2026-03-16 to 07-09, tenants `18ae692a…`, `70fa9bbd…`, `72d7ab0b…`, `233713647b…`).
     One dataset uses it as its vision model: `qdrant_vision_test` (`ba42fce0…`, 1 document, valid, updated
     2026-10-26).
   - **Production image:** `/ragflow-src/.venv` has sentence-transformers 5.6.0 and transformers 5.8.1, and
     `colpali_engine` is not importable.
   - **Effect:** `vidore/colqwen2.5-v0.2` does not end in `-hf`, and the PEFT repo is expected to have no `model_type`,
     so adapter 3 does not claim it. Adapter 4 matches `colqwen2.5` and fails on import. That dataset's in-process vision
     encoder cannot load (INFERRED from the code, not run). Register RC-161.
   - **For the design:** deleting adapter 4 leaves these rows pointing at a model nothing can load. Per "migrate, don't
     shim", either:
     - load ColQwen2.5 through Sentence Transformers v6 `MultiVectorEncoder` (supported per its model card), or
     - remove the model rows and the test dataset.

     Operator decision.

## 6. Operator decision (2026-11-16, binding)

Keep `vidore/colqwen2.5-v0.2`. Load it, and the ColQwen/ColPali family that `_ColPaliEngineAdapter` claims today,
through Sentence Transformers v6 `MultiVectorEncoder`. Delete `_ColPaliEngineAdapter` and colpali_engine from both
trees, and bump sentence-transformers to v6. The adapter also becomes the path for ColQwen3.5 on new datasets later.
