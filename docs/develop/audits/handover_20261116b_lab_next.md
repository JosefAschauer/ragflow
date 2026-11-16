# Handover 2026-11-16 (b): lab coordinator, after RC-153 unit 1

This file follows `handover_20261116_lab_next.md`, whose work order and binding operator decisions still apply. This
session (ragflow-go-cf) is still the coordinator and the only register writer.

## Done this session

- **RC-153 unit 1** (item 2 and the RC-149 residual): merged into `spike/go-qdrant-rc1` as `ed8fcf9e9`. **Not
  deployed.** Deploying needs the operator's OK.
  - Unit tests pass for `service/file`, `handler` and `entity`.
  - Mutation: 45 of 45 mutants killed (`audits/rc153_commit_authz_20261116/mutation_results.md`).
  - Sol r1 accepted with fixes; no second round, because no code changed after it.
  - Register: lines under RC-149 and RC-153 (`7f82b1351`).
  - The prod session has the guard order, as the reference for its fork RC-149/RC-156 unit (unit 2).
- **P5 U2 queue:** finished and **STOPPED_RED**.
  - c804462f: GREEN (`12bce26a0`).
  - a6b6a296: RED (`18ddab02a`). It completed 18 of 18 ranges with no OOM, but the non-reclaimable peak was 16.606 GiB
    against the 16 GiB gate. At the peak, two parse children of about 5.6 GiB each ran at once, on top of the
    ingestor.
  - The operator decides on a re-arm.
  - The prod reranker is running again on the all-clear. GPU use is about 16.6 of 24 GiB. Ask the prod session before
    the lab needs the GPU.
- **RC-153 unit 3 (items 1 and 3):** the enumeration is reviewed and accepted:
  - r2: `audits/rc153_items13_20261116/enumeration.md` (`51f8faf87`);
  - sol r1: `59fb4885e`.

  New register entry **RC-164** covers the D1-D9 defects (`e89d198b2`). The prod session answered Q7 and Q8
  (`cb7047597`):
  - the fork has the same shapes, and its folder delete destroys history objects;
  - production needs no file-commit repair.

  It also found RC-165 (`record_page_edit` swallows a failed put) and RC-166 (test residue in the production DB
  from 2026-10-24). Deleting those rows needs the operator's OK.

## Open operator decisions

1. Deploy unit 1 to the lab.
2. P5 U2 re-arm. The gate is failing; first decide child concurrency or revisit the 16 GiB gate. c804462f passed with
   only 5% headroom.
3. **Q8 (colpali `design.md` §11):** the jina runtime on transformers 5. Option A, the native loader, is recommended;
   its draft is `deprecated_colpali_20261116/u0b_native_loader_design.md`. If A: one sol pass, then implementation.
4. Q6 and Q7 of the colpali design were recorded as accepted on "go ahead"; the operator may object.
5. **Unit 3, enumeration Q1:** one bucket rule for every reader and for history, either the File's parent or the
   commit folder recorded on the File. Q2-Q9 are design questions the design should answer with a recommendation.

## Next steps, in order

1. Unit 3 design (Fable, hard design): answer Q1-Q9, with the D1-D9 fixes either in scope or explicitly deferred with
   reach evidence. Then sol review, at most 2 rounds.
2. U0a, the main image on `transformers>=5.15,<6`: builds are allowed now that the queue is stopped. The equivalence
   check needs the GPU, so get the operator's OK and coordinate with the prod session first.
3. Handover units 4-8 as listed in the first handover. Units 7 and 8 can run on merit.

## Traps seen this session

- `docker/go-lab-test.sh` in a worktree needs these mountpoints first: `.cache`,
  `internal/binding/cpp/cmake-build-release`, and an empty `deps/cl100k_base.tiktoken`. Also set
  `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
  `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
- For mutation overlays through `BUILDER_EXTRA`, stage mutated files under path-unique names. Two files with the same
  basename overwrite each other.
