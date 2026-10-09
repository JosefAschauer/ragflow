"""Validate mode (fork-validate.v1): the fork's own request validators in a long-lived worker.

Gate F slice F-b (docs/develop/audits/go_fork_settings_20261008/gate_f_plan_v2*.md, §F1). The Go API process
starts `/lab-python/bin/python -B /sidecar/canonical_validate.py` once and exchanges length-prefixed JSON frames on
stdin/stdout (VALIDATE.md; the frames of QUERY.md). Per request the worker decodes the raw request body exactly as
the fork's route does (a real `quart` Request, the fork's own `validate_and_parse_json_request` /
`_coerce_request_data`) and runs the fork's request models (`api.utils.validation_utils`, imported standalone) on a
dataset create, a dataset update or a document PATCH body. It answers the fork's message or the validated dump; Go
owns the route shell (authentication, ownership, codes, order, storage). Nothing here reads a store or writes.
"""
import ast
import asyncio
import base64
import binascii
import hashlib
import importlib
import importlib.metadata
import json
import os
from pathlib import Path
import resource
import sys
import textwrap
import time
import typing

from canonical import BoundaryError, fields, identifier
from canonical_query import _rss_bytes, boundary_code, encode_frame, error_frame, read_frame, write_frame

PROTOCOL = "fork-validate.v1"
KINDS = ("dataset_create", "dataset_update", "document_update")
REQUEST_FIELDS = ("type", "request_id", "kind", "content_type", "body", "path")
# Request bounds, equal to the Go client's (validate.MaxBody, MaxContentType, MaxDatasetID): the decoded body's
# base64 form plus a 16 KiB envelope reserve fills the 16 MiB request frame (12 570 624 bytes, a multiple of 3). A lab
# deviation (VALIDATE.md): the fork admits bodies up to its MAX_CONTENT_LENGTH. Go refuses larger requests by name.
MAX_BODY = (16 * 1024 * 1024 - 16 * 1024) // 4 * 3
MAX_HEADER = 1024
MAX_PATH_ID = 512
# The fork app's MAX_CONTENT_LENGTH (api/apps/__init__.py:88, from the environment; production's API process runs with
# MAX_CONTENT_LENGTH=1000000000, read 2026-10-09). Its form limits are Quart's defaults (Quart.default_config:
# MAX_FORM_PARTS, MAX_FORM_MEMORY_SIZE; the fork sets neither).
FORK_MAX_CONTENT_LENGTH = 1_000_000_000
# Production's API process (ragflow_test, `api/ragflow_server.py` under VIRTUAL_ENV=/ragflow-src/.venv, read
# 2026-10-09); plan v2 F1 / F25. The worker refuses to start with other versions: pydantic's messages are the
# contract, werkzeug supplies the request parsing (BadRequest, RequestEntityTooLarge, the form parsers).
PRODUCTION_VERSIONS = {"pydantic": "2.12.5", "pydantic_core": "2.41.5", "quart": "0.20.0", "werkzeug": "3.1.8"}
# Request-model fields a top-level `ext` key may not name (plan v2.2 N1, v2.3 V22-7): the envelope itself, the
# path id, the column aliases' fields and the auto-metadata mapping. Any key that is no field is refused as well.
EXT_RESERVED = ("ext", "dataset_id", "chunk_method", "embedding_model", "auto_metadata_config")
# Route helpers run as the fork's own source, cut by `ast` from the manifest-verified vendored files. The digest is
# of the dedented definition from its first decorator (none today, so it equals the F-a golden's rule: the
# `_normalize_legacy_raptor_config` digest equals its header entry); a decorator added by a re-vendor is drift.
EXTRACTED = {
    "get_request_json": ("api/utils/api_utils.py",
                         "21a4c38d719564d12abb183f25c65875462cb235617a1d6ca86d629407d05607"),
    "_coerce_request_data": ("api/utils/api_utils.py",
                             "80b06afd1b7282dfd054ddce033bcb68a14db5333e6a1bdfea5028cb77a1dcd2"),
    "_normalize_legacy_raptor_config": ("api/apps/restful_apis/document_api.py",
                                        "c13a59c2b086ae4095f1f7f8d536c30ee2a317fc6f9c9759fcbe810fe396215f"),
}
# The route functions this worker stands for (dataset_api.py `create` and `update`, document_api.py
# `update_document`), pinned whole by the same digest rule (decorators included): any change to a route stops the
# worker at start-up and makes the re-vendor a reviewed event. The worker runs, per route, the fork's own statements
# up to the model call: `validate_and_parse_json_request(request, CreateDatasetReq)`,
# `validate_and_parse_json_request(request, UpdateDatasetReq, extras={"dataset_id": ...}, exclude_unset=True)`,
# and `get_request_json()`, `_normalize_legacy_raptor_config(req)`, the null-name refusal, `UpdateDocumentReq(**req)`.
ROUTE_FUNCTIONS = {
    ("api/apps/restful_apis/dataset_api.py", "create"):
        "245d84b0904d2ce84cc9fa0196d3e7b7c49513dc752ce7c12410e45cfad97525",
    ("api/apps/restful_apis/dataset_api.py", "update"):
        "1507c26445104539586df7bd975a25d63e67ae5740bb49fddf66e9f934636449",
    ("api/apps/restful_apis/document_api.py", "update_document"):
        "b633bcb7457d8b65a79e3d05cc4f98f25c3c2ad61fd7e8b6db4ef2985af8b022",
}
# The module-scope names the pinned routes and helpers resolve at call time and the worker hard-wires (its
# `self.vu.<model>`, the exec'd helpers, the helpers' `request`): each must have exactly one binding in its module,
# a top-level `from <module> import <name>` (None: the module's own top-level `def`). A re-vendor that re-points or
# rebinds one keeps every digest, so it is checked here (`route_drift`).
ROUTE_BINDINGS = {
    "api/apps/restful_apis/dataset_api.py": {"CreateDatasetReq": "api.utils.validation_utils",
                                             "UpdateDatasetReq": "api.utils.validation_utils",
                                             "validate_and_parse_json_request": "api.utils.validation_utils"},
    "api/apps/restful_apis/document_api.py": {"get_request_json": "api.utils.api_utils",
                                              "UpdateDocumentReq": "api.utils.validation_utils",
                                              "_normalize_legacy_raptor_config": None},
    "api/utils/api_utils.py": {"request": "quart", "get_request_json": None, "_coerce_request_data": None},
}
NAME_NULL_MESSAGE = "Field: <name> - Message: <Input should be a valid string> - Value: <None>"
# The route's method and path per kind (the Request object's own fields; no route reads them).
ROUTES = {"dataset_create": ("POST", "/api/v1/datasets"), "dataset_update": ("PUT", "/api/v1/datasets/<dataset_id>"),
          "document_update": ("PATCH", "/api/v1/datasets/<dataset_id>/documents/<document_id>")}


# ---------------------------------------------------------------- start and request frames
def read_start(frame):
    fields(frame, ("type",))
    if frame["type"] != "start":
        raise BoundaryError("start_frame")


def read_request(frame):
    """The request frame's own validation (protocol-level fields are checked by the caller)."""
    fields(frame, REQUEST_FIELDS)
    kind = frame["kind"]
    if kind not in KINDS:
        raise BoundaryError("kind")
    # The Latin-1 decoding of the raw header bytes (one character per byte, as quart/asgi.py decodes headers).
    content_type = frame["content_type"]
    if content_type is not None and (not isinstance(content_type, str) or len(content_type) > MAX_HEADER
                                     or any(ord(char) > 0xFF for char in content_type)):
        raise BoundaryError("content_type")
    body = frame["body"]
    if not isinstance(body, str) or len(body) > (MAX_BODY + 2) // 3 * 4:
        raise BoundaryError("body")
    try:
        raw = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as error:
        raise BoundaryError("body") from error
    path = frame["path"]
    if kind == "dataset_update":
        fields(path, ("dataset_id",))
        if not isinstance(path["dataset_id"], str) or len(path["dataset_id"]) > MAX_PATH_ID:
            raise BoundaryError("path")
    elif path != {}:
        raise BoundaryError("path")
    return {"kind": kind, "content_type": content_type, "body": raw, "path": path}


def make_request(kind, content_type, body):
    """A real quart Request as the fork's route sees it: the Content-Type header, the raw body bytes and the fork
    app's request limits (outside an app a Request has none: quart reads them from `current_app`)."""
    from quart import Quart
    from quart.wrappers.request import Request
    from werkzeug.datastructures import Headers
    headers = Headers()
    if content_type is not None:
        headers["Content-Type"] = content_type
    method, path = ROUTES[kind]
    request = Request(method, "http", path, b"", headers, "", "1.1", {},
                      max_content_length=FORK_MAX_CONTENT_LENGTH, send_push_promise=None)
    request.max_content_length = FORK_MAX_CONTENT_LENGTH
    request.max_form_parts = Quart.default_config["MAX_FORM_PARTS"]
    request.max_form_memory_size = Quart.default_config["MAX_FORM_MEMORY_SIZE"]
    request.body.append(body)
    request.body.set_complete()
    return request


# ---------------------------------------------------------------- fork modules
def _segment(text, node):
    """A definition's dedented source from its first decorator (or `def`) to its end."""
    first = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
    return textwrap.dedent("".join(text.splitlines(keepends=True)[first - 1:node.end_lineno]))


def definition(vendor, rel, name):
    """The named top-level function of a vendored file, cut by `ast`, and its digest."""
    text = (vendor / rel).read_text(encoding="utf-8")
    nodes = [node for node in ast.parse(text, filename=rel).body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
    if len(nodes) != 1:
        raise BoundaryError("extract_missing")
    code = _segment(text, nodes[0])
    return code, hashlib.sha256(code.encode()).hexdigest()


def extract(vendor, name, rel, digest):
    """The named top-level definition of a vendored file, verified against its pinned digest."""
    code, found = definition(vendor, rel, name)
    if found != digest:
        raise BoundaryError("extract_drift")
    return code


def check_routes(vendor):
    """Every route function this worker stands for is the pinned one; the mirrored null-name text is its own; the
    names the routes and helpers resolve are bound as ROUTE_BINDINGS states."""
    for (rel, name), digest in ROUTE_FUNCTIONS.items():
        code, found = definition(vendor, rel, name)
        if found != digest:
            raise BoundaryError("route_drift")
        if name == "update_document" and 'get_error_data_result(message="%s")' % NAME_NULL_MESSAGE not in code:
            raise BoundaryError("route_drift")
    for rel, names in ROUTE_BINDINGS.items():
        tree = ast.parse((vendor / rel).read_text(encoding="utf-8"), filename=rel)
        for name, module in names.items():
            found = bindings(tree, name)
            if len(found) != 1 or found[0] not in tree.body:
                raise BoundaryError("route_drift")
            node = found[0]
            if module is None:
                ok = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            else:
                ok = (isinstance(node, ast.ImportFrom) and node.module == module and node.level == 0
                      and sum(alias.name == name and alias.asname is None for alias in node.names) == 1)
            if not ok:
                raise BoundaryError("route_drift")


def bindings(tree, name):
    """Every node of a module that binds `name`, at any depth (a nested or local binding counts: fail closed), and
    every star import; an import counts once per alias that binds `name` (`X, Y as X` binds it twice)."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.extend(node for alias in node.names
                         if alias.name == "*" or (alias.asname or alias.name.split(".")[0]) == name)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler, ast.MatchAs,
                             ast.MatchStar)):
            hit = node.name == name
        elif isinstance(node, ast.Name):
            hit = node.id == name and not isinstance(node.ctx, ast.Load)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            hit = name in node.names
        elif isinstance(node, ast.MatchMapping):
            hit = node.rest == name
        else:
            hit = False
        if hit:
            found.append(node)
    return found


def versions():
    return {name: importlib.metadata.version(name) for name in PRODUCTION_VERSIONS}


def load_validate_modules():
    """`api.utils.validation_utils` standalone (its import chain is stdlib, pydantic, quart, werkzeug and three
    constant modules: fork_settings_map.md §4) plus the two route helpers, under the manifest check of
    lab_imports.activate and the origin checks of the other modes."""
    from lab_imports import activate, BASE, VENDOR
    activate(resource_base="/lab-assets")
    found = versions()
    if any(found[name] != version for name, version in PRODUCTION_VERSIONS.items()):
        raise BoundaryError("dependency_versions")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    module =importlib.import_module("api.utils.validation_utils")
    if not module.__file__ or Path(module.__file__).resolve() != VENDOR / "api/utils/validation_utils.py":
        raise BoundaryError("executor_origin")
    check_routes(VENDOR)
    namespace = {"Any": typing.Any, "logging": __import__("logging"), "request": None}
    for name, (rel, digest) in EXTRACTED.items():
        exec(compile(extract(VENDOR, name, rel, digest), "<vendor %s:%s>" % (rel, name), "exec"), namespace)
    return {"validation_utils": module, "helpers": namespace,
            "provenance": dict(fork_commit=manifest["source_head"],
                               manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                               versions=found, extracted={name: digest for name, (_, digest) in EXTRACTED.items()})}


# ---------------------------------------------------------------- the routes' validation
class Worker:
    def __init__(self):
        self.modules = load_validate_modules()
        self.vu = self.modules["validation_utils"]
        self.helpers = self.modules["helpers"]

    async def dataset(self, kind, request, path):
        """dataset_api.py:148-150 (create) and :300-304 (update): the fork's own validate_and_parse_json_request,
        then the lab's top-level `ext` rule (plan v2.2/v2.3, F-SET-8)."""
        create = kind == "dataset_create"
        model = self.vu.CreateDatasetReq if create else self.vu.UpdateDatasetReq
        extras = None if create else {"dataset_id": path["dataset_id"]}
        req, err = await self.vu.validate_and_parse_json_request(request, model, extras=extras,
                                                                 exclude_unset=not create)
        if err is not None:
            return {"ok": False, "stage": "request", "message": err}
        # The dump's `ext` is never merged raw (N1): only the validated values of admitted keys travel, and Go
        # applies them after its auto_metadata_config mapping, as the fork orders its raw merge.
        ext = req.pop("ext", None) or {}
        answer = {"ok": True, "dump": req, "ext": {}}
        if not ext:
            return answer
        names = model.model_fields
        for key in ext:
            if key not in names:
                return {"ok": False, "stage": "ext", "refused_key": key, "reason": "unknown_field"}
            if key in EXT_RESERVED:
                return {"ok": False, "stage": "ext", "refused_key": key, "reason": "reserved_field"}
        # V22-5: the body with the admitted keys overlaid (`ext` wins) plus the injected path id.
        body = await request.get_json()
        overlay = {key: value for key, value in body.items() if key != "ext"}
        overlay.update(ext)
        if extras is not None:
            overlay.update(extras)
        try:
            second = model(**overlay)
        except self.vu.ValidationError as error:
            return {"ok": False, "stage": "ext", "message": self.vu.format_validation_error_message(error)}
        dump = second.model_dump(by_alias=True, exclude_unset=not create)
        answer["ext"] = {key: dump.get(names[key].serialization_alias or key) for key in ext}
        return answer

    async def document(self, request):
        """document_api.py:274-297: the route's body decoding (`get_request_json()`), its RAPTOR normaliser on the
        raw body, the explicit null-name refusal, then UpdateDocumentReq. The ownership checks between the null-name
        refusal and the model are Go's."""
        self.helpers["request"] = request
        try:
            req = await self.helpers["get_request_json"]()
        finally:
            self.helpers["request"] = None
        self.helpers["_normalize_legacy_raptor_config"](req)
        if "name" in req and req["name"] is None:
            return {"ok": False, "stage": "name", "message": NAME_NULL_MESSAGE}
        try:
            model = self.vu.UpdateDocumentReq(**req)
        except self.vu.ValidationError as error:
            return {"ok": False, "stage": "model", "message": self.vu.format_validation_error_message(error)}
        # The route stores and reads the raw (normalised) body; from the model it reads these attributes.
        read = {name: getattr(model, name) for name in ("name", "chunk_method", "pipeline_id", "enabled", "chunk_count",
                                                        "token_count", "progress", "meta_fields",
                                                        "parser_config_reset_keys")}
        read["parser_config"] = None if model.parser_config is None else {"ext": model.parser_config.ext}
        return {"ok": True, "body": req, "model": read}

    def handle(self, frame, loop):
        """One validate frame -> one encoded result frame. A frame that is not a validate with a valid request_id
        is a protocol error (the worker exits); anything about the request is answered and the worker stays."""
        if frame.get("type") != "validate":
            raise BoundaryError("frame_type")
        identifier(frame.get("request_id"))
        base = {"type": "result", "request_id": frame["request_id"]}
        try:
            request = read_request(frame)
        except BoundaryError as error:
            return encode_frame(dict(base, kind=None, ok=False, boundary=boundary_code(error)))
        base["kind"] = request["kind"]
        try:
            http = make_request(request["kind"], request["content_type"], request["body"])
            if request["kind"] == "document_update":
                answer = loop.run_until_complete(self.document(http))
            else:
                answer = loop.run_until_complete(self.dataset(request["kind"], http, request["path"]))
        except Exception as error:
            # What the fork's app error handler receives (server_error_response): an undecodable body, a body
            # nested past the decoder's recursion limit, a non-object PATCH body, ...
            answer = {"ok": False, "error": error_frame(error)}
        try:
            return encode_frame(dict(base, **answer))
        except BoundaryError as error:
            # A NaN or Infinity (output_nonfinite) or a lone surrogate (output_encoding) the fork's decoder admitted
            # cannot cross a UTF-8 JSON frame: refused by name.
            return encode_frame(dict(base, ok=False, boundary=boundary_code(error)))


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
        # The start frame is read under the input deadline; isolate("validate") cancels it.
        arm_input_deadline()
        frame = read_frame(0)
        if frame is None:
            raise BoundaryError("start_frame")
        read_start(frame)
        isolate("validate")
        began = time.monotonic()
        worker = Worker()
        import_seconds = time.monotonic() - began
        rss = _rss_bytes()
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        write_frame(out_fd, encode_frame({
            "type": "ready", "protocol": PROTOCOL, "import_seconds": round(import_seconds, 3), "rss_bytes": rss,
            "max_rss_bytes": max_rss, "provenance": worker.modules["provenance"], "executed": executed()}))
        os.write(err_fd, ("canonical-validate: ready import_seconds=%.2f rss_mib=%d max_rss_mib=%d\n"
                          % (import_seconds, rss >> 20, max_rss >> 20)).encode())
        loop = asyncio.new_event_loop()
        while True:
            frame = read_frame(0)
            if frame is None:
                return 0
            write_frame(out_fd, worker.handle(frame, loop))
    except SystemExit:
        raise
    except BaseException as error:
        # Never echo exception text: a fixed code, on the frame stream and on stderr.
        code = failure_code(error)
        try:
            write_frame(out_fd, encode_frame({"type": "fatal", "code": code}))
        except OSError:
            pass
        os.write(err_fd, ("canonical-validate: " + code + "\n").encode())
        return 1
    finally:
        os.close(out_fd)
        os.close(err_fd)


if __name__ == "__main__":
    sys.modules["canonical_validate"] = sys.modules[__name__]
    raise SystemExit(main())
