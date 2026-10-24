# Handover S3e: slice 4, lab data (written 2026-10-24)

## Hard facts (verified 2026-10-24)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`. S3c (`295390834`) is **deployed** since
  19:59 UTC: binary sha256 `be8a734028debf03…` in `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`, api and
  admin recreated, ingestor untouched (old inode). Backups `*.20261024_pre_s3c` in `/home/jo/rf/ragflow-go-lab/backups/`.
  Evidence: `s3d_evidence.md`.
- S33 re-run PASS on the gateway criteria (non-stream and stream, `refusals []`, `text_scroll` 10). Both turns answer
  `empty_response` (F5, recorded as a lab defect: the stub dialog cannot reproduce production's multimodal music
  path; production's music dialog runs paid `deepseek-V4-Pro` + `gemini-2.5-pro` grounding). Each turn sends one
  chat request that the strict `chat_stub.py` answers HTTP 500 (4 attempts); call site not identified.
- RC-30 registered (non-stream empty-response reply is the non-final placeholder without references; same code in
  production; not fixed).
- `labdata.ImageRefs` is `internal/forkquery/labdata/selection.go:117`. The fork's derivation is
  `_derived_vision_page_image_id` (production `api/db/services/vision_pipeline.py:2763-2772`):
  `f"{kb_id}-{xxh64('vision::<doc>::<page>')}"`, used as the fallback of `_page_context_image_id_for_page`.
- `s3b/classify/a5_missing_keys_prod.txt` lists 12 keys with `present`/`absent` in production; RC-29 explains the
  absent derived page images (documents without page-scope units).
- A4 stays refused until the RC-28 re-vendor (operator, 2026-10-24). No TCM turn on the live model without the
  operator's OK.
- Lab test command: `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2
  bash docker/go-lab-test.sh [-race] -count=1 <pkgs>`; the build-rc2 root is required (the rc2 `build.sh` wipes a
  mismatched native cache).

## Steps

1. **Enumeration (its own deliverable, reviewed before code).** Every caller and writer that `ImageRefs` reaches
   (CodeGraph impact + Serena for method values): the export, `fork_object_inventory`, the object step. Inventory
   which documents of TCM, Psychology and music have page-scope vision units (read-only Qdrant counts in the lab and
   production) and which derived keys exist in production MinIO. Find the reference of the four `kind=stored` keys
   (`0f819dab…`, `f9a896d0…`, `fcf27997…`, `ffb754b9…`; region crops saved by `image2id` under the unit id) or record
   them as open. Review: `codex-code-reviewer`, TIER complex.
2. **Design (design §2.4 of `s3c_design.md`), reviewed**: `ImageRefs` adds the derived page-image refs for documents
   with page-scope vision units; pin the derivation against the fork's formula (shared golden, one case per input
   shape: page present, page missing, doc without page units, kb/doc id missing). Backups before any lab data write.
3. **Implement** in `/home/jo/rf/ragflow_go-s3e` (create it yourself, `codegraph init`, plus the gitignored mountpoints
   `.cache/`, `internal/binding/cpp/cmake-build-release/`, `ragflow_deps/cl100k_base.tiktoken`); mutation-test every
   pin; review by tier, cap two rounds.
4. **Re-run the TCM object step**: the 4 other present-in-production keys of `a5_missing_keys_prod.txt` must land
   in lab MinIO and `fork_object_inventory`. The four `kind=stored` keys are also present in production; they must
   land too if step 1 found their reference, otherwise they stay recorded as open. Record in `s3e_evidence.md`; ledger checkpoint.

## Open, not in this slice

- F5: a music turn on production's configuration (paid) needs the operator's OK; it is also the first answer turn
  that would exercise music's multimodal object reads.
- RC-30 lab fix (vendored `dialog_service.py`): a separate small change with its own pin when scheduled.
- The unidentified stub-MISS chat call of the music turn (P1-P3/S1 candidates).
