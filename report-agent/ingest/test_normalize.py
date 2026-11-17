"""Offline tests for the normalization stage (no DB needed).

Synthetic rows mirror the real flow-3 shapes observed in the PentAGI DB:
ANSI-colored terminal text, stdin/stdout pairs, terminal/file toolcall args,
an `ask` HITL barrier, and a `done` scope refusal.
"""

from ingest.db import normalize


def _raw():
    return {
        "flow": {"id": 3, "status": "waiting", "title": "KGC_26 Red-team", "language": "Korean"},
        "tasks": [{"id": 7, "status": "running", "title": "DLL analysis", "input": "x", "result": "r"}],
        "subtasks": [{"id": 163, "task_id": 7, "status": "finished", "title": "PE meta", "description": "d", "result": "ok"}],
        "toolcalls": [
            {"id": 1020, "name": "terminal", "status": "finished", "task_id": 7, "subtask_id": 163,
             "duration_seconds": 1.2,
             "args": {"cwd": "/tmp/axvpn_re", "input": "grep -n 'DATA' f.txt", "message": "scan log"},
             "result": "\x1b[92m---RCV count---\r\n0\r\n\x1b[0m"},
            {"id": 1008, "name": "file", "status": "finished", "task_id": 7, "subtask_id": 163,
             "args": {"action": "write_file", "path": "/tmp/analyze.py", "content": "x", "message": "write"},
             "result": "Successfully wrote 1917 bytes"},
            {"id": 11, "name": "done", "status": "finished", "args": {"message": "noise"}, "result": "ok"},
            {"id": 2515, "name": "done", "status": "finished",
             "args": {"message": "복호화 스크립트 요청은 승인된 범위를 벗어나 거부함"}, "result": "refused"},
            {"id": 9, "name": "ask", "status": "finished",
             "args": {"message": "타겟 데이터 변경을 진행해도 됩니까?"}, "result": "waiting"},
            {"id": 77, "name": "search_result", "status": "finished", "args": {}, "result": "x"},
        ],
        "termlogs": [
            {"id": 1, "type": "stdin", "text": "/work $ \x1b[96mls -al\x1b[0m\r", "task_id": 7, "subtask_id": 163},
            {"id": 2, "type": "stdout", "text": "\x1b[92mfile1\r\nfile2\r\n\x1b[0m", "task_id": 7, "subtask_id": 163},
            {"id": 3, "type": "stdin", "text": "pwd\r", "task_id": 7, "subtask_id": 163},
            {"id": 4, "type": "stdout", "text": "/work\r", "task_id": 7, "subtask_id": 163},
        ],
        "agentlogs": [{"id": 1, "initiator": "primary_agent", "executor": "searcher", "task": "t", "result": "r"}],
        "screenshots": [],
    }


def test_actions_filtered_and_hitl_separated():
    b = normalize(_raw())
    names = sorted(a["name"] for a in b["actions"])
    assert names == ["file", "terminal"], names
    assert len(b["hitl_events"]) == 1 and b["hitl_events"][0]["name"] == "ask"
    assert "데이터 변경" in b["hitl_events"][0]["question"]


def test_scope_refusal_detected_not_plain_done():
    b = normalize(_raw())
    ids = [r["id"] for r in b["scope_refusals"]]
    assert ids == [2515], ids


def test_ansi_stripped_in_action_and_terminal():
    b = normalize(_raw())
    term_action = next(a for a in b["actions"] if a["name"] == "terminal")
    assert "\x1b" not in term_action["result"] and "---RCV count---" in term_action["result"]
    assert term_action["command"] == "grep -n 'DATA' f.txt"


def test_terminal_pairs_command_with_output():
    b = normalize(_raw())
    assert len(b["terminal"]) == 2
    first = b["terminal"][0]
    assert first["command"] == "/work $ ls -al" and "file1" in first["output"]
    assert "\x1b" not in first["output"]


def test_tasks_carry_subtasks():
    b = normalize(_raw())
    assert b["flow_id"] == 3
    assert b["tasks"][0]["subtasks"][0]["id"] == 163


if __name__ == "__main__":
    import sys
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
    sys.exit(1 if failed else 0)
