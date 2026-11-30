import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import checklist as CL  # noqa: E402
from synthesize import classify as C  # noqa: E402


class MockLLM:
    def __init__(self, fn):
        self.fn, self.calls = fn, []

    def complete(self, system, user):
        self.calls.append(user)
        return self.fn(system, user, len(self.calls))


def _doc():
    return {
        "schema_version": "1.0",
        "engagement": {"client": "ACME", "project_code": "ARTEX-WEB"},
        "findings": [
            {"code": "ARTEX-WEB-01", "title": "Reflected XSS in search", "service": "a", "type": "Web",
             "risk_level": "Medium", "status": "q 파라미터에 스크립트 반영"},
            {"code": "ARTEX-WEB-02", "title": "Weird thing", "service": "a", "type": "Web",
             "risk_level": "High", "status": "체크리스트에 없는 이슈"},
            {"code": "ARTEX-WEB-03", "title": "IDOR on /api/orders", "service": "a", "type": "Web",
             "risk_level": "High", "status": "타 사용자 주문 조회"},
        ],
        "attack_paths": [{"path_id": "AP-1", "name": "p", "steps": [
            {"order": 1, "finding_ref": "ARTEX-WEB-03", "movement_scenario": "ARTEX-WEB-03 후 ARTEX-WEB-01"}]}],
        "executive_summary": {"narrative": "ARTEX-WEB-01 및 ARTEX-WEB-03 확인"},
        "_meta": {"artex_coverage": {"ARTEX-WEB-01": [7], "ARTEX-WEB-02": [8], "ARTEX-WEB-03": [9]}},
    }


def test_catalog_matches_korean_checklist():
    web = [c for c in CL.ITEMS if c.startswith("WEB")]
    mob = [c for c in CL.ITEMS if c.startswith("MOB")]
    assert len(web) == 34 and len(mob) == 14
    assert CL.name("WEB.640") == "XPath Injection" and CL.name("WEB.650") == "XXE Injection"
    assert CL.item("WEB.350")["division"] == "WEB.300"
    assert CL.division_label("MOB.300") == "MOB.300 설정 미흡" and "MOB.500" not in CL.DIVISIONS
    assert CL.name("MOB.410") == "URI Scheme 검증 미흡"


def test_clean_prefix():
    assert C.clean_prefix("ARTEX-WEB") == "WEB"
    assert C.clean_prefix("WEB-ARTEX") == "WEB"
    assert C.clean_prefix("KGC-WEB") == "KGC-WEB"
    assert C.clean_prefix("ARTEX") == "WEB"


def test_classify_retries_invalid_then_reference_last():
    def reply(system, user, n):
        assert "WEB.350" in system and "MOB.110" not in system    # web-only catalog
        if n == 1:
            return json.dumps({"results": [
                {"key": "0", "division": "WEB.300", "item": "WEB.350"},
                {"key": "1", "division": "WEB.300", "item": "WEB.399"},   # not in catalog -> retry
                {"key": "2", "division": "WEB.200", "item": "WEB.340"}]})  # division mismatch -> item wins
        assert '"key": "1"' in user and '"key": "0"' not in user        # only the failed one re-asked
        return json.dumps({"results": [{"key": "1", "division": "NONE", "item": "NONE"}]})

    llm = MockLLM(reply)
    doc = C.classify_and_apply(_doc(), llm, "ko", log=lambda m: None)
    assert len(llm.calls) == 2
    fs = doc["findings"]
    assert [f["code"] for f in fs] == ["WEB-01", "WEB-02", "WEB-03"]
    assert [f.get("checklist_code") for f in fs] == ["WEB.340", "WEB.350", None]  # checklist order, ref last
    assert fs[0]["title"] == "불충분한 인가" and fs[0]["division"] == "WEB.300 취약한 인증 및 권한"
    assert fs[1]["title"] == "Cross Site Script" and fs[1]["mitre"]["technique_id"] == "T1189"
    assert fs[2]["title"] == "Weird thing" and fs[2]["division"] == "체크리스트 외 (참고)"  # kept, not dropped
    # every reference follows the renumbering (old 03 -> 01, old 01 -> 02)
    step = doc["attack_paths"][0]["steps"][0]
    assert step["finding_ref"] == "WEB-01" and step["movement_scenario"] == "WEB-01 후 WEB-02"
    assert doc["executive_summary"]["narrative"] == "WEB-02 및 WEB-01 확인"
    assert doc["_meta"]["artex_coverage"] == {"WEB-02": [7], "WEB-03": [8], "WEB-01": [9]}
    assert doc["engagement"]["project_code"] == "WEB"


def test_unusable_reply_makes_reference_not_crash():
    doc = C.classify_and_apply(_doc(), MockLLM(lambda s, u, n: "not json"), "en", log=lambda m: None)
    assert all("checklist_code" not in f for f in doc["findings"])
    assert {f["division"] for f in doc["findings"]} == {"Outside checklist (reference)"}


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
