# RC-19 audit round 3: lab execution map (design v2, for review before any code)

Operator 2026-10-18 asked for another audit round after the round-2 cap. This round does not re-read the code. It
measures which `json.dumps` sites actually depend on the patch in the processes the lab runs.

v1 was rejected (`review_round3_r1.md`, 16 findings, all verified). This v2 supersedes it. The finding numbers in
brackets refer to that review.

## Hard facts (verified this session)
- **The patch.** `vendor/api/utils/api_utils.py:54` sets
  `requests.models.complexjson.dumps = functools.partial(json.dumps, cls=CustomJSONEncoder)`. There is no simplejson,
  so this replaces the stdlib `json.dumps` for every caller after the import.
- **Byte identity.** `CustomJSONEncoder` (`vendor/api/utils/json_encode.py:51-75`) overrides only `__init__` (it pops
  `with_type`) and `default()`. For native input, `json.dumps(x, cls=CustomJSONEncoder)` is byte-identical to stock.
  - A `default()` call that returns normally is the event where the patch changes behaviour.
  - A call that raises fails under stock `json.dumps` too, but the exception type can differ. Stock raises TypeError;
    NaT raises ValueError from strftime.
- **Explicit callers.** The only explicit-`cls` site is `json_encode.py:79` (`json_dumps`, called from
  `db_models.py:173,198` and `api_service.py:84`). `JSONEncoder.__init__` assigns `self.default = default` when
  `default=` is passed (`json/encoder.py:158`), so the 18 `default=` rows never reach the class attribute.
- **Execution reach.** The lab runs vendored Python only as sidecar subprocesses.
  - Ingestor container: chunk, index and plan run per task (`fork_document.go:89`, `forkrun/runner.go:235`).
  - API container pools started in `startServer` (`cmd/ragflow_server.go:1059-1075`):
    - query (`cmd/fork_retrieval.go:104-120`);
    - admit (`cmd/fork_admission.go:73`), reached only by re-parse (`document_reparse.go:54 admitGuarded`,
      `document_parse.go:190`);
    - validate (`:139`), reached by `POST /datasets`, `PUT /datasets/<id>` and `PATCH .../documents/<id>`
      (VALIDATE.md).
  - Nothing in the lab runs the Python API server, agent canvases, sandbox providers, Invoke, CodeExec, the rdbms
    connector or graphrag, and production is never instrumented. Those R/U/P3 classes stay classified by reading
    (audit v2 + M1-M3). This is a recorded gap.
- **Imports.** Every lab mode calls `lab_imports.activate()` before its vendor imports, and `VendorFinder` is first in
  `meta_path`.
  - `check_spec` and `vendor_tool.verify` check only `vendor/` bytes and spec origins. Neither sees a wrapped loader
    or a method swap made from a sidecar module.
  - There is no `CustomJSONEncoder` subclass and no captured `default`.
- **Sinks.**
  - `canonical.py` redirects fds 1 and 2 to /dev/null (`:401-404`), and Go reads the last stderr line as the failure
    code (`caller.go:91`).
  - The audit hook allows writes only under `/tmp` (`canonical_bootstrap.py:133-135`).
  - `/tmp` in the api and ingestor containers is a tmpfs (`docker/compose.go-app.yml:17-18`), so a container restart
    wipes it.
  - `isolate()` clears the environment (`:218`), so the gate cannot be an environment variable.
  - `/sidecar` is a read-only bind of the main checkout's `vision_sidecar`.
- **Process identity.**
  - Every bootstrap loader sets `sys.argv = ["canonical"]` (`canonical_bootstrap.py:304,411,466,499`), so argv does
    not identify the mode.
  - `SideEffectDenied` is a `BaseException`, and the SIGALRM deadline handler raises it (`canonical.py:35`,
    `canonical_bootstrap.py:214-217`).
- **Host interpreter.** The host Python is 3.10.12 without peewee, so `api_utils` cannot be imported there.
  `isolate()` refuses any interpreter other than `/lab-python` (`:182-183`).
- **Chunk ids.** Chunk ids are `xxh64(content_with_weight + doc_id)` (`vendor/rag/svr/task_executor.py:2108`), so a
  re-parse of the same document gives comparable ids.
- **Prior artefacts.** rows.json (375 sites), jrows.json and the scripts are in this session's scratchpad
  `rc19_prev/`. They are committed with the deliverable.

## Detector (`vision_sidecar/rc19_detector.py`, a sidecar-owned module) [16b]
- **Install.** `lab_imports.VendorFinder` imports `rc19_detector` only if `/tmp/rc19_detector.on` exists when
  `api.utils.json_encode` is loaded. After that module executes, it replaces `CustomJSONEncoder.default` with the
  wrapper. Nothing is pre-imported, so the import order is unchanged. No vendor file changes, so there is no
  manifest churn.
- **Header [6].** On install, the process writes an "armed" record: pid, start time, workload id (read from the
  sentinel file's content) and mode.
  - The mode is recorded at `isolate(mode)` time into a detector-owned module global [2].
  - For chunk, index and plan, the mode is the canonical.py schema dispatch.
  - At exit (atexit), the process writes a status record with its counts and dropped writes.
- **Wrapper.**
  - It calls the original `default(obj)` with `self`, so `with_type` keeps working.
  - It uses `sys._getframe` only, never `inspect` or `linecache` [Q2].
  - On return it appends one JSONL record per (site, type, outcome) per process. A single `O_APPEND` `os.write` per
    record keeps threads safe.
  - It returns the original result. A raising call is recorded with `raised=<type>` and re-raised.
  - Values are never logged.
- **Record fields.**
  - `site` [1][7]: the frame that called the `json.dumps` reached through `json/__init__.py`. It may be a vendor
    frame, a sidecar frame, a test frame or a third-party frame, and it is recorded with file, line and `f_lasti`;
    two calls share `generator.py:1443` [16a].
  - `explicit`: whether the call came through `json_encode.py:79 json_dumps`, an explicit-cls call that does not
    depend on the patch [1].
  - `caller`: the first vendor-root or sidecar frame above the site.
  - `library`: the first third-party frame and its package (for example `requests/models.py:510 prepare_body`) [7].
  - `type`, `outcome` (`ok` or `raised:<type>`), the result's JSON type, `mode` and `workload`.
- **Swallow [11].** Only `except OSError` around the write, counted as a drop. Never `BaseException` or a bare
  `except`, so deadlines and audit denials still propagate.
- **Sink.** `/tmp/rc19_detector/<pid>.jsonl` in the container that ran the process.

## Epochs and handling [4][8][15]
The detector lands on the main checkout as one commit and is reverted by a second. Preconditions: no ingestion task
RUNNING (CLAUDE.md), no q1e window open, and `vision_sidecar` otherwise unchanged.

| epoch | action | counted when |
|---|---|---|
| E0 land | commit the detector. Post-deploy smoke: one retrieval per test dataset, then a scan of the api and ingestor logs for `byte drift\|traceback\|panic` | smoke passes, no records (no sentinel) |
| E1 on | write the sentinel (content = workload id) in **both** api and ingestor containers; kill every query, admit and validate worker; confirm new pids via `docker exec … ps` | each new pid has an armed header |
| E2 off | remove both sentinels and kill the pool workers again, confirming new pids. Harvest both containers' `/tmp/rc19_detector/*.jsonl` (`docker exec … cat`) into the round's evidence dir **before** any restart | new pids write nothing |
| E3 revert | revert commit, kill pool workers, then the smoke and log scan again | smoke passes |

Restarting a container is never used to arm or disarm workers: it wipes `/tmp` [8].

## Workloads [3][9][10][14]
| id | process | how it runs | what it may prove |
|---|---|---|---|
| W1 | lab unittest suite under `/lab-python` | the README "Lab-runtime test suite" command, with `-v <worktree>/vision_sidecar:/sidecar:ro` added after `--volumes-from`, a writable host bind for `/tmp/rc19_detector`, and an `sh -c` entrypoint that writes the sentinel; a worktree-only marker file is asserted present. Main is untouched | C0, C1, and "reachable under test input" only [12] |
| W3 | live, in E1 | one throwaway dataset with one file per lab-admitted format, including xlsx and csv with fully populated date columns plus one file with an empty date cell (NaT, RC-20: expected to fail). Triggers: dataset POST (validate), dataset PUT config change (validate), the ingest (chunk/index/plan), document PATCH (validate), and a re-parse of every W3 document (admit, then chunk/index) | lab-class evidence |
| W4 | live, in E1 | one retrieval per lab test dataset plus the W3 dataset (query) | lab-class evidence |
| P | probe, in the lab image like W1 | `rv_probe2.py` extended to chunk, index, plan, query and admit (load api_utils) and validate (expected not to): whether api_utils loads, the module that first triggers it, and bound-by-value `dumps` copies | per-mode import facts (replaces audit v2 §6 round-1 claims) |

There is no host workload. Host tests cannot import `api_utils` [3]. The host unittest run stays the regular
verification baseline and makes no claim about fork imports.

## Controls
- **C0 (W1, before any count).** With the sentinel present, a test asserts records with the expected `site`,
  `explicit` and `library`:
  - (a) `json.dumps({"d": date})` after the `api_utils` import: site = the test line, explicit false.
  - (b) `json_dumps({"d": date})`: explicit true [1].
  - (c) `requests.Request("POST", "http://x/", json={"d": date}).prepare()`: library `requests`, caller = the test
    frame [7].
  - (d) A `default=` call: no record [13].
  - Without the sentinel, (a)-(c) write nothing.
- **C1 neutrality (unit, W1).**
  - Over a value corpus (native, datetime, date, timedelta, set, Enum, type, BaseType, NaT), `json.dumps(v)` with
    the wrapper installed gives the same bytes, or the same exception type, as without it.
  - A forced `OSError` in the sink is counted, not raised.
  - A `SideEffectDenied` raised inside the write propagates.
- **C1 live [10].** The W3 re-parse runs twice, once in E2 (detector off) and once in E1 (on). Pass: equal chunk id
  sets and equal document status per document.

## Claims and what proves each
1. **The instrument is valid.** C0 (a)-(d) pass, and C1 unit and live pass. Every W3/W4 process has an armed header
   and zero drops. A process with no header or with drops is "unknown", never "never fired" [6].
2. **Lab dependency (W3/W4 records only; W1 records only label "reachable under test input" [12]).**
   - An `ok` record with explicit false and a vendor site is a site whose lab behaviour depends on the patch. If
     rows.json has it as S, U or P3, that is a misclassification and is corrected.
   - An `ok` record with `library` set is a library-mediated dependency (the `json=` family or the httpx2/curl_cffi
     partials), keyed to `caller` [7].
   - An `ok` record with a sidecar site enters the sidecar-serializer list (audit v2 §1). Test-file sites never do.
   - Explicit-true records are D by construction.
   - A site with both `ok` and `raised` records in one process (date converted, then NaT) is listed as the
     pre-existing NaT case. It is not R on that evidence alone [Q2/claim 4].
3. **No observed dependency, narrowed [5][13].** A site with no W3/W4 record has no observed dependency for the
   listed (workload, input) pairs only.
   - The 18 `default=` rows and the explicit-cls row are excluded; they are D by reading.
   - Run R, the oracle runs and the M4 harnesses are not W3/W4. The two that load `api_utils` in-process,
     `q1e_fq20_recompute.py:24-29,68` and `oracle_run` (via `oracle_common.py:121`), stay **unmeasured** (listed by
     name). The other M4 harnesses are listed as executed, excluded or unmeasured in audit_v3. The difference
     declaration review r2 asked for (risk 6) is therefore "the fired sites, plus everything unmeasured", not "only
     the fired sites".
4. **Raised records** are pre-existing failures (NaT, RC-20). Only the exception type depends on the patch, and with
   it whether the enclosing `except` (rows.json `tries`) catches the call. They are listed, not counted as R.
5. **Probe P** gives the per-mode import facts.

## Deliverable
- `audit_v3.md`: the fired-site table by workload, the per-mode probe table, corrections, and the unmeasured list.
- `rows.json` with `class` (v2 + M1-M3 + round-3 corrections) and per-workload `fired` columns.
- The regenerated S list and the harvested raw JSONL.
- Then the fix design goes to its own review. Outline: delete the patch; add `cls=CustomJSONEncoder` at the R and U
  sites; send `json=` bodies as explicit `data=json.dumps(..., cls=…)`; add a pin that the stdlib stays untouched.

## Gaps that stay open by construction
- The production-only R/U classes. The register entry recommends this detector as a production pre-rollout step for
  the session that ports the fix.
- The API-server import order, and the M3 runtime question (set_obj).
- `vendor/test` (105 calls): W1 states which of them it executed.
