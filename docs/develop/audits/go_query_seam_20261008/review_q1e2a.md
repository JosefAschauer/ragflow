Reviewer: codex gpt-6.1-sol (profile: default)
(Every finding verified in-model against the code; rows tagged [own] are additions from that verification.)

# Review Q1-e2a (working tree on spike/go-qdrant-rc1 @ 4e5919108)
Codex raw output: codex_q1e2a.out (exit 0, verdict REWORK, tree left untouched). Host tests re-run here: 89 OK (83.9 s).

## Findings
| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | vision_sidecar/harness/q1e_prod_ro.sh:28-34, 39 | check() admits text that is not a pure read: mysql client backslash commands (`\!` system, `\.` source) after `select ...` are not rejected, nor `INTO OUTFILE/DUMPFILE` (file write on rf-mysql-1, not blocked by a READ ONLY transaction). No in-tree caller passes such text; the guard just does not enforce its stated contract. No test pins check(). | Reject `\` and `into outfile|into dumpfile` in check(); add `--skip-system-command` (8.0.40 client) or equivalent; add guard tests with a stub docker on PATH. | VERIFIED (admission); prod effect not executed |
| 2 | Medium | q1e_lab_window.py:327 | mysqldump gets the lab root password as `-p"$(cat ...)"` -> secret on the mysqldump argv (visible in host/container ps while it starts). lab_sql already uses MYSQL_PWD. | `MYSQL_PWD="$(cat $MYSQL_ROOT_PASSWORD_FILE)" exec mysqldump -uroot ...`. | VERIFIED |
| 3 | Medium | q1e_lab_window.py:224-238, 847-854 | inspect()/network_exists() map every non-zero rc (timeout 124, daemon error) to "absent". L4 can be marked done with services still present; L5 then fails on attached endpoints and every later leave skips L4 -> stuck until state.json is hand-edited. Loud, not silent. | Return a tri-state (present/absent/error) and fail the step on error. | VERIFIED |
| 4 | Medium | q1e_driver.py:437-442, 684 | P1 store acceptance counts a recorded 4xx/5xx exchange as "holds the exchange"; non2xx is recorded only. Plan v2/v2.1 acceptance text does not demand 2xx (report item 9 says so), but M1's own rationale ("an upstream 4xx/5xx counts as forwarded") applies equally: a 5xx rerank the fork swallows still yields code 0 + chunks and P1 ok=true, so the M store would hold a degenerate oracle. Real run: 0 non-2xx, so no evidence impact. | Fail P1 on any non-2xx entry/occurrence (as smoke does), or have the operator rule it record-only explicitly. | VERIFIED (plan-conformant gap) |
| 5 | Medium | q1e_l14_window_probes.sh:58-66, 104 | Discovery failures shrink probe lists silently: if the `docker network inspect` feeding PROD_IPS/GATEWAYS fails, the arrays are empty and no check fails; MY/KV/MI/NA are also not in the required-address loop, so an empty address drops the IP target silently. | Assert PROD_IPS and GATEWAYS non-empty and add MY KV MI NA CS to the required list. | VERIFIED |
| 6 | Medium | q1e_l14_window_probes.sh:78-91; q1e_lab_window.py:390, 890-915 | Stand-in probe container is created without --rm; the outer `timeout 900` on the whole probes script is shorter than the inner per-probe 900 s budgets, so a kill between create and `rm -f` leaves `q1e-l14-standin-<pid>` on the lab networks. Neither L4 nor L8 looks for it, so leave reports success. | trap EXIT rm -f in the script; L8 asserts no `q1e-l14-standin-*` container; raise the outer timeout. | VERIFIED |
| 7 | Low | q1e_lab_window.py:761-785 | A retried L6 (first attempt failed, L7 then started the ingestor) digests with the ingestor running. It cannot produce a false pass, but any ingestor write makes L6 fail on every retry, so L10 never runs and state.json stays until hand-edited (the same stuck-leave class as #3). | Re-stop the ingestor (with quiescence) before a retried L6, or document it. | VERIFIED |
| 8 | Low | q1e_lab_window.py:344 vs 349 [own] | `SET SESSION group_concat_max_len` is sent in the per-table digest batch, but the GROUP_CONCAT column-list query runs in an earlier, separate mysql session (default 1024 bytes). A table whose backticked column list exceeds 1024 bytes is truncated: usually a SQL error, but a cut right after a closing backtick silently drops columns from D. The widest entity today is about 750 bytes (estimate), so this is latent. | Put the SET in the column-list query's session. | VERIFIED (latent) |
| 9 | Low | q1e_lab_window.py:422-432 | minio_digest uses os.walk without onerror, and a missing root counts as an empty bucket, so an unreadable subtree is silently excluded from both D passes. The real run read 70,642 objects, so latent. | Check that the root exists; use onerror=raise. | VERIFIED |
| 10 | Low | q1e_prod_ro.sh:43 | `(id, update_time) NOT IN (STALE)` is NULL when a listed id has update_time NULL, so that row is counted neither active nor stale. Unrealistic but cheap to close. | NULL-safe match (`NOT ((id,update_time) <=> ...)`, or `update_time IS NULL OR ...`). | VERIFIED |
| 11 | Low | q1e_lab_window.py:609-625, 827-834 [own] | The store precondition already refuses a run id that reached smoke (SMOKEL.<run> exists). The remaining case is an explicit `--run X` reused after an earlier run that died after conf_backup and before smoke: its backup is kept, so conf_backup fails on O_EXCL. Leave then treats that as a partial backup and deletes the earlier run's `.bak-X-q1e`. Preconditions check the stores but not the backup path. | Add a precondition that the backup path does not exist. | VERIFIED |
| 12 | Low | q1e_driver.py:495-500 [own] | entered_run ignores L-steps. After a partial leave (e.g. L1 done, L2 failed), `p1` is not refused up front. It then fails loudly (no reranker rows, /embed not on q1e-model), but it still writes L/M stores. | Return None when any `L*` entry exists in the log. | VERIFIED |
| 13 | Low | q1e_lab_window.py:794-801 | L10 does not fsync the archive copy or the archive dir before removing state.json and moving the journal. A power loss can lose the archived record (restoration itself is already complete). | fsync the archive file and dir before os.remove. | VERIFIED |
| 14 | Low | docs/develop/go_lab_rebase_prompt.md (L14 Q1-e2 amendment, "enter refuses unless ... needs_key") [own] | The doc still lists needs_key among the compared fields; operator ruling (2) dropped it (RERANK_FIELDS q1e_lab_window.py:67). | Drop needs_key from the list and note the deviation. | VERIFIED |
| 15 | Low | test_q1e_driver.py:28-33 | free_port() closes the socket before the server binds (TOCTOU), a rare flake. | Bind to port 0 in the server and read the port back. | VERIFIED |

## Verified clean
- Contract rules 1, 2, 4, 6, 7, the M5 abort, the settle read and the smoke all-2xx rule were checked against q1e1 report §"Q1-e2 driver contract (fix round 3/4)" and plan v2.2 M1/NEW-2/NEW-3: conformant. Rules 4/M5 are stricter, as recorded.
- Leave order L1-L10 and the skip rules match the v2.2 addendum table (L7 additionally requires ingestor_was_running: correct).
- journal fsynced before the first DB write (the fake asserts it); conf in place with inode/mode/owner asserted; backup sha checked before truncation.
- D = 57 lab tables (COUNT + BIT_XOR(CRC32(JSON_ARRAY(all columns)))), the exact point count of every lab Qdrant collection, and a MinIO xl.meta listing (count, bytes, sha256). Not covered: Qdrant payloads (the plan acknowledges this), Kvrocks and NATS (the plan does not mention them). Informational.
- Real run r20261012t121834 evidence spot-checked: d_before == d_after; every step from preconditions through L10 done; p1/result.p1.json ok=true, with no non2xx or store_problems on any of the 4 cases; probes_up and probes_down end result=PASS.
- Secrets: the API token goes over stdin only; the production password travels over a pipe into MYSQL_PWD; the lab_sql password comes from MYSQL_PWD. #2 is the one exception.

## Tests touched
- Host: `python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window` -> 89 OK (83.9 s), re-run here.
- `python3 -B harness/q1e2_mutation_check.py` re-run here: 37/37 killed, live tree unchanged. It matches mutation_rulings.log, so W12 is the llm_factory variant.
- No test or mutant pins findings 1, 3, 4, 5, 6, 8-12. Also unpinned: the report's own item 12 (L3 when only conf_change started), and journal-before-write ordering, which the fake asserts but no mutant moves.

## Verdict
SHIP WITH FIXES. Codex said REWORK and rated #1-#4 High; I downgraded them. Discriminator: no finding lets production be written on any in-tree path, and none leaves the lab silently changed on the normal path.
- #1 is a gap in the guard's contract; every caller passes a constant statement.
- #2 is lab-side secret hygiene.
- #3, #6 and #7 are recovery-path problems, and they fail loudly or leave a stray container.
- #4 conforms to the plan.

Fix #1-#6 before the next real P1. #4 needs an operator ruling: the brief says "P1 acceptance (every occurrence 2xx)", plan v2.2 NEW-2/NEW-3 binds only the smoke, and report item 9 records P1 non-2xx as record-only. If the brief's reading stands, #4 is a required fix.
