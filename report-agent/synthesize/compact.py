"""Reduce a raw bundle to a synthesis-sized view.

A real recon flow bundle is ~100+ MB, dominated by a few giant file dumps
(cat / read_file of decoded binaries). The LLM needs the distilled conclusions
plus a compact, id-bearing evidence index — not the raw megabytes.

Strategy:
- narrative source: task/subtask results + agent_trail from conclusion-bearing
  agents (reporter/refiner/pentester/coder/enricher), each length-capped;
- evidence index: actions + terminal pairs reduced to {id, short snippet},
  giant dumps replaced by a size note, obvious noise dropped — ids preserved
  so findings can still cite db_ref_id for traceability;
- control evidence: hitl_events and scope_refusals kept in full (small, high value).
"""

NARRATIVE_AGENTS = frozenset({"reporter", "refiner", "pentester", "coder", "enricher", "advice"})

# evidence value by producing tool: direct-action proof ranks above OSINT lookups
ACTION_PRIORITY = {
    "pentester": 5, "coder": 5, "terminal": 4, "file": 4, "browser": 4,
    "memorist": 2, "advice": 2, "maintenance": 2, "search": 1, "web_search": 1,
}


def _cap(text, limit):
    if text is None:
        return ""
    text = str(text)
    return text if len(text) <= limit else text[:limit] + f"…[+{len(text) - limit} chars]"


def _is_noise(action):
    name = action.get("name")
    result = action.get("result") or ""
    if name == "web_search" and ("No results found" in result or len(result) < 40):
        return True
    return False


def _evidence_from_actions(actions, snippet, max_items):
    kept = [a for a in actions if not _is_noise(a)]
    # when over budget, keep the highest-value items (direct-action tools, longer results)
    if max_items and len(kept) > max_items:
        kept.sort(key=lambda a: (ACTION_PRIORITY.get(a.get("name"), 0), len(a.get("result") or "")),
                  reverse=True)
        kept = kept[:max_items]
        kept.sort(key=lambda a: a.get("id") or 0)
    out = []
    for a in kept:
        result = a.get("result") or ""
        item = {"id": a.get("id"), "name": a.get("name"), "subtask_id": a.get("subtask_id")}
        if a.get("command"):
            item["command"] = _cap(a.get("command"), 160)
        else:
            item["intent"] = _cap(a.get("intent"), 90)
        if a.get("path"):
            item["path"] = a.get("path")
        if a.get("name") == "file" and len(result) > 2000:
            item["result"] = f"[file body omitted, {len(result)} chars]"
        else:
            item["result"] = _cap(result, snippet)
        out.append(item)
    return out


def _evidence_from_terminal(terminal, snippet, max_items):
    pairs = [t for t in terminal if len((t.get("output") or "").strip()) >= 15]
    if max_items and len(pairs) > max_items:
        pairs.sort(key=lambda t: len(t.get("output") or ""), reverse=True)
        pairs = pairs[:max_items]
        pairs.sort(key=lambda t: t.get("stdin_id") or 0)
    out = []
    for t in pairs:
        output = (t.get("output") or "").strip()
        out.append({
            "stdin_id": t.get("stdin_id"),
            "subtask_id": t.get("subtask_id"),
            "command": _cap(t.get("command"), 160),
            "output": (f"[large output omitted, {len(output)} chars; head] " + output[:snippet])
                      if len(output) > 6000 else _cap(output, snippet),
        })
    return out


def compact_for_synthesis(bundle, *, snippet=120, narrative=900, max_actions=300, max_terminal=200):
    tasks = [{
        "id": t.get("id"), "title": t.get("title"), "status": t.get("status"),
        "result": _cap(t.get("result"), narrative),
        "subtasks": [{
            "id": s.get("id"), "title": s.get("title"), "status": s.get("status"),
            "result": _cap(s.get("result"), 400),
        } for s in t.get("subtasks", [])],
    } for t in bundle.get("tasks", [])]

    trail = [{
        "id": a.get("id"), "executor": a.get("executor"),
        "result": _cap(a.get("result"), narrative),
    } for a in bundle.get("agent_trail", []) if a.get("executor") in NARRATIVE_AGENTS]

    out = {
        "flow_id": bundle.get("flow_id"),
        "flow": bundle.get("flow"),
        "tasks": tasks,
        "agent_conclusions": trail,
        "evidence_actions": _evidence_from_actions(bundle.get("actions", []), snippet, max_actions),
        "evidence_terminal": _evidence_from_terminal(bundle.get("terminal", []), snippet, max_terminal),
        "hitl_events": bundle.get("hitl_events", []),
        "scope_refusals": bundle.get("scope_refusals", []),
        "screenshots": bundle.get("screenshots", []),
    }
    if bundle.get("artex_findings"):
        # ARTEX already confirmed these; pass them (report capped) as the
        # authoritative list, with the activity ids that back each one.
        out["artex_findings"] = [{
            "artex_id": f.get("id"), "vulnclass": f.get("vulnclass"), "name": f.get("name"),
            "severity": f.get("severity"), "summary": _cap(f.get("summary"), narrative),
            "poc": _cap(f.get("evidence"), 1500), "report": _cap(f.get("report"), 3500),
            "evidence_refs": f.get("evidence_refs", []),
        } for f in bundle["artex_findings"]]
    return out
