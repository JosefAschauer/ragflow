Reviewer: codex gpt-6.1-sol (profile: default)

Fix review of Q1-e1 fix round 1 (uncommitted tree on 3f1a75148). Raw Codex output: codex_q1e1_fix.out (the final
block follows the last "tokens used" line). I re-opened every Codex cite. I ran `python3 -B -m unittest
test_q1e_servers` on the host python 3.10: 30 OK. Codex's sandbox could not open sockets. Compose renders were done
only through `config`, with no containers or stack changes. The tree is unchanged apart from the diff under review.

## (1) F1-F11

| id | disposition | reason | status |
|---|---|---|---|
| F1 | Resolved for Q1-e1 (Q1-e2 obligation open) | The L14 text now declares the api :9380 and admin :9381 reach from q1e-model and the host-to-bridge-IP reach, and the compose comment is corrected. `l14_probes.sh up` gained a real-api branch (q1e IP detected → probe from inside ragflow-go-app-api-1, expect `$API:9380/9381` from q1e-model). The saved fix log ran with `api on q1e: no`, so the real-topology probe is still the declared Q1-e2 step. | VERIFIED |
| F2 | Partial | The stores are written before the window is cleared, a catch-all returns 500 `control_error` with the window kept, and the ASCII JSON handles surrogates. The retry semantics are wrong (N1, N3). | VERIFIED |
| F3 | Partial | Success and failure both go through `_timed` with the case and the slow flag. `client_gone` is attributed to whatever window is open at write time, after the request lock is released (N2), and is best-effort (N6). | VERIFIED |
| F4 | Partial | There is now a baseline, `--pull never`, and Ran-N/FAILED/OK matching with an INCONCLUSIVE outcome. A unittest loader or import error still counts as KILLED (N4). | VERIFIED |
| F5 | Resolved | Only a temporary copy is mutated (mounted read-only at /q1emut, cwd /q1emut/vision_sidecar, the test prepends its own `harness`). It is restored in `finally`, the temp dir is removed in `finally`, and a live-tree sha check runs at the end. | VERIFIED |
| F6 | Partial | The driver contract is written: summaries must be clean, counters are checked between cases, and end failures are retried. Its counter boundary has a gap (N5). | VERIFIED |
| F7 | Resolved | The test extracts the `answerIndex` literal from gateway.go. The mutation copy includes gateway.go (M34 killed). It skips only where gateway.go is not mounted, as documented. | VERIFIED |
| F8 | Resolved | M23-M28 added and killed (fallback scoping, slow flag, mode change while a window is open, end overwrite, 403, header). | VERIFIED |
| F9 | Resolved | uuid4+pid temp file, `open("x")`, fsync, then `os.link` (fails if the target exists). Same directory on one bind mount, so no cross-device link problem. A cleanup edge remains (N3). | VERIFIED |
| F10 | Resolved | The L14 first sentence now attributes the routing to the provider instances, with model-egress:18080 unchanged. | VERIFIED |
| F11 | Resolved | `user: "1000:1000"` on `/usr/bin/python3` (3.12, per q1e1/q1e_model_uid_fix1.log); `/lab-python` is dropped. The server and egress_probe use the stdlib only. The suite passes on that interpreter as uid 1000 (report log). | VERIFIED |

## (2) Findings introduced by the fixes

| id | severity | file:line | finding | failure scenario | fix | status |
|---|---|---|---|---|---|---|
| N1 | Medium | vision_sidecar/harness/q1e_common.py:278-293 | After a failed `end`, the window stays open and keeps accepting data, while stores already in `w.committed` are skipped on retry. Entries that arrive between the failed and the retried `end` are lost for committed stores, and the persisted summary is the stale first one. The retry answers 200 with counts that differ from the files. | Two write stores (record-on-miss: read M, write R; or replay plus a log store). R commits, the second store fails. A late retry from the client lands in the window. The retry reports R=2, but R/k.json holds 1. | Freeze the window when closing starts: snapshot entries, counts and summary, refuse data while closing (loud `closing` failure), and retry exactly the frozen snapshot. Add a two-store partial-failure test and a mutant. | VERIFIED (Codex in-memory repro; code read) |
| N2 | Medium | q1e_common.py:482-488, 295-303 | `client_gone` is detected in the handler after `core.handle()` has released the lock, and attributed to `self.window` at that moment. `end(k)` (and `begin(k+1)`) can run in between, so the failure lands in case k+1 or in no window. | Case k is reported clean; case k+1 is failed for a disconnect it did not cause. With no next window, only the process counter moves (see N5). | Have `handle()` return the originating case, and pass it to `note_client_gone`. Better: count in-flight requests and make `end` wait until their answers are written. Add an interleaving test. | VERIFIED (Codex repro) |
| N5 | Medium | docs/develop/audits/go_query_seam_20261008/q1e1_implementation_report.md (Q1-e2 driver contract, rule 2) | The counter check starts from a `GET /_q1e/state` snapshot taken after `end(k)`. A late failure between `end(k)` and that snapshot lands in both snapshots, so the delta is zero and nothing is detected. | A fork retry arriving just after `end(k)` gets 500 `outside_window`. The driver's first snapshot already includes it, and the run passes. | Have `end(k)` return the process counters atomically (under the lock) and `begin(k+1)` too. The driver compares end(k) counters with begin(k+1) counters, and the final case against a closing state read. | VERIFIED (Codex repro) |
| N3 | Low | q1e_common.py:201-214, 285-291 | If `os.unlink(tmp)` in the `finally` raises after `os.link` succeeded, the store is published but not added to `committed`. Every retry then fails with FileExistsError on its own file. | The window cannot close without manual removal of the just-written store. Rare (unlink on the same dir after a successful link). | Mark the store published right after `os.link`; treat a temp cleanup error as a logged warning, not a publication failure. | VERIFIED (Codex fault injection; code read) |
| N4 | Low | q1e_mutation_check.py:139-152 | The kill criterion accepts a unittest loader/import failure. A mutant that breaks import (syntax error, NameError at import) prints `Ran N`, `FAILED (errors=N)` with N matching, so it reads KILLED without any named test executing. Several mutants are "errors=1" kills (M11-M14, M22, M26, M33); today they come from test bodies, but the criterion does not prove it. | A future mutant that makes q1e_common.py unimportable counts as killed, even though no pin was exercised. | Mark INCONCLUSIVE when stderr has `ImportError: Failed to import test module` / `_FailedTest` / `unittest.loader`. Better: run with `-v` and require each named test id to appear with FAIL or ERROR from inside the test. | VERIFIED |
| N6 | Low | q1e_common.py:482-488 | `client_gone` is best-effort. After a client times out and closes, the first `write()` of a small answer usually succeeds into the kernel buffer, and the error appears only on a later write. Most client-side timeouts therefore record nothing. The report and driver contract (rule 1, "client_gone counts as a failure"; V3 "any client timeout") rely on it more than it supports. | P2: the production client times out at 10 s on a call that took 9.8 s upstream plus queueing. The proxy writes the answer successfully, there is no slow flag (<10 s) and no client_gone, so V3 misses the timeout. | Document client_gone as best-effort. For V3, also flag calls above a margin below 10 s (e.g. > 8 s) and the attempt>1 retries (already logged) as timeout candidates. | VERIFIED (socket semantics; code read) |

## Verified clean
- The mutation copy is routed correctly: cwd /q1emut/vision_sidecar, the test inserts its own `harness` dir, and gateway.go sits at the copied relative path. `--volumes-from` still mounts /sidecar, but it is not on sys.path.
- The q1e-model compose is unchanged except for the user and interpreter; the mounts are read-only apart from /stores. The probes from q1e-model now run with /usr/bin/python3.
- L14 amendment text matches the probe script's branches and the fix logs (545 blocked / 0 unexpected up, 336 / 0 down).
- Both compose renders are clean. `bash -n l14_probes.sh` is OK (Codex).

## Tests touched
test_q1e_servers.py: 30 tests (host 3.10 OK, my run). q1e_mutation_check.py: 34 mutants plus the baseline (report log; not re-run by me).

## Verdict
SHIP WITH FIXES. F1-F11 are resolved or acceptably partial. Fix N1, N2 and N5 before Q1-e2 relies on case windows and counters. N3, N4 and N6 are low and can go in the same pass.
