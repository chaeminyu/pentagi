"""Report tables use single rules only.

    python -m render.test_table_borders

The English template ships checklist/tool tables with double rules, and the executive
summary header used to draw one; render.style.single_line_tables() turns every
multi-line table border into a single line before the docx is saved.
"""
import os
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from docx import Document  # noqa: E402
from docx.oxml import parse_xml  # noqa: E402
from docx.oxml.ns import nsdecls, qn  # noqa: E402

from render.style import single_line_tables  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MULTI = re.compile(r'w:val="(?:double|triple|doubleWave|thin\w*Gap|thick\w*Gap|threeD\w+)"')


def _multi_line_count(path):
    z = zipfile.ZipFile(path)
    return {n: len(MULTI.findall(z.read(n).decode("utf-8", "ignore")))
            for n in z.namelist() if n.startswith("word/") and n.endswith(".xml")}


def test_normalizer_converts_table_and_cell_borders_only():
    doc = Document()
    # python-docx's default template (the no-template fallback base) has double rules in
    # its built-in table styles — those are converted too
    assert single_line_tables(doc) > 0 and single_line_tables(doc) == 0
    t = doc.add_table(rows=1, cols=1)
    tbl_pr = t._tbl.tblPr
    tbl_pr.append(parse_xml(f'<w:tblBorders {nsdecls("w")}><w:top w:val="double" w:sz="4"/>'
                            f'<w:insideH w:val="thinThickSmallGap" w:sz="8"/></w:tblBorders>'))
    tc_pr = t.cell(0, 0)._tc.get_or_add_tcPr()
    tc_pr.append(parse_xml(f'<w:tcBorders {nsdecls("w")}><w:bottom w:val="double" w:sz="4" w:color="808080"/>'
                           f'<w:left w:val="nil"/></w:tcBorders>'))
    # a paragraph border is not a table border and must be left alone
    p = doc.add_paragraph("x")
    p._p.get_or_add_pPr().append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="double" w:sz="4"/></w:pBdr>'))
    assert single_line_tables(doc) == 3
    vals = [el.get(qn("w:val")) for el in t._tbl.iter() if el.getparent() is not None
            and el.getparent().tag in (qn("w:tblBorders"), qn("w:tcBorders"))]
    assert sorted(vals) == ["nil", "single", "single", "single"], vals
    bottom = tc_pr.find(qn("w:tcBorders")).find(qn("w:bottom"))
    assert bottom.get(qn("w:sz")) == "4" and bottom.get(qn("w:color")) == "808080"   # width/colour kept
    assert p._p.pPr.find(qn("w:pBdr")).find(qn("w:bottom")).get(qn("w:val")) == "double"
    assert single_line_tables(doc) == 0                                                # idempotent


def test_rendered_reports_have_no_multi_line_table_borders():
    """End to end with the real templates (skipped when the proprietary template is absent)."""
    if not os.path.isfile(os.path.join(HERE, "templates", "kpmg_template.docx")):
        print("    (skipped: templates/kpmg_template.docx not present)")
        return
    from render import render_report
    import json
    data = json.load(open(os.path.join(HERE, "fixtures", "sample_findings.json"), encoding="utf-8"))
    with tempfile.TemporaryDirectory() as d:
        for lang in ("en", "ko"):
            out = os.path.join(d, f"r_{lang}.docx")
            render_report({k: v for k, v in data.items() if not k.startswith("_")}, out, lang=lang)
            bad = {k: v for k, v in _multi_line_count(out).items() if v}
            assert not bad, (lang, bad)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
