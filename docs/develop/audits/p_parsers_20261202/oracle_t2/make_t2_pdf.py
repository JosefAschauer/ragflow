"""P-PARSERS T2 oracle input (design 10.3): a 14-page text PDF, two task windows ((0, 12] and (12, 14] at the fork's
12-page task size), one block of text per page with exactly one marker.

DeepDOC must read each page as one text box: the fork's vertical merge never joins an English line ending in
".", "!" or "?" to the next one (vendor/deepdoc/parser/pdf_parser.py:1229-1232), so a block with sentence ends
split into several boxes in the probes of 2026-12-03 (a short first line holding the marker, a detached ".").
A comma-joined run still lost a lone "," at the right margin as its own box (probe 4). Each block is therefore
one run with no punctuation at all, clauses joined by "and", the marker mid-run (probe 5, 2026-12-04: one chunk
with one marker on every page, both forms; T2_PINS.md, U8).

Two forms, F-FIX decides which one the runs use (design 10.3):
- `long` (default): each block (about 90 tokens) is longer than the run's chunk_token_num (32, recorded in the
  seed), so naive_merge closes a chunk at every page;
- `delimiter`: each block ends with the literal @@T2@@, for the parser config's backtick-wrapped delimiter
  "`@@T2@@`", which switches naive_merge to its custom mode (every segment its own chunk).

Markers: "MARKER-P<page>-<A|B>" (A on pages 1-12, B on pages 13-14), the pattern harness/oracle_fitness.py checks.
Every block's wording is distinct (no two chunks share text).

    /lab-python/bin/python make_t2_pdf.py <out.pdf> [long|delimiter]     (lab Python: reportlab)
"""
import sys

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

W, H = 612, 792
# An embedded TrueType font (oracle_t1 README, observation 2: the unembedded standard font lost letters).
pdfmetrics.registerFont(TTFont("Body", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
PAGES = 14
# Observations per page: a block of a few lines (a longer one split into several boxes in a probe).
OBSERVATIONS = 3
TOPICS = ["rainfall", "harvests", "museums", "railways", "bridges", "orchards", "harbours", "libraries", "markets",
          "forests", "schools", "bakeries", "lighthouses", "vineyards"]
DELIMITER = "@@T2@@"


def block(page):
    """One page's text: one run without punctuation about the page's own topic, the marker after the first clause."""
    topic = TOPICS[page - 1]
    clauses = ["page %d describes the %s of the region in plain words for the reader" % (page, topic),
               "MARKER-P%d-%s marks it" % (page, "A" if page <= 12 else "B")]
    for i in range(1, OBSERVATIONS + 1):
        clauses.append("observation %d on the %s of page %d counts season %d with the same team and notes item %d of "
                       "the %s survey" % (i, topic, page, i, i * page, topic))
    return " and ".join(clauses)


def wrap(pdf, text, x, y, width, size=10, leading=13):
    line = ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if pdf.stringWidth(trial, "Body", size) > width:
            pdf.drawString(x, y, line)
            y -= leading
            line = word
        else:
            line = trial
    if line:
        pdf.drawString(x, y, line)
        y -= leading
    return y


def main(out, form="long"):
    if form not in ("long", "delimiter"):
        raise SystemExit("form: long or delimiter")
    pdf = canvas.Canvas(out, pagesize=(W, H))
    pdf.setTitle("P-PARSERS T2 oracle fixture (%s)" % form)
    for page in range(1, PAGES + 1):
        pdf.setFont("Body", 10)
        text = block(page) + (" " + DELIMITER if form == "delimiter" else "")
        wrap(pdf, text, 60, H - 72, W - 120)
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    main(*sys.argv[1:3])
