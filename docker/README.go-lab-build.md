# Isolated Go lab builder

This image supplies build tools and resources for an isolated Go build. It does not copy the repository or start a server.

The pinned `infiniflow/github_action_runner@sha256:7b5d9359faca5fc584dc3430d06be6c32d96c1859ccd24eb271a4f569cc0b380` base supplies Go 1.27.1, CMake 4.4.3, clang 20.1.8, lld 20.1.8, native libraries at `/opt/ragflow-native-libs` (office 0.1.12, pdfium 7809, pdf_oxide 0.3.73, ONNX Runtime 1.29.0), DeepDoc models at `/opt/ragflow-deepdoc-models`, and the BPE table at `/opt/ragflow_deps/cl100k_base.tiktoken`. The Dockerfile makes `/tmp` mode 1777 so apt can refresh signed package indexes, makes `/home/alice` mode 0755 so UID 1000 can traverse to the mounted native cache, and fails the build if the apt refresh reports any error. It installs only `libpcre2-dev`, `libsimde-dev`, and `pkg-config`, then replaces the office header and libraries with the required 0.1.9 assets from [the official release archive](https://github.com/yfedoseev/office_oxide/releases/download/v0.1.9/native-linux-x86_64.tar.gz) after verifying SHA-256 `45b17660d0b53c87a80ec3f29feadc0b51ea8e0dcbd80d2ddbc339cdbabeb7a6`. It then copies `/usr/share/infinity/resource` from `infiniflow/ragflow@sha256:7efb80d7651eb1ed80c0fd2f44212b8be64ee7be3a2976775fa76c78c0ef2ab7`.

Build the image with an empty context. Image construction needs access to the pinned images, the package repository, and the office release archive; the later source build does not use a network.

```bash
empty_context=$(mktemp -d)
docker build -f /home/jo/rf/ragflow_go/docker/Dockerfile.go-lab-builder \
  -t ragflow-go-lab-builder:local "$empty_context"
rmdir "$empty_context"
```

The build state lives under `/home/jo/rf/ragflow-go-lab/build`. The `go-mod`, `go-cache`, `script-cache`, `cpp`, `bin`, `deps`, `native`, `tmp`, and `captures` directories must already exist and be writable by UID 1000. Populate `go-mod` with the required Go modules before the offline build. Seed the image resources into the writable state once; do not overwrite an existing cache without inspecting its versions first:

```bash
docker run --rm --network none --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/deps,dst=/build/deps \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/native,dst=/home/alice/ragflow-native-libs \
  ragflow-go-lab-builder:local /bin/bash \
  -c 'cp /opt/ragflow_deps/cl100k_base.tiktoken /build/deps/cl100k_base.tiktoken && cp -r /opt/ragflow-native-libs/. /home/alice/ragflow-native-libs/'
```

Run the build with the repository mounted read-only. The nested mounts provide the output paths used by `build.sh`: `/src/internal/binding/cpp/cmake-build-release`, `/src/bin`, and `/src/.cache` (the ORT linker manifest). Before mounting, the source tree must already contain those empty directories and a `ragflow_deps/cl100k_base.tiktoken` file as mount targets. These were created in this checkout as ignored generated paths. The single-file BPE mount leaves other files in `ragflow_deps` visible from the source tree. The base image's `HOME=/home/alice` remains in effect, and the native cache is mounted at `/home/alice/ragflow-native-libs`.

```bash
docker run --rm --network none --read-only --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges \
  --cpus 8 --cpuset-cpus 0-7 --memory 12g --memory-swap 12g --pids-limit 256 \
  --mount type=bind,src=/home/jo/rf/ragflow_go,dst=/src,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/go-mod,dst=/build/go-mod \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/go-cache,dst=/build/go-cache \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/script-cache,dst=/src/.cache \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/cpp,dst=/src/internal/binding/cpp/cmake-build-release \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/bin,dst=/src/bin \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/deps/cl100k_base.tiktoken,dst=/src/ragflow_deps/cl100k_base.tiktoken,readonly \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/native,dst=/home/alice/ragflow-native-libs \
  --mount type=bind,src=/home/jo/rf/ragflow-go-lab/build/tmp,dst=/build/tmp \
  -e GOMODCACHE=/build/go-mod -e GOCACHE=/build/go-cache -e TMPDIR=/build/tmp \
  -e 'GOFLAGS=-p=8 -buildvcs=false' -e GOMAXPROCS=8 -e GOPROXY=off -e GOTOOLCHAIN=local \
  -e MODEL_DIR=/opt/ragflow-deepdoc-models \
  -e DEEPDOC_MODEL_DIR=/opt/ragflow-deepdoc-models \
  ragflow-go-lab-builder:local /bin/bash -c 'bash build.sh --all'
```

This recipe grants no production network or Docker socket access. On October 1 the image build, separate isolated `--cpp` and `--go` builds passed. The resulting server executed help for api/admin/ingestor/syncer/deepdoc, and the CLI executed help, all without network or service startup. Server help intentionally exits 1; the check required both that exit code and usage output. The exact combined `--all` command above and application service startup remain unverified. See [the audit](../docs/develop/audits/go_migration_2026-10-01.md). The user approved the larger 8-CPU/12-GiB build budget after observing available memory; recheck headroom before each heavy run. These results do not clear product-stack or parity gates. An offline build also requires its Go module cache to have been seeded correctly; missing modules fail with `GOPROXY=off`.

## Unit tests

`bash docker/go-lab-test.sh <packages> [go test flags]` runs `build.sh --test` in this builder with the same mounts. It sets `WORDNET_DIR` from the lab NLTK data (`.runtime/vision/nltk-data/corpora/wordnet.zip`, unpacked once into `<build>/wordnet`). Without `WORDNET_DIR`, the WordNet-backed tests in `internal/service/nlp`, including the synonym golden shared with the sidecar, skip under `requireWordNetData`. `BUILDER_EXTRA` adds docker arguments; the Q1-e3 mutation check uses it to overlay a mutated file read-only.
