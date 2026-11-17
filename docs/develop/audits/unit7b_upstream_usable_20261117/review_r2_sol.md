# u7b design review r2 (sol) - working notes, appended as found

Scope: git diff d758eca2c 717620885 -- docs/develop/audits/unit7b_upstream_usable_20261117/design.md (worktree /home/jo/rf/ragflow_go-u7b). Codex gpt-6.1-sol run in progress; agent checks below.

## Agent findings (verified against code)

A1 UNIT: pins D1b/D1c (identity). VERDICT: RISK. REASON: `identify` is injected into retrievalByKind; if the dispatcher test stubs it, the named mutant ("identify with the fork's Authenticate") lives in server.go's construction and survives. The pin must build `identify` with the real server.go builder over UserService (SQLite + miniredis for GetSecretKey). EVIDENCE: design.md diff lines 255-257, 306-309; internal/service/user.go:514-543 (kvrocks secret), 758-769. SCOPE: §3.1 (make the builder a named function) + D1b/D1c.

A2 UNIT: pin T8 (default port). VERDICT: RISK. REASON: mutant "default port not applied" yields key `h:` -> step 3 AssertURLSafe. If `h` resolves public (or ALLOW_ANY_HOST set), the mutant also sends, and the pin cannot tell. The cell must fix `h` to a private address via LookupHost (ALLOW_ANY_HOST unset) and assert the error is not the guard's (no 443 listener is bindable in a unit test, so assert on error class or test the key func). EVIDENCE: http.go:493-530 (assertURLSafe); design §1.5 step 1. SCOPE: T8 row.

A3 UNIT: §1.5 parse. VERDICT: NIT. REASON: port "must be decimal in 1-65535" then JoinHostPort(host, port) keeps the original spelling; "018080" passes parse but never matches `req.URL.Port()` "18080". Fails closed, so not a bypass; canonicalise with strconv.Itoa or reject leading zeros. EVIDENCE: design §1.5 Parse bullets. SCOPE: §1.5 + C1.

A4 UNIT: §3.1 / pins, new boundary cell. VERDICT: RISK. REASON: the only changed boundary is "token upstream resolves, fork does not" (Go session token). No pin covers that token with fork-profiled ids (expected: fork unauthenticated envelope, as today). Mutant: pass the upstream userID into the fork request. Note that this caller's body is now pre-read before the fork answers unauthenticated (same answer, the connection is held up to 600 s instead of answered at once). EVIDENCE: design.md:349-357, 391-394; handler.go:39-46. SCOPE: add pin D15.

A5 UNIT: D13. VERDICT: NIT. REASON: "now + BodyTimeout" names no clock; ServeHTTP uses h.Shell.now()() (handler.go:33). Use the same clock so the pin asserts an exact deadline. gin v1.12.0 responseWriter has Unwrap (response_writer.go:57), so ResponseController reaches the conn: the fold works. SCOPE: §3.1 step 3.

## Codex findings (verified by agent)
C-1 IPv6 zone lowercased (design.md:196): VERIFIED, downgraded to NIT (needs an operator-listed zoned link-local entry plus two interfaces differing in case only; reject zoned entries).
C-2 "In all three cases the result is false" (design.md:368-369) reads as covering the success restore: VERIFIED wording defect, RISK (an implementer can skip steps 4-7). Say: over-limit and read-error return false; success continues to step 4.
C-3 D4b mutant "drop Accessible" survives (row-count check catches unknown ids; design.md:464): VERIFIED. D5 already kills that mutant; fix the D4b mutant column.
C-4 E13 nil ApiKey (design.md:429): VERIFIED FAIL. Nil key with valid URL + jina name must take the runtime branch with no Authorization, not "predicate false". Split the cells.
C-5 usage fallback (design.md:147-149): VERIFIED FAIL. Python usage_tokens (huggingface_retrieval_runtime.py:56-62) reads prompt_eval_count only when usage is not a dict; {"usage":{}, "prompt_eval_count":7} -> 0, design -> 7. Add the cell to S7.
C-6 non-string extra values (design.md:87): VERIFIED RISK. Python's or-chain keeps a truthy non-string and then fails; design silently falls through. State as a divergence or return an error; add a pin.
