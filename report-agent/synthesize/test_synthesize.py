"""Offline tests for the synthesis stage using MockLLM (no network/key).

Verifies evidence grounding (ungrounded findings dropped), schema validation,
and the retry-on-invalid loop.
"""

import json

from llm import MockLLM
from synthesize import synthesize, valid_evidence_ids


def _bundle():
    return {
        "flow_id": 3,
        "flow": {"title": "KGC_26 Red-team", "status": "waiting", "language": "Korean"},
        "tasks": [],
        "actions": [{"id": 1020, "name": "terminal", "result": "18170 port succeeded"}],
        "terminal": [{"stdin_id": 1, "command": "nc -z host 18170", "output": "succeeded", "stdout_ids": [2]}],
        "agent_trail": [],
        "hitl_events": [],
        "scope_refusals": [],
        "screenshots": [],
    }


def _doc(findings):
    return {
        "schema_version": "1.0",
        "engagement": {"client": "KGC", "project_code": "KGC-VC", "language": "Korean"},
        "findings": findings,
    }


_GROUNDED = {
    "code": "KGC-VC-2501", "title": "Non-standard Port Exposure", "service": "drmext5",
    "type": "Network", "risk_level": "Medium", "status": "Port 18170 is open.",
    "evidence": [{"type": "termlog", "db_ref_id": 1020}],
    "mitre": {"tactic_id": "TA0043", "technique_id": "T1595"},
}
_UNGROUNDED = {
    "code": "KGC-VC-2502", "title": "Hallucinated SQLi", "service": "drmext5",
    "type": "Web", "risk_level": "High", "status": "invented",
    "evidence": [{"type": "toolcall", "db_ref_id": 99999}],
    "mitre": {"tactic_id": "TA0001", "technique_id": "T1190"},
}


def test_valid_evidence_ids_collected():
    ids = valid_evidence_ids(_bundle())
    assert {1020, 1, 2} <= ids


def test_ungrounded_finding_dropped():
    reply = json.dumps(_doc([_GROUNDED, _UNGROUNDED]), ensure_ascii=False)
    doc = synthesize(_bundle(), MockLLM(reply))
    codes = [f["code"] for f in doc["findings"]]
    assert codes == ["KGC-VC-2501"], codes
    assert "KGC-VC-2502" in doc["_meta"]["dropped_unsupported_findings"]


def test_retry_recovers_from_invalid_then_valid():
    bad = json.dumps({"schema_version": "1.0", "findings": "not-an-array"})
    good = json.dumps(_doc([_GROUNDED]))
    calls = {"n": 0}

    def reply(system, user):
        calls["n"] += 1
        return good if calls["n"] > 1 else bad

    doc = synthesize(_bundle(), MockLLM(reply), max_retries=2)
    assert calls["n"] == 2 and doc["findings"][0]["code"] == "KGC-VC-2501"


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
