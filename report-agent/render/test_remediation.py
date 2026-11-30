"""Offline tests for '조치 방안' rendering from the KPMG recommendation map.

    python -m render.test_remediation
"""
from docx import Document

from render import docx_renderer as R


def _text(doc):
    return "\n".join(p.text for p in doc.paragraphs)


def test_kpmg_remediation_used_verbatim(monkeypatch=None):
    R._REMEDIATION = {"WEB.610": [
        {"kind": "text", "text": "Stored Procedure를 사용하십시오."},
        {"kind": "code", "text": "cs = conn.prepareCall(\"{call sp(?)}\");"},
    ]}
    doc = Document()
    f = {"checklist_code": "WEB.610", "solution": "LLM이 쓴 조치방안(쓰이면 안 됨)"}
    R._render_solution(doc, f, "ko")
    t = _text(doc)
    assert "Stored Procedure를 사용하십시오." in t
    assert "cs = conn.prepareCall" in t
    assert "LLM이 쓴 조치방안" not in t  # KPMG map wins over the LLM text


def test_llm_solution_fallback_when_no_map():
    R._REMEDIATION = {}
    doc = Document()
    f = {"checklist_code": "WEB.220", "solution": "폴백 조치방안"}
    R._render_solution(doc, f, "ko")
    assert "폴백 조치방안" in _text(doc)


def test_nothing_rendered_when_no_solution():
    R._REMEDIATION = {}
    doc = Document()
    before = len(doc.paragraphs)
    R._render_solution(doc, {"checklist_code": "WEB.220", "solution": ""}, "ko")
    assert len(doc.paragraphs) == before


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
    R._REMEDIATION = None  # reset lazy cache
    sys.exit(1 if failed else 0)
