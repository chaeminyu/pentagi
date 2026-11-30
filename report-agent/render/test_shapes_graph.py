"""Offline tests for the native-shape exploration graph (item 7).

    python -m render.test_shapes_graph
"""
from docx import Document

from render.shapes_graph import add_exploration_shapes, build_drawing_xml

_GRAPH = {
    "nodes": [
        {"id": 1, "kind": "fact", "state": "origin", "label": "점검 목표 시드"},
        {"id": 2, "kind": "goal", "state": "met", "label": "로그인 SQLi 인증 우회 검증"},
        {"id": 3, "kind": "intent", "state": "done", "label": "페이로드로 인증 우회 시도"},
        {"id": 4, "kind": "finding", "state": "confirmed", "label": 'username 파라미터 <SQLi> & "우회"'},
    ],
    "edges": [
        {"src": 1, "dst": 2, "rel": "spawns"},
        {"src": 3, "dst": 2, "rel": "derived_from"},
        {"src": 4, "dst": 2, "rel": "proves"},
        {"src": 9, "dst": 2, "rel": "proves"},  # dangling -> dropped
    ],
}


def test_build_xml_well_formed_and_scaled():
    xml, cx, cy = build_drawing_xml(_GRAPH, "ko")
    assert xml and cx > 0 and cy > 0
    assert cx <= int(16.2 * 360000) + 1           # scaled to page width
    assert xml.count("<wps:wsp>") == 4 + 3 + 3    # 4 nodes + 3 edges + 3 rel labels
    assert "roundRect" in xml and "straightConnector1" in xml and "tailEnd" in xml
    # label special chars escaped (no raw < > & " inside the drawing)
    body = xml.split("wpg:wgp")[1]
    assert "<SQLi>" not in body and "&amp;" in body and "&quot;" in body or "&lt;" in body
    assert "C8102E" in xml                          # finding fill (red)


def test_valid_in_docx():
    d = Document()
    assert add_exploration_shapes(d, _GRAPH, "ko") is True
    # the drawing lives in a run of the last paragraph
    assert d.paragraphs[-1].runs
    assert add_exploration_shapes(d, {"nodes": []}, "ko") is False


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
