# WP9 mutation record (phase A: U1-U5)

Date 2026-11-10. Branch `lab/wp9-eval` (from `e82d6fa00`). Design `wp9_design.md` v2.1, pin table §5.

Method (as `wp3_mutation.md`): each Go mutant is one textual edit applied to a scratch copy of the file, overlaid
read-only on the source tree inside the offline builder (`BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<file>,readonly"
docker/go-lab-test.sh -count=1 -run <pins> <pkg>`); the worktree is never edited. Python mutants run the named test
module against a scratch copy of `vision_sidecar/` (host) or with the mutated file overlaid on `/sidecar` (lab image).
A mutant is KILLED when a named pin fails, SURVIVED when the run passes. Build root
`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-budget`.

## U1 store root and config (`internal/forkeval`, `internal/server/config`)

Input shapes × code paths (one pin per cell):

| Shape | Path | Pin |
|---|---|---|
| no `eval_store` block | parse → zero, check → nil | `TestParseForkEvalStoreConfig`, `TestCheckStoreRoot` |
| `dir` only | defaults in the fork's layout + `eval_runs` (C3) | `TestParseForkEvalStoreConfig` |
| overrides `sub/fb.jsonl`, `./g/`, `a/../b` | joined under the root (C3) | `TestParseForkEvalStoreConfig` |
| override absolute, `../x`, `a/../../x`, `..`, `.`, `""`, non-string | parse error naming the key (C2) | `TestParseForkEvalStoreConfig` |
| `dir` missing, relative, non-string; unknown key; not a mapping | parse error | `TestParseForkEvalStoreConfig` |
| root missing / on tmpfs (`/dev/shm`, asserted) / read-only / a file | start error, named (C1) | `TestCheckStoreRoot` |
| override dir or journal dir a symlink to tmpfs or to another disk dir; not-yet-existing path below such a link | start error naming the key (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| default `eval_runs` a symlink to tmpfs | start error `runs` (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| journal file a symlink leaving the root | start error `feedback_path` (C2) | `TestCheckStoreOverridesStayInsideTheRoot` |
| effective dir exists as a file | start error | `TestCheckStoreOverridesStayInsideTheRoot` |
| overrides inside the root, an inner symlink staying inside, a not-yet-created dir | admitted (C3) | `TestCheckStoreOverridesInsideTheRoot` |
| an existing override dir read-only | start error | `TestCheckStoreOverridesInsideTheRoot` |
| `probe` absent / defaults / explicit | parse | `TestParseForkProbeConfig` |
| `probe` unknown key (`max_content_length`), no endpoints, bad values | parse error | `TestParseForkProbeConfig` |
| `probe` enabled without python/dir, without `query`, without `eval_store`; disabled block alone | refused / admitted | `TestParseForkProbeConfig` |
| `abstain` absent / endpoints / unknown key / bad endpoint | parse | `TestParseForkAbstainConfig` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M1-1 | C1 tmpfs | tmpfs magic never matches | KILLED: `TestCheckStoreRoot` |
| M1-2 | C2 | resolved-inside-root check of the effective dirs removed | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-3 | C1 read-only | writability probe failure ignored | KILLED: `TestCheckStoreRoot` |
| M1-4 | C1 | whole check skipped | KILLED: all three `TestCheckStore*` |
| M1-5 | C2 journal | journal-file symlink check removed | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-11 | C2 | a missing effective path is admitted without checking its ancestor | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-14 | C2 | `eval_runs` dropped from the checked paths | KILLED: `TestCheckStoreOverridesStayInsideTheRoot` |
| M1-6 | C2 parse | absolute override admitted | KILLED: `TestParseForkEvalStoreConfig` |
| M1-7 | C2 parse | `..` escape admitted | KILLED: `TestParseForkEvalStoreConfig` |
| M1-8 | C3 | override ignored (default kept) | KILLED: `TestParseForkEvalStoreConfig` |
| M1-9 | probe needs store | constraint removed | KILLED: `TestParseForkProbeConfig` |
| M1-10 | probe endpoints | "at least one endpoint" removed | KILLED: `TestParseForkProbeConfig` |
| M1-13 | probe needs query | constraint removed | KILLED: `TestParseForkProbeConfig` |
| M1-12 | abstain strict | unknown key admitted | first run SURVIVED (the unknown key's value was not a list, so `configEndpoints` failed anyway); pin changed to a list-valued unknown key; rerun KILLED: `TestParseForkAbstainConfig` |

Not pinned in the unit tier: the call of `forkeval.CheckStore` in `startServer` (`internal/server/api/server.go`);
`startServer` needs the full service stack. Its effect is acceptance cell A-restart / deploy (an unwritable or tmpfs
root fails the API start, observable in the start log).

U1 totals: 14 mutants, 14 killed (one after a pin fix).

## U2 `pyvalue.Equal` (`internal/pyvalue`)

Oracle: `testdata/cpython_equal.jsonl`, 54 cells `[a, b, json.loads(a) == json.loads(b)]` printed by CPython from a
scratch script (not committed: no Python outside `vision_sidecar/`). Run under the host's 3.10.12 and under the lab
runtime's 3.13.11 (production's version; an ephemeral `ragflow-go-lab-app:local` container, `--network none`, the
lab `/lab-python`); both outputs byte-identical. The Go test checks every cell both ways.

Finding (design §4 U2 says "NaN ≠ NaN"; CPython is the oracle): `NaN == NaN` is False at the top level, but
`[NaN] == [NaN]` and `{"p": NaN} == {"p": NaN}` are True. Every NaN `json.loads` returns is the module constant
`json.decoder.NaN`, and list/dict comparison uses `PyObject_RichCompareBool`, which takes identity as equality.
`Equal` follows CPython (cells `[NaN]`, `{"p": NaN}`, `{"a": [NaN]}`, `[NaN, 1]` vs `[NaN, 2]`). For U6: `x in list`
also takes identity first, so a top-level NaN *is* found in a list holding NaN (`json.loads('NaN') in
[json.loads('NaN')]` is True); `Equal` is `==`, not `in`.

Input shapes × paths: bool/int/float cross-kind (exact, big ints past 2**53, `1e20` vs `10**20`, `1e308` vs its exact
int, subnormal vs 0, `-0.0`); NaN top-level / nested / vs number; ±Infinity vs each other, vs an out-of-range literal,
vs an int; str (code points, `ß` vs `ss`, lone surrogates); None vs None/False/0; lists (kind-crossing items, order,
length); dicts (key order, missing key, `None` value vs absent key, duplicate key in the literal); list vs dict;
str vs list.

| Mutant | Cell | Edit | Result |
|---|---|---|---|
| M2-1 | nested NaN | identity rule for items removed | KILLED: `TestEqualIsPythonEq` |
| M2-2 | top-level NaN | identity rule applied at the top level | KILLED |
| M2-3 | big int vs float | compare through `float64(int)` (rounded) | KILLED |
| M2-4 | bool as int | bool not a number | KILLED |
| M2-5 | dict key order | values compared by position | KILLED |
| M2-6 | dict key set | length check removed | KILLED |
| M2-7 | list length | `len(x) > len(y)` instead of `!=` | KILLED |
| M2-9 | ±Infinity vs int | infinity check removed (panics on `Int`) | KILLED |
| M2-10 | None vs False | `None == falsy` | KILLED |
| M2-11 | nested NaN in lists | list items compared as top-level | KILLED |

U2 totals: 10 mutants, 10 killed.

## U3 probe worker (`vision_sidecar`)

Python mutants: one edit to a scratch copy of the worktree's `vision_sidecar/`; host cells run
`/home/jo/.venv/bin/python -B -m pytest -q vs/test_canonical_probe.py` on the copy, lab cells run the named test
class in an ephemeral `ragflow-go-lab-app:local` container (`--network none`, read-only, the copy at `/sidecar`, the
lab `/lab-python`, `/lab-assets`, `/lab-hf` and the operator maps at `/config/symbol_maps:ro`; the running lab
containers are not touched). Import check (recorded for §3.2's decision): under `load_query_modules`,
`rag.utils.corpus_coverage`, `rag.utils.symbol_lexicon`, `api.db.services.vision_pipeline` and `rag.app.tag` import;
`api.apps.restful_apis.evaluation_api` and `coverage_api` fail (`KeyError: 'hosts'`, app construction), so the
scorer and the map-name resolution are the digest-pinned copy `fork_eval_copy.py`.

Input shapes × paths (one pin per cell):

| Shape | Path | Pin |
|---|---|---|
| `legs` null/false, null/true, sorted list/false, one/true | `read_probe_request` admits, rest = query frame | `LegsTests.test_valid_legs` |
| `retrieve` without `legs` | `boundary legs` (W3) | `LegsTests.test_w3_*`, `ProbeWorkerTests.test_e_*` |
| `symbol_domains` `[]`, unsorted, duplicate, non-str item, `None` item, a string, a dict, `0`, `false` | `boundary legs` (W6) | `LegsTests.test_w6_*`, `ProbeWorkerTests.test_e_*` |
| `retrieval_by_children` `0`, `1`, `"false"`, `"true"`, `null`, `0.0`; `legs` extra key, missing key, list, null, string | `boundary legs` (W6b) | `LegsTests.test_w6b_*` |
| bad legs and a bad question / an extra top-level key | legs first, then query mode's codes | `LegsTests.test_legs_are_read_before_the_query_frame` |
| query `read_request` with `legs` | `envelope_fields` (W2) | `QueryModeUnchangedTests.test_w2_*`, `SharedFrameTests` |
| query `Worker.handle` with each pure frame type | `frame_type` (W9) | `QueryModeUnchangedTests.test_w9_*` |
| probe `handle` with `embedding_check` | `frame_type` | `QueryModeUnchangedTests.test_probe_mode_serves_no_embedding_check` |
| pure frames with wrong shapes | `ground_chunks`, `ground_terms`, `score_case`, `score_chunks`, `symbol_map`, `envelope_fields`; unknown map → `{"unknown": true}` | `PureFrameShapeTests` |
| coverage / evaluation(None) / evaluation({tcm}) × text, vision, parent/child world | chunks and store reads equal the fork's `_retrieve` (W4, W5) | `ProbeWorkerTests.test_b_*` |
| `ground` 15 cells (ASCII boundary at `-`, inside a word, Unicode `\w` before an ASCII term, casefold `Straße`/`STRASSE`, `ß` and `Ω`/`ω` exact, multi-char non-ASCII, content key precedence both ways, rank 2, branch from `source_branch`/`modality`/default, no chunks, non-str content) | `ground_rank` (W10) | `ComputeGoldenTests.test_w10_ground` |
| `score` 23 cells (the vendored page-scoring tests as chunk lists, title-prefix identity, no positives, no chunks, W15c NaN page → null, W15d `inf`/`nan` doc/region) | `_score_retrieval(_chunk_docs)` (W11, W15c, W15d) | `ComputeGoldenTests.test_w11_w15_score` |
| ±Infinity page | `OverflowError` text the job records (W15b, consumed by U4) | `ComputeGoldenTests.test_w15b_*` |
| fixture maps: `alpha` (bundled), `shared` in both dirs, `broken` (unparsable), `missing` | later dir's file, gaps, exception, unknown (W12); `broken` in `available`, not in `known_domains` (W13) | `ComputeGoldenTests.test_w12_w13_*` |
| `_symbol_map_dirs` with env unset / one dir / two dirs | equals the vendored function | `ComputeGoldenTests.test_symbol_map_dirs_*` |
| the copy | digest of each vendored function and statement equality | `CopyDriftTests` |
| `isolate("probe")` with the maps mounted | env, reads = maps + rerank key, maps readable, password denied | `IsolationTests` |
| generators | print the committed goldens | `*.test_*generator*` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| P1 | W2 | query `read_request` drops `legs` before its key check | KILLED: `test_w2_query_mode_refuses_a_frame_with_legs` |
| P2 | W3 | missing `legs` defaulted to `{null, false}` | KILLED: `test_w3_retrieve_without_legs` |
| P7 | W6 | empty domain list admitted | KILLED: `test_legs_are_read_before_the_query_frame` (and the `[]` subtest) |
| P8 | W6 | order not checked (only duplicates) | KILLED: `test_w6_*` subtest `['tcm', 'music']` |
| P9 | W6 | item type not checked | KILLED: `test_w6_*` subtests `['tcm', 1]`, `[None]` |
| P10 | W6b | `bool(...)` truthiness instead of a JSON bool | KILLED: `test_w6b_*` subtests `0`, `1`, `'false'`, `'true'`, `None`, `0.0` |
| P11 | W6b | extra `legs` key ignored | KILLED: `test_w6b_*` subtest with `extra` |
| P12 | W9 | query mode admits `ground` | KILLED: `test_w9_*` subtest `ground` |
| P19 | unknown map | unknown map answered as an empty plan | KILLED: `PureFrameShapeTests.test_refusals` |
| P3 | W4 | `retrieval_by_children` always applied | KILLED: `test_b_*` on the three parent/child cases |
| P4 | W4 | expansion and alias leg applied on `null` (as `{tcm}`) | KILLED: `test_b_*` on the six `null` cases |
| P5 | W5 | question not expanded (domains still passed) | KILLED: `test_b_*` on the three `{tcm}` cases |
| P6 | W5 alias leg | `symbol_domains` not passed to Dealer (question still expanded) | first run SURVIVED against the retrieve golden: `symbol_domains` is read only by `_augment_symbol_aliases` (search.py:1694, :1772), whose match-text terms reach the Qdrant engine only through `_point_to_hit`'s highlight (qdrant_conn.py:1011; the jobs send `highlight false`) and the text-only/no-embedding branches the route never takes; a sweep of all 7,667 concept forms of the mounted maps found the alias terms inside the expanded question for all but 6 (`qingpi` forms), and a golden case on one of those still did not differ (the dense branch ignores the terms). Not observable through the fake gateway, so pinned at the argument: `RetrieveLegsPlumbingTests` (stub retriever records the call). Rerun KILLED: `test_w5_domains_expand_and_reach_the_alias_leg` |
| P20 | W4/W5 plumbing | `Worker.retrieve` drops `symbol_domains=` | KILLED: `RetrieveLegsPlumbingTests` (both) |
| P21 | W4 | `Worker.retrieve` ignores `by_children` | KILLED: `RetrieveLegsPlumbingTests` (both) |
| P13 | W10 | `ground` casefolds the terms before `ground_rank` | KILLED: `test_w10_ground` (casefold and omega cells) |
| P14 | W11 | scoring on the document only (pages and regions dropped) | KILLED: `test_w11_w15_score` (span and page cells) |
| P15 | W12 | `_available_symbol_maps` keeps the first dir's file | KILLED: `test_w12_w13_*` (`shared`) |
| P16 | W13 | `known_domains` from the file stems | KILLED: `test_w12_w13_*` |
| P18 | isolation | probe mode reads without the maps | KILLED: `IsolationTests.test_probe_mode_with_the_maps_mounted` |

Ready frame of the probe worker in the lab image (stub models, test world): import 24.1 s, RSS 1,494 MiB.

U3 totals: 21 mutants run, 21 killed (P6 after its pin moved to the call boundary, recorded above).

## U4 route legs and probe client (`internal/forkquery/route`, `internal/forkquery/worker`)

Gate (W1): `TestGoldens`, `TestGoldenClassification`, `TestAuthGoldens` and every `assertFrame` user green on the
U4 tree (`go-lab-test.sh -count=1 ./internal/forkquery/...`: all packages ok); no golden file changed
(`git status`). `Serve` and `Retrieve` pass no legs; `Legs` is `omitempty`.

Input shapes × paths:

| Shape | Path | Pin |
|---|---|---|
| frame without legs / with `{null, false}` | no `legs` key / `null` domains | `TestFrameLegsOmitted` (W1) |
| job payload (`top_k 10`, threshold `0.0`, weight `0.3`, page 1, size 10) × legs null and `["tcm"]` | frame params exact, no reranker, legs carried; equals `vision_sidecar/testdata/probe_frames.json` (the Python reader admits it, `SharedFrameTests`) | `TestRetrieveLegsJobFrame` (W7) |
| `RetrieveLegs` on the interactive shell; `Retrieve` and `Serve` on the probe shell | `legs_scope` / `legs_required`, no worker call, no delegation | `TestLegsScope` (W8, W8b) |
| domains `[]`, unsorted, duplicate; no user | `legs` / `identity`, no worker call | `TestRetrieveLegsRefusesBadDomains` |
| success with `1.0`, a big int, `vector` | `*pyvalue.Dict` chunks keep kinds, vector popped, total | `TestRetrieveLegsAnswerAndErrorClasses` |
| worker boundary `output_nonfinite`; worker exception; busy; deadline | `Error.Lab`/`Boundary`/`Exception` set for the jobs' classes | `TestRetrieveLegsAnswerAndErrorClasses` |
| ground/score chunk with `1.0`, a big int, non-ASCII | frame bytes = `JSONDumps` | `TestProbeFramesAreJSONDumps` (W14) |
| case/citation/chunk with unread keys holding NaN/Infinity | projected, finite | `TestScoreProjectsTheCase` (W15a) |
| ±Infinity page in positives or negatives | error row `{question (str, stripped), error}`, no frame | (W15b) |
| empty-doc citation with an Infinity page, `null` and `{}` citations | skipped, no overflow | |
| NaN page | sent `null`, equals the U3 golden's case | (W15c) |
| Infinity doc, NaN region; nested `[NaN]` page, `[-Infinity]` region | `"inf"`, `"nan"`, `null`, `"[-inf]"`; equals the U3 golden's case | (W15d) |
| NaN question, a citation string, a citation list item | `probe_value`, no frame | |
| maps / plan / unknown plan answers; unknown key; boundary; exception; busy; not started; another request's id | decoded / `FailResult` / `FailBoundary`+code / `Exception` / `FailBusy` / `FailStart` / `FailResult` | `TestProbeAnswers` |
| retrieve answer, each pure answer, a boundary; two payloads, unknown nested key, trailing data, fatal | admitted / refused; the query checker refuses a probe answer | `TestCheckProbeResult` |
| probe start | query start frame, `fork-probe.v1`, `canonical-probe` | `TestProbeStart` |

Pins run per mutant: `TestFrameLegs|TestRetrieveLegs|TestLegsScope|TestProbe|TestScoreProjects|TestCheckProbeResult|TestGoldens$|TestGoldenClassification|TestAuthGoldens`.

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M4-1 | W1 | `omitempty` dropped from `Legs` | KILLED: `TestFrameLegsOmitted` |
| M4-2 | W7 | the route ignores `top_k` (1024 default) | KILLED: `TestGoldens`, `TestRetrieveLegsJobFrame` |
| M4-3 | W8 | `legs_scope` check removed | KILLED: `TestLegsScope` |
| M4-4 | W8, W8b | `legs_required` check removed | KILLED: `TestLegsScope` |
| M4-6 | W7 | legs not put in the frame | KILLED: `TestRetrieveLegsJobFrame` |
| M4-7 | legs | domain list validation removed | KILLED: `TestRetrieveLegsRefusesBadDomains` |
| M4-8 | answer | total dropped | KILLED: `TestRetrieveLegsAnswerAndErrorClasses` |
| M4-9 | classes | boundary code not carried | KILLED: `TestRetrieveLegsAnswerAndErrorClasses` |
| M4-10 | classes | worker exception not marked | KILLED: `TestRetrieveLegsAnswerAndErrorClasses` |
| M4-11 | W14 | `encoding/json` of `Native` instead of `JSONDumps` | KILLED: `TestProbeFramesAreJSONDumps`, `TestScoreProjectsTheCase`, `TestProbeAnswers` |
| M4-12 | W15a | chunks sent whole | KILLED: `TestProbeFramesAreJSONDumps`, `TestScoreProjectsTheCase` |
| M4-13 | W15a | citations sent whole | KILLED: `TestScoreProjectsTheCase` |
| M4-14 | W15b | ±Infinity page sent | KILLED: `TestScoreProjectsTheCase` |
| M4-15 | W15c | NaN page sent as is | KILLED: `TestScoreProjectsTheCase` |
| M4-16 | W15d | non-finite doc dropped | KILLED: `TestScoreProjectsTheCase` |
| M4-17 | empty doc | whitespace doc not skipped | KILLED: `TestScoreProjectsTheCase` |
| M4-18 | checker | probe checker admits anything | KILLED: `TestCheckProbeResult` |
| M4-19 | checker | unknown fields admitted | KILLED: `TestCheckProbeResult` |
| M4-20 | start | probe start announces `fork-query.v1` | KILLED: `TestProbeStart` |
| M4-21 | answers | request id not checked | KILLED: `TestProbeAnswers` |
| M4-22 | classes | pure-frame exception answered as a worker failure | KILLED: `TestProbeAnswers` |

U4 totals: 21 mutants, 21 killed.

## U5 probe pool wiring (`internal/server/api`, `internal/forkquery/worker`, `internal/forkquery/route`)

Input shapes × paths:

| Shape | Path | Pin |
|---|---|---|
| pool before start / first ready worker / reused worker / crashed and replaced worker | generation 0 / 1 / unchanged / +1 | `TestGenerationCountsReadyWorkers` |
| cache: three gets in one generation; generation bumped; get again | 1 probe call; refetch; cached | `TestSymbolMapsCacheFollowsTheGeneration` (J18b) |
| cache miss: busy twice then an answer | waits 1 s, 2 s, then the answer | `TestSymbolMapsCacheRetriesBusy` (J18 busy half, R-j) |
| cache miss: busy until the context ends | the busy failure (not the context error), after the waits | `TestSymbolMapsCacheRetriesBusy` |
| cache miss: pool not started | answered at once, no wait | `TestSymbolMapsCacheRetriesBusy` |
| `fork_sidecar.probe` composed | `canonical_probe.py`, `ProbeStart` (fork-probe.v1, `canonical-probe`), gateway + probe endpoints, query's text sparse settings, probe bounds, `CheckProbeResult`, query lifetimes; `NewPool` accepts it | `TestForkProbePoolConfig` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| M5-1 | generation | never incremented | KILLED: `TestGenerationCountsReadyWorkers` |
| M5-2 | generation | incremented per call as well | KILLED: `TestGenerationCountsReadyWorkers` |
| M5-3 | J18b | cache never used (fetch per use) | KILLED: `TestSymbolMapsCacheFollowsTheGeneration` |
| M5-4 | J18b | cache never refreshed on a new generation | KILLED: `TestSymbolMapsCacheFollowsTheGeneration` |
| M5-5 | busy | busy not retried | first attempt did not compile; rewritten; KILLED: `TestSymbolMapsCacheRetriesBusy` |
| M5-6 | not started | a not-started pool retried like busy | KILLED: `TestSymbolMapsCacheRetriesBusy` |
| M5-7 | backoff | backoff not doubled | KILLED: `TestSymbolMapsCacheRetriesBusy` |
| M5-8 | deadline | the context error answered instead of the busy failure | KILLED: `TestSymbolMapsCacheRetriesBusy` |
| M5-9 | config | the query pool's checker | KILLED: `TestForkProbePoolConfig` |
| M5-10 | config | the query start type (fork-query.v1) | first attempt did not compile; rewritten (anonymous struct over `Start`); KILLED: `TestForkProbePoolConfig` |
| M5-11 | config | `canonical_query.py` | KILLED: `TestForkProbePoolConfig` |
| M5-12 | config | the query block's endpoints | KILLED: `TestForkProbePoolConfig` |

Not pinned in the unit tier: the composition inside `startForkRetrieval` (the probe pool started after the query
pool on the same gateway, registry and catalog; the probe `route.Shell` with `Probe: true`, the probe endpoints and
timeout; the stop order probe pool → query pool → gateway). `startForkRetrieval` needs the database, object storage
and the sidecar manifest; its effect is acceptance cell A-cov (probe-pool calls only) after deploy.

U5 totals: 12 mutants, 12 killed (two after a non-compiling first attempt).

## Review r1 (fix commit "fix(WP9): phase A review r1")

Reviews: sol `review_wp9a_code_r1.md` (#1-#6) and astra `review_wp9a_wire_astra.md` (#1-#4), both SHIP WITH FIXES.

Decisions:
- Score parity (sol #1): a stored case the fork's `_gold_citations` cannot read (a truthy citation value that is not
  a list, a truthy item that is not an object) is sent unprojected; a non-finite one is replaced by a finite value of
  the same Python type; nothing after the first malformed part is sent. The worker's `score` admits exactly these, its
  scorer raises the fork's exception, and Go answers the evaluation runner's row `{question: str(q or "").strip(),
  error: str(exc)}`. Oracle: the vendored runner `_run_retrieval_eval` (cut from evaluation_api.py, stubbed reads) over
  12 raw cases, `probe_compute_goldens.json` "runner"; three links pinned: runner(raw) → row (golden), Go(raw) → sent
  (Go test), worker(sent) → str(exc) = row error (lab test). Residual: a question holding a non-finite number stays
  `probe_value`.
- Cache generation (astra #1, sol #2): `worker.Pool.CallGeneration` answers the generation of the worker that
  answered (set on the process by its slot before it is lent); the cache tags the answer with it, and an older
  worker's late answer never replaces a newer one's.
- Busy retry (astra #2, sol #3): the cache is checked again at the top of every retry.
- `probe.workers` ≤ 1 at config parse (astra #3, sol #4); recorded in wp9_design.md §3.3 and PROBE.md.
- Lone surrogates (astra #4): `Probe.call` refuses a frame that is not UTF-8 with `probe_value` (Score, CoveragePlan,
  Ground alike); one request fails, the worker never sees the frame.
- Store-root preconditions (sol #5): the tmpfs and read-only cells are subtests that skip by name when /dev/shm is
  not a tmpfs or the user is root; in the offline builder (uid 1000, Docker tmpfs) all of them run (`-v`: every
  subtest PASS, none SKIP).
- Drift pins (sol #6): digests of the vendored `COVERAGE_TOP_K`, `COVERAGE_MAX_QUERIES`, `COVERAGE_COVERED_RANK`,
  `EVAL_TOP_K` assignment lines and of the runner's per-case `one()`.

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| R1-1 | #1 | a malformed item refused (`probe_value`) again | KILLED: `TestScoreMalformedCasesAreTheRunnersRows` |
| R1-2 | #1 | no finite stand-in | KILLED: `TestScoreMalformedCasesAreTheRunnersRows` |
| R1-3 | #1 | items after the malformed one still processed | KILLED: `TestScoreMalformedCasesAreTheRunnersRows` |
| R1-4 | #1 | negatives sent after malformed positives | first attempt did not compile; rewritten; KILLED: `TestScoreMalformedCasesAreTheRunnersRows` |
| R1-5 | #1 | the worker's exception not turned into the runner's row | KILLED: `TestScoreMalformedCasesAreTheRunnersRows` |
| R1-6 | #1 | row question not stripped | KILLED: `TestScoreProjectsTheCase` (W15b row) |
| R1-7 | #2 | cache tagged with the generation read before the call | KILLED: `TestSymbolMapsCacheTagsTheAnsweringWorker` (cold start) |
| R1-8 | #2 | cache tagged with the generation read after the call | KILLED: `TestSymbolMapsCacheTagsTheAnsweringWorker` (old worker answered) |
| R1-9 | #3 | cache checked only before the retry loop | KILLED: `TestSymbolMapsCacheRetryServesACacheFilledMeanwhile` |
| R1-10 | #2 | an older worker's late answer replaces the newer | first run SURVIVED (no cell); pin `TestSymbolMapsCacheKeepsTheNewerAnswer` added; KILLED |
| R1-11 | #4 | `probe.workers` > 1 admitted | KILLED: `TestParseForkProbeConfig` |
| R1-12 | #5 | UTF-8 check removed | KILLED: `TestScoreProjectsTheCase`, `TestCoveragePlanRefusesALoneSurrogate` |
| R1-13 | #2 | `CallGeneration` reports the pool's latest generation | first run SURVIVED (`TestGenerationCountsReadyWorkers` only); pin `TestCallGenerationNamesTheAnsweringWorker` added (two workers, both ready first); KILLED |
| R1-14 | #6 (store) | tmpfs check removed (cells still bite after the restructure) | KILLED: `TestCheckStoreRoot` |
| R1-15 | #6 (store) | writability probe ignored | KILLED: `TestCheckStoreRoot` |
| P22 | #1 | worker `score` keeps refusing malformed citations | KILLED: `test_malformed_cases_raise_the_runners_error` (lab) |
| P23 | #1 | a falsy non-list citation value admitted | KILLED: `PureFrameShapeTests.test_refusals` |
| P24 | #1 | a falsy non-object item admitted | KILLED: `PureFrameShapeTests.test_refusals` |
| P25 | #7 | vendored `COVERAGE_TOP_K` default changed (scratch copy) | KILLED: `test_the_vendored_constants_are_the_reviewed_ones` |
| P26 | #7 | vendored runner `one()` records `repr(exc)` (scratch copy) | KILLED: `test_the_vendored_runner_case_body_is_the_reviewed_one` |

Review r1 totals: 20 mutants, 20 killed (R1-10 and R1-13 after a pin was added, R1-4 after a rewrite).

## U6 stores (`internal/forkeval/py`, `internal/forkeval/store`)

Oracles:
- `internal/forkeval/py/testdata/cpython_py.jsonl`: 56 cells of Python semantics (iteration, `.get` on a non-dict,
  `int()`, membership with the json NaN identity, slicing by code point, `str(x or "")`, exception repr), printed by
  CPython 3.13.11 in an ephemeral lab-image container from a scratch script.
- `vision_sidecar/testdata/wp9_store_goldens.json`: `harness/wp9_store_goldens.py` runs the vendored
  `eval_feedback_service`, `gold_set_service`, `artifact_gold_service`, `abstain_eval_service` over fixture files with
  the clock frozen; `test_wp9_store_goldens.py` reruns it in the lab runtime and diffs (OK).

Input shapes × paths:

| Shape | Path | Pin |
|---|---|---|
| R9: verdict `" Wrong "`; `missing` without index (`citation {}`); index missing for `wrong`; out of range (9, -1); index `true`, `3.7`, `" 1 "`, `"3.0"`, `[1]`, NaN, Infinity; bad verdict; unknown message; the user message's id; correct with doc/page list/region; fallback keys (`document_id`, `dataset_id`, `document_name`, `page_num_int` `"7"`, `img_id`, `position_int`); page `true` skipped and non-numeric positions; correct without doc; page from `[]` then `[3.7]`; figure label only / both truncated 120/300; note truncated 2000 / a number; excerpt `[ID:2]` and `[2]` lines; excerpt truncated at 800 code points (é); splitlines separators; with and without a prologue message | `CitationFeedback` = route int() check + `build_citation_feedback_entry` (S4) | `TestCitationFeedbackIsTheForks` |
| R10: correct with name/page/region/index `"2"`; doc id only; without doc; page an object (verbatim); page `1.0`; blank question; invalid verdict; index `[1]`, `{}`, `"x"`, Infinity, `true`; truncations and figure; numbers in text fields | `DirectFeedback` = route str() + `build_direct_feedback_entry`; every unreadable index → 102 `citation_index must be an integer` (RC-b, D4) | `TestDirectFeedbackIsTheForks` (S5) |
| both builders | `provenance.user_id` = caller, `provenance.tenant_id` = the resource's tenant, last two keys | `withoutProvenance` in both tests (S6) |
| entry with non-ASCII, float page, big int, `-0.0`, `<&>`, tab, quotes, ` `, DEL | journal line = `json.dumps(entry, ensure_ascii=False)` | `TestJournalLineIsJSONDumps` (S1) |
| a lone surrogate | refused, journal untouched | `TestJournalLineIsJSONDumps` |
| 32 concurrent appends, frozen clock | distinct ids (bump rule), 32 whole lines | `TestConcurrentAppends` (S2) |
| one append | open → flock → write → fsync file → fsync dir; clock backwards → fresh id | `TestAppendIsDurable` (S3, D6) |
| union: managed only; captured only (dedup of a repeated verdict); both (managed wins scalars, lists unioned, `{"page": 1}` vs `{"page": 1.0}` one); turns key (`[" hi ", "", 3]`, `"ab"` as chars); corrupt managed → `[]`; partial line, other dataset, blank, CRLF, padded dataset id; `missing` with `citation {}`; `correct` without doc; entry `gold_citations` + region from `image_id`; NaN items deduplicated by identity; union field a string (chars); managed list form, non-objects/keyless dropped, `source` replaced; question not a string; a journal line that is a list → AttributeError; provenance a string → AttributeError; verdict mixed case | `ReadManaged`, `Captured`, `GoldSet` | `TestGoldSetIsTheForks` (S7) |
| R5 write: `source` stripped, keyless and non-objects dropped; empty | `WriteManaged` (compact JSON, D7) | `TestWriteManagedIsTheForks` (S8) |
| ids `"../x"` → `x`, `""` → `unknown`, `..`, non-ASCII; lock file present, no temp left; lone surrogate refused, file unchanged | `ManagedPath`, `WriteManaged` | `TestManagedPathAndWrite` (S8) |
| abstain: no files; dict form with merge/split/unsure/None/`"Merge"`/no label/keyless/empty key/non-object; list form; corrupt records; corrupt A/B; `records: null`; padded id; `"../x"`; blank id | `ReadRecords` (JSONLoads values), `GoldSummary`, `LabelledRecords`, `ReadABResult` | `TestAbstainReadsAreTheForks` (S9) |
| runs: two users, one dataset; sweep at start-up | per-user files; `running` → `error` "interrupted by a server restart" | `TestRunsPerUserAndSweep` (S10) |
| three runs of one user updated concurrently 20 times each | every entry in its final state | `TestConcurrentRunUpdatesKeepSiblings` (S11) |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| U6-1 / U6-1b | S7 NaN | `Contains` without the NaN identity | KILLED: `TestGoldSetIsTheForks`; `TestPythonSemantics` |
| U6-2 | S7 | captured gold citations not deduplicated | KILLED: `TestGoldSetIsTheForks` |
| U6-3 | S7 | managed loses on scalars | KILLED: `TestGoldSetIsTheForks` |
| U6-4 | S1 | `encoding/json` of `Native` for the journal line | first attempt did not compile; rewritten; KILLED: `TestJournalLineIsJSONDumps` |
| U6-5 | S3 | directory fsync removed | KILLED: `TestAppendIsDurable` |
| U6-6 | S3 | file fsync removed | KILLED: `TestAppendIsDurable` |
| U6-7 | S2/D6 | id bump removed | KILLED: `TestConcurrentAppends`, `TestAppendIsDurable` |
| U6-9 | S8 | managed path not sanitised | KILLED: `TestManagedPathAndWrite` |
| U6-10 | S8 | managed write without the lock | KILLED: `TestManagedPathAndWrite` |
| U6-11 | S8 | `source` kept on write | KILLED: `TestWriteManagedIsTheForks` |
| U6-12 | S9 | corrupt S4 read as empty | KILLED: `TestAbstainReadsAreTheForks` |
| U6-13 | S4 | verdict not lower-cased | KILLED: `TestCitationFeedbackIsTheForks` |
| U6-14 | S4 | page `true` not skipped | KILLED: `TestCitationFeedbackIsTheForks` |
| U6-15 | S4 | marker without the bare `[n]` form | KILLED: `TestCitationFeedbackIsTheForks` |
| U6-16 | S4 | truncation by bytes | KILLED: `TestCitationFeedbackIsTheForks` |
| U6-17 | S5/RC-b | R10's index TypeError answered as an exception (100) | KILLED: `TestDirectFeedbackIsTheForks` |
| U6-18 | S5 | R10 page normalised by `int()` | KILLED: `TestDirectFeedbackIsTheForks` |
| U6-19 | S6 | the resource tenant recorded as the auth tenant `""` | KILLED: `TestDirectFeedbackIsTheForks` |
| U6-20 | S10 | sweep skipped | KILLED: `TestRunsPerUserAndSweep` |
| U6-21 | S10 | runs keyed by one shared file | KILLED: `TestRunsPerUserAndSweep` |
| U6-22 | S11 | run file read before the lock | KILLED: `TestConcurrentRunUpdatesKeepSiblings` |
| U6-23 | S7 | a str iterates as one item | KILLED: `TestGoldSetIsTheForks` |
| U6-24 | S9 | an invalid label counted as unlabelled | KILLED: `TestAbstainReadsAreTheForks` |
| U6-25 | S7 | corrupt managed file raises | first form EQUIVALENT (answered a nil slice, which dumps as `[]`); rewritten to raise; KILLED: `TestGoldSetIsTheForks` |
| P27 | golden | vendored `_UNION_FIELDS` without `negatives` (scratch copy) | KILLED: `test_the_generator_prints_the_committed_golden`, by the vendor manifest check before the generator ran (a vendored change cannot reach the oracle unrecorded) |

Deviations (named): the fork's `json.JSONDecodeError` text in the corrupt-file messages is the fixed `invalid JSON`
(prefix and path are the fork's; U11 D26 inherits it); `str.isalnum` approximated by Go's letter/number tables
(exact for ASCII); `dict(g)` of a journal gold citation that is not an object, a stored reference whose `chunks` is not a
list and `positions` of another type are lab TypeErrors (code 100) instead of the fork's exact exception; stored files
nested past 512 levels are a failed read (CPython raises only past about 1,000); the managed file is written compact
(D7); a line or file holding a lone surrogate is refused (the fork raises UnicodeEncodeError mid-write).

U6 totals: 26 mutants, 26 killed (two after a rewrite).

## U7 symbol scope (`internal/forkeval/symbols`)

Oracle: the `symbols` section of `vision_sidecar/testdata/wp9_store_goldens.json`, from the vendored
`vision_pipeline._detect_symbol_domains` (its `KnowledgebaseService.get_by_id`, `DocMetadataService.get_flatted_meta_by_kbs`
and `get_symbol_lexicon` replaced by the fixture) and `corpus_coverage.select_symbol_map`.

| Shape | Path | Pin |
|---|---|---|
| `symbol_domain` `" TCM "`; `["tcm","music","astro"]`; unknown (falls to meta `"Music "`); `5`; `[5, "tcm"]`; a domain whose map does not parse (not in `known_domains`) | `Detect` KB leg (D1) | `TestDetectIsTheForks` |
| no KB domain, meta keys `"TCM"`, `"x"`, `""`; meta without `domain`; nothing (D2, D3 → None) | meta leg | `TestDetectIsTheForks` |
| KB read fails → meta resolves; KB missing and meta fails → None; KB configured → meta never read (D6) | failure parity | `TestDetectIsTheForks` |
| two KBs; no KB ids | union; None | `TestDetectIsTheForks` |
| select one / none / not available / several / no maps / names needing repr escapes (D4) | `Select` messages | `TestSelectIsTheForks` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| U7-1 | D1 | `strip()` dropped | KILLED: `TestDetectIsTheForks` |
| U7-2 | D1 | `lower()` dropped | KILLED |
| U7-3 | D1 | unknown domains kept | KILLED |
| U7-4 | D2 | meta fallback skipped | KILLED |
| U7-5 | D6 | KB read failure ends detection | KILLED |
| U7-6 | D6 | meta read failure answers every known domain | KILLED |
| U7-7 | D3 | none answered as an empty list | KILLED |
| U7-8 | D4 | available maps unsorted in the message | KILLED: `TestSelectIsTheForks` |
| U7-9 | D4 | Go `%q` instead of Python's list repr | KILLED: `TestSelectIsTheForks` |

Not pinned here: the production readers (KB parser_config over the fork profile, doc meta over
`MetadataService.GetFlattedMetaByKBs`) are wired in U9. Recorded delta of that meta reader against the fork: Go writes a
float value as `1`, CPython `str(1.0)` as `1.0`, and Go skips a bool where CPython writes `True`; neither can equal a
map name stem in practice.

U7 totals: 9 mutants, 9 killed.

## U8 job runner (`internal/forkeval/jobs`)

Oracle: the `runners` section of `vision_sidecar/testdata/wp9_store_goldens.json`, from the vendored
`coverage_api._run_coverage_job` (`max_queries` 0 and 2, W12) and `eval_runner._run_retrieval_eval` with the
retrieval, grounding and scoring legs replaced by the fixture's answers (`test_wp9_store_goldens.py` reruns the
generator in the lab image and diffs: OK). The class pins script the probe legs (`world` in `runner_test.go`); the
store is an in-memory `UpdateRun`.

| Shape | Path | Pin |
|---|---|---|
| every query answered, `max_queries` 0 and 2 | coverage loop = the fork's result, less the D3 fields | `TestCoverageEqualsTheForksRunner` (J1-J3, W12) |
| cases with notes (no positives; turns only), a NaN question, means at a `round(…, 3)` tie | eval loop = the fork's result; question sent = `str(q or "").strip()` | `TestEvaluationEqualsTheForksRunner` (J13, J15) |
| 0.0625, 0.0005, 2.675, negatives | `Round3` = CPython `round(x, 3)` | `TestRound3IsPythons` (J15) |
| hit at rank 2 on the first of two queries; rank 7; none with two queries | covered (second query not run) / weak / absent (row reports the first query) | `TestCoverageBuckets` (J1-J3) |
| one failure + no hit; one failure + hit 2; one failure + hit 7 | unprobed `failed_queries 1`; covered; unprobed `best_rank 7` | `TestCoverageFailedQueries` (J4, J5, J5b) |
| every concept J5b-shaped | run `done`, all unprobed | `TestCoverageAllUnprobedIsDone` (J5c) |
| busy ×2 then ok; deadline; exception ×2 then ok; exception ×3 | 3 attempts covered; 2 attempts failed; 3 covered; 3 failed; waits 1 s, 2 s | `TestCoverageRetries` (J6, J6b, J7) |
| gateway, validation 102, `kb_scope`, unlisted boundary, tag refusal, malformed result, probe value, a non-lab error | run `error` at once, one attempt, later probes not run | `TestCoverageFatalAnswers` (J6b, J7b, J8) |
| coverage `output_nonfinite` | that query failed, run `done` | `TestCoverageOutputBoundaryIsPerQuery` (J7c) |
| every query fails | run `error` "every probe failed: exception" | `TestCoverageEveryProbeFailed` (J9) |
| 5 deadlines in a row; 4 + success + 4 | `error` "probe workers unavailable: worker_deadline"; `done` | `TestCoverageTransportAbort` (J19) |
| gate answers `worker_start` | `error` "probe workers not ready: worker_start", `done 0`, no retrieval | `TestJobGate` (J18) |
| second start of a running key while its call holds the only worker; another user's start | progress at once (`Existing`), no second job; a second job (R-b); no request context exists (J11 structural) | `TestSecondStartAnswersProgress` (J10, J11, R-b) |
| three jobs, one worker, each call holding its slot 5 ms | at most 1 probe call in flight | `TestSchedulerCapsProbeCalls` (J16) |
| Stop while a call runs; start after Stop | run stays `running` (sweep marks it); `ErrStopped` | `TestStopLeavesTheRunRunning` (D2) |
| coverage blocked on concept 2 of 2; eval blocked on case 2 of 2 | persisted `done 1, total 2, running` | `TestRunsCheckpointProgress` (D2, R3/R7) |
| eval: exception row, `output_encoding` row, recalls 1/0/0.5/0 | `{question, error}` rows counted in `n` not in means; recall-ordered rows, errors last; detector called once | `TestEvaluationRows` (J12, J7c, J14, J17) |
| eval: a NaN question | retrieved and scored as `"nan"` | `TestEvaluationNonFiniteQuestion` |

J18b (generation refetch) and the busy half of J18/R-j are the U5 cache pins (`TestSymbolMapsCacheFollowsTheGeneration`,
`TestSymbolMapsCacheRetriesBusy`, mutants M5-3/M5-4). `go-lab-test.sh -race` over the package: clean.

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| U8-1 | J6 | `worker_busy` not transient | KILLED: `TestCoverageRetries`, `TestCoverageAllUnprobedIsDone` |
| U8-2 | J6b | deadline tried 3× | KILLED: `TestCoverageRetries`, `TestCoverageTransportAbort` |
| U8-3 | J7 | exception fatal (not retried) | KILLED: `TestCoverageRetries`, `TestEvaluationEqualsTheForksRunner` |
| U8-4 | J7c | output boundary ends the run | KILLED: `TestCoverageOutputBoundaryIsPerQuery`, `TestEvaluationRows` |
| U8-5 | J6b | gateway retried as a deadline | KILLED: `TestCoverageFatalAnswers` |
| U8-6 | J7b | every boundary per-query (fail open) | KILLED: `TestCoverageFatalAnswers` |
| U8-7 | J4 | failed concept never unprobed | KILLED: `TestCoverageFailedQueries` |
| U8-8 | J5 | unprobed before covered | KILLED: `TestCoverageFailedQueries` |
| U8-9 | J5b | weak before unprobed | KILLED: `TestCoverageFailedQueries` |
| U8-10 | J9 | no "every probe failed" | KILLED: `TestCoverageEveryProbeFailed` |
| U8-11 | J5c | any failure with a gap ends the run | KILLED: `TestCoverageFailedQueries` |
| U8-12 | J19 | abort threshold +100 (first form `if false` did not compile) | KILLED: `TestCoverageTransportAbort` |
| U8-13 | J19 | counter not reset by a success | KILLED: `TestCoverageTransportAbort` |
| U8-14 | J1 | concept continues after a covered hit | KILLED: `TestCoverageBuckets` |
| U8-15 | J10 | running key not consulted | KILLED: `TestSecondStartAnswersProgress` (first run: a 240 s test timeout; the test now releases the blocked call in a cleanup and fails at once) |
| U8-16 | J16 | scheduler capacity workers+100 | KILLED: `TestSchedulerCapsProbeCalls` (first run SURVIVED: calls never overlapped; the pin now holds each slot 5 ms) |
| U8-17 | J12 | error row scored `recall 0.0` | KILLED: `TestEvaluationRows`, `TestEvaluationEqualsTheForksRunner` |
| U8-18 | J17 | error rows sorted as 0 | KILLED |
| U8-19 | J17 | recall sort dropped | KILLED |
| U8-20 | J14 | domains detected per case | KILLED: `TestEvaluationRows` |
| U8-21 | J15 | half-up rounding | KILLED: `TestRound3IsPythons` |
| U8-22 | J18 | gate skipped | KILLED: `TestJobGate` |
| U8-23 | Stop | stopping run writes a terminal state | KILLED: `TestStopLeavesTheRunRunning` |
| U8-24 | NaN question | non-finite question scored as the float | KILLED: `TestEvaluationNonFiniteQuestion` |
| U8-25 | W12 | `max_queries` ignored | KILLED: `TestCoverageEqualsTheForksRunner` |
| U8-26 | J6 | constant 1 s backoff | KILLED: `TestCoverageRetries` |
| U8-27 | J3 | absent row reports the last query | KILLED: `TestCoverageBuckets` (first run SURVIVED; pin added) |
| U8-28 | R-b | job keyed without the user | KILLED: `TestCoverageEqualsTheForksRunner` |
| U8-29 | D2 | coverage per-concept checkpoint dropped | KILLED: `TestRunsCheckpointProgress` (first run SURVIVED; pin added) |
| U8-30 | D2 | eval per-case checkpoint dropped | KILLED: `TestRunsCheckpointProgress` |

Recorded deltas against the fork (corrected in phase B r1): an unknown map at job time ends the run with "Unknown
symbol_map '<name>'."; a failed eval row's `error` is `str(exc)` for a worker exception (r1 S4) and the lab's text
for a lab failure (`lab boundary output_encoding`). The earlier "non-finite question row carries the text" delta
never occurs on the runtime path: `GoldSet` stringifies a truthy question as `get_gold_set` does, so the fork's row
carries the text too; the branch that rewrote the scored case is removed (r1 S6).

U8 totals: 30 mutants, 30 killed (U8-12, U8-15, U8-16, U8-27, U8-29 after a rewrite or a new pin).

## U9 routes (`internal/handler`, `internal/service`, `internal/router`, `internal/server/api`)

Fakes: the handler tests run the real `store.Store` on a temp root with fake permission, dataset, job and
symbol-map readers; the service test runs `ChatSessionService.CitationFeedback` on the package's fake session store;
the router test runs `Router.Setup` with the handler set and unset; the wiring test runs `startForkEval`.

| Shape | Path | Pin |
|---|---|---|
| each of R2-R8, R10 × {allowed, outsider}; R5 with Read only; a failing permission read | §3.5 operation per route; denial text (R10 without the period); 100 on a checker failure | `TestEvalRoutePermissions` (R-a) |
| store absent: every route; probe absent: POST/GET R2, R6/R7 | named refusals; GET serves persisted runs | `TestEvalRoutesRefuseWithoutConfig` (R-h) |
| R2 body none, invalid JSON, `""`, `{}`, blank map, unknown map, a list; second user; no domain; maps `worker_start`; R6 then; missing dataset | silent `{}`; selection by domains; the fork's messages; AttributeError 100; two starts (R-b); 102 not ready and no job (R-i); R6 starts; "Dataset not found." | `TestStartCoverage` (R-c, R-b, R-i) |
| R3 runs of two users, three maps, a started_at tie, named map, unknown map | latest own run (first of equal keys), done result merged, error carried, `user_id` hidden | `TestGetCoverageRuns` (R-d) |
| R6 mode `"x"`, `"  "`, `" retrieval "`; R7 mode default, padded, `x` | 102; job keyed `retrieval`; R7 reads the mode's run | `TestEvaluationMode` (R-e) |
| R5 cases then R4 | round trip in the Python value domain | `TestGoldCasesRoundTrip` |
| R8 no file; three records; corrupt file | zero summary; the fork's counts; RuntimeError 100 | `TestAbstainEval` |
| R10 without `dataset_id`; full entry; bad index | 102 "`dataset_id` is required."; tenant provenance; RC-b message | `TestDirectCitationFeedback` (R-g) |
| R9 service 109; entry appended | `data false`; `entry_id` | `TestCitationFeedbackRoute` |
| R9 with and without prologue; session of another chat | reference by message id; "Session not found!" | `TestCitationFeedbackReference` (R-f) |
| R9 unknown chat; another member's session | 109 at the chat check; 109 at the session Update check | `TestCitationFeedbackChatDenied` (R-a) |
| R9 cited chunk's dataset private; `missing` without index; readable dataset; bad index | 102 nothing appended; no dataset check; Read checked; 102 | `TestCitationFeedbackCitedDataset` (R-a9) |
| handler set / unset | every route registered behind auth (401) / no route (404) | `TestRouterServesForkEvalBehindAuth` |
| no eval_store (with a probe pool); eval_store + a persisted running run; + probe pool | no store, no jobs; sweep marks it interrupted, no jobs; runner built | `TestStartForkEval` |

| Mutant | Pin cell | Edit | Result |
|---|---|---|---|
| U9-1 | R-a | R2 checks Read instead of Use | KILLED: `TestEvalRoutePermissions` |
| U9-2 | R-a | R5 checks Read instead of Update | KILLED |
| U9-3 | R-a | dataset denial without the period | KILLED |
| U9-4 | R-a | R10 denial with the period | KILLED: `TestEvalRoutePermissions` (first run used a narrower `-run` and SURVIVED) |
| U9-5 | R-h | store check removed | KILLED: `TestEvalRoutesRefuseWithoutConfig` |
| U9-6 | R-h | R6 probe check removed | KILLED |
| U9-7 | R-i | not-ready answered as the probe-absent refusal | KILLED: `TestStartCoverage` |
| U9-8 | R-c | invalid JSON body answers an error | KILLED: `TestStartCoverage` |
| U9-9 | R-d | the last of equal `started_at` wins | KILLED: `TestGetCoverageRuns` (first form did not match; then SURVIVED; tie pin added) |
| U9-10 | R5 | the write drops the cases | KILLED: `TestGoldCasesRoundTrip` (first form did not compile) |
| U9-11 | R-e | any mode accepted | KILLED: `TestEvaluationMode` |
| U9-12 | R-g | `dataset_id` check removed | KILLED: `TestDirectCitationFeedback` |
| U9-13 | S6 | R10 provenance tenant empty | KILLED: `TestDirectCitationFeedback` (first form did not compile) |
| U9-14 | R9 | 109 carries `data null` | KILLED: `TestCitationFeedbackRoute` |
| U9-15 | R7 | mode ignored | KILLED: `TestEvaluationMode` (first run SURVIVED; R7 pin added) |
| U9-16 | R8 | summary over no records | KILLED: `TestAbstainEval` (first form did not compile; then SURVIVED; records pin added) |
| U9-17 | R-f | session of another chat accepted | KILLED: `TestCitationFeedbackReference` |
| U9-18 | R-a9 | cited-dataset denial ignored | KILLED: `TestCitationFeedbackCitedDataset` |
| U9-19 | R-a | chat denial answered 102 | KILLED: `TestCitationFeedbackChatDenied` (pin extended to an unknown chat first) |
| U9-20 | D2 | start-up sweep dropped | KILLED: `TestStartForkEval` |
| U9-21 | R-h | runner never built | KILLED: `TestStartForkEval` |
| U9-22 | R-h | eval_store check dropped | KILLED: `TestStartForkEval` (first run SURVIVED; no-store-with-probe cell added) |
| U9-23 | R-a | session Update check removed | KILLED: `TestCitationFeedbackChatDenied` |
| U9-24 | registration | R9 route not registered | KILLED: `TestRouterServesForkEvalBehindAuth` |

Recorded deltas against the fork: none left after phase B r1 (R9 now decodes the body after the chat check, S2;
the R-j deadline is pinned through the handler, S9). R2's body decode follows `get_json(silent=True)`; a truthy
non-object body answers AttributeError (code 100) as the fork does.

U9 totals: 24 mutants, 24 killed (U9-4, U9-9, U9-10, U9-13, U9-15, U9-16, U9-22 after a rewrite or a new pin).

## Phase B r1 (fix commit "fix(WP9): phase B review r1")

Reviews: astra (runner.go) findings 1-3, sol findings 1-9 (scratchpad `review_wp9b_astra_0111a.md`,
`review_wp9b_sol_0111a.md`).

| Finding | Shape | Path | Pin |
|---|---|---|---|
| A1 | a start blocked in its first store write while Stop runs | Stop cancels under `Runner.mu`; it returns only after the start registered and its job ended; no store write after it returns | `TestStopWaitsForAStartInFlight` |
| A2 | a start for the key during the run's terminal write | terminal write + registry delete one step under `Runner.mu`; the start waits and starts a new job (never `Existing` for a finished run) | `TestFinishedRunIsNeverExisting` |
| A3 | slot release | deferred inside `attempt` (one attempt per closure) | `TestSchedulerCapsProbeCalls` (release before the call is R1-8) |
| S1 | terminal write refused once; refused twice; another user's runs; the key started again | retried as `error` "eval run store failed: <cause>"; else that error state kept in memory and overlaid on R3/R7 (`Runner.Overlay`) for that user only, cleared by the key's next start | `TestTerminalStoreFailure`, `TestRunsServeUnstoredStates` |
| S2 | R9: denied chat + any body; allowed chat + malformed body; decode error vs a session of another chat | 109 without decoding; the body's error answered once, nothing appended; decode before the session read | `TestCitationFeedbackDecodeOrder` (service), `TestCitationFeedbackRoute` (handler) |
| S3 | R8 corrupt file for `kb-1`, `kb_index_not_found_exception`, `kb_not_found` | 100 repr with `data: null`; 100 "No chunk found, please upload file and parse it." with `data: null`; 102 "No chunk found! Check the chunk status please!" without data | `TestEvalExceptionAnswers` |
| S4 | worker exception from RetrieveLegs and from a probe frame; eval rows of the golden's raising retrieval | `route.Error.Str` = the exception's `str`; the row's `error` is `str(exc)` | `TestRetrieveLegsAnswerAndErrorClasses`, `TestProbeAnswers`, `TestEvaluationEqualsTheForksRunner`, `TestEvaluationRows` |
| S5 | recalls 0.7/0.6/0.9/0.25 (golden cell from the vendored runner: mean 0.613, a left fold 0.612); 12 CPython 3.13.11 cells (int prefix, bool, int after a float, all ints, 1e16 cancellation, `-0.0`, an int past 2^53) | `pyMean` = CPython 3.13 `sum()` (exact int prefix, Neumaier `cs_add`, final compensation) / `len` | `TestEvaluationEqualsTheForksRunner` (TIE_CASES cell), `TestMeanIsPythonsSum` |
| S6 | — | the dead `finiteValue` branch removed; a fixture's NaN question is retrieved as text and scored as stored | `TestEvaluationNonFiniteQuestion`, golden NaN cell (no longer rewritten) |
| S7 | R2 body `{"symbol_map": "\ud800"}` | parsed with surrogate-pass; 102 "Unknown symbol_map '\ud800'. Available: ['music', 'tcm']" with the surrogate escaped in the body; no job | `TestStartCoverageLoneSurrogateMap` |
| S9 | R-j through the handler: two users' R2 with a valid cache while the only worker is busy; empty cache, busy twice then an answer | one probe call, two jobs; waits 1 s, 2 s inside a deadline of 30 s, job started | `TestStartCoverageProbeCache` |

S8 (§3.9 row, recorded here; the design is the coordinator's): **coverage row order**. The lab appends a concept's row in
plan order; the fork's `_run_coverage_job` appends in `asyncio.as_completed` order (`COVERAGE_CONCURRENCY` > 1), so
rows that tie inside one bucket (`weak`, `covered`, `absent`, `unprobed`) may be listed in a different order. Bucket
membership, counts and summaries are unaffected; with concurrency 1 (the golden) the orders are equal.

| Mutant | Finding | Edit | Result |
|---|---|---|---|
| R1-1 | A1 | Stop cancels without the registry lock | KILLED: `TestStopWaitsForAStartInFlight` |
| R1-2 | A2 | terminal write before (outside) the locked delete | KILLED: `TestFinishedRunIsNeverExisting` |
| R1-3 | S1 | no error-state retry | KILLED: `TestTerminalStoreFailure` |
| R1-4 | S1 | error state not kept in memory | KILLED |
| R1-5 | S1 | memory state not cleared by a new start | KILLED |
| R1-6 | S1 | overlay ignores the user | KILLED |
| R1-7 | S1 | R3/R7 skip the overlay | KILLED: `TestRunsServeUnstoredStates` |
| R1-8 | A3 | slot released before the call | KILLED: `TestSchedulerCapsProbeCalls` |
| R1-9 | S4 | row error = route message | KILLED: `TestEvaluationEqualsTheForksRunner`, `TestEvaluationRows` |
| R1-10 | S4 | RetrieveLegs drops `Str` | KILLED: `TestRetrieveLegsAnswerAndErrorClasses` |
| R1-11 | S4 | probe frame drops `Str` | KILLED: `TestProbeAnswers` |
| R1-12 | S5 | final compensation dropped | KILLED: `TestMeanIsPythonsSum`, `TestEvaluationEqualsTheForksRunner` |
| R1-13 | S5 | Neumaier branch fixed to one side | KILLED: `TestMeanIsPythonsSum` |
| R1-14 | S7 | silent body refuses surrogates | KILLED: `TestStartCoverageLoneSurrogateMap` |
| R1-15 | S7 | envelope writes the raw 3-byte surrogate | KILLED |
| R1-16 | S3 | exception answer without `data` | KILLED: `TestEvalExceptionAnswers` |
| R1-17 | S3 | `index_not_found_exception` mapping dropped | KILLED |
| R1-18 | S3 | `not_found` mapping dropped | KILLED |
| R1-19 | S2 | decode after the session read | KILLED: `TestCitationFeedbackDecodeOrder` |
| R1-20 | S2 | decode before the chat check | KILLED: `TestCitationFeedbackDecodeOrder` |
| R1-21 | S2 | handler does not stop after the body's answer | KILLED: `TestCitationFeedbackRoute` |
| R1-22 | S9 | R2 maps deadline 60 s | KILLED: `TestStartCoverageProbeCache` |
| R1-23 | S9 | cache bypassed (U5 code; proves the handler path) | KILLED: `TestStartCoverageProbeCache` |

Not mutated: the stopping path's registry delete (a stopped runner refuses every start with `ErrStopped`, so a
leftover entry is unobservable; equivalent). S3's 401 branch is unreachable here (no store or service error carries
`code == 401`) and is not ported.

Phase B r1 totals: 23 mutants, 23 killed.

## One envelope encoder (fix commit "fix(WP9): one envelope encoder")

The WP9 envelopes are written by phase A's encoder (`route.Jsonify`, the fork's jsonify: sorted keys, compact
separators, ensure_ascii, trailing newline); r1's `escapeSurrogates` is removed. `encodePyString` read a lone surrogate
held in its 3-byte form (a value decoded with `SurrogatePass`) as three U+FFFD; it now escapes it as `\udXXX`, as
Python does. The phase A route goldens are unchanged (`./internal/forkquery/...` green).

Oracle: the vendored `api_utils.get_json_result(data=…)`, `get_data_error_result(message=…)` and
`get_json_result(code=100, message=…)` under a Quart app context in the lab image (CPython 3.13.11, inert config via
`canonical_bootstrap.write_inert_config`), printing the response bytes; the data holds unsorted keys with an
upper-case and a non-ASCII key, a lone surrogate, an astral character, `<&>/`, `1.0`, `-0.0`, NaN, a 2^70 int.

| Shape | Path | Pin |
|---|---|---|
| success with that data; 102 error with a lone surrogate in the message; 100 exception with `data: null` | `evalAnswer` = `route.Jsonify` | `TestEnvelopesAreTheForksJsonify` (byte for byte) |

| Mutant | Edit | Result |
|---|---|---|
| E-1 | `evalAnswer` back to `pyvalue.JSONDumps` | KILLED: `TestEnvelopesAreTheForksJsonify` |
| E-2 | encoder's surrogate branch off | KILLED |
| E-3 | dict keys in insertion order | KILLED |
| E-4 | no trailing newline | KILLED |

The handler tests' raw-body assertions were rewritten to the compact sorted form (S7's pin now reads
`"message":"Unknown symbol_map '\ud800'. …"`). Totals: 4 mutants, 4 killed.

## U11a indent encoder (`internal/pyvalue`)

Oracle: `internal/pyvalue/testdata/indent_goldens.json`, printed by `vision_sidecar/harness/wp9_abstain_goldens.py
indent` (CPython `json.dumps(value, indent=2, ensure_ascii=…)`); `test_wp9_abstain_goldens.py` re-derives it (host
CPython 3.10 and the lab image's 3.13.11: OK, with the pyvalue testdata mounted as the README now lists).

| Shape | Path | Pin |
|---|---|---|
| `[]`, `{}`, `[[]]`, `{"a": {}}`, nested list/dict, unsorted keys, `1.0`, `-0.0`, 10^30, NaN/±Infinity, floats `1e16`/`1.5e-07`, non-ASCII, a non-BMP char, a lone surrogate, controls incl. U+007F, ` `, `<&>`, empty key, a record-like dict with NaN — each with `ensure_ascii` true and false | `JSONDumpsIndent` | `TestJSONDumpsIndentIsPythons` (AE-1) |

| Mutant | Edit | Result |
|---|---|---|
| U11a-1 | `ensure_ascii` ignored | KILLED: `TestJSONDumpsIndentIsPythons` |
| U11a-2 | empty list written `[\n]` | KILLED |
| U11a-3 | keys sorted (`encoding/json` order) | KILLED (first form's import edit did not match; rerun) |
| U11a-4 | key separator `:` | KILLED |
| U11a-5 | non-BMP char as one `\u` escape | KILLED |
| U11a-6 | U+007F not escaped | KILLED |
| U11a-7 | one-space indent | KILLED |

U11a totals: 7 mutants, 7 killed.

## U11b Go merge (`internal/forkeval/abstain`)

Oracle: `internal/forkeval/abstain/testdata/merge_goldens.json`, printed in the lab image by
`harness/wp9_abstain_goldens.py merge`: parity cells (scanned = the fresh records' documents) run the vendored
`merge_exported_candidates` unchanged; S5(a) cells run its source with exactly the retention line changed to test
`scanned` (asserted to occur once); a raise is recorded as `[type, str]`. `test_wp9_abstain_goldens` re-derives it
in the lab image (OK).

| Shape | Pin cell |
|---|---|
| labelled prior + equal fresh → label/labeler/labeled_at carried in fresh's key order | AE-2 (`carry`) |
| same key, canonical differs → no carry | AE-3 (`key only`) |
| prior without / with `{}` / with `null` canonical → kept | AE-4 |
| scanned document without fresh records → its prior dropped | AE-5 (`scanned zero fresh`, fix) |
| unscanned document → kept verbatim (`1.0` kept) | AE-6 |
| canonical `"x"`, `[1]` → AttributeError; doc_id a list, key a list → TypeError | AE-7 |
| canonical keys reordered; `1` vs `1.0` inside → carried | AE-3b |
| duplicate prior key → the later wins, both by the doc rule | AE-8 |
| duplicate key whose later record is in a scanned zero-fresh doc → fresh unlabelled | AE-8b (fix) |
| prior label null; labeler missing; canonical without doc_id; int prior key vs str fresh key; empty | parity |

All cells: `TestMergeExportIsTheOracle`.

| Mutant | Edit | Result |
|---|---|---|
| U11b-1 | carry-over dropped | KILLED |
| U11b-2 | old record kept instead of fresh | KILLED |
| U11b-3 | key-only match (canonical not compared) | KILLED (first form did not compile) |
| U11b-4 | falsy-canonical prior dropped | KILLED |
| U11b-5 | `scanned` replaced by the fresh records' documents (the fork's line) | KILLED |
| U11b-6 | every prior with a canonical dropped | KILLED |
| U11b-7 | canonical compared by `JSONDumps` bytes | KILLED |
| U11b-8 | first duplicate key wins | KILLED |
| U11b-9 | non-dict canonical silently kept | KILLED |
| U11b-10 | unhashable doc_id accepted | KILLED |
| U11b-11 | `prior_by_key` over the filtered prior | KILLED |

U11b totals: 11 mutants, 11 killed.

## U11e store writes (`internal/forkeval/store`, `internal/forkeval/abstain`)

U6's `lockFile` is blocking (`flock(LOCK_EX)`) and no non-blocking take existed (§8 item 3), so U11e adds
`Store.TryLockArtifact` beside it. The write side lives in the store package beside `replaceFile` (the design names
the abstain package; the store keeps its temp-and-replace primitive unexported): `WriteArtifactRecords` (S6),
`WriteABResult` (S5 file); the S5 payload and `PyIsoformatUTC` are in `internal/forkeval/abstain`.

Oracle: `internal/forkeval/abstain/testdata/write_goldens.json` (`harness/wp9_abstain_goldens.py writes`, lab image):
the bytes and modes the vendored `_write_records_unlocked` and `save_ab_result` (clock frozen) leave on disk;
re-derived by `test_wp9_abstain_goldens` in the lab image (OK).

| Shape | Pin |
|---|---|
| S4: non-ASCII preview with an astral char and quotes, NaN, `1.0`, 10^20, keyless/empty-key/non-dict records dropped, a padded id (path stripped, `dataset_id` as given), mode 0600 | `TestWritesAreTheForks` (AX-22) |
| S5: `model_id " m "` kept, a non-ASCII model id unescaped, `null`/`0.5`/`Infinity` in `ab_result`, empty dicts, µs 0 and 123456 | `TestWritesAreTheForks` (AB-7, AB-7b) |
| isoformat at µs 0 / ≠ 0 / 1 µs, a non-UTC location | `TestPyIsoformatUTC` (AB-7b) |
| lock held → second take `ErrBusy` at once; free after release; lock file 0644 | `TestTryLockArtifact` |
| replace fails → no temp file left, target untouched | `TestWriteFailureRemovesTheTemp` |

| Mutant | Edit | Result |
|---|---|---|
| U11e-1 | blocking `flock` | KILLED: `TestTryLockArtifact` (2 s guard) |
| U11e-2 | `EWOULDBLOCK` not mapped to busy | KILLED |
| U11e-3 | S4 without indent (`JSONDumps`) | KILLED: `TestWritesAreTheForks` |
| U11e-4 | records with an empty key kept | KILLED |
| U11e-5 | `dataset_id` stripped | KILLED |
| U11e-6 | S5 with `ensure_ascii` | KILLED |
| U11e-7 | fraction always printed | KILLED: `TestPyIsoformatUTC`, `TestWritesAreTheForks` |
| U11e-8 | `Z` suffix | KILLED |
| U11e-9 | local time kept | KILLED |
| U11e-10 | temp not removed on failure | KILLED: `TestWriteFailureRemovesTheTemp` (first form did not compile) |
| U11e-11 | `model_id` stripped | KILLED |

Deviation from the fork's writer: none in the bytes or modes; the lab also fsyncs the directory after the replace
(U6's `replaceFile`).

U11e totals: 11 mutants, 11 killed.

## U11a/b/e r1 (review `review_u11abe_sol_0111b.md`)

Fixes: #1 `WriteArtifactRecords`/`WriteABResult` refuse a lone surrogate with `UnicodeEncodeError` before any temp
file (as `WriteManaged`); #2 `MergeExport` evaluates the fork's `refreshed_docs` line (gold:208) for its raises,
after `prior_by_key` and before retention (retention still tests `scanned`); #3 `replaceFile` takes the store's
`FS` and logs a failed directory fsync after a successful rename instead of returning it (reaches U6's managed and
run writers, intended); #4 the AB-7 golden gains a payload with all five decisions (`no_crop`, `merge`, `split`,
`abstain`, `error`), µs 7 (here, not in U11f).

The harness computes `refreshed` in its own try: when the fork's line raises for a fresh list, the cell runs the
fixed body (identical to the vendored one up to retention) so the recorded raise is the function's own, in its
order (`prior before fresh`: the prior KeyError wins). Goldens regenerated in the lab image (CPython 3.13);
`test_wp9_abstain_goldens` re-derives all three sections there: OK (5 tests).

| Shape | Pin |
|---|---|
| fresh canonical `"x"` / `[1]` / `5` → TypeError (str/list index, not subscriptable); without `doc_id` → KeyError; `doc_id` a list → TypeError | `TestMergeExportIsTheOracle` (cells `fresh canonical *`, `fresh doc_id list`) |
| prior canonical `"x"` (AttributeError at retention) + fresh canonical without `doc_id` → the fresh KeyError first | `fresh before retention` |
| prior without `candidate_key` + bad fresh canonical → the prior KeyError first; prior / fresh without `candidate_key` → KeyError | `prior before fresh`, `prior key missing`, `fresh key missing` |
| lone surrogate in an S4 record and in an S5 payload → `UnicodeEncodeError`, target bytes unchanged, no `*.tmp` | `TestLoneSurrogateIsRefused` |
| replace onto a non-empty directory, both writers → error, no `*.tmp`, target untouched | `TestWriteFailureRemovesTheTemp` (extended to `WriteABResult`) |
| directory fsync fails after the rename (S4, S5, managed) → nil, files committed, one fsync attempt each through the seam | `TestReplaceCommitsDespiteADirFsyncFailure` |
| S5 payload with all five decisions in record order | `TestWritesAreTheForks` (AB-7) |

| Mutant | Edit | Result |
|---|---|---|
| R1-1 | surrogate guard removed from `replaceText` | KILLED: `TestLoneSurrogateIsRefused` (first form did not compile) |
| R1-2 | `WriteABResult` bypasses the guard | KILLED: `TestLoneSurrogateIsRefused` |
| R1-3 | dir-fsync error returned | KILLED: `TestReplaceCommitsDespiteADirFsyncFailure` (first form did not compile) |
| R1-4 | dir fsync through `OSFS{}`, not the store's `FS` | SURVIVED at first; the pin now counts the seam's calls → KILLED |
| R1-5 | fresh-side `refreshed_docs` evaluation removed | KILLED: `TestMergeExportIsTheOracle` |
| R1-6 | fresh `doc_id` hashability not checked | KILLED |
| R1-7 | str canonical answers AttributeError (the `.get` form) | KILLED |
| R1-8 | S5 `decisions` keys sorted | KILLED: `TestWritesAreTheForks` (only the new five-decision cell is unsorted) |

Suites: `go-lab-test.sh -count=1 ./internal/forkeval/... ./internal/handler/ ./internal/server/api/`: all ok.

U11a/b/e r1 totals: 8 mutants, 8 killed (R1-4 after the pin was strengthened).

## U11c sidecar abstain mode (`vision_sidecar/canonical_abstain.py`)

Frames: `vision_sidecar/testdata/abstain_frames.json` (`harness/wp9_abstain_frames.py`; 6 accepted, 34 refused, 4
results, 6 invalid results), read by `test_canonical_abstain` and by the Go tests of U11d. Runs: host CPython 3.10
`python3 -B -m unittest test_canonical_abstain` 30 tests OK (11 lab cells skipped); lab image (`labrun_rw.sh`, no
network) 30 tests OK in 445 s. Host mutants run `pymut.sh … host` (pytest over a scratch copy); lab mutants
`pymut.sh … lab` with the class named.

Input shapes × code paths (one pin per cell):

| Shape | Path | Pin |
|---|---|---|
| export frame: vision on, no picker, enrichment off | reader (no `check_inputs`) | `FrameTests.test_accepted_frames_and_their_endpoints` (AX-18) |
| A/B frame with a stub slot / a cloud slot (key mounted) / model strips to empty / `vlm_unresolvable` | reader, `endpoints()` | same (AB-1b: the pair Go's guard must derive) |
| cloud slot without the key | `chat_model_key` at read time | `test_cloud_slot_needs_its_key` |
| record with NaN/±Infinity, `1.0`, a big int, non-ASCII | reader (no `finite_tree` on `records`) | `test_records_carry_nonfinite_values_and_python_floats` (AG-8b) |
| 34 single mutations: extra/missing key, op, schema, scope fields and ids, gateway URL, settings, configs, name, generation, NaN outside records, unresolvable+slot / not bool / empty model, ref ≠ stripped model, slot with an empty model, model without slot, credential, type, endpoint scheme, model/language types, bucket ≠ KB, repeated key, no records, int key, `crop_member_ids` absent/str/other/repeated | reader codes | `test_refused_frames_by_code` (AG-6, AB-5b, AB-13) |
| outcome → result bytes (export, empty export, A/B, all lane_off) | serializer | `test_result_frames_are_the_serializers` |
| extra / missing outcome key, non-bool flag, non-str decision, NaN, non-dict record | serializer refusals | `test_serializer_refusals` |
| `get`: in set 200 / 500 / unanswered 404 / out of set / other bucket / 403 | `AbstainStorage.get` over a loopback gateway | `StorageTests.test_get_status_matrix` (AB-4a) |
| `obj_exist`: true / false / 502 / out of set / 403 / malformed body | `AbstainStorage.obj_exist` | `test_exists_status_matrix` (AB-4f) |
| gateway unreachable | transport error → None / False | `test_transport_failure_is_none_and_false` |
| put / delete | denied | `test_no_write` |
| lookup: the slot's triple / other tenant / type / unstripped id; unresolvable triple / other id; no slot | `abstain_vlm_lookup` | `LookupTests` |
| decision store constructed | deny class | `test_decision_store_is_never_built` (AB-3) |
| vendored record → S11 record; vendored version or `crop_img_ids` moved | `export_record` | `RecordTests` (AX-6 shape) |
| schema dispatch; isolation mode and 3 h budget | `canonical.main`, `run_abstain_mode` | `DispatchTests` |
| lab, PDF under dataset grouping (doc size 512) with the first candidate's ids swapped | vendored loader + `abstain_candidates_for_labelling` + `build_candidate_record`, S11 rebuild | `LabExportTests.test_records_are_the_forks_with_the_s11_fix` (AX-6, AX-24): five records equal the fork's chain over the same rows except `crop_member_ids` (walk order) and `p2-4a-2`; canonical ids sorted |
| lab, engine settings and the script's DB reads | `install_export` | `test_engine_settings_and_denied_reads` |
| lab, the same configs on a `.docx` | ungrouped by config: no read | `test_ungrouped_config_reads_nothing` (AX-24) |
| lab, text collection absent | `index_exist` false → `[]` | `test_missing_collection_is_zero_candidates` (AX-17) |
| lab, crop order `["m-b","m-a"]`, canonical sorted, stub keyed on the crop order | candidates from `crop_member_ids` | `LabABTests.test_s11_sends_the_crop_order_ids` (AB-5) |
| lab, five records, no cap, no store | unpatched `_adjudicate_candidate` | `test_every_record_is_called_without_a_cap_or_a_store` (AB-2, AB-3, AB-11) |
| lab, crops: out of set, missing (500, exists false), not an image (exists true), `""`, no hyphen, 500 + exists 502, 3 crops for 2 members | vendored crop paths over `AbstainStorage` | `test_crop_paths` (AB-4a..AB-4g) |
| lab, model `"  "` / no such factory / `vlm_unresolvable` | three lane_off producers | `test_lane_off_producers` (AB-6a/6b/6c) |
| lab, duplicate str `candidate_key` | two calls, the later decision | `test_duplicate_keys_call_twice_and_keep_the_later_decision` (AB-12) |
| lab, `language "Deutsch"` | `LLMBundle(lang=)` | `test_language_reaches_the_bundle` (AB-15) |
| lab, a lane one decision short | `decision_count` | `test_a_short_lane_is_a_boundary_failure` |

| Mutant | Edit | Result |
|---|---|---|
| C-1 | `finite_tree` over `records` too | KILLED: accepted frames, non-finite record |
| C-2 | permutation check removed | KILLED: refused frames (other, repeated) |
| C-3 | `candidate_key` str check removed | KILLED: refused frames (int key) |
| C-4 | slot ref compared with the unstripped model | KILLED |
| C-5 | `vlm_unresolvable` admits a slot | KILLED |
| C-6 | bucket check removed | KILLED |
| C-7 | `get` asks for an out-of-set key | KILLED: `test_get_status_matrix` |
| C-8 | 403 read as None/False | KILLED: both status matrices |
| C-9 | exists non-200 raises | KILLED: exists matrix, transport |
| C-10 | `endpoints()` without the slot pair | KILLED: accepted frames |
| C-11 | lookup strips the asked id | KILLED: `LookupTests` |
| C-12 | `crop_member_ids` appended at the end | KILLED: `RecordTests` |
| C-13 | version not bumped | KILLED: `RecordTests` |
| C-14 | dispatch branch removed | KILLED: `DispatchTests` |
| C-15 | budget entry removed | KILLED: `DispatchTests` |
| C-16 | non-bool `all_lane_off` serialized | KILLED: serializer refusals |
| C-17 | a model without slot or `vlm_unresolvable` admitted | KILLED: refused frames |
| L-1 | `crop_member_ids` sorted | KILLED: `LabExportTests` |
| L-2 | `grouping_effective_parser_config` not applied | KILLED: `LabExportTests` |
| L-3 | A/B candidates from `canonical.member_ids` (the fork's line) | KILLED: `test_s11_sends_the_crop_order_ids` |
| L-4 | `bounded_adjudicator` (cap 1) installed | KILLED: five-record and duplicate-key cells |
| L-5 | out-of-set `get` raises (enrich mode's storage) | KILLED: `test_crop_paths` |
| L-6 | language dropped | KILLED: `test_language_reaches_the_bundle` |
| L-7 | refused model denies instead of LookupError | KILLED: `test_lane_off_producers` (unresolvable) |
| L-8 | count check removed | KILLED: `test_a_short_lane_is_a_boundary_failure` |
| L-9 | `all_lane_off` always false | KILLED: `test_lane_off_producers` (all three) |
| L-10 | `install_export` skipped | KILLED: `test_engine_settings_and_denied_reads` |

U11c totals: 27 mutants, 27 killed.

## U11d Go wire and gateway (`internal/ingestion/forkindex`, `internal/visioncanonical`, `internal/ingestion/forkrun`)

Gate (AG-4): `go-lab-test.sh -count=1 -v ./internal/ingestion/forkindex/... ./internal/ingestion/forkrun/...
./internal/visioncanonical/...` → all ok; the 442 `--- PASS` names of the baseline log (`u11_baseline.log`) are a
subset of the 455 now (13 new, none lost, `TestEnrichHoldsTheTenantLockExclusive` among them); no existing test
file changed (`git status`: only `gateway.go`, `enrichment.go`, `sidecar.go` modified, the rest new files).

| Shape | Path | Pin |
|---|---|---|
| Abstain attempt: Qdrant exists/scroll, state, decisions get/put, objects put/delete, checkpoint get/put, POST `/objects/get`, document status | `ServeHTTP` choke, before any route | `TestAbstainAttemptAdmitsObjectReadsOnly` (AG-1) |
| exists in set (true/false), get in set (bytes / failed → 500), out-of-set key or bucket → recorded 403, exists backend failure → 502 + note | `serveObjectExists`/`serveObjectGet` on an Abstain attempt | `TestAbstainAttemptObjectReads` (AG-3) |
| Abstain + DocID / enrichment / visual graph / chunks / objects / chat / vision collection / vision settings / no TaskID / vision collection name; the valid attempt; the export's dry-run attempt (checkpoint get/put → 403, no task row) | `New` | `TestNewValidatesTheAbstainAttempt` (AG-2) |
| export dry-run attempt without text ids: exists and scroll forwarded | `serveQdrant` (§8) | `TestAbstainExportAttemptForwardsTheLoadersReads` |
| every accepted frame valid with the sidecar's endpoint pair; every refused frame refused (decoder or check), the settings triple exempt | `valid`, `AbstainModelEndpoint`, `AbstainRecordKey` | `TestAbstainFramesAgreeWithTheSidecarReader` (AG-6, AB-1b) |
| A/B frames: the records bytes equal the sidecar frame's (NaN/±Infinity, `1.0`, big int, non-ASCII); key order | `frame` | `TestAbstainABFrameSplicesTheRecords` (AG-8, AG-8b) |
| result frames → pyvalue values in order; extra key, missing / non-bool `all_lane_off`, a decision not sent, more decisions than records, another request id, NaN → `ErrResult` | `checkResult`, `validateAbstainResult` | `TestAbstainResultValidation` (AG-7, AB-14) |
| invalid request, relative executable | `CallAbstain` before the process | `TestCallAbstainRefusesBeforeTheProcess` |
| export call: reads through the gateway, checkpoint write refused and recorded, no lock | `ProcessSidecar.AbstainExport` | `TestAbstainExportReadsWithoutTheLock` (AG-5) |
| A/B call: admitted crop read with the store's reads, no lock; an out-of-set read → the call's refusal | `ProcessSidecar.AbstainAB` | `TestAbstainABReadsTheAdmittedKeys`, `TestAbstainABRecordsAnOutOfSetRead` (AG-5, AB-16 process half) |
| inventory of two documents sharing a key, another dataset | `SQLStore.DatasetObjectInventory` | `TestDatasetObjectInventory` |

| Mutant | Edit | Result |
|---|---|---|
| D-1 | abstain choke removed | KILLED: `TestAbstainAttemptAdmitsObjectReadsOnly` |
| D-2 | choke ignores the method | KILLED |
| D-3 | scope rule without `Abstain` | KILLED: three tests |
| D-4 | exclusion check removed | KILLED: `TestNewValidatesTheAbstainAttempt` |
| D-5 | `VisionSettings` not excluded | KILLED |
| D-6 | exists enrichment-only | KILLED: `TestAbstainAttemptObjectReads` |
| D-7 | records through `json.Marshal` | KILLED: `TestAbstainABFrameSplicesTheRecords` |
| D-8 | ref vs the unstripped model | KILLED: `TestAbstainFramesAgreeWithTheSidecarReader` |
| D-9 | unresolvable admits a slot | KILLED |
| D-10 | bucket check removed | KILLED |
| D-11 | permutation check removed | KILLED |
| D-12 | https default port 80 | KILLED |
| D-13 | decisions key subset unchecked | KILLED: `TestAbstainResultValidation` |
| D-14 | (length check removed) | not run: equivalent. A dict's keys ⊆ the sent `candidate_key` set already bound its size by the records'; the check stays as the design states it |
| D-15 | `all_lane_off` decoded loosely | KILLED |
| D-16 | extra result keys admitted | KILLED |
| D-17 | A/B takes the tenant lock | KILLED: both A/B process tests |
| D-18 | inventory filtered by bucket | SURVIVED (equivalent on lab data: an inventory row's bucket is its KB) |
| D-18b | inventory filtered by `doc_id` | KILLED: `TestDatasetObjectInventory` |
| D-19 | request id not compared | KILLED |
| D-20 | `candidate_key` type check dropped | not compiled; equivalent: a failed str assertion yields `""`, which is refused |
| D-21 | inventory not deduplicated | SURVIVED at first (no shared key in the fixture); a second document with the same key added → KILLED |

U11d totals: 21 mutants run, 19 killed, 1 survived as equivalent (D-18), D-14 and D-20 equivalent by construction.

## U11c/d r1 (fix commit "fix(WP9): U11c/d review r1")

Reviews `review_u11wire_astra_0111c.md` (astra, SHIP WITH FIXES) and `review_u11cd_sol_0111c.md` (sol, SHIP); F2
found by both. Gate (AG-4) re-run: `go-lab-test.sh -count=1 -v` over `forkindex`, `forkrun`, `visioncanonical` → all
ok; the 1274 `--- PASS` names of `u11_baseline.log` are a subset of the 1288 now (none lost). Sidecar: frames
regenerated (`python3 -B harness/wp9_abstain_frames.py --write`); host `python3 -B -m unittest
test_canonical_abstain` 30 OK (11 lab skipped); lab image (`labrun_rw.sh`, no network) 30 OK in 464 s; `vendor_tool.py verify`
verified (no vendored file changed).

| Finding | Shape | Path | Pin |
|---|---|---|---|
| F1 | result `"all_lane_off": null` | `checkResult` (exact `true`/`false`) | `TestAbstainResultValidation` over the new invalid frame (AG-7) |
| F2 | `http://CHAT-STUB:8080/v1`, `http://chat-stub:08080/v1`, `https://chat-stub:0/v1`, `https://API.Example.com/v1` | `AbstainModelEndpoint` = `_model_endpoint` (lowercased host, int port, `port or default`) | `TestAbstainFramesAgreeWithTheSidecarReader` + `test_accepted_frames_and_their_endpoints` (AB-1b) |
| F3 | `api_base` of 322 bytes; `api_base` with a trailing space | `validAbstainSlot` (no identifier cap, no whitespace rule) | same two tests |
| F4 | `parser_config` with a repeated key; `kb_parser_config` with `1e400` | `jsonObject` → `inspectJSON` | `TestAbstainFramesAgreeWithTheSidecarReader` (raw configs reach the check) + `test_refused_frames_by_code` (`duplicate_json_key`, `json_number`) |
| binding | `Abstain` attempt with a key of another bucket | `forkindex.New` | `TestNewValidatesTheAbstainAttempt` ("foreign bucket") |
| binding | the A/B gateway admits the request's keys; a request naming another dataset | `ProcessSidecar.AbstainAB` (one slice: `request.ObjectKeys`) | `TestAbstainABAdmitsTheRequestsKeys` |
| doc | settings triple exemption | test comment: fails closed in `read_settings`, not parity (`CallAbstain` forwards the caller's settings) | — |

Remaining divergence (fail-closed, recorded): Go's `url.Parse` refuses an `api_base` with leading whitespace or a
control character that Python's `urlsplit` strips; `jsonObject` refuses a lone-surrogate escape in a config, which
Python admits (Go's own configs are `json.Marshal` output and never carry one).

| Mutant | Edit | Result |
|---|---|---|
| R1-1 | `all_lane_off` through `json.Unmarshal` into a bool | KILLED: `TestAbstainResultValidation` |
| R1-2 | host not lowercased | KILLED: `TestAbstainFramesAgreeWithTheSidecarReader` (first run did not compile: unused import; rerun with `TrimSpace`) |
| R1-3 | port 0 kept | KILLED: same |
| R1-4 | port text as typed | KILLED: same |
| R1-5 | 255-byte cap on `api_base` | KILLED: same |
| R1-6 | whitespace rule on `api_base` | KILLED: same |
| R1-7 | `jsonObject` without `inspectJSON` | KILLED: same |
| R1-8 | gateway bucket check removed | KILLED: `TestNewValidatesTheAbstainAttempt` |
| R1-9 | gateway keys not the request's | KILLED: `TestAbstainABAdmitsTheRequestsKeys` |
| R1-10 | request/attempt dataset check removed | KILLED: same |

U11c/d r1 totals: 10 mutants, 10 killed.

## U11f commands (`cmd`, `internal/forkeval/abstain`, `internal/dao`, `internal/server/bootstrap`)

Goldens: `internal/forkeval/abstain/testdata/command_goldens.json` (`harness/wp9_abstain_goldens.py commands`, pure
CPython; `test_wp9_abstain_goldens` reruns it). The runner pins run the real `store.Store` on a temp dir behind a
recording wrapper, a fake database and a fake sidecar; AX-23 and AB-16 run the real `forkrun.ProcessSidecar` over a
helper process (`TestAbstainCommandHelperProcess`), so a gateway refusal reaches the command as in production.

Input shapes × code paths (one pin per cell; cells pinned by U11b-U11e are cited, not repeated):

| Shape | Path | Pin |
|---|---|---|
| export: hand-edited prior (NaN, `1.0`) of an unscanned document + one fresh record (non-ASCII), two DONE documents | order KB → lock → read → calls → write → unlock → read-back; S4 bytes | `TestExportOrderBytesAndStdout` (AX-1, AX-22) |
| export: prior merge + unsure of unscanned documents, one fresh | stdout from the file read back | same (AX-21, counts 3,1,1,0,1) |
| lock held by another descriptor | `lock` → `abstain_busy` | `TestExportLockHeld` (AX-2), `TestABLockHeld` (AB-9) |
| two exports of one parse, label between; reparse (new `pipeline_log_id`) | merge carry; generation sent | `TestExportCarriesLabelsWithinAParse` (AX-3, AX-8) |
| dataset absent | `readKB` before the lock | `TestExportMissingDataset` (AX-4) |
| second document's call fails | abort, no write, lock released | `TestExportAbortsOnACallFailure` (AX-5) |
| rescanned document with zero candidates; generation `""` and nil | `scanned`, D20 skip | `TestExportDropsTheRecordsOfARescannedDocument` (AX-5b, AX-9) |
| `--doc-id` absent / other dataset / not DONE / valid | per-document re-checks | `TestExportDocIDChecks` (AX-10) |
| no fork profile; corrupt prior | `abstain_profile` before the lock; `abstain_corrupt` | `TestExportRefusals` (AX-19, AX-20) |
| profile configs, name, scope, request id | export request | `TestExportRequest` (AX-24 Go half; the sidecar half is U11c) |
| export sidecar writes through the dry run (real process) | `callFailure` refusal | `TestExportFailsOnAGatewayRefusal` (AX-23) |
| model `" Modèl "`, microsecond clock, stub URL host in upper case | S5 bytes, stdout, guard derivation | `TestABPayloadAndStdout` (AB-7, AB-10, AB-1b) |
| unlisted stub URL; cloud base unlisted; cloud base listed (key checked) | endpoint guard before the spawn | `TestABEndpointGuard` (AB-1) |
| `--model ""` / `"  "`; refused model; store read error | Decision 12 producers | `TestABModelResolution` (AB-6a, AB-6c, AB-6d) |
| labels merge/split/unsure/null/"Merge"/1, duplicate str key; none; int key | labelled filter, hint, shape guard | `TestABLabelledRecords` (AB-8, AB-12, AB-13) |
| crop ids: in set, other bucket, not inventoried, no hyphen, `""`, non-str, repeated, key with hyphens; inventory row of another bucket | `objectKeys` | `TestABObjectKeys` (Decision 10, D21) |
| backend note; invalid result | `callFailure` | `TestABCallOutcomes` (AB-4f, AB-14 runner half) |
| A/B sidecar reads an out-of-set crop (real process) | `callFailure` refusal | `TestABFailsOnAGatewayRefusal` (AB-16) |
| task COMPLETED / RUNNING, no task + run 3 / run 1, no file link; KB with status 0; absent rows | `SQLReads` (list, status, KB, document) | `TestSQLReads` (AX-7, K12) |
| task status wins over run; run fallback; nil log id; absent row; bound SQL | `DocumentIngestionStatus` | `TestDocumentIngestionStatus` (dao) |
| flag forms, defaults, required flags, help without them, combinations | `parseArgsFrom`/`forkAbstainArgs`, server type and name | `TestParseArgsForkAbstain` |
| `=export --help`, `=ab --help`, `--help` | `printHelpTo` | `TestPrintHelpForkAbstain` |

Cited, not repeated: AX-6, AX-17, AX-18, AX-24 (sidecar half), AB-2..AB-5b, AB-6b, AB-11, AB-15 (U11c); AG-*,
AB-14 (U11d); AE-* (U11b); AB-7b (`PyIsoformatUTC`, U11e).

DryRun-equivalent probe of the new SQL (`TestDocumentIngestionStatus` logs the statement the helper ran):
`SELECT CASE … END as ingestion_status, ingestion_task.pipeline_log_id as pipeline_log_id FROM document LEFT JOIN
ingestion_task ON … AND NOT EXISTS (… newer_ingestion_task …) WHERE document.id = ? LIMIT 1 [doc-done]`.

Runs: `go-lab-test.sh -count=1` over `cmd`, `server/bootstrap`, `dao`, `forkrun`, `forkindex`, `visioncanonical`,
`forkeval/...`, `common`, `server/api` → all ok; `-run '^$' ./...` compiles every package (166 ok). Host
`python3 -B -m unittest test_wp9_abstain_goldens` 6 OK (3 lab skipped). Mutants: `u11f_mut.sh`, `u11f_mut2.sh`
(scratchpad).

| Mutant | Edit | Result |
|---|---|---|
| F-1 | lock taken only around the merge and write (prior read before it) | KILLED: `TestExportOrderBytesAndStdout`, `TestExportLockHeld` |
| F-2 | a held lock proceeds | KILLED: `TestExportLockHeld`, `TestABLockHeld` |
| F-3 | merge bypassed (fresh only) | KILLED: four export tests |
| F-4 | lock taken before the KB read | KILLED: `TestExportMissingDataset` and others |
| F-5 | a failed call breaks the loop and writes | KILLED: `TestExportAbortsOnACallFailure`, AX-23 |
| F-5b | lock never released | KILLED: same |
| F-6 | `scanned` not passed | KILLED: `TestExportDropsTheRecordsOfARescannedDocument` and others |
| F-7 | `""` generation exported | KILLED: same |
| F-8 | dataset check dropped | KILLED: `TestExportDocIDChecks` |
| F-9 | DONE check dropped | KILLED: same |
| F-10 | profile kind not checked | SURVIVED at first (only the absent row was pinned); the "upstream" profile cell added → KILLED: `TestExportRefusals` |
| F-11 | corrupt read as `[]` | KILLED: `TestExportRefusals` |
| F-12 | summary from the fresh records in memory | KILLED: `TestExportOrderBytesAndStdout` (first run did not compile; rerun) |
| F-14 | gateway refusal ignored | KILLED: `TestExportFailsOnAGatewayRefusal`, `TestABFailsOnAGatewayRefusal` |
| F-15 | endpoint guard skipped | KILLED: `TestABEndpointGuard` |
| F-16 | guard compares the raw URL host | KILLED: `TestABPayloadAndStdout`, `TestABEndpointGuard` |
| F-17 | empty model resolved | KILLED: `TestABModelResolution` |
| F-18 | refused model fails the command | KILLED: same |
| F-19 | store read error read as `lane_off` | KILLED: same |
| F-20 | stripped `model_id` written | KILLED: `TestABPayloadAndStdout` |
| F-21 | stdout without `ensure_ascii` | KILLED: same |
| F-22 | `unsure` labelled (store filter) | KILLED: `TestABLabelledRecords` |
| F-23 | no hint on zero labelled records | KILLED: same |
| F-24 | A/B unlocked (the fork's read) | KILLED: `TestABLockHeld`, `TestABPayloadAndStdout` (first run did not compile; rerun) |
| F-26 | record-shape guard dropped | KILLED: `TestABLabelledRecords` |
| F-28 | bucket check dropped | KILLED: `TestABObjectKeys` |
| F-29 | inventory check dropped | KILLED: same |
| F-30 | repeated key admitted | KILLED: same |
| F-32 | DONE list admits RUNNING | KILLED: `TestSQLReads` (first form did not compile; rerun) |
| F-32b | list oldest first | KILLED: `TestSQLReads` |
| F-33 | KB read with a status filter | KILLED: `TestSQLReads` |
| F-34 | file join in the status helper | KILLED: `TestSQLReads` (first run: package list mis-quoted; rerun) |
| F-35 | status expression without the run fallback | KILLED: `TestDocumentIngestionStatus` |
| F-36 | fixed generation sent | KILLED: five export tests |
| F-37 | empty configs sent | KILLED: `TestExportRequest` |
| C-1 | required flags checked under `--help` | KILLED: `TestParseArgsForkAbstain`, `TestPrintHelpForkAbstain` |
| C-2 | combination with a mode flag admitted | KILLED: `TestParseArgsForkAbstain` |
| C-3 | no `English` default | KILLED: same |
| C-4 | `--doc-id` with ab admitted | KILLED: same |
| C-5 | export usage case removed | KILLED: `TestPrintHelpForkAbstain` |
| C-6 | server type case removed | KILLED: `TestParseArgsForkAbstain` |
| C-7 | ab without `--model` admitted | KILLED: same |

U11f totals: 42 mutants, 42 killed (F-10 after one added cell). Not pinned by a unit test: `main`'s dispatch
(`runForkAbstain` after `dao.InitDB`/`checkDatabaseVersion`, before the engine) and `NewCommands`' wiring: the main
agent's post-build `--fork-abstain=export --help` / `=ab --help` runs and U13 cover them.

## U11g register and notes (docs only)

No code, so no mutant. Check of the unit's failure state ("an entry without its pin ids"): the register's S5(a) entry
names AE-5 and AX-5b, its S11 entry AX-6 and AB-5, each with "Lab fix: WP9 U11" and the production fix steps left as
they were (`grep -n "Lab fix: WP9 U11" docs/develop/production_bug_register.md` → 2 lines). U10 M6 and its "Not
verified" line now name the crop-order stub keys. Written in this branch only; the main agent merges the register.

## U11f/g r1 (fix commit "fix(WP9): U11f/g review r1")

Review `review_u11fg_sol_0111d.md` (sol, SHIP WITH FIXES): six findings, all verified and fixed. Mutants as above
(`u11fg_r1_mut.sh` over `mutate_b.sh`, scratchpad; the helper runs its edit script with `python3 -B`).

Input shapes × code paths:

| Shape | Path | Pin |
|---|---|---|
| 1001 linked COMPLETED documents sharing one `create_time` | `SQLReads.DoneDocuments`: one list read (Offset 0, Limit 1,000,000, the fork's page), each id once | `TestSQLReadsDoneDocumentsOneRead` (#1) |
| `ab_result` without `p1_vlm`; without `deltas` | `ab`: stdout built before `WriteABResult` → `ab_result`, prior S5 bytes kept, nothing printed, lock released | `TestABMalformedResultKeepsS5` (#2) |
| a DONE document without a document config; one with a config that differs from the profile | `exportDocument` → `PlanConfigs`: `parser_config` the document's, `kb_parser_config` the profile's | `TestExportRequest` (#3, AX-24 Go half) |
| `--doc-id ""` | `export`: empty is absent (the fork's `if args.doc_id:`) → every DONE document | `TestExportDocIDChecks` (#4) |
| `--fork-abstain=export` missing `--dataset`; `-fork-abstain=ab` missing `--model`; an unknown flag after and before `--fork-abstain`; `--api --port x`; `--fork-abstain` after `--`; `--dataset kb1` / `--dataset fork-abstain` without the command | `reportArgsError`: one stderr line `fork-abstain: args: <detail>` when the command line names the command, else the server's stdout line; exit 1 either way (`main`) | `TestReportArgsError` (#5) |

#6 is a comment (`PlanConfigs`), no mutant.

| Mutant | Edit | Result |
|---|---|---|
| G1-1 | one read with Limit 1000 | KILLED: `TestSQLReadsDoneDocumentsOneRead` |
| G1-2 | the former offset loop (pages of 1000) | KILLED: same (two list reads) |
| G2-1 | the former order (write S5, release, then build stdout) | KILLED: `TestABMalformedResultKeepsS5` |
| G3-1 | `PlanConfigs(profile, nil)` (document config dropped) | KILLED: `TestExportRequest` |
| G3-2 | `parser_config` from the profile's config | KILLED: same (first form did not compile; rerun) |
| G3-3 | `kb_parser_config` from the document's config | KILLED: same (first form did not compile; rerun) |
| G4-1 | `--doc-id ""` sent as a document id | KILLED: `TestExportDocIDChecks` |
| G5-1 | the command's line never chosen | KILLED: `TestReportArgsError` |
| G5-2 | only the exact token `--fork-abstain` recognised | KILLED: same (first form did not compile; rerun) |
| G5-3 | no stop at `--` | KILLED: same |
| G5-4 | a flag value `fork-abstain` recognised | KILLED: same |
| G5-5 | every parse error on the command's line | KILLED: same |

U11f/g r1 totals: 12 mutants, 12 killed (G3-2, G3-3, G5-2 after a non-compiling first form).

## U12 mutation pass (docs only)

Every section above records its mutants: 363 over 21 sections, 361 killed. D-18 survived as equivalent on lab data
(an inventory row's bucket is its KB), D-20 is equivalent and does not compile, D-14 was not run (equivalent by
construction). No pin survived a non-equivalent mutant, so no unit goes back. U12 changes no code, so it adds no
mutant.
