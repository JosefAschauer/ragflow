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

## Gate D5 live checks (rebuilt server, same lab)

- **Startup sweep:** a run that FAILED before the budget fix had left 3 ledger rows. Right after the
  restart, the sweep purged them.
- **Cancel mid-run:** the 30-page PDF was uploaded, parsed, then stopped through the API once the
  first range had progressed.
  - The task ended STOPPED, with document progress -1 and counts 0/0.
  - Three ledger rows and one inventoried object remained.
  - Within about 15 s the sweep removed them all: ledger and inventory 0, and 0 Qdrant points for
    the document.
- **Delete:** a COMPLETED document was deleted through the API.
  - Its 3 points, 3 ledger rows, 3 inventory rows, the 3 inventoried chunk images in MinIO and the
    document row were all removed.
  - The knowledge-base counters (3 documents, 3 chunks, 303 tokens) equal the sums over its
    remaining documents.

## Gate D5 after the review fixes (rebuilt server, same lab)

The D5 diff review (`review_gate_d5_diff.md`, gpt-6.1-sol, verdict DO NOT SHIP, 10 findings) was
fixed as recorded in L24. The checks were rerun on a server rebuilt from the fixed tree.

- **Delete during a run:** the 30-page PDF was uploaded and parsed. Once the first range had
  progressed, it was deleted through the API.
  - Refused: the purge could not take the run lease. The API log reads "is being parsed; stop the
    run first: fork profile: lease held elsewhere".
  - Upstream's batch delete answers success with `{"deleted": 0}` for a refused document. The
    driver checked the HTTP status at first and wrongly reported the delete as accepted; it now
    reads `deleted`.
- **Stop, then delete:** after the stop, the delete succeeded as soon as the run released its lease.
  Nothing remained: 0 Qdrant points, 0 ledger, 0 inventory, no document or ingestion-task row.
- **Cancel mid-run:** the task ended STOPPED with counts 0/0. The sweep purged it within 40 s:
  0 points, 0 ledger, 0 inventory.
- **Counters and objects:** the knowledge-base counters (documents, 3 chunks, 303 tokens) equal the
  sums over the documents after each step. MinIO holds the remaining source PDFs plus exactly the 3
  inventoried images.

## Gate D5 after the follow-up review (`review_gate_d5_fixes.md`)

The follow-up review (gpt-6.1-sol) verified prior findings 1, 3, 4, 6 and 8 as fixed. It found
N1–N7: purges that ran after objects, task rows or configuration had already changed; per-document
loops that could stop halfway; and the lease released before the row deletion. All of them are
fixed through `forkrun.Guard` (L24), which takes every affected document's lease or none, before
the caller changes anything, and is held until the rows are gone. The L24 wording is corrected.
On a rebuilt server:
- A delete during a run was refused (`deleted: 0`). After the stop it was refused once more while
  the run settled (96 s), then deleted (102 s). Nothing remained: points, ledger, inventory and
  document row were all 0.
- A cancelled run ended STOPPED and the sweep purged it: 0 points, 0 ledger, 0 inventory.
- The knowledge-base counters (4 documents, 3 chunks, 303 tokens) equal the sums over the documents.
  MinIO holds 4 source PDFs plus the 3 inventoried images.

## Gate D5 after the guard review (`review_gate_d5_guard.md`)

The third review (verdict SHIP WITH FIXES) left G1–G6:
- G2: file and folder delete now take the guard before any source object goes; G4: delete-only
  ingestion clears first; G5: the refusal message is neutral. All fixed.
- G1, G3 and G6 are recorded in L24.
- This last fix round was not re-reviewed (session gate: no fourth round on one issue). Its delta
  is in scope for the next gate's review.

On a rebuilt server, a delete during a run was refused, then deleted 92 s after the stop:
0 points, 0 ledger, 0 inventory, no document row. Counters 3/3/303 equal the sums over the
documents; MinIO holds 3 source PDFs plus 3 inventoried images.
