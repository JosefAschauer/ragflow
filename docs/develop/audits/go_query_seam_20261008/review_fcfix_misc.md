# Review — F-c fix round (6899f8aa1) and small open defects (34d8d0158)

Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified by the reviewer agent against the code; the
reviewer agent's own pass added the findings marked "reviewer".
Codex raw output: /tmp/ragflow-go-codex-review-fcmisc-7640e619.out (exit 0; Codex verdicts A: SHIP WITH FIXES,
B: SHIP). `git status --short` after the Codex run equals the pre-run status (only `.codegraph/`, `.serena/`); no
`graphify-out/` exists (the graphify text in the log is a file Codex read).

## A. 6899f8aa1 — forksettings F-c fix round

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| A1 | Low | internal/forksettings/pyvalue.go:368, :394, :405, :300-309 (consumer document.go:97) | The recorded Unicode gap (Go 17.0 tables vs CPython 3.13's 15.1) is reachable through the free-string rename name, not only through the two recategorised code points the commit message names. Codex: U+0295 is Ll (cased) in 15.1, Lo in Go, so `old.ʕς` -> `new.ʕΣ` is admitted by the fork (both suffixes `.ʕς`) and refused by Go (`.ʕσ`). Reviewer: the 284 code points unassigned in 15.1 are just as reachable, because a Python str may hold unassigned code points: U+1C89 (Cn in 15.1, Python `'\u1c89'.lower()` unchanged; Go `unicode.ToLower` -> U+1C8A, probed on go1.27.1, `unicode.Version` 17.0.0), so `old.\u1c8a` -> `new.\u1c89` is refused by the fork (suffixes differ) and admitted by Go. `vision_quantization` and `ocrWord` compare with ASCII words, so only the rename check can flip | Either generate a 15.1 table (assigned code points, Nd, Cased/Case_Ignorable deltas) from production's `unicodedata` and mask Go's tables with it, or keep the limit and state in f_c_report/commit records that every Unicode 16/17 code point in a document name is affected (rename extension check), not only U+0295/U+1171E | Codex (U+0295), widened by reviewer (U+1C89); VERIFIED (Python 3.13.11/15.1.0 and go1.27.1 probes, read-only); recorded limit in f_c_report "Unicode version gap", so not blocking. FIXED (uncommitted, 2026-10-10): `internal/pyvalue` uses tables generated from production's CPython 3.13.11 / Unicode 15.1.0 (str.lower, Final_Sigma context, isspace, int() digits and whitespace), not Go's `unicode`; `TestEveryCodePointIsProductionPython` checks every non-surrogate code point, `TestUnicodeVersionGapProbes` pins U+0295, U+1C89, U+11BF1 |
| A2 | Low | internal/forksettings/pyvalue.go:221-406 vs internal/forkquery/route/pyvalue.go:519-600 | A deepens an existing split: `forksettings` already had its own `pyInt`/`parsePyIntLiteral` beside `forkquery/route`'s port (since 3a8b7d361), and A adds a second `pyLower` (the route's has U+0130 but no Final_Sigma) plus a second Nd-digit/4300-digit `int()` (the route refuses non-ASCII digits by name, `convRefused`, a deliberate lab policy, not a drift bug). Two implementations of one str/int contract, against AGENTS.md "Collapse duplicate implementations to one path"; the next semantic fix lands in one copy only | Move the shared str.lower/int() semantics into one internal package used by both (the route keeps its named refusals as a policy on top), or record why the two copies stay | reviewer; VERIFIED (both files read; `git log -S"func pyLower"`; codegraph callers). FIXED (uncommitted, 2026-10-10): one package `internal/pyvalue` (`Lower`, `IsSpace`, `Strip`, `IsNumberSpace`, `Decimal`, `ParseInt`, `IntMaxStrDigits`) used by both; each caller keeps its own `pyInt(any)` for its value model, and the route keeps `convRefused`/RefuseDigits on top (`nonASCIIDigit` over `pyvalue.Decimal`). Route behaviour changes: `pyLower` gains Final_Sigma; a digit added after Unicode 15.1 is ValueError instead of a refusal |

## B. 34d8d0158 — small open defects

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| — | — | — | No defect found (Codex and reviewer agree) | — | — |

Codex claims checked: A1 VERIFIED (and widened by the reviewer). Codex's clean statements for A (callbacks, Precheck,
remap, arithmetic, golden append-only) and B (hook, lock, bound, provenance, env isolation, README) were each
re-checked below; none REJECTED.

## Verified clean

A (6899f8aa1):
- `pyLower`: U+0130 -> `i` + U+0307 is SpecialCasing's only unconditional lowercase entry; `finalSigma` equals
  CPython's `handle_capital_sigma` (skip Case_Ignorable before testing Cased on both sides, so a character that is
  both, U+0345 or U+02B0, is skipped). Probed on production's Python: `'A\u0345\u03a3'.lower()` -> final sigma,
  `'\u02b0\u03a3'` -> non-final, `'A\u03a3\u02b0'` -> final, as the Go loop gives. The Case_Ignorable list is the
  Word_Break MidLetter/MidNumLet/Single_Quote set plus Mn/Me/Cf/Lm/Sk. Go's `unicode.Nd` has stride 1 in every range
  (probed), so `pyDecimal`'s `(r-lo)%10` is sound.
- `pyIntLiteral`/`pyInt`: probed on CPython 3.13.11: `int('\x1c5')` ValueError (ASCII 0x1C-0x1F not stripped),
  `'\u0665\u00a0'` 5, `'1_\u0662'` 12, `'\u0661_\u0662'` 12, `'\x851\x85'` 1, `'1\u00a02'` ValueError,
  `'\u00b2'` ValueError, `'0'*4300+'1'` ValueError, `'0'*4300` 0 — each equals the Go rule. Float tokens: overflow ->
  ErrOverflow (Python's json reads inf, `int(inf)` OverflowError), underflow -> 0, NaN -> ValueError.
- GraphRAG diagnostics: `GraphragEffectiveLimits`/`resolveGraphragLimits` read line by line against
  `rag/graphrag/config.py` and `dataset_api_service.py` `_graphrag_effective_limits`/`_deployment_limit`: try-branch
  resolver error falls back (the fork's `except Exception` covers the resolver call), fallback error propagates,
  `_nonnegative_int` catches only TypeError/ValueError (OverflowError surfaces), `math.floor(int * 0.92)` through a
  correctly rounded double with OverflowError beyond range, `//` on positive ints, `_deployment_limit` returns the
  default (not `max(1, default)`) on a bad value. Big-int answers as json.Number tokens.
- R1/R2: `DocsNamed` error returns no plan; `ApplyKB` read error wrapped, not ErrDatasetNotFound. Callers: only the
  package's tests (no route wires them yet; F-e contract).
- `Precheck`: validation refusal first, else the first reset's `CheckReset` (same semantics as the old in-Execute
  loop); `Execute` re-runs it (CheckReset is documented side-effect free).
- R3 `ApplyConfigWrite` DefaultsFor non-object -> ErrType: the fork's `dfs_update` raises TypeError for None, list and
  str stored values; an empty defaults config (where the fork returns early) cannot occur (base defaults are never
  empty).
- `RemapDictionaryKeys`: deterministic as documented; empty alias map -> default map like Python's `or`.
- Exported surface: remaining exports are the F-e/F-f entry points and their types; no package outside
  `forksettings` imported the removed/unexported names (grep).
- Golden: scripted compare of `6899f8aa1^` vs `6899f8aa1` (`json.dumps(sort_keys=True)` per case): header equal, the
  27 helpers equal in order with equal metadata, each helper's 674 earlier cases an in-order unchanged subsequence of
  the new list, exactly 10 cases added: `graphrag_effective_limits` 6, `validate_document_update_fields` 2,
  `update_dataset vision guard block` 1, `normalize_ocr_config` 1 (as f_c_report lists); `git show --numstat` 584/0.

B (34d8d0158):
- `StartParseOptions.AfterEnqueue` runs only after a successful enqueue, under the parse lock, after the fork guard
  was released (deferred in `clearParseResults`), so the lock order stays parse lock -> fork lease and the hook takes
  no lock. Only four `lockDocumentParse` call sites exist (none in `IngestDocuments` or the commit), so no
  re-entrancy deadlock.
- Paths: update+auto_parse (clear, publish, enqueue, commit under one hold); update without auto_parse (publish +
  commit under one hold); insert+auto_parse (publish hold, then enqueue + commit hold; the publish-enqueue window is
  the documented fence case); insert without auto_parse (commit inside the publish hold). Enqueue failure: no commit,
  hash NULL, next sync retries. Commit failure: task enqueued, hash NULL, error returned; update path still retires
  (published), next sync supersedes the queued task and re-parses. `result` is set on every nil-error return.
- L32 text matches the code; the removed open bullet is closed for one syncer process, which L32 already assumes
  (go_lab_rebase_prompt.md:1334).
- `TestSyncUpsertSupersedingClearFollowsTheCommit` would fail with the commit outside the lock (B would finish its
  clear inside the 1 s window before A's commit, leaving H_A over a superseded task).
- 584 bytes = `parser:` (7) + 64-byte parser id (`check_doc` regex) + `/` + 128 chars x 4 bytes (`_LABEL`); every
  other label `admission()` emits is a fixed short string. `progress_msg` is longtext, so the longer plan label has
  no storage bound.
- Provenance: `testRunner`/redelivery fake runner carry `manifest.json` `source_head` d0cfeec38 and
  `sha256sum manifest.json` 2b505a54 (both re-computed); the `ValidateResult` expectations keep the recording's
  provenance, which the recorded fixture carries.
- Env isolation: `patch.dict(os.environ)` + `addClassCleanup` registered right after `start()` (cleanup also runs on a
  failed setUpClass). `activate()` sets only `RAG_PROJECT_BASE`, `write_inert_config` only `RAGFLOW_CONFIG`; the
  cached second load re-gets a fresh inert config and the manual `/lab-assets` base. No other in-process activation in
  the 16 modules (the toc/index/query/admit worker scripts run in subprocesses). Remaining module-level env writes:
  `test_chat_stub.py:14-15` (`CHAT_STUB_*`, read only by the stub; not a project base), harmless.
- README suite command lists all 16 `test_*.py` modules, plan/admit before `test_fork_settings_golden`.

Observation (not a finding): `pyInt` accepts a json.Number integer token of more than 4300 digits, which Python's
json module cannot load (`int()` limit applies to json integers). No fork-readable row can carry one; it matters only
if a later Go route stores such a token.

## Tests touched

- `bash …/scratchpad/builder-test.sh ./internal/forksettings/... ./internal/service/document/ ./internal/visioncanonical/ -count=1`
  -> exit 0: `ok ragflow/internal/forksettings 0.191s`, `ok …/forksettings/validate 0.233s`,
  `ok ragflow/internal/service/document 13.851s`, `ok ragflow/internal/visioncanonical 0.333s`
  (log `scratchpad/fcmisc-builder.log`).
- Sidecar (lab runtime, `--network none`): `-m unittest test_canonical_plan test_canonical_admit test_fork_settings_golden`
  -> `Ran 72 tests in 168.209s` `OK` (log `scratchpad/fcmisc-sidecar.log`).
- Probes: production Python read-only (`docker exec ragflow_test /ragflow-src/.venv/bin/python -c …`, no writes, no
  network); host go1.27.1 scratch program for `unicode.Version` and the U+0295/U+1171E/U+1C89 tables.
- Not run: the full 16-module sidecar suite, labdata tests (export running), mutation re-runs.

## Verdict

- A (6899f8aa1): SHIP — two Low findings: A1 is the recorded Unicode limit, wider than its commit-message wording;
  A2 is a duplicate Python-value port (AGENTS.md one-path rule). Neither blocks F-e/F-f, so the reviewer
  diverges from Codex's "SHIP WITH FIXES" on purpose: A1 is already a recorded limit and A2 a convergence note.
- B (34d8d0158): SHIP.
