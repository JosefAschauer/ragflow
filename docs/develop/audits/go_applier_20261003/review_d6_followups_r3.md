# Review round 3 — D6 follow-ups (bfd7d5d0e..62ebc1265: 05e6f6022, 62ebc1265)

Reviewer: codex gpt-6.1-sol (profile: default), `codex exec -s read-only`; every finding re-checked
against the code by the in-model reviewer. Redaction cases were run through a scratch harness
holding a verbatim copy of `config.go:282-413` (no secret values from any real config were read
or printed; only key names). Tree unchanged after Codex (`git status`: only `.codegraph/`, `.serena/`).

| # | Sev | File:Line | Finding | Verified? |
|---|---|---|---|---|
| 1 | Medium | internal/server/config.go:294 | `schemeUserinfo` stops at the first `@`, so a password containing an unescaped `@` leaks its suffix: `https://u:p@ss@host` -> `https://u:<redacted>@ss@host`; same for bare DSNs (`u:p@ss@tcp(h)/db` -> `u:<redacted>@ss@tcp...`). Go's `url.Parse` (the pre-r2 implementation) accepts this input and returns password `p@ss` (checked), so the old code redacted it whole: a regression for that shape. Fix: match userinfo up to the last `@` before whitespace (not bounded at `/`, which would break the pinned `https://u:/p9@a/x` case). | VERIFIED (harness) |
| 2 | Low | internal/server/config.go:394-404 | Any `://` in a string disables `bareUserinfo` for the whole string: `u:pw@tcp(db)/x?cb=https://h` and `https://plain:9200 u:pw@tcp(db:3306)/x` keep the DSN password. Run both passes. | VERIFIED (harness) |
| 3 | Low | internal/server/config.go:405-411 | Query names are classified raw: percent-encoded names (`api%5Fkey`, `%73ig`), `X-Amz-Signature` / `X-Goog-Signature` (only exact `sig`/`signature` are special), `?key=` (Google API keys) and `;AccountKey=` in an Azure connection string (`account_key` is not a qualifier) stay visible. None of these shapes is in conf/service_conf.yaml, the docker template or the go-lab config; exposure depends on deployment. | VERIFIED (harness) |
| 4 | Low | internal/server/config.go:360 | Booleans stay visible under a secret key (deliberate per r2 Resolution #2), so `password: true` prints the effective password `"true"` (viper `GetString` converts it). Trivial exposure; redact non-nil scalars under a secret key or drop the claim that only "numbers and strings" can be secrets. | VERIFIED |
| 5 | Low | internal/server/config.go:294 | Over-redaction: `[^@\s]*` runs past the authority, so an `@` in a path, or a comma-joined host list where a later URL has credentials, swallows host/port/path: `https://host/path@foo` -> `https://<redacted>@foo`; `http://a:9200,http://u:p@b:9200` -> `http://a:<redacted>@b:9200` (host `a`'s port and the second scheme lost; no secret leaks). Trade-off: bounding the authority at `/`, `?`, `#` fixes this but breaks the pinned unescaped-`/` password case (`https://u:/p9@a/x`, test lines 52/87); the invoker decides which shape is in scope. | VERIFIED (harness) |
| 6 | Medium | docs/develop/audits/fork_defects_for_production.md:47 (F-D6-2); vision_sidecar/canonical_bootstrap.py:158-162 | F-D6-2 is incomplete: "no other unseeded `random` call" is literally true for Python's `random` module, but NumPy's global RNG is also unseeded on the path. `_assign_column` (reached via `rag/app/naive.py:910` `Pdf.__call__` -> `_text_merge`; also `_final_reading_order_merge` :1096) builds `KMeans(n_clusters=k, n_init="auto")` without `random_state` (vendor/deepdoc/parser/pdf_parser.py:928, :956); sklearn then draws from NumPy's global RNG, which `random.seed(0)` does not touch. The column labels choose the per-page column count (silhouette over k=1..4) and gate horizontal merging (`col_id` check, :992). F-D6-2's production fix ("deterministic language sample") is therefore incomplete. | VERIFIED (code); causal role SUSPECTED |
| 7 | Medium | docs/develop/go_lab_rebase_prompt.md:532-533; go_migration_execution.md:93-94; d6-real-server-evidence.md:82-89,158; fork_defects_for_production.md:44-48 | "Seed removes the dominant variance; a rarer source remains" and "Found: is_english" are not established by the archived experiments. Seeded pairs differed in 4 of 5 (exp 2 identical; exp 3 O1, O2; exp 4 a, b). In exp 4, seeded recording 1 shares only 31 of 49 ids with recordings 0, 2 and 3 - the same magnitude as the pre-seed record-vs-lab divergence (exp 2: 31 common chunks). No run captured the `is_english` value, so the sampling is a plausible cause, not a found one. Reword to: "one source seeded; variance persists at comparable magnitude; second candidate KMeans (#6)". | VERIFIED |
| 8 | Low | d6-real-server-evidence.md:92-94; go_migration_execution.md:82-83 | "In every DeepDOC run, every lab chunk equals one of the sidecar's outputs exactly" contradicts the pre-seed rows kept in the same record: O2 (pre-seed) "Of the lab's 5 chunks outside the stable set, 1 equals a recorded variant", and deepdoc-variance.md has 3fff9927 (O1) and 4 O2 chunks with `exact False`. It holds for the two seeded re-ingests only. | VERIFIED |
| 9 | Low | d6-real-server-evidence.md:70 | "one extra source block near pages 22-24, then shifted block ids" has no archived tool output under d6_evidence/ (experiments file shows only `stable 38 of 49` and `['source_blocks_json']`). Same class as r1 #10 / r2 #5. | VERIFIED (absence) |
| 10 | Low | d6-real-server-evidence.md:85-88; deepdoc-variance-experiments.md section 4 | The single-threaded experiment ("temporary edit") is not archived. If the thread settings were passed through `FORKRUN_SIDECAR_ENV`, they had no effect: `isolate()` clears `os.environ` and re-sets `OMP/OPENBLAS/MKL_NUM_THREADS=2` before the fork is imported, and `ocr.py:99-100` reads `OCR_INTRA/INTER_OP_NUM_THREADS` (default 2) after that. "Threading alone is therefore not the cause" then rests on an unverified setup. Archive the edit (diff) or the observed thread counts. | SUSPECTED |

## Verified clean

- Key classification over every key name in conf/service_conf.yaml, docker/service_conf.yaml.template,
  /home/jo/rf/config_go/service_conf.go-lab.yaml and every Go `mapstructure` tag containing
  token/key/secret/auth: all secret keys redact (`secret_id`, `sas_token`, `mail_password`,
  `http_secret_key`, `session_token`, `paddle_ocr_access_token`, ...); visible: `max_tokens`,
  `token_limit`, `keyword`, `primary_key`, `client_id`, `tokenizer`, `monkey`, `hotkey`,
  `prompt_tokens`, `total_tokens`, `chunk_token_num`, `token_url`, `authorization_url`.
  Singular `max_token`/`context_token` would be redacted (numbers included); no such key exists in
  the configs or Go structs, so no diagnostic is lost today.
- IPv6 hosts (`http://u:p@[::1]:9200`, `u:p@[::1]:6379`), multiple space-separated URLs, uppercase
  schemes and `%40` in usernames redact correctly; plain emails (`foo@bar.com`, `git@github.com:o/r`)
  stay visible.
- `random.seed(0)` in `isolate()` does not conflict with CANONICAL.md (fork-produced output,
  byte-identical vendor) or L1-L24: it picks one outcome the fork can produce. The pin
  (`first == random.random()` after reseeding) fails if the seed is removed or changed.
  Sufficiency is SUSPECTED, not verified: in the vendored tree pdf_parser.py:1692/1762 are the only
  global-`random` uses on the canonical DeepDOC path (`tempfile` uses its own `Random`; flow-parser
  `randint` callbacks are not on `build_chunks`), but third-party imports between `isolate()` and the
  parse were not instrumented, and exp 4's 31-of-49 seeded divergence argues the seed may not pin
  `is_english` (see hypothesis B).
- `FORKRUN_SIDECAR_ENV` (manual tag): `strings.Fields("")` yields an empty slice; `caller.go:68`
  copies it, so the child env is empty exactly as before; no shell evaluation, no parent inheritance.
  Values with spaces are unsupported (documented as space-separated). Not reachable from production.
  Note: `isolate()` clears and resets `os.environ` before the fork is imported, so only
  interpreter-startup variables (e.g. `PYTHONHASHSEED`, exp 1) take effect through it.
- Record O1/O2 seeded rows match the experiments file (49/49 equal; 35 of 39 stable, 35 equal, 4
  matching a variant). F-D6-2 locations (pdf_parser.py:1692, :1762; rag/nlp/__init__.py:364) are exact.

## Residual variance hypothesis

Two competing hypotheses, both SUSPECTED (code verified, causal role not):

**A. Unseeded NumPy RNG in `_assign_column`** (vendor/deepdoc/parser/pdf_parser.py:889-967, reached
from naive `Pdf.__call__` -> `_text_merge` at rag/app/naive.py:910). `KMeans(n_init="auto")` without
`random_state` uses k-means++ seeding from NumPy's global RNG (entropy-seeded per process, untouched
by `random.seed(0)`). Per page it picks k in 1..4 by silhouette score and assigns `col_id`;
`_text_merge` merges horizontally adjacent boxes only when `col_id` is equal (:992). A different k
or label on one page changes which boxes merge: one extra or missing source block there, every later
block id shifted, whitespace changes where joined text differs. This fits the localized exp-3 shape
(O1: 11 chunks, "one extra source block near pages 22-24, then shifted block ids"). Codex ran the
unchanged `_assign_column` (AST-extracted) on identical synthetic boxes with a fixed Python seed and
got 3 vs 4 columns when only the NumPy seed changed: an uncontrolled source exists; its role on the
recorded PDFs is unproven.

**B. `random.seed(0)` does not pin `is_english`.** Exp 4 recordings 0 and 1 (seeded,
single-threaded) share only 31 of 49 ids - the magnitude of the pre-seed divergence (exp 2: 31
common). A document-wide flip of `is_english` (pdfplumber chars vs OCR text, pdf_parser.py:1714,
plus sentence-end merging at :1063) produces whitespace edits across many chunks, which fits that
event better than a one-page KMeans flip. That would mean something between `isolate()` and the
parse consumes global `random` a variable number of times (third-party import or background-thread
side effects; none found in the vendored tree).

Discriminators: (1) run `d6_variance.py` on exp-4 recordings 0 and 1 - whitespace edits spread over
~18 chunks points to B, one block plus shifted ids points to A; (2) in paired recordings log
`self.is_english` and a hash of `random.getstate()` at `__images__` entry, and `page_cols`/labels in
`_assign_column`; (3) temporarily add `numpy.random.seed(0)` next to `random.seed(0)` and record at
least three pairs. If A is confirmed, F-D6-2 needs a second item (KMeans `random_state`).
ONNX threading is unlikely to be the residual source if exp 4's single-threading took effect (#10).

## Tests touched

- Not run here: `bash build.sh --test ./internal/server/...` stops at "office_oxide native library
  not found" on this host (Codex hit the same). The 13-mutation result is the invoker's and was not
  reproduced. `test_canonical.py::ResourceLimitTests` is `LAB_RUNTIME`-gated and was not run.
- Scratch harnesses only (verbatim copy of the redaction functions; `url.Parse` check).

Verdict: SHIP WITH FIXES. Fix #1 (partial password leak on `@`) and correct the variance
documentation (#6, #7, #8) before relying on it; the remaining rows are Low.

## Resolution (2026-10-06)

| # | Fix |
|---|---|
| 1 | Userinfo runs to the last '@' of the URL's whitespace-delimited token, and a bare `user:pw@` password to the token's last '@'. |
| 2 | The string is split before every scheme: each URL is redacted on its own, and the bare rule runs on the text before and after each URL. |
| 3 | Query names are percent-decoded; `key`, `sig` and names ending in `signature` are secret; `account` qualifies a trailing `key` (`AccountKey`). |
| 4 | Every scalar except `""` under a secret key is redacted, booleans included. |
| 5 | Comma-joined host lists keep each host (split per URL). An '@' inside a URL's path still widens its userinfo: over-redaction, chosen so a password with an unescaped '/' never leaks. |
| 6–8 | F-D6-2 names both unseeded sources; the record, L22, the ledger and the sidecar comment no longer claim a found cause, and the "every lab chunk" claim is limited to the seeded re-ingests. |
| 9 | `deepdoc-variance-experiments.md` §5 archives the seeded O1 pair's differences. |
| 10 | §4 archives the exact edit: the thread settings were set inside `isolate()`'s environment, which `ocr.py` reads afterwards, so they took effect. §6 adds the analysis of the 31-of-49 pair, which fits the KMeans candidate better than a spacing switch (SUSPECTED). |

Each redaction rule is pinned: 20 mutations, each fails `TestRedactSettings`; the restored code
passes `build.sh --test ./internal/server/...` in the pinned offline builder.
