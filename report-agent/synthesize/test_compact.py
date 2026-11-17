"""Tests for the synthesis compaction: giant dumps dropped, ids preserved,
noise removed, control evidence kept in full."""

from synthesize.compact import compact_for_synthesis


def _bundle():
    return {
        "flow_id": 3,
        "flow": {"title": "KGC_26 Red-team"},
        "tasks": [{"id": 7, "title": "DLL", "status": "running", "result": "x" * 5000,
                   "subtasks": [{"id": 163, "title": "s", "status": "finished", "result": "ok"}]}],
        "agent_trail": [
            {"id": 1, "executor": "reporter", "result": "conclusion " * 50},
            {"id": 2, "executor": "searcher", "result": "noise search log"},
        ],
        "actions": [
            {"id": 10, "name": "file", "subtask_id": 163, "path": "/work/big.txt",
             "result": "D" * 50000, "intent": "read dump"},
            {"id": 11, "name": "web_search", "result": "No results found", "intent": "x"},
            {"id": 12, "name": "pentester", "result": "finding candidate", "intent": "assess"},
        ],
        "terminal": [{"stdin_id": 1, "subtask_id": 163, "command": "cat big", "output": "Z" * 20000}],
        "hitl_events": [{"id": 736, "question": "scope?"}],
        "scope_refusals": [{"id": 224, "message": "refused out of scope"}],
        "screenshots": [],
    }


def test_giant_file_body_omitted_but_id_kept():
    c = compact_for_synthesis(_bundle())
    f = next(a for a in c["evidence_actions"] if a["id"] == 10)
    assert "omitted" in f["result"] and "D" * 2000 not in f["result"]
    assert f["path"] == "/work/big.txt"


def test_web_search_noise_dropped():
    c = compact_for_synthesis(_bundle())
    assert all(a["id"] != 11 for a in c["evidence_actions"])
    assert any(a["id"] == 12 for a in c["evidence_actions"])


def test_large_terminal_output_capped_head_kept():
    c = compact_for_synthesis(_bundle())
    t = c["evidence_terminal"][0]
    assert "omitted" in t["output"] and len(t["output"]) < 1000


def test_agent_conclusions_filtered_to_narrative_agents():
    c = compact_for_synthesis(_bundle())
    execs = [a["executor"] for a in c["agent_conclusions"]]
    assert "reporter" in execs and "searcher" not in execs


def test_control_evidence_kept_full():
    c = compact_for_synthesis(_bundle())
    assert c["hitl_events"][0]["id"] == 736
    assert c["scope_refusals"][0]["id"] == 224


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
            print(f"FAIL {fn.__name__}: {e}")
    sys.exit(1 if failed else 0)
