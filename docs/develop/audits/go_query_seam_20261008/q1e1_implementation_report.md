# Gate Q1 slice Q1-e1: implementation report (2026-10-11)

Branch `spike/go-qdrant-rc1`, HEAD `3f1a75148`, working tree only (nothing committed). Contract: `q1e_plan_v2.md`
amended by `q1e_plan_v2_1.md` and `q1e_plan_v2_2.md`; reviews `review_q1e_plan*.md`. No Go change. No production
change. The lab api was not touched: no recreate, no network connect, no conf change.

## Files

| file | change |
|---|---|
| `vision_sidecar/harness/q1e_common.py` | new. The shared record/replay core: keying, modes, case windows, stores, loud failures, control listener, upstream calls, per-call latency and attempt log. Standard library only, Python 3.10 compatible |
| `vision_sidecar/harness/q1e_qdrant_proxy.py` | new. The Qdrant proxy: the admit rule, canned answers, R9 exact transform, `serve` and `ctl` |
| `vision_sidecar/harness/q1e_model_server.py` | new. The model server (`q1e-model` container and `q1e-model-host` host process): two listeners, endpoint classes, `serve` and `ctl` |
| `vision_sidecar/test_q1e_servers.py` | new. 30 unit tests after fix round 1 (stdlib unittest, loopback only) |
| `vision_sidecar/harness/q1e_mutation_check.py` | new. The mutation check: 34 mutants after fix round 1, run on a temporary copy in the lab runtime, after a green baseline (host tool) |
| `docker/compose.go-app.yml` | header: "never combine" now names the one allowed override, `compose.go-app.q1e.yml` |
| `vision_sidecar/README.md` | the lab-runtime suite command gains `test_q1e_servers` |
| `docker/compose.go-egress.yml` | networks `q1e` and `q1e-egress`; services `q1e-embed-egress`, `q1e-rerank-egress` and `q1e-model` under profile `q1e`; lifecycle comment |
| `docker/compose.go-app.q1e.yml` | new. Override that adds `ragflow-go-lab_q1e` to the api, for the oracle window only |
| `docs/develop/go_lab_rebase_prompt.md` | L14 "Q1-e amendment" paragraph |
| `docs/develop/audits/go_query_seam_20261008/q1e1/` | new. Probe script and logs, chain smoke log, example store files, container and host stderr |

## Design, and the deviations from the plan

1. **One shared core, two thin programs.** The plan names two programs with "the same keying/window/failure
   rules". Both import `q1e_common.Core`, so there is one implementation. `q1e-model` mounts `q1e_common.py` next to
   `q1e_model_server.py`.
2. **Two model-server listeners, not "one port" (deviation from v2 Topology).** jina-hf-runtime and
   jina-reranker-m0 both serve `POST /score`: the HF runtime's vision score
   (`huggingface_retrieval_runtime.py:267`) and vLLM's score (`rerank_model.py:418-430`). A single port cannot tell
   which upstream a `/score` belongs to. So there are two listeners:
   - `embed` (container `:18101`, host `127.0.0.1:18111`; upstream `q1e-embed-egress:18080`, none on the host):
     `POST /embed` is class embedding, `POST /pooling` is visual, `POST /score` is rerank;
   - `rerank` (container `:18102`, host `127.0.0.1:18112`; upstream `q1e-rerank-egress:18080`, on the host
     `127.0.0.1:8002`): `POST /score`, `/v1/score`, `/rerank` and `/v1/rerank` are rerank.

   Every other route is refused and counted. The listener name is part of the key, which the M6 mutation pins.
   Consequence for Q1-e2: `fork_sidecar.query.endpoints` gains two entries (`q1e-model:18101`, `q1e-model:18102`),
   within QUERY.md's limit of 16. The embedding and vision provider instances point at `:18101`, the reranker
   instance at `:18102`.
3. **Keying** follows the plan: the key is the sha256 of endpoint, method, path, raw query and canonical body. The
   endpoint is empty for the proxy. The canonical body is `json.dumps(sort_keys, compact)`; an empty body keys as
   the empty string. A body that is not JSON keys by its sha256. Limitation: JSON with duplicate keys is
   canonicalised last-wins.
   The key always uses the untouched body. The R9 copy is never keyed (mutant M21).
   The store keeps, per entry: seq, key, endpoint, class, method, path, query, canonical request, `request_raw`,
   occurrence, status, content type, response (text, or `_b64` when not UTF-8), source (`upstream`, `canned`,
   `replay:<store>` or `fallback:<store>/<case>`), elapsed_ms, and `transformed` when R9 applied. Example files:
   `q1e1/chain_smoke_store_M_e1.json` and `..._H_e1.json`.
4. **Modes.** `off`, `pass`, `record`, `replay` and `record-on-miss`, set per class at runtime with
   `PUT /_q1e/mode`. The mode can change only while no window is open. Both servers start `off`, so every request
   is refused until the driver sets a mode. `--initial` sets a start mode, for example `pass` for the lab proxy
   when the api is recreated.
   - `record-on-miss` (P2 rerank) answers from the read store while it has an answer for the key (M), else
     forwards. Every exchange goes to the write store (R), hits marked `replay:M`, so R is production's full
     rerank transcript.
   - `replay` takes an optional write store as a served-request log (P4 transcripts for gate (d)).
   - Replay failures are HTTP 500 with header `X-Q1e-Failure: unknown | past_count | outside_window`, a JSON error
     body (never empty), a process counter and a window counter. Refusals are 403 `refused`; a missing upstream is
     500 `no_upstream`; an upstream connect error is 502 `upstream_error`. Any other exception while handling a request (for example a non-JSON `points/query` body under `exact`) becomes a 500 `internal` with a counter and a window failure, never a dropped connection (mutant M22).
5. **Case windows (v2.2 V2).**
   - `POST /_q1e/begin {"case": k}` answers `{"ack": k, ...}`. It refuses (409, `control_refused`) when a window is
     already open, the id is bad, a read store `<read>/<k>.json` is missing, or a write store `<write>/<k>.json`
     already exists (never overwritten).
   - `POST /_q1e/end` persists each write store as `<root>/<store>/<k>.json` and answers the summary: counts,
     failures, slow calls, and unconsumed recorded answers (reported; full consumption is not asserted, v2.1).
   - In `record`, `replay` and `record-on-miss`, every request outside a window fails, canned ones included. `pass`
     needs no window (the production harness start-up, v2.1 N7).
   - Replay takes an optional `fallback {store, case, routes}`: the listed routes (`GET /`, `GET /collections`)
     answer from P's start-up records (v2.1 "P4 replay on the production side"). A listed route with no record
     still fails.
   - Control runs on a separate listener bound to 127.0.0.1. In a container it is reached with
     `docker exec … ctl`. The data port never reaches control: `/_q1e/*` there is refused, and a test pins it.
6. **Admit rule (v2.1).**
   - Exact method plus anchored path; collection names `[A-Za-z0-9_-]+` (narrower than the gateway's `[^/]+`; a
     name outside it is refused loudly).
   - Admitted: `GET /`, `GET /collections`, `GET /collections/<n>`, `GET /collections/<n>/exists`,
     `POST …/points/query`, `POST …/points/scroll` and `POST …/points`.
   - Canned locally, never forwarded: `PUT …/index` gets the Go gateway's exact bytes
     (`{"result":{"operation_id":0,"status":"completed"},"status":"ok","time":0}`); `PUT /collections/<n>` (create)
     gets `{"result":true,"status":"ok","time":0}`. Both are stored with source `canned`.
   - Everything else is refused, counted and never forwarded. **Design decision:** the lab deployment applies the
     same rule. It only ever sees the gateway's reads, and one rule keeps one path.
7. **R9 exact transform.** Only on `POST …/points/query` when the mode config has `"exact": true` (the driver
   chooses per phase). On a deep copy:
   - top-level `params` gets `exact: true`, merged, so `quantization.rescore`/`oversampling` stay;
   - every prefetch at every depth gets the same, whether it is a list or a single object (the 3-stage cascade
     nests a single `Prefetch`).

   The REST field is `params` (`QueryRequest.params`, also on `Prefetch`). The untouched body is stored and keyed;
   the copy is forwarded and stored as `transformed`. Scroll and by-id bodies are never transformed. Without
   `exact`, the original bytes are forwarded unchanged.
   Verified on the lab `qdrant-go` (`q1e1/r9_exact_acceptance.log`; read-only `points/query`, limit 1, bodies
   built by `exact_body`): all three answered 200 — the text hybrid (fusion top level with `params.exact`), dense
   with quantization rescore plus exact, and a nested single-object prefetch. Production runs the same Qdrant
   version (1.19.0, commit `74f3e85b`), read with `GET /`.
8. **Latency and attempts (v2.2 V3).**
   - Every forward logs one stderr JSON line: call, endpoint, class, status, elapsed_ms, attempt, case. Attempt is
     the occurrence of the same key within the window, so a client retry shows as attempt 2.
   - Proxy calls above `--slow-ms` (default 10000, production's Qdrant client timeout) are counted and listed in the
     window summary. The model server logs latency but never flags.
   - Upstream calls use `Accept-Encoding: identity`, so stored bodies are plain. Only `Content-Type`, `api-key` and
     `Authorization` are forwarded. Requests without `Content-Length` (chunked) are refused.
9. **Concurrency.** One lock serialises request handling, so the recorded order within a key is the arrival order.
   Replay depends only on per-key order (the qdrant-client start-up probe runs on a background thread, so the order
   across keys is racy and must not matter).
10. **Store sharing.** `.runtime/q1e/stores` (gitignored under `/.runtime/`) is created mode `2775`, group 1000.
    - Superseded by fix round 1 (F11): the container now runs as `1000:1000` on the image's `/usr/bin/python3`
      (3.12). Before that it ran as `0:1000`, because the lab runtime `/lab-python` links under `/root/.local/share/uv`,
      which uid 1000 cannot run.
    - The host process runs as `jo` (1000:1000). Both servers set `umask 002`. Since F9, writes go to a uuid temp file
      followed by an exclusive `os.link`.
    - Observed: the container wrote `e1smoke-M/` (root:jo, 2775/664) and the host process wrote `e1smoke-H/` next
      to it (chain smoke).
11. **Host interpreter.** `q1e-model-host` and the future `ro` proxy run on the system `python3` (3.10.12).
    `.runtime/vision/python/bin/python3` is not executable by `jo` (it links into `/root/.local/share/uv`). The code
    is stdlib-only and 3.10-compatible. The unit tests pass on both 3.10 (host) and 3.13 (lab runtime).
12. **Compose (item 3).**
    - Networks: `ragflow-go-lab_q1e` (internal) and `ragflow-go-lab_q1e-egress` (internal).
    - `q1e-embed-egress` and `q1e-rerank-egress` have `jina-egress`'s exact hardening and binary.
    - `q1e-model`: lab app image, read-only root, cap_drop ALL, no-new-privileges, 2 GB, 128 pids, tmpfs `/tmp`.
      Mounts: `q1e_model_server.py`, `q1e_common.py` and `egress_probe.py` read-only (`/lab-python` until fix round 1),
      stores read-write. Networks: `q1e` (alias `q1e-model`) and `q1e-egress`.
    - The lifecycle is documented in the file. Never `down` the project, which would also remove `jina-egress`.
    - Validated: `docker compose … --profile q1e config --quiet` passes. A dry run of plain `up -d jina-egress`
      leaves jina-egress `Running` and creates no q1e network.
13. **The api joins `q1e` through `docker/compose.go-app.q1e.yml`** (combined only with `compose.go-app.yml`;
    `config` shows api networks `lab`, `model-egress`, `q1e`). Applying it recreates the api, so it belongs to the
    Q1-e2 oracle window, together with the endpoints conf change and the lab deploy routine (backup, snapshot,
    smoke) and its restore. **Deviation for the Q1-e1 probes:** I did not change the live api. The api-side probe
    ran in a throwaway probe container on exactly the api's oracle-window networks (`qdrant-go-private`,
    `model-egress`, `q1e`), the pattern of `go_applier_20261003/egress-negative-probes.log`. The negative probes
    after the stop ran inside the real api and ingestor containers. UNVERIFIED: a probe from inside the recreated
    api with the override applied (Q1-e2 should run `l14_probes.sh up` once more then, with the api container in
    place of the probe container).

## Tests

Lab runtime (the README's docker command, `--network none`), new module:
```
$ timeout 300 docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --cap-drop ALL \
    --security-opt no-new-privileges --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python \
    ragflow-go-lab-app:local -B -m unittest -v test_q1e_servers
Ran 24 tests in 30.655s
OK
```
(AdmitRuleTests 4, ExactTransformTests 5, KeyingTests 5, ModelServerTests 4, WindowTests 6.) Host interpreter
(3.10.12): `timeout 120 python3 -B -m unittest test_q1e_servers` gave `Ran 24 tests in 30.639s`, `OK`. The run time is mostly the 0.5 s `serve_forever` poll per server shutdown.

Full lab-runtime suite (the README command, all 17 modules including `test_q1e_servers`; run before the `internal` catch-all and its test were added, after which `test_q1e_servers` was re-run alone on both interpreters):
```
Ran 424 tests in 1117.360s
OK (skipped=2)
exit=0
```
(`q1e1/full_suite_tail.log`.)

What the tests pin, against the brief's list:
- `ro` write refusal and admit list: `test_every_write_route_is_refused_and_never_forwarded` covers 22 routes:
  PUT points, the delete/payload/batch/vectors writes, DELETE and PATCH collection, DELETE index, aliases,
  snapshots, search and count (not admitted, plan v2.1), `..` paths, `/_q1e/*` on the data port, and HEAD. The
  upstream gets 0 requests, the refused counter equals 22, and the mode is unchanged. Also
  `test_every_listed_read_is_admitted` (all 7, in order), `test_index_and_create_are_answered_locally` and
  `test_off_is_the_start_state`.
- Keying collisions:
  - `test_empty_body_gets_on_different_paths_do_not_collide`: three empty-body GETs replayed in reverse order;
  - `test_identical_requests_replay_in_recorded_order_then_fail_past_count`;
  - `test_unknown_request_fails_loudly`: another body, the same body with a query string, another collection;
  - `test_canonical_body_ignores_key_order_and_whitespace` and `test_the_store_keeps_status_content_type_and_body`;
  - model: `test_score_on_the_two_listeners_does_not_collide`.
- Exact transform:
  - `test_transform_sets_exact_everywhere_and_keeps_the_rescore`: the 3-stage body, depths 0, 1 and 2, list plus
    single-object prefetch, rescore kept, argument untouched;
  - `test_text_hybrid_and_bare_bodies`: hybrid RRF with an existing `hnsw_ef`, and `params: null`;
  - `test_proxy_stores_the_untouched_body_forwards_the_copy_and_keys_on_the_untouched`: the upstream sees exact,
    the store holds untouched and transformed, scroll is untouched, replay with the untouched body hits;
  - `test_without_exact_the_bytes_are_forwarded_unchanged`;
  - `test_an_internal_error_is_a_loud_failure_not_a_dropped_connection`.
- Replay windows:
  - `test_record_and_replay_outside_a_window_fail` (before, after, and in replay) and
    `test_canned_answers_need_a_window_too`;
  - `test_window_control_rules`: one window at a time, no mode change in a window, an end must match, no
    overwrite, bad ids, a missing read store, replay without a read store;
  - `test_stores_are_persisted_per_case_and_replayed_per_case` and
    `test_replay_fallback_routes_answer_from_the_startup_store`;
  - `test_slow_calls_are_flagged` (attempts 1 and 2 logged).
- Model server: `test_classes_and_refused_routes`, `test_record_on_miss_replays_hits_forwards_misses_and_writes_both`
  and `test_no_upstream_fails_loudly`.

## Mutation evidence

Script: `vision_sidecar/harness/q1e_mutation_check.py`. It holds every mutant: file, old text, new text, and the pinning test. For each mutant it copies the file aside,
applies exactly one textual replacement (asserting a single match), runs only the pinning test(s) in the lab
runtime, restores the copy and checks the sha256. Afterwards `sha256sum -c` over all three harness files passed
(`OK`). Results of the first run (`exit=1` means the test failed, so the pin bites):

```
M1 admit a write route (POST points/* prefix)                          exit=1 Ran 1 test in 1.010s | FAILED (failures=1) restored=True
M2 PUT verb not checked for writes (PUT points admitted as POST)       exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M3 canned index forwarded instead of answered                          exit=1 Ran 1 test in 1.505s | FAILED (failures=1) restored=True
M4 an admitted read dropped (exists)                                   exit=1 Ran 1 test in 1.010s | FAILED (failures=1) restored=True
M5 key without the path                                                exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M6 key without the endpoint (listener)                                 exit=0 Ran 1 test in 1.510s | OK restored=True
   !!! MUTANT SURVIVED
M7 key without the query string                                        exit=1 Ran 1 test in 1.012s | FAILED (failures=1) restored=True
M8 cursor never advances (repeats answer the first recording)          exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M9 past-count answers the last recording                               exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M10 unknown answered empty 200                                         exit=1 Ran 1 test in 1.508s | FAILED (failures=1) restored=True
M11 transform does not recurse into nested prefetch                    exit=1 Ran 1 test in 1.506s | FAILED (errors=1) restored=True
M12 transform ignores a single-object prefetch                         exit=1 Ran 1 test in 1.505s | FAILED (errors=1) restored=True
M13 transform replaces params (drops the quantization rescore)         exit=1 Ran 1 test in 1.005s | FAILED (errors=1) restored=True
M14 top-level params not transformed                                   exit=1 Ran 1 test in 1.005s | FAILED (errors=1) restored=True
M15 transformed body stored instead of the untouched one               exit=0 Ran 1 test in 1.009s | OK restored=True
   !!! MUTANT SURVIVED
M16 transform applied to scroll bodies too                             exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M17 no outside-window check                                            exit=1 Ran 2 tests in 2.510s | FAILED (failures=2) restored=True
M18 write store overwritten at begin                                   exit=1 Ran 1 test in 1.005s | FAILED (failures=1) restored=True
M19 replay reads one store for every case (k1)                         exit=1 Ran 1 test in 1.510s | FAILED (failures=1) restored=True
M20 record-on-miss forwards hits                                       exit=1 Ran 1 test in 1.511s | FAILED (failures=1) restored=True
```
Two mutants survived the first run, and both were fixed:
- **M6** (listener dropped from the key): the two fake upstreams answered byte-identical bodies, so the test could
  not tell them apart. Each fake upstream now carries a label, and the test asserts the two answers differ.
- **M15** as first written (`raw = transformed` inside `_forward`) was an equivalent mutant: the entry is built
  before the forward. It was replaced by a real one that overwrites the stored request with the transformed body.
  M21 was added (key computed on the transformed body).

Pre-fix-round run of all 22 mutants (M22 added with the `internal` catch-all; superseded by the fix-round checker below) (`q1e1/mutation_final.log`); every mutant was killed and
every file restored (`sha256sum -c`: all three `OK`):
```
M1 admit a write route (POST points/* prefix)                          exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M2 PUT verb not checked for writes (PUT points admitted as POST)       exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M3 canned index forwarded instead of answered                          exit=1 Ran 1 test in 1.005s | FAILED (failures=1) restored=True
M4 an admitted read dropped (exists)                                   exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M5 key without the path                                                exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M6 key without the endpoint (listener)                                 exit=1 Ran 1 test in 1.510s | FAILED (failures=1) restored=True
M7 key without the query string                                        exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M8 cursor never advances (repeats answer the first recording)          exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M9 past-count answers the last recording                               exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M10 unknown answered empty 200                                         exit=1 Ran 1 test in 1.008s | FAILED (failures=1) restored=True
M11 transform does not recurse into nested prefetch                    exit=1 Ran 1 test in 1.505s | FAILED (errors=1) restored=True
M12 transform ignores a single-object prefetch                         exit=1 Ran 1 test in 1.005s | FAILED (errors=1) restored=True
M13 transform replaces params (drops the quantization rescore)         exit=1 Ran 1 test in 1.005s | FAILED (errors=1) restored=True
M14 top-level params not transformed                                   exit=1 Ran 1 test in 1.005s | FAILED (errors=1) restored=True
M15 transformed body stored instead of the untouched one               exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M16 transform applied to scroll bodies too                             exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M17 no outside-window check                                            exit=1 Ran 2 tests in 2.509s | FAILED (failures=2) restored=True
M18 write store overwritten at begin                                   exit=1 Ran 1 test in 1.005s | FAILED (failures=1) restored=True
M19 replay reads one store for every case (k1)                         exit=1 Ran 1 test in 1.510s | FAILED (failures=1) restored=True
M20 record-on-miss forwards hits                                       exit=1 Ran 1 test in 1.511s | FAILED (failures=1) restored=True
M21 key on the transformed body                                        exit=1 Ran 1 test in 1.009s | FAILED (failures=1) restored=True
M22 no catch-all: an internal error drops the connection               exit=1 Ran 1 test in 1.505s | FAILED (errors=1) restored=True
```

## Probes

All docker calls ran under `timeout`. Every production access was read-only (`docker port`/`inspect`/`network
inspect`, TCP connects without bytes). Beyond those, only three requests reached production: the two tiny
chain-smoke calls below, and one `GET /` to production Qdrant to read its version (item 7).

1. **Production reranker published port** (`q1e1/probe_reranker_port.log`): `docker port jina-reranker-m0` →
   `8000/tcp -> 0.0.0.0:8002` (and `[::]:8002`). PortBindings `{"8000/tcp":[{"HostIp":"","HostPort":"8002"}]}`.
   jina-hf-runtime is on 8081. From the host, `127.0.0.1:8002` is REACHABLE. This matches the reviewer's 8002 and is
   `q1e-model-host`'s rerank upstream.
2. **R1, profile up** (`q1e1/probe_r1_host.log`):
   - `docker port ragflow-go-egress-q1e-model-1` is empty (nothing published).
   - REACHABLE: `127.0.0.1:18111` and `127.0.0.1:18112` (q1e-model-host data ports).
   - blocked: `127.0.0.1:18101/18102/18199`.
   - The host control port answered `state`; a POST to the host data port with the class off answered `403` with
     `X-Q1e-Failure: refused`.
   - **Finding:** the host reaches `q1e-model` by its bridge IPs (`172.25.0.2:18101/18102`, `172.26.0.3:18101/18102`
     REACHABLE). This is not specific to q1e. The same holds for the existing internal lab networks (`qdrant-go
     172.20.0.2:6333`, chat-stub `172.24.0.2:18090` REACHABLE from the host). Docker's `internal` blocks routing
     out of the network, not host-to-bridge traffic. So "q1e-model unreachable from the host" holds for published
     ports only. The production harness stays on `127.0.0.1` through its socket allowlist (Q1-e2), and the L14
     amendment says so.
3. **L14, profile up** (`q1e1/l14_probes.sh up`, `q1e1/l14_probes_up.log`, 542 blocked, 0 unexpected).
   - **api** (probe container on `qdrant-go-private` + `model-egress` + `q1e`):
     - REACHABLE: `q1e-model:18101`, `q1e-model:18102`, `172.25.0.2:18101/18102` and `model-egress:18080`;
     - blocked: the q1e-model control port, both forwarders by name and by both IPs (q1e-egress and production
       network), every production container IP at 6333/3306/6379/9000/9380/8080/8000, every gateway (including the
       q1e ones) at the published ports, production names, and `1.1.1.1:443/80` and `8.8.8.8:53`.
   - **ingestor** (real container; the index sidecar is its child, L22):
     - REACHABLE: `model-egress:18080` only;
     - blocked: `q1e-model` by name and by both IPs, both forwarders by name and by IPs, and all production targets.
   - **q1e-model** (real container):
     - REACHABLE: `q1e-embed-egress:18080`, `q1e-rerank-egress:18080` and their IPs only;
     - blocked: `model-egress:18080`/jina-egress IP, `qdrant-go`, `mysql-go`, chat-stub, the api (`172.20.0.8:9380`,
       `ragflow-api:9380`), and all production targets.
   - The forwarders' logs show no dial errors.
4. **Chain smoke** (`q1e1/chain_smoke.log`, beyond the brief's list; one tiny call per upstream):
   - **Lab side, record.** `q1e-model` in `record` to store `e1smoke-M`, window `e1`, called from a container on
     `q1e`:
     - `/embed` with model `jina-embeddings-v4` went through `q1e-embed-egress` to jina-hf-runtime, which answered
       400 `Model mismatch: runtime serves 'jinaai/jina-embeddings-v4'`. That is a real upstream answer, stored as
       is: the name was my probe's, not the lab instance's.
     - `/score` went through `q1e-rerank-egress` to jina-reranker-m0: 200 with a score.
     - `POST /v1/models` was refused 403 and counted.
     - The `end` summary shows forwarded 2, refused 1, and both entries persisted. The container stderr has
       elapsed_ms and attempt per call (`q1e1/q1e_model_container_stderr.log`).
   - **Production side, replay.** The host `q1e-model-host` replayed from the container-written `e1smoke-M` into a
     log store `e1smoke-H`:
     - the first `/embed` answered the recorded 400 (status kept);
     - the second identical `/embed` failed 500 `past_count`;
     - `/score` answered 200.
   - Both store files are copied into `q1e1/`, and the throwaway stores were then removed from `.runtime`.
5. **Profile stopped** (`q1e1/profile_stop.log`): `compose --profile q1e rm -sf` the three services, then
   `docker network rm` both networks. Afterwards 0 q1e containers, and `jina-egress` is still up (5 days).
   `l14_probes.sh down` (`q1e1/l14_probes_down.log`, 336 blocked, 0 unexpected), from the real api and the real
   ingestor. The script's down phase hardcodes this run's former q1e IPs (`172.25.0.2`, `172.26.0.2-4`,
   `172.18.0.18/19`); a later run must take them from its own up-phase log:
   - 0 q1e networks present;
   - REACHABLE: `model-egress:18080` only;
   - blocked: q1e names and former IPs, and all production targets.

   From the host after the stop, `127.0.0.1:18111/18112/18198` and the former bridge IPs are blocked. The host
   process `q1e-model-host` was stopped.

The lab default topology was never changed, so no retrieval-smoke re-run was needed. The api and ingestor were not
recreated (both `Up 3 hours` throughout).

## L14 amendment

Added to `docs/develop/go_lab_rebase_prompt.md` as "Q1-e amendment" at the end of L14:
- the q1e path is oracle-window only;
- the two networks and who joins them, and the two single-destination forwarders;
- `q1e-model` does not join `model-egress`; its listeners and loopback-only control;
- `q1e-model-host` and its single upstream `127.0.0.1:8002`;
- the oracle-window conf (two endpoints, `base_url`, empty `api_key`, backup and restore, smoke);
- the probe set (up and after stop);
- the host-to-bridge-IP fact.

## UNVERIFIED / open

- The api-side probe from inside the real api with `compose.go-app.q1e.yml` applied (item 13). It ran from an
  equivalent probe container.
- The lab Qdrant proxy container deployment (lab side on `qdrant-go-private`) is not defined in compose in Q1-e1.
  The program supports it (`serve --listen 0.0.0.0:16333 --upstream http://qdrant-go:6333 --control 16399`), but
  where its definition lives (with the lab yaml change) belongs to Q1-e2, together with the api recreate.
- The production harness's adapters, socket allowlist and proof set are Q1-e2. The proxy's `ro` host deployment
  was not started against production Qdrant in Q1-e1.
- The model server never flags slow calls (V3 names Qdrant calls only). Model latency is logged only.

## Fix round 1 (review `review_q1e1.md`, codex gpt-6.1-sol, SHIP WITH FIXES; 2026-10-11)

Each finding was checked against the code before it was fixed. No commit, no api or ingestor recreate, no
production write. The q1e profile was started again for the F11 and F1 probes, then stopped and its networks
removed.

| id | change | test / mutant | evidence |
|---|---|---|---|
| F1 | The `q1e-model` compose comment no longer says "not reachable from the host": nothing is published, but host processes reach its bridge IPs, and the harness allowlist keeps the production harness on 127.0.0.1. L14 Q1-e amendment: under the override, the api (`:9380`) and admin (`:9381`) listen on `ragflow-go-lab_q1e` and `q1e-model` can reach them; this reach is declared, not blocked. `compose.go-app.q1e.yml` says the same. `l14_probes.sh up` now detects whether the real api is on q1e. If it is, it probes from the real api container (not the stand-in) and expects the api's q1e IP at `:9380`/`:9381` to be REACHABLE from `q1e-model`. If not, it blocks `172.20.0.8:9380/9381`, `ragflow-api:9380` and `api:9380/9381`. Q1-e2 re-runs it with the override applied (L14 says so). The override was not applied | probe script | `q1e1/l14_probes_up_fix1.log` (api not on q1e: 545 blocked, 0 unexpected); `q1e1/l14_probes_down_fix1.log` (336 blocked, 0 unexpected) |
| F2 | `close_window` writes every store first and clears the window only after all writes succeed. Stores already written are not rewritten on a retry (`Window.committed`). `control()` catches every other exception into `500 {"error", "window"}` with counter `control_error`; the window stays open, so `end(k)` can be retried. Store JSON is written ASCII (`ensure_ascii=True`), so a lone surrogate in a canonical body is persisted | `test_a_failed_end_keeps_the_window_and_a_retry_persists_it` (first write raises `OSError(28)`: end gives 500, window still `k`, counter 1; the retry gives 200 and the file has the entry); `test_a_lone_surrogate_in_a_body_is_persisted_and_replayed`; mutants M29 (window cleared before write), M30 (`ensure_ascii=False`), M33 (no control catch-all) | killed, below |
| F3 | Successful and failed upstream calls go through one `_timed` record, which carries the case, counts `slow` above `slow_ms`, and lists the call in the window's `slow` with its error. A `BrokenPipeError`/`ConnectionResetError` while writing the answer is recorded as `client_gone` (counter plus window failure, with the case); the upstream answer stays in the store | `test_a_failed_upstream_call_is_timed_flagged_and_carries_the_case` (closed port gives 502 `upstream_error`, slow 1, case `k`); `test_a_client_that_hangs_up_is_recorded_as_client_gone` (handler with a write side that raises `BrokenPipeError`); mutants M24, M31, M32 | killed |
| F4 | The checker first runs a green baseline: all pinning tests on the unmutated copy must print `Ran N` and `OK`. A mutant counts as KILLED only with a non-zero exit, `FAILED (` and `Ran N` (N = number of named tests). SURVIVED needs `OK` with the same `Ran N`. Anything else is INCONCLUSIVE. Exit codes: 0 all killed, 1 a survivor, 2 baseline not green or a result inconclusive. `docker run --pull never` | negative check with a missing image: BASELINE INCONCLUSIVE exit=125, checker exit 2 | `q1e1/mutation_checker_negative.log` |
| F5 | The live tree is never mutated. The checker copies the test, the three harness files and `internal/forkquery/gateway.go` into a temp directory laid out like the repository (mode 755/644), mounts it read-only at `/q1emut` in a throwaway lab-runtime container, and mutates only the copy. The copy is restored from memory in `finally` after each mutant, and the temp dir is removed in `finally`. At the end it checks that the live files' sha256 are unchanged (otherwise exit 2) | `live tree unchanged: True` | `q1e1/mutation_fix1.log` |
| F6 | Q1-e2 driver contract written (section below) | — | — |
| F7 | `test_the_canned_index_answer_is_the_go_gateways_literal` extracts the `w.Write([]byte(`…`))` literal inside `answerIndex` in `internal/forkquery/gateway.go` and asserts it equals `qp.INDEX_ANSWER`. It skips only where gateway.go is not mounted, which is the lab-runtime README suite (`/sidecar` holds only vision_sidecar). It asserts on the host run and in the mutation checker, whose copy includes gateway.go | M34 (the proxy constant changed) | killed |
| F8 | Mutants added: M23 fallback route scoping (the fallback test now also asserts that an unlisted recorded route answers from L, then `past_count`); M24 slow flag; M25 mode change during an open window; M26 end overwrite (`os.link` replaced by `os.replace`); M27 refusal status 403; M28 refusal `X-Q1e-Failure` header. Also M29–M34 above | — | all killed |
| F9 | `write_json_exclusive`: a temp name of uuid4 plus pid, opened with `"x"`, fsync, then `os.link(tmp, path)`, which fails if the path exists; the temp file is removed in `finally` | `test_end_never_overwrites_a_store_that_appeared_meanwhile` (a file written between begin and end: end gives 500, the window stays open with its entry, the foreign file is untouched, no temp file is left); M26 | killed |
| F10 | First sentence of the L14 amendment: the oracle-window provider instances point at `q1e-model`; the api's `model-egress:18080` reach is unchanged | — | text |
| F11 | `q1e-model` now runs as `1000:1000` on the image's `/usr/bin/python3` (3.12.3; runnable by uid 1000, unlike `/lab-python`, which links under `/root`). The `/lab-python` mount is dropped. The server is stdlib-only and the suite passes on 3.12 as uid 1000. Store files now belong to uid 1000, the same as `q1e-model-host` | test run on the image interpreter (below); live check: `id` in the container gave uid 1000, and an empty record window wrote `fix1-uid/e0.json` owned by 1000:1000 (removed afterwards) | `q1e1/q1e_model_uid_fix1.log`, `q1e1/tests_fix1.log` |

### Test runs after the fixes
```
$ (host python3 3.10) python3 -B -m unittest test_q1e_servers
Ran 30 tests in 35.667s

OK
$ (lab runtime /lab-python 3.13, README docker command) -m unittest test_q1e_servers
Ran 30 tests in 37.625s

OK (skipped=1)
$ (q1e-model interpreter: image /usr/bin/python3 3.12 as 1000:1000) -m unittest test_q1e_servers
Ran 30 tests in 36.250s

OK (skipped=1)
```
The one skip in the lab-runtime and image runs is the F7 gateway-literal test (gateway.go is not mounted there).
The host run and the mutation checker assert it.

Full README suite (lab runtime, all 17 modules, after the fixes):
```
Ran 431 tests in 1122.192s
OK (skipped=3)
exit=0
```
(`q1e1/full_suite_fix1_tail.log`; the third skip, beyond the two of the first run, is the F7 test.)

### Mutation check (fixed checker: baseline plus 34 mutants on a temp copy)
```
BASELINE (24 pinning tests, unmutated copy)                                GREEN exit=0 Ran 24 tests in 27.084s | OK
M1 admit a write route (POST points/* prefix)                              KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M2 PUT verb not checked for writes (PUT points admitted as POST)           KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M3 canned index forwarded instead of answered                              KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
M4 an admitted read dropped (exists)                                       KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M5 key without the path                                                    KILLED exit=1 Ran 1 test in 1.010s | FAILED (failures=1)
M6 key without the endpoint (listener)                                     KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M7 key without the query string                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M8 cursor never advances (repeats answer the first recording)              KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M9 past-count answers the last recording                                   KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M10 unknown answered empty 200                                             KILLED exit=1 Ran 1 test in 1.509s | FAILED (failures=1)
M11 transform does not recurse into nested prefetch                        KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M12 transform ignores a single-object prefetch                             KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M13 transform replaces params (drops the quantization rescore)             KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M14 top-level params not transformed                                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M15 transformed body stored instead of the untouched one                   KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M16 transform applied to scroll bodies too                                 KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M17 no outside-window check                                                KILLED exit=1 Ran 2 tests in 2.509s | FAILED (failures=2)
M18 write store overwritten at begin                                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M19 replay reads one store for every case (k1)                             KILLED exit=1 Ran 1 test in 1.511s | FAILED (failures=1)
M20 record-on-miss forwards hits                                           KILLED exit=1 Ran 1 test in 1.512s | FAILED (failures=1)
M21 key on the transformed body                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M22 no catch-all: an internal error drops the connection                   KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M23 fallback answers any route, not only the listed ones                   KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M24 slow flag never set                                                    KILLED exit=1 Ran 2 tests in 2.011s | FAILED (failures=2)
M25 mode change accepted while a window is open                            KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M26 end overwrites a store that appeared meanwhile                         KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M27 refusal answered 500 instead of 403                                    KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
M28 refusal without the X-Q1e-Failure header                               KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M29 window cleared before the stores are written                           KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M30 stores written with ensure_ascii=False                                 KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M31 a failed upstream call is only logged (no case, no slow)               KILLED exit=1 Ran 1 test in 1.004s | FAILED (failures=1)
M32 a client that hangs up is not recorded                                 KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M33 control without the catch-all (a write error drops the connection)     KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M34 canned index answer diverges from the Go gateway literal               KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
live tree unchanged: True 
exit=0
```
Negative check of the checker (F4):
```
$ Q1E_MUTATION_IMAGE=q1e-no-such-image:none python3 q1e_mutation_check.py M1
BASELINE (1 pinning tests, unmutated copy)                                 INCONCLUSIVE exit=125 
Unable to find image 'q1e-no-such-image:none' locally
docker: Error response from daemon: pull access denied for q1e-no-such-image, repository does not exist or may require 'docker login': denied: requested access to the resource is denied

Run 'docker run --help' for more information
exit=2
```

## Q1-e2 driver contract (F6; superseded by the revised contract in Fix round 2)

Behind the Go gateway, a proxy miss or refusal reaches the fork worker as an ordinary backend error (a 500 or 403
without `X-Lab-Refusal`). The fork's retry and swallow sites can turn it into a code-0 answer with fewer chunks
(QUERY.md: a 500 on a text collection's `exists` answers code 0 with no chunks). "Never an empty answer" therefore
holds at the proxy, not at the API. The driver enforces:
1. **A case passes only if every server's `end(k)` summary has `failures == []`.** `client_gone` counts as a failure,
   and so does a `slow` entry carrying an error. Otherwise the case is failed, whatever the API answered.
2. **Process counters do not change between cases.** The driver reads `GET /_q1e/state` from every proxy and model
   server after `end(k)` and before `begin(k+1)`. Any change in `refused`, `unknown`, `past_count`,
   `outside_window`, `upstream_error`, `no_upstream`, `internal`, `client_gone`, `control_error` or
   `control_refused` fails the run: a request arrived outside any window, or a late request arrived after `end(k)`.
3. **The proxies never set `X-Lab-Refusal`.** Their misses must not look like a gateway refusal. A gateway refusal
   seen by the worker is a lab (gateway) result. A proxy failure is a harness failure, detected only through rules
   1 and 2, never through the API answer.
4. **`end(k)` answers 500 when a store write fails; the window stays open.** The driver retries `end(k)` after
   fixing the cause, and does not begin the next case until `end(k)` answers 200.
5. Rule 1 also covers V3: a case with any `slow` entry is flagged per v2.2 V3.

## Fix round 2 (review `review_q1e1_fix.md`, codex gpt-6.1-sol, SHIP WITH FIXES; 2026-10-11)

This round keeps the window logic small and closed. A window is OPEN, then CLOSING, then gone. CLOSING starts at
the first `end(k)` and refuses every data request. One snapshot is frozen once, and every `end(k)` (first or
retry) publishes that same snapshot. Compose, networks and probes did not change, so no container or probe was
re-run.

| id | change | test | mutants |
|---|---|---|---|
| N1 | The first `end(k)` sets `closing` under the lock. From then on, every data request of any mode is refused: 500, `X-Q1e-Failure: closing`, counter `closing`, recorded as a late failure of k. After the drain (N2), `end` freezes `w.snapshot = {summary, entries per store}`, with the summary computed once. Each `end(k)` call publishes only the snapshot's stores not yet in `w.published`, and returns the frozen summary. A failed write gives 500 `control_error`; the window stays closing and `begin(k+1)` is refused (409) until an `end(k)` succeeds | `ModelServerTests.test_end_freezes_the_window_and_a_retry_publishes_the_snapshot`: two write stores, M1 publishes and R1 fails (500, window `k`); a late `/embed` gets 500 `closing` and never goes upstream; `begin(k2)` gets 409. The retry gives 200, and both files hold 1 entry each with the identical summary, which equals the retry's summary (`entries {M1:1, R1:1}`). `late_failures` holds the `closing` refusal, and process counter `closing` is 1 | M35 (no freeze), M36 (snapshot recomputed per call), M29 (window cleared before publishing) |
| N3 | `write_json_exclusive` treats the store as published once `os.link` succeeds. A failure to remove the temp file is logged (`warning: temp file not removed`), never raised. The caller then marks the store published | `test_a_temp_file_cleanup_error_never_fails_a_published_store`: `os.unlink` of the temp file raises `PermissionError`; end gives 200, the store has 1 entry, the warning is logged, the window is closed | M39 |
| N2 | `handle()` captures the originating case under the lock, increments that window's `inflight` counter, and returns the case. The handler writes the answer, calls `note_client_gone(case, …)` on `BrokenPipe`/`ConnectionReset`, and calls `request_done(case)` in `finally`. `end(k)` waits on a Condition until `inflight == 0`, bounded by `DRAIN_S` = 5 s, before freezing. The summary reports `inflight_at_close`. `_record(case, …)` puts a failure into that case's window only if the window is still that case and not yet frozen (a `client_gone` is still accepted during the drain). Otherwise the failure goes into the process's `late[case]` list (`"-"` outside any window), never into another case's window | `test_end_waits_for_an_answer_in_flight_so_its_client_gone_lands_in_its_case`: `end(k)` is still waiting after 0.5 s and state shows `closing`; on release, `client_gone` lands in k's summary, with `inflight_at_close 0` and no late failures. `test_a_client_gone_after_a_timed_out_drain_goes_to_its_own_case_late_list`: with drain 0.3 s, the summary has `inflight_at_close 1`; `begin(k2)`, then release: k2's summary has no failures, and `late == {"k": 1}` | M37 (no drain wait), M38 (attributed to whatever window is open) |
| N5 | `begin(k)` and `end(k)` return `process: {counts, late}`, read under the lock in the same critical section as the transition. New `GET /_q1e/counts` (and `ctl counts`) returns the same snapshot | `test_counter_snapshots_at_end_and_begin_show_a_request_between_cases`: a request between `end(k1)` and `begin(k2)` shows as the delta `{outside_window: 1}` and `late {"-": 1}`; `/_q1e/counts` equals `begin`'s snapshot | M40 |
| N4 | The checker runs `unittest -v`. KILLED requires, for every named test, a `FAIL:`/`ERROR:` header for that exact test id and a traceback frame `File "…test_q1e_servers.py", line N, in <method>`, on top of the non-zero exit, `FAILED (` and `Ran N`. `Failed to import test module`, `_FailedTest` or `unittest.loader` in the output means INCONCLUSIVE, and so does any other output shape. The baseline now covers all 30 pinning tests. M11–M14, M22, M26 and M33 re-classify as KILLED under the new rule (all fail inside their test bodies). M29 and M32 were re-targeted to the changed code | an import-breaking copy (`this is not python` appended to `q1e_common.py`) gives INCONCLUSIVE (`q1e1/mutation_loader_negative.log`) | — |
| N6 | `client_gone` is documented as best effort in the module docstring, in `note_client_gone`, and in the driver contract. V3 timeout candidates: a call at or above `MARGIN_MS` = 8000 (`min(8000, slow_ms)`), any upstream exception, or any attempt beyond the first. Each is counted (`timeout_candidate`) and listed in the summary's `timeout_candidates` with its reasons; `client_gone` is added when present | `test_timeout_candidates_margin_retry_and_error`: with margin -1 the reasons are `[["margin"], ["margin","retry"]]` with no slow entries; at the default margin, `[["retry"]]`; the proxy's margin is 8000. The existing `test_a_failed_upstream_call_is_timed_flagged_and_carries_the_case` covers the error path | M41 (no margin), M42 (no retry); M31 (error path) |

### Test runs after fix round 2
```
$ (host python3 3.10) python3 -B -m unittest test_q1e_servers
Ran 36 tests in 42.757s

OK
$ (lab runtime /lab-python 3.13, README docker command) -m unittest test_q1e_servers
Ran 36 tests in 44.232s

OK (skipped=1)
$ (q1e-model interpreter: image /usr/bin/python3 3.12 as 1000:1000) -m unittest test_q1e_servers
Ran 36 tests in 42.793s

OK (skipped=1)
```
(The skip is the F7 gateway-literal test, as before.)

Full README suite (lab runtime, all 17 modules; `q1e1/full_suite_fix2_tail.log`):
```
Ran 437 tests in 1124.149s
OK (skipped=3)
exit=0
```

### Mutation check (new N4 criterion: baseline plus 42 mutants on a temp copy)
```
BASELINE (30 pinning tests, unmutated copy)                                GREEN exit=0 Ran 30 tests in 33.189s | OK
M1 admit a write route (POST points/* prefix)                              KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M2 PUT verb not checked for writes (PUT points admitted as POST)           KILLED exit=1 Ran 1 test in 1.007s | FAILED (failures=1)
M3 canned index forwarded instead of answered                              KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
M4 an admitted read dropped (exists)                                       KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M5 key without the path                                                    KILLED exit=1 Ran 1 test in 1.509s | FAILED (failures=1)
M6 key without the endpoint (listener)                                     KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M7 key without the query string                                            KILLED exit=1 Ran 1 test in 1.508s | FAILED (failures=1)
M8 cursor never advances (repeats answer the first recording)              KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M9 past-count answers the last recording                                   KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M10 unknown answered empty 200                                             KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M11 transform does not recurse into nested prefetch                        KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M12 transform ignores a single-object prefetch                             KILLED exit=1 Ran 1 test in 1.506s | FAILED (errors=1)
M13 transform replaces params (drops the quantization rescore)             KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M14 top-level params not transformed                                       KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M15 transformed body stored instead of the untouched one                   KILLED exit=1 Ran 1 test in 1.010s | FAILED (failures=1)
M16 transform applied to scroll bodies too                                 KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M17 no outside-window check                                                KILLED exit=1 Ran 2 tests in 2.512s | FAILED (failures=2)
M18 write store overwritten at begin                                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M19 replay reads one store for every case (k1)                             KILLED exit=1 Ran 1 test in 1.511s | FAILED (failures=1)
M20 record-on-miss forwards hits                                           KILLED exit=1 Ran 1 test in 1.512s | FAILED (failures=1)
M21 key on the transformed body                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M22 no catch-all: an internal error drops the connection                   KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M23 fallback answers any route, not only the listed ones                   KILLED exit=1 Ran 1 test in 1.511s | FAILED (failures=1)
M24 slow flag never set                                                    KILLED exit=1 Ran 2 tests in 2.011s | FAILED (failures=2)
M25 mode change accepted while a window is open                            KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M26 end overwrites a store that appeared meanwhile                         KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M27 refusal answered 500 instead of 403                                    KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M28 refusal without the X-Q1e-Failure header                               KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M29 window cleared before the stores are written                           KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M30 stores written with ensure_ascii=False                                 KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M31 a failed upstream call is only logged (no case, no slow)               KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M32 a client that hangs up is not recorded                                 KILLED exit=1 Ran 1 test in 1.007s | FAILED (failures=1)
M33 control without the catch-all (a write error drops the connection)     KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M34 canned index answer diverges from the Go gateway literal               KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
M35 no freeze: a closing window still accepts requests                     KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M36 snapshot recomputed on every end call                                  KILLED exit=1 Ran 1 test in 2.009s | FAILED (failures=1)
M37 end does not wait for answers in flight                                KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M38 a failure is attributed to whatever window is open                     KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M39 a temp cleanup error fails the published store                         KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M40 begin answers no counter snapshot                                      KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M41 no margin timeout candidate                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M42 no retry timeout candidate                                             KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
live tree unchanged: True 
exit=0
```
Loader-error negative check (N4):
```
# N4 negative check: syntax error appended to the copy of q1e_common.py
import-breaking mutant -> INCONCLUSIVE exit=1 
stderr tail:
    import q1e_common as qc  # noqa: E402
    ^^^^^^^^^^^^^^^^^^^^^^^
  File "/q1emut/vision_sidecar/harness/q1e_common.py", line 637, in <module>
    this is not python
    ^^^^
NameError: name 'this' is not defined. Did you forget to import 'this'?
```

## Q1-e2 driver contract (revised in fix round 2; superseded by the revised contract in Fix round 3)

Behind the Go gateway, a proxy miss or refusal reaches the fork worker as an ordinary backend error (a 500 or 403
without `X-Lab-Refusal`). The fork's retry and swallow sites can turn it into a code-0 answer with fewer chunks.
"Never an empty answer" therefore holds at the proxy, not at the API. Harness failures are detected only by these
rules, never from the API answer:
1. **Clean summary.** A case k passes only if, for every proxy and model server of the phase, `end(k)` answers 200
   with `summary.failures == []`, `late_failures == []` and `summary.inflight_at_close == 0`.
2. **Counter boundary.** Let `E_k` be the `process` snapshot in `end(k)`'s answer and `B_{k+1}` the one in
   `begin(k+1)`'s answer, per server. Any difference in `counts` (`refused`, `unknown`, `past_count`,
   `outside_window`, `closing`, `upstream_error`, `no_upstream`, `internal`, `client_gone`, `control_error`, …) or in
   `late` between `E_k` and `B_{k+1}` fails case k. Something arrived between the cases: a late retry of case k, or
   a `client_gone` recorded in `late[k]`. After the last case, the driver waits a settle delay (≥ `DRAIN_S` plus
   production's client timeout, i.e. ≥ 15 s), reads `GET /_q1e/counts`, and compares it with `E_last` in the same
   way. `control_refused` is excluded only for refusals the driver itself caused and logged.
3. **The proxies never set `X-Lab-Refusal`.** A gateway refusal seen by the worker is a lab result. A proxy failure
   is a harness failure and is seen only through rules 1 and 2.
4. **A failed `end(k)`** answers 500 with the window still closing, refusing data and `begin`. The driver fixes the
   cause and retries `end(k)`. The retry publishes the frozen snapshot and returns the same summary. Requests
   refused during closing appear in `late_failures` and fail k under rule 1.
5. **V3.** A case is flagged when its summary has any `timeout_candidates` entry (a call ≥ 8 s, an upstream
   exception, an attempt > 1) or any `slow` entry (> 10 s), or `client_gone` in failures. `client_gone` is best
   effort: most client-side timeouts do not produce one, and the margin and retry candidates are what catch them.

## Fix round 3 (review `review_q1e1_fix2.md`, codex gpt-6.1-sol, SHIP WITH FIXES; 2026-10-12)

This round fixes the window logic by construction instead of patching symptoms. Two root causes: the window
tolerated concurrent control calls and matched requests by case string, and "retry" was inferred server-side from
one side's occurrence count. Now each window has one closing owner and a generation token, and the server records
occurrence facts and no longer judges retries. Only `q1e_common.py`, `test_q1e_servers.py` and
`q1e_mutation_check.py` changed. `q1e_qdrant_proxy.py`/`q1e_model_server.py` needed no change, because the new wait
hook is a `Core` attribute and `build_core` is unchanged. No compose, container or stack change.

| id | change | test | mutants |
|---|---|---|---|
| N7 | One closing owner. `Window.closer` is set by the first `end(k)` for the length of its drain. Another `end(k)` while it is set answers **409** `end_busy` (new counter; `control_error` is not touched; the payload keeps `window`). The wait point is `Core.drain_wait` (default `Condition.wait`, injectable). After every wait, the closer rechecks `self.window is w` and otherwise answers 409 "window k was closed by another end". The snapshot is set only if `w.snapshot is None`, and `self.window` is cleared only if it `is w`. A retry after a store-write failure (snapshot frozen, no active closer) still publishes the frozen snapshot's unpublished stores (fix-round-2 behaviour unchanged). `control()` gained an `except Failure` that answers the failure's status and counter | `test_a_second_end_while_the_first_drains_is_refused_and_the_next_window_is_intact` (deterministic: the hook sets an Event under the lock before the real wait, so end#2 runs only once end#1 is inside the wait; end#2 gets 409 "closing in progress", `end_busy 1`, `control_error 0`; release; end#1 200 with k's `client_gone`; `begin(k2)` window open, not closing, inflight 0, 1 entry; stores `L/k` 2 entries, `L/k2` 1). Defence in depth behind the 409, where the hazard is injected because the 409 makes it unreachable through the API: `test_a_closer_whose_window_was_replaced_during_the_drain_stops_and_never_touches_the_new_one` (the hook closes k and begins k2 after the wait: 409, k2 intact and empty, `L/k.json` not written), `test_a_snapshot_frozen_during_the_drain_is_kept` (the hook freezes a foreign snapshot: end publishes and returns exactly that), `test_end_clears_only_its_own_window` (a patched writer begins k2 after publishing k: k2 stays open) | M43 (no 409), M44 (no window-is-w recheck), M36 retargeted (snapshot only if None), M45 (clear only if w) |
| N8 | `Window.token = (gen, case)`, `gen` incremented by every `begin`. `handle()` returns the token, and `request_done`, `note_client_gone` and `_record` match through the single site `_mine(token)` (`w.token == token`). A failure whose window is gone or frozen goes to `late[token case]`. Case-id reuse stays allowed (modes switch at runtime and P1/P2/P4 reuse ids) | `test_a_straggler_of_an_earlier_window_with_the_same_case_id_never_touches_the_new_one`: pass mode, drain 0.3 s, `end(k)` with one answer in flight (`inflight_at_close 1`), `begin(k)` again with its own answer in flight. The old answer's `client_gone` lands in `late["k"]`, and the new window keeps `inflight 1` and `failures []`. The new answer's own `client_gone` lands in the new summary, with `inflight_at_close 0` | M46 (match on the case string); M38 retargeted (`_record` uses `self.window` instead of `_mine`) |
| N9 | `handle()` wraps its body in `except BaseException: self.request_done(token); raise`, because the caller never receives the token when `handle()` raises | `test_an_exception_escaping_handle_releases_the_inflight_slot`: the log callback raises `OSError` during a refusal's `_record`. `handle()` raises, `window.inflight == 0`, and `end` reports `inflight_at_close 0` | M47 |
| N12 | The 411 (chunked) and 413 (oversize) branches call `Core.refuse_unread(...)`, which `_record`s a `refused` failure under the lock against the current window's token (into a closing window's late list, like any refusal). It then answers with `close_connection = True`, because the body was never read and keep-alive would parse it as the next request | `test_chunked_and_oversize_refusals_are_failures_of_the_window`: a chunked POST gets 411 and a `Content-Length` of `MAX_BODY+1` gets 413, both with `X-Q1e-Failure: refused`. `summary.failures` holds both as `("refused", "k", path)`, `counts.refused` is 2, and nothing goes upstream | M48 |
| N11 + N10 | The `retry` timeout-candidate reason is deleted. `_timed` keeps per-call facts only: `margin` (≥ `MARGIN_MS`) and `error` (upstream exception), plus `attempt` (= the key's occurrence n) in the logged record. New `Window.occurrences`: `_occurred` appends one record per keyed answer in a window, whatever its source or outcome: `{key, occurrence, endpoint, method, path, query, status, latency_ms, source, failure}`. `source` is `upstream`, `replay:<store>`, `fallback:<store>/<case>` or `canned`, or `null` for a replay miss. `_forward` writes `source`/`elapsed_ms` into the entry on success and on error. The summary carries `occurrences`. Requests refused before keying (closing, refused route, outside window) produce no occurrence record; they are failures. `client_gone` stays a failure, not a candidate: it was never in `timeout_candidates` in code, and rule 1/V3 below cover it | `test_timeout_candidates_are_per_call_facts_and_repeats_are_occurrence_records` (renamed from `…margin_retry_and_error`): margin −1 gives `[["margin"],["margin"]]`. At the default margin, two identical successful GETs give `timeout_candidates == []` and two occurrence records (n 1 and 2, 200, `upstream`, one key, integer latency). `test_replayed_answers_and_their_failures_are_occurrence_records`: a replay hit gives `(1, 200, "replay:L", None, 0)` and the past-count gives `(2, 500, None, "past_count", 0)`. `test_an_upstream_error_is_an_occurrence_with_its_status`: pass mode with a dead upstream gives `(502, "upstream", "upstream_error")` and candidate `["error"]` | M42 replaced (retry verdict reintroduced: killed by the two-identical-GETs assertion), M49 (occurrence records dropped), M50 (replayed answers not recorded); M41 retargeted to the renamed test |

Mutant anchors: M32 now matches `note_client_gone(token, …)`, and M37 the re-indented drain loop. M36 now targets the
inner `if w.snapshot is None` and pins only the injected-snapshot test. The outer `if w.snapshot is None` (skip the
drain on a retry) can no longer recompute a snapshot by itself, because the inner check guards it, so an outer-only
mutant would be equivalent. M22 and M35 kept their text. Before the docker run, a host check confirmed that every one
of the 50 anchors occurs exactly once and that each mutated file parses.

### Test runs after fix round 3 (`q1e1/tests_fix3.log`)
```
$ (host python3 3.10.12) cd vision_sidecar && python3 -B -m unittest test_q1e_servers
----------------------------------------------------------------------
Ran 45 tests in 51.091s

OK
exit=0
```
The lab-runtime and q1e-model interpreter runs and the full README suite were not re-run this round (no containers
this round). The mutation checker's baseline runs the 38 pinning tests under `/lab-python` 3.13 (below). The checker
starts a throwaway `docker run --rm --network none` container from the existing `ragflow-go-lab-app:local` image,
mounting the temporary copy read-only and using `--volumes-from ragflow-go-app-ingestor-1`. It does not start, stop
or modify any lab or production container.

### Mutation check (baseline plus 50 mutants on a temp copy; `q1e1/mutation_fix3.log`)
```
BASELINE (38 pinning tests, unmutated copy)                                GREEN exit=0 Ran 38 tests in 42.098s | OK
M1 admit a write route (POST points/* prefix)                              KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M2 PUT verb not checked for writes (PUT points admitted as POST)           KILLED exit=1 Ran 1 test in 1.007s | FAILED (failures=1)
M3 canned index forwarded instead of answered                              KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M4 an admitted read dropped (exists)                                       KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M5 key without the path                                                    KILLED exit=1 Ran 1 test in 1.010s | FAILED (failures=1)
M6 key without the endpoint (listener)                                     KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M7 key without the query string                                            KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M8 cursor never advances (repeats answer the first recording)              KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M9 past-count answers the last recording                                   KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M10 unknown answered empty 200                                             KILLED exit=1 Ran 1 test in 1.508s | FAILED (failures=1)
M11 transform does not recurse into nested prefetch                        KILLED exit=1 Ran 1 test in 1.506s | FAILED (errors=1)
M12 transform ignores a single-object prefetch                             KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M13 transform replaces params (drops the quantization rescore)             KILLED exit=1 Ran 1 test in 1.505s | FAILED (errors=1)
M14 top-level params not transformed                                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
M15 transformed body stored instead of the untouched one                   KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M16 transform applied to scroll bodies too                                 KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M17 no outside-window check                                                KILLED exit=1 Ran 2 tests in 3.009s | FAILED (failures=2)
M18 write store overwritten at begin                                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M19 replay reads one store for every case (k1)                             KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M20 record-on-miss forwards hits                                           KILLED exit=1 Ran 1 test in 1.512s | FAILED (failures=1)
M21 key on the transformed body                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M22 no catch-all: an internal error drops the connection                   KILLED exit=1 Ran 1 test in 1.506s | FAILED (errors=1)
M23 fallback answers any route, not only the listed ones                   KILLED exit=1 Ran 1 test in 1.511s | FAILED (failures=1)
M24 slow flag never set                                                    KILLED exit=1 Ran 2 tests in 2.011s | FAILED (failures=2)
M25 mode change accepted while a window is open                            KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M26 end overwrites a store that appeared meanwhile                         KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M27 refusal answered 500 instead of 403                                    KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M28 refusal without the X-Q1e-Failure header                               KILLED exit=1 Ran 1 test in 1.506s | FAILED (failures=1)
M29 window cleared before the stores are written                           KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M30 stores written with ensure_ascii=False                                 KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M31 a failed upstream call is only logged (no case, no slow)               KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M32 a client that hangs up is not recorded                                 KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M33 control without the catch-all (a write error drops the connection)     KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M34 canned index answer diverges from the Go gateway literal               KILLED exit=1 Ran 1 test in 1.505s | FAILED (failures=1)
M35 no freeze: a closing window still accepts requests                     KILLED exit=1 Ran 1 test in 1.510s | FAILED (failures=1)
M36 snapshot recomputed on every end call (snapshot set only if None)      KILLED exit=1 Ran 1 test in 0.509s | FAILED (failures=1)
M37 end does not wait for answers in flight                                KILLED exit=1 Ran 1 test in 0.508s | FAILED (failures=1)
M38 a failure is attributed to whatever window is open                     KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M39 a temp cleanup error fails the published store                         KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
M40 begin answers no counter snapshot                                      KILLED exit=1 Ran 1 test in 1.008s | FAILED (errors=1)
M41 no margin timeout candidate                                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M42 server-side retry verdict reintroduced (attempt > 1 is a timeout candidate) KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M43 a second end(k) while the first drains is not refused 409              KILLED exit=1 Ran 1 test in 6.014s | FAILED (failures=1)
M44 no window-is-w recheck after the drain wait                            KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M45 end clears self.window even when it is another window                  KILLED exit=1 Ran 1 test in 1.009s | FAILED (failures=1)
M46 releases and failures matched on the case string, not the token        KILLED exit=1 Ran 1 test in 0.812s | FAILED (failures=1)
M47 an exception escaping handle() leaks the inflight slot                 KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M48 411/413 refusals only counted, not recorded in the window              KILLED exit=1 Ran 1 test in 1.007s | FAILED (failures=1)
M49 occurrence records dropped                                             KILLED exit=1 Ran 2 tests in 2.020s | FAILED (failures=2)
M50 replayed answers not recorded as occurrences (forwarded only)          KILLED exit=1 Ran 1 test in 1.008s | FAILED (failures=1)
live tree unchanged: True 
exit=0
```
50/50 killed, baseline green, live tree unchanged.

## Q1-e2 driver contract (revised in fix round 3, amended in fix round 4; supersedes the fix-round-2 version)

Behind the Go gateway, a proxy miss or refusal reaches the fork worker as an ordinary backend error, and the fork's
retry and swallow sites can turn it into a code-0 answer with fewer chunks. Harness failures are therefore detected
only by these rules, never from the API answer.
1. **Clean summary.** A case k passes only if, for every proxy and model server of the phase, `end(k)` answers 200
   with `summary.failures == []`, `late_failures == []` and `summary.inflight_at_close == 0`. `failures` includes the
   411/413 refusals (N12) and `client_gone`.
2. **Counter boundary.** Let `E_k` be the `process` snapshot in `end(k)`'s answer and `B_{k+1}` the one in
   `begin(k+1)`'s answer, per server. Any difference in `counts` or `late` between `E_k` and `B_{k+1}` fails case k.
   After the last case, the driver waits a settle delay (≥ `DRAIN_S` plus production's client timeout, i.e. ≥ 15 s),
   reads `GET /_q1e/counts`, and compares it with `E_last`. `control_refused` and `end_busy` are excluded only for
   refusals the driver itself caused and logged.
3. **The proxies never set `X-Lab-Refusal`.** A gateway refusal seen by the worker is a lab result. A proxy failure
   is a harness failure and is seen only through rules 1 and 2.
4. **One sequential closer.** The driver sends one `end(k)` per server and waits for its answer. An `end(k)` that
   arrives while another `end(k)` of the same window is still draining answers **409 `end_busy` "closing in
   progress"**. That is a counter, not a failure of case k. The window, its drain and its snapshot are untouched, and
   the driver waits for the first call's answer (or reads `GET /_q1e/state`) instead of retrying. A failed `end(k)`
   (500 `control_error`, store write) leaves the window closing, refusing data and `begin`, with no active closer. The
   driver fixes the cause and retries `end(k)`. The retry publishes the frozen snapshot's unpublished stores and
   returns the same summary. Requests refused while closing appear in `late_failures` and fail k under rule 1.
   **Control timeout (fix round 4, F3):** a data request holds the core lock for its whole upstream call, and every
   control route (`state` and `counts` included) waits for that lock. The driver's control timeout is at least
   `CONTROL_TIMEOUT` = `UPSTREAM_TIMEOUT` + `DRAIN_S` + 5 s = 310 s (the `ctl` client uses it), and the driver never
   re-sends `end(k)` after a control timeout: a timed-out `end(k)` fails the run and the operator inspects
   `GET /_q1e/state`. Known limit (review `review_q1e1_fix4.md` N2): 310 s is not a hard bound. `UPSTREAM_TIMEOUT`
   applies per socket operation (http.client), `response.read()` has no total deadline, and abandoned forwards can
   queue on the lock (the fork's client gives up at 10 s and `_retry` re-sends, `qdrant_conn.py:948-958`). On a very
   slow Qdrant, `end(k)` can therefore time out and fail the run instead of flagging the case under V3. This fails
   visibly, never silently.
5. **Generation tokens; case-id reuse allowed.** Every `begin` opens a new generation. A request, its failures and
   its inflight release are matched on the generation token of the window it arrived in, never on the case id. A
   case id may therefore be reused (P1/P2/P4 phases, runtime mode switches, pass mode, replay without a write store).
   A straggler of an earlier window with the same id never touches the new window; its failures go to the late list
   of its own generation, keyed `"<case>#<gen>"` (fix round 4, F1). `end(k)` returns only its own generation's late
   failures, so a clean later window with a reused id is never failed by an earlier generation's late failures.
   Stores are still never overwritten: `begin` refuses a case whose write store exists.
6. **The late lists (`late["<case>#<gen>"]`, `late["-"]`) live in process memory only.** It is returned by `end(k)` (`late_failures`), by `begin`/`end`
   (`process.late` counts) and by `GET /_q1e/counts`/`state`. It is not persisted and is lost if a server restarts. The
   driver reads it (the post-settle `counts` of rule 2) before stopping or restarting any server.
7. **V3 flags are computed by the driver** (v2.2 V3: the proxies log latency and attempt counts, the driver flags).
   A case is flagged when:
   - any `slow` entry (> 10 s) or `timeout_candidates` entry exists: `margin` (a call ≥ 8 s) or `error` (an upstream
     exception), each a fact about one forwarded call;
   - `client_gone` is in failures (best effort: most client-side timeouts do not produce one);
   - the per-key occurrence comparison shows a retry. For the same case, the driver groups `summary.occurrences`
     by `key`. **Lab-only exchange removed first (fix round 4, F2):** the Go gateway answers the fork's
     `PUT /collections/<n>/index` itself by forwarding one `GET /collections/<n>` (`internal/forkquery/gateway.go`,
     `answerIndex`, the `g.forward(... http.MethodGet, collectionPrefix+collection ...)` call), which has the same key
     as the worker's own collection-info read; production's `ro` answers that PUT canned and sends nothing upstream
     (plan v2.1 "P4 replay": these lab-only entries are allowed). So, per case and collection `<n>`, the P1 count of
     key `GET /collections/<n>` is reduced by the P2 count of `canned` `PUT /collections/<n>/index` occurrences before
     the comparison. Then a key whose count in P2 (production side) exceeds its count in P1 (lab side), or the
     reverse, is flagged, and so is a repeat whose prior occurrence of the same key ended in a failure (`failure` set
     or status ≥ 500) or took ≥ 8 s.

   Repeated identical requests with equal per-key counts on both sides and successful prior occurrences are
   legitimate (the fork's repeated `exists`/collection-info reads within one retrieval) and are not flagged.
   Occurrence records cover forwarded and replayed answers alike (`source` `upstream`, `replay:<store>`,
   `fallback:<store>/<case>`, `canned`, or `null` for a replay miss). The V3 Qdrant flags use the forwarded calls
   (`source == "upstream"`) of the P1/P2 records, where Qdrant calls are forwarded. Replayed and record-on-miss
   records (for example rerank hits in P2) are reported but are outside V3's Qdrant scope.

Matrix note: the TCM `document_ids` cases are deferred by the operator to the Q1-e3 run. There, F-Q-16 (the lab
"drops" the cross-document visual-graph neighbour) is the asserted deviation.

### Tree after fix round 3
`git status --short` is identical to the session start. The q1e harness, the tests and this report are untracked, so
their edits do not show as separate lines. Files modified after `review_q1e1_fix2.md` was written
(`find . -newer review_q1e1_fix2.md`, excluding .git/.codegraph/.serena):
```
./docs/develop/audits/go_query_seam_20261008/q1e1/mutation_fix3.log
./docs/develop/audits/go_query_seam_20261008/q1e1/tests_fix3.log
./vision_sidecar/harness/q1e_common.py
./vision_sidecar/harness/q1e_mutation_check.py
./vision_sidecar/test_q1e_servers.py
./docs/develop/audits/go_query_seam_20261008/q1e1_implementation_report.md   (this section)
```
```
 M docker/compose.go-app.yml
 M docker/compose.go-egress.yml
 M docs/develop/go_lab_rebase_prompt.md
 M vision_sidecar/README.md
?? .codegraph/
?? .serena/
?? docker/compose.go-app.q1e.yml
?? docs/develop/audits/go_query_seam_20261008/q1e1/
?? docs/develop/audits/go_query_seam_20261008/q1e1_implementation_report.md
?? docs/develop/audits/go_query_seam_20261008/q1e_plan.md
?? docs/develop/audits/go_query_seam_20261008/q1e_plan_v2.md
?? docs/develop/audits/go_query_seam_20261008/q1e_plan_v2_1.md
?? docs/develop/audits/go_query_seam_20261008/q1e_plan_v2_2.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e1.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e1_fix.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e1_fix2.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e_plan.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e_plan_v2.md
?? docs/develop/audits/go_query_seam_20261008/review_q1e_plan_v2_1.md
?? vision_sidecar/harness/q1e_common.py
?? vision_sidecar/harness/q1e_model_server.py
?? vision_sidecar/harness/q1e_mutation_check.py
?? vision_sidecar/harness/q1e_qdrant_proxy.py
?? vision_sidecar/test_q1e_servers.py
```

## Fix round 4 (review `review_q1e1_fix3.md`, in-model fallback review: gpt-6.1-sol was at capacity; SHIP WITH FIXES; 2026-10-12)

Applied by the main session (operator option A: one final round; anything new in the window logic is recorded as a
known limit, not another round). Each finding was verified against the code first; F1 with the reviewer's repro
(`repro_fix3.py`: the reused-id window answered `failures []` but `late_failures [('closing','k')]`).

| id | change | test | mutants |
|---|---|---|---|
| F1 | Late failures are keyed by the window token, `late_key((gen, case))` = `"<case>#<gen>"` (`"-"` outside any window). `end(k)` reads its token before closing and returns only that generation's late list | `test_a_straggler_of_an_earlier_window_with_the_same_case_id_never_touches_the_new_one` now asserts the reused window's `late_failures == []` and that only `late["k#1"]` exists; `test_a_client_gone_after_a_timed_out_drain_goes_to_its_own_case_late_list` asserts `{"k#1": 1}` | M51 (keyed by case id) killed |
| F2 | Contract rule 7: the gateway's index-answer GET is removed from P1's per-key counts before the P1/P2 comparison (driver-side; no server change) | driver-side, Q1-e2 | — |
| F3 | Contract rule 4: control timeout ≥ `CONTROL_TIMEOUT` (310 s), never re-send `end(k)` after a control timeout. `ctl` uses `CONTROL_TIMEOUT` instead of 60 s | — (CLI constant) | — |
| F4 | `state()` returns a JSON copy taken under the lock | `test_state_is_a_copy_serialised_outside_the_lock` | M52 (live objects) killed |
| F5 | `control()` maps only `ValueError` (request validation; `validate_config` and the route checks raise nothing else) to 409 `control_refused`; any other error inside `end`, a `KeyError` included, is 500 `control_error` with the window kept | `test_an_internal_error_while_closing_is_a_control_error_not_a_refusal` | M53 (KeyError → 409) killed |

### Test runs after fix round 4
```
$ (host python3 3.10) cd vision_sidecar && python3 -B -m unittest test_q1e_servers
Ran 47 tests in 54.593s

OK
```

### Mutation check (`q1e1/mutation_fix4.log`; main-session run)
```
BASELINE (40 pinning tests, unmutated copy)                                GREEN exit=0 Ran 40 tests in 43.532s | OK
M51 late failures keyed by case id, not generation                         KILLED exit=1 Ran 1 test in 0.810s | FAILED (errors=1)
M52 state hands out the live counters and late lists                       KILLED exit=1 Ran 1 test in 1.005s | FAILED (failures=1)
M53 a KeyError while closing answers 409 control_refused                   KILLED exit=1 Ran 1 test in 1.005s | FAILED (errors=1)
53/53 KILLED; live tree unchanged: True
```
The main session also re-ran the fix-round-3 check independently before this round (`q1e1/mutation_fix3_main_session.log`:
baseline green, 50/50 killed).

### Not run in fix rounds 3 and 4
The lab-runtime suite, the q1e-model interpreter run and the full README suite (no containers). The only 3.13 run is
the mutation checker's pinning tests.

### Review of fix round 4 (`review_q1e1_fix4.md`, codex gpt-6.1-sol, SHIP WITH FIXES)
F1, F2, F4 and F5 resolved; F3 partial. N1 (the table said 305 s; the code gives 310 s) corrected. N2 (the 310 s is
not a total bound) recorded in rule 4 as a known limit that fails visibly. No code change.

