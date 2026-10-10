# Gate V slice 1 — vision unit ids (progress log, 2026-10-07)

Files: `internal/ingestion/forkindex/visionunits.go`, `visionunits_test.go`,
`testdata/vision_unit_ids.json` (30 cases, 159 ids; structural pages filtered to the range, review fix 1), `gen_unit_ids.py` (this directory).

## Port
- `expectedVisionUnits(docID, fromPage, toPage, []visionChunk)`: page ids for pages fromPage+1..toPage,
  one region id per chunk (non-empty id), structural ids per (chunk, parsed block, distinct int page of a
  valid position). No `_is_visual_block`, crop or native-prose filtering (superset).
- `visionChunk.SourceBlocks` is the raw JSON text of the row's `source_blocks_json` value (JSON string
  holding JSON text, JSON array, or other). The canonical chunk type in `Attempt.Chunks` currently has no
  such field; the caller must pass the raw value text.
- A small `json.loads` port (NaN/Infinity, ordered dict with last-duplicate-wins, lone surrogate escapes
  kept as their 3-byte surrogatepass form inside Go strings, pair combining only for adjacent escapes,
  4300-digit int limit) plus `str()`/`repr()`/`int()` ports. xxh64 = `github.com/cespare/xxhash/v2`
  (already in go.mod); uuid5 = `github.com/google/uuid`.

## Generator
`gen_unit_ids.py` extracts `_parse_chunk_source_blocks` from the vendored `task_executor.py` with `ast` and
executes it unchanged; it asserts the page, region, structural and uuid5 expressions exist verbatim in the
vendor sources. Run in the lab image (vendor tree there is byte-identical to the repo's):
`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --tmpfs /tmp
--mount type=bind,src=<dir>,dst=/gen,readonly --mount type=bind,src=<outdir>,dst=/out
--entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /gen/gen_unit_ids.py /out/out.json`
Output: `30 cases 159 ids`.

## Test run
`bash build.sh --test ./internal/ingestion/forkindex/...` cannot run on this host: it stops at
"office_oxide native library not found" (`~/ragflow-native-libs` absent; same blocker as the ledger notes
for `tools/gomigration`). The package has no native dependency (it builds without cgo), so it was run as
`CGO_ENABLED=0 go test -count=1 ./internal/ingestion/forkindex/` -> `ok` (whole package incl. the new test;
`go vet` and `gofmt -l` clean). This is a deviation from the build.sh rule, recorded here.

## Mutation check (each break applied to visionunits.go, test run, restored)
| Mutation | Result |
|---|---|
| page id `vision::` -> `vision:` | FAIL (32 failing lines; empty_chunks_pages_only, range_mid, ...) |
| structural `::block::` -> `::blk::` | FAIL (string_form_basic, list_form_basic, int_id, ...) |
| fallback `block-N` -> `blk-N` | FAIL (falsy_ids_fallback, idx_counts_all_elements) |
| idx counts only dict elements | FAIL (idx_counts_all_elements) |
| str(True) -> "true" | FAIL (bool_true_id, container_ids) |
| str(float) -> Go `%g` form | FAIL (float_ids) |
| str(int) -> "" | FAIL (int_id, float_ids, container_ids) |
| range lower bound fromPage+1 -> fromPage | FAIL (range_bounds_start, range_empty, ...) |
| range upper `<=` -> `<` | FAIL (range_mid, empty_chunks_pages_only, ...) |
| uuid namespace URL -> DNS | FAIL (every case with ids) |
| uuid prefix `ragflow:` -> `ragflow` | FAIL (every case with ids) |
| lone surrogate -> U+FFFD | FAIL (lone_surrogate_*, container_ids) |
| region `::region::` -> `::reg::` | FAIL (29 lines) |
Restored; final run `ok`.

## Known divergences
- Where Python raises (json.loads gives a scalar; `enumerate()` TypeError) the fork fails the task; Go
  admits no structural ids for that chunk (fixture case non_list_truthy pins this).
- Python recursion limit vs Go depth cap 900 in JSON nesting; `unicode.IsPrint` uses Go's Unicode tables,
  Python's `isprintable` its own version (only affects `repr()` of exotic non-string ids).
- Python-side `json.loads` of the *outer* chunk row is not ported: the caller supplies the field's raw text.

## build.sh run (main session)
The pinned offline builder (`docker/README.go-lab-build.md`) runs `bash build.sh --test ./internal/ingestion/forkindex/...`: `ok ragflow/internal/ingestion/forkindex 0.406s`.

## Correction (2026-10-10)
The "Python recursion limit vs Go depth cap 900" divergence above understates CPython: production's CPython 3.13.11
(`ragflow_test`, `python -I`) json.loads decodes 9998 nested lists and raises RecursionError at 9999, in the main
thread and in a fresh thread alike (probe 2026-10-10; review_pyjson.md finding 3). Text nested 901-9998 deep is
therefore a json.loads success in the fork and a decode failure (no structural ids) in Go; the cap stays a recorded
divergence. The `unicode.IsPrint` point is superseded: forkindex now uses `pyvalue` (Unicode 15.1.0 from production).
