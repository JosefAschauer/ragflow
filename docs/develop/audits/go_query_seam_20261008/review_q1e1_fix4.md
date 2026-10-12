Reviewer: codex gpt-6.1-sol (profile: default) — first attempt died "Selected model is at capacity" (codex_q1e1_fix4.out); retry completed (codex_q1e1_fix4_retry.out). Every Codex claim verified in-model; in-model checks added below.

Scope: fix round 4 of Q1-e1 (untracked q1e_common.py, test_q1e_servers.py, q1e_mutation_check.py; report "Fix round 4" + amended contract).
Host: `python3 -B -m unittest test_q1e_servers` -> Ran 47 tests in 52.7 s, OK. git status --short identical to session start after Codex.

## (1) F1-F5
| id | disposition | evidence |
|---|---|---|
| F1 | Resolved | q1e_common.py:125-127 late_key; _record:391 keys by late_key(token); end:307-309 captures the token before close_window and returns late[late_key(token)] (an end retry after a failed write uses the same token). No remaining case-only keying (grep over harness, tests, README; proxies/model server never read late). CASE_ID (74) excludes '#' and a leading '-', so "<case>#<gen>" and "-" cannot collide. |
| F2 | Resolved (contract, driver-side) | gateway.go:544-582 answerIndex forwards exactly one `GET /collections/<n>` (query "", body nil) per accepted PUT; the worker's own GET reaches the proxy with empty query (serveQdrant refuses a non-empty RawQuery and a GET body) -> same key. Fork TEXT_INDEX_FIELDS = ("content_with_weight",) (qdrant_conn.py:60) = gateway textIndexField, so one PUT per _ensure_text_indexes call. ro cans every `PUT /collections/<n>/index` with source "canned" (q1e_qdrant_proxy.py:55,67; _handle:489-495). Refuse-before-GET branches (non-text kind, malformed body; gateway.go:545-561) are unreachable from the query path: the only query-time caller is qdrant_conn.py:1426 (dense+SPARSE branch on non-vision indexes; the vision sparse-only search at search.py:603 takes the sparse-only branch, which does not call _ensure_text_indexes). A lab PUT retry after a gateway backendFailure leaves extra P1 GETs -> still flagged, correctly. |
| F3 | Partial (N2) | ctl uses CONTROL_TIMEOUT (704). The bound it rests on is not a bound. |
| F4 | Resolved | state() is a JSON round-trip taken under the lock (325-330). |
| F5 | Resolved | only ValueError -> 409 (315). Nothing in close_window raises ValueError: write_json_exclusive opens ascii with ensure_ascii=True (no UnicodeEncodeError), makedirs/link -> OSError, unconsumed -> KeyError -> 500. Payload json/UnicodeDecodeError (ValueError subclasses) correctly stay 409. |

## (2) Findings
| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | Low | q1e1_implementation_report.md:793 | Fix-round-4 table says CONTROL_TIMEOUT is 305 s; code (q1e_common.py:84) = 300 + 5.0 + 5 = 310.0 (printed). Rule 4's formula is right; only the table arithmetic is wrong. | "310 s". | VERIFIED |
| N2 | Low | report:703-706 (rule 4) with q1e_common.py:594-595 | "holds the lock ... at most UPSTREAM_TIMEOUT" is false: http.client timeout is per socket operation (connect / each recv), response.read() has no total deadline; and several abandoned straggler forwards (fork client gives up at 10 s, _retry re-sends; qdrant_conn.py:948-958) queue serially on the core lock. In exactly the V3 slow-Qdrant case, end(k) can exceed 310 s, the ctl call times out and the run fails instead of producing a flag. Fails safe (never re-sent, loud). | Reword rule 4: per socket op, per queued forward, no total bound; a control timeout is a run failure to inspect, not a harness guarantee (or add a total deadline in http_call). Fits operator option A "known limit". | VERIFIED (code); runtime not reproduced (Codex and in-model) |

Not a defect: begin with a corrupt read store answers 409 for bad JSON (ValueError) but 500 for an entry missing "key" (KeyError) — inconsistent, both fail begin loudly with window None.

## (3) Mutants
M51/M52/M53 each replace text present exactly once (Codex executed them with mocked upstream; in-model read agrees).
- M51 (late_key -> case id): dies at test:731 (late["k#1"] KeyError); the semantic assertion at :738 (late_failures == []) would also fail since late.get("k") = [client_gone]. Pins.
- M52 (shallow dict): state["counts"] is core.counts -> assertIsNot fails (:744). Pins identity, not the race itself; adequate.
- M53 (KeyError -> 409): the 409 answer has no "window" key -> KeyError inside the test method (:753). Pins (the checker requires a frame inside the pin).

## Verdict
SHIP WITH FIXES — two doc-only corrections (N1 number, N2 rule-4 wording/known limit). No code change required.
