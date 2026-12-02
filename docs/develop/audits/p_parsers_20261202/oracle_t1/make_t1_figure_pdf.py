"""P-PARSERS T1 oracle input: a one-page text PDF with two raster figures (T1 design section 10).

Each figure has a paragraph above it that carries a unique marker word (ALPHAMARK, BETAMARK), the figure (a raster
bar chart), a caption, and a filler paragraph below it without a marker.
With image_context_size above 0 each figure's prompt then carries its own marker only, so the stub's script
answers each figure by its context and a description on the wrong figure is visible.

    /lab-python/bin/python make_t1_figure_pdf.py <out.pdf>     (lab Python: reportlab and Pillow)
"""
import io
import sys

from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

W, H = 612, 792  # letter pages
# An embedded TrueType font: with reportlab's standard (unembedded) Helvetica the oracle's text layer lost every "n"
# (oracle_t1 README, observation 2).
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
for _name, _file in (("Body", "DejaVuSans.ttf"), ("Bold", "DejaVuSans-Bold.ttf"), ("Italic", "DejaVuSans-Oblique.ttf")):
    pdfmetrics.registerFont(TTFont(_name, FONT_DIR + _file))
FILLER = ("This closing paragraph restates the general method of the study in plain words. It names no chart and "
          "no section, and it only repeats that every measurement was taken in the same way on every day of the "
          "trial, with the same instruments and the same team of observers.")
PAGES = [
    ("Alpha Section", "ALPHAMARK. The alpha section explains the alpha chart in plain words for the reader. The chart "
     "below shows the quarterly rainfall of the northern valley, measured in millimetres, with the wettest quarter "
     "standing far above the others.", "Figure 1. Alpha chart: quarterly rainfall of the northern valley.",
     [40, 95, 60, 30], (60, 110, 190)),
    ("Beta Section", "BETAMARK. The beta section explains the beta chart in plain words for the reader. The chart "
     "below shows the monthly visitor count of the coastal museum, in thousands, rising steadily through the "
     "summer months.", "Figure 2. Beta chart: monthly visitors of the coastal museum.",
     [20, 35, 55, 80, 70], (190, 90, 50)),
]


def chart(values, color):
    image = Image.new("RGB", (900, 520), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.line((80, 460, 860, 460), fill=(0, 0, 0), width=4)
    draw.line((80, 40, 80, 460), fill=(0, 0, 0), width=4)
    step = 760 // len(values)
    for i, value in enumerate(values):
        x = 110 + i * step
        draw.rectangle((x, 460 - value * 4, x + step - 40, 460), fill=color, outline=(0, 0, 0), width=3)
        for tick in range(0, 101, 25):
            draw.line((72, 460 - tick * 4, 88, 460 - tick * 4), fill=(0, 0, 0), width=3)
    return image


def wrap(pdf, text, x, y, width, size=11, leading=15):
    words, line = text.split(), ""
    for word in words:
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


def main(out):
    """One figure per page, at the size DeepDOC detects. One page with both figures lost one figure in DeepDOC's layout
    step, a tall page lost the context (oracle_t1 README, observation 1)."""
    pdf = canvas.Canvas(out, pagesize=(W, H), invariant=1)
    for heading, above, caption, values, color in PAGES:
        pdf.setFont("Bold", 16)
        pdf.drawString(72, H - 72, heading)
        pdf.setFont("Body", 11)
        y = wrap(pdf, above, 72, H - 104, W - 144)
        buffer = io.BytesIO()
        chart(values, color).save(buffer, format="PNG")
        buffer.seek(0)
        pdf.drawImage(ImageReader(buffer), 72, y - 300, width=W - 144, height=280)
        pdf.setFont("Italic", 10)
        pdf.drawString(72, y - 318, caption)
        pdf.setFont("Body", 11)
        wrap(pdf, FILLER, 72, y - 350, W - 144)
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    main(sys.argv[1])
