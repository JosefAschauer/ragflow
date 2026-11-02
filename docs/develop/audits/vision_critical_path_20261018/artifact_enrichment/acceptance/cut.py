import sys
from pypdf import PdfReader, PdfWriter
r = PdfReader(sys.argv[1]); w = PdfWriter()
for i in range(int(sys.argv[3]) - 1, int(sys.argv[4])):
    w.add_page(r.pages[i])
w.write(sys.argv[2])
