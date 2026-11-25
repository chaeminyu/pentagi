"""Offline tests for section 3 (landscape 'Vulnerability Analysis & Assessment Result').

    python -m render.test_exec_summary
"""

import tempfile
from pathlib import Path

from render.exec_summary import GRID, _lead, summary_rows


def _data():
    return {
        "engagement": {"client": "ACME", "project_code": "AC", "language": "Korean", "scope": [
            {"no": 1, "type": "Web", "url_or_target": "https://app.acme.test/"},
            {"no": 2, "type": "Web", "url_or_target": "https://shop.acme.test/"},      # no finding
            {"no": 3, "type": "Mobile", "service": "ACME App"},
        ]},
        "findings": [
            {"code": "AC-02", "title": "Low thing", "service": "app.acme.test", "type": "Web",
             "risk_level": "Low", "status": "First sentence. Second sentence."},
            {"code": "AC-01", "title": "High thing", "service": "app.acme.test", "type": "Web",
             "risk_level": "High", "status": "Only one."},
            {"code": "AC-03", "title": "Mobile thing", "service": "ACME App", "type": "Mobile",
             "risk_level": "Medium", "status": "Root detection bypass."},
        ],
    }


def test_rows_grouped_sorted_and_no_finding_row():
    rows = summary_rows(_data())
    assert [r[2] for r in rows] == ["High thing", "Low thing", None, "Mobile thing"]
    assert rows[1][3] == "First sentence."          # first sentence only
    assert rows[2][:2] == ("Web", "https://shop.acme.test/")  # in-scope, no finding -> '-' row, inside WEB block


def test_lead_counts_each_application_once():
    text = _lead(_data(), "ko")
    assert text.startswith("3개 서비스")            # app + shop + ACME App (scope URL == finding host)
    assert "총 3개의 취약점" in text and "높음 1건" in text


def test_render_landscape_section_and_table():
    import docx
    from render.docx_renderer import render_report

    data = {"schema_version": "1.0", **_data()}
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "r.docx"
        render_report(data, str(out), lang="ko")  # template-less path is fine for structure
        doc = docx.Document(str(out))
    orient = [s.orientation for s in doc.sections]
    i = orient.index(1)                              # the landscape section
    assert round(doc.sections[i].page_width.cm, 1) == 36.4
    assert orient[i + 1] == 0                        # back to portrait afterwards
    t = next(t for t in doc.tables if "Vulnerability Analysis" in t.cell(0, 0).text)
    assert len(t.columns) == len(GRID) and len(t.rows) == 3 + 4
    assert t.cell(3, 1).text == "WEB" and t.cell(4, 1)._tc is t.cell(3, 1)._tc   # 구분 merged
    assert t.cell(5, 3).text == "발견된 취약점 없음" and t.cell(5, 0).text == "-"


if __name__ == "__main__":
    import sys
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
