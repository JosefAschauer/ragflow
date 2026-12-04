"""RC-408 runtime check fixture: one page, three paragraphs (Latin, Han, Thai), each wrapping over several lines in a
narrow column, with an embedded text layer. Writes /out/rc408_wraps.pdf and /out/expected.json."""
import json
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

FONTS = {
    "Latin": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "Han": "/usr/share/fonts/truetype/arphic-gbsn00lp/gbsn00lp.ttf",
    "Thai": "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
}
TEXT = {
    "Latin": "The quick brown fox jumps over the lazy dog while the patient gardener waters every flower bed along the "
             "northern wall before sunrise.",
    "Han": "春天的早晨，园丁沿着北墙给每一个花坛浇水，阳光慢慢照亮整个花园，鸟儿在树枝上唱歌，空气里充满了泥土和青草的味道。",
    "Thai": "ชาวสวนรดน้ำแปลงดอกไม้ทุกแปลงตามกำแพงด้านเหนือก่อนพระอาทิตย์ขึ้นและนกร้องเพลงบนกิ่งไม้ในสวนที่เงียบสงบ",
}

for name, path in FONTS.items():
    font = TTFont(name, path)
    pdfmetrics.registerFont(font)
    cmap = font.face.charToGlyph
    missing = sorted({c for c in TEXT[name] if not c.isspace() and ord(c) not in cmap})
    if missing:
        raise SystemExit(f"{name}: font lacks {missing}")

story = []
for name in ("Latin", "Han", "Thai"):
    style = ParagraphStyle(name, fontName=name, fontSize=14, leading=20,
                           wordWrap="CJK" if name != "Latin" else None)
    story += [Paragraph(TEXT[name], style), Spacer(1, 28)]
# A narrow frame (about 60 mm) so every paragraph wraps over several lines.
doc = SimpleDocTemplate("/out/rc408_wraps.pdf", pagesize=A4, leftMargin=60, rightMargin=A4[0] - 60 - 170,
                        topMargin=60, bottomMargin=60)
doc.build(story)
json.dump(TEXT, open("/out/expected.json", "w"), ensure_ascii=False, indent=1)
print("ok")
