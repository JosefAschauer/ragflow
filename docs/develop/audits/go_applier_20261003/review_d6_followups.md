# Review: D6 follow-ups (2ef06dde9..d1c9fd00f)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model verification pass. Every
row was re-checked against the code at d1c9fd00f. Codex ran `-s read-only` and left the tree
unchanged. The untracked `d6_evidence/o1-docling-fixed*` files were already present at Codex's
first `git status`, so they are the invoker's live evidence.

Commits: ffdb0ca75 (startup config redaction), 3762f6e1a (D6 review fixes), d1c9fd00f (Docling
partial guard, RLIMIT_AS removal).

| # | Sev | File:Line | Finding | Verified? |
|---|---|---|---|---|
| 1 | Medium | internal/server/config.go:282,311-316 | Redaction matches key names only. Credentials embedded in values are printed verbatim, for example `es.hosts: https://user:pw@host`, `infinity.uri`, `*.base_url`, or an Azure `container_url` that carries a SAS query (`sig=`). No checked-in config (conf/, docker template, lab tmpl) has userinfo today, so the exposure depends on the deployment. Fix: also redact URL userinfo with `url.Parse` + `User.Redacted()`, and SAS or `sig=` query values. | VERIFIED (code path); exposure depends on the config |
| 2 | Medium | internal/server/config.go:296-303 | A map or slice under a secret-named key loses its parent's classification. `api_key: {value: "k"}` prints `k`, because the recursion only checks the child key `value`. No checked-in config uses this shape: every secret-named key is a scalar. Fix: if the parent key matches, redact the whole subtree. | VERIFIED (code path) |
| 3 | Low-Medium | internal/server/config.go:296-303 + internal/server/config/fork_sidecar_config.go:7-11 | `fork_sidecar.env` is a `[]string` of `KEY=VALUE` and is "the child's whole environment". `redactValue("env", ["HF_TOKEN=..."])` runs each item against key `env`, matches nothing and prints the value. The lab has `env: []`, so this is latent until a credential is placed there. Fix: classify each `KEY=VALUE` item by its KEY. | VERIFIED (code path) |
| 4 | Low | internal/server/config.go:282 | Substring matching over-redacts diagnostics. `authentication.disable_password_login` (a bool that matters for security) and OAuth `token_url`/`authorization_url` (`token_url` contains "token") are logged as `<redacted>`. Also not covered: `http_app_key` (paired with `http_secret_key`). | VERIFIED |
| 5 | Low | internal/server/config_redact_test.go:26-59 | The test does not catch some mutations. `password`, `secret` (via `Secret_Key`), `api_key` (via `host_api_key`) and `access_key` are covered. Dropping `"token"` passes, because the only token fixture is `""`, which returns before the key check. `"apikey"` and `"private_key"` have no fixture. There are no URL/userinfo, map-under-secret or env-list cases (#1-#3). | VERIFIED (static) |
| 6 | Low-Medium | vision_sidecar/canonical_bootstrap.py:151-158; docs/develop/go_lab_rebase_prompt.md:520-522 | Removing RLIMIT_AS removes the only per-process memory bound. `visioncanonical/process_linux.go` sets only `Setpgid` (no rlimit, no `oom_score_adj`). The sidecar child shares the ingestor container's 12 GiB cgroup (`compose.go-app.yml` `mem_limit: 12g`) with the Go ingestor, with `max_concurrent_workers: 2`. A runaway conversion now ends in a cgroup OOM kill that can hit the Go ingestor or the other job's sidecar, where before only its own range failed. L22's "bounded by the container cgroup only" is accurate but does not state this consequence. Container-level isolation is unchanged. A low-cost mitigation is to write `1000` to `/proc/self/oom_score_adj` in `isolate()`, so the sidecar is the preferred OOM victim. | VERIFIED |
| 7 | Medium | docs/develop/audits/go_applier_20261003/d6_selfcheck.py:52-53,83-87 | The self-check reads only the inventory-derived object lines. The `^(\S+/\S+) (\d+) ([0-9a-f]{64})$` pattern cannot match the 4-field `MARK bucket/key size sha` bucket lines, and nothing gates on `unaccounted N`. An orphan object (failed purge, crashed range) leaves SELF-CONSISTENT at exit 0. The record's "compared ... MinIO objects in both directions" therefore depends on a person reading d6_audit.sh's `unaccounted` line. Codex reproduced this in memory (exit 0). Fix: fail the self-check on `unaccounted N>0`, or state the split between the two tools in the record. | VERIFIED |
| 8 | Low | docs/develop/audits/go_applier_20261003/d6_audit.sh:66-67 | The bucket audit marks any `*.pdf` key as SOURCE without checking it against `document.location`. A deleted document's leftover source PDF would be hidden. s6 happens to be consistent (3 remaining docs, 3 PDFs, `(2)` absent), but the tool does not check it. The bucket listing also covers only the prefix `ragflow-go/$KB/`, so inventory rows in another bucket are never cross-checked. | VERIFIED (SOURCE); SUSPECTED (other buckets) |
| 9 | Low | docs/develop/audits/go_applier_20261003/d6_selfcheck.py:40,58,89 | Python `==` treats `True == 1` and `1 == 1.0`, so a type change (int to bool) in a stored canonical field passes. The Go applier is unlikely to produce one. | VERIFIED (Codex in-memory repro) |
| 10 | Low | docs/develop/audits/go_applier_20261003/d6-real-server-evidence.md:67 | No archived tool output backs "every unmatched lab chunk differs from a recorded chunk by 1–5 inserted characters (content ratio 0.9988–0.9998)". The record points to `d6-tools-rerun.md`, but that file has only prod-vs-lab compare ratios, and none of these values. The counts in both DeepDOC rows (28/49, 28/28, 20 of 21, 31/49 objects; 37/39, 33/37, 3 missing, `5b84827b` source_blocks_json, 1 of 5, 34 of 37) do match `d6-tools-rerun.md` lines 114-126 and 224-236. | VERIFIED |
| 11 | Low | d6-real-server-evidence.md ("Fix in progress", Open item 1); docs/develop/go_migration_execution.md:84-87 | The record is stale at d1c9fd00f. The record and the ledger still say the fix "is in progress and blocking", but d1c9fd00f is the fix, and the re-ingest evidence (`d6_evidence/o1-docling-fixed*`) is untracked. The O1 Docling row still shows the pre-fix 6-chunk run. The ledger bullet "both Docling oracles are SELF-CONSISTENT" does not say that the runs it describes were PARTIAL_SUCCESS conversions (O1 lost 33 of 38 pages; the 12-page runs' first range was also partial, per the record). Self-consistency still holds for what was stored. The ledger also has a broken sentence: "blocking. the source of the DeepDOC variance". | VERIFIED |
| 12 | Low | vision_sidecar/test_canonical.py:546-582 | `DoclingBoundaryTests` exercises only PARTIAL_SUCCESS and SUCCESS. A mutation from `!= SUCCESS` to `== PARTIAL_SUCCESS` would pass. In practice Docling 2.107 already raises on FAILURE/SKIPPED (`document_converter.py:524-528`, `raises_on_error=True`), so the live exposure is nil, but the pin is narrower than L22's "status is not SUCCESS" wording. Add a FAILURE/SKIPPED stub case. | VERIFIED |

## Verified clean

- **Docling guard covers the runtime path.** Every local conversion in the vendored parser goes through
  `DocumentConverter.convert`: `docling_parser.py:130` (`docling_layout_flow`, which has no runtime
  caller; `enrichment_reconstruction.py` names it only in a docstring) and `:570` via
  `_convert_local_with_retries` (called at :1482). There is no `convert_all` caller. The rag/app
  and flow parsers reach Docling only through `DoclingParser`. `check_installation` (:632) only
  constructs. Wrapping the class attribute covers every instance, and the pin's
  `assert DocumentConverter.convert is not stub` catches a dropped wrap.
- **The guard fails closed.** `SideEffectDenied` is a `BaseException` (`canonical.py:35`), so it
  passes through the vendor's `except Exception` in `_convert_local_with_retries` (no retry),
  `by_docling` (no fallback) and `docling_layout_flow` (no silent `[]`). `failure_code` emits
  `docling_partial`, which matches Go's `boundaryCode` grammar (`caller.go:105`). In Docling
  2.107, FAILURE/SKIPPED raise `ConversionError` before the check, `_determine_status` folds
  PENDING/STARTED into SUCCESS, and a missing `status` raises AttributeError, which is also
  fail-closed (under a `runtime_failure:` code). The guard's live job is exactly
  PARTIAL_SUCCESS, the case that leaked.
- **A page_range end past the last page cannot trigger a false `docling_partial`.**
  `base_pipeline.py:256-259` creates `Page` objects only for existing pages.
- **Index and plan modes** (`load_index_modules`, `load_plan_modules`) do not run Docling.
- **The RLIMIT_AS removal is consistent with CANONICAL.md** (children bounded by the container) and
  with the README. RLIMIT_CPU, RLIMIT_FSIZE, RLIMIT_CORE and the wall-clock alarm are
  unchanged.
- **F-D6-1** in `fork_defects_for_production.md` matches L22's reference and the vendored line
  numbers (~1482/1489 convert, ~1499 `conv_res.document`).
- **Redaction applies at the only dump site:** `PrintAll` is the sole caller and runs at
  `cmd/ragflow_server.go:478`. It deep-copies and leaves the input unmutated (tested). All
  passwords in the lab tmpl (mysql, minio, kvrocks, clickhouse) are scalar `password` keys and
  are redacted.
- **d6_selfcheck field comparison:** it compares every recorded non-volatile field in both
  directions. A field absent from the lab counts as a difference, lab-only fields must be in
  ADDITIONS or match `q_\d+_vec`, and the verdict for differing recordings is UNRESOLVED rather
  than a pass. The bucket lines do not pollute the `stored` parse. The d6_compare `img_id`
  presence check is correct.
- **s6** was re-audited with the final script (`INVENTORIED-OTHER`, `unaccounted 0`). Note:
  `d6-tools-rerun.md` came from the earlier script version (3 UNACCOUNTED, plus a manual
  follow-up), so its s6 section and the committed `s6-audit.txt` differ by tool version, not by
  state.

## Outside scope (not findings against this range)

- `GetAllConfigs` returns `ExportConfigs` maps with raw `password`/`secret_key`/`access_key`
  (`internal/server/config/*_config.go`) through admin `ListConfigs` and system `GetConfigs`.
  This is the same class of secret on a different surface. It predates this range (upstream).
- Fail-closed `docling_partial` is a deliberate departure from fork behaviour (F-D6-1): a PDF with
  one unparseable page now fails its range permanently in the lab, where production would
  complete with that page missing.

## Tests touched

- `internal/server/config_redact_test.go` (new, unit tier, no tag; correct).
- `vision_sidecar/test_canonical.py::DoclingBoundaryTests`, `::ResourceLimitTests` (gated on
  LAB_RUNTIME). Not executed by this review; the invoker reports the live O1 rerun reached
  COMPLETED with 44 chunks over pages 1-38, and the self-check reported SELF-CONSISTENT.

Verdict: SHIP WITH FIXES. The Docling guard is sound, on the runtime path and pinned, and the lab's
real passwords are redacted. Before relying on the work: close the value-based and subtree
redaction gaps (#1-#3) and strengthen the test (#5); make the self-check gate on unaccounted
objects or narrow the record's claim (#7); update the record and ledger for the landed fix with the
O1 evidence (#11); and state the OOM consequence in L22 or set `oom_score_adj` (#6).

## Resolution (2026-10-06)

Every row was fixed; each new pin was mutation-checked (the mutation fails the test, the restored
code passes).

| # | Fix |
|---|---|
| 1 | `redactURL`: a URL's password and its `sig`/`signature`/secret-named query values become `<redacted>`; a URL that does not parse is redacted whole. |
| 2 | A secret key's whole subtree is redacted. |
| 3 | `NAME=VALUE` strings are classified by NAME. |
| 4 | Keys match by their last segment (`_`, `-`, `.`, camelCase): `token_url`, `authorization_url` and `disable_password_login` stay visible; `http_app_key` is redacted. Booleans and numbers are never redacted. |
| 5 | `TestRedactSettings` and `TestIsSecretKey` pin every rule above. |
| 6 | `isolate()` sets `oom_score_adj` to 1000; L22 states the shared cgroup and the pin. |
| 7 | `d6_selfcheck.py` fails unless the audit's bucket listing ends with `unaccounted 0`. |
| 8 | SOURCE means the key equals a document's stored location in that dataset; the audit's SQL reads utf8mb4, so non-ASCII names match. All 258 lab inventory rows use their dataset's bucket. |
| 9 | Values compare by JSON type as well as value (`same`). |
| 10 | `d6_variance.py` and `d6_evidence/deepdoc-variance.md` back the edit-count claim. |
| 11 | Record and ledger updated with the full-coverage O1/O2 Docling runs and the scenario 1 re-run. |
| 12 | The boundary test runs every non-SUCCESS `ConversionStatus`. |

Outside scope, not fixed: admin `ListConfigs` and system `GetConfigs` return raw secrets through
`ExportConfigs` (upstream). Left for an operator decision.
