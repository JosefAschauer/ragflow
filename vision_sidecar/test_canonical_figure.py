"""Figure description in parse mode (P-PARSERS T1 design sections 5.1, 7 and 9.5): the image slot's adapters and the
four error layers, in the lab runtime.

The E pins call the adapters in a child that loads the fork as parse mode does. The F and L pins run the real
`canonical.main()` in a child on a real fork-canonical.v2 request from stdin (LAUNCHER) with two stand-ins outside the
code under test: the layout parser's output (`rag.app.naive.Pdf`) and the provider (a local HTTP server in this
process, or a CV class whose call raises). The child exits by itself; the parent bounds it with a hard kill.
"""
import http.server
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import canonical as c
from test_canonical import IMAGE_REF, LAB_RUNTIME, fixture

HERE = str(Path(c.__file__).resolve().parent)
# The parent's bound on a launcher child (T1 design 7.3): a hung child cannot report its own hang.
BOUND = 120


class Provider:
    """An OpenAI-compatible /v1/chat/completions server on loopback. `answer(index, text)` returns (status, reply
    text) for the index-th request (0-based, arrival order) and the text parts of its messages; it may block."""

    def __init__(self, answer):
        self.answer = answer
        self.count = 0
        self.texts = []
        self.lock = threading.Lock()
        provider = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                texts = []
                for message in body.get("messages", []):
                    content = message.get("content")
                    parts = content if isinstance(content, list) else [{"type": "text", "text": content}]
                    texts.extend(part.get("text", "") for part in parts if isinstance(part, dict) and part.get("type") == "text")
                text = "\n".join(t for t in texts if isinstance(t, str))
                with provider.lock:
                    index = provider.count
                    provider.count += 1
                    provider.texts.append(text)
                status, reply = provider.answer(index, text)
                payload = (json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": body.get("model", ""),
                                       "choices": [{"index": 0, "message": {"role": "assistant", "content": reply},
                                                    "finish_reason": "stop"}],
                                       "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
                           if status == 200 else json.dumps({"error": {"message": reply, "type": "test"}})).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                self.wfile.flush()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}/v1"


def image_slot(base, **overrides):
    return dict(dict(ref=IMAGE_REF, llm_factory="OpenAI-API-Compatible", llm_name="vlm-x", model_type="vision",
                     api_base=base, max_tokens=8192, mode="stub"), **overrides)


def figure_request(config=None, unresolvable=False, img2txt_id=IMAGE_REF, context=16):
    """A DeepDOC parse request with the tenant default and the given slot (the stand-in Pdf supplies the layout)."""
    request = fixture()
    task = request["task"]
    task["type"] = "pdf"
    task["parser_config"] = {"layout_recognize": "DeepDOC", "image_context_size": context, "chunk_token_num": 128}
    if img2txt_id:
        task["img2txt_id"] = img2txt_id
    request["image_model_config"], request["image_model_unresolvable"] = config, unresolvable
    return request


# One figure per entry: its own page, a caption row, the text block above it (the context the fork's prompt carries
# when image_context_size > 0, long enough to fill it alone) and a filler block below it on the same page, so no
# figure's prompt reaches another page's marker.
FIGURES = [{"caption": "Figure alpha shows the meridian chart.",
            "context": "Alpha section explains the alpha chart in plain words for the reader, with one more clause."},
           {"caption": "Figure beta shows the pulse chart.",
            "context": "Beta section explains the beta chart in plain words for the reader, with one more clause."}]
FILLER = "Plain filler paragraph below the figure, without any marker words, long enough to fill a context."

LAUNCHER = r"""
import json, os, sys
ARGS = list(sys.argv)  # the fork's loader rewrites sys.argv
sys.path.insert(0, ARGS[1])
SPEC = json.loads(ARGS[2])
import canonical, canonical_bootstrap as bootstrap, canonical_index as ci

def note(path, record):
    with open(path, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")

if SPEC.get("progress_log"):
    # A pass-through recorder on canonical.progress (compute binds the module global at call time).
    real_progress = canonical.progress
    def recorded(task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        note(SPEC["progress_log"], [prog, str(msg)])
        return real_progress(task_id, from_page, to_page, prog, msg)
    canonical.progress = recorded
if SPEC.get("lookup_log"):
    # Every call of the installed resolve_model_config adapter (install_figure_adapters imports image_model_lookup
    # from canonical_index at call time).
    real_lookup = ci.image_model_lookup
    def counted_lookup(request, original):
        resolve = real_lookup(request, original)
        def counted(tenant_id, model_type, model_ref):
            note(SPEC["lookup_log"], [tenant_id, str(getattr(model_type, "value", model_type)), model_ref])
            return resolve(tenant_id, model_type, model_ref)
        return counted
    ci.image_model_lookup = counted_lookup

load = bootstrap.load_chunk_service

def with_stand_ins(request, capture, metadata, progress):
    build, provenance = load(request, capture, metadata, progress)
    from PIL import Image
    from rag.app import naive

    class FirstIterationRaises(list):
        # L3: the fork's join after the model call is the first iteration of the rows.
        iterated = False
        def __iter__(self):
            if not FirstIterationRaises.iterated:
                FirstIterationRaises.iterated = True
                raise RuntimeError("rows unreadable once")
            return super().__iter__()

    class StandInPdf:
        # rag.app.naive.Pdf for by_deepdoc: one text block above each figure, on the figure's page.
        def __call__(self, filename, binary=None, from_page=0, to_page=100000, zoomin=3, callback=None,
                     separate_tables_figures=False):
            sections, tables = [], []
            for i, figure in enumerate(SPEC["figures"]):
                sections.append((figure["context"], "@@%d\t10.0\t190.0\t20.0\t80.0##" % (i + 1)))
                sections.append((SPEC["filler"], "@@%d\t10.0\t190.0\t220.0\t280.0##" % (i + 1)))
                rows = (FirstIterationRaises if SPEC.get("l3") and i == 0 else list)([figure["caption"]])
                image = Image.new("RGB", (64, 48), (40 * i % 256, 90, 160))
                tables.append(((image, rows), [(i, 10.0, 190.0, 100.0, 200.0)]))
            if not sections:
                sections.append(("Plain text without figures.", "@@1\t10.0\t190.0\t20.0\t80.0##"))
            return sections, tables

        def crop(self, text, ZM=3, need_position=False):
            return (None, []) if need_position else None

        @staticmethod
        def remove_tag(txt):
            import re
            return re.sub(r"@@[\t0-9.-]+?##", "", txt)

    naive.Pdf = StandInPdf
    if SPEC.get("docling_rejects"):
        # DF1: the converter rejects the input, as Docling does for an invalid PDF.
        def rejects(self, *args, **kwargs):
            raise RuntimeError("Input document unit.pdf is not valid.")
        naive.DoclingParser.check_installation = lambda self: True
        naive.DoclingParser.parse_pdf = rejects
    if SPEC.get("describe_denied"):
        # L4: a denial inside the figure job (as the audit hook raises for an unlisted host).
        from rag.llm import cv_model
        def denied(self, *args, **kwargs):
            raise canonical.SideEffectDenied("side_effect_denied")
        cv_model.OpenAI_APICV.describe_with_prompt = denied
    return build, provenance

bootstrap.load_chunk_service = with_stand_ins
raise SystemExit(canonical.main())
"""


def launch(request, spec, bound=BOUND):
    """Run LAUNCHER on request; returns (exit code, stdout, stderr, seconds). A child past the bound is killed and the
    test fails: the figure job hung."""
    spec = dict(spec, filler=FILLER)
    started = time.monotonic()
    try:
        process = subprocess.run([sys.executable, "-B", "-c", LAUNCHER, HERE, json.dumps(spec)],
                                 input=json.dumps(request).encode(), capture_output=True, timeout=bound)
    except subprocess.TimeoutExpired:
        raise AssertionError("figure job hung: the child was killed at the %d s bound" % bound)
    return process.returncode, process.stdout, process.stderr, time.monotonic() - started


def contents(stdout):
    return [chunk["content_with_weight"] for chunk in json.loads(stdout)["chunks"]]


def lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


E_SCRIPT = r"""
import io, json, socket, sys
ARGS = list(sys.argv)
sys.path.insert(0, ARGS[1])
REQUEST, OTHER_PORT = json.loads(ARGS[2]), int(ARGS[3])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate()
request, binary = c.read_request(io.BytesIO(json.dumps(REQUEST).encode()))
endpoint = ci.image_endpoint(request)
if endpoint is not None:
    b.allow_endpoint(*endpoint)
build, _ = b.load_chunk_service(request, c.Closed(), c.Closed(), c.progress)
from api.db.joint_services import tenant_model_service as tms
from common.constants import LLMType
from deepdoc.parser import figure_parser
out = {}

def outcome(fn, *args):
    try:
        value = fn(*args)
    except BaseException as error:
        return [type(error).__name__, str(error)]
    return ["value", value if isinstance(value, dict) else repr(value)]

adapter = tms.resolve_model_config
original = next(cell.cell_contents for cell in adapter.__closure__
                if getattr(cell.cell_contents, "__name__", "") == "resolve_model_config")
tenant = request["scope"]["tenant_id"]
calls = {"exact": (tenant, LLMType.VISION, ARGS[4]), "legacy type name": (tenant, "image2text", ARGS[4]),
         "another tenant": ("other", LLMType.VISION, ARGS[4]), "another type": (tenant, LLMType.CHAT, ARGS[4]),
         "another name": (tenant, LLMType.VISION, "other@default@OpenRouter"), "a layout label": (tenant, LLMType.VISION, "DeepDOC")}
out["lookups"] = {name: [outcome(adapter, *args), outcome(original, *args)] for name, args in calls.items()}

def connect(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            return "connected"
    except BaseException as error:
        return type(error).__name__ + ":" + str(error)
out["connect"] = {"slot": connect(endpoint[1]) if endpoint else "no endpoint", "other": connect(OTHER_PORT)}
config = figure_parser.get_tenant_default_model_by_type(tenant, LLMType.VISION)
try:
    bundle = figure_parser.LLMBundle(tenant, config, lang="English")
    out["model_class"] = type(bundle.mdl).__name__
    from PIL import Image
    image = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(image, format="PNG")
    out["described"] = bundle.describe_with_prompt(image.getvalue(), "Describe the figure.")
except BaseException as error:
    out["construction"] = type(error).__name__ + ":" + str(error)
print("RESULT:" + json.dumps(out, default=str))
"""


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class AdapterTests(unittest.TestCase):
    """E1 to E3: the adapters of a resolved slot, called directly in a child that loads parse mode."""

    @classmethod
    def setUpClass(cls):
        cls.provider = Provider(lambda index, text: (200, "E3 description"))
        cls.other = Provider(lambda index, text: (200, "never"))
        process = subprocess.run([sys.executable, "-B", "-c", E_SCRIPT, HERE,
                                  json.dumps(figure_request(image_slot(cls.provider.base))), str(cls.other.port), IMAGE_REF],
                                 capture_output=True, timeout=600)
        cls.process = process
        result = [line for line in process.stdout.decode().splitlines() if line.startswith("RESULT:")]
        cls.out = json.loads(result[-1][len("RESULT:"):]) if result else None

    @classmethod
    def tearDownClass(cls):
        cls.provider.close()
        cls.other.close()

    def setUp(self):
        self.assertEqual(self.process.returncode, 0, self.process.stderr.decode()[-3000:])

    def test_lookups(self):
        # E1: the exact triple (VISION or its legacy name) is answered from the slot; every other call is the original's.
        lookups = self.out["lookups"]
        for name in ("exact", "legacy type name"):
            answered = lookups[name][0]
            self.assertEqual(answered[0], "value", name)
            self.assertEqual({k: answered[1][k] for k in ("llm_factory", "llm_name", "model_type", "api_key", "max_tokens")},
                             {"llm_factory": "OpenAI-API-Compatible", "llm_name": "vlm-x", "model_type": "vision",
                              "api_key": "lab-chat-stub-no-key", "max_tokens": 8192}, name)
            self.assertNotIn("ref", answered[1])
            self.assertNotIn("mode", answered[1])
        for name in ("another tenant", "another type", "another name", "a layout label"):
            with self.subTest(name):
                self.assertEqual(lookups[name][0], lookups[name][1])
                self.assertNotEqual(lookups[name][0][0], "value")

    def test_endpoint(self):
        # E2: the slot's endpoint is admitted, another port on the same host is not.
        self.assertEqual(self.out["connect"]["slot"], "connected")
        self.assertEqual(self.out["connect"]["other"], "SideEffectDenied:side_effect_denied")

    def test_model_construction_and_one_call(self):
        # E3: the fork's own CV class builds from the slot without the ORM or Langfuse, and one call reaches the server.
        self.assertNotIn("construction", self.out)
        self.assertEqual((self.out["model_class"], self.out["described"]), ("OpenAI_APICV", "E3 description"))
        self.assertEqual(self.provider.count, 1)


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class FigureParseTests(unittest.TestCase):
    """F0, F1 and layer 1 (L1a to L1c) through the real main."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="figure-", dir="/tmp")

    def run_main(self, request, figures=FIGURES, **spec):
        spec = dict(spec, figures=figures, lookup_log=os.path.join(self.tmp, "lookups"),
                    progress_log=os.path.join(self.tmp, "progress"))
        return launch(request, spec)

    def by_context(self, index, text):
        replies = [reply for marker, reply in (("Alpha section", "DESC-ALPHA"), ("Beta section", "DESC-BETA"))
                   if marker in text]
        return (200, replies[0]) if len(replies) == 1 else (400, "not exactly one context marker")

    def test_f0_no_figures_no_lookup(self):
        # F0: a range without figures asks for no model; its chunks are those of a parse without a slot.
        provider = Provider(self.by_context)
        self.addCleanup(provider.close)
        code, stdout, stderr, _ = self.run_main(figure_request(image_slot(provider.base)), figures=[])
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assertEqual((provider.count, lines(os.path.join(self.tmp, "lookups"))), (0, []))
        plain_code, plain_stdout, _, _ = self.run_main(figure_request(img2txt_id=""), figures=[])
        self.assertEqual(plain_code, 0)
        self.assertEqual(contents(stdout), contents(plain_stdout))

    def test_f1_each_description_on_its_own_figure(self):
        # F1: the provider answers by the context in the prompt; each description lands on its own figure.
        provider = Provider(self.by_context)
        self.addCleanup(provider.close)
        code, stdout, stderr, _ = self.run_main(figure_request(image_slot(provider.base)))
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assertEqual(provider.count, 2)
        chunks = contents(stdout)
        alpha = [text for text in chunks if "Figure alpha" in text]
        beta = [text for text in chunks if "Figure beta" in text]
        self.assertEqual((len(alpha), len(beta)), (1, 1), chunks)
        self.assertIn("DESC-ALPHA", alpha[0])
        self.assertNotIn("DESC-BETA", alpha[0])
        self.assertIn("DESC-BETA", beta[0])
        self.assertNotIn("DESC-ALPHA", beta[0])

    def assert_figures_unchanged(self, stdout):
        chunks = contents(stdout)
        for figure in FIGURES:
            self.assertTrue(any(figure["caption"] in text for text in chunks), chunks)
        self.assertFalse(any("DESC-" in text for text in chunks), chunks)

    def test_l1a_no_default(self):
        # L1a: no default; the fork's "No default" path skips the descriptions; no model call, exit 0.
        provider = Provider(self.by_context)
        self.addCleanup(provider.close)
        code, stdout, stderr, _ = self.run_main(figure_request(img2txt_id=""))
        self.assertEqual((code, stderr, provider.count), (0, b"", 0), stderr)
        self.assert_figures_unchanged(stdout)

    def test_l1b_unresolvable(self):
        # L1b: Go found the default unresolvable; the adapter raises LookupError and the fork skips silently.
        code, stdout, stderr, _ = self.run_main(figure_request(None, True))
        self.assertEqual((code, stderr), (0, b""), stderr)
        self.assert_figures_unchanged(stdout)

    def test_l1c_no_cv_class(self):
        # L1c: a resolved model the sidecar cannot build fails the document by name (D4).
        code, stdout, stderr, _ = self.run_main(figure_request(image_slot("http://127.0.0.1:9/v1", llm_factory="NoSuchFactory")))
        self.assertEqual((code, stdout, stderr), (1, b"", b"canonical: image_model_construction\n"))


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class FigureFailureTests(unittest.TestCase):
    """Layers 2 to 4 through the real main: no hang, the boundary code, and the fork's cancel of queued jobs."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="figure-", dir="/tmp")

    def test_l2_provider_error_fails_the_document_without_hanging(self):
        # L2-hang: the provider answers 500 on every figure; picture.vision_llm_chunk reports callback(-1, text).
        provider = Provider(lambda index, text: (500, "provider exploded"))
        self.addCleanup(provider.close)
        code, stdout, stderr, seconds = launch(figure_request(image_slot(provider.base)), dict(figures=FIGURES))
        self.assertEqual((code, stderr), (1, b"canonical: parser_failure\n"), stderr)
        document = json.loads(stdout)
        self.assertEqual(document["schema"], "fork-failure.v1")
        self.assertIn("provider exploded", document["progress_msg"])
        print("L2-hang: exit %d after %.1f s, %d requests" % (code, seconds, provider.count), file=sys.stderr)

    def test_l4_denial_inside_a_figure_job_fails_without_hanging(self):
        # L4-hang: a SideEffectDenied inside the figure job.
        code, stdout, stderr, seconds = launch(figure_request(image_slot("http://127.0.0.1:9/v1")),
                                               dict(figures=FIGURES, describe_denied=True))
        self.assertEqual((code, stderr), (1, b"canonical: side_effect_denied\n"), stderr)
        print("L4-hang: exit %d after %.1f s" % (code, seconds), file=sys.stderr)

    def test_l3_other_exception_keeps_the_figures(self):
        # L3: an Exception in the chunk thread's join after the model call; the fork's layer 3 keeps the figure's
        # text without a description and reports "Visual model error".
        provider = Provider(lambda index, text: (200, "DESC-L3"))
        self.addCleanup(provider.close)
        progress = os.path.join(self.tmp, "progress")
        code, stdout, stderr, _ = launch(figure_request(image_slot(provider.base), context=0),
                                         dict(figures=FIGURES, l3=True, progress_log=progress))
        self.assertEqual((code, stderr), (0, b""), stderr)
        messages = [msg for _, msg in lines(progress)]
        self.assertTrue(any(msg.startswith("Visual model error: rows unreadable once") for msg in messages), messages)
        chunks = contents(stdout)
        self.assertTrue(any(FIGURES[0]["caption"] in text and "DESC-L3" not in text for text in chunks), chunks)

    def test_l_cancel_queued_jobs_are_cancelled(self):
        # L-cancel: 30 figures; the first request is answered 200, the second 400 (not retried by the SDK) only after
        # the first reply was written, every other request is held until 3 s after the 400. The loop leaves through
        # the fork's own cancel, so the server sees at most 14 requests.
        written = threading.Event()
        failed_at = []
        release = threading.Event()

        def gate(index, text):
            if index == 0:
                threading.Timer(0.2, written.set).start()
                return 200, "DESC-FIRST"
            if index == 1:
                written.wait(30)
                failed_at.append(time.monotonic())
                threading.Timer(3.0, release.set).start()
                return 400, "bad request for the second figure"
            release.wait(60)
            return 200, "DESC-LATE"

        provider = Provider(gate)
        self.addCleanup(provider.close)
        figures = [{"caption": "Figure %d caption." % i, "context": "Section %d text." % i} for i in range(30)]
        code, stdout, stderr, seconds = launch(figure_request(image_slot(provider.base)), dict(figures=figures))
        self.assertEqual((code, stderr), (1, b"canonical: parser_failure\n"), stderr)
        self.assertIn("bad request for the second figure", json.loads(stdout)["progress_msg"])
        print("L-cancel: exit %d after %.1f s, %d requests" % (code, seconds, provider.count), file=sys.stderr)
        self.assertLessEqual(provider.count, 14)


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class DoclingFallbackTests(unittest.TestCase):
    """DF1 (T1 design D7): a PDF Docling rejects as invalid fails by name instead of reaching the OCR fallback."""

    def test_docling_fallback_is_refused_by_name(self):
        request = figure_request(img2txt_id="")
        request["task"]["parser_config"] = {"layout_recognize": "Docling"}
        code, stdout, stderr, _ = launch(request, dict(figures=FIGURES, docling_rejects=True))
        self.assertEqual((code, stdout, stderr), (1, b"", b"canonical: docling_fallback\n"))


if __name__ == "__main__":
    unittest.main()
