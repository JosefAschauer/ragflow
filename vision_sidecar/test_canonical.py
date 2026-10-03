"""Offline boundary units. Fake build_chunks is used ONLY in these tests."""
import asyncio
import base64
import copy
import io
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as bootstrap


def fixture() -> dict[str, Any]:
    binary = b"%PDF-unit-boundary-only"
    return dict(schema=c.SCHEMA, request_id="unit-1", profile=c.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation="1"),
                source=dict(name="unit.pdf", sha256=c.sha256(binary), bytes_b64=base64.b64encode(binary).decode()),
                task=dict(id="task", tenant_id="tenant", kb_id="kb", doc_id="doc", name="unit.pdf",
                          size=len(binary), parser_id="naive", parser_config={"layout_recognize": "DeepDOC"},
                          kb_parser_config={}, from_page=0, to_page=100, language="English", location="unit", pagerank=0))


def read(request):
    return c.read_request(io.BytesIO(json.dumps(request).encode()))


class BoundaryTests(unittest.TestCase):
    def test_valid_request_keeps_complete_settings(self):
        request = fixture()
        request["task"]["parser_config"].update(enable_vision_rag=True, vision_search_stages=2,
                                               custom_nested={"number": 9007199254740993})
        actual, binary = read(request)
        self.assertEqual(actual, request)
        self.assertTrue(binary.startswith(b"%PDF"))

    def test_invalid_requests(self):
        mutations = [lambda r: r.update(extra=True), lambda r: r.update(schema="future"),
                     lambda r: r.update(profile="wrong"), lambda r: r.update(request_id=""),
                     lambda r: r["scope"].update(extra="bad"),
                     lambda r: r["task"].update(doc_id="foreign"),
                     lambda r: r["task"].update(generation="wrong"),
                     lambda r: r["task"].update(size=True),
                     lambda r: r["task"].update(to_page=0),
                     lambda r: r["task"].update(parser_id="picture"),
                     lambda r: r["task"]["parser_config"].update(layout_recognize="Docling"),
                     lambda r: r["task"]["parser_config"].update(auto_keywords=1),
                     lambda r: r["task"]["kb_parser_config"].update(tag_kb_ids=["other"]),
                     lambda r: r["source"].update(name="../unit.pdf"),
                     lambda r: r["source"].update(sha256="0" * 64),
                     lambda r: r["source"].update(bytes_b64="!!!")]
        for mutate in mutations:
            request = fixture()
            mutate(request)
            with self.subTest(request=request), self.assertRaises(c.BoundaryError):
                read(request)

    def test_duplicate_nonfinite_and_multiple_json(self):
        for blob in (b'{"schema":1,"schema":2}', b'{"task":{"a":1,"a":2}}',
                     b'{"n":NaN}', b'{"n":Infinity}', b'{"n":1e999}', b'{} {}', b'\xff'):
            with self.subTest(blob=blob), self.assertRaises(c.BoundaryError):
                c.read_request(io.BytesIO(blob))

    def test_input_and_depth_bounds(self):
        with patch.object(c, "MAX_INPUT", 3), self.assertRaises(c.BoundaryError):
            c.read_request(io.BytesIO(b"1234"))
        tree = []
        for _ in range(c.MAX_DEPTH + 2):
            tree = [tree]
        with self.assertRaises(c.BoundaryError):
            c.finite_tree(tree)

    def test_captured_actual_bytes_conflicts_and_scope(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        put = dict(bucket="kb", fnm="chunk", binary=b"actual-encoded-image", tenant_id="tenant")
        self.assertTrue(capture.put(**put))
        self.assertTrue(capture.put(**put))
        row = capture.result()[0]
        self.assertEqual(base64.b64decode(str(row["bytes_b64"])), put["binary"])
        self.assertEqual(row["sha256"], c.sha256(put["binary"]))
        self.assertEqual(row["size"], len(put["binary"]))
        for changes in (dict(binary=b"conflict"), dict(bucket="foreign"), dict(tenant_id="foreign")):
            with self.assertRaises(c.SideEffectDenied):
                capture.put(**(put | changes))
        with patch.object(c, "MAX_OBJECT_BYTES", 1), self.assertRaises(c.SideEffectDenied):
            capture.put(**(put | {"fnm": "new"}))
        with self.assertRaises(c.SideEffectDenied):
            capture.get("other", "source")

    def test_complete_chunks_are_preserved_with_fork_timestamps(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        capture.put(bucket="kb", fnm="chunk", binary=b"image", tenant_id="tenant")
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", img_id="kb-chunk",
                     content_with_weight="a\n\u0000b", position_int=[[1, 2, 3, 4, 5]],
                     create_time="2026-10-02 01:02:03", create_timestamp_flt=1790902923.5,
                     custom=9007199254740993, source_blocks_json='[{"exact":true}]')
        original = copy.deepcopy(chunk)
        result = json.loads(c.serialize_result(request, [chunk], capture, {"fork_commit": "unit", "manifest_sha256": "unit"}))
        self.assertEqual(result["chunks"], [original])
        self.assertEqual(chunk, original)
        self.assertNotIn("display_img_id", result["chunks"][0])

    def test_invalid_result_and_output_bounds(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        for chunks in ([chunk, chunk], [chunk | {"doc_id": "foreign"}],
                       [chunk | {"display_img_id": "kb-missing"}], [chunk | {"n": float("nan")}],
                       [chunk | {"tenant_id": "foreign"}]):
            with self.assertRaises(c.BoundaryError):
                c.serialize_result(request, chunks, capture, {})
        with patch.object(c, "MAX_OUTPUT", 4), self.assertRaises(c.BoundaryError):
            c.serialize_result(request, [chunk], capture, {})

    def test_required_content_preserves_optional_absence(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb")
        for invalid in (chunk, chunk | {"content_with_weight": None},
                        chunk | {"content_with_weight": 3}, chunk | {"content_with_weight": []}):
            with self.subTest(chunk=invalid), self.assertRaisesRegex(c.BoundaryError, "chunk_content"):
                c.serialize_result(request, [invalid], capture, {})
        for content in ("", "text"):
            original = chunk | {"content_with_weight": content}
            result = json.loads(c.serialize_result(request, [original], capture, {}))
            self.assertEqual(result["chunks"], [original])
            self.assertEqual(set(result["chunks"][0]), set(original))

    def test_metadata_capture_records_one_scoped_delta(self):
        request, _ = read(fixture())
        metadata = c.MetadataCapture(request)
        outline = [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]
        # The fork's outline write: lock, read, update_metadata_to, update.
        with metadata.document_metadata_lock("doc") as handle:
            self.assertTrue(handle)
            self.assertEqual(metadata.get_document_metadata("doc"), {})
            self.assertTrue(metadata.update_document_metadata("doc", {"outline": outline}))
        outline.append({"title": "mutated"})
        self.assertEqual(metadata.delta, {"outline": [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]})
        for call in (lambda: metadata.update_document_metadata("doc", {"outline": []}),
                     lambda: metadata.get_document_metadata("foreign"),
                     lambda: metadata.document_metadata_lock("foreign").__enter__(),
                     lambda: metadata.merge_extracted_metadata("doc", {}, {}),
                     lambda: metadata.delete_document_metadata("doc", "kb")):
            with self.assertRaises(c.SideEffectDenied):
                call()
        with self.assertRaises(c.SideEffectDenied):
            c.MetadataCapture(request).update_document_metadata("doc", "outline")

    def test_progress_accepts_fork_task_context_binding(self):
        # TaskContext binds partial(progress, task_id, from_page, to_page).
        c.progress("task", 0, 100, 0.1, "Start to parse.")
        c.progress("task", 0, 100, prog=None, msg="ok")
        with self.assertRaises(c.SideEffectDenied):
            c.progress("task", 0, 100, -1, "failed")

    def test_result_carries_metadata_delta_and_rejects_delimiter_children(self):
        request, binary = read(fixture())
        capture = c.ObjectCapture(request, binary)
        chunk = dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="text")
        delta = {"outline": [{"title": "Intro", "depth": 0, "page": 1, "ord": 0}]}
        result = json.loads(c.serialize_result(request, [chunk], capture, {}, delta))
        self.assertEqual(result["document_metadata"], delta)
        self.assertNotIn("document_metadata", json.loads(c.serialize_result(request, [chunk], capture, {})))
        with self.assertRaisesRegex(c.BoundaryError, "document_metadata"):
            c.serialize_result(request, [chunk], capture, {}, ["outline"])
        for key in ("mom", "mom_with_weight"):
            with self.subTest(key=key), self.assertRaisesRegex(c.BoundaryError, "delimiter_child"):
                c.serialize_result(request, [chunk | {key: "parent"}], capture, {})

    def test_fake_build_only_unit_contract(self):
        request, binary = read(fixture())
        async def fake_build(source):
            self.assertEqual(source, binary)
            return [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")]
        with patch.object(sys, "path", [str(Path(c.__file__).parent / "vendor"), *sys.path]), \
                patch.object(bootstrap, "load_chunk_service", return_value=(fake_build, {})):
            result = json.loads(asyncio.run(c.compute(request, binary)))
        self.assertEqual(result["chunks"][0]["content_with_weight"], "unit")

    def test_original_recording_context_restored_after_build_success_and_failure(self):
        script = """
import asyncio, json, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical, canonical_bootstrap
from rag.svr.task_executor_refactor import recording_context as recording
assert Path(recording.__file__).resolve() == Path(sys.argv[1]) / 'vendor/rag/svr/task_executor_refactor/recording_context.py'
request, binary = canonical.read_request(sys.stdin.buffer)
def assert_unset():
    try:
        recording.get_recording_context()
    except RuntimeError as error:
        assert str(error) == 'no context'
    else:
        raise AssertionError('recording context leaked')
async def check(fail, prior):
    async def fake_build(source):
        context = recording.get_recording_context()
        assert isinstance(context, recording.NullRecordingContext)
        assert context is not prior
        context.record('chunks', ['unit'])
        assert context.get('chunks') is None
        await asyncio.sleep(0)
        assert recording.get_recording_context() is context
        if fail:
            raise RuntimeError('unit build failed')
        return [dict(id='chunk', doc_id='doc', kb_id='kb', content_with_weight='unit')]
    canonical_bootstrap.load_chunk_service = lambda *args: (fake_build, {})
    try:
        result = await canonical.compute(request, binary)
    except RuntimeError as error:
        assert fail and str(error) == 'unit build failed'
    else:
        assert not fail
        assert json.loads(result)['chunks'][0]['content_with_weight'] == 'unit'
    if prior is None:
        assert_unset()
    else:
        assert recording.get_recording_context() is prior
        assert prior.get('sentinel') == ['unchanged']
async def checks():
    assert_unset()
    for fail in (False, True):
        await check(fail, None)
        prior = recording.RecordingContext()
        prior.record('sentinel', ['unchanged'])
        with recording.recording_context_manager(prior):
            await check(fail, prior)
        assert_unset()
asyncio.run(checks())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_audit_denials_are_not_swallowed_by_exception_handlers(self):
        for event, args in (("socket.connect", ()), ("socket.bind", ()), ("socket.getaddrinfo", ()),
                            ("subprocess.Popen", ()), ("os.fork", ()),
                            ("open", ("/home/jo/rf/ragflow_p1/file", "r", 0)),
                            ("open", ("/sidecar/vendor/file", "w", 1)),
                            ("open", ("/lab-assets/conf/service_conf.yaml", "r", 0))):
            with self.subTest(event=event), self.assertRaises(c.SideEffectDenied):
                bootstrap.audit(event, args)

    def test_cli_fails_without_approved_runtime_and_empty_stdout(self):
        process = subprocess.run([sys.executable, "-B", str(Path(c.__file__))],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: isolated_python_required\n")

    def test_dependency_import_denial_class_and_other_guards(self):
        executor = object()
        warmed = []
        def initialize():
            self.assertTrue(bootstrap._dependency_import)
            with self.assertRaises(PermissionError):
                bootstrap.audit("subprocess.Popen", ())
            warmed.append(True)
        def importing(name):
            if name == "threadpoolctl":
                return SimpleNamespace(threadpool_info=initialize)
            self.assertEqual(name, "rag.svr.task_executor")
            for event in bootstrap._PROCESS_EVENTS:
                with self.subTest(event=event), self.assertRaises(PermissionError):
                    bootstrap.audit(event, ())
            for event, args in (("socket.connect", ()), ("socket.bind", ()),
                                ("socket.getaddrinfo", ()),
                                ("open", ("/sidecar/vendor/file", "w", 1)),
                                ("open", ("/lab-assets/conf/service_conf.yaml", "r", 0))):
                with self.subTest(event=event), self.assertRaises(c.SideEffectDenied):
                    bootstrap.audit(event, args)
            with self.assertRaises(c.SideEffectDenied):
                c.Closed().execute_sql("unit")
            return executor
        with patch.object(bootstrap.importlib, "import_module", side_effect=importing) as imported:
            self.assertIs(bootstrap._import_executor(), executor)
        self.assertEqual([call.args[0] for call in imported.call_args_list],
                         ["rag.svr.task_executor", "threadpoolctl"])
        self.assertEqual(warmed, [True])
        self.assertFalse(bootstrap._dependency_import)
        with self.assertRaises(c.SideEffectDenied):
            bootstrap.audit("subprocess.Popen", ())

    def test_dependency_import_exception_restores_strict_denial(self):
        def importing(name):
            bootstrap.audit("subprocess.Popen", ())
        with patch.object(bootstrap.importlib, "import_module", side_effect=importing):
            with self.assertRaises(PermissionError):
                bootstrap._import_executor()
        self.assertFalse(bootstrap._dependency_import)
        for event in bootstrap._PROCESS_EVENTS:
            with self.subTest(event=event), self.assertRaises(c.SideEffectDenied):
                bootstrap.audit(event, ())

    def test_native_initialization_exception_restores_strict_denial(self):
        def initialize():
            self.assertTrue(bootstrap._dependency_import)
            raise RuntimeError("native capability initialization failed")
        with patch.object(bootstrap.importlib, "import_module", side_effect=[
                object(), SimpleNamespace(threadpool_info=initialize)]):
            with self.assertRaisesRegex(RuntimeError, "native capability initialization failed"):
                bootstrap._import_executor()
        self.assertFalse(bootstrap._dependency_import)
        for event in bootstrap._PROCESS_EVENTS:
            with self.subTest(event=event), self.assertRaises(c.SideEffectDenied):
                bootstrap.audit(event, ())

    @unittest.skipUnless(importlib.util.find_spec("threadpoolctl") is not None,
                         "host threadpoolctl unavailable")
    def test_public_threadpool_info_initializes_before_strict_computation(self):
        script = """
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as bootstrap
attempts = []
def guarded(event, args):
    if event in bootstrap._PROCESS_EVENTS:
        attempts.append((event, bootstrap._dependency_import))
        bootstrap.audit(event, args)
sys.addaudithook(guarded)
real_import = bootstrap.importlib.import_module
executor = object()
def importing(name):
    if name == 'rag.svr.task_executor':
        return executor
    assert name == 'threadpoolctl'
    assert bootstrap._dependency_import
    return real_import(name)
with patch.object(bootstrap.importlib, 'import_module', side_effect=importing):
    assert bootstrap._import_executor() is executor
assert not bootstrap._dependency_import
import threadpoolctl
if sys.platform.startswith('linux'):
    assert threadpoolctl.ThreadpoolController._system_libraries.get('libc') is not None
    assert attempts, 'libc discovery did not exercise process denial'
before = len(attempts)
assert isinstance(threadpoolctl.threadpool_info(), list)
assert len(attempts) == before
assert all(in_phase for _, in_phase in attempts)
try:
    bootstrap.audit('subprocess.Popen', ())
except canonical.SideEffectDenied:
    pass
else:
    raise AssertionError('strict denial not restored')
"""
        process = subprocess.run([sys.executable, "-B", "-c", script,
                                  str(Path(c.__file__).parent)], capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_real_subprocess_is_denied_before_creation_and_stdlib_probes_fallback(self):
        # The child installs a real audit hook. Dependency initialization is a unit fake;
        # Popen and both stdlib capability probes run their actual host code.
        script = """
import ctypes.util, platform, subprocess, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as bootstrap
marker = Path(sys.argv[2])
attempts = []
def guarded(event, args):
    if event in bootstrap._PROCESS_EVENTS:
        attempts.append(event)
        bootstrap.audit(event, args)
sys.addaudithook(guarded)
def importing(name):
    if name == 'threadpoolctl':
        from types import SimpleNamespace
        return SimpleNamespace(threadpool_info=lambda: [])
    assert name == 'rag.svr.task_executor'
    try:
        subprocess.run([sys.executable, '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).touch()', str(marker)], check=True)
    except PermissionError:
        pass
    else:
        raise AssertionError('process creation allowed')
    assert not marker.exists()
    before = len(attempts)
    assert not platform._Processor.from_subprocess()
    assert ctypes.util._findSoname_ldconfig('c') is None
    assert len(attempts) == before + 2
    return object()
with patch.object(bootstrap.importlib, 'import_module', side_effect=importing):
    bootstrap._import_executor()
assert not bootstrap._dependency_import
try:
    subprocess.run([sys.executable, '-c', 'raise AssertionError("executed")'], check=True)
except canonical.SideEffectDenied:
    pass
else:
    raise AssertionError('strict denial not restored')
assert not marker.exists()
"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            process = subprocess.run([sys.executable, "-B", "-c", script,
                                      str(Path(c.__file__).parent), str(Path(tmp) / "executed")],
                                     capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_compute_cannot_swallow_subprocess_denial_after_import(self):
        script = """
import asyncio, subprocess, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical as c, canonical_bootstrap as bootstrap
request, binary = c.read_request(sys.stdin.buffer)
def guarded(event, args):
    if event in bootstrap._PROCESS_EVENTS:
        bootstrap.audit(event, args)
sys.addaudithook(guarded)
async def fake_build(source):
    try:
        subprocess.run([sys.executable, '-c', 'raise AssertionError("executed")'], check=True)
    except Exception:
        return [dict(id='chunk', doc_id='doc', kb_id='kb', content_with_weight='invalid-success')]
    raise AssertionError('subprocess denial did not abort build')
executor = SimpleNamespace(build_chunks=fake_build)
def load(request, capture, metadata, progress):
    return bootstrap._import_executor().build_chunks, {}
with patch.object(bootstrap.importlib, 'import_module', side_effect=[executor, SimpleNamespace(threadpool_info=lambda: [])]), patch.object(bootstrap, 'load_chunk_service', side_effect=load), patch.object(c, 'serialize_result') as serialize:
    try:
        asyncio.run(c.compute(request, binary))
    except c.SideEffectDenied:
        pass
    else:
        raise AssertionError('computation swallowed subprocess denial')
serialize.assert_not_called()
assert not bootstrap._dependency_import
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_pinned_runtime_stdlib_read_only(self):
        root = bootstrap.RUNTIME_STDLIB
        for path in (root / "copy.py", root / "__pycache__/copy.cpython-313.pyc",
                     root / "lib-dynload/_socket.cpython-313-x86_64-linux-gnu.so",
                     bootstrap.RUNTIME_ARCHIVE):
            with self.subTest(path=path):
                bootstrap.audit("open", (str(path), "r", os.O_RDONLY))
                bootstrap.audit("open", (os.fsencode(path), "rb", os.O_RDONLY))
                for mode, flags in (("w", os.O_WRONLY), ("r+", os.O_RDWR),
                                    (None, os.O_CREAT | os.O_WRONLY)):
                    with self.assertRaisesRegex(c.SideEffectDenied, "file_write_denied"):
                        bootstrap.audit("open", (str(path), mode, flags))
        for path in (root.parent / "libpython3.13.so", root / "../private",
                     root.parent / "python312.zip", root.parent / "python313.zip.private",
                     root.with_name("python3.130") / "copy.py",
                     str(root).replace("3.13.11-linux", "3.13.12-linux") + "/copy.py",
                     "/root/.ssh/id_rsa", "/root/.local/share/uv/python/private"):
            with self.subTest(path=path), self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (str(path), "r", os.O_RDONLY))

    def test_image_mime_registry_read_only(self):
        path = "/etc/mime.types"
        bootstrap.audit("open", (path, "r", os.O_RDONLY))
        bootstrap.audit("open", (os.fsencode(path), "rb", os.O_RDONLY))
        for mode, flags in (("w", os.O_WRONLY), ("r+", os.O_RDWR),
                            (None, os.O_CREAT | os.O_WRONLY)):
            with self.subTest(mode=mode), self.assertRaisesRegex(c.SideEffectDenied, "file_write_denied"):
                bootstrap.audit("open", (path, mode, flags))
        for neighbor in ("/etc", "/etc/mime.types.private", "/etc/mime.types.d/registry",
                         "/etc/passwd"):
            with self.subTest(path=neighbor), self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (neighbor, "r", os.O_RDONLY))

    def test_failure_diagnostic_has_only_class_and_module(self):
        try:
            raise ValueError("secret config /root/private document content")
        except ValueError as error:
            self.assertEqual(c.failure_code(error), "runtime_failure:ValueError:test_canonical")
        self.assertEqual(c.failure_code(c.SideEffectDenied("unsafe /path")), "boundary_failure")
        invalid = type("secret class", (Exception,), {})()
        self.assertEqual(c.failure_code(invalid), "runtime_failure:unknown:unknown")
        for module in ("private path/secret", "x" * 129):
            namespace = {"__name__": module}
            try:
                exec("raise RuntimeError('secret content')", namespace)
            except RuntimeError as error:
                self.assertEqual(c.failure_code(error), "runtime_failure:RuntimeError:unknown")

    def test_allowed_root_symlink_cannot_escape(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            link = Path(tmp) / "stdlib.py"
            link.symlink_to("/root/.ssh/id_rsa")
            with self.assertRaisesRegex(c.SideEffectDenied, "file_read_denied"):
                bootstrap.audit("open", (str(link), "r", os.O_RDONLY))

    def test_actual_config_loader_uses_local_override_and_lock(self):
        # Import the real small configuration module in a fresh process; no
        # fixture modules, parser imports or production configuration are used.
        script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
os.environ['RAGFLOW_CONFIG'] = sys.argv[2]
os.environ['RAG_PROJECT_BASE'] = sys.argv[3]
from common import config_utils as config
assert config.CONFIGS == {'mysql': {'name': 'canonical_isolated'}, 'redis': {}}
assert config.conf_realpath('service_conf.yaml') == sys.argv[2]
assert config.conf_realpath('local.service_conf.yaml') == str(Path(sys.argv[2]).with_name('local.service_conf.yaml'))
opened = []
def observe(event, args):
    if event == 'open' and isinstance(args[0], str):
        opened.append(args[0])
sys.addaudithook(observe)
config.update_config('housekeeping_unit', True)
assert config.read_config()['housekeeping_unit'] is True
assert str(Path(sys.argv[2]).with_name('.lock')) in opened
"""
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            config = Path(tmp) / "service_conf.yaml"
            config.write_text("mysql:\n  name: canonical_isolated\nredis: {}\n")
            process = subprocess.run([sys.executable, "-B", "-c", script,
                                      str(Path(c.__file__).parent / "vendor"), str(config),
                                      str(Path(tmp) / "absent_assets")],
                                     capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr.decode())
        self.assertEqual(process.stdout, b"")

    def test_cli_runtime_failure_diagnostic_unit_only(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def unavailable(*args):
    raise ImportError('secret-content-must-not-leak /private/path')
canonical_bootstrap.load_chunk_service = unavailable
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: runtime_failure:ImportError:__main__\n")

    def test_cli_sanitizes_import_failure_unit_only(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def unavailable(*args):
    raise ModuleNotFoundError('secret-content-must-not-leak', name='optional_module')
canonical_bootstrap.load_chunk_service = unavailable
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, b"")
        self.assertEqual(process.stderr, b"canonical: missing_dependency:optional_module\n")

    def test_cli_fake_build_unit_only_suppresses_native_logs(self):
        script = """
import os, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, str(Path(sys.argv[1]) / 'vendor'))
import canonical, canonical_bootstrap
canonical_bootstrap.isolate = lambda: None
def load(request, capture, metadata, progress):
    async def fake_build(source):
        print('private-fork-log')
        os.write(1, b'private-native-log')
        os.write(2, b'private-native-error')
        return [dict(id='chunk', doc_id='doc', kb_id='kb', content_with_weight='unit')]
    return fake_build, {}
canonical_bootstrap.load_chunk_service = load
raise SystemExit(canonical.main())
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 input=json.dumps(fixture()).encode(), capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stderr, b"")
        self.assertEqual(json.loads(process.stdout)["chunks"],
                         [dict(id="chunk", doc_id="doc", kb_id="kb", content_with_weight="unit")])


if __name__ == "__main__":
    unittest.main()
