"""Gate V oracle smoke input: a small 3-page PDF whose pages survive the fork's vision filters.

The fork drops page units whose prose is measured native text (task_executor
`_native_prose_context_pages`), so a text-only PDF yields no page units. This file
mixes the cases so page, region and structural units can all appear:
  page 1  native text, a table and a vector bar chart
  page 2  a raster-only page (text rendered into an image, no text layer): OCR prose
  page 3  native heading and text plus an embedded raster figure with a caption

    python make_smoke_pdf.py <out.pdf>        (lab Python: reportlab and Pillow)
"""
import io
import sys

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

W, H = letter


def raster_page(lines):
    image = Image.new("L", (1275, 1650), 245)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    y = 140
    for line in lines:
        draw.text((120, y), line, fill=20, font=font)
        y += 62
    return image


def figure():
    image = Image.new("RGB", (900, 520), (250, 250, 250))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 860, 480), outline=(30, 30, 120), width=6)
    for i, (x0, height, color) in enumerate(((100, 180, (200, 60, 60)), (330, 300, (60, 140, 60)), (560, 240, (60, 60, 200)))):
        draw.rectangle((x0, 460 - height, x0 + 150, 460), fill=color)
    draw.ellipse((650, 70, 820, 240), outline=(120, 90, 10), width=8)
    return image


def main(path):
    c = canvas.Canvas(path, pagesize=letter, pageCompression=0)
    c.setTitle("Oracle smoke")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, H - 90, "Harvest report: the river valley")
    c.setFont("Helvetica", 11)
    text = c.beginText(72, H - 120)
    for line in ("The valley farms recorded three harvests in the survey years. Grain stores",
                 "were counted at each granary and compared with the previous season.",
                 "Table 1 lists the counted stores; the chart below shows the totals."):
        text.textLine(line)
    c.drawText(text)
    table = Table([["Granary", "Year", "Stores"], ["North", "1901", "420"], ["South", "1901", "380"], ["East", "1902", "510"]],
                  colWidths=[120, 80, 80])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.8, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
    table.wrapOn(c, W, H)
    table.drawOn(c, 72, H - 280)
    for i, value in enumerate((140, 210, 170)):
        c.setFillColor(colors.HexColor(("#aa3333", "#33aa33", "#3333aa")[i]))
        c.rect(100 + i * 90, 120, 60, value, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.drawString(100, 100, "Figure 1. Totals per granary")
    c.showPage()

    buffer = io.BytesIO()
    raster_page(["Scanned page of the survey ledger.", "", "Entry 41: the eastern granary reported a",
                 "surplus of sixty measures after the", "second harvest, recorded by the clerk.",
                 "", "Entry 42: carts were sent north."]).save(buffer, "PNG")
    buffer.seek(0)
    c.drawImage(ImageReader(buffer), 0, 0, W, H)
    c.showPage()

    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, H - 90, "Appendix: the irrigation works")
    c.setFont("Helvetica", 11)
    text = c.beginText(72, H - 120)
    for line in ("Canals were dug along the eastern bank. The figure below sketches the layout.",):
        text.textLine(line)
    c.drawText(text)
    buffer = io.BytesIO()
    figure().save(buffer, "PNG")
    buffer.seek(0)
    c.drawImage(ImageReader(buffer), 72, H - 420, 400, 231)
    c.setFont("Helvetica-Oblique", 10)
    c.drawString(72, H - 440, "Figure 2. Canal layout (schematic).")
    c.showPage()
    c.save()


if __name__ == "__main__":
    main(sys.argv[1])
