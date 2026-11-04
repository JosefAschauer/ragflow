# P3 A2 stub: results (2026-11-04)

Runbook `../p3_a2_stub.md`, script `p3_a2_stub.sh` (reviewed by codex gpt-6.1-sol, 9 findings fixed before the run).
Lab binary `e5b865d8…` (main `44fd65cf2` deploy), input `stux_p138-161.pdf` (sha256 `f69176c8…`). No paid call: the VLM
was the chat stub; embeddings used the lab's jina runtime.

## Outcome: passed (second attempt)

| Phase | Result (`evidence/try2/`) |
|---|---|
| setup | throwaway in Joe's tenant; stored config Docling, chunk 0, no child delimiter, enrichment on with VLM `2c389cc2…`, no LLM stage |
| run0 (cap 0) | parse 3.5 min; row `-1`, `lane: capped (calls 0, reused 0, errors 0, candidates 3, cap 0)`; not stamped; 0 decisions; 34 group points (= A1); 0 stub requests |
| raise | backup equal to live; one line `enrichment_vlm_call_cap: 3`; ingestor recreated; cap 3 live |
| run1 | the sweep re-queued the **same** row within 30 s; done in ~60 s: progress 1, stamp `7.vlm1.f316c2c5b6` = `expected_version`; message "132 chunks, 37 groups (3 VLM-formed), 37 ordinary GROUP points"; stub 3 requests, 3 adjudication hits, 0 misses; 3 decisions stored; 37 group points |
| revert | no stub run active; config restored (cap absent, `chat_model: stub`); ingestor recreated |
| cleanup | delete code 0; 0 points, 0 task rows, 0 decisions, 0 inventory; token deleted; 0 enrichment rows in the lab |

N = 3 here, so the A3 estimate for this excerpt is 3 calls. All 3 candidates had crops (hits = N).

## First attempt (`evidence/try1/`): harness defect, not a lane defect

run1 ended `lane: error (calls 1, reused 0, errors 1, candidates 3, cap 3)`: the stub answered the first
adjudication request with HTTP 500 as a `batch` miss (3 identical requests = the SDK's retries). The lane behaved
correctly (one real call, error, stop, no stamp). Reverted and cleaned up per the stop rules.

**Cause:** the chat-stub container (started 2026-10-07) ran a stale `chat_stub.py`. Its source is a single-file bind
mount; git replaced the file (new inode) and the container kept the old one (md5 `d745e81b…`, no adjudication code;
repo `efe8aeae…`). The adjudication rule (`c080459e5`, 2026-11-01) had never been live, and the old stub ignored the
begin request's `adjudications` field. Ruled out first by reproduction in the lab ingestor: the fork's request built
through `OpenAI_APICV`/`Base._form_history` parses as `kind: adjudication` with the current stub code.

**Fix:** stub recreated (`docker compose -f docker/compose.chat-stub.yml up -d --force-recreate chat-stub`, config
hash unchanged); the script now checks the stub's file against the repo (`stub_current`) in setup and raise.
Two script defects found on the way and fixed: the unstamped value is `''`, not NULL; `diff` under `pipefail`.

## Open
- The same inode trap applies to every single-file bind mount in the lab (`service_conf` in the app containers, the
  stub): a container that outlives a checkout of its file runs the old content. The app containers are recreated
  at every deploy; the stub was not.
- Operator decision (unchanged): remove `vlm_dry_run` from the contract or give it a trigger.
