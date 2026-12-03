"""Admit mode (fork-admit.v1): the fork's admission predicates for a re-parse, in a long-lived worker.

Plan-before-purge (docs/develop/audits/go_query_seam_20261008/plan_before_purge_plan_v2*.md §2.2). The Go API
process starts `/lab-python/bin/python -B /sidecar/canonical_admit.py` once and exchanges length-prefixed JSON frames
on stdin/stdout (ADMIT.md; the frames of QUERY.md). Per request frame (one dataset, at most MAX_ADMIT_DOCUMENTS
documents) it answers, per document, the functions plan mode calls: `admission()`, `toc_requested()` and
`figure_verdict()` on the same
`doc`, `kb_parser_config` and `chunking_config` records, checked by the same functions as plan mode's reader. No
source is read, `queue_tasks` is not called, nothing reads a store or writes.
"""
import copy
import hashlib
import json
import os
import resource
import sys
import time

from canonical import BoundaryError, check_source_name, fields, identifier
from canonical_index import toc_requested
from canonical import MAX_CHAT_REF
from canonical_plan import (PROFILE, VISION_SETTING_KEYS, admission, check_chunking, check_doc, extras_verdict,
                            figure_verdict)
from canonical_query import _rss_bytes, boundary_code, encode_frame, read_frame, write_frame

PROTOCOL = "fork-admit.v1"
# One request frame per dataset; the Go caller splits a larger batch. A 256-document frame takes about 0.04 s
# (measurements.md M4).
MAX_ADMIT_DOCUMENTS = 256
FRAME_FIELDS = ("type", "request_id", "profile", "documents")
DOCUMENT_FIELDS = ("scope", "doc", "kb_parser_config", "chunking_config")
SCOPE_FIELDS = ("tenant_id", "kb_id", "doc_id")
VERDICT_FIELDS = ("doc_id", "invalid", "refused", "vision", "vision_settings", "toc", "figure_description", "llm_extras",
                  "chat_llm_id")
# The fixed code of an exception the fork's predicates raise on one document (never its text).
ADMISSION_ERROR = "admission_error"


def read_start(frame):
    fields(frame, ("type",))
    if frame["type"] != "start":
        raise BoundaryError("start_frame")


def read_admit(frame):
    """The frame-level protocol checks. Any failure here is a Go caller defect: the worker answers `fatal` and
    exits. What a document's own records carry is checked per document (judge)."""
    if frame.get("type") != "admit":
        raise BoundaryError("frame_type")
    fields(frame, FRAME_FIELDS)
    identifier(frame["request_id"])
    if frame["profile"] != PROFILE:
        raise BoundaryError("schema_profile")
    documents = frame["documents"]
    if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_ADMIT_DOCUMENTS:
        raise BoundaryError("documents")
    dataset = None
    seen = set()
    for entry in documents:
        fields(entry, DOCUMENT_FIELDS)
        scope = entry["scope"]
        fields(scope, SCOPE_FIELDS)
        for value in scope.values():
            identifier(value)
        if dataset is None:
            dataset = (scope["tenant_id"], scope["kb_id"])
        elif (scope["tenant_id"], scope["kb_id"]) != dataset:
            raise BoundaryError("mixed_dataset")
        if scope["doc_id"] in seen:
            raise BoundaryError("duplicate_document")
        seen.add(scope["doc_id"])
    return documents


def check_document(entry):
    """Plan mode's own checks of the records (read_plan_request), without the source: the document name gets the
    source-name rule, the size is checked against the stored object by Go."""
    scope, doc = entry["scope"], entry["doc"]
    check_doc(doc, scope, entry["kb_parser_config"])
    check_source_name(doc["name"])
    check_chunking(entry["chunking_config"], doc, scope)


def not_judged(doc_id, code):
    return {"doc_id": doc_id, "invalid": code, "refused": [], "vision": False, "vision_settings": None, "toc": False,
            "figure_description": False, "llm_extras": False, "chat_llm_id": ""}


def judge(entry, fork):
    """One document's verdict. A record outside the boundary, or an exception of the fork's predicates, is a
    property of this document (its name and configs are user data): answered as `invalid`, never fatal. A
    SideEffectDenied (a BaseException: the fork reached a store) is not caught and ends the worker."""
    doc_id = entry["scope"]["doc_id"]
    try:
        check_document(entry)
    except BoundaryError as error:
        return not_judged(doc_id, boundary_code(error))
    request = {key: copy.deepcopy(entry[key]) for key in ("doc", "kb_parser_config", "chunking_config")}
    try:
        refused, settings = admission(request, fork)
        toc = toc_requested(request["doc"])
        figures = figure_verdict(request)
        extras, chat_id = extras_verdict(request)
    except BoundaryError as error:
        return not_judged(doc_id, boundary_code(error))
    except Exception:
        return not_judged(doc_id, ADMISSION_ERROR)
    return {"doc_id": doc_id, "invalid": None, "refused": refused, "vision": settings is not None,
            "vision_settings": settings, "toc": toc, "figure_description": figures, "llm_extras": extras,
            "chat_llm_id": chat_id}


def check_verdict(verdict):
    """The verdict shape Go checks (CheckAdmitResult), checked before it leaves: as serialize_plan_result does."""
    settings = verdict["vision_settings"]
    refused = verdict["refused"]
    if (set(verdict) != set(VERDICT_FIELDS) or not isinstance(refused, list)
            or any(not isinstance(stage, str) for stage in refused) or len(set(refused)) != len(refused)
            or type(verdict["vision"]) is not bool or verdict["vision"] != (settings is not None)
            or type(verdict["toc"]) is not bool or type(verdict["figure_description"]) is not bool
            or type(verdict["llm_extras"]) is not bool or not isinstance(verdict["chat_llm_id"], str)
            or len(verdict["chat_llm_id"]) > MAX_CHAT_REF
            or (settings is not None and (set(settings) != set(VISION_SETTING_KEYS)
                                          or any(not isinstance(v, str) for v in settings.values())))):
        raise BoundaryError("admit_result")
    if verdict["invalid"] is not None and (refused or verdict["vision"] or verdict["toc"]
                                           or verdict["figure_description"] or verdict["llm_extras"]
                                           or verdict["chat_llm_id"] != ""):
        raise BoundaryError("admit_result")


class Worker:
    def __init__(self):
        from canonical_bootstrap import load_plan_modules
        self.fork = load_plan_modules()
        from lab_imports import BASE
        manifest_bytes = (BASE / "manifest.json").read_bytes()
        self.provenance = dict(fork_commit=json.loads(manifest_bytes)["source_head"],
                               manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest())

    def handle(self, frame):
        """One admit frame -> one encoded result frame, one verdict per document in request order."""
        documents = read_admit(frame)
        verdicts = []
        for entry in documents:
            verdict = judge(entry, self.fork)
            check_verdict(verdict)
            verdicts.append(verdict)
        return encode_frame({"type": "result", "request_id": frame["request_id"], "verdicts": verdicts})


def main():
    from canonical import failure_code
    out_fd = os.dup(1)
    err_fd = os.dup(2)
    try:
        # Fork logs never reach the frame stream.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
        from canonical_bootstrap import arm_input_deadline, executed, isolate
        # The start frame is read under the input deadline; isolate("admit") cancels it.
        arm_input_deadline()
        frame = read_frame(0)
        if frame is None:
            raise BoundaryError("start_frame")
        read_start(frame)
        isolate("admit")
        began = time.monotonic()
        worker = Worker()
        import_seconds = time.monotonic() - began
        rss = _rss_bytes()
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        write_frame(out_fd, encode_frame({
            "type": "ready", "protocol": PROTOCOL, "import_seconds": round(import_seconds, 3), "rss_bytes": rss,
            "max_rss_bytes": max_rss, "provenance": worker.provenance, "executed": executed()}))
        os.write(err_fd, ("canonical-admit: ready import_seconds=%.2f rss_mib=%d max_rss_mib=%d\n"
                          % (import_seconds, rss >> 20, max_rss >> 20)).encode())
        while True:
            frame = read_frame(0)
            if frame is None:
                return 0
            write_frame(out_fd, worker.handle(frame))
    except SystemExit:
        raise
    except BaseException as error:
        # Never echo exception text: a fixed code, on the frame stream and on stderr.
        code = failure_code(error)
        try:
            write_frame(out_fd, encode_frame({"type": "fatal", "code": code}))
        except OSError:
            pass
        os.write(err_fd, ("canonical-admit: " + code + "\n").encode())
        return 1
    finally:
        os.close(out_fd)
        os.close(err_fd)


if __name__ == "__main__":
    sys.modules["canonical_admit"] = sys.modules[__name__]
    raise SystemExit(main())
