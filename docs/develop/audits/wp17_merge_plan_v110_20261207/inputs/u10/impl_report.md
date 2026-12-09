# U10 implementation record (2026-12-09; implementer report, recorded by the lead)

The implementer could not write its report file (harness refusal), so the lead records it here. Raw logs:
`/home/jo/rf/ragflow-go-lab/build-wp17/u10-work/` (`baseline_pkg.log`, `pkg_r3.log`, `full_r1.log`, `build_go.log`,
`mutants/`, `mut_<M>.log`, `mutants_summary.txt`).

- **Commit:** `2a4def0a6` on `wp17/merge-v110` (parent `b065f0417`), not pushed. Files: `connector.go`,
  `chunkstore_update.go`, `send_errors_test.go` (new), `getchunk_missing_test.go`, `vision_quantization_test.go`,
  `go_lab_rebase_prompt.md` (L17, L108). `.serena/project.yml` md5 unchanged (`d6814b43…`, lead re-checked).
- **Fail states:** (a) not hit; (c) not hit (the package already imported `common`; build rc 0).
- **Impact:** `send` has 5 callers, `request` 43, all in `internal/engine/qdrant`. `StatusError` has one
  construction; 7 consumers read `.Status` only (chunkstore.go:91, :164, :229, :443; vision.go:244, :339;
  docengine.go:543). No `Body` reader. Type matchers reached by these errors use `errors.As/Is`
  (`forkrun/enrich_failure.go:72`, `dao/retry.go:105`). No production text matcher on this client's text. **Corrected
  by diff r1 F1 (amendment §10):** the upstream syncer classifier `isTransientSyncError` matches transport texts. Judged
  not a stop: `dify_retrieval_handler.go:366` "not_found" (an ES marker; the Qdrant 404 body reads "Not found: …").
  Serena was not available to the subagent; grep was used instead.
- **S1 C2 check: the lab router is NOT S1's only DB-text producer.** S1 = `handler/document.go:212, :227, :237`.
  Upstream wraps present at `v1.1.0`: `service/document/document_artifact.go:72` "load image document: %w",
  `:120` "load thumbnail document: %w", `:158` "load image dataset tenant: %w". The lab hops are the permission policy
  and the fork Qdrant router (`engine/fork_qdrant_router.go:174`, `:221-229`, `:257-266`). So a router-only C2
  redaction would not close S1. Per amendment §5, nothing is added to the D6/C2 operator item.
- **Unplanned test edit:** `vision_quantization_test.go:162` asserted "connection refused" in a transport error.
  It was rewritten to `errors.As(*RequestError)` with class `transport` plus `errors.Is(<injected error>)`. M1a turns
  it red.
- **Verification (wp17 runner):**
  - package `-v`: rc 0, 280 PASS, 0 FAIL;
  - full unit tier `./... -v`: rc 0, 189 `ok`, 0 FAIL (the same as the U4 baseline);
  - `build --go`: rc 0;
  - `--api --help` and `--ingestor --help` in the app image: rc 0 with usage text (the brief expected 1);
  - builder `ld.lld`: LLD 20.1.8;
  - gofmt clean.
- **Mutants:** all 21 runs red on their named pins (M1a, M1b, M2, M3, M5, M6a, M6b, M7a, M7b, M7b1-3, M7c, M7c2,
  M8a-d, M9 against getchunk_missing and vision_quantization `a9_404_is_absent` / `a13_404_is_the_status_error`).
- **Not pinned:** the plain returns `:93`, `:99`, `:111`, `:118`; a cancelled caller context; a cut or oversized 404.
  Tagged tiers were not run (183 tagged files were grepped; no old-text assertions).
- **Deviation:** the `StatusError` log line has no `class` field. L17 got two extra sentences naming the types and
  the pin file.

## Fix round 1 (diff r1 F1 + F5): `4d14c88db` (parent `2a4def0a6`), not pushed

- `connector.go`: `connectionClass` appends `: connection refused` / `: connection reset` by `errors.Is` on
  `syscall.ECONNREFUSED` / `ECONNRESET`, on `transport` and `response read`; `timeout` first. `StatusError.Error()`
  appends `http.StatusText(n)` when non-empty.
- Pins: Q1 and Q6 texts updated; Q10 (`TestSendConnectionTokensComeFromErrno`: reset read path, reset Do path, a
  "connection refused" text without errno gets no token); Q11 (`TestStatusErrorNamesTheStandardStatusText`: 408,
  429, 599; a body "sentinel temporary timeout" never reaches the text). New `internal/syncer/qdrant_transient_test.go`
  `TestQdrantDeleteFailuresStayTransient`: real client errors from `ChunkStore.DeleteChunks`, wrapped as
  `deleteDocEngineData` does; refused, reset read, reset Do, 408 → `transient`, 4 attempts. No import cycle.
- Three-tree control (syncer pin): `b065f0417` client overlaid rc 0 GREEN; `2a4def0a6` overlaid rc 1 RED (all 4 cells
  `non_transient`); fix rc 0 GREEN (`control_*.log`, `r1_syncer.log`).
- Mutants (`mutants_r1/`): R1 drop refused, R2 drop reset, R3 drop StatusText: red on syncer and qdrant pins; R4
  (token from text): red on Q10.
- Verify: qdrant pkg rc 0 (285 PASS, 0 FAIL); syncer rc 0; full unit tier rc 0, 189 ok, 0 FAIL; `build --go` rc 0;
  `--api`/`--ingestor` help rc 0; gofmt clean. `ld.lld` not re-run (20.1.8 earlier this session, same image).
- Open risks: the refused cells rely on a closed httptest port (F4); the reset cells are synthetic errno chains; Qdrant
  status codes not verified at source (corrected by diff r2 F1: any non-2xx whose standard text holds no classifier
  word and whose body alone said timeout/temporary/too many requests is now not transient, standard codes included,
  amendment §11); the classifier now
  depends on these tokens (the syncer pin guards it); F2 gap kept.
