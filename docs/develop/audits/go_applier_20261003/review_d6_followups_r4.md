# Review round 4 — startup-config redaction (62ebc1265..27fff4d91, config.go + config_redact_test.go only)

Reviewer: codex gpt-6.1-sol (profile: default), `codex exec -s read-only`; every finding re-checked
by the in-model reviewer in a scratch harness holding a verbatim copy of `config.go:284-455`
(no secret values from any real config were read or printed; values were reduced to shapes).
Tree unchanged after Codex (`git status`: only `.codegraph/`, `.serena/`).

| # | Sev | File:Line | Finding | Fix | Verified? |
|---|---|---|---|---|---|
| 1 | Medium | internal/server/config.go:427-438 (with :396-411) | `redactURLUserinfo` takes the last '@' of the whole token, so an '@' inside a query value is treated as the end of userinfo. The span from the scheme to that '@' is replaced, which removes the parameter name, and the query pass can no longer recognise the value's suffix. `https://h/path?api_key=abc@tail` -> `https://<redacted>@tail`; `https://h/c?sig=a@b&x=1` -> `https://<redacted>@b&x=1`; bare DSN `u:pw@tcp(h)/x?password=a@b` -> `u:<redacted>@b` (the bare rule is also greedy to the last '@'). The suffix of a secret query value leaks. | Run the query pass before the userinfo passes: the secret value is replaced while its name is still present, and the remaining '@' is genuine userinfo. Pin all three inputs. | VERIFIED (harness) |
| 2 | Low | internal/server/config.go:296 (`schemeStart`), :398-405 | `schemeStart` matches anywhere, including inside a password. The string is split there, and the userinfo before the split has no '@', so it stays visible. `https://u:pre/x://tail:more@host` -> `https://u:pre/x://tail:<redacted>@host` (`pre/x://tail` leaks). | Anchor the scheme on a boundary (start, whitespace, `,`, `=`, `;`, `(`), as `bareUserinfo` already does. Pin the input. | VERIFIED (harness) |
| 3 | Low | internal/server/config.go:299, :428 | Passwords with whitespace are not redacted. `bareUserinfo` excludes ASCII `\s`, and `redactURLUserinfo` cuts at `unicode.IsSpace`, so the two rules split differently on non-ASCII spaces. `u:p ss@tcp(h)/db` and `https://u:p ss@host` stay unchanged. `https://u:p\u00a0ss@host` also stays unchanged: the token ends at the NBSP, and the rest has no ':' the bare rule can match. Codex reports that the pinned go-sql-driver/mysql DSN parser accepts a space in the password (not checked by the in-model reviewer). This is a residual defect, not a new regression. | Use one whitespace definition for both rules, or document unencoded whitespace as unsupported. | VERIFIED (harness); driver acceptance SUSPECTED |

## r3 closure

- #1 ('@' in password): closed — `https://u:p@ss@host` -> `https://u:<redacted>@host`; `u:p@ss@tcp(h)/db` -> `u:<redacted>@tcp(h)/db` (pinned).
- #2 (any `://` disabled the bare rule): closed — `nested` and `mixed` cases pinned; `https://u:pw@h1, u2:pw2@h2` redacts both.
- #3 (query names): closed — percent-decoded names, `key`, `*signature`, `AccountKey` pinned.
- #4 (booleans under secret keys): closed — every non-nil scalar except `""` is redacted (harness: `[true 1 nil "" 2.5]` -> `[<redacted> <redacted> <nil>  <redacted>]`).
- #5 (host lists): closed for comma-joined URLs with schemes. As intended, an '@' in the path still widens the userinfo. Over-redaction remains for a scheme-less host list: `amqp://u:pw@h,u2:pw2@h2` -> `amqp://u:<redacted>@h2`. It drops host `h`, leaks nothing, and does not appear in the three configs.

## Verified clean

- No panic: a scheme match contains no whitespace, so `token` is always at least `schemeLen` long. `at > schemeLen` keeps `token[schemeLen:at]` in bounds. Harness: `""`, `https://`, `x://@`, `a://b c://@`, `https://u:p@`, `ü://u:p@h`, `\xff://u:p@h` and `https://u:p\xff@h` all return without a panic and without a leak.
- `redis://:pw@h:6379/0?password=x`, `mongodb://u:pw@h1:1,h2:2/db?...&password=x`, `user:p:w@tcp(h)/db` and `//u:p@h x://a` redact correctly.
- No diagnostic loss on keys present in conf/service_conf.yaml, docker/service_conf.yaml.template or
  /home/jo/rf/config_go/service_conf.go-lab.yaml. URL-like values there have the shapes `w://w:w` and
  `w://${w:w}:w` (`es.hosts`, `os.hosts`, `base_url`), with no '@' and no query string. The user email `w@w`
  has no ':' and stays visible. The rest are comments. The go-lab file has no URL, '@' or '?' values.
  None of findings 1-3 is reachable with the values checked in today. They need operator-supplied shapes.

## Tests touched

- Not run here: no native libraries on this host. The invoker reports `build.sh --test ./internal/server/...`
  passing in the pinned offline builder, with 20 mutations each failing `TestRedactSettings`; this review did not reproduce that.
- Scratch harness only (verbatim copy of the redaction code).
- Proposed fix for #1 checked in the harness: with the query pass moved first in `redactCredentials`, all
  three #1 inputs redact fully, and every `es.hosts`, `dsn` and `blob` input pinned in config_redact_test.go
  still gives its expected output.

Verdict: SHIP WITH FIXES. Fix #1, which leaks a credential suffix and needs only a reordering, and pin it. #2 and #3 are Low.

## Resolution (2026-10-06)

| # | Fix |
|---|---|
| 1 | The query pass runs before the userinfo passes (the fix this review checked in its harness). The three inputs are pinned. |
| 2 | `schemeStart` matches only at the start or after whitespace, ',', '=', ';' or '('. The input is pinned. Not re-reviewed; this review's clean inputs were re-run on the anchored code without a panic or a leak: `//u:p@h x://a`, `a://b c://@`, `https://u:pw@h1, u2:pw2@h2`, `""`, `https://`, `x://@`, `https://u:p@`, `ü://u:p@h` (handled by the bare rule) and `redis://:pw@h:6379/0?password=x`. |
| 3 | Documented in `redactCredentials`: a password with unencoded whitespace is not recognised, because it cannot be told apart from separate words. Not fixed. |

22 mutations, each fails `TestRedactSettings`; the restored code passes
`build.sh --test ./internal/server/...` in the pinned offline builder.
