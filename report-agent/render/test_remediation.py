"""Offline tests for section 7 (보안 권고안): verbatim copy from the source .docx when
present, and the text fallback + section-5 one-liner when it is not.

    python -m render.test_remediation
"""
from docx import Document

from render import docx_renderer as R
from render import kpmg_reco
from render.style import ensure_styles

_ENTRY = {
    "WEB.610": {
        "title": "SQL Injection",
        "desc": [{"kind": "text", "text": "입력값 검증이 없으면 SQL 구문이 삽입됩니다."}],
        "fix": [
            {"kind": "text", "text": "Stored Procedure를 사용하십시오."},
            {"kind": "code", "text": "cs = conn.prepareCall(\"{call sp(?)}\");"},
        ],
    }
}


def _text(doc):
    return "\n".join(p.text for p in doc.paragraphs)


def _no_source():
    kpmg_reco._cache = {}   # force the text fallback (no source .docx items)


def test_norm_code():
    assert R._norm_code("WEB610") == "WEB.610"
    assert R._norm_code("web.610") == "WEB.610"
    assert R._norm_code("") == ""


def test_section7_verbatim_when_source_present():
    kpmg_reco._cache = None  # use the real templates/kpmg_*_reco.docx
    if not kpmg_reco.has("WEB.340"):
        print("  (skip: source .docx not staged)")
        return
    doc = Document(); ensure_styles(doc)
    findings = [{"checklist_code": "WEB.340", "title": "x", "service": "S"}]
    R._security_recommendations(doc, findings, "ko")
    # the source item's own sub-headings come through verbatim, and a figure embeds
    assert "보안 대책" in _text(doc)
    assert len(doc.inline_shapes) >= 1


def test_section7_fallback_text_when_no_source():
    _no_source()
    R._REMEDIATION = _ENTRY
    doc = Document(); ensure_styles(doc)
    findings = [{"checklist_code": "WEB.610", "title": "SQLi",
                 "description": "무시됨", "solution": "LLM 조치(쓰이면 안 됨)"}]
    R._security_recommendations(doc, findings, "ko")
    t = _text(doc)
    assert "입력값 검증이 없으면" in t and "Stored Procedure를 사용하십시오." in t
    assert "cs = conn.prepareCall" in t and "LLM 조치" not in t
    assert "7. 보안 권고안" in t and "취약점 설명" in t and "보안 대책" in t


def test_section7_fallback_to_finding_text():
    _no_source()
    R._REMEDIATION = {}
    doc = Document(); ensure_styles(doc)
    findings = [{"checklist_code": "WEB.999", "title": "X",
                 "description": "설명 폴백", "solution": "조치 폴백"}]
    R._security_recommendations(doc, findings, "ko")
    t = _text(doc)
    assert "설명 폴백" in t and "조치 폴백" in t


def test_short_fix_fallback_order():
    _no_source()
    R._REMEDIATION = _ENTRY
    f = {"checklist_code": "WEB610", "solution": "LLM 조치"}
    assert R._short_fix(f, R._remediation_entry("WEB610"), "ko") == "Stored Procedure를 사용하십시오."
    assert R._short_fix({"solution": "폴백"}, None, "ko") == "폴백"


def test_distinct_vuln_dedup_in_section7():
    _no_source()
    R._REMEDIATION = _ENTRY
    doc = Document(); ensure_styles(doc)
    findings = [{"checklist_code": "WEB.610", "title": "a", "service": "S1"},
                {"checklist_code": "WEB.610", "title": "b", "service": "S2"}]
    R._security_recommendations(doc, findings, "ko")
    t = _text(doc)
    assert "7.1 SQL Injection" in t and "7.2" not in t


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
    R._REMEDIATION = None
    kpmg_reco._cache = None
    sys.exit(1 if failed else 0)
