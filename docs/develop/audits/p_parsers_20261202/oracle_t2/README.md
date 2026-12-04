# P-PARSERS T2 oracle (U8, design section 10): the chat extras in parse mode against the fork (2026-12-04)

Deployed state: main `93a836bac` (binary `2da35f01aa34ffd2`, merge `ae6482b4a`) in api, ingestor and admin; sidecar
live-mounted from the main checkout, unchanged during the window. The ingestor's `fork_sidecar.chat_model` is `stub`
(read inside the running container). No paid model call: every chat request went to the lab chat stub
(`chat-stub:18090`), which answered from a script. Production was not touched.

## Verdict

| Case | Shape | Lab parse | Stub, lab / oracle | Compare (oracle vs lab) | Verdict |
|---|---|---|---|---|---|
| O1 | `auto_keywords` 3, `auto_questions` 2, no document `llm_id` | COMPLETED, 14 chunks | 28/28 hits each, multiset `65d0bb89…` both | 14/14 points, 0 payload mismatches, 42/42 vectors, 15/15 objects, collections ok | EQUAL |
| O2 | as O1, document `llm_id` `t2-chat2@chat-o@OpenRouter` (second chat model, same provider and instance) | COMPLETED, 14 | 28/28, `7c3cee0a…` both (the bodies name `t2-chat2`) | 14/14, 0, 42/42, 15/15, ok | EQUAL |
| O3 | as O1 plus `enable_metadata`, a metadata list (scalar, list and enum key), `built_in_metadata` `update_time` + `file_name` | COMPLETED, 14 | 42/42, `532fe07f…` both | text points 14/14, 0, 42/42, 15/15, ok. Doc-meta point: equal except the order of `tags` inside range A | EQUAL except a list order the fork itself does not reproduce (control below; RC-410) |
| O4 | as O1, page 5's keyword reply fails (http500) | COMPLETED, 14, 240 s | 33 (27 × 200, 6 × 500) both, `2031e828…` both | 14/14, 0, 42/42, 15/15; page 5 has no `important_kwd` on both sides. `collections` reports the lab's tenant-wide `ragflow_doc_meta_<tenant>` (created by O3 in the same tenant, 0 points of this document) as only on the lab side | EQUAL (the collection is a shared-tenant artifact, not a difference of this run) |
| O4b | as O3 with an open schema (JSON schema object), page 5's metadata reply fails | COMPLETED, 14, 230 s | 47 (41 × 200, 6 × 500) both, `c13eb7b0…` both | text points 14/14, 0, 42/42, 15/15, ok. Doc-meta point: same keys, same `tags` set, same scalars; `tags` order differs (RC-410) | EQUAL except the RC-410 order |

**Mechanical exits (design 10.6 fails U8 on a non-zero compare).** The three rc=1 compares above were re-run on the
saved exports with one named exclusion each, all rc=0 (`runs/<case>/compare_narrow.json`):
- O4 with `--ignore-collections ragflow_doc_meta_<tenant>`. F-O3a forbids that flag only for a metadata case; O4 has
  no metadata, and the collection holds 0 points of the O4 document on either side.
- O3 and O4b with `meta_fields.tags` added to `--ignore-payload`, the order checked apart as `update_time`'s format
  is. On every side of o3, o3s and o4b, the sorted `tags` equal the fork's and range B's `tag-p13`, `tag-p14` come
  last. The lab's own order also differs between o3, o3s and o4b.

F-FIX (`harness/oracle_fitness.py fix`) passed on every fork export and every lab export (with `--self-check` against
the fork's); F-O3a passed on both sides of O3 and O4b; `update_time` was `YYYY-MM-DD HH:MM:SS` on every side.
`--ignore-payload`: `create_time`, `create_timestamp_flt` (wall clock), plus `meta_fields.update_time` for O3 and O4b
(wall clock; its format checked apart).

### O3's list order: a fork-vs-fork control

The doc-meta `tags` list keeps first-seen order, and the order of the chunks that feeds it is the completion order of
concurrent uploads (`rag/svr/task_executor.py:2038`, register RC-410). A second fork oracle on identical O3 inputs
(`runs/o3r/`, same seed, same stub digest) stored a third order. All three records (`runs/o3r/doc_meta_records.json`)
start with `tag-p1`, `tag-shared`, hold range A's tags as the same set and end with range B's `tag-p13`, `tag-p14`;
the scalars are equal (`region-p14`, `kind` `beta`: the later range wins on both sides). Design 10.4's "list order
included" assumed an order the fork does not have.

### O4b against design 10.4

The design expected the doc-meta point to hold the provider's error body under the key `error`. Neither side stores
it: the fork's schema enforcement refuses the `**ERROR**` answer (`metadata: schema refused 1 value(s) …
['<unreadable model answer>']`, oracle log), so page 5 contributes nothing (`tag-p5` absent on both sides). The lab
follows the fork. The expectation described upstream behaviour, not the fork's.

## Bite checks (design 10.5)

Each bite: a lab run with a changed script, compared against an oracle run on the same ids with the original script.

| Check | Compare | Result |
|---|---|---|
| O1, keyword replies of pages 2 and 3 swapped (`o1k`) | `important_kwd` / `important_tks` differ on exactly those 2 chunks (2 vectors) | bites |
| O1, question replies of pages 2 and 3 swapped (`o1q`) | `question_kwd` / `question_tks` differ on those 2 chunks, 6 vectors differ | bites |
| O3, scalar `region` swapped between page 12 (range A) and page 14 (range B) (`o3s`) | stored record `region-p12` (lab) vs `region-p14` (oracle) | bites |
| O4, page 6's keyword reply failed instead of page 5's (`o4d`) | `important_kwd` missing on p5 (oracle) and on p6 (lab) | bites |
| O4b substitute: page 6's metadata reply failed on the lab side instead of page 5's (`o4bd`; tenant set up again for it) | doc-meta `tags` set differs: `tag-p6` only in the oracle, `tag-p5` only in the lab | bites |
| O2, the lab's verdict returns the tenant's id | not run: needs a code edit of the deployed binary. What the digest covers instead: O1 and O2 differ only in the document `llm_id`; their digests differ (`65d0bb89…` vs `7c3cee0a…`), and the stub bodies name `t2-chat` in all 28 requests of O1 and `t2-chat2` in all 28 of O2 on both sides | not run |
| O4b as designed, `**ERROR**` answers dropped in the lab's extras adapter | not run: needs an edit of the live-mounted sidecar, and moot (the fork already refuses the answer); replaced by `o4bd` | not run |

## Inputs

- `make_t2_pdf.py` (long form, design 10.3's primary input; probe 5 in `../T2_PINS.md`, U8): 14 pages, one
  unpunctuated block per page with one marker; two windows (0, 12] and (12, 14]; `chunk_token_num` 32, delimiter
  `"\n"`.
- Lab side: the throwaway user `t1-oracle@lab.invalid` (tenant `108f079994f84930bcc669dcbeb3fd7d`, T1's), set up again
  through the Go API (`t2_lab.py bootstrap`): HuggingFace `jina-runtime` (local Jina, real encodes) and OpenRouter
  `chat-o` with chat models `t2-chat` and `t2-chat2`, `base_url` the stub's URL, no key. Tenant default `llm_id`
  `t2-chat@chat-o@OpenRouter` with `tenant_llm_id` its row, no image default (SQL on the owner's `user_tenant` row).
  One fork-profile dataset per run; the case's parser config merged into `fork_dataset_profile.parser_config` before
  the upload, and the document's `fork_document_config` checked to hold it.
- Oracle side: `harness/oracle.sh` (main checkout) with seeds from the lab rows (`scripts/mkoracle_t2.py`: blocks by
  model name, `chat` = `t2-chat`, `chat2` = `t2-chat2` for O2, the two ranges); stub specs from `cases.py`.
- Lab export: `harness/lab_export.py` with the lab MinIO credential files mounted read-only (root with only
  `DAC_READ_SEARCH`), so objects are compared too (T1 could not read them).
- Per run under `runs/<case>/`: `compare.json`, both stub summaries, `seed.json`, `case.json`, the lab parse line.

Commands (scripts in `scripts/`; paths of this session's scratchpad in `env.sh`):

```
t2lab.sh bootstrap                               # models through the Go API (user exists since T1)
labcase.sh <label> <case json>                   # preflight, dataset, config, upload, parse under a stub run
oraclecase.sh <label> <case json>                # seed, oracle.sh, full lab export, F-FIX, F-O3a, compare
t2lab.sh delete-datasets; t2lab.sh teardown      # cleanup
```

Preflight before every lab parse and oracle run: 0 `ingestion_task` RUNNING; open `task` rows only the 31 idle
`artifact_enrichment` and 3 `visual_graph_due` markers.

## Cleanup (verified)

- 13 throwaway datasets deleted through the API (12 after the runs, `o4bd` after its bite; a delete naming already
  deleted ids removes nothing, so the second call named only `o4bd`); tenant `knowledgebase`, `document` and `tenant_model_provider`
  rows: 0; lab Qdrant `ragflow_<tenant>` and `ragflow_doc_meta_<tenant>`: 0 points each (read inside the lab
  network); open `task` rows back to 31 + 3.
- Model instances and providers dropped through the API; tenant defaults back to `''` / NULL.
- **Left:** the user `t1-oracle@lab.invalid` and its tenant (no datasets, models or defaults): deleting it needs the
  admin login, which this session does not hold.
