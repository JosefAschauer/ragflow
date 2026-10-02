# Contained Python vision source for isolated lab trials

This is a source-vendoring milestone, not a deployed sidecar or parity result.
The unchanged authoritative fork is copied into `vendor/`; the repository's
root Python packages and production checkout are not runtime dependencies.
Do not run `vendor/rag/svr/task_executor.py` as a service or import the legacy
server entrypoints. The only computation entrypoint currently authorized here
is the bounded capture harness with network/SQL/store guards and in-memory
mutation recorders. A Go caller, transport, durable intent applier, query stream,
history round-trip, authorization and rf-chat integration remain pending.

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
