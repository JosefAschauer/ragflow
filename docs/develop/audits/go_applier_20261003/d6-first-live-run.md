# First live fork-profile run through the real Go server (2026-10-05)

Lab app (`docker/compose.go-app.yml`): the API, ingestor and admin containers on the internal lab
networks only. The sidecar runs as a child process of the ingestor.

The run, entered through the real API (`d6_lab.py`):
1. Bootstrap: user, HuggingFace provider instance `jina-runtime` (base URL = the egress
   forwarder), and a dataset. The fork profile was written in the dataset's create transaction.
2. Upload of `thirty-pages.pdf`, then parse. NATS delivered the task to the ingestor, and the
   upstream task lifecycle ran.
3. The selector ran the fork path:
   - plan mode split the PDF into `[0,12] [12,24] [24,30]`;
   - each range went through canonical mode (Go stored the objects), then index mode through the
     loopback gateway.

Result:
- The ingestion task is `COMPLETED`.
- The document has `progress` 1, `chunk_num` 3 and `token_num` 303.
- The three ledger rows have progress 1 and one chunk id each.
- Qdrant `ragflow_<tenant>` holds 3 points:
  - pages 1-12, 13-24 and 25-30 in `page_num_int`;
  - `dense` 2048 (jina-embeddings-v4) and `text_lexical` sparse vectors (17-23 terms); the model
    sparse vector is empty, as on the fork's live path;
  - `available_int` 1.
- MinIO `ragflow-go/<kb>/` holds each chunk's image under its chunk id, matching `img_id`.

Failures before this run, each root-caused and fixed:
- **Run 1: invalid trusted configuration.** The runner set `AllowedBuckets` together with
  `FreshDocument`. The fix removes that field, and the unit fake now runs the real
  `ValidateRequest`.
- **Runs 2 and 3: the processor was killed.** The sidecar's CPU budget of 150 s had been sized for
  a 3-page fixture, and multithreaded DeepDOC exceeded it on 12 pages. `oom_kill` stayed 0. The fix
  uses the fork's own bounds: canonical 80 min (`build_chunks`), index 3 h (task), CPU never
  tighter than the wall clock on every core. Process errors now carry the sidecar's boundary code,
  and only that.

## Run after the final-review fixes

The document status is now read live by the gateway (`/document/status`) when the fork's insert
asks. On the rebuilt server the same PDF was ingested again:
- the run was COMPLETED in 290 s, with 3 chunks and 303 tokens;
- progress was reported per range step (…0.83, 1);
- the lab script exited 0 on DONE.
