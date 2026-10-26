"""F-Q-21 remedy B (production bug register PB-3), pin B1 (fq21_remedy_b_plan.md §4, Q1, C1).

`chunk_embedding_text` returns "" when a chunk has no evidence text (it returned the literal "None"), drops blank
question strings (no text once markup is stripped) before choosing questions over content (N7, extended by the
main session 2026-10-15), and `has_evidence_text` is its truthiness, the single
rule every writer of text vectors decides by. On every input with evidence text the output is byte-equal to the
function as recorded at c1c88e247 (the fork's bytes before PB-3: fork d0cfeec38's file, FORK_BASE_SHA256), except
where all questions are blank (N7).

Stdlib only; runs on the host. FQ21B_STRING_UTILS overrides the module path (harness/fq21b_b1_mutation_check.py runs
the pin against mutated copies). The byte-equality test reads the old blob with git and is skipped where the
repository is not available (the lab-runtime container mounts vision_sidecar/ alone)."""
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
REL = "vision_sidecar/vendor/common/string_utils.py"
OLD_COMMIT = "c1c88e247"
# Fork d0cfeec38's common/string_utils.py, the bytes the lab's PB-3 record replaced (its lab_change.fork_sha256
# until the r34 re-vendor, which took the fork's own PB-3 port, 109e9bfbf, and ended the record).
FORK_BASE_SHA256 = "41e220d1d352b197d936f3f81373cad935dbe012fb7b608f9e62871d52caae54"
PATH = Path(os.environ.get("FQ21B_STRING_UTILS") or HERE / "vendor" / "common" / "string_utils.py")


def _load():
    spec = importlib.util.spec_from_file_location("fq21b_string_utils", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


su = _load()

# Inputs with evidence text: prose, CJK, markup tables, entities, prose with angle brackets, labels, questions
# (also mixed with blank ones, which strip_markup's line collapsing makes equal), and whitespace around content.
TABLE = ("<table><caption>Herbs</caption><thead><tr><th>Name</th><th>Dose</th></tr></thead>"
         "<tbody><tr><td>Ren Shen</td><td>3-9 g</td></tr><tr><td colspan=\"2\">see note</td></tr></tbody></table>")
CORPUS = [
    (None, "Qi deficiency presents with fatigue and a weak pulse.", None),
    ([], "plain text", None),
    ([], "  padded content \n\n with blank lines \t ", None),
    (None, "气虚证见神疲乏力，脉弱。", None),
    (None, TABLE, None),
    (None, "<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>", None),
    (None, "<p>Qi &amp; Blood</p><div><span>nested</span> text</div>", None),
    (None, "if a < b and c > d", None),
    (None, "a List<T> generic and x <- y", None),
    (None, "<custom>not an element</custom> stays", None),
    (None, "", "Figure 1"),
    (None, "<td></td>", "Table 3: dosage"),
    (None, "body text", "Figure 2: the five phases"),
    (None, TABLE, "Table 1"),
    (["What is Qi?"], "ignored content", None),
    (["What is Qi?", "How is it tonified?"], "", None),
    (["What is Qi?", "", "  ", "How is it tonified?"], "content", None),
    (["What is Qi?", "<br>", "&nbsp;", "How is it tonified?"], "content", None),
    (["<p>What is Qi?</p>", "<td></td>"], "content", "Label"),
    (["<b>bold</b> question"], "", "Label"),
    (["q"], "", "</td>"),
    ("a b", "", None),
    (None, "&nbsp;x&nbsp;", None),
]
# No evidence text: "" from both functions' points of view (the old one said "None").
EMPTY = [
    (None, "", None),
    (None, None, None),
    ([], "   \n\t  ", None),
    (None, "<table><tr><td></td></tr></table>", None),
    (None, "<div> <span> </span> </div>", None),
    (None, "", "</td>"),
    (None, "  ", "<br/>"),
    ([""], "", None),
    (["", ""], "", None),
    ([" ", "\t"], "", None),
    (["", ""], "<td></td>", "<p></p>"),
    (["<br>"], "", None),
    (["&nbsp;"], "", None),
    (["<br>", "&nbsp;", "<td></td>"], "  ", None),
]


class EvidenceTextTests(unittest.TestCase):
    def test_no_evidence_text_is_the_empty_string(self):
        for questions, content, label in EMPTY:
            with self.subTest(questions=questions, content=content, label=label):
                self.assertEqual(su.chunk_embedding_text(questions, content, label), "")
                self.assertIs(su.has_evidence_text(questions, content, label), False)

    def test_blank_questions_fall_back_to_the_content(self):
        # N7: blank question strings are dropped before questions are chosen over content.
        self.assertEqual(su.chunk_embedding_text(["", ""], "real content", None), "real content")
        self.assertEqual(su.chunk_embedding_text([""], "real content", None), "real content")
        self.assertEqual(su.chunk_embedding_text([" ", "\t"], "real content", None), "real content")
        self.assertEqual(su.chunk_embedding_text(["", ""], "<p>real</p>", "Fig"), "Fig\nreal")
        self.assertIs(su.has_evidence_text(["", ""], "real content"), True)

    def test_markup_or_entity_only_questions_fall_back_to_the_content(self):
        # Main-session decision extending N7: a question with no text once markup is stripped never overrides content.
        for questions in (["<br>"], ["&nbsp;"], ["<br>", "&nbsp;"], ["<td></td>", " "]):
            with self.subTest(questions=questions):
                self.assertEqual(su.chunk_embedding_text(questions, "real content", None), "real content")
                self.assertEqual(su.chunk_embedding_text(questions, "", None), "")
                self.assertIs(su.has_evidence_text(questions, "real content"), True)

    def test_has_evidence_text_is_the_truthiness_of_the_embedding_text(self):
        for questions, content, label in CORPUS + EMPTY:
            with self.subTest(questions=questions, content=content, label=label):
                self.assertIs(su.has_evidence_text(questions, content, label),
                              bool(su.chunk_embedding_text(questions, content, label)))
        self.assertIs(su.has_evidence_text(None, "x"), True)

    def test_pb4_a_compiled_row_is_never_a_chunk_row(self):
        # PB-4 (fork 109e9bfbf): a row with compile_kwd (wiki page, skill, navigation, compiled tree) keeps the insert
        # and update rules of non-chunk rows, whatever its content.
        for kind in ("wiki_page", "skill", "navigation", "list"):
            for content in ("", "<br>", "Page text."):
                with self.subTest(kind=kind, content=content):
                    self.assertIs(su.is_chunk_row({"content_with_weight": content, "content_ltks": "",
                                                   "compile_kwd": kind}), False)
        # a list-valued compile_kwd (structure / dataset_structure_merger rows write lists) is a compiled row
        self.assertIs(su.is_chunk_row({"content_with_weight": "", "content_ltks": "", "compile_kwd": ["tree"]}), False)
        # preservation: a parser chunk (no or an empty compile_kwd) is a chunk row; a row without content_ltks is not
        for row in ({"content_with_weight": "", "content_ltks": ""},
                    {"content_with_weight": "x", "content_ltks": "x", "compile_kwd": ""},
                    {"content_with_weight": "x", "content_ltks": "x", "compile_kwd": None},
                    {"content_with_weight": "x", "content_ltks": "x", "compile_kwd": []}):
            with self.subTest(row=row):
                self.assertIs(su.is_chunk_row(row), True)
        self.assertIs(su.is_chunk_row({"content_with_weight": ""}), False)
        self.assertIs(su.is_chunk_row(None), False)

    def test_the_corpus_has_evidence_text(self):
        for questions, content, label in CORPUS:
            with self.subTest(questions=questions, content=content, label=label):
                self.assertTrue(su.chunk_embedding_text(questions, content, label).strip())

    @unittest.skipUnless(shutil.which("git") and (REPO / ".git").exists(), "the repository is not available")
    def test_text_with_evidence_is_byte_equal_to_the_recorded_function(self):
        blob = subprocess.run(["git", "-C", str(REPO), "show", f"{OLD_COMMIT}:{REL}"], capture_output=True,
                              check=True, timeout=30).stdout
        self.assertEqual(hashlib.sha256(blob).hexdigest(), FORK_BASE_SHA256)
        old = {}
        exec(compile(blob.decode(), "string_utils@" + OLD_COMMIT, "exec"), old)
        for questions, content, label in CORPUS:
            with self.subTest(questions=questions, content=content, label=label):
                before = old["chunk_embedding_text"](questions, content, label)
                self.assertNotEqual(before, "None")
                self.assertEqual(su.chunk_embedding_text(questions, content, label).encode(), before.encode())
        for questions, content, label in EMPTY:
            with self.subTest(questions=questions, content=content, label=label):
                self.assertEqual(old["chunk_embedding_text"](questions, content, label), "None")


if __name__ == "__main__":
    unittest.main()
