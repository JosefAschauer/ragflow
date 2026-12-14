# RC-650 lookup: `.txt` refused at admission (`parser:naive/DeepDOC`)

Date: 2026-12-14. Read-only lookup. Question: is the refusal named and intended, or unintended?

Method: CodeGraph `explore` for the admission path; `git grep` (read-only) over the worktree for the
token, the refusal wording, the layout and suffix literals; `git grep` over `docs/develop/` for the
register and ledger. The Grep tool was not available in this session, so literal sweeps used
`git grep` through Bash. Files outside the worktree were read with `git -C ... grep` (read-only).
A missed site would look like a second producer of the `parser:` token in Go (checked: none, see 1).

## Answer

NAMED and deliberate in code (allow-list "observed pairs"), not a bug in the format string. The
predicate admits only naive/general PDF (local layout) and naive/general EPUB. Any other parser/layout
pair, including `naive` with `.txt`, is refused by name. The code comment calls the admitted set
"observed pairs" and the Go sentinel says the stage is "not yet ported" (temporary by its own wording).
CANONICAL.md documents the row but gives no date or reason. The txt refusal has no entry in
`production_bug_register.md`. Production's `txt` handling in the fork is not gated by this lab predicate.

## 1. Where the token is built

- `vision_sidecar/canonical_plan.py:403` — `refused.append(f"parser:{doc['parser_id']}/{_label(layout)}")`.
  This is the only producer of the `parser:<id>/<layout>` form (inferred from the grep of
  `parser:%`, `"parser:`, `'parser:` over `internal/` and `cmd/`: the only Go hits are unrelated
  `parser:` error prefixes in `internal/entity/models/mineru_config.go` and `internal/ingestion/component/media_dispatch.go`).
- `vision_sidecar/canonical_plan.py:317-318` — `_label` returns the layout string if it matches `_LABEL`, else `"invalid"`.
- `vision_sidecar/canonical_plan.py:385` — `admission(request, fork)`, the function that builds the refused list.
- `vision_sidecar/canonical_plan.py:398-403` — the predicate: `layout = pc.get("layout_recognize", "DeepDOC")`;
  refused unless `parser_id in {"naive","general"}` AND layout is in `LOCAL_LAYOUT_PARSERS` AND `pdf`, or `epub`.
- `vision_sidecar/canonical.py:31` — `LOCAL_LAYOUT_PARSERS = frozenset({"DeepDOC", "Docling"})`.
- `vision_sidecar/canonical.py:109-113` — `is_epub`: naive/general, upload type `doc`, `.epub` name.
- Go relays the list unchanged:
  - `internal/ingestion/forkrun/runner.go:43` — `ErrNotAdmitted = errors.New("fork profile: stage not admitted")`,
    with the comment at `runner.go:41-42`: "a fork stage not yet ported to the Go lifecycle. The run fails closed".
  - `internal/ingestion/forkrun/runner.go:388-389` — `if len(plan.Refused) > 0 { return ... fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", ")) }`.
  - `internal/ingestion/forkrun/admit.go:292-293` — the admission path wraps the same way for the admit verdict.
  - Go's `visioncanonical` plan/admit structs only carry `Refused []string` (`internal/visioncanonical/plan.go:105`, `admit.go:93`); they do not build labels.

This produces the observed text: `fork profile: stage not admitted: parser:naive/DeepDOC`.

## 2. Refusal table in CANONICAL.md

- `vision_sidecar/CANONICAL.md:360` — row `parser:<parser_id>/<layout>`. Predicate text: "Anything other than the
  observed pairs: `naive`/`general`, `layout_recognize` (default `DeepDOC`) in `DeepDOC`/`Docling`, and a PDF source
  (`type == FileType.PDF` and a `.pdf` name); or `naive`/`general`, `type == "doc"` and an `.epub` name in any case,
  with any layout (`naive.py:1432`...)."
- The row does NOT name `naive/DeepDOC` or any `.txt` case explicitly. It refuses txt implicitly, by excluding it from the admitted pairs.
- The row has no date and no reason. Its only rationale is "observed pairs" (the allow-list of what was observed in the fork). INFERRED: the table is an allow-list, not a list of named refusals.
- `CANONICAL.md:353-355` (the `**Admission** (`refused`)` paragraph, confirmed by git grep) says each entry is "a stable string that Go records in the FAILED reason".

## 3. Layout mapping for `.txt`, and why it does not apply

- No suffix-to-layout mapping exists in the lab plan. `grep` of `\.txt`, `plain text`, `plaintext` over `vision_sidecar/canonical*.py`
  and `internal/visioncanonical` returned nothing. The plan reads `layout_recognize` only (`canonical_plan.py:398`).
- The `.txt` refusal does not depend on layout: for a `.txt`, `pdf` and `epub` are both False (`canonical_plan.py:399-400`),
  so the refusal fires for every layout value, including "Plain Text". Changing the layout cannot admit a `.txt` under this predicate.
  (This is my reading of the boolean logic, verified by reading lines 398-403.)
- Default layout for a fork dataset: `internal/common/parser_config.go:51` — `naive` defaults to `"layout_recognize": "DeepDOC"`.
  `internal/forksettings/create.go:11-15` says the fork's `get_parser_config(method, requested)` builds the stored
  parser_config, which goes through `GetParserConfig`. The fork-profile create path was read only at this comment; its full call chain is UNREAD.
- The fork itself has a plain-text route: `rag/app/naive.py:211` (`"DeepDOC" if layout_recognizer else "PlainText"`),
  `naive.py:217-218` ("Plain Text" → "plaintext"), `naive.py:220` (`PARSERS.get(name, by_plaintext)`), and `naive.py:1161`
  lists txt as a supported format. This is fork code in `/home/jo/rf/ragflow_p1` read-only. The lab predicate never reaches it for a `.txt`.
- Conclusion: the mapping that would give `.txt` a plain-text layout exists in the fork, not in the lab admission. It does not apply
  here because the lab refuses before any layout is consulted.

## 4. Register and ledger

- `docs/develop/production_bug_register.md`: no entry names `naive/DeepDOC`, `stage not admitted` for a txt, or txt admission.
  The nearest register hit is the P-PARSERS note at `production_bug_register.md:13797-13801`, which covers the 1,094 book documents refused by `parser:`, not txt.
- `docs/develop/go_migration_execution.md:14` — the 2026-12-14 (13zh) checkpoint: "Observation: `.txt` on a fork dataset is refused at admission (`parser:naive/DeepDOC`), bound or not."
  This is the only ledger line that names the exact token for txt.
- `docs/develop/go_migration_execution.md:3681-3682` — an earlier (D16 deploy, date heading UNREAD) record: "a .txt is refused by the fork admission
  (only PDF and EPUB are admitted, `canonical_plan.py:383-388`)". So the refusal was already known and treated as expected in a deploy smoke.
- `docs/develop/go_migration_execution.md:4262` — a `parser:book/Docling` refusal in a PATCH smoke (not txt, cited for the pattern only).
- `docs/develop/audits/rc650_x3_deploy_20261214/README.md:45-49` — the X3 record: "Observation (not an X3 effect, not investigated)".

## Verdict and open items

- Named/unnamed: named in code (the allow-list predicate and its `parser:` label), documented only as an allow-list row in CANONICAL.md. No dated reason, no explicit txt row.
- Temporary or permanent: not stated. `runner.go:41-42` frames the sentinel as "not yet ported", which suggests temporary. INFERRED.
- Register entry: none found. The operator should decide whether a register row (lab class to be set) is needed, because the observation
  is recorded only in the ledger and the X3 README.
- Not verified: whether the fork-profile create path always yields `DeepDOC` (only the default at `parser_config.go:51` was read); whether any
  operator-facing doc says txt is unsupported on the lab (not searched beyond the files above).
