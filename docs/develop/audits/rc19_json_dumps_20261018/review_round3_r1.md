# Review of rc19 round3_design.md (commit 55c00c268) — working notes
Codex gpt-6-astra (default profile) done: /tmp/claude-1000/-home-jo-rf-ragflow-go/41efec13-7195-406c-b9ad-62818af98d89/scratchpad/codex_r3.out (exit 0, verdict REJECT, 6 findings). Tree unchanged.
Verified so far:
- C1 (Codex 1) json_encode.py:79 is the only explicit-cls row; frame filter skips it -> D fires via json_dumps (db_models.py:173/198, api_service.py:84) misattributed. VERIFIED.
- C2 sys.argv=["canonical"] at canonical_bootstrap.py:304,411,466,499. VERIFIED.
- C3 host python3 3.10.12 has no peewee -> W2 C0 cannot import api_utils. VERIFIED.
- C4 sentinel import-time only. VERIFIED (design text).
- C5 claim 3 overreach. VERIFIED.
- C6 swallowed sink failure = silent negative. VERIFIED (design text).
Own:
- O1 requests json= path: 3 requests frames (prepare_body, prepare, prepare_request) fill first+2 frames; vendor site lost. Probe probe_frames.py. Third-party callers generally unclassified by claim 2.
- O2 /tmp is tmpfs (compose.go-app.yml:17-18); API restart wipes sentinel+records; restart as arming route self-defeating; harvest before restart; sentinel in both api and ingestor.
- O3 admit runs only on re-parse (document_reparse.go:54, document_parse.go:190); validate on POST/PUT datasets + PATCH doc (VALIDATE.md). W3 "one ingest" does not reach admit.
- O4 chunk ids deterministic xxh64(content+doc_id) (task_executor.py:2108) -> live C1 byte compare possible via re-parse off/on.
- O5 W1 fires from test inputs must not count as lab dependency (claim 2 does not separate workloads).
- O6 W1 command uses --volumes-from ingestor (README:168) + --rm --tmpfs /tmp: /sidecar override and record export unspecified.
- O7 lab_imports.py:1 docstring "never starts a server or writer".
- O8 generator.py:1443 two dumps on one line: (file,line) key ambiguous.
- O9 post-landing / post-revert smoke + log scan (CLAUDE.md) not stated; persistent workers keep wrapped class after revert.
- Importers of api.utils.json_encode: api_utils.py:46, api/apps/__init__.py:28, db_models.py:61, api_service.py:22. No subclass.
- Plan runs per task in the ingestor (forkrun/runner.go:235 -> sidecar.go:145): W3 ingest covers chunk/index/plan; admit/validate need re-parse + settings writes.
- O10 swallow must be `except OSError` only: SideEffectDenied is BaseException (canonical.py:35), SIGALRM deadline raises it (canonical_bootstrap.py:214-217).
- O11 18 default= rows invisible by construction: exclude from claim 3 universe.
Final verdict: REJECT (redesign of attribution + workloads required; not implementable as written).
