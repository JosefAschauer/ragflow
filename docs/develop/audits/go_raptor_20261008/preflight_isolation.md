# RAPTOR clustering under the sidecar isolation (preflight, 2026-10-08)

Review round 1, finding 20: `clustering_churn.md` ran without the audit hook and limits.

- Run: `ragflow-go-lab-app:local`, `--network none`, `--cap-drop ALL`, `no-new-privileges`, `/tmp` tmpfs,
  the ingestor's read-only `/sidecar`, `/lab-python`, `/lab-assets`, `/lab-hf` mounts. Script:
  `canonical_bootstrap.isolate("index")` (audit hook, RLIMIT_CPU/FSIZE/CORE, alarm, cleared environment,
  `OMP/OPENBLAS/MKL_NUM_THREADS=2`, inert config), the ORM connect denied, `lab_imports.activate`, then
  `from rag.advanced_rag.knowlege_compile import raptor` and one vendored `clustering()` on 120 production
  embeddings (2048-d, document `f8e3a40e…`, read-only from production Qdrant before isolation).
- Result: `PREFLIGHT_OK clusters 10`. The UMAP/numba import and JIT ran with no denied event and no
  extra allowance (numba wrote nothing outside `/tmp`; no network). Process inventory: `/sbin/ldconfig` ×3,
  `uname` ×1 — the set index mode already records (`vision_sidecar/test_canonical_index_toc.py:744`).
- One harness artifact, not a finding: a script mounted outside the read roots makes any traceback
  formatting (torch's import emits one) hit `file_read_denied`; the script must live under `/tmp` or
  `/sidecar`. The real mode's code lives in `/sidecar`.
- Consequence for slice R-a: the raptor mode needs no new hook allowance for clustering; the pin is a
  sidecar test that imports `raptor.py` and runs `clustering()` under `isolate("raptor")` (its own budget).

Script: session scratchpad `churn/preflight.py`.
