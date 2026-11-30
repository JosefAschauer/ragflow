import json, types
p = "/sidecar/vendor/common/string_utils.py"
m = types.ModuleType("su")
exec(compile(open(p, encoding="utf-8").read(), p, "exec"), m.__dict__)
rows = ["wind&#11;storm", "a&#x7F;b", "&#xFDD0;x&#x1FFFF;y&#xFFFE;z", "c&#x81;d&#128;e", "keep\x0bliteral",
        "&&#11;amp;", "e&#13;f", "g&#0;h", "i&#xD800;j", "k&#1114112;l", "m&#9;n&#x1f;o", "p&#x10FFFF;q&#x10FFFD;r",
        "s&#11t", "&amptext"]
print(json.dumps([{"in": r, "out": m.strip_markup(r)} for r in rows], ensure_ascii=True))
