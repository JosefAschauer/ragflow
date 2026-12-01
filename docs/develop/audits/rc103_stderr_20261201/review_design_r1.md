# RC-103 design r0 review, round 1 (in-model; Codex sol run in parallel, merged below when it returns)

## F1 — UNIT: Facts / premise. VERDICT: FAIL (Critical for the design). 
REASON: the flood the design fixes cannot reach the stderr pipe Go reads. The sidecar's `main` keeps a private dup of the
real stderr (`error_fd = os.dup(2)`, vision_sidecar/canonical.py:498) and then points fd 1 and fd 2 at /dev/null
before any fork import (canonical.py:500-504, "Suppress Python and native library logs before fork imports"). Python
logging's last-resort handler, `print(file=sys.stderr)`, C-library writes to fd 2 and grandchildren all go to /dev/null.
The only bytes written to the pipe are the one code line `os.write(error_fd, "canonical: <code>\n")` (canonical.py:534);
error_fd is closed in `finally` (:548). The sink exists since the origin commit 926246d92 (2026-10-02,
`git show 926246d92:vision_sidecar/canonical.py` :283-284), a month before RC-103 was filed (2026-11-04, a design-review
finding, never observed). Both Go callers run exactly this entry (`service/fork_document.go:108`,
`forkeval/abstain/wire.go:124`: `python -B canonical.py`); no sidecar module re-points fd 2 or adds a StreamHandler
(grep dup2/__stderr__/addHandler/basicConfig over vision_sidecar/*.py non-test: only the other entry points' own sinks).
EVIDENCE: probe /tmp/claude-1000/.../scratchpad/rc103/probe.py replicating main's dup/dup2, then 3x logging.exception,
print to sys.stderr, `os.system("echo child >&2")`, libc write(2): captured stderr = 26 bytes, only
`canonical: parser_failure`. Lab ingestor log (`docker logs --since 720h ragflow-go-app-ingestor-1 | grep -c
"resource limit exceeded"`) = 0. The design's fact "Python's last-resort handler writes WARNING and above to stderr"
and the register text "In lab index mode fork logging goes to stderr" are wrong for the pipe.
SCOPE: design Facts + the register entry. Re-triage RC-103 (not reproducible: stderr is sunk at canonical.py:502-504),
or produce runtime evidence of an ErrLimit from stderr before any code change. D1 as a fix for RC-103 is unneeded;
as hardening it would be a change without a defect ("legacy is liability"). Remaining pipe writers: only pre-main
interpreter output (startup errors, PYTHONWARNINGS from Command.Env, an import failure of canonical.py's stdlib imports)
— a few hundred bytes, well under 64 KiB.

## F2 — UNIT: D1 correctness (only if D1 is kept). VERDICT: FAIL (Medium). 
REASON: a front-trimmed tail can forge a code. `lastLine` matches `^canonical: ...$` on the last line
(caller.go:203-207). If the last line is longer than the tail, the tail starts mid-line; a cut landing at "canonical: x"
inside a longer line (e.g. an exception text carrying input) matches and reports a code taken from arbitrary output,
breaking caller.go:200-201 ("a failure cannot reflect input ... arbitrary processor output"). Today such a line
overflows and fails with ErrLimit, so it is never parsed. The design's P3 mutant gestures at it but D1 does not specify
the rule.
EVIDENCE: caller.go:203-211; D1 text "keeps the last max bytes ... drops older bytes".
SCOPE: tailOutput must record whether the kept bytes start at a line boundary (dropped prefix ended with '\n'); when
not, lastLine must ignore the partial first line (no newline in the tail => no code). Same precedent: forkquery
worker readStderr skips an overlong line (audits/go_query_seam_20261008/review_q1d2_fix.md:34).

## F3 — UNIT: Facts accuracy (Q1). VERDICT: PASS with corrections (Low).
- stderr readers: only `lastLine(stderr.buf.Bytes())` at caller.go:120 — VERIFIED (grep boundedOutput/lastLine; other
  lastLine uses are unit tests caller_test.go:259, enrich_wire_test.go:30).
- runProcess callers (codegraph callers runProcess): Call caller.go:60, CallPlan plan.go:128, CallIndex index.go:198,
  CallEnrich enrich.go:146, CallVisualGraph visualgraph.go:165, CallAbstain abstain.go:121, reportProcess
  failure_test.go:35 — matches the design. Admission (admission_entry.go:173-184) only sets Supervise; reads no stderr.
- MaxStderrBytes other readers: `Limits.valid()` transport.go:122 (must stay > 0; with D1 it is the tail size, fine);
  test limits runner_test.go:42,:348, sidecar_test.go:108, plan_manual_test.go:42, visualgraph_test.go:108,
  enrich_test.go:99 (visioncanonical), validate_test.go:17, admit_integration_test.go:51.
- ErrLimit classification: forkrun/enrich_failure.go:378 -> CodeLimit stays reachable via request size
  (enrich.go:144) and stdout (caller.go:95/:111); enrich_test.go:128 ("output over the limit") is a synthetic ErrLimit
  and is unaffected. No other forkrun/forkeval branch on ErrLimit.
- Line refs: SidecarLimits sets MaxStderrBytes at forkrun/sidecar.go:55, not :57. Rebase prompt :1170-1174 has NO
  stderr-bound sentence to replace (it states only "code from stderr only"); CANONICAL.md has no stderr bound either.
  The bound is pinned only by the two tests and transport.go:114's field.
SCOPE: design text.

## F4 — UNIT: D1 safety (Q2). VERDICT: PASS with note (Low).
REASON: memory stays O(MaxStderrBytes) if the writer copies at most the last max bytes of each p (exec's copy goroutine
passes <= 32 KiB chunks, but the writer must not assume it). Runtime: every runProcess call is under
context.WithTimeout(ctx, limits.Timeout) (caller.go:84) and Limits.valid() requires Timeout > 0, so a stderr-flooding
child is bounded by the mode budget (plan 170 s ... visual graph 24 h 1 min, sidecar.go:42-48). Mapping change: a
flood that today ends as ErrLimit -> enrich CodeLimit (terminal, enrich_failure.go:378) would become either success or
DeadlineExceeded -> WaitInterrupted (retry, enrich_failure.go:383-385 default). Same class as a silent hang today; not
a new risk, but state it in the design.
SCOPE: design text.

## F5 — UNIT: Pin table (Q3). VERDICT: INCOMPLETE (Medium, only if D1 is kept).
Missing cells (writer-level unit tests, since process write chunking is not controllable): (a) last line longer than
the tail, cut lands on "canonical: x" -> no code / ErrProcess (mutant: drop the partial-line rule; F2); (b) the existing
failure_test.go:189 case (stderr = code line, tail = len-1) must become ErrProcess with no message, not ErrLimit and
not a code; (c) drop ending exactly at '\n' -> first kept line is whole and is the code (mutant: always discard the
first line); (d) single Write larger than max (mutant: keep head of p); (e) many small writes crossing the bound;
(f) stderr exactly max bytes, nothing dropped; (g) empty stderr on a nonzero exit -> ErrProcess. G11 (failure_test.go
comment :181-183, "a stream over its bound is that error") needs its stderr half restated. P5 has no mutant; acceptable
as liveness, but name what it guards (timeout wins over a never-ending stderr).
SCOPE: pin table.

## Verdict: REVISE — the premise (F1) is contradicted by canonical.py:498-504/534 and a probe; re-triage RC-103 before
any code. If the lead still wants D1, F2 and F5 are required changes.
Impact checked: codegraph callers runProcess (7); grep for MaxStderrBytes/boundedOutput/lastLine/ErrLimit/CodeLimit
(literals); sidecar entry and fd handling read in canonical.py; Command construction sites read.

## Codex gpt-6.2-sol (profile default) merge — output codex_r1.out, exit 0, tree untouched
- Codex #1 (High) = F1, same evidence (canonical.py fd-2 sink). Concur.
- Codex #2 (Medium) = F2, adds a concrete forgery: tail starting at "canonical: document_stale" inside
  "prefixcanonical: document_stale" sends enrichment down its abandoned-as-reparsed branch; and Limits.valid accepts a
  cap smaller than a code line (~220 B max), losing the code and its fork-failure.v1 message. Concur; add to F2/F5.
- Codex #3 (Low after verification, Codex said Medium) = new F6: design says a flood is "bounded by Admission", but
  callAbstain (forkrun/abstain.go ~:93) uses p.Command without admit (AbstainExport :53, AbstainAB :67), and the forkeval
  sidecar (forkeval/abstain/wire.go:123) has no Admission. Deadline still bounds it. SCOPE: design text only.
- Codex #4 (Medium) = F5; adds: P3 mutant does not reliably die; an append-only (unbounded) buffer passes P1/P2/P4/P5,
  so a retained-bytes assertion is required; CRLF and code-split-across-writes cells. Concur.
Final verdict unchanged: REVISE.
