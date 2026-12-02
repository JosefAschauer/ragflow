# P-PARSERS T1 oracle (U8, design section 10): lab figure description against the fork (2026-12-02)

Deployed state: main `505dceac3` (merge `28ea0b41b` of `c596fb10c`), binary `340d86369ac71faf…` in api, ingestor
and admin. The ingestor's `fork_sidecar.chat_model` is `stub`, read inside the running container. No paid model
call: every image request went to the lab chat stub (`chat-stub:18090`), which answered from a script. Production
was not touched.

## Verdict

| Case | Shape | Lab parse | Stub, lab / oracle | Compare (oracle vs lab) | Verdict |
|---|---|---|---|---|---|
| O1 (`o1e`) | OpenRouter row as chat and image default, resolved by id (`tenant_img2txt_id`), context 32 | COMPLETED, 3 chunks | 2/2 hits each, multiset `f16911b2f7a5…` both | 3/3 text points, 0 payload mismatches, 9/9 vectors exact, collections ok | EQUAL (objects not read) |
| O2 (`o2`) | OpenAI-API-Compatible row `t1-vlm2@vlm-o2@OpenAI-API-Compatible` as image default by composite name, no `tenant_img2txt_id`; chat default the OpenRouter row | COMPLETED, 3 chunks | 2/2 each, multiset `7156ab874213…` both | 3/3, 0, 9/9, ok | EQUAL (objects not read) |
| O3 (`o3`) | as O1, `image_context_size` 0, only a `default` reply | COMPLETED, 3 chunks | 2/2 each, multiset `3d05f21953b6…` both | 3/3, 0, 9/9, ok | EQUAL (objects not read) |
| O4 (`o4`, lab only) | as O1, stub rule `{"kind": "batch", "action": "http500"}` | FAILED after 70 s | 6 requests (2 figures x 3 SDK attempts), 500 each | task log: `Task failed: fork profile: range 0-2: Error code: 500 - {'error': {'message': 'chat stub: injected failure', 'type': 'stub'}}: canonical: canonical transport: processor failed: parser_failure` | PASS (no hang; fork's message beside the code) |

Bite checks (the lab run with a changed script, compared against an oracle on the same ids with the original
script):

| Check | Compare | Result |
|---|---|---|
| O1 swapped replies (`o1s`) | the 2 figure points differ (only_a 2, only_b 2), the text point equal | bites |
| O2 swapped replies (`o2s`) | the same | bites |
| O3 changed default reply (`o3s`) | the same | bites |
| O1 `runtime_model_name` dropped | not run: needs a code edit on the live-mounted sidecar | not run |
| O4 wrapper's `BaseException` branch removed | not run: needs a code edit on the live-mounted sidecar; the same mechanism is pinned by L2-hang/L4-hang (`T1_PINS.md`: killed at the 120 s bound without the branch) | not run |

Coverage the runs add to the pins: the figure path runs in the deployed lab end to end (Go resolves the default,
`ChatEndpoint` gives the stub endpoint, the parse child admits it, the fork's own CV class builds and calls it).
O1 builds `OpenRouterCV` (provider `OpenRouter`), O2 `OpenAI_APICV`; both match the fork's request bodies exactly
(equal request-hash multisets, which cover model name, prompt and image bytes).

## Not verified

- **Objects.** `lab_export.py` reads the lab MinIO with the lab's credential files. Reading them was refused in
  this session (permission classifier), so `lab_export_points.py` exported the lab's points and vectors only; every
  `compare.json` therefore shows the 4 oracle objects (3 crops and the source) as missing on the lab side. The crop
  keys are named by the equal `img_id` payloads, but their bytes are not compared.
- **D10's per-figure context keying.** Both figures of the fixture receive the same context (observation 1), so
  the replies cannot show a description on the wrong figure; the swapped-reply checks bite on content only.
- The two code-edit bite checks above.

## Inputs

- `t1-figures.pdf` (sha256 `0f6d883a…`): two letter pages, each a heading, a paragraph with a marker word
  (ALPHAMARK, BETAMARK), a raster bar chart, a caption and a filler paragraph; DejaVu fonts embedded. Generator
  `make_t1_figure_pdf.py` (run in the lab interpreter).
- Lab side: a throwaway user `t1-oracle@lab.invalid` (tenant `108f079994f84930bcc669dcbeb3fd7d`) created through
  the Go API (`t1_lab.py bootstrap`): HuggingFace `jina-runtime` (the lab's local Jina, real encodes), OpenRouter
  `vlm-o1` (model `t1-vlm`, chat + vision, row `73068b42…`) and OpenAI-API-Compatible `vlm-o2` (model `t1-vlm2`,
  vision, row `509dc542…`), both with `base_url` the stub's URL and no key. One fork-profile dataset per run
  (DeepDOC, vision off); `image_context_size` set on the dataset profile by SQL (32, or 0 for O3). Tenant defaults in
  the owner's `user_tenant` row, set by SQL per case.
- Oracle side: `harness/oracle.sh` (unchanged, main checkout), the vendored `TaskHandler` against throwaway stores.
  Seeds (`<case>/oracle/seed.json`) carry the lab's ids, run identity (ingestion task and pipeline log, so the
  task id equals the lab's ledger id), both parser configs read from the lab rows, and the tenant's default
  columns; `models.json` holds the lab's embedding rows and the image row as the existing `chat` block (no
  harness change). O2 departs from section 10: the oracle has no separate chat row (TOC is off, the chat row is
  never read); the image row differs from the chat row on the lab side only.
- Stub scripts: O1/O2 `{"mode": "script", "replies": [{"contains": "ALPHAMARK", "text": "DESC-ALPHA"},
  {"contains": "BETAMARK", "text": "DESC-BETA"}], "default": null}`; O3 `{"mode": "script", "replies": [],
  "default": "DESC-DEFAULT"}`; O4 the O1 script with the http500 rule. Every lab run was bracketed by its own stub
  run (`t1-<case>-lab`), ended in a trap; the oracle brackets its own (`t1-<case>-oracle`).
- Compare: `harness/oracle_compare.py --ignore-payload create_time,create_timestamp_flt`.

Commands (scripts in `scripts/`, paths of this session's scratchpad):

```
t1lab.sh bootstrap                                  # throwaway user, instances (Go API)
labcase.sh <case> <ctx> '<stub spec>'               # preflight (0 RUNNING ingestion tasks), dataset, upload, parse under a stub run
oraclecase.sh <case> <instance> '<stub spec>'       # seed from the lab rows, oracle.sh, points-only lab export, compare
t1lab.sh delete-datasets; t1lab.sh teardown         # cleanup (below)
```

Preflight before every lab parse and oracle run: 0 `ingestion_task` RUNNING; open `task` rows only the 31 idle
`artifact_enrichment` and the `visual_graph_due` markers (the ingestor log showed no enrichment activity).

## Observations

1. **Fork (both sides, not a mismatch): a page-2 figure gets a page-1 position and page-1 context.** On the first
   fixture's lab run (dataset `o1`, before the font change) the beta figure on page 2 stored `position_int`
   `[[1, 104, 523, 1769, 2004], [2, 73, 339, 458, 469]]`: page index 1 with page 2's cumulative y. The prompt of both
   figures then carried page 1's text (`fitness/o1-stub_transcript.jsonl`: both requests answered by the ALPHAMARK
   reply), and the beta chart's chunk received the alpha description. The final fixture shows the same on both
   sides: in `o1e/oracle/text_points.json` and `o1e/lab/text_points.json` the second figure has `position_int`
   `[[1, 104, 522, 1768, 2004], [2, 72, 379, 458, 469]]` and the alpha context; the payloads are equal. Production runs the same vendored code; candidate for the register (the lead
   decides).
2. **Fork (lab runs only): one page with two charts keeps only one figure.** On a letter page with both charts
   (`fitness/o1b`, `o1d`) DeepDOC's layout step returned only the second chart, with the first caption attached to
   it; on a tall page (`o1c`) both were detected but the prompts carried no context, all 6 requests missed the
   script and the parse failed as layer 2 in 70 s (a live layer-2 run without a hang). Not compared with the fork.
3. **Harness (mine, fixed): JSON configs read through `mysql` batch output.** The first oracle seeds escaped the
   delimiter `"\n"` into a backslash and an `n`; the oracle's text chunk then lost every `n`
   (`fitness/o1-escaped-delimiter-compare.json`). `oraclecase.sh` reads the configs with `--raw` and asserts the
   delimiter; every case above uses it.

## Cleanup (verified)

- The 11 throwaway datasets were deleted through the API (`success_count 11`); `knowledgebase` and `document` rows
  of the tenant: 0; lab Qdrant points of the tenant: 0; the two `visual_graph_due` markers they had added are gone
  (3 remain, as before the window).
- The three model instances and providers were dropped through the API; `tenant_model_provider`,
  `tenant_model_instance` and the three `tenant_model` rows of the tenant: 0.
- The tenant's default columns are back to their original values (`''` / NULL).
- No `ragflow-go-oracle` container or volume remains; all 11 lab stub runs and the oracle runs are ended.
- **Left:** the user `t1-oracle@lab.invalid` and its tenant `108f079994f84930bcc669dcbeb3fd7d` (no datasets, models
  or defaults), and its empty Qdrant collection `ragflow_108f079994f84930bcc669dcbeb3fd7d` (0 points). Deleting the
  user needs the admin API's login (a further credential, not read in this session). The MinIO objects of the
  deleted datasets were not checked (no credentials; the API's dataset delete owns their removal).
