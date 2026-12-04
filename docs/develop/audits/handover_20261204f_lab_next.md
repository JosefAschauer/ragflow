# Lab handover 2026-12-04 (f) → next lab session

Supersedes `handover_20261204e_lab_next.md`. The runtime is unchanged: binary `20682f60`, sidecar code at
`a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`. This session made no runtime change: docs and register
only, plus offline probes in the builder. The working rules in (c) still apply.

## Done since (e)
- **RC-411 enumeration with RC-418: done.** The record is `audits/p_parsers_20261202/rc411_enum/`:
  - `DESIGN.md`: sol r1 REVISE, r2 APPROVE WITH CHANGES, cap reached;
  - `ENUMERATION.md`: the result, sol APPROVE WITH CHANGES, F1-F7 applied;
  - the probe source (`probe/*.go.txt`) and the evidence in `run1/`, `run2/` and `run3/`.
  - **RC-418 is located.** pdf_oxide gives combining marks width 0. On the Go merge route (≥1 detect box),
    `matchCharsToBoxes` never assigns a zero-area glyph, and `usableNativeChar` rejects it as uncovered, so it is
    lost. It is now settled at **C** against the prod census (the Go DeepDOC path has no prod use). The census
    covers Thai, decomposed Latin, Arabic harakat and the Devanagari Mn signs; width-bearing Mc survive.
  - **RC-411 stays B (provisional).** 0 multi-line boxes out of 148 glyph-carrying boxes, but the effective
    real-producer sample is 49 boxes on 3 pages.
  - **New RC-424, C.** Go's `IsScanNoise` resets its letter run on combining marks. Pointed Hebrew, and short pages
    in mark-dense scripts, are sent to OCR: Hebrew came back as garbage, and Vietnamese lost almost all its
    diacritics. Go only.
  - **New RC-428, C.** The Go OCR alphabet is read from `<root>/internal/rag/res/deepdoc/ocr.res`, which exists
    neither in the repo nor in the lab ingestor (the image has it at `MODEL_DIR`). So every `OcrCanRepresent` guard
    is always true.
  - **Classes were checked against `prod_usage_census.md`.** Prod parses through the fork path, and the Go DeepDOC
    path (upstream-kind datasets, upstream chunker ids; `paper` has 1 doc) has no census use. So RC-418, RC-424 and
    RC-428 are C, not A. They become B once P-PARSERS plans a Go text-layer unit.
- **Register, from prod relays and checks:**
  - RC-422 (D; its under-delete twin goes with RC-416) and RC-423 (C, provisional), both from prod's RC-410 U6
    enumeration;
  - RC-425 (D in the lab; a prod candidate): prod's DeepDOC drops zero-width marks, because prod lacks RC-128's
    centre rule;
  - RC-426 (C): Go `UpdateMetadata` can resurrect a deleted document's metadata point. The chunk paths are clean;
    that answers prod's RMW question;
  - RC-427 (D): relayed, a stale sparse vector on an empty re-encode.
  - Prod was told about all of these.
- **Commits:** `fbc71679b`, `faf4908f1`, `c6f1925f5`, `999ccd63b`, `5659ac42f`, `f523e3be8`, `8af8c454b`,
  `579ef2ab6`, `34e278c01`, then the RC-429/430 register commit and this handover update.
- **Also registered:** RC-428 (C, the OCR alphabet never loads) and RC-429/430 (C, provisional; prod U6 §F1).
- **Memory:** `reference_go_lab_test_from_worktree.md` gained the offline in-package probe route.
- **Rule slip:** one `sed -i` literal correction on the register (a line range, `239-241` → `241-243`). The rule is
  Edit/Write only.

## Next (lab)
1. **Wait for prod's RC-417 fix** (prod's order: U6, RC-417, RC-420/421, RC-419). Then do one re-vendor pass with
   RC-410 (A) and RC-389. Once RC-417 is fixed, trace its reach into the vision frame (RC-417 entry).
2. **Optional, the operator's call: a P-PARSERS Go text-layer unit** for RC-418, RC-424 and RC-428. All three are C,
   and planning the unit is their trigger. RC-411 rides along if its own trigger fires.
   - Fix shapes are in `rc411_enum/ENUMERATION.md`, "Classes", and in the register entries:
     - assign a zero-area glyph by its centre or by its base glyph (RC-128 rule);
     - let marks continue the letter run in `IsScanNoise`;
     - load the OCR alphabet from the model dir.
   - Pin one cell per script; the census PDFs in `run2/` and `run3/` are ready-made fixtures.
   - Only worth doing if upstream-kind PDF parsing is meant for go-live use.
2b. **RC-429 and RC-430 lab reach trace.** These are prod's U6 §F1 findings, registered as C, provisional:
   `conn.update` resurrects a deleted point, and with no lock on page-point writers, concurrent whole-point RMWs
   overwrite each other's fields.
   - The Go update paths are key-scoped and clean.
   - Still to do: trace whether any canonical-mode sidecar path calls the vendored `conn.update` and can race a Go
     delete or toggle.
3. Register housekeeping (sol F6 from (d)): the recount gives 434 records against the tally's 400. This is not a fix
   loop.
4. The remaining items of (c), unchanged: the oracle user, T3, Phase 8 (cost estimate first), and the later list.

## Notes
- Probe route: overlay a scratch copy of the whole `internal/deepdoc/parser/pdf` directory, with the probe files in
  it, read-only. A bind mount cannot add a new file under the read-only `/src`.
  - Use `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration …"`, then
    `go-lab-test.sh -v -run '^TestRC411Probe$' ./internal/deepdoc/parser/pdf/`.
  - Write the output under `/build/tmp/…`.
  - `run_native_tests` fails in the same call on missing testdata. That is expected; gate on the RUN line and the
    JSON files.
- Scratch outputs in `build-u2adm/tmp/rc411_out*` and `rc411_census/` are disposable; copies are in the repo.
- Probe `.go` sources are stored as `.go.txt`. A `.go` file under `docs/` would break `go ./...`.
