# Review r2: D6 follow-up fixes (d1c9fd00f..bfd7d5d0e)

Scope: `git diff d1c9fd00f..bfd7d5d0e` (fixes for `review_d6_followups.md` #1-#12).
Reviewer: codex gpt-6.1-sol (profile: default, `-s read-only`, exit 0), merged with an in-model pass.
Every row was re-checked against the code at bfd7d5d0e; redaction rows were reproduced by running
the copied `redactString`/`redactValue`/`isSecretKey` in a scratch harness.

| # | Sev | File:Line | Finding | Verified? |
|---|---|---|---|---|
| 1 | Medium | internal/server/config.go:290,326-337; config_redact_test.go:97 | Regression from segment matching (Codex + in-model): viper's `AllSettings` lowercases every key (viper v1.18.2 `getSettings`, `strings.ToLower`), so camelCase never reaches `isSecretKey` in `PrintAll`. Concatenated keys are a single segment: `secretkey`, `clientsecret`, `accesskey`, `privatekey`, `authtoken`, `dbpassword` all return false (scratch harness on the copied functions). The old substring rule redacted `secretkey`, `clientsecret`, `authtoken`, `dbpassword`, and `secret_id`; the shipped template documents `secret_id` (conf/service_conf.yaml:216, Tencent COS), which is now printed. A YAML `clientSecret:`/`secretKey:` is now printed. `TestIsSecretKey`'s `apiKey`/`clientSecret`/`AccessKey` fixtures pin an input shape PrintAll never sees. | VERIFIED |
| 2 | Medium | internal/server/config.go:350-373; config_redact_test.go:35,71 | Regression: only strings are redacted, even under a secret key. The old code redacted any non-nil value of a secret key. YAML `password: 123456` (unquoted) decodes to int and is now printed. The test pins the leak (`api_key: {n: 7}` expected visible). Segment matching already fixes `disable_password_login`; the "never redact non-strings" rule is not needed for #4. | VERIFIED |
| 3 | Medium | internal/server/config.go:290,401,410,417 | (Codex + in-model) Value redaction still misses common credential forms (fix #1 claims "a URL's password"): scheme-less `user:pw@host:9200` and Go MySQL DSN `golab:pw@tcp(mysql:3306)/db` are returned unchanged (no `://`); a token in the username (`https://ghp_tok@github.com/x`) is kept because only `Password()` is redacted; an unescaped `#`/`/` in a password that still parses (`https://u:12#34@h`, `https://u:1234/x@h/`) is printed; a malformed query pair (`?sig=private%ZZ`, `?sig=abc;x`) is silently dropped by `u.Query()`, nothing changes, so the original string with the signature returns; scheme-relative `//user:pw@host` leaks. Key/NAME classification misses `pwd`, `auth` and single-segment names: `PGPASSWORD=`, `MYSQL_PWD=`, `DB_PWD=`, `AUTH=Bearer ...` print verbatim. All reproduced in the scratch harness. No checked-in config has these shapes, so exposure depends on deployment. | VERIFIED |
| 4 | Low | docs/develop/audits/go_applier_20261003/d6_variance.py:19-25 | `best` is chosen by content ratio alone (`max`, first wins), so when several recorded variants share the content (ties), `max` returns the first and `exact`/`fields` describe that one, not the variant that matches. `deepdoc-variance.md` o1 shows 2a5553f6, 451a5e1f, aab0debb as `ratio 1.0000 ... exact False fields ['source_blocks_json']`, while the record says 20 of 21 equal a variant exactly. The record cites the file only for edit counts, so no claim is wrong, but the `exact` column misreads as a contradiction. | VERIFIED (code); SUSPECTED (tie as the cause of the 3 rows; recordings not re-run) |
| 5 | Low | docs/develop/audits/go_applier_20261003/d6-real-server-evidence.md:60 | "Every inventory row in the lab (258) uses its dataset's bucket" has no archived query output under d6_evidence/ (only the Resolution table repeats it). Same class as r1 #10. The tool cannot see the case structurally: the bucket listing covers only `ragflow-go/$KB/`, so an orphan object in another bucket used by an inventory row is never listed and the gate passes; one SQL check in d6_audit.sh (`bucket<>kb_id` count) would turn the sentence into a gate and close r1 #8's SUSPECTED half. | VERIFIED (absence) |
| 6 | Low | docs/develop/go_lab_rebase_prompt.md:523; d6-real-server-evidence.md:130 | (Codex) "a runaway conversion is killed first" overstates `oom_score_adj` 1000: both concurrent sidecars get 1000 and the kernel then picks by memory, so a larger legitimate conversion can die when a smaller one exhausts the cgroup. What holds is "a sidecar, not the Go ingestor (adj 0), is the victim". | VERIFIED |
| 7 | Low | docs/develop/go_migration_execution.md (D6 bullet "12 findings, all fixed") | The ledger says all 12 r1 findings are fixed; rows 1-3 show r1 #1/#3/#4 only partly closed and two regressions (#1, #2 here). Update with the redaction re-fix. | VERIFIED |

## Verified clean

- **oom_score_adj write works in the real ingestor container.** `docker exec ragflow-go-app-ingestor-1`
  (`read_only`, `cap_drop: [ALL]`, CapEff 0, no userns): `echo 1000 > /proc/self/oom_score_adj` succeeds
  and reads back 1000. Raising needs no capability. A failure would raise in `isolate()` and surface as
  a `runtime_failure` code through `canonical.main`'s `except BaseException` (fail closed). Note: no
  archived sidecar run postdates bfd7d5d0e; the O1/O2/s1 "fixed" runs witness d1c9fd00f, not the oom write.
- **r1 #7** gate: the regex matches d6_audit.sh's literal `listed N object(s); unaccounted N`; an mc
  failure aborts the script under `set -e`, so the line is absent and the self-check fails.
- **r1 #8** SOURCE now needs `kb_id/location` from `document`; a deleted document's source is UNACCOUNTED;
  mysql `-N` escaping can only over-report (fail-safe). utf8mb4 is correct.
- **r1 #9** `same` distinguishes bool/int/float at every level and is used at all three comparison sites.
- **r1 #12** the boundary test loops every non-SUCCESS `ConversionStatus`.
- **r1 #2** subtree redaction works on the viper map/list path (viper rebuilds nested maps from dotted keys).
- `strings.ReplaceAll` on `url.QueryEscape("<redacted>")` matches the userinfo escaping (`%3C`/`%3E`);
  `q.Encode()` sorts keys, so output is deterministic. No defect.
- Record/ledger numbers match the evidence: O1 Docling 44 chunks/45 objects/listed 46 unaccounted 0,
  O2 58/58/59/0 (docling-fixed-final-check.md); compare 0.9584 and 23 matched with
  `content_with_weight` 6 (o1-docling-fixed.md) vs DeepDOC 0 (d6-tools-rerun.md:283); O2 0.8415 vs
  0.9632; O2 DeepDOC "1-5 inserted, 0.9988-0.9998" matches deepdoc-variance.md; s1 1 chunk/24 tokens,
  unaccounted 0 (s1-fixed-audit.txt).

## Tree note

`internal/ingestion/forkrun/record_manual_test.go` became modified (mtime 16:04, adds
`FORKRUN_SIDECAR_ENV`) during this review. Codex ran `-s read-only`; this is concurrent invoker work
outside the reviewed range and was not reviewed.

Verdict: SHIP WITH FIXES. The audit-tool, Docling-test and record fixes close r1 #7-#12. The redaction
fix regressed two classes the old code covered (#1 concatenated/lowercased keys incl. the template's
`secret_id`, #2 non-string secrets) and leaves value leaks (#3); fix and pin them through a
viper-loaded config before relying on PrintAll's redaction, then correct the OOM wording (#6) and the
ledger line (#7).

## Resolution (2026-10-06)

Every row was fixed. Each redaction rule is pinned and was mutation-checked: 13 mutations, each
fails `TestRedactSettings`, and the restored code passes.

| # | Fix |
|---|---|
| 1 | Keys match with separators removed, after viper's lowercasing: a key is secret when it ends in a secret noun (password, passwd, passphrase, pwd, secret, token, apikey, credential(s)), is `auth`, ends in `secretid`, or ends in `key`/`keyid` after api, access, private, app, secret or ssh. The test loads YAML through viper. |
| 2 | Under a secret key, numbers are redacted as well as strings; booleans and `""` stay visible. |
| 3 | Userinfo is found by pattern, not URL parsing: with a scheme, everything between `://` and `@` (a password, or a lone token); without one, `user:pw@` (`tcp(...)` DSNs, `//u:p@h`). Query values are matched as raw text, so malformed escapes and `;` separators are covered. `PGPASSWORD`, `MYSQL_PWD` and `auth` are secret. |
| 4 | `d6_variance.py` breaks content ties toward a variant equal in every field; its output now agrees with the record (O1: 20 of 21 exact). |
| 5 | `d6_audit.sh` counts the dataset's inventory rows outside its bucket, and the self-check requires 0. |
| 6 | L22 and the record say an OOM kill takes a sidecar, not the Go ingestor; between two sidecars, the larger. |
| 7 | Ledger corrected. |
