**Full vision preservation is not established.** Source copying is verified; dependency reconstruction and end-to-end feature wiring remain open. No files were modified by this auditor. No output path was supplied, so the report follows inline.

- **Lab HEAD:** `5e32f5673b9fdaf5c64a5fa21a33981379e8d51d`, described as `v1.0.0-rc1-7-g5e32f5673`.
- **rc1 tag:** `14bb02ee4584c1ab18f0c722c48beecd6bbf9860`.
- **Production HEAD:** `3ce39fb67e231f572526e019041b60dc4eddc273`, described as `v0.27.2-806-g3ce39fb67`.
- **v0.27.2 tag:** `a024bea0cd93f39e6652a42bf84dd20c55bc560b`.
- **Vendored source HEAD matches current production HEAD.** The anticipated HEAD mismatch is absent. Production HEAD is substantially newer than the release tag.

The lab’s `pyproject.toml`, `uv.lock`, `go.mod`, `go.sum`, frontend manifests/lock and native download helper are unchanged from rc1. Production Python/frontend locks differ from v0.27.2; production Go locks do not.

Both Python projects require `>=3.13,<3.14`; both locks require `==3.13.*`. `.python-version` is absent in production, lab root and vendor.

| Dependency | v0.27.2 tag lock | Current production/vendor lock | rc1/root lab lock | Lab installed metadata |
|---|---:|---:|---:|---:|
| numpy | 1.26.4 | 2.4.6 | 2.3.5 | 2.4.6 |
| huggingface-hub | 1.3.1 | 1.21.0 | 1.3.1 | 1.21.0 |
| torch / torchvision | absent | 2.12.1 / 0.27.1 | absent | same as production |
| transformers / sentence-transformers | absent | 5.8.1 / 5.6.0 | absent | same as production |
| docling / core / parse | absent | 2.107.0 / 2.85.0 / 7.2.0 | absent | same as production |
| onnxruntime-gpu | 1.23.2 | 1.23.2 | absent | 1.23.2 |
| opencv-python / headless | — | both 4.10.0.84 | absent | both 4.10.0.84 |
| qdrant-client / fastembed | absent | 1.18.0 / 0.8.0 | absent | same as production |
| ranx | 0.3.20 | 0.3.20 | absent | 0.3.20 |
| pdfplumber / pypdfium2 | — | 0.11.10 / 5.13.0 | absent | same as production |
| openai / litellm / pydantic | — | 2.41.0 / 1.84.0 / 2.12.5 | same | same |

Production and vendor locks contain **762 package names**; rc1/root lab contains **181**. Production `.venv/lib/python3.13/site-packages` and lab `.runtime/vision/site-packages` each contain **585 distribution metadata records**, with identical names/versions. Neither inventory has a version mismatch against the production lock for locked names. This is **metadata-level copying evidence**, not wheel integrity, native ABI validation, complete dependency closure or frozen-install reproducibility.

Two overlapping installations deserve an explicit reconstruction gate: CPU/GPU ONNX Runtime RECORDs share **316 paths**; OpenCV GUI/headless RECORDs share **79**. Installed versions alone cannot establish which shared files survived installation.

| Go/native boundary | Production | rc1/lab |
|---|---|---|
| Go directive | 1.26.4 | 1.27 |
| `cloudwego/eino` | v0.9.14 | v0.10.0-alpha.33 |
| `infiniflow/onnxruntime_go` | v1.23.1 | v1.29.0 |
| Native ORT download | 1.23.2, csukuangfj release | 1.29.0, infiniflow release |
| OpenTelemetry | v1.44.0 | v1.45.0 |
| office_oxide / pdf_oxide | v0.1.9 / v0.3.73 | unchanged |

Python ORT 1.23.2 and Go ORT 1.29.0 are separate runtime boundaries; do not harmonize them automatically. See [Go pins](/home/jo/rf/ragflow_go/go.mod:3), [native ORT constant](/home/jo/rf/ragflow_go/internal/common/environments.go:328) and [fork Python pins](/home/jo/rf/ragflow_go/vision_sidecar/vendor/pyproject.toml:80).

Frontend uses **npm/package-lock.json**, lockfile version 3; neither checkout has yarn/pnpm locks. `skills-lock.json` is separate. Docker builds use `npm install`, not frozen `npm ci`. React/Vite/TypeScript match, but installed lock entries differ for Lucide (`1.7.0 → 1.48.0`) and Mermaid (`11.16.0 → 11.16.1`); production directly declares Mammoth and Monaco while rc1 removes those declarations. Equal common framework versions do not prove UI preservation.

**High-impact preservation findings:**

| Feature surface | Verified preservation | Remaining gap |
|---|---|---|
| Parsing, structural children, GROUP, ownership | 1,230 nonconfiguration allowlisted files byte-identical to current production; manifest inventories 1,231 | Canonical parser parity remains unresolved |
| Fusion, rerank, grounding, attribution, references | Owning Python implementations copied unchanged | Product query/stream and saved-reference round-trip pending |
| Settings and UI | Python settings/services copied | No frontend/rf-chat files in vendor manifest; searched fork vision setting keys absent from lab Go/frontend |
| Lifecycle and permissions | Source implementations retained | Durable single mutation applier, cancellation/restart/delete, revocation and two-user checks pending |
| rf-chat | Existing frontend consumes citation indices, positions and modality/image evidence | Backend adaptation, rendering/export and history acceptance unverified |

The [sidecar README](/home/jo/rf/ragflow_go/vision_sidecar/README.md:3) explicitly limits the current entrypoint to the guarded capture harness. The [RFC](/home/jo/rf/ragflow_go/docs/develop/rfc_go_vision_seam.md:19) requires canonical chunks, structural ownership, single-writer mutations and authorization. Its [product gate](/home/jo/rf/ragflow_go/docs/develop/rfc_go_vision_seam.md:31) includes every feature above. **Copying 1,231 files does not pass these gates.**

Native/model reproducibility also remains incomplete:

- Native PDFium/oxide releases are named, but DeepDoc and tokenizer downloads use Hugging Face calls without revision pins.
- Vendor manifest explicitly excludes models/native/generated assets.
- The dated audit records Python 3.13.11 image `sha256:765e899aad6a0a7af7eab5afe25a2eaaf7539ef9064a7c7db1619fb9dd856ed9`; this was not inspected live.
- Lab resources include image-supplied replacements; WordNet identity with production is unproven.
- Go’s ORT archive digest check warns on mismatch and skips checking when the archive is absent ([build.sh](/home/jo/rf/ragflow_go/build.sh:318)).
- Infrastructure topology has four explicit image digests; those do not pin the entire vision/model runtime.

Public lock SHA-256 proofs:

```text
production/vendor uv.lock
749be1f7c18001579dfd2dbe1c051d9dc32ff2e0dde554c2ee733110c4086ad5
rc1/lab uv.lock
7662d7d0ee9c86a95388646b368f723c9f3c556d0590f27a302d337f670c9903
v0.27.2 tag uv.lock
07f68c869fb69595707f43efe998100681bac7555f924ca5c609851a846101ec
production go.sum
c047f8b65379f5e81d4189d596f1240ecbf4d81c28960d48ba60571d08746a41
rc1/lab go.sum
b2b279b01355085526382deffcf4a6160ca67ae48725acf07862327eeefa2a39
production web/package-lock.json
112ae92cfc4a705e1d4eb10563b49d4c757adf0e2308b06c8aae5b2460ad361d
rc1/lab web/package-lock.json
4efe88f41da94fe7062818d5b7b188dc38137e37003651dfc75d19ab5412f47b
```

Boundary commands executed included:

```bash
rtk git rev-parse HEAD
rtk git describe --tags --always
rtk git diff v1.0.0-rc1 -- go.mod go.sum pyproject.toml uv.lock web/package.json web/package-lock.json ragflow_deps/download_go_deps.py
```

Read-only `rtk proxy python3 -I -c …` inspections parsed lock package blocks, distribution `METADATA`/`RECORD`, public lock hashes and allowlisted byte comparisons. No application modules were imported, Docker/network operations performed, or credentials inspected. MemPalace failed with Docker-socket permission denial; it was not retried.

**Recommendation:** retain an independently frozen vision environment from the **current fork lock**, with a versioned interpreter/native/model/tokenizer/resource pin manifest and clean-install acceptance test. Keep Go builds on rc1 pins. Avoid a shared Python environment, unified solver or blanket upgrade.

Owner decisions still needed: select the immutable resource/model snapshot and settle overlapping-wheel reconstruction policy after isolated verification. “All features preserved” is already the requirement; integration acceptance must remain blocked until its complete feature/lifecycle/UI/rf-chat matrix passes.

## Advisor verification

Main independently confirmed the production container's mounted environment reports Docling2.107.0; lab copied metadata reports the same version. Re-parsing production, vendored and rc1 locks confirmed the package counts, Docling/core/parse, NumPy, Torch, Transformers, ONNX Runtime and OpenCV rows above. All585installed distribution-name/version records match between production and copied lab packages. Production/vendor lock hashes match exactly. The lab root lockfiles/manifests/native-download helper have no diff against the rc1 tag. These are metadata/source checks, not proof of full model assets, wheel integrity, native ABI equivalence or end-to-end feature preservation. No dependency was changed.
