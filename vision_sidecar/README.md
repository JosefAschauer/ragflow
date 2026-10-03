# Contained Python vision source for isolated lab trials

This contains a bounded canonical computation stage, not a deployed sidecar or
an accepted parity result. See [CANONICAL.md](CANONICAL.md) for the transport.
The unchanged authoritative fork is copied into `vendor/`; the repository's
root Python packages and production checkout are not runtime dependencies.
Do not run `vendor/rag/svr/task_executor.py` as a service or import the legacy
server entrypoints. `canonical.py` is the single-request stdin/stdout computation
entrypoint. It imports the unchanged vendored executor and runs the fork
worker's default path (`TE_RUN_MODE` "0"): the refactored
`ChunkService(TaskContext).build_chunks`, constructed as
`TaskManager.run_refactored_task` does and stopped at the chunk set. That path
applies the dataset Element-grouping config before parsing; the original
`task_executor.build_chunks` does not and is not used. It returns complete
original chunks and actual encoded storage-put bytes. It never imports tests or the capture harness. Go owns
authorization, cancellation, result validation and durable application.
Durable application, query streams, history and rf-chat remain acceptance gates.

Each real `ChunkService.build_chunks` call runs inside the original fork's
`recording_context_manager(NullRecordingContext())`, matching normal worker
task setup without allocating recording blobs. The original manager restores
the previous coroutine context on success or failure; the no-op context does
not mutate chunks or captured objects.

## Canonical stage invocation

The main agent must launch `/lab-python/bin/python -B /sidecar/canonical.py`
with exactly one UTF-8 JSON request on stdin and EOF. Successful stdout is one
complete result; failure exits nonzero with empty stdout and a sanitized stderr
code. Fork/native logs are suppressed at file-descriptor level. Do not use
`-I`: adjacent bootstrap helpers must resolve from `/sidecar`. Use a clean parent
environment; the processor also clears variables before fork imports. No
executable, environment or resource path comes from request data.

Required read-only mounts: `/sidecar`, `/lab-python`, `/lab-assets`. Interpreter:
Python **3.13.11**, relocated to `/lab-python`, with packages matching reviewed
production-585 metadata. Use the pinned cached image and SSD `.runtime/vision`
provisioning; never install or upgrade dependencies automatically. Assets need
original DeepDOC models, tokenizer dictionaries/tiktoken resources and NLTK
data in their original relative paths. Assets must contain no service config
or credentials. Bootstrap writes its own inert ORM configuration under `/tmp`
and denies SQL before fork imports. No parser or missing dependency is stubbed;
missing imports emit `missing_dependency:<module>`.
Other runtime failures emit `runtime_failure:<exception-class>:<module>` using
only validated names from the exception type and deepest traceback frame, never
exception messages, paths, source lines, locals or configuration.

The venv's pinned interpreter stdlib is read-allowed only under
`/root/.local/share/uv/python/cpython-3.13.11-linux-x86_64-gnu/lib/python3.13`.
The exact sibling `lib/python313.zip` is also read-allowed for import metadata
probing, including when that default sys.path archive is absent. No neighboring
archive or other file in `lib` is admitted.
This image-owned tree and archive remain read-only; their parents, other interpreter versions
and all other `/root` paths remain denied. Resolved symlink escapes are denied.
The exact image-owned public MIME registry `/etc/mime.types` is read-allowed
for `mimetypes.init()` during openpyxl import. Writes remain denied; this grants
no access to the `/etc` directory or neighboring files.
The actual copied `common/config_utils.py` consumes `RAGFLOW_CONFIG`; its
configuration rewrite and `.lock` housekeeping therefore stay in the temporary
configuration directory. No configuration-loader replacement is needed.
Before fork imports, bootstrap sets `socket.has_ipv6=False` for this networkless
compute process. This prevents urllib3's import-time IPv6 bind self-test; actual
bind, connect and address-resolution audit denials remain unchanged and raise
`BaseException` so dependency exception handlers cannot swallow them.

The synchronous dependency phase imports the real `rag.svr.task_executor`, then
initializes local native capabilities with public `threadpoolctl.threadpool_info()`
before returning the executor. This metadata discovery initializes threadpoolctl's
libc cache without parser or ML computation; subsequent strict calls can still
inspect newly loaded libraries. Initialization failure propagates and fails closed;
no cache, library lookup, or metadata result is replaced.
This import plus capability initialization uses a scoped subprocess
capability-denial phase. Process creation is still denied
before creation, with `PermissionError` (an `OSError`) so ancillary stdlib
hardware/library/thread-name probes can take their normal unavailable-capability
fallback. The reported runtime audit traces were `platform.py:905`
`from_subprocess` attempting `uname -p`, reached from
`azure/identity/_internal/user_agent.py:9`, and
`ctypes.util._findSoname_ldconfig` attempting `ldconfig`, reached from
`trio/_core/_thread_cache.py:53`. These import probes are not evidence computation.
DeepDOC's lazy KMeans capability probe also reaches `ctypes.util.find_library('c')`
through threadpoolctl; eager metadata initialization lets the real library take
its normal unavailable-subprocess fallback before strict computation begins.
The phase ends in `finally` on import or initialization success or failure, before adapter wiring,
task dispatch, `build_chunks`, or result serialization. Every process-creation
audit event during computation raises non-swallowable `SideEffectDenied`;
network, DB, file and other guard policies are unchanged. No command is allowed
to execute in either phase, and no algorithm or dependency is substituted.

Read-only resource provisioning must include Infinity's `huqie.txt.trie` and
the SHA-1-URL-named cl100k tiktoken cache at the asset root. The actual tokenizer
builds a missing trie beside its dictionary, and `common/token_utils.py` copies
a bundled BPE file into a missing cache at import. Neither write is permitted
to read-only resources. Runtime provisioning belongs to the main agent; these
cache prerequisites must be checked in the real executor acceptance run.

Use reviewed container isolation: `--network none`, `--read-only`,
`--cap-drop ALL`, `--security-opt no-new-privileges`, bounded CPU/memory/PIDs and
a bounded writable `/tmp` tmpfs. Mount no production checkout, socket, home,
credentials, service config or existing store snapshot. No `/capture` or results
mount is needed: the parent pipes original bytes in and receives the result.
Parent timeout/cancellation must kill and reap the job and reject partial output.

Initial admission is `naive`/`general` PDF with `layout_recognize=DeepDOC` and
local resources. Original document/KB parser settings remain intact, including
vision settings. Auto keyword/question/metadata generation, tagging, other
parsers and parser models fail explicitly; their implementations remain
vendored and their acceptance gates remain open. This computes canonical
chunks; separate vision embeddings/fusion are still a gate. Fork wall-clock
fields are preserved without freezing time.

The fork's outline write (`chunk_builder.extract_outline`: lock, read,
`update_metadata_to`, update) is captured by `MetadataCapture`, bound on
`chunk_builder.DocMetadataService`: the read returns an empty base, so the
fork's own merge yields exactly the delta, returned as the result's
`document_metadata`. Go merges it against stored metadata under its lock. Any
other metadata method, a foreign document or a second write fails closed. The
fork's DeepDOC naive path never sets `pdf_parser.outlines` (`naive.Pdf.__call__`
runs `__images__` only), so DeepDOC documents carry no outline in the fork
either; outlines come from Docling and the other external-layout parsers.

Rows from a non-empty effective `children_delimiter` (`mom`/`mom_with_weight`)
fail closed with `delimiter_child`: the fork builds their hidden parent rows
after parsing, which is not ported. Grouping clears that delimiter for PDFs.

Fail-closed bounds: 24 MiB JSON input, 16 MiB source, depth 64, 10,000 chunks,
2,048 objects totaling 32 MiB, 64 MiB JSON output, 150 CPU seconds, 180 wall
seconds, 16 GiB address space, 64 MiB per temporary file, and no core dumps.
Container limits supply the physical-memory/PID budget. Identical repeated puts
are accepted; conflicts, foreign scope and missing image objects are rejected.
No data is truncated to fit limits.
Every chunk must carry string `content_with_weight`; missing, null and other
types are rejected. Empty strings are preserved, as are absent optional fields
such as geometry: validation never synthesizes content or positions.

Offline boundary checks (fake build exists **only** in unit tests):

```sh
rtk proxy /home/jo/.venv/bin/python -B -m pytest -q -o cache_dir=/tmp/go-canonical-pytest-cache vision_sidecar/test_canonical.py vision_sidecar/test_vendor.py
rtk proxy pyright --project vision_sidecar/pyrightconfig.lab.json
rtk proxy python3 -B vision_sidecar/vendor_tool.py verify
```

Observed by the main agent: 26 canonical boundary/configuration tests and 9
vendor tests passed under host Python 3.12.12; lab Pyright reported zero errors/warnings.
These include the real configuration loader, runtime stdlib read/write/neighbor
checks, symlink denial, sanitized failure diagnostics, phase restoration after
import or native initialization failure, real public threadpoolctl discovery
when available on the host and repeated metadata inspection under strict denial,
original no-op recording context and restoration after successful/failed builds,
real subprocess creation denial, stdlib probe fallbacks, and strict computation
denial through an exception-catching unit build double.

The main agent additionally observed the actual Go caller → Python entrypoint →
unchanged executor/parser round trip pass in 41.61s in the pinned isolated image.
All canonical field values/presence matched the recorded fork fixture except
natural creation timestamps, which were retained. The actual 10,064-byte JPEG
object matched the historical fork object's digest exactly. This accepted run
used no test bootstrap, diagnostic observer, model calls or datastore writes.
See the [audit, failures, request/result and checks](../docs/develop/audits/go_canonical_transport_2026-10-02.md).
This establishes only the bounded computation/transport gate; it does not certify
full parser coverage, persistence, downstream vision, UI or rf-chat parity.

## Source and reproducibility

`manifest.json` is the explicit file allowlist and SHA-256/size inventory. It
records authoritative source HEAD and whether each selected working file differs
from HEAD; hashes are of selected code/public resources, never credentials.
The copy is conservative: complete tracked Python packages under `rag`, `deepdoc`,
`api`, `common`, `agent`, `memory` and `admin`, their selected unit tests, all
tracked prompt Markdown, static symbol dictionaries and three script dependencies
of copied tests. This preserves fusion, model/settings resolution, reranking,
grounding, citation attribution, references and follow-up implementations rather
than copying only files named `vision`. The standalone nested sandbox server and
its tests are excluded because they have a separate top-level package namespace.
The original Apache license and source notices are retained byte for byte.

The tool never imports the fork. It considers only tracked files, rejects all
links (even links within the subtree), excludes other configs/environment/data,
and reviews dependency URLs and the public model catalog for sensitive fields.
It reports static local imports missing from the source, external import roots,
and dynamic import sites. AST inventory cannot prove dynamic resolution,
symbol exports, native dependencies, runtime resources or behavioral parity.
The copied tests have not all been run; fixture data outside the allowlist is
not copied. Review those prerequisites before running any copied suite.

From the repository root, without installing dependencies:

```sh
rtk proxy python3 -B vision_sidecar/vendor_tool.py verify
rtk proxy python3 -B vision_sidecar/lab_imports.py
rtk proxy python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v
rtk proxy python3 -B -m unittest discover -s spikes/visioncontract/capture -p test_python_oracle_trial.py -v
rtk proxy pyright --project vision_sidecar/pyrightconfig.json
```

To reconstruct this exact copy in a **fresh checkout with no vendor directory**,
first audit a read-only source snapshot. Supply a fresh audit output filename;
audit and copy refuse overwriting their outputs:

```sh
rtk proxy python3 -B vision_sidecar/vendor_tool.py audit --source /path/to/reviewed-source --manifest /tmp/reviewed-vision-manifest.json
```

Compare that candidate manifest with the checked-in manifest and review its
file allowlist/dependency gaps. Then reconstruct using the checked-in manifest:

```sh
rtk proxy python3 -B vision_sidecar/vendor_tool.py copy --source /path/to/reviewed-source
```

Copy refuses changed source HEAD, selected-file hashes, dirty flags or dependency
inventory. Verify refuses missing/extra files, byte drift, links or changed static
dependency inventory. `verified=true` means source integrity only;
`static_dependency_complete=false` explicitly records the current source gaps.

## Import boundary

`lab_imports.activate()` verifies the copy, rejects preloaded foreign fork
modules, and installs a finder that resolves fork packages only inside `vendor`.
The origins command actually imports only the inert `api` and `rag` initializers;
it resolves leaf file origins without importing their stateful parents. It does
not assert full executor/query import readiness. Third-party libraries and
standard library files belong to the separately provisioned interpreter.

The capture harness now requires read-only mounts `/sidecar`, `/lab-python`,
`/lab-assets`, and `/capture`. It imports code from `/sidecar/vendor`, never
`/oracle`. `/lab-assets` contains separately provisioned models, tokenizer/NLTK
data and public catalog/dictionaries; `RAG_PROJECT_BASE` points there solely for
resource discovery. Assets must not contain production config or credentials.
No model binaries are committed. Preserve relative `rag/res/deepdoc` paths and
the public `conf/llm_factories.json` resource there. The disposable SQL config is
created only under `/tmp`; inherited environment is cleared and SQL/network
guards remain active. No source asset or environment may be downloaded by this
harness. A compatible existing Python 3.13 environment/native renderer image
must be separately provisioned and reviewed.

## Reviewed container command for the main agent

The user's storage requirement places this source and independent isolated
runtime dependencies/resources on SSD. Runtime provisioning belongs under
ignored `ragflow_go/.runtime/vision`; it is not committed or a production mount.
The main agent reports provisioning `/lab-python` from an independent cached
Python 3.13.11 image and privately copied packages/assets. The public WordNet
copy came from that cached image because the source copy was unreadable, so
identical WordNet baseline behavior is unproven. The implementation worker did
not modify these runtime directories or verify a container result. The main
agent's reviewed launch script is `/tmp/run-vision-copy-trial-20261002.sh`.

Offline validation: 9 vendor tests and 3 harness fixture tests passed, along
with 6 surrounding schema and 9 prototype tests. All 1,231 selected files match
the current authoritative source manifest. Host Pyright still fails on missing
`numpy` and `pdfplumber`, with a `peewee` source warning; local-code diagnostics
are clear. This does not certify the privately provisioned runtime environment.

The advisor subsequently ran both actual computation paths successfully using
only the isolated SSD runtime; canonical rows still differ, so parity is not
accepted. See [the observed trial and infrastructure hold](../docs/develop/audits/go_lab_2026-10-02.md).
After provisioning `.runtime/vision/site-packages`, use
`pyright --project vision_sidecar/pyrightconfig.lab.json` to resolve those copied
third-party dependencies without referring to the production environment.

No container was run by the implementation worker. The following is the intended
command **after** reviewing this code and preparing nonproduction inputs. Set
`LAB_IMAGE` to an approved existing image and `LAB_PYTHON`, `LAB_ASSETS`,
`LAB_CAPTURE`, `LAB_RESULTS` to reviewed, absolute, isolated paths. The interpreter
must work relocated at `/lab-python`; its `.pth` files must not refer to a source
checkout or credential mounts. `LAB_RESULTS` must be fresh and writable.

```sh
rtk proxy timeout 180 docker run --rm --network none --read-only \
  --cpus 2 --memory 4g --pids-limit 128 --cap-drop ALL \
  --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,nodev,size=1g \
  --mount type=bind,src=/home/jo/rf/ragflow_go/vision_sidecar,dst=/sidecar,readonly \
  --mount type=bind,src="$LAB_PYTHON",dst=/lab-python,readonly \
  --mount type=bind,src="$LAB_ASSETS",dst=/lab-assets,readonly \
  --mount type=bind,src="$LAB_CAPTURE",dst=/capture,readonly \
  --mount type=bind,src="$LAB_RESULTS",dst=/output \
  --mount type=bind,src=/home/jo/rf/ragflow_go/spikes/visioncontract/capture/python_oracle_trial.py,dst=/trial.py,readonly \
  --entrypoint /lab-python/bin/python "$LAB_IMAGE" -B /trial.py \
  --allow-isolated-oracle-trial --trial-b --language English --chunk-tokens 128 \
  --output-name python-vendor-trial.json
```

`/capture` must contain the existing `mixed_pdf.json` and same `seam-mixed.pdf`.
Do not mount the production checkout, host sockets, home directory, credentials,
service config, or production endpoints. Input bounds, 150-second alarm, network
audit and Peewee deny functions are unchanged. Inspect Trial A **and** Trial B
statuses, because a partial B can accompany exit 0. The exact model fixture
returns `(False, None)` only for `TenantModelService.get_by_id("DeepDOC")`, letting
the real composite-name resolver raise its documented `LookupError` and the
real naive parser dispatch continue. All other lookups fail. It restores the
original/inherited method after the parser attempt. Embeddings remain the
deterministic 8-dimensional toy fixture; canonical parsing is not replaced.

Critical next gate: execute the guarded vendored trial and obtain actual Trial B
canonical chunks; then compare matched settings, every canonical field, pixels,
objects and ownership. Persistence/readback and downstream retrieval/citation/
rf-chat parity are separate required gates.
