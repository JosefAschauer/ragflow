"""Validate mode (Gate F slice F-b, VALIDATE.md). Frame validation, the extraction digests and the route-function
drift check run anywhere; the worker tests need the lab runtime (the pinned image with /lab-python and /lab-assets):
each starts `canonical_validate.py` as a child and talks frames to it. Expected answers are the fork's literal
messages and dumps, and the F-a golden (testdata/fork_settings_golden.json) where it applies: its `validated` flags
on the route-path cases and its `_normalize_legacy_raptor_config` cases and digest."""
import base64
import copy
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from canonical import BoundaryError
import canonical_query as cq
import canonical_validate as cv

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
GOLDEN = HERE / "testdata" / "fork_settings_golden.json"
DATASET_ID = "0123456789ab11ef8123456789abcdef"
JSON = "application/json"
DOCUMENT_REQUEST_HELPERS = ("document PATCH config path", "update_chunk_method", "validate_document_update_fields")
DATASET_REQUEST_HELPERS = ("update_dataset ext + auto_metadata_config block", "update_dataset parser_config block",
                           "update_dataset chunk-method block")
# The golden route-path cases the fork validates but the lab's top-level `ext` rule refuses (F-SET-8): the
# refused key and reason (the rest of the validated cases are answered `ok`).
EXT_HELPER = "update_dataset ext + auto_metadata_config block"
EXT_REFUSALS = {"ext parser_id wins over the body's chunk_method": ("parser_id", "unknown_field"),
                "ext carries auto_metadata_config: merged raw after the mapping": ("auto_metadata_config", "reserved_field"),
                "nested ext": ("ext", "reserved_field")}
TOO_LARGE = ("werkzeug.exceptions.RequestEntityTooLarge", 413, "<RequestEntityTooLarge '413: Request Entity Too Large'>")
VISION_MESSAGE = ("Field: <parser_config> - Message: <Value error, vision_retrieval_id or tenant_vision_retrieval_id is "
                  "required when enable_vision_rag is true> - Value: <{'enable_vision_rag': True}>")


def golden():
    return json.loads(GOLDEN.read_bytes())


def frame(kind, body, content_type=JSON, path=None, request_id="v-1"):
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    if path is None:
        path = {"dataset_id": DATASET_ID} if kind == "dataset_update" else {}
    return {"type": "validate", "request_id": request_id, "kind": kind, "content_type": content_type,
            "body": base64.b64encode(body).decode(), "path": path}


class FrameTests(unittest.TestCase):
    def test_start_frame(self):
        cv.read_start({"type": "start"})
        for bad in ({"type": "begin"}, {"type": "start", "gateway_url": "x"}, {}):
            with self.assertRaises(BoundaryError):
                cv.read_start(bad)

    def test_request_frame(self):
        request = cv.read_request(frame("dataset_update", b'{"n": 8.0}'))
        self.assertEqual(request, {"kind": "dataset_update", "content_type": JSON, "body": b'{"n": 8.0}',
                                   "path": {"dataset_id": DATASET_ID}})
        self.assertEqual(cv.read_request(frame("document_update", b"\xff", content_type=None))["body"], b"\xff")
        self.assertEqual(cv.read_request(frame("dataset_create", b""))["body"], b"")
        cases = {
            "envelope_fields": dict(frame("dataset_create", {}), extra=1),
            "kind": frame("dataset_delete", {}),
            "content_type": frame("dataset_create", {}, content_type=1),
            "path": frame("dataset_create", {}, path={"dataset_id": DATASET_ID}),
        }
        cases["body"] = dict(frame("dataset_create", {}), body="not base64!")
        cases["path_update"] = frame("dataset_update", {}, path={})
        cases["path_type"] = frame("dataset_update", {}, path={"dataset_id": 1})
        cases["content_type_long"] = frame("dataset_create", {}, content_type="a" * (cv.MAX_HEADER + 1))
        # The content type is the Latin-1 decoding of the header bytes: no character above U+00FF.
        cases["content_type_not_latin1"] = frame("dataset_create", {}, content_type="text/plĀ")
        self.assertEqual(cv.read_request(frame("dataset_create", {}, content_type="\xff" * cv.MAX_HEADER))
                         ["content_type"], "\xff" * cv.MAX_HEADER)
        cases["body_long"] = dict(frame("dataset_create", {}), body="A" * ((cv.MAX_BODY + 2) // 3 * 4 + 4))
        for name, bad in cases.items():
            with self.subTest(name):
                with self.assertRaises(BoundaryError):
                    cv.read_request(bad)

    def test_bounds_equal_the_go_client(self):
        """validate.MaxBody, MaxContentType, MaxDatasetID (TestBodyBoundFitsTheFrame pins the same numbers): a body of
        exactly MAX_BODY is read, one byte more is refused."""
        self.assertEqual((cv.MAX_BODY, cv.MAX_HEADER, cv.MAX_PATH_ID), (12570624, 1024, 512))
        at = frame("dataset_update", b"\0" * cv.MAX_BODY, content_type="<" * cv.MAX_HEADER,
                   path={"dataset_id": "x" * cv.MAX_PATH_ID})
        self.assertLessEqual(len(cq.encode_frame(at)) - 4, 16 * 1024 * 1024)
        self.assertEqual(len(cv.read_request(at)["body"]), cv.MAX_BODY)
        with self.assertRaises(BoundaryError) as caught:
            cv.read_request(frame("dataset_update", b"\0" * (cv.MAX_BODY + 1)))
        self.assertEqual(str(caught.exception), "body")


class ExtractionTests(unittest.TestCase):
    def test_normaliser_digest_equals_the_golden(self):
        rel, digest = cv.EXTRACTED["_normalize_legacy_raptor_config"]
        entry = golden()["header"]["extracted"]["_normalize_legacy_raptor_config"]
        self.assertEqual((rel, digest), (entry["file"], entry["sha256"]))

    def test_extraction_is_pinned(self):
        for name, (rel, digest) in cv.EXTRACTED.items():
            with self.subTest(name):
                code = cv.extract(HERE / "vendor", name, rel, digest)
                self.assertTrue(code.startswith(("def " + name, "async def " + name)), code[:80])
                with self.assertRaises(BoundaryError) as caught:
                    cv.extract(HERE / "vendor", name, rel, "0" * 64)
                self.assertEqual(str(caught.exception), "extract_drift")

    @staticmethod
    def scratch_vendor(scratch, rels):
        for rel in rels:
            target = Path(scratch) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / "vendor" / rel, target)
        return Path(scratch)

    def test_route_functions_are_pinned(self):
        """Each route function is pinned whole: a statement inserted where no pinned text sat before (the ownership
        checks of the PATCH route, before the dataset update's validation) or a changed decorator is drift."""
        cv.check_routes(HERE / "vendor")
        edits = (
            ("api/apps/restful_apis/document_api.py", "    _normalize_legacy_raptor_config(req)\n",
             "    _normalize_legacy_raptor_config(req)\n    req.pop(\"enabled\", None)\n"),
            ("api/apps/restful_apis/dataset_api.py", '    extras = {"dataset_id": dataset_id}\n',
             '    extras = {"dataset_id": dataset_id}\n    request.json_module = None\n'),
            ("api/apps/restful_apis/dataset_api.py", '@manager.route("/datasets", methods=["POST"])',
             '@manager.route("/datasets", methods=["POST", "PUT"])'),
        )
        for rel, old, new in edits:
            with self.subTest(new=new), tempfile.TemporaryDirectory() as scratch:
                vendor = self.scratch_vendor(scratch, {rel for rel, _ in cv.ROUTE_FUNCTIONS} | set(cv.ROUTE_BINDINGS))
                cv.check_routes(vendor)
                text = (vendor / rel).read_text()
                self.assertEqual(text.count(old), 1)
                (vendor / rel).write_text(text.replace(old, new))
                with self.assertRaises(BoundaryError) as caught:
                    cv.check_routes(vendor)
                self.assertEqual(str(caught.exception), "route_drift")
        # A re-pinned PATCH route whose null-name text differs from the mirrored one is still drift.
        rel = "api/apps/restful_apis/document_api.py"
        with tempfile.TemporaryDirectory() as scratch:
            vendor = self.scratch_vendor(scratch, [rel])
            text = (vendor / rel).read_text()
            self.assertEqual(text.count(cv.NAME_NULL_MESSAGE), 1)
            (vendor / rel).write_text(text.replace(cv.NAME_NULL_MESSAGE, cv.NAME_NULL_MESSAGE.replace("<None>", "<null>")))
            repinned = {key: cv.definition(vendor, *key)[1] if key[0] == rel else digest
                        for key, digest in cv.ROUTE_FUNCTIONS.items()}
            vendor = self.scratch_vendor(scratch, ["api/apps/restful_apis/dataset_api.py", "api/utils/api_utils.py"])
            with mock.patch.dict(cv.ROUTE_FUNCTIONS, repinned), self.assertRaises(BoundaryError) as caught:
                cv.check_routes(vendor)
            self.assertEqual(str(caught.exception), "route_drift")

    def test_route_bindings_are_pinned(self):
        """review_f_b_fix.md finding 3: a re-vendor that re-points or rebinds a name the routes resolve and the worker
        hard-wires keeps every digest, and is drift."""
        dataset, document, utils = ("api/apps/restful_apis/dataset_api.py", "api/apps/restful_apis/document_api.py",
                                    "api/utils/api_utils.py")
        edits = (
            ("aliased", dataset, "    UpdateDatasetReq,\n", "    CreateDatasetReq as UpdateDatasetReq,\n"),
            # review_round2_fixes.md B1: the plain name and an alias rebinding it in one statement (the last binds).
            ("aliased in the same import", dataset,
             "    UpdateDatasetReq,\n    validate_and_parse_json_request,\n    validate_and_parse_request_args,\n)\n",
             "    validate_and_parse_json_request,\n    validate_and_parse_request_args,\n)\n"
             "from api.utils.validation_utils import UpdateDatasetReq, CreateDatasetReq as UpdateDatasetReq\n"),
            ("rebound", dataset, "\nfrom common.constants import RetCode\n",
             "\nfrom common.constants import RetCode\nUpdateDatasetReq = CreateDatasetReq\n"),
            # The only binding, nested (the parenthesised names ignore indentation).
            ("only binding nested", dataset, "\nfrom api.utils.validation_utils import (\n",
             "\nif True:\n    from api.utils.validation_utils import (\n"),
            ("star import", dataset,"\nfrom common.constants import RetCode\n",
             "\nfrom common.constants import RetCode\nfrom os.path import *\n"),
            ("re-pointed", document, "from api.utils.validation_utils import (\n    UpdateDocumentReq,\n",
             "from api.lab_models import UpdateDocumentReq\nfrom api.utils.validation_utils import (\n"),
            ("removed", document, "    get_request_json,\n", ""),
            ("nested rebinding", document, "\nfrom common import settings\n",
             "\nfrom common import settings\nif settings:\n    from api.lab import UpdateDocumentReq\n"),
            ("helper rebound", document, "\nfrom common import settings\n",
             "\nfrom common import settings\n_normalize_legacy_raptor_config = dict\n"),
            ("helper imported", document, "\ndef _normalize_legacy_raptor_config(",
             "\nfrom api.lab import _normalize_legacy_raptor_config\ndef _vendored_normalize_legacy_raptor_config("),
            ("global in a function", utils, "\nasync def get_request_json():\n",
             "\ndef _swap():\n    global _coerce_request_data\n\nasync def get_request_json():\n"),
            ("request re-pointed", utils, "    request,\n    has_app_context,\n", "    has_app_context,\n"),
        )
        for label, rel, old, new in edits:
            with self.subTest(label), tempfile.TemporaryDirectory() as scratch:
                vendor = self.scratch_vendor(scratch, set(cv.ROUTE_BINDINGS))
                text = (vendor / rel).read_text()
                self.assertEqual(text.count(old), 1, label)
                (vendor / rel).write_text(text.replace(old, new))
                with self.assertRaises(BoundaryError) as caught:
                    cv.check_routes(vendor)
                self.assertEqual(str(caught.exception), "route_drift")

    def test_a_decorated_helper_is_drift(self):
        """The digest starts at the first decorator: a re-vendor that decorates a pinned helper is drift (the worker
        would otherwise run the undecorated function)."""
        for name, (rel, digest) in cv.EXTRACTED.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as scratch:
                vendor = self.scratch_vendor(scratch, [rel])
                text = (vendor / rel).read_text()
                head = next(prefix + name + "(" for prefix in ("async def ", "def ")
                            if text.count("\n" + prefix + name + "(") == 1)
                (vendor / rel).write_text(text.replace("\n" + head, "\n@staticmethod\n" + head))
                with self.assertRaises(BoundaryError) as caught:
                    cv.extract(vendor, name, rel, digest)
                self.assertEqual(str(caught.exception), "extract_drift")


class WorkerProcess:
    """The worker as a child process, driven by frames."""

    def __init__(self, launcher=None):
        args = ["-c", launcher] if launcher else [str(HERE / "canonical_validate.py")]
        self.process = subprocess.Popen([sys.executable, "-B", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, cwd=str(HERE),
                                        env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
        self.out = self.process.stdout.fileno()

    def send(self, value):
        self.process.stdin.write(cq.encode_frame(value))
        self.process.stdin.flush()

    def _read(self, size, deadline):
        data = b""
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.out], [], [], remaining)[0]:
                raise TimeoutError("no frame from the worker")
            chunk = os.read(self.out, size - len(data))
            if not chunk:
                raise EOFError("worker closed its output")
            data += chunk
        return data

    def recv(self, timeout=120):
        deadline = time.monotonic() + timeout
        size = int.from_bytes(self._read(4, deadline), "big")
        return json.loads(self._read(size, deadline))

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        stderr = self.process.stderr.read().decode(errors="replace")
        self.process.stdout.close()
        self.process.stderr.close()
        return self.process.returncode, stderr


@unittest.skipUnless(LAB_RUNTIME, "the validator imports the vendored fork only in the lab runtime")
class ValidateWorkerTests(unittest.TestCase):
    """One long-lived worker for the class: every test is also a reuse test of the same process."""
    worker: WorkerProcess
    ready: dict

    @classmethod
    def setUpClass(cls):
        cls.worker = WorkerProcess()
        cls.worker.send({"type": "start"})
        cls.ready = cls.worker.recv(timeout=300)
        cls.seq = 0

    @classmethod
    def tearDownClass(cls):
        cls.code, cls.stderr = cls.worker.close()

    def ask(self, kind, body, content_type=JSON, path=None):
        type(self).seq += 1
        request_id = "v-%d" % self.seq
        self.worker.send(frame(kind, body, content_type, path, request_id))
        answer = self.worker.recv()
        self.assertEqual((answer.pop("type"), answer.pop("request_id")), ("result", request_id))
        return answer

    def message(self, kind, body, stage, message, **kw):
        self.assertEqual(self.ask(kind, body, **kw), {"kind": kind, "ok": False, "stage": stage, "message": message})

    def error(self, kind, body, error_type, **kw):
        answer = self.ask(kind, body, **kw)
        self.assertEqual((answer["ok"], set(answer)), (False, {"kind", "ok", "error"}), answer)
        self.assertEqual(answer["error"]["type"], error_type, answer)
        return answer["error"]

    # ---------------------------------------------------------------- ready, versions (F25)
    def test_ready_frame(self):
        ready = self.ready
        self.assertEqual((ready["type"], ready["protocol"]), ("ready", "fork-validate.v1"))
        provenance = ready["provenance"]
        manifest = json.loads((HERE / "manifest.json").read_bytes())
        self.assertEqual(provenance["fork_commit"], manifest["source_head"])
        self.assertEqual(provenance["versions"], dict(pydantic="2.12.5", pydantic_core="2.41.5", quart="0.20.0",
                                                      werkzeug="3.1.8"))
        self.assertEqual(provenance["extracted"], {name: digest for name, (_, digest) in cv.EXTRACTED.items()})
        self.assertGreater(ready["rss_bytes"], 0)
        self.assertEqual(ready["executed"], [])

    # ---------------------------------------------------------------- dataset create (full dump)
    def test_create_full_dump_with_aliases_and_defaults(self):
        answer = self.ask("dataset_create", {"name": " ds ", "chunk_method": "book", "embedding_model": " m@p ",
                                             "parser_config": {"chunk_token_num": 256}})
        self.assertTrue(answer["ok"], answer)
        dump = answer["dump"]
        self.assertEqual((dump["name"], dump["parser_id"], dump["embd_id"], dump["permission"]), ("ds", "book", "m@p", "me"))
        self.assertNotIn("chunk_method", dump)
        self.assertNotIn("language", dump)  # exclude_if None
        self.assertNotIn("ext", dump)
        self.assertEqual(answer["ext"], {})
        # exclude_unset=False: every ParserConfig default is filled.
        self.assertEqual((dump["parser_config"]["chunk_token_num"], dump["parser_config"]["vision_topk"],
                          dump["parser_config"]["raptor"]["max_token"]), (256, 20, 256))
        self.assertEqual(self.ask("dataset_create", {"name": "x"})["dump"]["parser_id"], "naive")

    def test_strict_types_see_the_raw_bytes(self):
        """F9: the raw body is decoded in Python, so 512.0 is a float the strict model refuses."""
        self.message("dataset_create", b'{"name": "x", "parser_config": {"chunk_token_num": 512.0}}', "request",
                     "Field: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <512.0>")
        self.message("dataset_create", b'{"name": "x", "parser_config": {"vision_topk": "20"}}', "request",
                     "Field: <parser_config.vision_topk> - Message: <Input should be a valid integer> - Value: <20>")
        # A float field takes an int as a float (strict mode admits int for float).
        answer = self.ask("dataset_update", b'{"parser_config": {"vision_score_threshold": 1}}')
        self.assertEqual(answer["dump"], {"parser_config": {"vision_score_threshold": 1.0}})

    # ---------------------------------------------------------------- dataset update (partial, path id)
    def test_update_partial_dump(self):
        self.assertEqual(self.ask("dataset_update", {"parser_config": {"chunk_token_num": 128}, "pagerank": 3}),
                         {"kind": "dataset_update", "ok": True, "ext": {},
                          "dump": {"parser_config": {"chunk_token_num": 128}, "pagerank": 3}})
        self.assertEqual(self.ask("dataset_update", {})["dump"], {})

    def test_update_partial_model_validator_mirrored(self):
        """F-SET-3: the vision-selection validator runs on the partial config, as the fork's does."""
        self.message("dataset_update", {"parser_config": {"enable_vision_rag": True}}, "request", VISION_MESSAGE)

    def test_update_path_id(self):
        """F8: the path id is injected over the body's, validated, and stripped from the dump."""
        self.assertEqual(self.ask("dataset_update", {"name": "n", "dataset_id": "not-an-id"})["dump"], {"name": "n"})
        self.message("dataset_update", {"name": "n"}, "request",
                     "Field: <dataset_id> - Message: <Invalid UUID format> - Value: <bad>",
                     path={"dataset_id": "bad"})
        dashed = "01234567-89ab-11ef-8123-456789abcdef"
        self.assertTrue(self.ask("dataset_update", {"name": "n"}, path={"dataset_id": dashed})["ok"])

    # ---------------------------------------------------------------- the body as the fork decodes it
    def test_body_decoding(self):
        self.message("dataset_create", {"name": "x"}, "request",
                     "Unsupported content type: Expected application/json, got text/plain", content_type="text/plain")
        self.message("dataset_create", {"name": "x"}, "request",
                     "Unsupported content type: Expected application/json, got None", content_type=None)
        # The frame's content type is the Latin-1 decoding of the raw header bytes, as quart's ASGI layer decodes
        # them (review_f_b_fix.md finding 2): the fork's message echoes that text.
        for raw, seen in ((b"text/pl\xc3\xa9", "text/plÃ©"), (b"text/pl\xe9", "text/plé")):
            self.assertEqual(raw.decode("latin-1"), seen)
            self.message("dataset_create", {"name": "x"}, "request",
                         "Unsupported content type: Expected application/json, got " + seen, content_type=seen)
        self.assertTrue(self.ask("dataset_create", {"name": "x"}, content_type="Application/JSON; charset=utf-8")["ok"])
        self.message("dataset_create", b"{bad", "request",
                     "Malformed JSON syntax: Missing commas/brackets or invalid encoding")
        self.message("dataset_create", b"[1]", "request", "Invalid request payload: expected object, got list")
        # `get_json() or {}`: a null body validates as {}.
        self.message("dataset_create", b"null", "request", "Field: <name> - Message: <Field required> - Value: <{}>")
        self.assertEqual(self.ask("dataset_update", b"[]")["dump"], {})
        # Duplicate keys: the last wins (json.loads).
        self.assertEqual(self.ask("dataset_update", b'{"pagerank": 101, "pagerank": 2}')["dump"], {"pagerank": 2})

    def test_exceptions_the_route_does_not_catch(self):
        """Reach the fork's app error handler (code 100, repr): answered as error frames."""
        error = self.error("dataset_create", b"\xff{", "builtins.UnicodeDecodeError")
        self.assertEqual((error["code"], error["repr"]),
                         (None, "UnicodeDecodeError('utf-8', b'\\xff{', 0, 1, 'invalid start byte')"))
        self.error("dataset_update", b"[" * 100000, "builtins.RecursionError")

    def test_non_finite_number_is_a_boundary(self):
        """json.loads admits NaN; a result carrying it cannot cross a JSON frame: refused by name."""
        self.assertEqual(self.ask("dataset_update", b'{"connectors": [{"a": NaN}]}'),
                         {"kind": "dataset_update", "ok": False, "boundary": "output_nonfinite"})
        # A message naming the value is plain text.
        self.message("dataset_update", b'{"pagerank": NaN}', "request",
                     "Field: <pagerank> - Message: <Input should be a valid integer> - Value: <nan>")
        # The document answer echoes the whole body: a NaN in a key the fork ignores refuses the PATCH too (the
        # recorded lab limit, VALIDATE.md).
        self.assertEqual(self.ask("document_update", b'{"x": NaN, "name": "a.pdf"}'),
                         {"kind": "document_update", "ok": False, "boundary": "output_nonfinite"})

    def test_lone_surrogate_is_a_boundary(self):
        """json.loads admits a lone surrogate ("\\ud800"); UTF-8 cannot carry it, so an answer holding it is refused
        as output_encoding (review_f_b_fix.md finding 1). The frame() helper's json.dumps escapes it in the body."""
        surrogate = "\ud800"
        for kind, body in (("document_update", {"x": surrogate, "name": "a.pdf"}),  # a key the fork ignores
                           ("dataset_create", {"name": surrogate}),
                           ("dataset_create", {"name": "x", "description": surrogate}),
                           # the fork's message echoes the over-long value
                           ("dataset_create", {"name": "x", "language": surrogate + "a" * 40})):
            with self.subTest(kind=kind, body=sorted(body)):
                self.assertEqual(self.ask(kind, body), {"kind": kind, "ok": False, "boundary": "output_encoding"})
        # The same message with an encodable character is the fork's message.
        answer = self.ask("dataset_create", {"name": "x", "language": "é" + "a" * 40})
        self.assertEqual((answer["ok"], answer["stage"]), (False, "request"), answer)
        self.assertIn("é" + "a" * 40, answer["message"])

    def test_request_frame_failure_is_a_boundary(self):
        self.assertEqual(self.ask("dataset_update", {}, path={}),
                         {"kind": None, "ok": False, "boundary": "envelope_fields"})

    # ---------------------------------------------------------------- top-level ext (F-SET-8 lab rule)
    def test_ext_admitted_keys_are_validated(self):
        answer = self.ask("dataset_create", {"name": "x", "ext": {"description": "d", "name": " y "}})
        self.assertEqual((answer["ok"], answer["ext"]), (True, {"description": "d", "name": "y"}))
        self.assertEqual(answer["dump"]["description"], None)
        self.message("dataset_update", {"ext": {"language": "x" * 33}}, "ext",
                     "Field: <language> - Message: <String should have at most 32 characters> - Value: <%s>" % ("x" * 33))
        self.message("dataset_update", {"ext": {"pagerank": 1000}}, "ext",
                     "Field: <pagerank> - Message: <Input should be less than or equal to 100> - Value: <1000>")
        answer = self.ask("dataset_update", {"ext": {"language": "German", "parser_config": {"chunk_token_num": 64}}})
        self.assertEqual((answer["dump"], answer["ext"]),
                         ({}, {"language": "German", "parser_config": {"chunk_token_num": 64}}))

    def test_ext_collision_keeps_both_values_for_the_ext_wins_rule(self):
        answer = self.ask("dataset_update", {"description": "body", "ext": {"description": "ext"}})
        self.assertEqual((answer["dump"], answer["ext"]), ({"description": "body"}, {"description": "ext"}))

    def test_ext_refused_keys(self):
        for key, reason in (("ext", "reserved_field"), ("dataset_id", "reserved_field"),
                            ("chunk_method", "reserved_field"), ("embedding_model", "reserved_field"),
                            ("auto_metadata_config", "reserved_field"), ("parser_id", "unknown_field"),
                            ("embd_id", "unknown_field"), ("tenant_id", "unknown_field"),
                            ("chunk_num", "unknown_field")):
            for kind in ("dataset_create", "dataset_update"):
                # CreateDatasetReq has no dataset_id
                why = "unknown_field" if key == "dataset_id" and kind == "dataset_create" else reason
                with self.subTest(key=key, kind=kind):
                    self.assertEqual(self.ask(kind, {"name": "x", "ext": {"description": "d", key: "v"}}),
                                     {"kind": kind, "ok": False, "stage": "ext", "refused_key": key, "reason": why})

    def test_fork_validation_comes_before_the_ext_rule(self):
        self.message("dataset_create", {"ext": {"tenant_id": "t"}}, "request",
                     "Field: <name> - Message: <Field required> - Value: <{'ext': {'tenant_id': 't'}}>")

    # ---------------------------------------------------------------- document PATCH
    def test_document_body_and_model(self):
        body = {"chunk_count": 5, "progress": 1, "enabled": 0, "meta_fields": {"k": ["a", 1]},
                "parser_config": {"ext": {"a": 1}, "raptor": {"threshold": 0.2}},
                "parser_config_reset_keys": ["artifact_enrichment_enabled"], "unknown": True}
        answer = self.ask("document_update", body)
        expected_body = copy.deepcopy(body)
        expected_body["parser_config"]["raptor"] = {"clustering_threshold": 0.2}
        self.assertEqual(answer, {"kind": "document_update", "ok": True, "body": expected_body, "model": {
            "name": None, "chunk_method": None, "pipeline_id": None, "enabled": 0, "chunk_count": 5, "token_count": None,
            "progress": 1.0, "meta_fields": {"k": ["a", 1]},
            "parser_config_reset_keys": ["artifact_enrichment_enabled"], "parser_config": {"ext": {"a": 1}}}})
        self.assertEqual(self.ask("document_update", {"name": "a.pdf"})["model"]["parser_config"], None)
        self.assertEqual(self.ask("document_update", {"parser_config": {}})["model"]["parser_config"], {"ext": {}})

    def test_document_messages(self):
        self.message("document_update", {"name": None, "chunk_method": "x"}, "name",
                     "Field: <name> - Message: <Input should be a valid string> - Value: <None>")
        self.message("document_update", {"chunk_method": "resume"}, "model",
                     "Field: <chunk_method> - Message: <`chunk_method` resume doesn't exist> - Value: <resume>")
        self.message("document_update", {"parser_config": {"chunk_token_num": 8.0}}, "model",
                     "Field: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <8.0>")

    def test_document_body_decoding(self):
        self.assertEqual(self.ask("document_update", b"", content_type=None)["body"], {})
        self.assertEqual(self.ask("document_update", b"name=a", content_type="application/x-www-form-urlencoded")["body"],
                         {"name": "a"})
        self.message("document_update", b"enabled=1", "model",
                     "Field: <enabled> - Message: <Input should be a valid integer> - Value: <1>",
                     content_type="application/x-www-form-urlencoded")
        self.assertEqual(self.error("document_update", b'"s"', "builtins.AttributeError")["str"],
                         "'str' object has no attribute 'get'")
        self.assertEqual(self.error("document_update", b"[1]", "builtins.TypeError")["str"], "JSON payload must be an object.")
        self.assertEqual(self.error("document_update", b"hello", "builtins.TypeError", content_type="text/plain")["str"],
                         "Request body is not a valid form payload.")
        error = self.error("document_update", b"{bad", "werkzeug.exceptions.BadRequest")
        self.assertEqual((error["code"], error["repr"]), (400, "<BadRequest '400: Bad Request'>"))

    def test_document_form_limits_are_the_forks(self):
        """The fork app's Quart limits (MAX_FORM_PARTS 1000, MAX_FORM_MEMORY_SIZE 500 000): over them the form parser
        raises the 413 the app error handler answers, before any model message."""
        form = "application/x-www-form-urlencoded"
        fields = "&".join("k%d=v" % i for i in range(1000)).encode()
        self.assertEqual(len(self.ask("document_update", fields, content_type=form)["body"]), 1000)
        error = self.error("document_update", fields + b"&k=v", TOO_LARGE[0], content_type=form)
        self.assertEqual((error["code"], error["repr"]), TOO_LARGE[1:])

        def multipart(name, value):
            return (b'--X\r\nContent-Disposition: form-data; name="' + name + b'"\r\n\r\n' + value + b"\r\n--X--\r\n")
        parts = "multipart/form-data; boundary=X"
        self.assertEqual(self.ask("document_update", multipart(b"name", b"a.pdf"), content_type=parts)["body"],
                         {"name": "a.pdf"})
        for name in (b"note", b"name"):
            with self.subTest(name=name):
                error = self.error("document_update", multipart(name, b"a" * 600000), TOO_LARGE[0], content_type=parts)
                self.assertEqual((error["code"], error["repr"]), TOO_LARGE[1:])

    def test_document_normaliser_equals_the_golden(self):
        compared = 0
        for case in golden()["helpers"]["_normalize_legacy_raptor_config"]["cases"]:
            answer = self.ask("document_update", case["input"]["req"])
            if answer["ok"]:
                with self.subTest(case=case["name"]):
                    self.assertEqual(answer["body"], case["output"])
                compared += 1
        self.assertGreaterEqual(compared, 5)

    # ---------------------------------------------------------------- the F-a golden's route-path cases
    def test_golden_validated_flags(self):
        """`validated: false` marks exactly the golden route inputs the fork's request models refuse; through the
        worker they are the answers with the fork's own message (stage request/model). Every other case is answered
        `ok` (the document body is the golden input after the normaliser), except the three the lab's `ext` rule
        refuses by name."""
        checked, refused_by_ext = 0, set()
        for helper in DOCUMENT_REQUEST_HELPERS + DATASET_REQUEST_HELPERS:
            for case in golden()["helpers"][helper]["cases"]:
                req = copy.deepcopy(case["input"]["req"])
                if helper in DOCUMENT_REQUEST_HELPERS:
                    kind, stage = "document_update", "model"
                else:  # the dump's aliases back to field names
                    req = {{"parser_id": "chunk_method", "embd_id": "embedding_model"}.get(k, k): v for k, v in req.items()}
                    kind, stage = "dataset_update", "request"
                answer = self.ask(kind, req)
                with self.subTest(helper=helper, case=case["name"]):
                    if not case.get("validated", True):
                        self.assertEqual((set(answer), answer["ok"], answer["stage"]),
                                         ({"kind", "ok", "stage", "message"}, False, stage), answer)
                    elif helper == EXT_HELPER and case["name"] in EXT_REFUSALS:
                        key, reason = EXT_REFUSALS[case["name"]]
                        self.assertEqual(answer, {"kind": kind, "ok": False, "stage": "ext", "refused_key": key,
                                                  "reason": reason})
                        refused_by_ext.add(case["name"])
                    else:
                        self.assertIs(answer["ok"], True, answer)
                        if kind == "document_update":
                            normalised = copy.deepcopy(req)
                            self.normalise(normalised)
                            self.assertEqual(answer["body"], normalised)
                checked += 1
        self.assertGreater(checked, 200)
        self.assertEqual(refused_by_ext, set(EXT_REFUSALS))

    @staticmethod
    def normalise(req):
        namespace = {"logging": __import__("logging")}
        rel, digest = cv.EXTRACTED["_normalize_legacy_raptor_config"]
        exec(cv.extract(HERE / "vendor", "_normalize_legacy_raptor_config", rel, digest), namespace)
        namespace["_normalize_legacy_raptor_config"](req)


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class ProtocolTests(unittest.TestCase):
    def test_invalid_start_frame_is_fatal(self):
        worker = WorkerProcess()
        worker.send({"type": "start", "settings": {}})
        self.assertEqual(worker.recv(timeout=60), {"type": "fatal", "code": "envelope_fields"})
        self.assertEqual(worker.close(), (1, "canonical-validate: envelope_fields\n"))

    def test_protocol_error_after_ready_ends_the_worker_and_eof_is_clean(self):
        worker = WorkerProcess()
        worker.send({"type": "start"})
        self.assertEqual(worker.recv(timeout=300)["type"], "ready")
        worker.send({"type": "retrieve", "request_id": "r-1"})
        self.assertEqual(worker.recv(), {"type": "fatal", "code": "frame_type"})
        code, stderr = worker.close()
        self.assertEqual(code, 1)
        self.assertRegex(stderr, r"\Acanonical-validate: ready import_seconds=[0-9.]+ rss_mib=[0-9]+ max_rss_mib=[0-9]+\n"
                                 r"canonical-validate: frame_type\n\Z")
        worker = WorkerProcess()
        worker.send({"type": "start"})
        self.assertEqual(worker.recv(timeout=300)["type"], "ready")
        self.assertEqual(worker.close()[0], 0)

    def test_other_dependency_versions_refuse_to_start(self):
        for name, version in (("pydantic", "2.12.4"), ("werkzeug", "3.1.7")):
            with self.subTest(name):
                launcher = ("import sys; sys.path.insert(0, '/sidecar'); import canonical_validate as cv; "
                            "cv.PRODUCTION_VERSIONS = dict(cv.PRODUCTION_VERSIONS, %s='%s'); raise SystemExit(cv.main())"
                            % (name, version))
                worker = WorkerProcess(launcher)
                worker.send({"type": "start"})
                self.assertEqual(worker.recv(timeout=300), {"type": "fatal", "code": "dependency_versions"})
                self.assertEqual(worker.close(), (1, "canonical-validate: dependency_versions\n"))

    def test_isolation_of_validate_mode(self):
        script = r"""
import os, resource, signal, socket, sys
sys.path.insert(0, "/sidecar")
import canonical as c, canonical_bootstrap as b
cpu = resource.getrlimit(resource.RLIMIT_CPU)
b.arm_input_deadline()
b.isolate("validate")
assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0), signal.getitimer(signal.ITIMER_REAL)
assert resource.getrlimit(resource.RLIMIT_CPU) == cpu, resource.getrlimit(resource.RLIMIT_CPU)
assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
assert os.environ["OMP_NUM_THREADS"] == "2" and "PYTHONHASHSEED" not in os.environ, dict(os.environ)
assert open("/proc/self/oom_score_adj").read().strip() == "1000"
try:
    socket.create_connection(("127.0.0.1", 9), timeout=1)
    raise SystemExit("socket admitted")
except c.SideEffectDenied:
    pass
for path in ("/run/secrets/rerank-model-api-key", "/etc/passwd"):
    try:
        open(path).close()
        raise SystemExit("read admitted: " + path)
    except c.SideEffectDenied as error:
        assert str(error) == "file_read_denied", str(error)
"""
        done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, timeout=120, cwd=str(HERE),
                              env={"PATH": "/usr/bin:/bin", "PYTHONHASHSEED": "0"})
        self.assertEqual(done.returncode, 0, done.stderr.decode()[-2000:])


if __name__ == "__main__":
    unittest.main()
