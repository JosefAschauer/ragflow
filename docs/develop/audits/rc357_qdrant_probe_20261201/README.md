# RC-357 Qdrant probe (2026-12-01)

The probe answers the two UNVERIFIED items in prod's RC-357 step 2 design (ragflow_p1 `242c7e876`,
`rc357_design_20261130.md`). The operator approved it on 2026-12-01.

- Target: lab `qdrant-go` (172.20.0.2), one throwaway collection `rc357probe_<hex>`, deleted afterwards (no
  leftovers).
- Server: Qdrant 1.19.0, commit `74f3e85b`, the same version and commit as prod's `qdrant`.
- Cluster mode is disabled on both, so both are single-node; prod was read with a read-only `GET /cluster`.
- Recipe: `probe.py <out>`, raw REST.
- Collection shape mirrors prod `_vision_vectors_config`: two MAX_SIM multivectors (hnsw m=0, Cosine) and a global
  vector (hnsw m=16). The update mirrors prod `set_vision_quantization`: both multivectors get
  `{quantization_config: cfg | "Disabled", on_disk: mode != "none"}`.
- Result `run1/`: FAILS 0.

## Q1: read-after-update visibility

`GET /collections/<c>`, sent right after the PATCH returns, already shows the new `quantization_config` and `on_disk`
on both multivectors. This held in 60 of 60 transitions: 10 rounds of int8 → binary → none → binary → int8 → none.
The PATCH took 2-3 ms.

- The collection `status` is `yellow` at that moment: the config is visible before the quantized index is rebuilt.
  Here the status reached `green` after about 0.5 s (300 points). A large collection takes longer.
- Back to `none`, the config reads `quantization_config` null and `on_disk` **false** (explicit, not null).

## Q2: rescore on an unquantized collection

`params.quantization {rescore: true, oversampling: 2.0}` on a collection with no quantization is accepted (HTTP 200).
It returns the same ids and scores as the same query without params. This was checked for the 2-stage shape (dense
prefetch, late query) and the 3-stage shape (global, dense, late).

A rescore query sent right after each switch, while the collection was still yellow, was also accepted (HTTP 200,
10 hits) in every mode.

## Limits

- Single node only, which matches prod. With cluster mode, consensus could delay visibility; that was not tested.
- Small vectors (8/4/4) and 300 points. Prod-size rebuild time and ranking quality during the yellow window were not
  measured; only acceptance was checked.
- Config visibility in the GET does not mean the quantized index exists yet; the `status` field shows that.
