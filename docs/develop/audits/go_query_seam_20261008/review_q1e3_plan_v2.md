# Review: Gate Q1-e3 plan v2 (`q1e3_plan_v2.md`), 2026-10-13

Scope: narrow re-review of `q1e3_plan_v2.md` (amending `q1e3_plan.md`) against the 17 findings of
`review_q1e3_plan.md`, at HEAD `8d5cdf1d3` (branch `spike/go-qdrant-rc1`). Read-only. No docker command, nothing
against the lab or production. Production facts in the plan (tenant_model/instance rows, dialog values) are taken as
given. Internal inconsistencies are flagged.

Reviewer: FALLBACK — in-model review; codex unusable on both accounts: default `ERROR: Selected model is at
capacity. Please try a different model.` (exit 1); work (`CODEX_HOME=~/.codex-work`) `Error: Your access token could
not be refreshed. Please log out and sign in again.` (exit 1). The tree was unchanged after both attempts.

Checked against:
- `internal/forkquery/route/{route.go,models.go,store.go}` and `internal/forkquery/gateway.go`;
- `internal/entity/tenant_model_instance.go`;
- `vision_sidecar/harness/{q1e_driver.py,q1e_common.py,q1e_lab_window.py,q1e_prod_ro.sh}`;
- the vendored fork: `api/apps/restful_apis/chunk_api.py`, `api/db/joint_services/tenant_model_service.py`,
  `api/db/services/llm_service.py`, `rag/nlp/search.py` and `rag/utils/qdrant_conn.py`;
- the q1e2a window evidence (`real_run_*/journal.json`).

Severity follows the prior review:
- blocker: the plan cannot run or cannot produce its report;
- major: the conclusion would be unsound, or the run fails predictably;
- minor: a gap in the plan text.

## Part 1: prior findings

| # | prior finding | status | reason |
|---|---|---|---|
| 1 | blocker: labelled stores / resumption | **partial** | Labels are adopted, but the read-side mapping is missing. The naming conflicts with the existing `prod-rerun` label convention, and blocks cannot span two windows. See new findings N3 and N4. |
| 2 | blocker: refusal row | **resolved** | The row is dropped with a reason. That is a sound call: every dialog sends the provider-instance ref, and production resolves it without the legacy path (verified below). Leftover literal: N10. |
| 3 | blocker: hard-coded deviation rows, F-Q-16 | **partial** | Evaluated rows are specified, but the F-Q-16 assertion as written cannot hold on exactly the cases it targets. P4 also breaks on rerank-on exercised cases. See N1 and N2. The prior request to record `visual_graph_enabled`/`visual_graph_neighbor_k` per dataset is not in step 0 (N7). |
| 4 | major: case generator | resolved | Per-case field table with source/override per field, and mutants. The field values are spread over blocker 2 and majors 5/10, but they are all stated. |
| 5 | major: `rerank_candidates_count`, three-dataset settings, production ref | resolved | Checked per variant below (N-check 4). The three-dataset settings are stated, and the production ref is now the dialog's own. The TCM dialog rationale is wrong (N8), but the outcome is unaffected. |
| 6 | major: universe exclusion | **partial** | The two-sided clause keeps gate (b) meaningful (N-check 5). But "`must_not` match-any over those ids" does not exclude the doc_id-less TCM text rows that motivated it, and where the clause goes in a nested body is unspecified (N5). |
| 7 | major: (b)/(c) coverage prediction | resolved | Step 0 item 3 plus predicted-vs-observed. Only the visual-graph knobs are missing (N7). |
| 8 | major: SPLADE self-comparison | resolved, with gaps | It now compares against production's own cache. The `rag/res` whole-tree hash will stop on files the lab copy does not carry, and library versions are not recorded (N9). |
| 9 | major: re-snapshot tool, manifest, proof collisions | **partial** | Manifest located by step 0 item 1, and labelled proof files. Not stated: the tool (`q1e_prod_ro.sh` for production, `lab_sql` for the lab), the comparison target (`manifest.snapshot_after`), and the dataset-level fields and active-task count from the prior fix. |
| 10 | major: three-dataset preconditions | resolved | Embedding agreement is a stated Fact. F-Q-4 is conditional on step 0 item 3. Item 3 should name `vision_retrieval_id`, sparse mode and sparse model, plus each vision model's `api_base` against the harness host allow-list (`q1e_prod_retrieval.py:73`). Minor. |
| 11 | major: time model | partial | Component-based estimate adopted. Step 0 item 7's "exact TCM stage-3 query through the P3 helper" cannot run as written before the window (N6). |
| 12 | major: pre-registered criteria | partial | Written before P1. They omit the rerank transcript and probe-determinism gates. Without the N2 rule, the criteria fail F-Q-16 rerank-on cases by design. |
| 13 | minor: probe picks | resolved | — |
| 14 | minor: evidence of record | partial | Stores are now the record, with a sha256 index. `compare.json` (derived, roughly 15-30 MB at 82 cases) is not a store, so "`{sha256, size, store path}`" has no store path for it. Commit it split per gate, or record its retained `.runtime` path. |
| 15 | minor: split-window aggregation | partial | Window evidence now goes under `q1e3/window/<run>/`. But aggregation is "across labels", and two windows mean two run ids (N4). "Unexercised in both runs" is not stated. |
| 16 | minor: question feasibility | partial | Counts, de-duplication and the fallback are in step 0 item 6. Not covered: the prior point that a `document_ids` page-1 case must still return at least 1 chunk at threshold 0.2 (`api_answer_check`, driver `:328-329`). |
| 17 | minor: gate (c) basis | resolved | Step 0 item 4. |

## Part 2: answers to the six checks

### Check 1: blocker 2's lab reranker row
1. **The lab resolves the ref to the planned row.** `route.go:525-534` calls `resolveModelConfig(kb.TenantID, rerank,
   ref)`, which tries the following in order:
   - `byID` (`models.go:193`): no tenant_model has the composite string as its id;
   - `legacyByID`: LookupError;
   - `providerInstance` (`models.go:294-375`): `splitModelName` gives (`jinaai/jina-reranker-m0`, `default`,
     `VLLM`). The provider is looked up by (tenant, `VLLM`), the instance by exact name `default`, and the model by
     (provider, instance, bit 16, `jinaai/jina-reranker-m0`).

   `buildConfig` (`models.go:149-190`) then takes the following:
   - `max_tokens` = 3096 (a truthy `extra.max_tokens`);
   - `runtime_model_name` from the model extra, else the instance extra, else the model name;
   - `api_base` from the instance `base_url`.

   So a row with provider `VLLM`, instance `default`, model `jinaai/jina-reranker-m0` (not today's `…___VLLM`,
   driver `:90`), type bit 16 and base `http://q1e-model:18102` is what the lab serves.
2. **`default` is not occupied today, but nothing guarantees it.** Both real windows journaled
   `"reused_provider": null` (`q1e2a/real_run_r20261012t121834/journal.json:32`, `…131053/journal.json:32`). The
   lab tenant therefore has no `VLLM` provider at all, and the window creates it. However:
   - `s_db_change` reuses an existing provider if one exists (`q1e_lab_window.py:696-716`);
   - `tenant_model_instance` has no unique index on (`provider_id`, `instance_name`): there is none in the entity
     tags (`internal/entity/tenant_model_instance.go:20-28`, plain AutoMigrate at `internal/dao/database.go:288`),
     and `internal/dao/migration.go` does not mention the table.

   A future VLLM provider with its own `default` instance would therefore get a second `default` row, and
   `GetByProviderIDAndInstanceName` (`store.go:206`) would pick one arbitrarily. See N11.
3. **Production accepts the same ref, against the dataset tenant, not the request user.** `chunk_api.py:540-542`
   resolves `resolve_model_config(kb.tenant_id, RERANK, req["rerank_id"])`, with `kb` = `kb_ids[0]`, the same as
   the lab. `get_model_config_from_provider_instance` (`tenant_model_service.py:525-606`) builds a config with no
   `"id"` key. `LLMBundle.__init__` → `LLM4Tenant.__init__` stores the config as given and injects no id
   (`tenant_llm_service.py:709-718`). So `LLMBundle`'s usage write is skipped on this path:
   - `llm_service.py:313` guards `if self.model_config.get("id")`;
   - so do `:229`, `:235`, `:332` and `:380`.

   Production writes no usage for these rerank-on cases. Q1-e2b's two hits at `:313` came from the `"98"` legacy
   ref. This answers step 0 item 8. The acceptance usage field and compare's literal row "usage writes (production
   would write …)" (driver `:2467-2469`) must expect 0.
4. **The M7 check can be re-targeted, but not as written** (N11):
   - `ROW98_SQL`, `prod_row98`, `fork_rerank_from_row98`, the `row98` state key, the "row 98 is the dataset
     tenant's rerank row" precondition (`q1e_lab_window.py:75-93`, `:179-186`, `:410`, `:578-612`) and
     `model_extra()` (`:578-580`, which copies `max_tokens`/`runtime_model_name` from row 98) all have to be
     replaced;
   - the production side must be computed the way the fork resolves the ref (provider by tenant+name, instance by
     name with the single-active fallback, model by type bit and name), and then shown to land on `2c38846c…` and
     `29103927…`. Reading those two ids from the dialog's `tenant_rerank_id` proves nothing about what the string
     resolves to.

### Check 2: is blocker 3's F-Q-16 assertion the right shape?
No (N1, N2). S25 neighbours are appended to the vision candidate list before fusion (`search.py:688-706`,
`return candidates + appended`). That has four consequences:
- **Displacement.** Each appended neighbour gets an RRF tail rank. It can outrank text-only candidates and push an
  in-subset id across the `begin:end` page cut (`search.py:2581-2582`).
- **Rerank.** With rerank on, neighbours are scored by the reranker and can land anywhere in the window. They also
  take places in the `RERANK_LIMIT` = `rerank_candidates_count` window (`search.py:2453-2454`).
- **Aggregates.** `gate_d` gates `total` and `doc_aggs` (driver `:2248-2259`). Both move by construction when a
  neighbour is in production's answer.
- **The page.** Condition 3 ("exactly those out-of-subset neighbours in addition") is wrong too. A recorded
  neighbour may never reach production's page:
  - it is skipped (`vision_context_only_b`, navigation, already `seen`: `search.py:692-702`);
  - or it is fused below the page.

So conditions 3 and 4 fail on exercised cases even when F-Q-16 is the only cause.

### Check 3: blocker 1's naming against `q1e_common`
- `<kind>.<run>.<label>` passes `STORE_ID` (`q1e_common.py:74-75`).
- Window tokens and late lists key on (gen, case) (`late_key`, `:125-128`), not on the store, so labels do not
  interact with them.
- A reused case id under a new label is admitted, because begin only refuses an existing write-store case file
  (`:183-185`).
- The gaps are elsewhere: N3 and N4.

### Check 4: major 5's rule against `route.go:469-485`
`rerank_candidates_count` is validated whenever it is sent, rerank or not (route `:469-485`, fork
`chunk_api.py:508-517`). Per variant, page × page_size against 64:

| variant | page × page_size | result |
|---|---|---|
| base page 1 (music, Psychology, TCM) | 8, 20, 50 | ok |
| TCM page_size 50, rerank on, page 1 | 50 | ok |
| TCM page_size 8 block | 8 | ok |
| highlight | ≤ 50 | ok |
| page 2, music | 16 | ok |
| page 2, Psychology | 40 | ok |
| page 2, TCM | 100 | needs 100 |
| three-dataset block (music's 8) | 8 | ok |
| `document_ids` | ≤ 50 | ok |

`max(64, page × page_size)` is therefore correct, and only TCM page 2 is overridden. One note for the report: the
fork also uses the value as the candidate window when rerank is off (`RERANK_LIMIT = max(page_size, rcc)`,
`search.py:2453-2454`). TCM page 2 therefore searches a 100-candidate window, not page 2 of the 64-window used on
page 1. Both sides do the same, so parity is unaffected. The override label should say so.

### Check 5: major 6 and gate (b)
P3 bodies are the lab's live `points/query` bodies from `L.<run>`, decomposed by `extract_stages` (driver
`:1497-1544`). The same bodies go to lab `qdrant-go` and to production through `ro`, both exact (`:1597-1625`).
Gate (b) is therefore "same body, same exact answer on both stores", a data-equivalence check. Adding an identical
clause on both sides is a stage transform like `exact=true`, and it keeps (b) meaningful over the manifest universe.
Production-only points are already accounted for as drift, under (a-P2) or R4. Two specification gaps remain: N5.

### Check 6: step 0 feasibility (read-only, named tools)
- Items 1, 2, 4 and 6 can be done read-only:
  - item 1: a host file read;
  - items 2 and 4: production Qdrant directly on `127.0.0.1:6333`, as `gate-c-vectors` does, and the lab through
    a helper in the api's network namespace on `qdrant-go:6333`;
  - item 6: the lab heading scroll.
- Item 3: SELECTs through `q1e_prod_ro.sh` (one SELECT, no `;`/`--`/`#`) and lab `lab_sql`. It is missing the
  visual-graph knobs (N7).
- Item 5 can be done (`docker exec ragflow_test sha256sum` under `timeout`), but its comparison is ill-defined (N9).
- Item 7's TCM timing does not work as written (N6).
- Item 8 is answered in check 1.3.

## Part 3: new findings

### N1. blocker: blocker 3, F-Q-16 conditions 3 and 4 cannot hold on exercised cases
- **Problem.** See check 2:
  - appended neighbours displace in-subset ids at the page cut;
  - they consume `RERANK_LIMIT` places and, with rerank on, are scored freely;
  - they change `total` and `doc_aggs`, which `gate_d` gates;
  - a recorded neighbour need not reach production's page at all.

  Every exercised TCM `document_ids` case would therefore end in "any other difference fails gate (d)", so the
  assertion converts the deviation into a failure.
- **Fix.** Compare on neutralised inputs instead of subtracting from the outputs:
  - **(i) A filtered replay store.** For each `document_ids` case, derive a store `LF` from `L`. Its S25 answers
    are filtered exactly as `serveNeighbours` filters them: keep `payload.doc_id` ∈ `document_ids`, and refuse a
    non-string `doc_id` (`gateway.go:355-371`). Every other entry is copied unchanged.
  - **(ii) Full gate on the filtered replay.** Run P4's production side against `LF`. That is what the lab worker
    actually received. Then gate (d) and `a_qdrant_p4` must pass in full, with no assertion and no subtraction.
  - **(iii) The deviation row.** It is `asserted_deviation` when:
    - (1) `L`'s raw S25 answer holds at least one out-of-subset `doc_id`;
    - (2) the lab response holds none;
    - (3) the production P2 response, the live run, holds at least one out-of-subset `doc_id`.

    It is `unexercised` when (1) is false, and `vacuous` when (1) holds but (3) does not (all recorded neighbours
    skipped or fused off the page).
  - **(iv) Mutants:**
    - an `LF` filter that drops an in-subset neighbour;
    - one that keeps an out-of-subset neighbour;
    - an `LF` that alters a non-S25 entry;
    - (3) satisfied by an in-subset id.

### N2. blocker: blocker 3, P4 on rerank-on exercised `document_ids` cases cannot complete, and (a-P2) fails by design
- **Problem.** P4 production replays `L`, which holds the unfiltered S25 answer, so production appends neighbours. Its
  rerank `/score` body then differs from the lab's recorded `M` entry. The host model server is in pure `replay`
  (`p4_modes`, driver `:1385-1392`), so it answers `Failure("unknown")`, HTTP 500 (`q1e_common.py:500-512`). The P4
  case records a failure, and the acceptance `all_pass` that the criteria require fails.

  In P2 (live), production's S25 answer is raw from production Qdrant and equals the lab's raw answer. So the
  post-S25 rerank body is not "downstream" of a differing answer, and the rerank transcript and (a) fail without
  an applicable rule. Blocker 3 covers only gate (d) and `a_qdrant_p4`.
- **Fix.**
  - N1's `LF` replay removes the P4 miss: production's rerank body then equals the lab's.
  - For P2 on exercised cases, classify the post-S25 rerank-transcript and body differences as F-Q-16 consequences,
    only when N1 (ii) passes and N1 (iii) is asserted.
  - Add both rules to `criteria.json` before P1.

### N3. major: blocker 1, the read side of labelled stores is not specified, and two label conventions would coexist
- **Problem.** Phases read stores produced by earlier phases:
  - P2 reads `M` (`p2_modes`, driver `:1365-1371`);
  - P3 reads `L` (`:1600`);
  - P4 reads `L`, `M` and the `P` startup fallback (`:1374-1392`);
  - compare and gate-c-vectors read all of them.

  "P1's label applies to L and M" and "`compare` reads each case from its own block's stores" assume one label per
  block for every kind. A retried P2 (new label) still has to read the original P1 label's `M`, so a single
  `(label, cases)` pair cannot address it.

  The window precondition also still checks the unlabelled `L.<run>`, `M.<run>`, `SMOKEL` and `SMOKEM`
  (`q1e_lab_window.py:613-615`).

  The committed `prod-rerun` names labelled stores `<kind><LABEL>.<run>`, with the label matching `^[A-Z][A-Z0-9]{0,7}$`
  (`:1365`, `:1387-1388`, `:1432`). The plan's `<kind>.<run>.<label>` is a second scheme, which AGENTS.md's one-path
  rule excludes.
- **Fix.**
  - Use one naming scheme. Either migrate `prod-rerun` to the new one, or adopt `<kind><LABEL>.<run>` everywhere.
  - Record a block index per case: for each store kind, the label it is read from (L/M from P1, P/R from P2, XL/XP,
    T4*, D). Every phase takes its read labels from that index.
  - Re-target the window's store-existence precondition.
  - Mutants: a phase reading the wrong kind's label; P2 retried under a new label reading the original M.

### N4. major: blocker 1 and majors 11/15, blocks are keyed by label only, so two windows cannot be aggregated
- **Problem.** Store names embed the run id, and a second window has a new run id. compare, acceptance and
  gate-c-vectors would take `(label, cases)` blocks under a single `--run` (driver `:2615-2632`, `:2821-2851`),
  so the split-window path of major 11 cannot be read.
- **Fix.**
  - Key blocks as `(run, label, cases)`.
  - Define the union rule: one authoritative block per case, a duplicate refused, and "unexercised" meaning
    unexercised in every run.
  - Give each run its own proof pair, as major 11 says.

### N5. major: major 6, the exclusion clause misses doc_id-less points and has no placement rule
- **Problem.**
  - A `must_not` `match.any` over out-of-manifest doc ids does not exclude points that have no `doc_id`. The
    condition is false on a missing field, so `must_not` lets them through. Those are exactly the 4 TCM text rows
    the plan cites (`q1e_plan.md:16`). "Record the ids" (step 0 item 2) does not say whether point ids or doc ids
    are meant.
  - Promoted nodes carry their own `filter`. In 3-stage bodies the filter sits only on the innermost global
    prefetch (`qdrant_conn.py:708-720`). The plan does not say which node gets the clause, or that it is appended
    to an existing `must_not` (the fork already sends navigation/group exclusions, `search.py:2476`) rather than
    replacing it.
- **Fix.**
  - Record point ids in step 0 item 2, and add `must_not: [{"has_id": [...]}]`. Alternatively, add a positive
    `must` `match.any` over the manifest doc ids plus a `must_not` `is_empty doc_id`.
  - Append the clause to every filter-bearing node of each stage body.
  - Mutants: a doc_id-less point not excluded; an existing `must_not` overwritten.

### N6. major: step 0 item 7, the pre-window TCM stage timing cannot run as written
- **Problem.** `send_stages_lab` posts to `http://q1e-lab-proxy:6333` (driver `:1569-1575`). That container exists
  only inside a window: the window preconditions require it to be absent (`q1e_lab_window.py:592-594`). `exact=true`
  is added by the proxy's R9 transform, not by the body. No TCM `L` body exists yet, since Q1-e2b ran Psychology
  only.
- **Fix.** Specify the measurement:
  - a helper in the api's network namespace against `qdrant-go:6333`, which the api's default networks reach
    (`q1e_lab_window.py:66`);
  - `params.exact=true` set in the body;
  - a body built from a recorded Psychology vision body, retargeted to TCM's collection and `kb_id`/`doc_id`
    filter. MaxSim cost depends on the candidate set, not the query content;
  - a timeout for it.

### N7. minor: step 0 item 3, visual-graph knobs missing
F-Q-16 and the gateway's S24/S25 admission both depend on `visual_graph_enabled` and `visual_graph_neighbor_k`
(`search.py:640-648`; `route.go:599-610` `visualGraph`). Without them, the TCM `document_ids` block can be
unexercised by configuration. Add both per dataset, on both sides, to item 3 and to the prediction table.

### N8. minor: blocker 2, wrong rationale for choosing TCM dialog `7e44…`
`/retrieval` resolves the reranker against `kb.tenant_id` (`chunk_api.py:541`, `route.go:530`), not the dialog
owner's tenant. The request carries only the `rerank_id` string, so `3f2b…`'s `tenant_rerank_id` (another tenant's
row) plays no part. Both dialogs produce the same resolution.

Choosing `7e44…` (page_size 50) over the first dialog by id (`3f2b…`, 8) is a free choice and is fine. Record it
as one, not as forced by tenancy.

### N9. minor: step 0 item 5, the comparison is ill-defined
- "sha256 of `rag/res` in production" hashes the whole tree. The lab copy (`.runtime/vision/rag-res`, mounted at
  driver `:1137`) is a reviewed subset, so "stop on any inequality" fires on files the token-sparse path never
  reads. Hash per file over the lab copy's file list, and require each to be present and equal in production.
- For SPLADE, hash the snapshot that `refs/main` resolves to in each cache, not every snapshot directory.
- Record `torch`, `transformers`, `sentence-transformers` and `tokenizers` versions on both sides, since equal files
  under different library versions can still encode differently. Recording is enough. They are not a stop.

### N10. minor: blocker 3, literal rows remain
- The plan replaces the refusal row with the literal "not exercised (no dialog uses one)", against its own "no
  literal outcome strings". Derive it from `cases.json`: no case carries a legacy ref.
- compare's other literal rows also need evaluating or re-targeting:
  - "usage writes", which must now expect 0 production writes (check 1.3);
  - "reranker needs_key", which refers to row 98 (driver `:2467-2476`).

### N11. major: blocker 2, the window code changes are not listed
- **Problem.** The plan names only the row values. The code paths that must change are:
  - `RERANK_INSTANCE`/`RERANK_MODEL`/`LAB_RERANK_REF`/`PROD_RERANK_REF` (driver `:89-92`, `:653`, `:727`);
  - `model_extra()`, which today copies row 98's `max_tokens` and `runtime_model_name` (`q1e_lab_window.py:578-580`);
  - `planned_rerank` and the row-98 precondition (`:574-612`);
  - the pre-P1 record (`:721-735`).

  If production's tenant_model or instance extra carries `runtime_model_name`, then:
  - the lab row must mirror it, or the rerank request body and its `M` key differ between sides;
  - P2's `record-on-miss` then forwards instead of replaying.

  The plan gives only `extra.max_tokens 3096`. It also adds no guard against an existing `default` VLLM instance
  (check 1.2).
- **Fix.**
  - Mirror production's model extra and instance extra keys that `buildConfig` reads (`max_tokens`,
    `runtime_model_name`, `profile`), with the instance `base_url` replaced.
  - Compute production's side by the fork's lookup path, and assert that it lands on `2c38846c…`/`29103927…`.
  - Re-target the `needs_key` ruling text.
  - Refuse to enter when the tenant's VLLM provider already has an instance named `default`.
  - Mutants: a mismatched `runtime_model_name`; a pre-existing `default` instance.

### N12. minor: internal inconsistency on the manifest count
Step 0 item 1 says "the 91 document ids per dataset". `q1e3_plan.md` (data gate 1) and the prior review say the
manifest holds 91 ids in total. Say which, since item 6's "at least 3 per dataset" and the universe counts depend
on it.

## Verified clean
- Case count after dropping the refusal row: 48 + 6 + 6 + 2 + 12 + 4 + 4 = 82.
- `rerank_candidates_count` rule: correct for every variant (check 4).
- The lab resolves `jinaai/jina-reranker-m0@default@VLLM` to the planned row (check 1.1). Production resolves the
  same string through the provider-instance path for `kb.tenant_id`, with no usage write (check 1.3).
- All three datasets sit under tenant `18ae692a…` (one tenant-wide text collection, driver `:83-87`), so one
  window row serves every block, including the three-dataset block (`kb_ids[0]`).
- Two-sided exclusion keeps gate (b) a data-equivalence check (check 5).
- The labelled store names are valid `STORE_ID`s and do not interact with window tokens or late keys (check 3).

## Tests touched
None. This is a plan review, with no code under review.

## Verdict
**REWORK**, scoped to the F-Q-16 section (N1/N2). Everything else is ACCEPT-WITH-FIXES.
- **N1/N2 (blockers).** Replace the F-Q-16 subtraction rule with the filtered-replay (`LF`) comparison, and add the
  P2 classification rule. As written, every exercised TCM `document_ids` case fails gate (d), and the rerank-on ones
  fail P4 acceptance through a replay miss, by construction. The fix is new driver mechanism: an `LF` store
  derivation, a P4 production read target and mutants. Re-review the rewritten section before coding.
- **N3/N4/N5/N6/N11 (majors).** Specify the per-kind read labels, one naming scheme and `(run, label)` blocks. Make
  the exclusion clause cover doc_id-less points and say where it goes. Make the pre-window timing runnable. List
  the window code changes, with the extra mirroring and the `default` guard.
- The minors (N7-N10, N12) and the partials in part 1 are plan-text fixes.
