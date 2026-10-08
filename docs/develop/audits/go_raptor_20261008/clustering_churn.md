# RAPTOR clustering run-to-run variance (2026-10-08)

Question: how far does the fork's cluster membership move between runs on identical input, and does
seeding UMAP remove it? Decides the Gate R oracle (map §5.4).

## Method
- Code: the vendored `RecursiveAbstractiveProcessing4TreeOrganizedRetrieval.clustering`
  (`vision_sidecar/vendor/rag/advanced_rag/knowlege_compile/raptor.py:319-365`), imported through the
  sidecar bootstrap (`write_inert_config`, `lab_imports.activate`), constructor arguments as production KB
  `a1da760e` stores them (`max_cluster=64`, `threshold=0.1`, `random_state=0` from `random_seed`, GMM).
- Runtime: `ragflow-go-lab-app:local`, `/lab-python` (umap-learn 0.5.9.post2, scikit-learn 1.8.0,
  numpy 2.4.6, numba 0.65.1), `--network none`, no model or store call.
- Input: real text embeddings (`dense`, 2048-d) of two production documents, read-only from production
  Qdrant collection `ragflow_18ae692a25c011f0b40b0242ac140007` (first 1024 points by scroll order; the
  TOC row excluded): `f8e3a40eb5bd11f18ac99777590d85b3`, `597b0f58b32c11f181271de208d4ec14`. Prefixes of
  9, 30, 120 and 1024 points.
- Each input clustered 4 times in one process; pairwise adjusted Rand index (ARI) of the labels and
  count of label-identical pairs (of 6).

## Result: unseeded (the fork as vendored)

| doc | n | clusters per run | ARI min/max | identical pairs |
|---|---|---|---|---|
| f8e3a40e | 9 | 9, 9, 9, 9 | 1.000/1.000 | 1/6 (permuted singletons) |
| f8e3a40e | 30 | 4, 2, 2, 2 | 0.420/0.867 | 0/6 |
| f8e3a40e | 120 | 10, 9, 10, 10 | 0.690/0.849 | 0/6 |
| f8e3a40e | 1024 | 47, 52, 56, 59 | 0.696/0.741 | 0/6 |
| 597b0f58 | 9 | 9, 9, 9, 9 | 1.000/1.000 | 1/6 (permuted singletons) |
| 597b0f58 | 30 | 19, 6, 5, 7 | 0.252/0.762 | 0/6 |
| 597b0f58 | 120 | 6, 9, 9, 7 | 0.347/0.587 | 0/6 |
| 597b0f58 | 1024 | 36, 34, 50, 56 | 0.551/0.682 | 0/6 |

At n = 9 every run returns one cluster per point; the layer loop then collapses the layer into one
cluster (`raptor.py:891-901`), so the summary is the same. At n ≤ 8 the loop never clusters
(`small_layer_collapse=8`, `raptor.py:853`). Above that, membership and the cluster count change on every
run.

## Result: UMAP seeded (`umap.UMAP(random_state=0, ...)`, the candidate fork fix)

| doc | n | clusters per run | ARI | identical pairs |
|---|---|---|---|---|
| f8e3a40e | 30 / 120 / 1024 | 2 / 9 / 56 (all runs) | 1.000 | 6/6 each |
| 597b0f58 | 30 / 120 / 1024 | 5 / 8 / 36 (all runs) | 1.000 | 6/6 each |

Seeding UMAP alone makes the labels identical (GMM is already seeded with `random_seed`). Not measured:
equality across processes and hosts (`random_state` makes umap-learn run single-threaded; numba codegen
per CPU is the remaining risk).

## Consequences
- Fork defect F-R-1 (unseeded UMAP) confirmed by measurement; F-R-2 (completion-order layers) is a
  separate source of variance for any document with more than one cluster in a layer.
- An exact oracle exists without any fork change only for documents with at most 9 leaves (one summary).
- An exact oracle for clustered documents needs the fork fix in production and a re-vendor (L1/L13), as
  for invariant 170 in Gate T.

Scripts: session scratchpad `churn/exp.py`, `churn/exp_seeded.py` (inputs not retained: production
vectors).
