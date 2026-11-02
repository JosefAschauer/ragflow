import sys, pdfplumber
with pdfplumber.open(sys.argv[1]) as p:
    print("pages", len(p.pages))
    for i, pg in enumerate(p.pages):
        if len(pg.images) or len(pg.find_tables()):
            t = (pg.extract_text() or "")
            print(i, "img", len(pg.images), "tbl", len(pg.find_tables()), "fig" , t.count("Fig"), "table", t.count("Table"))
