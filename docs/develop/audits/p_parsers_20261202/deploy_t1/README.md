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
  - **Not observed** as of about 22:15Z. The 31 `artifact_enrichment` rows at progress -1 were last updated on
    2026-11-18, and 32 rows sit at 1. Whether the re-run waits for a trigger, such as a document event or the
    sweep, was not checked.
  - **Settled 2026-12-03: no re-run was due.**
    - The re-arm is automatic. The fork sweep runs at ingestor startup and then every 30 s
      (`internal/ingestion/service/fork_document.go:343-361`). It re-queues a row at progress -1 only when the
      row's verdict cause is `failed` or `refused` and the row has not yet tried the new code identity (`rules:3`)
      (`rearmedByCode`, `internal/ingestion/forkrun/enrichment.go:591-598`, `:729-740`).
    - All 31 rows have cause `lane` (message `lane: capped …, cap 0`) and no `code` (read-only SELECT on the lab
      `task` table, 2026-12-03).
    - A lane-capped row is outside the rules-version re-arm, so this expectation was wrong.

## After the deploy, on the deployed tree (`dfcc35d0d`; same `internal/` and `vision_sidecar/` as the merge)
- **U8 oracle:** done, see `../oracle_t1/`. O1-O3 are EQUAL with the fork, and O4 fails in 70 s with no hang.
- **Lab-image sidecar suite** (the README loop, one module per process, main checkout): 43/44 modules OK, 1,630
  tests.
  - `test_q1e_window` fails 19 tests because the image has no `docker` binary ("timeout: failed to run command
    'docker': Permission denied"). This is the known exception.
- **Integration test `TestAdmitPoolThroughTheRealWorker`:** compiled from the main checkout with tags
  `cgo,static,integration` and run in `ragflow-go-lab-app:local` against the live `/sidecar`. PASS in 63.9 s.
  - The implementer's earlier PASS (`T1_PINS.md` 9.6) predates the review fix rounds.
  - In the same binary, `TestFigureVerdictCasesAdmit` and `TestRequestAdmitsFolderSegmentName` fail there only
    because they open `../../vision_sidecar/testdata/*.json` by relative path. They pass in the unit tier.
- **Tagged compiles:** every `integration`, `manual` and `e2e` test in `visioncanonical`, `forkrun`,
  `ingestion/service` and `forkquery/route` compiles (`-run XXX_none`, all four ok).
- **Assumption A1** (`T1_DESIGN.md` 198): checked. Lab `tenant_llm` has 0 rows.
- **Log rescan, 21:29Z to about 22:15Z:**
  - Ingestor: 2 errors, both deliberate oracle failures. One is O4's injected provider 500 (22:13:52). The other is
    the stub's "fixture miss" on the tall-page fitness run (21:45:39).
  - Admin: 0 errors.
  - API: 1 error that is **not attributed**. At 21:41:23 a
    `GET /api/v1/datasets/e2404b5a…/documents/412f485b…/chunks` returned 500, 156 bytes in 2 ms, with "no
    handler error attached". It is the oracle's `t1_lab.py chunks` call on a throwaway fitness dataset
    (`oracle_t1/fitness/o1-escaped-delimiter-compare.json`), made right after its login. That dataset is
    deleted, so it cannot be reproduced from the log. A 500 without a handler error is itself an observability gap.
    Next step: replay `chunks` on a fresh throwaway document.
    - **Attributed 2026-12-03 (replay):** the 500 is the known refusal of chunk listing on fork-profile datasets.
      - Setup: a fresh throwaway fork-profile dataset under the oracle user, holding the T1 figure PDF parsed to
        COMPLETED with 3 chunks.
      - Result: `GET …/documents/<doc>/chunks?page_size=100` returned HTTP 500 on all 3 calls, with body
        `{"code":500,"message":"search failed: qdrant contract operation unsupported: retrieval search (fork datasets
        are retrieved through POST /api/v1/retrieval)"}`. That is the 156-byte shape of the original.
      - This is the gap already recorded as REFUSED in readiness `status_A4.md` row 2d-5 (chunk add, update and list
        on fork-profile datasets). It is not a T1 regression and not a production defect, so there is no new
        register entry.
      - What remains is that `ListChunks` (`internal/handler/chunk.go:160-166`) maps the refusal and a deleted
        document ("document not found", reproduced on the deleted o1 document) to HTTP 500 instead of a typed
        4xx. That rides with 2d-5.
      - Cleanup: the dataset was deleted and the image instances were torn down; the oracle user has 0 datasets.

## Not verified
- MinIO object bytes (the crops): the lab MinIO credential read was refused.
- That each description lands on the right figure. The oracle compares the fork and the lab as multisets, so a
  description on the wrong figure that matches the fork's own mismatch passes (see RC-389).
- `OpenRouterCV` cloud behaviour: only stub mode was exercised.
- `c596fb10c`, the last fix round, had no reviewer after it because the cap was reached. It moved the endpoint rule
  into `visioncanonical`, so route now uses it too, and raised `enrichmentRulesVersion` from 2 to 3. It is covered by
  the tests above and the oracle.

## Known, pre-existing
- `TestALargeRunsChildrenAreAdmittedPerChild` is flaky, about 1 run in 20. This was seen before T1 and is not
  attributed to it.
- Joined-tenant gap (`T1_DESIGN.md` 194-196): the fork also accepts an image default from a joined tenant's provider.
  The lab does not, and treats that default as unresolvable.
