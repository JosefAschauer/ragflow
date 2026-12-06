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
complete result; failure exits nonzero with a sanitized stderr code and a stdout
that is empty or, for a canonical or index failure after a negative progress,
the `fork-failure.v1` failure document (CANONICAL.md). Fork/native logs are suppressed at file-descriptor level. Do not use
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
exception messages, paths, source lines, locals or configuration. That rule is
the stderr code's. The failure document carries the fork's own progress text,
which can include exception text, as production's task log shows it; Go reads
no code from it.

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

Process creation is allowed and recorded (operator decision 2026-10-03). The
audit hook records each program the Python process starts directly, as named
in its arguments (`/usr/bin/tesseract` for Docling OCR, `ldconfig`/`uname`/
`fc-list` capability probes from dependencies), in the result's `executed`
inventory; programs those children start are not seen. For the Python process,
network, writes outside `/tmp`, reads outside the admitted roots and
SQL/Redis/object-store access remain non-swallowable `SideEffectDenied`. Child
processes are not subject to the hook: the container alone bounds them
(network none, read-only root/sources/resources, no capabilities,
`no-new-privileges`, a PID limit). Writable places are tmpfs `/tmp` and, in the
Go-caller acceptance runner only, the trial directory. The Go helper reads its
trusted configuration and request before starting the processor and creates
the result file exclusively after validation, so a child changing or
pre-creating trial files makes the run fail rather than pass. No algorithm or
dependency is substituted.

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

Admission is `naive`/`general` PDF with `layout_recognize` `DeepDOC` or
`Docling` and local resources. Docling reads its layout/TableFormer weights
read-only from the lab Hugging Face cache mounted at `/lab-hf` (offline),
provisioned at the same revisions production caches (`main` →
`8f39ad3c…`, `v2.3.0` → `fc0f2d45…`, all files hash-identical). Its working
copy goes to `DOCLING_OUTPUT_DIR`: in canonical mode the per-call directory
Go passes in `FORK_CANONICAL_WORKDIR` (`/tmp/docling/<range task id>`, which
Go removes after the child is reaped), else `/tmp/docling`; OCR uses the image-owned
`/usr/bin/tesseract`. External programs run and are recorded in the result's
`executed` inventory; the container is the isolation boundary. Original document/KB parser settings remain intact, including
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
seconds, 64 MiB per temporary file, and no core dumps. There is no address-space
limit (it truncates native code that reserves virtual memory); container limits
supply the memory/PID budget. A Docling conversion that is not fully successful
fails closed with `docling_partial`. Identical repeated puts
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

Unit coverage (host Python 3.12, 2026-10-03): 36 canonical/vendor tests,
including the real configuration loader, runtime stdlib read/write/neighbor
checks, symlink denial, sanitized failure diagnostics, recording-context
restoration, process recording through a real child process with network and
write denial intact, the process inventory bounds, and result field shapes.

The main agent additionally observed the actual Go caller → Python entrypoint →
unchanged executor/parser round trip pass in 41.61s in the pinned isolated image.
All canonical field values/presence matched the recorded fork fixture except
natural creation timestamps, which were retained. The actual 10,064-byte JPEG
object matched the historical fork object's digest exactly. This accepted run
used no test bootstrap, diagnostic observer, model calls or datastore writes.
See the [audit, failures, request/result and checks](../docs/develop/audits/go_canonical_transport_2026-10-02.md).
This establishes only the bounded computation/transport gate; it does not certify
full parser coverage, persistence, downstream vision, UI or rf-chat parity.

## Lab-runtime test suite

The sidecar suite runs in the lab runtime, one module per process: the lab app image
with the running ingestor's mounts (`/lab-python`, `/lab-assets`, `/sidecar`).
`vision_sidecar` is live-mounted into the ingestor, so check that no ingestion
task is RUNNING before changing its files in place. One process per module,
because a module that ends its process (a generator's `SystemExit` inside a
regeneration test) would otherwise silently skip every later module; count the
modules run against the modules listed (each prints its own `Ran N`).
`/sidecar` comes from the ingestor's `--volumes-from`, i.e. the main checkout, so a run
from a worktree must add `-v "$PWD/vision_sidecar:/sidecar:ro"`.

```sh
for m in $(cd vision_sidecar && ls test_*.py | sed 's/\.py$//'); do
  docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
    -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
    -v "$PWD/internal/forkquery/labdata:/internal/forkquery/labdata:ro" \
    -v "$PWD/internal/forkquery/testdata:/internal/forkquery/testdata:ro" \
    -v "$PWD/internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro" \
    -v "$PWD/internal/pyvalue/testdata:/internal/pyvalue/testdata:ro" \
    -v "$PWD/internal/forkeval/abstain/testdata:/internal/forkeval/abstain/testdata:ro" \
    -v "$PWD/internal/deepdoc/parser/pdf/layout:/internal/deepdoc/parser/pdf/layout:ro" \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v "$m" > "/tmp/$m.log" 2>&1
done
```

The modules (48): test_answer_stub test_auth_goldens test_canonical test_canonical_abstain test_canonical_admit
test_canonical_answer test_canonical_enrich test_canonical_extras test_canonical_figure test_canonical_index test_canonical_index_chat test_canonical_index_language test_canonical_index_toc
test_canonical_index_vision test_canonical_plan test_canonical_probe test_canonical_query test_canonical_validate
test_canonical_vg test_chat_stub
test_fork_embedding_check test_fork_settings_golden test_form_goldens test_hf_runtime_embed_golden test_pdf_text_layer test_prodbug_evidence_text test_prodbug_index_writers
test_prodbug_qdrant_fork test_prodbug_qdrant_write test_prodbug_rerank_refusal test_prodbug_synonym_order test_q1e3
test_q1e3_prodbug test_q1e_driver test_q1e_prod test_q1e_servers test_q1e_window test_rc329_boundary_space test_rc344_gap_guard test_rc408_wrap_separator test_rc417_sideways_detector test_retrieval_goldens
test_text_layer_space test_vendor test_vendored_inv171 test_w2a_step0 test_wp9_abstain_goldens test_wp9_store_goldens. `test_q1e_window` needs docker inside the container (its window cells fail
without it). `test_q1e3_prodbug`'s n8a cell reads the Go golden `internal/forkquery/labdata/textvectors_test.go`
beside `/sidecar`, hence the labdata mount. `test_canonical_vg` reads the Go golden
`internal/ingestion/forkindex/testdata/vg_point_fields.json` the same way, hence the forkindex testdata mount.
`test_canonical_query` compares the worker's stages-3 requests with the Go golden
`internal/forkquery/testdata/rc247_stages3_requests.json` (RC-247), hence the forkquery testdata mount.
`test_wp9_abstain_goldens` rederives the Go goldens under `internal/pyvalue/testdata` and
`internal/forkeval/abstain/testdata` (and skips a section whose testdata is not mounted), hence those two mounts.
`test_text_layer_space` (RC-285) checks the Go class table `internal/deepdoc/parser/pdf/layout/text_layer_space_classes.json`
against `gen_text_layer_space_classes.py` and runs the shared cells `testdata/text_layer_space_cells.json` there against
the vendored `_keeps_text_layer_space`, hence the layout mount. `test_rc408_wrap_separator` (RC-408) runs the shared
cells `testdata/rc408_wrap_cells.json` there against the vendored `_wrap_separator`, the same mount.
`test_rc417_sideways_detector` (RC-417, RC-478) reads `testdata/rc417/rc408_wraps.pdf`, the fork pin's fixture,
which the vendor allowlist does not take (its vendored pin's P1 cell fails in `forktest.sh` for that reason).
`test_canonical_figure` (figure description in parse mode, P-PARSERS T1) runs the real `main()` in children with a
stand-in layout parser and a local provider on loopback; each child is bounded by a 120 s hard kill, so a module run
takes about eight minutes.
`test_canonical_abstain` (abstain mode, `ABSTAIN.md`) reads the shared frame file `testdata/abstain_frames.json`
under `/sidecar` (no extra mount) and also runs its host tier on the host (`python3 -B -m unittest test_canonical_abstain`).

The operator symbol maps are mounted as the api mounts them (D13): `test_canonical_answer` runs a real
`isolate("answer")` and `isolate("query")` with them and requires the mount; `test_canonical_probe` runs a real
`isolate("probe")` and its retrieval goldens expand with the mounted `tcm` map (`PROBE.md`). `test_canonical_answer` (answer mode,
`ANSWER.md`: `isolate("answer")`, `_symbol_map_reads`, the endpoint check, the narrowing, the loader, the route
copy, the frames, drain and retirement), `test_answer_stub` and `test_w2a_step0` (the W2a step-0 stub and driver)
also run on the host (`python3 -B -m unittest test_canonical_answer test_answer_stub test_w2a_step0`; the
lab-runtime cells skip there).

`test_canonical_answer.LabDatabaseTests` (the narrowed ORM against the lab schema and the real `main()` up to
`ready`, read-only as `golab_answer`) also skip in the command above: they need the lab database network and the
answer-mode secret. Run them with the same command, `--network ragflow-go-lab_qdrant-go-private` instead of
`--network none`, `-v /home/jo/rf/config_go/secrets/answer-db-password:/run/secrets/answer-db-password:ro` added,
and the module `test_canonical_answer.LabDatabaseTests`.

`test_q1e_driver` and `test_q1e_window` (Gate Q1 slice Q1-e2a) also run on the host interpreter, which the driver and
the window script use (`python3 -B -m unittest test_q1e_driver test_q1e_window`); their mutation check is
`python3 -B harness/q1e2_mutation_check.py`. `test_q1e_prod` (Q1-e2b: the production harness's adapters and the
driver's production-side phases and gates) runs on the host the same way; its mutation check is
`python3 -B harness/q1e2b_mutation_check.py`. `test_q1e3` (Q1-e3: labelled stores and the block index, the matrix,
the filtered replay store F, F-Q-16, the universe clause, the data gates in `harness/q1e_data_gates.py`, the evidence
size rule, the per-phase results behind the full-matrix verdict and the acceptance) runs on the host too; its mutation
check is `python3 -B harness/q1e3_mutation_check.py`.

## Source and reproducibility

`manifest.json` (format 2) is the explicit file allowlist and SHA-256/size
inventory, with the fork commit **per file**: every entry carries `commit` (40-hex),
the fork commit whose committed blob these bytes are (`lab_change.fork_sha256` for a
lab change). `source_head` is the **base**: the commit of the last whole-tree update;
every entry's `commit` is the base or a descendant of it. The canonical provenance
pair names the base in `fork_commit`; the exact mixture of commits is identified only
by `manifest_sha256`. Hashes are of selected code/public resources, never credentials.
Design: `docs/develop/audits/vision_critical_path_20261018/vendor_per_file_commit_design.md`.
The vendored selection is conservative: complete tracked Python packages under `rag`, `deepdoc`,
`api`, `common`, `agent`, `memory` and `admin`, their selected unit tests, all
tracked prompt Markdown, static symbol dictionaries, the JSON test data under the
test roots and `test/fixtures/`, the named scripts (plus `docker/jina_runtime/server.py`)
that copied tests read, and the unit tree's database refusal (`test/unit_test/_db_isolation.py`,
loaded by the root `conftest.py`, with its pins): a pytest run over the copied tests refuses every
database connection, as in the fork (RC-216). This preserves fusion, model/settings resolution, reranking,
grounding, citation attribution, references and follow-up implementations rather
than copying only files named `vision`. The standalone nested sandbox server and
its tests are excluded because they have a separate top-level package namespace.
The original Apache license and source notices are retained byte for byte.

The tool never imports the fork. It considers only tracked files, rejects all
links (even links within the subtree), excludes other configs/environment/data,
and reviews dependency URLs and the public model catalog for sensitive fields.
It reports static local imports missing from the source, external import roots,
and dynamic import sites. The static checks (below) cannot prove dynamic resolution,
native dependencies, runtime resources or behavioral parity.
The copied tests have not all been run. Test data in other formats (not JSON) is
not copied. Review those prerequisites before running any copied suite.

From the repository root, without installing dependencies:

```sh
rtk proxy python3 -B vision_sidecar/vendor_tool.py verify
rtk proxy python3 -B vision_sidecar/lab_imports.py
rtk proxy python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v
rtk proxy python3 -B -m unittest discover -s spikes/visioncontract/capture -p test_python_oracle_trial.py -v
rtk proxy pyright --project vision_sidecar/pyrightconfig.json
```

`verify` is offline (every sidecar process start runs it, without git): file set,
bytes and digests, the dependency inventory, and the shape of format 2. It refuses
a format-1 manifest, missing/extra files, byte drift, links or a changed static
dependency inventory. `verified=true` means source integrity only;
`static_dependency_complete=false` explicitly records the current source gaps.

The host commands against a read-only fork checkout (they read only committed
blobs, `git show`, never the working tree):

```sh
# every entry is the blob of its own commit (fork_sha256 for a lab change), every commit descends from the base
rtk proxy python3 -B vision_sidecar/vendor_tool.py provenance --source /path/to/fork
# status of the fork at a commit against the manifest: ahead, same, new, removed, lab_changed (unported | fork moved)
rtk proxy python3 -B vision_sidecar/vendor_tool.py audit --source /path/to/fork [--commit C]
# move only the named files to C (new allowlisted files allowed); the base stays
rtk proxy python3 -B vision_sidecar/vendor_tool.py update --source /path/to/fork --commit C --path p [--path q ...] [--retire-lab-change p]
# whole tree to C: the only way source_head moves
rtk proxy python3 -B vision_sidecar/vendor_tool.py update --source /path/to/fork --commit C --all
# decisions (repeatable, each with --path or --all; one decision per path)
#   --re-port p=FILE --re-port-records records.json   # records.json: {"p": {"reason": ..., "register": [...], "plan": ...}}
#   --retire-unmoved-lab-change p
#   --accept-closure 'KEY=COUNT'
```

`update` refuses a commit that does not descend from the base, a file that would
move backward or sideways, and a lab change the fork moved at `C` unless a decision
names it. There are three decisions:

- `--retire-lab-change` lands the fork blob.
- `--re-port p=FILE` lands FILE's bytes as a lab change. Its `fork_sha256` is the fork blob at `C`, and its record
  is the reviewed one from `--re-port-records`, never the old one. FILE must differ from the fork blob, and it gets
  the same metadata review a fork blob gets.
- A lab change the fork left alone keeps its lab bytes and moves its `commit`. Naming it with
  `--retire-lab-change` is refused; `--retire-unmoved-lab-change` lands the fork blob instead.

Retired and re-ported paths count as changed for `tests_required`.

Before writing, `update` checks the **static-import closure** of the tree that would land:
modules, imported names in both directions, attribute chains, literal `load_prompt` names, and call shapes by
Python's binding rules. It refuses every violation the update introduces, and each refusal line ends with
`[key: KEY=COUNT]`. The violations the vendored tree already has are the residue, pinned as `CLOSURE_RESIDUE` in
`test_vendor.py` and reported, not refused.

`--accept-closure 'KEY=COUNT'` waives a reviewed false positive:

- It applies only at exactly the introduced count.
- The violation joins the residue and `CLOSURE_RESIDUE`.
- A count that differs, or a key the update does not introduce, refuses.
- A `module` key is never accepted.

Every refusal leaves vendor and manifest byte-identical.

An update is complete only with its recorded test run: every file of the output's
`tests_required`, named files with pytest, on a writable scratch copy of the vendor
in the lab image (`python3 -B -m unittest` collects nothing in the fork's tests):

```sh
LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision vision_sidecar/harness/forktest.sh vision_sidecar <tests_required...>
```

The record states `collected N > 0` and `N passed, 0 failed, 0 errors` per file,
with the output retained under the update's audit directory. A collection error or
`0 collected` is a failed step, not a run.

The default run has no network. Tests that need MySQL, or that import `api.apps`
(which runs `settings.init_settings()` and so builds a doc-store connection), run
with `forktest.sh --lab-services vision_sidecar <files...>`. The run gets a
throwaway MySQL database and user `forktest_<runid>` in the lab MySQL (the grant
covers that database only, `_` escaped) with the fork schema, and a throwaway
Qdrant (`forktest_<runid>_qdrant`, the image `qdrant-go` uses, tmpfs storage, no
published port) on a per-run internal network; `DOC_ENGINE=qdrant` points at it,
never at the live `qdrant-go`. The test container joins that network and the
internal lab network `ragflow-go-lab_qdrant-go-private`, which it needs for MySQL
only. kvrocks, MinIO, NATS, `qdrant-go` and the lab app containers stay reachable
there by name, but nothing in the config points at them (MinIO is named as an
unresolvable host with denied credentials, Redis is unconfigured). An EXIT trap
removes only what the run created (database, user, Qdrant container, network);
a failed removal after a green run exits 3 and names what is left. After a run,
`SHOW DATABASES LIKE 'forktest%'` is empty and no `forktest_` container or network
remains. The lab has no Elasticsearch, and the mode never touches the `ragflow_go`
database. The script header lists everything it touches.

Any change of `manifest.json` changes `manifest_sha256`: recreate api, ingestor and
admin after it lands in the mounted checkout (no ingestion task RUNNING first),
otherwise every canonical result is refused. There is no `copy` action: the vendor
tree is tracked in this repository, so reconstruction is a checkout plus
`provenance --source`, and the unmodified-fork oracle tree is
`harness/q1e_prodbug.materialise_oracle`. `audit` with `--manifest` naming a
nonexistent file bootstraps a fresh format-2 manifest of `C` (never overwriting).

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
