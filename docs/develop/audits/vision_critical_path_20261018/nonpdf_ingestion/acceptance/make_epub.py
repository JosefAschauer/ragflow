"""Write a small EPUB for the lab acceptance: two chapters, prose in each, one PNG figure per chapter."""
import io
import sys
import zipfile

from PIL import Image, ImageDraw

out = sys.argv[1]


def png(color, label):
    im = Image.new("RGB", (640, 420), (250, 250, 245))
    d = ImageDraw.Draw(im)
    d.rectangle((60, 60, 580, 360), outline=color, width=8)
    d.ellipse((200, 120, 440, 320), fill=color)
    d.text((70, 370), label, fill=(20, 20, 20))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


CH = {
    1: ("The Lighthouse Keeper",
        ["The keeper climbed the spiral stairs every evening at dusk to trim the wick and polish the great lens. "
         "Ships passing the northern reef relied on its beam, and the logbook recorded every vessel by name, flag "
         "and hour. Storms in the autumn months tested the tower, and salt crusted the windows by morning.",
         "Figure one shows the lantern room drawn as a red circle inside a square frame, the way the keeper sketched "
         "it in the margin of the logbook during the winter of the great gale."],
        "red lantern room", (200, 30, 30)),
    2: ("The Orchard in Spring",
        ["Apple blossoms opened in the second week of April, and the beekeepers moved their hives between the rows. "
         "The orchard workers pruned the old branches, grafted new scions onto the rootstock and counted the buds "
         "on each tree to estimate the harvest. Late frost was the danger every grower feared.",
         "Figure two shows the orchard plan drawn as a green circle inside a square frame, marking the oldest tree "
         "that the grafters used as the source of every new scion."],
        "green orchard plan", (30, 150, 60)),
}

files = {
    "META-INF/container.xml": '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
    "OEBPS/content.opf": '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" '
    'version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
    '<dc:identifier id="id">acc-epub-1</dc:identifier><dc:title>Acceptance Stories</dc:title>'
    '<dc:language>en</dc:language></metadata><manifest>'
    '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="f1" href="images/fig1.png" media-type="image/png"/>'
    '<item id="f2" href="images/fig2.png" media-type="image/png"/>'
    '</manifest><spine><itemref idref="ch1"/><itemref idref="ch2"/></spine></package>',
}
for n, (title, paras, label, color) in CH.items():
    body = "".join("<p>%s</p>" % p for p in [paras[0]] * 1 + [paras[0].replace(". ", ". Again, ", 2)] * 2)
    files["OEBPS/ch%d.xhtml" % n] = (
        '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>%s</title>'
        '</head><body><h1>%s</h1>%s<p>%s</p><img src="images/fig%d.png" alt="%s"/></body></html>'
        % (title, title, body, paras[1], n, label))
    files["OEBPS/images/fig%d.png" % n] = png(color, label)

with zipfile.ZipFile(out, "w") as z:
    z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
    for name, data in files.items():
        z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
print(out)
