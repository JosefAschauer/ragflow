# RC-19 audit round 3 — lab execution map (design, for review before any code)

Operator 2026-10-18: another audit round after the round-2 cap. This round does not re-read the code. It measures
which `json.dumps` sites actually rely on the patch in the processes the lab runs.

## Hard facts (verified this session)
- Patch: `vendor/api/utils/api_utils.py:54` sets `requests.models.complexjson.dumps = functools.partial(json.dumps,
  cls=CustomJSONEncoder)`. There is no simplejson, so this is the stdlib `json.dumps` for every caller after import.
- `CustomJSONEncoder` (`vendor/api/utils/json_encode.py:51-75`) overrides only `__init__` (pops `with_type`) and
  `default()`. It does not touch `encode` or `iterencode`. So for native input, `json.dumps(x, cls=CustomJSONEncoder)`
  is byte-identical to stock `json.dumps`. A firing of `default()` that returns without raising is therefore the
  exact event where the patch changes behaviour. A firing that raises fails under stock `json.dumps` too, but the
  exception type can differ: stock raises TypeError, and `CustomJSONEncoder.default` on NaT raises ValueError
  (strftime). That matters at P3 sites that catch only TypeError.
- Execution reach. The lab runs the vendored Python only as sidecar subprocesses:
  - `canonical.py`: chunk, index and plan modes, spawned per task (`internal/ingestion/service/fork_document.go:89`).
  - Persistent worker pools started with the API container: `canonical_query.py` (`cmd/fork_retrieval.go:104-120`),
    `canonical_admit.py` and `canonical_validate.py` (`cmd/fork_admission.go:73,139`).
  - The lab app containers (`ragflow-go-app-{api,admin,ingestor}-1`) are Go. No lab process runs the Python API
    server, agent canvases, sandbox providers, Invoke, CodeExec, the rdbms connector or graphrag. Their R/U/P3 classes
    (audit v2 + M1-M3) cannot be settled in the lab, and production is never instrumented. Those sites stay
    classified by reading. That is a recorded gap, and the register's production fix carries it.
- All vendor imports go through `VendorFinder`, which `lab_imports.activate()` installs (every bootstrap loader,
  `canonical_validate.py:234`, and the harness loaders: `gen_retrieval_goldens.py:609`, `oracle_common.py:121`,
  `q1e_prod_retrieval.py:908`, `sv_vector_oracle.py:153`).
- Sinks:
  - `canonical.py main()` points fds 1 and 2 at /dev/null during the run (`canonical.py:401-404`). Go reads the last
    stderr line as the failure code (`internal/visioncanonical/caller.go:91`). Stderr is therefore not a sink.
  - The audit hook allows writes only under `/tmp` (`canonical_bootstrap.py:133-135`). `/sidecar` is a read-only bind
    of the main checkout's `vision_sidecar`. The detector sink is therefore `/tmp` inside the container that runs the
    process, read back with `docker exec … cat` (lab containers, in scope).
- Query, admit and validate workers load their code at worker start. Live detector code reaches them only after a
  worker restart (API container restart, or killing the worker so the pool replaces it). Chunk, index and plan
  processes pick it up on the next spawn.
- Previous session artefacts (rows.json 375 sites, jrows.json 62, closure/sites/rv_probe2 scripts) are copied to this
  session's scratchpad `rc19_prev/`. They are committed with the round-3 deliverable.

## States and variants
| id | process | how it runs | detector |
|---|---|---|---|
| W1 | lab unittest suite | the README "Lab-runtime test suite" `docker run`, but `/sidecar` mounted from the round-3 worktree (main untouched) | on (sentinel in the run's tmpfs) |
| W2 | host unittest discover | `cd <worktree>/vision_sidecar && python3 -B -m unittest discover -p 'test_*.py'` | on (env/sentinel under the worktree's /tmp path) |
| W3 | chunk, index, plan, admit, validate (live) | one throwaway dataset ingest, one file per lab-admitted format. Includes an xlsx and a csv with fully populated date columns, plus an empty date cell (NaT, RC-20) | on |
| W4 | query (live) | one retrieval per lab test dataset (the post-deploy smoke) plus the W3 dataset | on |
| C0 | control | a unit test in the round-3 change: with the detector on, `json.dumps({"d": date(2026,1,1)})` after `api_utils` import logs exactly one record naming the test file:line. With the detector off it logs nothing. Run in W1 and W2 before any workload counts | — |
| C1 | neutrality | Unit pin: over a value corpus (native, datetime, date, timedelta, set, Enum, type, BaseType, NaT), `json.dumps(v)` with the wrapper installed returns the same bytes, or raises the same exception type, as without it. Live: W3/W4 with the sentinel absent write no records. Live outputs are not byte-compared, because chunk ids and timestamps vary per run | off |

W3/W4 need the detector live in the main checkout, so it lands on main as a sentinel-gated commit. It is inert
without the sentinel file `/tmp/rc19_detector.on` in the container, and it is reverted by a second commit after the
measurement. Precondition: no ingestion task RUNNING (CLAUDE.md) and no q1e window open. Not run in a q1e window:
the window requires `vision_sidecar` unchanged.

## Detector
- Placement: `lab_imports.py`, sidecar-owned. `VendorFinder` wraps the loader for exactly `api.utils.json_encode`.
  After the module executes, if the sentinel exists, `CustomJSONEncoder.default` is replaced by a wrapper. No vendor
  file changes, so there is no manifest `lab_change` and no `vendor_tool verify` churn. Import order is unchanged,
  because nothing is pre-imported.
- Wrapper:
  - Call the original `default(obj)`.
  - On return, append one JSONL record to `/tmp/rc19_detector/<pid>.jsonl` with: mode (`sys.argv[0]` basename),
    `type(obj)` qualname, the result's JSON type, and the first stack frame outside `json/` and
    `api/utils/json_encode.py` (file relative to vendor or the sidecar root, line, function), plus the next two frames.
  - Return the original result unchanged. A raising call is logged with `raised=<type>` and re-raised.
  - The wrapper never logs values. It writes at most one record per (site, type) per process.
- Effect: byte-neutral, because the result is passed through. Logging failures are swallowed inside the wrapper only
  (an OSError writing /tmp must not change the observed process). This swallow is the one exception, and it is
  stated in the code.
- The import-order probe: `rv_probe2.py` is extended to every mode that loads `api_utils` (chunk, index, plan, query,
  admit), and to validate (expected not to load it). It runs in the lab image like W1. Output: per mode, whether
  `api_utils` loads, which module first triggers it, and the bound-by-value `dumps` copies (httpx ORIG,
  httpx2/curl_cffi PATCHED).

## Claims each number proves
1. C0 fires, the C1 pin holds and live C1 is silent: the instrument works and is neutral. Without this, an empty log proves
   nothing.
2. Each fired (site, type) with `raised` absent is a site whose lab behaviour depends on the patch. Rules:
   - The site's `rows.json` `kw` has neither `cls` nor `default`: confirms R. If the site was classed S/U/P3, it is a
     misclassification and is corrected in rows.json.
   - Fired from a `json=` request body: the json= family.
   - Fired from a non-vendor frame (sidecar or harness): it enters the sidecar serializer list (audit v2 §1).
3. A site that never fired under W1-W4 has no observed lab dependency. That covers the executed paths only, not the
   site in general. This is the oracle-vs-lab difference declaration for review r2 risk 6: after the fix, the only
   expected lab-vs-oracle differences are the fired sites.
4. A raising call is a pre-existing failure (for example NaT, RC-20). Only its exception type depends on the patch.
   It is listed with the enclosing `except` clause from rows.json `tries`, not counted as R.
5. The probe output replaces the round-1 import-order claims (audit v2 §6) with per-mode facts.

## Deliverable
`audit_v3.md` (fired-site table, per-mode probe table, corrections), `rows.json` with `class` (v2 + M1-M3 + round-3
corrections) and `fired` columns per workload, the regenerated S list, and the raw JSONL records. Then the design of
the fix (outline: delete the patch; `cls=CustomJSONEncoder` at R and U sites; explicit
`data=json.dumps(..., cls=…)` for `json=` bodies; a pin that the stdlib stays untouched) goes to its own review.

## Out of scope / gaps
- Production paths (API server, agents, sandbox, connectors, graphrag): read-only classification only. The register
  entry recommends this detector as a pre-rollout step in production for the session that ports the fix.
- `vendor/test` (105 calls): runs only if W1/W2 run them; state which.
