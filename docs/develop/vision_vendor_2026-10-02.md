# Python vision vendoring milestone — 2026-10-02

Implemented a contained byte-identical source copy, offline manifest verifier,
lab import boundary and exact parser model-lookup fixture. No production operation,
container run, package installation, live SQL/model request or commit was performed
by this worker. Other workers' Docker, tools and shared ledger/RFC files are not
part of this change.

INTENT: code currently imports the oracle snapshot and performs tenant-model lookup through SQL; the task expects contained vendored imports and an exact offline lookup fixture; the RFC and OWNERSHIP.md require unchanged canonical parser ownership, guarded computation, and observed evidence before parity acceptance.

- [x] Audit tracked source selection before copying; reject links and excluded paths.
- [x] Copy selected full packages, shared support code/tests, prompts, public model
  catalog, static lexicons and authoritative dependency metadata without rewriting
  Python algorithms.
- [x] Record HEAD, per-file byte hashes/sizes and dirty flags; detect source drift,
  missing/unexpected files and static dependency changes.
- [x] Demonstrate inert actual imports and leaf origins from vendored paths;
  reject foreign cached modules and escaping resolution.
- [x] Advance the bounded canonical parser harness to vendor imports and the exact
  built-in DeepDOC model lookup fixture; preserve SQL/network guards.
- [ ] Execute approved offline container; Trial B completion and paired parser
  comparison remain unverified.
- [ ] Full processor/query transport, durable Go mutation applier, persistence,
  authorization, full setting/citation/grounding parity and rf-chat integration.

Source HEAD: `3ce39fb67e231f572526e019041b60dc4eddc273`.
The manifest inventories **1,231 files, 18,340,676 bytes**, including 1,146 Python
files, 487 test/support files and 75 prompt Markdown files. Selected working
files had **zero dirty flags** at copy time. Untracked files are excluded;
production environment/config/credential hashes are never inventoried.
The source root/license, public dependency URLs and public model catalog were
reviewed; dependency URL userinfo/query credentials and nonempty sensitive
catalog fields fail audit. Models/native binaries, NLTK/tokenizer assets and
test fixture data outside the explicit allowlist remain separate provisioning.

The conservative source closure includes `rag`, `deepdoc`, `api`, `common`,
`agent`, `memory`, `admin` and selected related unit tests. In particular the
unchanged `dialog_service`, `vision_pipeline`, `citation_attribution`,
`reference_payload`, `follow_up`, model services, `search`, rerank drivers,
`patch_grounding`, `vision_rag`, task-executor/refactor and prompt implementations
are copied. Their presence does not establish behavioral parity or a running
seam. The full legacy executor/server is never started by the new entry wiring.

Static audit detects three imports absent from the tracked authoritative source:

| Import site | Missing module | Observed condition |
|---|---|---|
| `deepdoc/vision/layout_recognizer.py:54` | `deepdoc.vision.dla_cli` | Only when `DEEPDOC_URL` or `TENSORRT_DLA_SVR` is set |
| `rag/llm/chat_model.py:1100,1107` | `rag.svr.jina_server` | `LocalLLM._prepare_prompt` / `_stream_response`; not the separate vision Jina encoder/reranker |
| `api/db/services/document_service.py:2259` | `rag.graphrag.general.mind_map_extractor` | Non-picture documents in the mind-map generation path |

These gaps are explicitly retained in the manifest; verification prints
`static_dependency_complete=false`. No substitute module was invented and no
Python source was patched to mask them. Dynamic import sites and all external
import roots are also inventoried. Static inspection cannot certify runtime
resources, imported symbols or optional provider branches. The nested standalone
sandbox server is excluded because it uses a different `api/core` namespace;
the three copied script modules satisfy selected copied tests' imports, and
are never executed by the new lab entrypoint.

See [the sidecar README](../../vision_sidecar/README.md) for exact offline checks,
fresh-copy procedure, isolated asset/environment layout and the main agent's
reviewed container command. The harness uses `/sidecar/vendor` source and
`/lab-assets` resource discovery, with `/lab-python` as an independently reviewed
dependency environment. No production-source mount is needed. The original
DeepDOC parser, composite-model resolver and `LookupError` fallback remain intact;
only its exact `get_by_id("DeepDOC") -> (False, None)` dependency is fixtured.

These conditional imports are missing in the authoritative source itself,
independently confirmed by the main agent; they were not dropped by vendoring.
The unrelated available mind-map implementation is not substituted.

## Offline verification completed

The resume run compared all **1,231** current authoritative source files against
the checked-in manifest's SHA-256 and size: **zero mismatches**. Current source
HEAD was independently read as `3ce39fb67e231f572526e019041b60dc4eddc273`.
The fresh reconstruction check in `/tmp` also copied and verified all 1,231 files.
Compile-only syntax checking passed for **1,151 Python sources**, without imports
or bytecode writes; the installed host interpreter is Python 3.10, whereas the
authoritative dependency metadata targets Python 3.13.

Commands from `/home/jo/rf/ragflow_go`:

```sh
rtk proxy python3 -B -m unittest discover -s vision_sidecar -p test_vendor.py -v
rtk proxy python3 -B -m unittest discover -s spikes/visioncontract/capture -p test_python_oracle_trial.py -v
rtk proxy python3 -B -m unittest discover -s spikes/visioncontract -p test_schema.py -v
rtk proxy python3 -B -m unittest discover -s spikes/visioncontract -p test_prototype.py -v
rtk proxy python3 -B vision_sidecar/vendor_tool.py verify
rtk proxy pyright --project vision_sidecar/pyrightconfig.json
rtk proxy git diff --check
```

Observed: **9 vendor tests + 3 harness fixture tests passed**, and the surrounding
**6 schema + 9 prototype tests passed**. Manifest verification and whitespace
checking passed. Pyright **failed** with `2 errors, 1 warning`: host imports
`numpy` and `pdfplumber` cannot resolve; `peewee` has a missing-module-source
warning. No new local-code errors remain. No dependencies were installed.

## SSD provisioning and active trial boundary

Per the user's clarification, the source subtree and the main agent's private
dependency/resource provisioning live on SSD under `ragflow_go/vision_sidecar`
and ignored `ragflow_go/.runtime/vision`. This worker did not inspect or modify
those private runtime directories. The main agent reports an independent
`/lab-python` venv shell from the cached Python 3.13.11 image, with privately
copied site-packages/resources and no runtime production mounts. Public WordNet
came from the cached image because the source file was unreadable; an identical
WordNet baseline is **unproven**. These are reported provisioning facts, not
independent runtime validation by this worker.

The main agent launched `/tmp/run-vision-copy-trial-20261002.sh` with read-only
`/sidecar`, `/lab-python`, `/lab-assets`, synthetic `/capture`, lab `/output` and
network disabled. No result was supplied to this worker; no Trial A/B completion
is claimed here. The harness was not changed during the active trial.
Critical next gate: inspect the actual container result and obtain canonical
Trial B parser output, then compare matched settings, canonical fields, pixels,
objects and artifact ownership. Parser, ranking, grounding, citation, datastore
persistence and rf-chat parity remain unverified.
