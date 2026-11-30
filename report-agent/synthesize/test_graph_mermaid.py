"""Offline tests for the exploration-graph Mermaid builder (item 7).

    python -m synthesize.test_graph_mermaid
"""
from synthesize.graph_mermaid import build

_GRAPH = {
    "nodes": [
        {"id": 141, "kind": "goal", "state": "met", "label": "로그인 SQLi 인증 우회 검증"},
        {"id": 143, "kind": "intent", "state": "done", "label": "페이로드로 인증 우회 시도"},
        {"id": 144, "kind": "finding", "state": "confirmed",
         "label": 'username 파라미터 "\' OR \'1\'=\'1" 인증 우회 [계정 test]'},
        {"id": 145, "kind": "fact", "state": "confirmed", "label": "로그인 폼 구조/서버 정보"},
    ],
    "edges": [
        {"src": 143, "dst": 141, "rel": "spawns"},
        {"src": 144, "dst": 141, "rel": "proves"},
        {"src": 145, "dst": 143, "rel": "derived_from"},
        {"src": 999, "dst": 141, "rel": "proves"},  # dangling: must be dropped
    ],
}


def test_build_shapes_edges_and_sanitizes():
    s = build(_GRAPH, "ko")
    assert s.startswith("flowchart LR")
    assert 'n141(["목표: 로그인 SQLi 인증 우회 검증"])' in s   # goal stadium shape
    assert "n144[[" in s and ":::finding" in s          # finding shape + class
    assert "n143 -->|파생| n141" in s                    # rel translated (spawns→파생)
    assert "999" not in s                                # dangling edge dropped
    # the finding label's quotes/brackets were sanitized away (no raw " or [ ] inside)
    body = "\n".join(l for l in s.splitlines() if l.strip().startswith("n144"))
    assert '"' == body[body.index("[[") + 2] and "[계정" not in body and "'" in body


def test_empty_graph():
    assert build(None, "ko") == ""
    assert build({"nodes": []}, "ko") == ""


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
