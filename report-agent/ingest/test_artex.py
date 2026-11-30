"""Offline tests for the ARTEX adapter (synthetic data only — no client data).

    python -m ingest.test_artex
"""

import json

from ingest import artex
from llm import MockLLM


def _raw():
    t0 = "2026-01-01T10:00:00+00:00"
    return {
        "source": "artex",
        "task": {"id": 5, "name": "ACME Web Test", "description": "target https://app.acme.test/",
                 "goal": "find vulns", "status": "done", "company": None,
                 "first_run_at": t0, "completed_at": "2026-01-01T11:00:00+00:00", "created_at": t0},
        "llm_model": "gpt-4.1",
        "nodes": [
            {"id": 10, "kind": "intent", "payload": {"summary": "login recon"}, "state": "done",
             "origin": "planner", "owner": "work#1"},
            {"id": 11, "kind": "fact", "payload": {"text": "login sets SESSION cookie"}, "origin": "work#1"},
        ],
        "findings": [
            {"id": 1, "node_id": 20, "vulnclass": "Session Fixation", "name": "Session fixation",
             "severity": "critical", "summary": "SESSION unchanged after login at https://app.acme.test/mb/login",
             "evidence": "curl https://app.acme.test/mb/loginProcess -> SESSION same", "worker": "work#1",
             "asset_ids": [100], "status": "pending", "created_at": "2026-01-01T10:20:00+00:00",
             "report": "## 개요\n\n세션 고정.\n\n## 영향 및 위험도\n\n| a | b |\n|---|---|\n| **심각도** | High |\n\n"
                       "## 수정 권고사항\n\n로그인 시 세션 재발급.\n\n## 증거\n\nstep_id: 501\n"},
            {"id": 2, "node_id": 21, "vulnclass": "Information Disclosure", "name": "Stack trace leak",
             "severity": "low", "summary": "500 shows java exception on https://app.acme.test/x",
             "evidence": "GET /api/fooBar -> java.lang.NullPointerException", "worker": "work#1",
             "asset_ids": [], "status": "pending", "created_at": "2026-01-01T10:30:00+00:00", "report": ""},
        ],
        "traffic": [],
        "activity": [
            {"id": 500, "node_id": 10, "worker": "work#1", "kind": "tool_use", "tool": "Bash",
             "tool_use_id": "u1", "summary": "Bash", "detail": json.dumps({"command": "curl -I https://app.acme.test/mb/login"}),
             "created_at": "2026-01-01T10:05:00+00:00"},
            {"id": 501, "node_id": 10, "worker": "work#1", "kind": "tool_result", "tool": "Bash",
             "tool_use_id": "u1", "summary": "ok", "detail": "\x1b[1mSet-Cookie: SESSION=abc\x1b[0m",
             "created_at": "2026-01-01T10:05:01+00:00"},
            {"id": 502, "node_id": 10, "worker": "work#1", "kind": "tool_use", "tool": "Bash",
             "tool_use_id": "u2", "summary": "Bash", "detail": json.dumps({"command": "curl https://app.acme.test/api/fooBar"}),
             "created_at": "2026-01-01T10:25:00+00:00"},
            {"id": 503, "node_id": 10, "worker": "work#1", "kind": "tool_result", "tool": "Bash",
             "tool_use_id": "u2", "summary": "500", "detail": "HTTP 500 java.lang.NullPointerException at com.acme",
             "created_at": "2026-01-01T10:25:01+00:00"},
            {"id": 504, "node_id": 10, "worker": "work#1", "kind": "tool_use", "tool": "TodoWrite",
             "tool_use_id": "u3", "summary": "todo", "detail": "{}", "created_at": "2026-01-01T10:26:00+00:00"},
            {"id": 505, "node_id": 10, "worker": "work#1", "kind": "text", "summary": "done recon",
             "detail": "login recon finished", "created_at": "2026-01-01T10:27:00+00:00"},
        ],
        "assets": [
            {"id": 100, "type": "service", "domain": "app.acme.test", "port": 443, "url": "https://app.acme.test",
             "status_code": 200, "page_title": "ACME", "technologies": ["Java"]},
            {"id": 101, "type": "endpoint", "domain": "app.acme.test", "port": 443,
             "url": "https://app.acme.test/mb/login", "technologies": []},
        ],
        "scope": [],
    }


def test_normalize_pairs_and_filters():
    b = artex.normalize(_raw())
    assert b["source"] == "artex" and b["flow_id"] == 5
    assert [t["stdin_id"] for t in b["terminal"]] == [500, 502]
    assert b["terminal"][0]["stdout_ids"] == [501]
    assert "\x1b" not in b["terminal"][0]["output"]
    assert b["actions"] == []  # TodoWrite is control, Bash goes to terminal
    assert b["tasks"][0]["subtasks"][0]["result"] == "login recon finished"
    assert len(b["artex_findings"]) == 2


def test_evidence_refs_step_id_then_heuristic():
    b = artex.normalize(_raw())
    f1, f2 = b["artex_findings"]
    assert f1["evidence_refs"] == [501]          # explicit step_id citation
    assert f2["evidence_refs"] == [502]          # same worker, time window, path overlap


def test_direct_doc_is_schema_valid():
    import jsonschema
    from pathlib import Path
    schema = json.loads((Path(__file__).resolve().parent.parent / "schema" / "findings.schema.json")
                        .read_text(encoding="utf-8"))
    doc = artex.direct_doc(artex.normalize(_raw()), "ko")
    jsonschema.validate({k: v for k, v in doc.items() if not k.startswith("_")}, schema)
    leak, fix = doc["findings"]                     # checklist order: WEB.140 before WEB.440
    assert [leak["code"], fix["code"]] == ["WEB-01", "WEB-02"]   # no "ARTEX" in the code
    assert fix["risk_level"] == "High" and fix["checklist_code"] == "WEB.440"
    assert fix["title"] == "세션 고정" and fix["division"] == "WEB.400 불충분한 세션관리"
    assert leak["checklist_code"] == "WEB.140" and leak["title"] == "에러 메시지 노출"
    assert "세션 재발급" in fix["solution"] and fix["affected_assets"] == ["A1"]
    assert leak["solution"].startswith("[표준 권고]")  # empty ARTEX report -> labelled guidance
    assert doc["assets"][0]["notes"].endswith("endpoints: 1")


def test_llm_path_merges_and_backfills():
    from synthesize import synthesize
    b = artex.normalize(_raw())
    seen = {}

    def reply(system, user):
        seen["artex"] = "SOURCE = ARTEX" in system and '"artex_findings"' in user
        return json.dumps({
            "schema_version": "1.0",
            "engagement": {"client": "ACME", "project_code": "ARTEX-WEB", "language": "Korean"},
            "findings": [{
                "code": "ARTEX-WEB-01", "title": "세션 고정", "service": "app.acme.test", "type": "Web",
                "risk_level": "High", "status": "세션 미갱신",
                "evidence": [{"type": "termlog", "db_ref_id": 501}],
                "mitre": {"tactic_id": "TA0006", "technique_id": "T1539"}}],
            "_artex_coverage": {"ARTEX-WEB-01": [1]},   # model "forgot" finding 2
        })

    doc = synthesize(b, MockLLM(reply), lang="ko")
    assert seen["artex"]
    assert doc["_meta"]["artex_coverage"] == {"ARTEX-WEB-01": [1]}
    doc, added = artex.backfill(doc, b, "ko")
    assert added == [2] and len(doc["findings"]) == 2
    assert doc["findings"][1]["code"] == "ARTEX-WEB-02"


def _refine_client(groups_reply):
    def reply(system, user):
        if system.startswith("You deduplicate"):
            return groups_reply
        if system.startswith("You are a senior penetration tester filing"):
            return json.dumps({"results": [{"key": "0", "division": "WEB.400", "item": "WEB.440",
                                            "reason": "session id not renewed at login"},
                                           {"key": "1", "division": "WEB.100", "item": "WEB.140"}]})
        if system.startswith("You are a senior KPMG"):
            return json.dumps({"title": "통합 제목", "status": "상태", "description": "설명",
                               "business_impact": "영향", "solution": "조치"})
        return json.dumps({"narrative": "요약", "attack_paths": [{
            "name": "경로", "steps": [
                {"finding_ref": "WEB-01", "mitre": {"tactic_id": "TA0006", "technique_id": "T1539"}},
                {"finding_ref": "NOPE-99"},                                   # unknown code -> dropped
                {"finding_ref": "WEB-01", "mitre": {"tactic_id": "bad", "technique_id": "T1"}}]}]})
    return MockLLM(reply)


def test_refine_merges_and_validates():
    from synthesize.artex_refine import refine
    b = artex.normalize(_raw())
    doc = refine(b, _refine_client('{"groups": [[1, 2]]}'), "ko", log=lambda m: None)
    assert len(doc["findings"]) == 1
    f = doc["findings"][0]
    assert f["code"] == "WEB-01" and f["risk_level"] == "High"
    assert f["checklist_code"] == "WEB.440" and f["title"] == "세션 고정"   # LLM-judged item name
    assert f["status"] == "상태"                                         # LLM-written text kept
    assert f["mitre"]["technique_id"] == "T1539"                         # follows the item
    assert doc["_meta"]["artex_coverage"] == {"WEB-01": [1, 2]}
    steps = doc["attack_paths"][0]["steps"]
    assert [s["order"] for s in steps] == [1, 2] and "mitre" not in steps[1]
    assert doc["executive_summary"]["narrative"] == "요약"


def test_refine_splits_cross_host_groups():
    from synthesize.artex_refine import group_duplicates
    raw = _raw()
    other = dict(raw["findings"][1], id=3, summary="same leak on https://other.acme.test/x")
    raw["findings"].append(other)
    raw["assets"].append({"id": 102, "type": "service", "domain": "other.acme.test", "port": None})
    b = artex.normalize(raw)
    calls = {"n": 0}

    def reply(system, user):
        calls["n"] += 1
        return '{"groups": [[1], [2, 3]]}'   # always mixes app.acme.test and other.acme.test
    groups, _ = group_duplicates(MockLLM(reply), b["artex_findings"],
                                 {100: "app.acme.test:443", 102: "other.acme.test"})
    assert calls["n"] == 2                          # one corrective retry
    assert sorted(map(sorted, groups)) == [[1], [2], [3]]


def test_refine_rejects_bad_grouping():
    from synthesize.artex_refine import refine
    b = artex.normalize(_raw())
    doc = refine(b, _refine_client('{"groups": [[1]]}'), "ko", log=lambda m: None)  # id 2 missing
    assert len(doc["findings"]) == 2


def test_tidy_output_http_html():
    raw = ("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<!DOCTYPE html>\n<html>\n<head>\n"
           "  <meta charset=\"utf-8\">\n  <title>x</title>\n  <script>var a=1;</script>\n</head>\n"
           "<body>\n\n\n    <h1>Login</h1>\n    <form action=\"/login\">\n</body>\n</html>\n")
    out = artex.tidy_output(raw)
    assert out.splitlines()[0] == "HTTP/1.1 200 OK"
    assert "<h1>Login</h1>" in out and "<form action=\"/login\">" in out
    assert "<meta" not in out and "<script" not in out and "<head" not in out and "<html" not in out
    assert "\n\n\n" not in out
    capped = artex.tidy_output("\n".join(f"line {i}" for i in range(100)), max_lines=10)
    assert capped.splitlines()[-1] == "… (90줄 생략)"
    assert artex.tidy_command("cd /app/data/tasks/16 && curl -s http://a/") == "curl -s http://a/"
    script = "cd /app/data/tasks/19/i143; U=https://h/lab/login.jsp\nrm -f cj; curl -sk -c cj $U"
    assert artex.command_caption(script) == "터미널 실행 결과 (https://h/lab/login.jsp)"
    assert artex.command_caption("cd /x; curl -s http://a/") == "curl -s http://a/"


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
