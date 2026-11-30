"""Synthesis stage: the single AI step.

An LLM reads the normalized evidence bundle and writes a findings document that
conforms to schema/findings.schema.json. Three guardrails keep it honest:
  1. every finding must cite evidence db_ref_id(s) that exist in the bundle
     (findings with no valid evidence are dropped — anti-hallucination);
  2. the output is validated against the JSON schema, with a bounded retry
     that feeds the validation error back to the model;
  3. the model is told to report only what the evidence supports.
"""

import json
from pathlib import Path

from llm import extract_json
from synthesize.compact import compact_for_synthesis

HERE = Path(__file__).resolve().parent.parent
_SCHEMA_PATH = HERE / "schema" / "findings.schema.json"

SYSTEM_PROMPT = """\
You are a senior penetration-test report writer at KPMG. You convert a normalized
evidence bundle from an automated pentest into a structured findings document.

OUTPUT: a single JSON object conforming to the provided schema. No prose outside JSON.

RULES:
- Report ONLY what the evidence supports. Do not invent facts. BUT do not leave the
  report empty: a recon/static-analysis flow still yields findings — include
  CANDIDATE / UNCONFIRMED findings (risk_level Info or Low) for notable observations
  such as non-standard open ports, exposed services/portals, outdated or weak TLS,
  information disclosure, and code-level weaknesses surfaced by static analysis
  (e.g. DLL reverse engineering). For these, set status to describe it as a candidate
  requiring validation (Fact vs Unconfirmed), not a confirmed exploit.
- Mine agent_conclusions (pentester/reporter/refiner results) and evidence_terminal
  for these findings. Aim for several findings when the evidence has them.
- Every finding MUST include at least one evidence[] item whose db_ref_id is an id
  present in the bundle (action id, terminal stdin id, agentlog id, or screenshot id),
  AND a concrete evidence[].excerpt (the command output or code snippet that shows it).
- Fill description, business_impact, and solution with real detail (several sentences).
- risk_level in {High, Medium, Low, Info}. Leave checklist_code/division out: the
  checklist item is judged in a separate, validated step downstream.
- Map each finding to MITRE ATT&CK (tactic_id TA####, technique_id T####[.###]).
- Build attack_paths[] as MITRE ATT&CK kill-chains referencing finding codes. Do NOT
  build assets[] or control_evidence — those are added deterministically downstream.
- finding.code uses the engagement project_code prefix + a sequential number.
- Write EVERY human-readable text field in the target language stated at the top of
  the user message: title, status, description, business_impact, solution, and each
  attack path's name, movement_scenario and recommendations. This is mandatory even
  when the evidence is in another language.
- Keep technical identifiers verbatim (CVE, IPs, ports, hostnames, tool names, codes,
  MITRE tactic/technique IDs, URLs, parameter names, HTTP headers).
"""

ARTEX_DIRECTIVE = """
SOURCE = ARTEX. The bundle's artex_findings[] are findings ARTEX already CONFIRMED.
They are the authoritative list — overriding the candidate-finding rule above:
- Do NOT add findings that are not in artex_findings[]. Do NOT drop any.
- ARTEX often reports the same weakness several times (same vulnclass + same host +
  same endpoint/root cause). MERGE such duplicates into ONE finding; otherwise keep
  them separate. Use the most complete report as the basis.
- risk_level: critical/high -> High, medium -> Medium, low -> Low (take the highest of
  merged items).
- Each finding's evidence[] must cite db_ref_id values from that ARTEX finding's
  evidence_refs (or other ids in the bundle that show the same thing), and put the PoC
  in excerpt.
- Also output a top-level "_artex_coverage" object: { "<finding.code>": [artex_id, ...] }
  listing which ARTEX finding ids each of your findings covers. Every artex_id must
  appear exactly once.
"""

_LANG_NAME = {"ko": "Korean (한국어)", "en": "English"}


def valid_evidence_ids(bundle: dict) -> set:
    ids = set()
    for a in bundle.get("actions", []):
        ids.add(a.get("id"))
    for t in bundle.get("terminal", []):
        ids.add(t.get("stdin_id"))
        ids.update(t.get("stdout_ids", []) or [])
    for tr in bundle.get("agent_trail", []):
        ids.add(tr.get("id"))
    for s in bundle.get("screenshots", []):
        ids.add(s.get("id"))
    for h in bundle.get("hitl_events", []):
        ids.add(h.get("id"))
    ids.discard(None)
    return ids


def _ground(doc: dict, bundle: dict):
    """Drop findings with no evidence id that exists in the bundle. Returns (doc, dropped)."""
    valid = valid_evidence_ids(bundle)
    findings = doc.get("findings", [])
    if not isinstance(findings, list):
        return doc, []  # malformed; let schema validation catch and trigger retry
    kept, dropped = [], []
    for f in findings:
        refs = [e.get("db_ref_id") for e in f.get("evidence", []) if e.get("db_ref_id") is not None]
        if refs and any(r in valid for r in refs):
            kept.append(f)
        else:
            dropped.append(f.get("code") or f.get("title"))
    doc["findings"] = kept
    return doc, dropped


def _validate(doc: dict):
    import jsonschema

    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(doc, schema)


def _build_user_prompt(bundle, schema_hint, lang="ko"):
    from config import compact_config
    compact = compact_for_synthesis(bundle, **compact_config())
    lang_name = _LANG_NAME.get(lang, _LANG_NAME["ko"])
    directive = (
        f"TARGET LANGUAGE: {lang_name}. Write every human-readable field (title, status, "
        f"description, business_impact, solution, attack-path name/movement_scenario/"
        f"recommendations) in {lang_name}. Keep technical identifiers verbatim.\n\n"
    )
    return (
        directive +
        "SCHEMA (produce JSON matching this):\n" + schema_hint +
        "\n\nEVIDENCE BUNDLE:\n" + json.dumps(compact, ensure_ascii=False, default=str)
    )


def synthesize(bundle: dict, client, *, lang: str = "ko", max_retries: int = 2, validate: bool = True) -> dict:
    schema_hint = _SCHEMA_PATH.read_text(encoding="utf-8")
    user = _build_user_prompt(bundle, schema_hint, lang)
    system = SYSTEM_PROMPT + (ARTEX_DIRECTIVE if bundle.get("source") == "artex" else "")
    last_err = None
    for attempt in range(max_retries + 1):
        reply = client.complete(system, user)
        doc = extract_json(reply)
        doc.setdefault("schema_version", "1.0")
        coverage = doc.pop("_artex_coverage", None)
        doc, dropped = _ground(doc, bundle)
        doc.setdefault("_meta", {})["dropped_unsupported_findings"] = dropped
        if coverage is not None:
            doc["_meta"]["artex_coverage"] = coverage
        if not validate:
            return doc
        try:
            _validate({k: v for k, v in doc.items() if k != "_meta"})
            return doc
        except Exception as e:  # jsonschema.ValidationError and friends
            last_err = str(e).splitlines()[0]
            user = (
                _build_user_prompt(bundle, schema_hint, lang)
                + f"\n\nYour previous output failed schema validation: {last_err}\n"
                "Return corrected JSON only."
            )
    raise RuntimeError(f"synthesis failed schema validation after retries: {last_err}")
