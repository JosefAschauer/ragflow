# P-XLANG deploy (U1, U1b, U2) with RC-157, 2026-12-01

The lab only. This deploy covers U1, U1b and U2. U3 (egress for x.ai, HF and DashScope) is not part of it; it is still
open and waits on operator Q1 (`../ENUMERATION.md`).

## Source

- Merge `4646465c4` of `lab/p-xlang`, which holds three commits:
  - `d7a8af0ad`: U1, cross_languages served on fork chats;
  - `284d8826f`: U1b, https admitted for the vision model type;
  - `a58b2f9e9`: U2, RC-139.
- Sol diff review r1: APPROVE, with no findings.
- The binary also carries RC-157 (merge `e1d5b22ad`), which was merged but not yet deployed.
- Register lab lines: `baa82d39e`, plus this commit.

## Build

- Offline `bash build.sh --go` in `ragflow-go-lab-builder:local`, from the main checkout mounted read-only. Output:
  `build-u2adm/bin-xlang`.
- `ragflow_server` sha256 is `23c090b5a76aec207f9db6b2196dec729c265f5a4c1fa81b10f10837e16fce98`. The previous binary was
  `27e0bc2b`.
- Linker: Ubuntu LLD 20.1.8.
- `--api`, `--admin` and `--ingestor --help` each exit 1 with usage, which is the intended help exit.

## Swap (23:36:41Z)

- Preflight, run both before the merge and before the swap:
  - 0 active `ingestion_task` rows;
  - the only `task` rows with progress below 1 are 3 `visual_graph_due` rows, which are idle purge markers.
- Steps:
  1. Stopped api, ingestor and admin.
  2. Backed up the old binary to `ragflow-go-lab/backups/ragflow_server.pre-xlang-20261201T233641Z`.
  3. Copied the new binary to `.new` and moved it over the old one with `mv -f`.
  4. Recreated api, ingestor and admin with `--force-recreate`.
- Checks after the swap:
  - all three containers report sha256 `23c090b5…`, with RestartCount 0;
  - inside all three containers, the md5 of `/sidecar/canonical_answer.py` (`e963b2cc`), `manifest.json` (`86e91f45`)
    and the vendored `dialog_service.py` (`35fcd16f`) equals the repo's.

## Checks

| check | result |
|---|---|
| Retrieval smoke on Psychology, music and TCM (`smoke_retrieval.txt`) | 3/3 PASS, 30 chunks each |
| Log scan from 23:36Z, re-captured after the RC-157 probes (`logs_*.txt`), for `byte drift\|traceback\|panic\|stack overflow` and tab-separated `error`-level lines | 0 hits in api, ingestor and admin. The api log holds the `/changes` requests. The first capture used an error pattern that did not match this log format; the re-capture's pattern does. |
| P4 (`../e2e/run1`): stub translation `"<de>===<en>"`, stream and non-stream | PASS (a): exactly one translate request. PASS (b): the grounding request (#1) and the faithfulness request (#3) carry `"<de>\n<en>"`. PASS (c): the answer request (#2) carries the original question. Both requests return 200 with a served answer. |
| P5: stub translation `**ERROR**`, stream and non-stream | PASS: the turn is served (200). The grounding and faithfulness requests carry the original question, and no German text appears. |
| api `fork answer turn` log lines for the four turns | all `outcome: final`, `refusals: []` |
| RC-157 runtime path (`rc157_runtime_path.txt`) | `/folders` and `/workspaces/<own root>/changes` return 200 in 0.01 s, with 91 unique entries, equal to the tenant's 91 non-folder files; the root is not listed. Another tenant's root returns HTTP 200 with envelope `code: 404` ("Workspace not found"). |

The P4/P5 throwaway chat is `p-xlang-e2e-stub-throwaway`, and its id is in `../e2e/run1/chat_id`. It was copied from
the stub chat `966f337e` with `cross_languages ["German", "English"]` and keyword off. It is kept for re-runs.

Observation, not a defect: P5 makes two answer-shape classifier calls and P4 makes none. The classifier runs only when
`catalog_candidate` accepts the retrieved chunks (`dialog_service.py:1850`). The likely cause is that the translated
retrieval returns different chunks; the chunk sets were not compared.

## Pins re-run by the lead on the merged main checkout

- `go-lab-test.sh ./internal/forkanswer/ ./internal/service/ -run 'TestForkRefusals|TestLab'` (P1 to P3 cells):
  forkanswer and service ok.
- Host `python3 -B -m unittest test_canonical_answer.EndpointCheckTests test_vendor`: 64 tests OK, 1 skipped. This
  covers the U1b cell (P6) and the vendor generalisation.
- `forktest.sh` on the vendored `test_dialog_service_final_answer.py`: 98 collected, 98 passed. This covers the RC-139
  pin.
- The mutation results M1 to M4 are the implementer's and were not re-run by the lead.

## Not shown here

- P6, the https vision model's endpoint admission, cannot be shown in the lab, because the stub is http. The U1b
  sidecar unit cell covers it.
- The `:3423` delivery render is not exercised by the stub's grounding-failure path. The U2 unit pin covers it.
