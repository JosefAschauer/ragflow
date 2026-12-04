"""RC-418 census fixtures (rc411_enum/DESIGN.md, "M1 census"): one single-page PDF per script, each holding the
combining marks named in the design, set in the first lab-image face that covers every character. Writes
/out/census_<script>.pdf and /out/census.json: per script the face, whether reportlab shaped the text (uharfbuzz), and
the pdfplumber count per mark code point (the S0 control is the probe's own binding count)."""
import json
import unicodedata

import pdfplumber
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

try:
    import uharfbuzz  # noqa: F401
    SHAPED = True
except ImportError:
    SHAPED = False

FACES = [
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]
TEXT = {
    # U+093F (Mc), U+0941 (Mn), U+094D (Mn)
    "devanagari": "किताब पुस्तक विद्यालय कुछ हिन्दी किसान गुरु शुभ प्रिय स्कूल",
    # harakat U+064E-0650
    "arabic": "كَتَبَ الوَلَدُ دَرْسَهُ فِي البَيْتِ وَذَهَبَ إِلَى المَدْرَسَةِ",
    # points U+05B4, U+05BC
    "hebrew": "סִפּוּר דִּבֵּר מִכְתָּב שִׁיר בִּית כִּתָּה",
    # e + U+0301, decomposed
    "latin_decomposed": unicodedata.normalize("NFD", "café résumé élève déjà vu été"),
    # stacked U+0323 + U+0302
    "vietnamese": unicodedata.normalize("NFD", "Việt Nam người học tiếng Việt rất chậm nhưng chắc chắn"),
}

result = {"shaped": SHAPED, "scripts": {}}
for name, text in TEXT.items():
    face = None
    for path in FACES:
        font = TTFont(f"{name}-{len(result['scripts'])}-{path.rsplit('/', 1)[1]}", path)
        cmap = font.face.charToGlyph
        if all(c.isspace() or ord(c) in cmap for c in text):
            face = (font, path)
            break
    entry = {"text_marks": {}}
    for c in text:
        if unicodedata.category(c) in ("Mn", "Mc", "Me"):
            k = f"U+{ord(c):04X}"
            entry["text_marks"][k] = entry["text_marks"].get(k, 0) + 1
    if face is None:
        entry["face"] = None
        result["scripts"][name] = entry
        continue
    font, path = face
    pdfmetrics.registerFont(font)
    out = f"/out/census_{name}.pdf"
    style = ParagraphStyle(name, fontName=font.fontName, fontSize=16, leading=24)
    SimpleDocTemplate(out, pagesize=A4, leftMargin=60, rightMargin=60, topMargin=60, bottomMargin=60).build(
        [Paragraph(text, style)])
    with pdfplumber.open(out) as pdf:
        chars = pdf.pages[0].chars
    got = {}
    for ch in chars:
        for c in ch["text"]:
            if unicodedata.category(c) in ("Mn", "Mc", "Me"):
                k = f"U+{ord(c):04X}"
                got[k] = got.get(k, 0) + 1
    entry.update(face=path, pdf=out, pdfplumber_marks=got)
    result["scripts"][name] = entry
# RC-411 (advisor, optional): tight leading, to see whether the real detector ever emits a box spanning two lines.
# Three Latin paragraphs at 14 pt with leading 16, 14 and 12 (the last overlaps the lines' ink).
dv = TTFont("TightLatin", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
pdfmetrics.registerFont(dv)
latin = ("The quick brown fox jumps over the lazy dog while the patient gardener waters every flower bed along the "
         "northern wall before sunrise and the birds sing in the old apple trees near the quiet stone path that leads "
         "down to the river where children play on warm summer evenings after school")
story = [Paragraph(latin, ParagraphStyle(f"t{lead}", fontName="TightLatin", fontSize=14, leading=lead,
                                         spaceAfter=30)) for lead in (16, 14, 12)]
SimpleDocTemplate("/out/tight_leading.pdf", pagesize=A4, leftMargin=60, rightMargin=60, topMargin=60,
                  bottomMargin=60).build(story)
result["tight_leading"] = "/out/tight_leading.pdf"
json.dump(result, open("/out/census.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(result, ensure_ascii=False, indent=1))
