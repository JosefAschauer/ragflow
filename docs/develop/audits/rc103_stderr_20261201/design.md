# RC-103: sidecar stderr overflow fails a good run. Design r0, 2026-12-01

Class A (register triage 2026-12-01). Lab-only Go defect.

## Facts (lead, read this session)

- `runProcess` (`internal/visioncanonical/caller.go:80-127`) captures the child's stderr in a `boundedOutput` with
  `max = limits.MaxStderrBytes` (`:96`). A write past the bound sets the shared `exceeded` flag, cancels the child and
  makes the call return `ErrLimit` (`:110-112`, `:223-228`), even when the child would have succeeded.
- Production limits set `MaxStderrBytes: 64 << 10` for every mode (`forkrun/sidecar.go:57`, `SidecarLimits`).
- Stderr has exactly one consumer: `lastLine` (`caller.go:205-211`) reads the **last** line for the boundary code
  (`canonical: <code>`) on a nonzero exit. Nothing else reads, logs or reports stderr (CANONICAL.md "Failure
  document"; rebase prompt `:1170`, pin `TestProcessFailureReportsOnlyABoundaryCode`).
- Callers of `runProcess` (codegraph): `Call` (canonical), `CallPlan`, `CallIndex`, `CallEnrich`, `CallVisualGraph`,
  `CallAbstain`, and the test helper `reportProcess`. Every mode shares the defect.
- Source of the flood: vendored `id2image` (`vision_sidecar/vendor/rag/utils/base64_image.py:211-212`) logs
  `logging.exception(e)` per failed image and returns `None`. The sidecar configures no logging handler
  (`grep basicConfig|StreamHandler` over `vision_sidecar/*.py`: none), so Python's last-resort handler writes
  WARNING and above to stderr. C extensions (onnxruntime, pdfium) can also write to fd 2.
- Pins of today's behaviour: `TestCallFailuresReturnNothing` mode `stderr` expects `ErrLimit` and a stop within 2 s
  (`caller_test.go:121-139`); `TestFailureDocumentYieldsToTheStreamBoundsAndTheContext` expects `ErrLimit` for stderr
  over its bound (`failure_test.go:189-191`).

## Options

- **D1 (recommended): stderr keeps its tail and never fails the call.** stderr becomes a writer that keeps the last
  `MaxStderrBytes` bytes (enough for the code line) and drops older bytes; it never sets `exceeded` and never cancels.
  stdout keeps its fail-fast bound unchanged. A child that floods stderr is still bounded by the mode's timeout and by
  Admission; it costs CPU, not memory, and cannot fail a good run.
  - Fixes every stderr source (Python logging, warnings, C libraries), not only `id2image`.
  - The code line is always the last line, so the tail always holds it.
  - Contract change: "stderr over its bound fails with `ErrLimit`" becomes "stderr is diagnostic; only its last line
    is read". The two pins above change accordingly.
- **D2: quiet the Python side.** Install a sidecar logging handler that writes one line per record without the
  traceback, or drop `logging.exception` in `id2image`. Does not cover C-library writes or other loggers; the
  64 KiB fail-fast stays a latent failure for any verbose run. A vendor edit is also a byte-drift change.

D1 is the structural fix: the defect is that a diagnostic channel shares a fail-fast resource bound with the result
channel.

## Change (D1)

- `caller.go`: a `tailOutput` writer for stderr (ring or trim-on-write, keeps the last `max` bytes, `Write` always
  returns `len(p), nil`). `runProcess` uses it for stderr; `boundedOutput` stays for stdout. `lastLine` reads the
  tail. `Limits.MaxStderrBytes` keeps its meaning as the tail size (doc comment updated in `transport.go:114`).
- No change to `forkrun`, the sidecar or the vendor tree.
- Rebase prompt: replace the stderr-bound sentence near `:1170` with the D1 contract.

## Pins (one per input cell; each with a killed mutant)

| Cell | Input | Expect | Mutant that must fail it |
|---|---|---|---|
| P1 | success exit, stderr 4× the bound | result returned, no error | restore fail-on-overflow |
| P2 | failure exit, stderr 4× the bound, last line a boundary code | `ProcessError` with that code | keep the head instead of the tail |
| P3 | failure exit, stderr ends mid-line after a code line, total > bound | code read as today (`lastLine` grammar unchanged) | trim to a byte count that cuts the last line |
| P4 | stdout over its bound | still `ErrLimit`, stops within 2 s | apply the tail writer to stdout |
| P5 | stderr flood, child never exits | mode timeout error, not `ErrLimit`; child reaped | — (liveness pin) |

The two existing pins are rewritten to P1/P4 shapes. Runs: `bash build.sh --test ./internal/visioncanonical/...` and
`./internal/ingestion/forkrun/...` via the lab test script.

## Runtime check after deploy

Ingest one fork PDF whose images fail to decode (or force `id2image` failures with an unreadable object id in a
throwaway dataset) and confirm the range completes; scan ingestor logs for `ErrLimit`.

## Outcome (2026-12-01): withdrawn, RC-103 re-triaged A → D

Sol design review r1 (`review_design_r1.md`, copied here) returned REVISE on F1: the premise is wrong. `canonical.py`
`main` (`:497-504`) dups fd 2 to `error_fd` and points fd 1 and fd 2 at `/dev/null` before any fork import; only the
`canonical: <code>` line is written to `error_fd` (`:534`). Fork logging, C-library writes and grandchildren never
reach the pipe, so the 64 KiB stderr bound cannot fail a good run. The lead read `canonical.py:490-552` and confirmed it.
No code change (no defect). F2-F6 would apply only to D1 and are moot.
