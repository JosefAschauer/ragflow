# Review: Gate Q1 slice Q1-e2b, fix round 2 (uncommitted, base e6ed585b4)

Reviewer: codex gpt-6.1-sol (profile: default), `codex exec -s read-only`, exit 0; `git status --short` unchanged
afterwards apart from this file. Every Codex finding was re-checked in-model against the code and reproduced with
host-only scratch probes (python-build-standalone 3.13.5 and the host 3.10; nothing against docker, lab or
production). Findings F4-F7 are mine. Severities are mine where they differ from Codex (stated per finding).

Scope: `git diff HEAD` (q1e_driver.py, go_lab_rebase_prompt.md L14 Q1-e2b amendment, vision_sidecar/README.md);
untracked q1e_prod_retrieval.py, q1e2b_mutation_check.py, test_q1e_prod.py; "Fix round 2" in
q1e2b_implementation_report.md; evidence q1e2b/fix2/.

Claim defect = the code or L14/docstring says it enforces something it does not. Documented limit = stated as not
enforced (native code, the probes' own children, audit hooks are not a sandbox).

## New findings

| # | Severity | File:Line | Issue | Kind | Status |
|---|---|---|---|---|---|
| F1 | Medium (Codex: Medium) | q1e_driver.py:2008-2010 | `body_difference` short-circuits lists with Python `==`, so `false`/`0`, `true`/`1`, `1`/`1.0` inside a list read as equal; a filter type change that sits next to a drawn string difference is attributed `downstream` | claim defect (the docstring says numeric/flag differences are never drawn) | VERIFIED (probe) |
| F2 | Medium | q1e_driver.py:2051-2061, 2071, 2075-2077 (docstrings 1943-1946, 2026-2034) | "downstream" is decided by (i) inputs differing anywhere earlier in the case and (ii) membership in the string leaves of all preceding answers, equal ones included; a real body difference whose values come from an answer that is equal on both sides is masked | claim defect against "built from preceding live answers that differ"; matches the ruling's literal wording | VERIFIED (probe) |
| F3 | Medium (Codex: High) | q1e_prod_retrieval.py:299-305, 566-574; go_lab_rebase_prompt.md:486-489 | A fresh import of `_posixsubprocess` (`del sys.modules[...]`, import again) yields the original `fork_exec`; a direct call runs any program with no token, no refusal and no counter | claim defect (L14: "every module alias ... replaced"); not in the stated limits | VERIFIED (probe) |
| F4 | Low (Codex: High) | q1e_prod_retrieval.py:271-297 | The wrapper does not check `preexec_fn` (`args[21]` in 3.13, subprocess.py:1902-1911): an admitted Popen, or a direct call that consumes a leftover token, runs arbitrary Python in a forked child; refusals inside that child are lost | claim defect (accounting); not a sandbox escape beyond the parent's own Python | VERIFIED (probe) |
| F5 | Low | q1e_driver.py:2679 (`phase_evidence` `guard`) | `process_refusals_zero` treats any ready frame with `processes` as "under the guard"; the fix-1 guard (with the N1 bypasses) also wrote it, so FX3 passes while the socket field calls FX3's probe set "predates the current guard" | inconsistency | VERIFIED |
| F6 | Low | q1e_driver.py:2795-2809 (`cmd_compare`) | Without `--out`, compare silently overwrites `<rundir>/compare/compare.json`; the never-overwrite check runs only with `--out`. New in Q1-e2b (not in HEAD) | defect | VERIFIED |
| F7 | Low | q1e_driver.py:368-372 used by `cmd_acceptance` 2815-2823, `cmd_gate_c_vectors` 2590-2603 | `write_json` calls `os.makedirs(os.path.dirname(path))`; a bare `--out x.json` raises FileNotFoundError after the work is done (for gate-c-vectors, after the production reads) | defect (usability; no overwrite, no production effect) | VERIFIED (reasoned from stdlib; not run) |

### F1: list equality hides bool/int/float differences (Medium)
- **Code.** `walk` returns True at q1e_driver.py:2009 when `x == y` for two lists. Python's `==` treats `False == 0`,
  `True == 1`, `1 == 1.0` as equal. The type-strict check at 2016 applies only outside a list shortcut.
- **Probe (host 3.10).** `body_difference(a, b)` with `must: [{"key": "available_int", "match": {"value": false}}]`
  against `{"value": 0}`, plus `should: doc_id any ["x1"]` against `["x2"]`, returned `{"a": {"x1"}, "b": {"x2"}}`:
  the false/0 difference vanished. Outside a list (`{"v": True}` vs `{"v": 1}`) it correctly returns None.
  Codex ran the same shape through `gate_a_qdrant` with the test fixtures (`test_q1e_prod.GateAAttributionTests.sides`)
  and got `outcome: downstream`.
- **Failure scenario.** A lab gateway bug serialises a Qdrant match value as `0` instead of `false` (a different
  filter in Qdrant). The same scroll body also carries answer-derived ids that differ. Gate (a) reports `downstream`.
  P4 (equal inputs) would catch it only if the same body is sent in P4.
- **Fix.** Replace the list shortcut with a type-strict comparison, e.g.
  `json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)`, or drop the shortcut and let the element walk
  decide. Add a test and a mutant (bool vs int inside `must`, alongside a drawn id difference).

### F2: the "downstream" attribution is looser than its docstring (Medium)
- **Code.** `inputs` (2051-2053) compares the whole preceding multiset, so one differing answer anywhere earlier
  (typically the (c) drift) unlocks every later body. `answers` (2055-2061) pools the string leaves of every preceding
  answer on that side, including answers that are identical on both sides. Neither ties a differing value to an
  answer that actually differs.
- **Probe 1 (host, `gate_a_qdrant`).** Lab and production both get answer A (`x1`, `x2`, equal). A later vision query B
  differs (`y1` vs `y2`). Lab's scroll filters on `x1` and production's on `x2`: lab picks a different point from the
  same, equal answer. Result: `outcome: downstream`. This is a real lab difference, unrelated to B.
- **Probe 2.** Lab filters `kb_id == "KB_B"`, production `kb_id == "KB_A"`. Both values appear in both sides'
  preceding payloads (one shared point). Result: `downstream`.
- **Codex's case (follows the rule as written).** Equal ids and order, only scores differ upstream; lab drops one id
  from the later request. Result: `downstream`. Note this one can also be a real downstream effect (a score threshold).
- **Mitigation.** `a_qdrant_p4` gates the same construction with equal inputs. A deterministic construction bug
  (probe 1) fails there, provided P4 sends that body.
- **Tighter rule, checked read-only on the real stores.** I re-ran attribution over `L.r20261012t142057` /
  `P.r20261012t142057` (scratch script, the driver's own helpers) with:
  - drawn-from = string leaves of the preceding entries unique to that side
    (`inputs(lab) - inputs(prod)` and vice versa);
  - differing values of a scalar list = the symmetric difference of members (order-only reported apart);
  - a lab-only value must be absent from all of production's preceding answers, and vice versa.

  All 4 real pairs stay `downstream`: psy-q1 r0/r1 order-only with 3 unique inputs per side; psy-q2 r0/r1 2 lab-only
  and 1 production-only value, all from unique inputs, none on the other side. Probes 1 and 2 become `failed`, and so
  does Codex's case.
  - Trade-off: a legitimately score-driven drop of a shared id would then also fail.
  - Order-only lists stay loose: any order change passes once any input differs.
- **Fix (operator choice).** Either:
  - adopt the tighter rule; the 4/4 dry-run verdict is unchanged; or
  - keep the rule as ruled and state it as a documented limit in compare's `rulings.a` and the report. Name probes 1
    and 2 and the P4 backstop. Today "built from preceding live answers that differ" overclaims.

### F3: a fresh `_posixsubprocess` import bypasses the wrapper (Medium, Codex High)
- **Code.** `install` (299-305) replaces the module attribute and `rebind` (566-574) rewrites existing module dicts.
  Nothing stops a new module instance.
- **Probe (host 3.13.5, guard installed).** `del sys.modules["_posixsubprocess"]; importlib.import_module(...)` gave a
  new module whose `fork_exec` is not the wrapper. A direct call ran `/bin/echo FRESH-ECHO-RAN` (the output came back
  on the pipe). Counters stayed `{"process.admitted": 1}` from earlier, so the run added no admission and no refusal.
  `importlib.reload(_posixsubprocess)` keeps the wrapper (checked).
- **Why Medium, not High.** Same class as fix-1 N1 (c): it needs code written to evade the guard. The vendored path
  has none, and FX4 recorded 0 refusals and 4 admissions, all through the wrapper.
- **Why it still matters.** L14 (go_lab_rebase_prompt.md:486-489) and the docstring (221-224) state that every alias
  of `fork_exec` is replaced. The report caveat ("a reference captured before install") does not cover a fresh
  instance.
- **Fix.**
  - In `ProcessGuard.audit`, also refuse the `import` audit event whose module name is `_posixsubprocess` once
    installed. It fires on a `sys.modules` miss, so normal imports are unaffected; verify that in the lab runtime.
  - Add a `fork_exec_reimport` probe route and a mutant.
  - Or list it under "Not enforced" in L14 and the docstring.

### F4: `preexec_fn` passes unchecked (Low, Codex High)
- **Probe 1 (host 3.13.5).** `subprocess.run(["uname","-p"], preexec_fn=f)` ran `f` in the child. `f` wrote a marker
  and tried `subprocess.run(["/bin/true"])`, which the child's copy of the guard refused (`GuardRefused`). Parent
  counters: `{"process.admitted": 1}`, no `process.refused`.
- **Probe 2: the leftover token, consumed by a different call.** `Popen(["uname","-p"], pass_fds=("x",))` raises
  ValueError after the audit event, leaving the token armed (`('uname', '-p')`). A later direct
  `_posixsubprocess.fork_exec(["uname","-p"], [b"/usr/bin/uname"], ..., preexec_fn=f, ...)` on the same thread was
  admitted and counted, and `f` ran.
  - So the report caveat ("can only be consumed by the same argv, cwd and env and the resolved program") understates
    it: a direct call controls every other `fork_exec` argument (`preexec_fn`, `pass_fds`, uid/gid, umask).
  - Another thread cannot consume it: the token is `threading.local`.
- **Why Low.** The child is a fork of the guarded process: the socket, statement, Redis, storage and process guards
  are copied into it. The loss is accounting: its counters and refusals never reach the parent's stats, so
  `process_refusals_zero` and the socket field could pass over a refusal that happened. The vendored probes pass no
  `preexec_fn`.
- **Fix.**
  - Refuse in the wrapper when `args[21] is not None` (3.13 signature; also require `len(args) == 23`).
  - Optionally clear the token when the Popen that armed it fails. Or check in the wrapper that the caller frame is
    `subprocess.Popen._execute_child`, which removes direct-call consumption whatever the token state.
  - Add tests and mutants.

### F5: guard marker for `process_refusals_zero` (Low)
- `phase_evidence` keys `guard` on `"processes" in ready`, which both the fix-1 and the fix-2 harness emit. Keying on
  `process_guard` (new in fix 2) would make FX3 `vacuous` for this field too. That matches the report's own statement
  that FX4 is the only run under the current guard. FX3's all_pass is already false, so no verdict changes.

### F6, F7 (Low)
- **F6.** `cmd_compare` checks for an existing `compare.json` only `if ... and args.out`. A second
  `compare --rundir R --run X` without `--out` replaces `R/compare/compare.json`.
  - Fix: check always (or write under a fresh timestamped dir).
- **F7.** `write_json` with a bare filename raises from `os.makedirs("")`.
  - Fix: `os.makedirs(os.path.dirname(path) or ".", exist_ok=True)` or `abspath` first.
  - `cmd_acceptance`'s own exists-check then write is a check-then-write, not exclusive. That is acceptable for a
    single operator; `write_json_exclusive` exists if wanted.

## Verified clean
- **N1 (a)-(c) as fixed.**
  - The audit admission requires argv row, cwd None, exact env (`None` for `uname -p`; `{"LC_ALL": "C", "LANG": "C"}`
    for `/sbin/ldconfig -p`, ctypes' own) and executable None or argv[0] (q1e_prod_retrieval.py:255-266).
  - The wrapper:
    - checks `args[4]` and `args[5]` (3.13 positions confirmed in subprocess.py:1902-1911);
    - refuses any existing executable candidate whose realpath is not the install-time program, and an empty set;
    - execs `(program,)` alone (271-297);
    - refuses kwargs and short argument lists.
  - The `uname_env`, `uname_executable` and `uname_planted` probes were refused in FX4's probe record (report and
    `fix2/prodrun/probes/sockets.json`).
- **Other Python-level routes (probe3, host 3.13.5, guard installed).** Each was refused and counted, 8/8:
  asyncio `create_subprocess_exec`; `ProcessPoolExecutor` with fork, spawn and forkserver contexts; `pty.spawn`;
  `os.spawnv`; `os.execv`; `os.popen`. multiprocessing's own `spawnv_passfds` is also stopped by the token check, even
  if `mp_util` was bypassed.
- **N4 scrub.** It marks covered bytes over the original line for every form (`find(form, at + 1)` also catches
  self-overlapping occurrences) and replaces each covered run once. The result is order-independent. `secret_forms`
  drops empty forms, so no zero-length loop.
- **N2/N3/N6 acceptance.**
  - Missing, aborted, stats-less or start-up-less phases make every harness field `vacuous`.
  - Missing stores and missing ro counters give `vacuous`.
  - The probe verdict is recomputed, and a probe set lacking a current route is `vacuous`.
  - `sql_refused_zero` covers stats and start-up and is `vacuous` without an admitted statement.
  - `all_pass` requires every field `pass`.
  - `acceptance --out` refuses an existing file.
  - `rerun_layout` reads `p2_fx4/result.p2_fx4.json` (the prod_harness_phase result with `harness_stats`). The sibling
    `result.p2fx4.json` is the base Phase's file (line 439), not read. It is a duplicate name, not a defect.
  - fix2 `acceptance_fx4.json`: all 7 fields pass. `acceptance_fx3.json`: socket field vacuous, all_pass false.
- **N5.** compare branches on `load_store(...) is None` for both P3 stores (q1e_driver.py:2380).
- **Gate (c) ruling.**
  - `vector_evidence` requires the document's `run` to equal this run.
  - `gate_c_ruling` applies only to "ids or scores differ" and checks every id of the union of both answers. A missing
    stage gives `not run for this stage`; a missing or unequal id stays `failed`.
  - The vector document reads the first occurrence of a stage key, compare the n-th. A second occurrence with other
    ids fails closed ("not checked").
  - Matches the operator ruling.
- **P4 gated fully.** `a_qdrant_p4` (T4L vs T4P) goes through the same `gate_a_qdrant`. Equal inputs make any differing
  pair `failed`.
- **N7.** `fix2/n7_lab_runtime.json` read (3.13.11: `POSIX_SPAWN_CLOSEFROM` absent, `_USE_POSIX_SPAWN` True,
  `subprocess._fork_exec` present). The lab-runtime test log was read, not re-run.
- **Regressions.** None found in the q1e2a paths. Host suites `test_q1e_servers test_q1e_driver test_q1e_window
  test_q1e_prod`: Ran 210, OK.

## Tests touched
- Host 3.10: `python3 -B -m unittest test_q1e_prod` Ran 94, OK. All four suites: Ran 210, OK.
- Host PBS 3.13.5: `test_q1e_prod` Ran 94, 3 errors, all `ModuleNotFoundError: yaml` (PBS has no PyYAML). Environment,
  not code. The ProcessGuard tests, including the real `subprocess._fork_exec` alias, pass there.
- Scratch probes (scratchpad only):
  - probe1: preexec, fresh import, leftover token;
  - probe3: other routes;
  - probe4: token plus preexec, reload;
  - probe2/2b: synthetic gate (a) masks;
  - probe5/5b: the tighter attribution over the real dry-run stores, read-only.
- Mutation logs read, not re-run: `fix2/mutation.log` 128/128 killed; `mutation_q1e2a_regression.log` 65/65. No mutant
  covers F1-F4.

## Prior findings

| # | Status | Note |
|---|---|---|
| 1 | partial | Ordinary routes and N1 (a)-(c) closed. A fresh module instance (F3) and `preexec_fn` (F4) remain. |
| 3 | resolved | Pairing fixed earlier; existing empty stores now fail their stages (N5). |
| 7 | resolved | Stdout withheld; stderr scrub by covered runs (N4). |
| 12 | resolved | Fields evaluated with vacuity (N2), `sql_refused_zero` (N3), rerun layout (N6). F5 is a Low inconsistency in one field's marker. |
| N1 | partial | (a), (b), (c) and the L14 text fixed. F3 and F4 are new Python-level routes not in the stated limits. |
| N2 | resolved | F5 (Low) aside. |
| N3 | resolved | |
| N4 | resolved | |
| N5 | resolved | |
| N6 | resolved | FX3 evaluated (`acceptance_fx3.json`). |
| N7 | resolved | Pinned by a lab-runtime test (log read, not re-run here). |

## Verdict
ACCEPT-WITH-FIXES.
- **Before commit (each local and cheap):**
  - F1: type-strict list comparison, with a test and a mutant.
  - F2: either adopt the tighter attribution (checked: the dry run stays 4/4 downstream) or reword `rulings.a`, the
    docstrings and the report so it is a documented limit with the P4 backstop. The operator picks.
  - F3: refuse the `_posixsubprocess` re-import, or list it as not enforced in L14.
  - F4: refuse `preexec_fn`.
- **Can follow:** F5, F6, F7.
- **Why not REWORK:**
  - The recorded runs hold. FX4: proof equal, 0 refusals, 0 forwarded writes, stdout hits 0, stderr scrubbed 0,
    acceptance all 7 pass.
  - The real dry-run gate (a) pairs are downstream even under the tighter rule.
  - F3 and F4 need code written to evade the guard; the vendored path has none.
- **Codex disagreed:** DO NOT SHIP, rating F3 and F4 High. I keep them at Medium and Low on the fix-1 reasoning: they
  need evasion code, and F4's child still runs under the copied in-process guards.
