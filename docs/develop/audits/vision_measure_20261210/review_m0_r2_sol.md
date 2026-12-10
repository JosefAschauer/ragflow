# Review r2 (cap): M0 enumeration and design r2 (2026-12-10)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.175.0, `-s read-only`, exit 0, tree unchanged,
`.serena/project.yml` md5 unchanged). The lead's reviewer agent checked every Codex finding at file:line and
added its own checks, including read-only lab qdrant-go probes at 172.20.0.2:6333.
Scope: `inputs/m0_enum.md` at 3a1c28a844, and the working-tree diff of `design.md` (r1 -> r2).

## Impact checked

Codex's CodeGraph run reports the index is up to date on `spike/go-qdrant-rc1` (8,706 files). Provenance per row: **C** = Codex's CodeGraph run; **R** = this agent's `codegraph callers` plus direct reads.

| Symbols | Tool | Callers / readers found |
|---|---|---|
| `stderrGrammar`, `process.readStderr`, `init_root_logger` | C: explore/callers/impact; R: read and grep | `spawn` installs the grammar. Worker start-up, exchange and pool paths read only `lastLine`. `init_root_logger` callers: `ragflow_server`, `task_executor`, `sync_data_source`, `admin_server`. No canonical worker calls it. |
| `Runner.evaluation`, `payload`, `Store.GoldSet`, `FrameLegs`, `_chunk_docs`, `_score_retrieval` | C: node/callers/callees; R: read | router -> eval handler -> runner -> GoldSet -> `RetrieveLegs` -> probe `score` -> `_chunk_docs` |
| `Shell.serve`, `implicitScope`, `APIKeys`, `ranked.render` | C: explore/callers; R: read | `/retrieval` and the eval job share `serve`. `render` renames 7 keys and passes every other key through. |
| `install_kb_adapters`, `install_adapters`, `configure`, `ci.qdrant_connection`, `get_vision_generations`, `Worker.retrieve`, `ProbeWorker.retrieve_legs` | C: node/callers; R: read | The query worker calls `retrieve(request)` with the defaults (by_children True, no symbol domains), `canonical_query.py:776`. The probe calls it with the legs and the expanded question, `canonical_probe.py:177-186`. |
| `Dealer._vision_branch_candidates` | R: `codegraph callers` | One production caller, `_apply_vision_branch` (`search.py:2578`), reached from `Dealer.retrieval` (`search.py:2898`). The other callers are 3 vendored unit tests. |
| `_weighted_rrf_candidates`, `_hydrate_non_text_candidate`, `_merge_vision_payload_into_ranked_chunk`, `retrieval_by_children` | C: explore; R: read | Fusion, then the hydration that sets `source_branch`, then page slicing (`search.py:2976-2989`), then child substitution in the worker |
| `QdrantConnection.search`, `_build_filter`, `_query_points_multivector`, `_matches_condition`, `index_exist`, `_ensure_sparse_schema`, Go `Gateway.serveQdrant`/`relay`, `registry` collection set | C: explore/callers; R: read (`registry.go`, `gateway.go`, `index_exist`, `_ensure_sparse_schema`, `make_transport`) | The gateway relays the exact bytes or refuses (403). The worker's transport turns a refusal into `GatewayRefused(BaseException)` (`canonical_query.py:463-479`, `68`), which `index_exist`'s `except Exception` does not catch, so a refusal fails loudly. The delegation admits only the legacy name and the per-KB names at Go's generation (`registry.go:238-260`). |
| `Registry.Admitted` (the gateway's admitted-shape ledger) | R: `codegraph callers Admitted` | Only tests call it in `forkquery`. The one production reader is the chat answer turn's log line (`chat_fork_stream.go:71-73`, via `forkanswer`). `/retrieval` does not log it. |

## Answers

**Q1. Are M0's facts right?** Yes for X1, X2 and the scope, with two corrections.
- X1 holds, and on stronger grounds than M0 gives. Both canonical workers `dup2` stdout and stderr to `/dev/null`
  before loading anything (`canonical_query.py:847-855`, `canonical_probe.py:249-258`), so Python logging never
  reaches the fd that Go reads. Go's grammar filter (`process.go:31-36`, `157-177`) is a second barrier.
- X2 holds: `runner.go:621-641`, `fork_eval_copy.py:222-243`.
- X3 is right about the payload (`runner.go:492-502`) and the route (`route.go:561-571`), but wrong about fetch
  depth. 10 is the eval job's `knn_top_k`, not the text lane's fetch depth.
  - The text window is `max(30, ceil(64/page_size)*page_size)` (`search.py:2742-2743`): 70 for page_size 10 and
    80 for page_size 20.
  - Qdrant takes `max(limit+offset, topn)` (`qdrant_conn.py:1701`), which gives 70 for the eval job and 1024 for
    E-a. The formula was read; that `topn` equals `knn_top_k` is from Codex's reading of `Dealer.search`.
- Condition: the clauses are right (`search.py:599-601`; the helpers at `1207-1232` compose `must_not.exists` with
  `artifact_group_kind` and `navigation_kind_kwd`, each read). The `available_int` translation is at `qdrant_conn.py:604-608`. The filter goes
  on the **prefetch only** (`qdrant_conn.py:791-822`), and the late `query_points` call carries no filter. This is
  equivalent for (b), because the late stage only re-ranks filtered prefetch hits. It matters for the harness's
  single-stage variants (a) and (c).
- The Python re-check (`qdrant_conn.py:469-486`) rejects a non-numeric `available_int` that Qdrant's
  `must_not range` lets through. Keeping the drop count is the right control.
- `implicitScope` (`route.go:698-708`, `761-786`): described correctly.

**Q2. Is R-a sound?** It is sound as a **fixed-input** reference for the vendored candidate algorithm. It does not
show that the sibling matches the live lane, and the design says it substitutes "only the encoder", which is not
true. What diverges from the live query worker:
- **Qdrant path.**
  - Live goes through the Go gateway (`canonical_index.py:610-624`, `<gateway>/qdrant` with a token transport).
    The gateway relays the bytes unchanged or refuses (`gateway.go:144-206`, `269-276`).
  - A refusal is not swallowed: `GatewayRefused` is a `BaseException` (`canonical_query.py:68`, `463-479`), so
    `index_exist`'s `except Exception` (`qdrant_conn.py:1418-1423`) lets it through, and the live call fails loudly.
    The gateway never rewrites a body, so for an admitted request the only divergence is the transport.
  - The admitted set is the legacy name plus the per-KB names at Go's `VisionGeneration` (`registry.go:238-260`).
- **Generations.**
  - Live `get_vision_generations` is the frame-bound adapter (`canonical_query.py:551-559`). Unbound it raises
    `query_unbound`; the stock version reads MySQL.
  - The sibling therefore needs its own generation source, and the run must record that it equals the Go row's.
- **Sparse model.**
  - With a real sparse model the sibling runs the sparse-only search, which calls `_ensure_sparse_schema`
    (`qdrant_conn.py:1745-1748`, `887-896`), an `update_collection` write when `sparse` is missing.
  - All three per-KB collections have `sparse` today (read-only probe), so this is latent.
  - The vision list does not depend on the sparse model, so R-a should pass `sparse_model=None`.
- **parser_config.** Live receives it from Go's frame `kbs` rows (`read_kbs`, `canonical_query.py:340-369`). The
  sibling must read the same `fork_dataset_profile.parser_config`.
- **Encoding.** R-a and (b) share the stored embedding, so R-a never tests live encoding. `/retrieval` re-encodes
  every question. The only live tie is R-b, and R-b is defective (F1).
- **Stop rule.** It is adequate for "the harness reproduces the vendored algorithm". It is not adequate for "(b)
  matches the live lane". Record the effective inputs (collection list, generation, condition, limits, embedding
  digest) and compare ordered point ids and candidate keys. Label the result "same code, same inputs, sibling
  process".

**Q3. Is E-a a correct single fused entry point?** Yes: `/retrieval` (query pool) is the interactive fused path for
these fork-profile datasets.
- Its differences from the eval job go beyond M0 §4. M0 names `retrieval_by_children`, the symbol legs and top_k.
  The job also differs in:
  - the probe's question expansion with symbols, which changes the text **and** the vision encoding
    (`canonical_probe.py:177-186`);
  - the page_size-derived text window (70 against 80) and the knn depth (10 against 1024);
  - the pool (probe against query).
- `retrieval_by_children` is **inert on today's data**. Both the text collection and the vision collections have
  0 points with a non-empty `mom_id` on all three datasets (read-only counts). Positive control: the same text count
  with the `kb_id` clause alone gives Psychology 16,119, TCM 387,035 and music 3,352.
- `source_branch`, `positions` and `page_num` are kept, as far as these reads show. Go's result-frame decode between
  the worker and `render` was not read for a key allowlist; the M1 preflight `/retrieval` call settles it.
  - `render` renames only the 7 `APIKeys` (`route.go:383-391`, `948-967`).
  - The worker pops only `vector` (`canonical_query.py:714-715`).
  - The fused chunk is `dict(candidate["ranked_chunk"])` (`search.py:2984`).
  - Vision hydration sets `source_branch`, `positions` (from `position_int`) and `page_num` (`search.py:1164-1170`,
    `1176-1195`). Vision payloads carry `position_int` (sampled on all three collections).
  - A substituted parent would lose `source_branch` and `page_num` (`search.py:3249-3265`). That cannot happen today
    (0 `mom_id`).

**Q4. What did M0 miss?**
- The Go gateway between the worker and Qdrant: the admitted collection set, and the shape refusals. A refusal
  raises `GatewayRefused` (a `BaseException`) and is not swallowed.
- The frame-bound sources of `parser_config` and `vision_generation`.
- The RRF merge of one `candidate_key` across lanes (`search.py:1429-1442`), and the fact that a hydrated vision
  chunk's id is its source text chunk id, not the vision point id (`search.py:1161-1170`). R-b's matching depends on
  both.
- The `mom_id` census that makes `retrieval_by_children` inert.
- The query pool's config (`service_conf.go-lab.yaml.tmpl:110-117`). §4 covers only the probe pool.
- A live observation point M0's option list missed. The gateway counts admitted shapes per delegation (for
  example `vision_query_<shape>`, `vision_exists`), and the chat answer turn logs that ledger. `/retrieval` does not.
  A stub-chat turn over a dataset would show that the live vision lane issued its queries. Whether the shape
  names would also show a sparse query is SUSPECTED and unread.

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| F1 | design Controls R-b | **high** (VERIFIED) | (1) The relative-order clause can reject a correct answer. A `vision` chunk that also has a `page_sparse` hit under the same `candidate_key` sums both RRF terms, and a `vision+text` chunk adds a text term. With weights 0.25/0.10/0.65 and k 60: vision rank 2 plus text rank 1 scores 0.01458, against 0.01066 for vision rank 1 alone. A sparse rank-1 term (0.00164) is also larger than the gap between vision ranks 1 and 2 (0.00017). (2) With zero vision-sourced chunks, R-b passes vacuously. (3) "Appear in (b)'s list" has no matching key, and a hydrated chunk's `id` is the source text chunk id. | `design.md:123-126`; `search.py:1429-1444`, `488-492`, `1161-1170`, `2652-2684` | design text only: drop the order clause; match by (doc_id, page) or the vision payload's `source_chunk_ids`; treat zero attributable vision chunks as inconclusive, not as a pass; restrict to labels `vision` and `vision+text`, and say which |
| F2 | design Controls R-a | **high** (VERIFIED) | "The double replaces only the encoder" is false. The sibling also replaces the Qdrant path (direct, not the gateway), the generation lookup (frame adapter against MySQL or its own source), the bound kb rows and the sparse model. A shared stored embedding means R-a never tests live encoding. Taken with F1, nothing in the design ties (b) to the live lane. | `design.md:110-122`; `canonical_query.py:531-559`, `614-624`, `653-668`; `canonical_index.py:610-624`; `gateway.go:144-206`, `269-276` | design text: list every substitution; record and compare the effective inputs (collections, generation, condition, limits, embedding digest) and ordered ids and keys; label the claim "fixed-input, same code, sibling process"; state that live-lane equivalence rests on the corrected R-b only |
| F3 | M0 §2 / design preflight `page_sparse` | medium (VERIFIED) | "Loads or is recorded off" gives a false negative. A sparse hit merged with a vision hit is labelled `vision` or `vision+text` (`page_sparse` appears only on keys without a vision hit: sparse-only, or text plus sparse), and a sparse-only hit can miss the 20-chunk page. A missing label therefore does not mean the lane was off. With sparse configured, a load or encode failure raises and is not silently off. | `m0_enum.md` §2 last bullet; `design.md:95-97`, `168`; `search.py:554-557`, `716-735`, `2663-2666` | design and M0: positive evidence or "unknown"; keep a retrieval failure distinct from "off" |
| F4 | design Controls R-a (sibling) | low (VERIFIED, latent) | With a real sparse model, the sibling's sparse-only search calls `_ensure_sparse_schema`, which writes when `sparse` is missing. The gateway would refuse that write; a direct sibling would not. All three collections have `sparse` today. | `qdrant_conn.py:887-896`, `1745-1748`; qdrant-go schema read | design: R-a passes `sparse_model=None` (the vision list does not depend on it) |
| F5 | M0 X3 / design Runner bullet | low (VERIFIED) | "The job's text dense lane fetches 10 candidates" is wrong: 70 for the job and 1024 for E-a. The eval job is dropped, so no number depends on it. | `m0_enum.md` X3; `design.md:48-52`; `search.py:2742-2769`; `qdrant_conn.py:1701` | M0 and design text: state the request value, the window and the backend limit separately |
| F6 | M0 §1 condition | low (VERIFIED) | "One dict for the prefetch and the final stage": the filter is serialized on the prefetch only. This is equivalent for (b), but the harness's single-stage (a) and (c) must carry it on the main query. | `m0_enum.md` §1; `qdrant_conn.py:791-822` | M0 text and harness |
| F7 | M0 §4 / design E-a | low (VERIFIED) | The `retrieval_by_children` difference is stated as active. It is inert today (0 `mom_id`). The design should say so and re-count it in preflight, as it does for relations. | qdrant-go counts (text and vision, all 3 datasets, 0) | design preflight list |
| F8 | M0 X1 | low (VERIFIED) | The causal account omits the stronger barrier: the worker's stderr is `/dev/null` (`dup2`). The conclusion is unchanged. | `canonical_query.py:847-855`; `canonical_probe.py:249-258` | M0 text |

Codex-only claims that were checked and not raised as findings:
- **Encoder usage accounting.** `LLMBundle` also needs `model_config["id"]` to write usage (`llm_service.py:265`), and
  the canonical vision config has no id. This is accurate, but the design's "call the model object" choice is still
  right outside a bound worker, so it is not a defect.

## Verdict

Codex: **REVISE**, because of F1 and F2.

The reviewer agent: **ACCEPT WITH FIXES**.
- X1-X3 stand, and E-a is the right entry point.
- F1-F4 are bounded edits to the design text, scoped above. They need no new enumeration and no third review
  round.
- F1 and F2 must be folded before M1 code. A run under the current R-b would stop on correct answers, and R-a as
  worded overstates live equivalence.

## Remaining risk (round 2 of 2)

- **Regression (introduced by r2):**
  - R-b's relative-order gate (F1).
  - R-a's "only the encoder" wording and the missing effective-input record (F2).
  - The `page_sparse` off-by-absence rule (F3).
  - All three are design-text fixes.
- **Pre-existing:**
  - Live-lane equivalence of (b) is not observable on `/retrieval`. The worker's logs are sunk by design, and the
    route does not log the gateway's admitted-shape ledger (only chat answer turns do). Any claim therefore rests on
    the fixed-input R-a plus the corrected R-b membership check.
  - Live encoding equals the harness's encoding only by construction: same model object, same endpoint. No
    worker-side digest exists.
  - The page identity is asymmetric for vision regions that span pages: (b) scores by `page_num_int` and fused
    chunks by `positions`, and a sampled region spans 388-389. This is from r1 F8, accepted, and only noted here.
- **Not verified in this review:** no live `/retrieval` call was issued, the SPLADE load in the query worker is
  still UNVERIFIED, and the SQL census was not re-run.
