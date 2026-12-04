"""RC-408 runtime check, fixture 2: one page, three paragraphs (Latin, Han, Thai), each wrapping over several lines in
a wide column (475 pt), with an embedded text layer. Fixture 1 (`../runtime/`) used a 170 pt column, which the fork's
sideways detector judges sideways (RC-417); a wide column spreads the ink across the page width so it stays upright.
No paragraph ends in punctuation, so no wrap sits next to a split-off final mark (RC-419).
Writes /out/rc408_wraps2.pdf, /out/expected.json and /out/wraps.json (each pdfplumber line break as
[left end, right start, separator invariant 297 requires])."""
import json
import pdfplumber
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
             "northern wall before sunrise and the birds sing in the old apple trees near the quiet stone path that "
             "leads down to the river where children play on warm summer evenings after school",
    "Han": "春天的早晨园丁沿着北墙给每一个花坛浇水阳光慢慢照亮整个花园鸟儿在树枝上唱歌空气里充满了泥土和青草的味道"
           "孩子们放学以后在河边的小路上奔跑老人坐在石凳上安静地看着远处的山和慢慢飘过的白云"
           "秋天到了树叶变成金黄色农民在田野里收割稻谷村子里到处都是丰收的歌声和孩子们的笑声",
    "Thai": "ชาวสวนรดน้ำแปลงดอกไม้ทุกแปลงตามกำแพงด้านเหนือก่อนพระอาทิตย์ขึ้นและนกร้องเพลงบนกิ่งไม้ในสวนที่เงียบสงบ"
            "เด็กๆวิ่งเล่นริมแม่น้ำหลังเลิกเรียนในตอนเย็นที่อบอุ่นของฤดูร้อน"
            "ส่วนคุณยายนั่งพักบนม้านั่งหินมองดูภูเขาที่อยู่ไกลออกไปและเมฆสีขาวที่ลอยผ่านไปอย่างช้าๆ"
            "เมื่อฤดูใบไม้ร่วงมาถึงชาวนาก็ออกไปเก็บเกี่ยวข้าวในทุ่งนากว้างใหญ่",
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
OUT = "/out/rc408_wraps2.pdf"
doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=60, rightMargin=60, topMargin=60, bottomMargin=60)
doc.build(story)

# Wrap points from the text layer: consecutive pdfplumber lines of one paragraph (a gap under 1.5 leading).
with pdfplumber.open(OUT) as pdf:
    lines = pdf.pages[0].extract_text_lines(return_chars=False)
paras, prev = [], None
for ln in lines:
    if prev is None or ln["top"] - prev["top"] > 30:
        paras.append([])
    paras[-1].append(ln["text"])
    prev = ln
if len(paras) != 3:
    raise SystemExit(f"expected 3 paragraphs, got {len(paras)}: {paras}")
wraps = {}
for name, plines in zip(("Latin", "Han", "Thai"), paras):
    if "".join(plines).replace(" ", "") != TEXT[name].replace(" ", ""):
        raise SystemExit(f"{name}: text layer does not round-trip: {plines}")
    pairs = []
    for a, b in zip(plines, plines[1:]):
        if name == "Latin":
            pairs.append([a.split()[-1], b.split()[0], " "])
        else:
            pairs.append([a[-4:], b[:4], ""])
    wraps[name] = pairs
json.dump(TEXT, open("/out/expected.json", "w"), ensure_ascii=False, indent=1)
json.dump(wraps, open("/out/wraps.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(wraps, ensure_ascii=False))
