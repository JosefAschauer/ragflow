"""Probe mode (fork-probe.v1): the fork's coverage and evaluation retrievals and their pure computations.

WP9 (docs/develop/audits/readiness_20261107/wp9_design.md §3.2, PROBE.md). The Go API starts
`/lab-python/bin/python -B /sidecar/canonical_probe.py` beside the query workers, on the same frames and the same
read gateway. A probe worker is a query worker (canonical_query.Worker) with:
- `retrieve` frames that carry one more required key, `legs`: the fork evaluation's symbol legs
  (`_expand_query_with_symbols` and Dealer's `symbol_domains` alias leg iff `symbol_domains` is a list) and whether
  `retrieval_by_children` runs (the jobs' `_retrieve` never applies it);
- four pure frames, which read no store: `symbol_maps` (the admitted map files, the fork's map names or the error
  of their listing, the lexicon's known domains and listing errors), `coverage_plan` (a map's probes and vocabulary
  gaps, or the error of the map-name listing), `ground` (`ground_rank`) and `score` (`_score_retrieval` over
  `_chunk_docs`).
Isolation is query mode's plus answer mode's read-only operator symbol maps (canonical_bootstrap PROBE_MODE). Query
mode itself is unchanged: it refuses a `retrieve` frame with `legs` by its exact key check and the pure frames as
`frame_type`.
"""
import hashlib
import importlib
import os
from pathlib import Path
import resource
import sys
import time

from canonical import BoundaryError, SideEffectDenied, fields, identifier
import canonical_query as cq

PROTOCOL = "fork-probe.v1"
LEGS_FIELDS = ("symbol_domains", "retrieval_by_children")
PURE_FRAMES = ("symbol_maps", "coverage_plan", "ground", "score")
CASE_FIELDS = ("question", "gold_citations", "negatives")
CITATION_FIELDS = ("doc", "page", "region")
# The fork modules the pure frames and the legs use, loaded at start under the query modules' origin check.
PROBE_MODULES = (("corpus_coverage", "rag.utils.corpus_coverage"),
                 ("symbol_lexicon", "rag.utils.symbol_lexicon"),
                 ("vision_pipeline", "api.db.services.vision_pipeline"))


# ---------------------------------------------------------------- request frames
def read_legs(legs):
    """`legs`: exactly {symbol_domains: null | non-empty sorted distinct list of str, retrieval_by_children: bool}."""
    if not isinstance(legs, dict) or set(legs) != set(LEGS_FIELDS):
        raise BoundaryError("legs")
    domains = legs["symbol_domains"]
    if domains is not None:
        if not isinstance(domains, list) or not domains or not all(isinstance(d, str) for d in domains) \
                or domains != sorted(set(domains)):
            raise BoundaryError("legs")
    if type(legs["retrieval_by_children"]) is not bool:
        raise BoundaryError("legs")
    return {"symbol_domains": domains, "retrieval_by_children": legs["retrieval_by_children"]}


def read_probe_request(frame, allow):
    """A probe `retrieve` frame: `legs` popped and validated, the rest is query mode's frame (read_request)."""
    if not isinstance(frame, dict) or "legs" not in frame:
        raise BoundaryError("legs")
    legs = read_legs(frame["legs"])
    request = cq.read_request({key: value for key, value in frame.items() if key != "legs"}, allow)
    return request, legs


# ---------------------------------------------------------------- pure frames
def read_lexicon(lexicon_module):
    """The lexicon part of the `symbol_maps` answer, read once per worker as the fork's `lru_cache`d lexicon: the
    loader's map files in its order (path, sha256 of the bytes, null when the file does not read), the lexicon's
    `known_domains` (the stems of the maps that parsed) and its `listing_errors` (the map locations whose listing
    failed, R-10)."""
    lexicon = lexicon_module.get_symbol_lexicon()
    paths, _errors = lexicon_module._iter_symbol_map_paths()
    maps = []
    for path in paths:
        try:
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            digest = None
        maps.append({"name": str(path), "sha256": digest})
    return {"maps": maps, "known_domains": sorted(lexicon.known_domains), "listing_errors": list(lexicon.listing_errors)}


def list_available(copy):
    """The fork's map names (`_available_symbol_maps`, later dir wins), re-listed per request as the fork's routes
    do: (name -> path, None), or (None, repr of the exception) when the listing raised (R-10)."""
    try:
        return copy._available_symbol_maps(), None
    except Exception as exc:
        return None, repr(exc)


def symbol_maps(lexicon, copy):
    """The `symbol_maps` answer: the worker's lexicon part and this request's map names, `available` empty and
    `available_error` the exception's repr when the listing raised, else null."""
    available, error = list_available(copy)
    return dict(lexicon, available=sorted(available or ()), available_error=error)


def coverage_plan(frame, copy, corpus_coverage):
    """`coverage_plan {symbol_map}`: the map's probes and vocabulary gaps as the coverage job loads them
    (coverage_api._run_coverage_job), {"unknown": true} when no file carries the name, or {"read_error": repr}
    when this request's listing raised (R-10: a failed read is never "Unknown symbol_map")."""
    fields(frame, ("type", "request_id", "symbol_map"))
    name = frame["symbol_map"]
    if not isinstance(name, str):
        raise BoundaryError("symbol_map")
    available, error = list_available(copy)
    if available is None:
        return {"read_error": error}
    path = available.get(name)
    if path is None:
        return {"unknown": True}
    probes = corpus_coverage.load_symbol_map_probes(path)
    gaps = corpus_coverage.load_symbol_map_vocabulary_gaps(path)
    return {"probes": probes, "vocabulary_gaps": {surface: list(owners) for surface, owners in sorted(gaps.items())}}


def ground(frame, corpus_coverage):
    """`ground {chunks, terms}`: ground_rank's (rank, term, branch)."""
    fields(frame, ("type", "request_id", "chunks", "terms"))
    chunks, terms = frame["chunks"], frame["terms"]
    if not isinstance(chunks, list) or not all(isinstance(chunk, dict) for chunk in chunks):
        raise BoundaryError("ground_chunks")
    if not isinstance(terms, list) or not all(isinstance(term, str) for term in terms):
        raise BoundaryError("ground_terms")
    rank, term, branch = corpus_coverage.ground_rank(chunks, terms)
    return {"rank": rank, "term": term, "branch": branch}


def score(frame, copy):
    """`score {case, chunks}`: the evaluation row `_score_retrieval(case, _chunk_docs(chunks))`. The case carries
    the fields the scorer reads, each citation projected to {doc, page, region}. A stored case the fork's
    `_gold_citations` cannot read travels unprojected so the scorer raises the fork's exception (answered as `error`):
    a truthy citation list that is not a list, or a truthy citation that is not an object."""
    fields(frame, ("type", "request_id", "case", "chunks"))
    case, chunks = frame["case"], frame["chunks"]
    if not isinstance(case, dict) or set(case) != set(CASE_FIELDS):
        raise BoundaryError("score_case")
    for key in ("gold_citations", "negatives"):
        citations = case[key]
        if not isinstance(citations, list):
            if not citations:
                raise BoundaryError("score_case")
            continue
        if not all((isinstance(g, dict) and set(g) == set(CITATION_FIELDS)) or (not isinstance(g, dict) and g)
                   for g in citations):
            raise BoundaryError("score_case")
    if not isinstance(chunks, list) or not all(isinstance(chunk, dict) for chunk in chunks):
        raise BoundaryError("score_chunks")
    return copy._score_retrieval(case, copy._chunk_docs(chunks))


# ---------------------------------------------------------------- the worker
def load_probe_modules():
    from lab_imports import VENDOR
    modules = {}
    for key, name in PROBE_MODULES:
        module = importlib.import_module(name)
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR):
            raise BoundaryError("executor_origin")
        modules[key] = module
    import fork_eval_copy
    modules["copy"] = fork_eval_copy
    return modules


class ProbeWorker(cq.Worker):
    """A query worker for the jobs: `retrieve` with legs and the pure frames. The map files and the lexicon are
    read once at start (a probe worker's admitted reads are fixed for its life, as answer mode's). One exception
    (R-10, as the fork's routes): the map names are re-listed by every `symbol_maps` and `coverage_plan` frame, so a
    directory that cannot be listed at start never stops the worker and one that recovers is seen by the next
    frame."""

    def __init__(self, start):
        super().__init__(start)
        self.probe = load_probe_modules()
        self.lexicon = read_lexicon(self.probe["symbol_lexicon"])

    async def retrieve_legs(self, request, legs):
        """evaluation_api._retrieve / coverage_api._retrieve over the route's frame: the question expanded and the
        domains passed iff `symbol_domains` is a list; retrieval_by_children per the legs."""
        domains = legs["symbol_domains"]
        if domains is not None:
            domains = set(domains)
            question = self.probe["vision_pipeline"]._expand_query_with_symbols(request["params"]["question"],
                                                                                  domains=domains)
            request = dict(request, params=dict(request["params"], question=question))
        return await self.retrieve(request, symbol_domains=domains, by_children=legs["retrieval_by_children"])

    def pure(self, kind, frame):
        if kind == "symbol_maps":
            fields(frame, ("type", "request_id"))
            return "maps", symbol_maps(self.lexicon, self.probe["copy"])
        if kind == "coverage_plan":
            return "plan", coverage_plan(frame, self.probe["copy"], self.probe["corpus_coverage"])
        if kind == "ground":
            return "ground", ground(frame, self.probe["corpus_coverage"])
        return "score", score(frame, self.probe["copy"])

    def handle(self, frame, loop):
        """One retrieve or pure frame -> one encoded result frame (the query worker's rules: a frame of another
        type or without a valid request_id is a protocol error; anything about the request is answered)."""
        kind = frame.get("type")
        if kind != "retrieve" and kind not in PURE_FRAMES:
            raise BoundaryError("frame_type")
        identifier(frame.get("request_id"))
        self.rerank_fallback.reset()
        base = {"type": "result", "request_id": frame["request_id"]}

        def reply(answer):
            return self.encode(base, answer, self.rerank_fallback.take())

        if kind in PURE_FRAMES:
            try:
                key, value = self.pure(kind, frame)
                return reply(dict(base, ok=True, **{key: value}))
            except BoundaryError as error:
                return reply(dict(base, ok=False, boundary=cq.boundary_code(error)))
            except SideEffectDenied as error:
                return reply(dict(base, ok=False, boundary=cq.boundary_code(error)))
            except Exception as error:
                return reply(dict(base, ok=False, error=cq.error_frame(error)))
        try:
            request, legs = read_probe_request(frame, self.allow)
            cq.check_keys(request, self.keys)
        except BoundaryError as error:
            return reply(dict(base, ok=False, boundary=cq.boundary_code(error)))
        except Exception:
            return reply(dict(base, ok=False, boundary="request_invalid"))
        try:
            cq.check_vision_models(request, self.modules["vision_rag"])
        except BoundaryError as error:
            return reply(dict(base, ok=False, boundary=cq.boundary_code(error)))
        except Exception as error:
            return reply(dict(base, ok=False, error=cq.error_frame(error)))
        cq._BOUND["current"] = cq.Binding(request)
        try:
            ranks = loop.run_until_complete(self.retrieve_legs(request, legs))
            answer = dict(base, ok=True, ranks=ranks)
        except cq.GatewayRefused:
            answer = dict(base, ok=False, refused=True)
        except SideEffectDenied as error:
            answer = dict(base, ok=False, boundary=cq.boundary_code(error))
        except Exception as error:
            answer = dict(base, ok=False, error=cq.error_frame(error))
        finally:
            cq._BOUND["current"] = None
        return reply(answer)


def main():
    """canonical_query.main with probe isolation, the probe worker and its protocol."""
    import asyncio
    from canonical import failure_code
    out_fd = os.dup(1)
    err_fd = os.dup(2)
    try:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
        from canonical_bootstrap import allow_endpoint, arm_input_deadline, executed, isolate, PROBE_MODE
        arm_input_deadline()
        frame = cq.read_frame(0)
        if frame is None:
            raise BoundaryError("start_frame")
        start = cq.read_start(frame)
        isolate(PROBE_MODE)
        for host, port in start["allow"]:
            allow_endpoint(host, port)
        began = time.monotonic()
        worker = ProbeWorker(start)
        import_seconds = time.monotonic() - began
        rss = cq._rss_bytes()
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        cq.write_frame(out_fd, cq.encode_frame({
            "type": "ready", "protocol": PROTOCOL, "import_seconds": round(import_seconds, 3), "rss_bytes": rss,
            "max_rss_bytes": max_rss, "provenance": worker.modules["provenance"], "executed": executed()}))
        os.write(err_fd, ("canonical-probe: ready import_seconds=%.2f rss_mib=%d max_rss_mib=%d\n"
                          % (import_seconds, rss >> 20, max_rss >> 20)).encode())
        loop = asyncio.new_event_loop()
        while True:
            frame = cq.read_frame(0)
            if frame is None:
                return 0
            cq.write_frame(out_fd, worker.handle(frame, loop))
    except SystemExit:
        raise
    except BaseException as error:
        code = failure_code(error)
        try:
            cq.write_frame(out_fd, cq.encode_frame({"type": "fatal", "code": code}))
        except OSError:
            pass
        os.write(err_fd, ("canonical-probe: " + code + "\n").encode())
        return 1
    finally:
        os.close(out_fd)
        os.close(err_fd)


if __name__ == "__main__":
    sys.modules["canonical_probe"] = sys.modules[__name__]
    raise SystemExit(main())
