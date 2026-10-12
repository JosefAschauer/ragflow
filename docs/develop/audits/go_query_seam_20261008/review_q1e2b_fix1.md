# Review: Gate Q1 slice Q1-e2b, fix round 1 (uncommitted, base e6ed585b4)

Reviewer: codex gpt-6.1-sol (profile: default). Every finding below was checked in-model against the code; host-only
scratch probes (python-build-standalone 3.13.5 on the host, nothing against lab or production) were used where noted.
Codex ran with `-s read-only`; `git status --short` was unchanged afterwards apart from this file. Severities are
mine where they differ from Codex (stated per finding).

Scope: `git diff HEAD` (q1e_driver.py, go_lab_rebase_prompt.md, vision_sidecar/README.md); untracked
q1e_prod_retrieval.py, q1e2b_mutation_check.py, test_q1e_prod.py, q1e_prod_proof.sh; "Fix round 1" in
q1e2b_implementation_report.md; evidence q1e2b/fix1/ and q1e2b/gate_c_vectors.json.

## New findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | Medium (Codex: High, two findings) | q1e_prod_retrieval.py:216-238; go_lab_rebase_prompt.md Q1-e2b amendment | The admission is bound to argv, not to the binary that runs, and the guard has three uncounted bypasses. See below. | See below. | VERIFIED (probes) |
| N2 | Medium | q1e_driver.py:2425-2470 | Acceptance passes on missing or stale evidence. See below. | See below. | VERIFIED |
| N3 | Medium | q1e_driver.py:2425-2470; q1e2_plan_v2.md:185 | The plan's "0 refused statements" has no acceptance field. | Add `sql_refused_zero` over `sql.refused` + `sql.read_only_check_failed` (stats and start-up counters, both phases present). | VERIFIED |
| N4 | Medium (Codex: Medium) | q1e_driver.py:1124, 1143-1150 | stderr scrub replaces forms in secret order, not longest first: an overlapping secret leaks its remainder. | Sort all forms by length descending (or one longest-first regex); test with overlapping secrets + mutant. | VERIFIED (host check) |
| N5 | Low (Codex: Medium) | q1e_driver.py:2181-2183; q1e_common.py:181-185, 364-367 | Existing-but-empty XL/XP stores are reported `unexercised: P3 stores missing`. | Branch on store existence (`load_store(...) is None`), not on entry truthiness. | VERIFIED |
| N6 | Low | q1e_driver.py:2428-2446 | `acceptance_conditions` cannot evaluate the `prod-rerun` outputs, the only run made with the new guards. | Take the label (phase dirs, result names, store names); run it over FX3 and record the output. | VERIFIED |
| N7 | Low | q1e_prod_retrieval.py:216; CPython 3.13 subprocess.py:1845 | Admission relies on the runtime lacking `os.POSIX_SPAWN_CLOSEFROM`. On a runtime that has it, ctypes' `/sbin/ldconfig -p` goes through `os.posix_spawn`, which is refused, so start-up fails closed. | Pin it with a lab-runtime test, or admit `os.posix_spawn` for exactly `/sbin/ldconfig -p`. | SUSPECTED (host PBS 3.13.5 lacks it; lab runtime 3.13.11 could not be run here) |

### N1: process admission (Medium, Codex High)
- (a) **PATH resolution.** The `subprocess.Popen` audit event check (q1e_prod_retrieval.py:216-221) compares argv and
  `executable == argv[0]`. It ignores `cwd` and `env` (`args[2]`, `args[3]`), and bare `uname` is resolved through the
  caller's PATH. Probe: `check_output(["uname","-p"], env={"PATH": <dir>})` with a planted `uname` ran the planted
  file, and it was counted as `process.admitted`. In the container, isolation's PATH
  (`/lab-python/bin:/usr/bin:/bin`, canonical_bootstrap.py:218) is read-only. But `/tmp` is writable, and a
  *symlink* `/tmp/uname -> /bin/sh` defeats tmpfs noexec, because the target is on the rootfs (Codex's scenario).
- (b) **Patched `fork_exec`.** It (227-231) checks `args[0]` (argv) and never `args[1]` (executable_list). Probe:
  `_posixsubprocess.fork_exec(["uname","-p"], [b"/bin/echo"], ...)` exec'd /bin/echo, with no counter and no audit
  event.
- (c) **`subprocess._fork_exec` alias.** `import subprocess` before the patch (234) deliberately keeps 3.13's alias
  `subprocess._fork_exec` (subprocess.py:106) bound to the original native function. A direct call creates any child,
  uncounted.
- (d) **Native code.** Probe: `ctypes.CDLL(None).system(b"...")` created a child with zero counters. The same holds
  for any C extension, and for children of the two admitted probes.
- **Why Medium, not High.** Each route needs code written to evade the guard: a custom PATH plus a planted symlink,
  a private alias, or ctypes. The vendored retrieval path is unmodified fork code, and the offline inventory saw only
  the two probes. Python documents that audit hooks are not a sandbox.
- **Why it still matters.** The rebase prompt states an invariant ("its process guard admits no other child";
  "`_posixsubprocess.fork_exec` admits those two argv only") that the code does not enforce.
- **Fix:**
  - admit only when `env is None` and `cwd is None`, and require `shutil.which(argv[0])` to resolve (under the
    isolation PATH) to an allowed absolute path (`/usr/bin/uname`, `/bin/uname`, `/sbin/ldconfig`);
  - refuse every direct `fork_exec` call. On 3.13, subprocess never reaches the module attribute, so this costs
    nothing. Alternatively, also replace `subprocess._fork_exec` with the guard;
  - qualify the rebase-prompt sentence: Python-level creation only; native code and descendants of the two probes
    are not seen;
  - add tests and mutants for (a) through (c).

### N2: acceptance passes on missing or stale evidence (Medium)
- **Stale probe verdict.** `socket_refusals_only_from_probes` (2459-2462) trusts the stored `ok` of
  probes/sockets.json instead of recomputing `probe_ok(rc, doc)`. The dry run's file has 8 socket probes and no
  process probes; its `ok` came from the old probe_ok. The report acknowledges that its `ok` is read as written
  (q1e2b_implementation_report.md:470).
- **Not acknowledged: process_refusals_zero is vacuous.** `process_refusals_zero` (2463-2466) reports `pass` over a
  run whose harness had no ProcessGuard (the counter could not be non-zero). Even so, fix1/compare/compare.json says
  `all_pass: true`, and report lines 433-435 present "no process refusal" as an evaluated pass.
- **Missing counters read as clean.** A phase counts as "present" if its result file exists. A P4 that aborted
  before `harness.stats()` (prod_harness_phase sets `aborted` and writes no `harness_stats`) contributes `{}`
  counters, and the socket, process and storage predicates still pass on P2's data alone. Likewise,
  `zero_forwarded_writes` silently skips a missing XP or T4P store when another store has entries.
- **Fix:**
  - recompute `probe_ok` from the stored doc;
  - require per phase that `harness_stats` and the start-up `ready.json` counters are present (otherwise the field is
    `vacuous`, pass false);
  - make `process_refusals_zero` vacuous unless the ready frame shows the guard ran (a `process_guard` marker or a
    `process` inventory in ready);
  - require every listed store to exist;
  - correct the report sentence.

### N4: scrub order (Medium)
- **Check (fake values, host):** secrets `{"mysql_password": <20 random chars>, "minio_user": "admin",
  "minio_password": "admin_s3cr3t"}` and stderr `login admin_s3cr3t failed` gave `login <redacted>_s3cr3t failed`.
- **Why it can go unseen.** The realistic overlap is the MinIO user inside the MinIO password. The stderr log is
  committed evidence. `secret_scan.json` searches only full forms, so it would not see a partial leak.
- **Edge case, not plausible.** Codex also notes that a secret containing a newline is never matched by the
  per-line `_pump`. `prod_secrets` strips only the trailing newline, and an embedded newline in these env values is
  not plausible.
- **This run is clean:** `harness_scrubbed` was 0 in FX3, so nothing was replaced.

### N5: existing empty P3 stores (Low, Codex Medium)
- **Code path.** `Window.__init__` creates every write store with `[]` (q1e_common.py:181-185), and `end(k)`
  publishes it even when empty (364-367). If both stage senders fail before reaching their proxies, XL and XP exist
  with no entries. compare (2181) tests entry truthiness and reports every stage `unexercised: P3 stores missing`.
- **Mismatch with the fix record.** The fix record says "unexercised only when neither P3 store exists".
- **Why Low.** `p3_ok: false` is surfaced.

## Verified clean
- **Finding 1, ordinary routes.** On the host probe (3.13.5 PBS), with the guard installed, these were refused and
  counted: `os.popen`, `os.system`, `os.posix_spawnp`, `pty.fork`, plus the four probe routes (`fork`, `posix_spawn`,
  `subprocess /bin/true`, mp `spawnv_passfds`).
  - Bytes and str argv are normalised alike (`os.fsdecode`). `executable` is always set at audit time (CPython sets
    it to `args[0]` before the event), so `executable="/bin/sh"` with argv `uname -p` is refused.
  - Popen's posix_spawn fast path still raises the refusing `os.posix_spawn` event.
  - Admitted children inherit no secret: secrets go to `CONFIGS` only, never to `os.environ`, and env names the
    isolation sets are refused.
  - The FX3 production probe recorded 4 process refusals plus 8 socket refusals, `ok`.
- **Finding 2.** None of the four `harness_conf.yaml` files I read (dry-run p2, p4/prod, rehearsal_p2, fix1 p2_fx3)
  has a `minio.user` line. The `minio:` block holds only host, bucket and prefix_path.
  `CREDENTIAL_CONF_PATHS` drops the user from both the doc and the "before" copy.
- **Finding 6.** The statement is `SELECT JSON_ARRAY(<cols>) AS r FROM <t> ORDER BY <pk>`. It contains no `;`,
  backslash, `/*`, `#` or `--`, and no SET, so it passes q1e_prod_ro.sh's `check`. The read runs under
  `--init-command` READ ONLY.
  - Column and pk names come from information_schema and SHOW KEYS.
  - Rows go only to `hashlib.sha256` and a line count, then are `del`'d.
  - Neither DriverAbort path carries row bytes: `prod_select_raw` includes only the client's stderr, and the
    row-count abort includes only counts.
  - Physical row counting relies on `--batch` escaping embedded newlines and tabs. JSON_ARRAY output has no raw
    newline anyway. This is library behaviour, not exercised locally (no mysql client on the host).
- **Finding 7, stdout.** `read_line` checks the whole assembled line before `json.loads`. A withheld line is never
  written; it becomes an error answer that fails the case (`adapter_problems`) or a DriverAbort on the ready line.
  `harness_stdout_secret_hits` fails the phase (q1e_driver.py:1334-1336). The stderr `_pump` writes only scrubbed
  bytes. No other evidence path writes harness stderr; ro/host logs never see a secret.
- **Findings 3, 4.** Pairing is by the untouched-body key and occurrence index per side, so record order is
  irrelevant. A missing or non-2xx answer fails only its own stage. Unparsable or result-less answers fail. Two empty
  answers are `vacuous`, and `gate_counts` counts that apart. `pa == pb` compares ids and scores in order.
- **Finding 8.** `p4_replay_failures` reads all four end files at the paths P4 writes (checked against the dry-run
  tree) and fails on a missing file.
- **Finding 12, all_pass.** `all_pass` is false whenever any field is vacuous (each `pass` is `status == "pass"`).
- **forwarded_writes.** `q1e_qdrant_proxy.classify` decides on method and path only (q1e_qdrant_proxy.py:61-68), so
  the empty body passed by `forwarded_writes` loses nothing.
- **Findings 5, 9, 10, 11.** The code matches the fix record:
  - `parse_redis_read` rc/EXISTS/TYPE checks;
  - the allowlist plus `ISOLATION_ENV`, and harness-side `env_conflicts`;
  - `host_prior` taken after `host.start()` and before the harness;
  - `install_adapters` order.

## Tests touched
- Host: `cd vision_sidecar && python3 -B -m unittest test_q1e_prod` gave Ran 79, OK. Codex's own run hit sandbox
  tmp/socket errors (21 errors); this was not a code failure.
- Scratch probes (host PBS 3.13.5, the scratchpad only) imported `ProcessGuard` and exercised the routes listed
  above. Nothing touched docker, the lab or production.
- Mutation logs read, not re-run: `fix1/mutation.log` 95/95 killed, `mutation_q1e2a_regression.log` 65/65.

## Prior findings (review_q1e2b.md)

| # | Status | Note |
|---|---|---|
| 1 | partial | Ordinary Python routes are refused and counted, and probes are added. The admission is not bound to the executable, and the fork_exec / `subprocess._fork_exec` / native routes are open (N1). |
| 2 | resolved | Dropped from conf; evidence files stripped (read). |
| 3 | partial | Key/occurrence pairing and p2/p3/p4_ok are fixed. Existing empty stores are still reported unexercised (N5). |
| 4 | resolved | |
| 5 | resolved | |
| 6 | resolved | |
| 7 | partial | Stdout is withheld, never rewritten. The stderr scrub is not longest-first (N4). |
| 8 | resolved | |
| 9 | resolved | |
| 10 | resolved | |
| 11 | resolved | |
| 12 | partial | Fields are evaluated, but "0 refused statements" is missing (N3) and stale or missing inputs pass (N2). FX3 is not evaluable (N6). |

## Verdict
ACCEPT-WITH-FIXES.
- **Before commit:** fix N2, N3 and N4, and the cheap parts of N1: bind the admission to the resolved absolute path
  with `env`/`cwd` None, refuse direct `fork_exec` and the `subprocess._fork_exec` alias, and qualify the
  rebase-prompt sentence.
- **Can follow:** N5, N6 and N7.
- **Why not REWORK:** none of these contradicts the recorded runs. The FX3 production run held: proof equal,
  0 refusals, 0 forwarded writes, stdout hits 0, stderr scrubbed 0. Each fix is local.
- **Codex disagreed:** its verdict was DO NOT SHIP, driven by N1 rated High. I downgraded N1 because every bypass
  needs code written to evade the guard, which the unmodified vendored path does not contain.
