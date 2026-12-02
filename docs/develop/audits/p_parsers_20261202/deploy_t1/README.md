# P-PARSERS T1 deploy (2026-12-02, lab)

Unit: T1, the image-model slot in canonical parse mode. It lifts `figure_description` and refuses RC-383 by name as
`docling_fallback`. Merge `28ea0b41b` (branch `p-parsers/t1` at `c596fb10c`) into `spike/go-qdrant-rc1`.

## Reviews
- Design: sol r1 and r2, both APPROVE WITH CHANGES, both applied; the review cap was reached (`review_t1_r1.md`,
  `review_t1_r2.md`).
- Code: one astra pass, APPROVE WITH CHANGES; F1 and F2 were fixed and F3 recorded (`review_t1_code_astra.md`). Then
  one sol pass on the fix round, APPROVE WITH CHANGES; N1 and N2 were fixed (`review_t1_fix_sol.md`). The code-review
  cap was reached.
- Pins: `T1_PINS.md`. Every pin was run green and against its mutant; L3 has no mutant by design.
- Operator decisions of 2026-12-02 (ENUMERATION.md, "Operator decisions"): D4 fails by name; Q10 became RC-388.

## Lead's own verification before the merge
- Go (`docker/go-lab-test.sh`, worktree, final tree `c596fb10c`): `forkrun`, `visioncanonical`, `forkquery/route`,
  `forkeval` (6 packages), `ingestion/service`. All 10 ok.
- Sidecar host pytest (`test_canonical.py`, `test_vendor.py`, at `71529435b`; no sidecar file changed after it):
  124 passed, 8 skipped.
- The implementer's lab-image suites (43/44 modules; `test_q1e_window` needs docker) and pyright (0 errors) are
  taken from its report.

## Deploy window (21:27 to 21:31Z)
- Preflight: 0 active `ingestion_task` rows. Of the open `task` rows, only 3 are `visual_graph_due`, the idle purge
  markers.
- Stopped api, ingestor and admin, then merged. The sidecar is live-mounted, so it switched with the merge. The
  merge's `internal/`, `vision_sidecar/` and `cmd/` sources are identical to `c596fb10c`.
- Binary: `build-u2adm/bin-p-parsers-t1/ragflow_server`, built by the implementer from `c596fb10c`. sha256
  `340d86369ac71faf…`, linker Ubuntu LLD 20.1.8, `--api --help` and `--ingestor --help` print their usage.
  - Backup of the previous binary (`23c090b5…`):
    `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-p-parsers-t1-20261202T212942Z`.
  - Swapped in with `.new` + `mv -f`, then `up -d --no-deps --pull never --force-recreate api ingestor admin`.
- After the deploy:
  - All three containers run `340d86369ac71faf`, with 0 restarts.
  - `/sidecar/canonical.py`, `canonical_bootstrap.py` and `manifest.json` md5 match the repo in all three.
  - Retrieval smoke (`smoke_retrieval.txt`): Psychology, music and TCM each returned http 200 with 30 chunks.
  - Log scan (`logs_*.txt`, the 15 minutes to 21:31Z): 0 hits for `byte drift|traceback|panic|stack overflow` or a
    tab-separated `error` level.

## Expected one-off effects
- Failed artifact-enrichment rows re-run once: the enrichment code identity changed, and `enrichmentRulesVersion`
  moved from 2 to 3.

## Not yet verified
- **The figure path at runtime** (U8 oracle O1-O4): this needs a throwaway lab tenant with an image default and the
  chat stub. It is the next step. The smoke above shows only that existing retrieval is unaffected.
