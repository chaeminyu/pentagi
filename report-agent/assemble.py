"""Deterministic (no-LLM) assembly of an attack-surface + control-evidence doc.

Turns a normalized bundle into a schema-valid findings document that carries the
recon attack surface (assets parsed from the HOST observation blocks) and the
HITL audit trail (approvals + scope refusals), with no findings. Lets a real
report be produced before an LLM key is available.
"""

import re

_HOST_SPLIT = re.compile(r"=+\s*HOST:\s*(\S+)\s*=+")


def _collect_text(bundle: dict) -> str:
    parts = [t.get("output", "") for t in bundle.get("terminal", [])]
    parts += [a.get("result", "") for a in bundle.get("actions", [])]
    return "\n".join(p for p in parts if p)


def extract_assets(bundle: dict) -> list:
    """Parse the recon HOST blocks (DNS/TCP/TLS) into assets[]. Deterministic."""
    text = _collect_text(bundle)
    pieces = _HOST_SPLIT.split(text)
    merged: dict[str, dict] = {}
    # split() yields [pre, host1, body1, host2, body2, ...]
    for i in range(1, len(pieces) - 1, 2):
        host = pieces[i].strip().strip(".")
        body = pieces[i + 1]
        if not re.match(r"^[a-z0-9.-]+$", host):
            continue
        a = merged.setdefault(host, {"host": host, "open_ports": set()})
        m = re.search(r"IN\s+A\s+([\d.]+)", body) or re.search(r"([\d.]+)\s+STREAM", body)
        if m and not a.get("ip"):
            a["ip"] = m.group(1)
        for p in re.findall(r"(\d+)\s+port\s+\[tcp[^\]]*\]\s+succeeded", body):
            a["open_ports"].add(int(p))
        subj = re.search(r"subject=([^\r\n]+)", body)
        iss = re.search(r"issuer=([^\r\n]+)", body)
        na = re.search(r"notAfter=([^\r\n]+)", body)
        if subj or iss or na:
            tls = a.setdefault("tls", {})
            if subj:
                tls["subject"] = subj.group(1).strip()
            if iss:
                tls["issuer"] = iss.group(1).strip()
            if na:
                tls["not_after"] = na.group(1).strip()
            sans = re.findall(r"DNS:([a-z0-9.*-]+)", body)
            if sans:
                tls["san"] = sorted(set(sans))
        code = re.search(r"CURL_HTTP_CODE=(\d+)", body)
        if code and code.group(1) != "000":
            a["http_status"] = code.group(1)

    assets = []
    for idx, host in enumerate(sorted(merged), 1):
        a = merged[host]
        asset = {"asset_id": f"A{idx}", "host": host, "source": "observations (recon)"}
        if a.get("ip"):
            asset["ip"] = a["ip"]
        if a["open_ports"]:
            asset["open_ports"] = sorted(a["open_ports"])
        if a.get("tls"):
            asset["tls"] = a["tls"]
        if a.get("http_status"):
            asset["http_status"] = a["http_status"]
        assets.append(asset)
    return assets


def derive_engagement(bundle: dict) -> dict:
    flow = bundle.get("flow") or {}
    title = flow.get("title") or ""
    client = title.split("_")[0].split(" ")[0] if title else "UNKNOWN"
    return {
        "client": client,
        "project_code": f"{client}-VC",
        "project_title": title,
        "language": flow.get("language") or "Korean",
        "flow_ids": [bundle.get("flow_id")] if bundle.get("flow_id") else [],
    }


def control_only_doc(bundle: dict, engagement: dict | None = None) -> dict:
    eng = engagement or derive_engagement(bundle)
    approvals = [{"id": h.get("id"), "subtask_id": h.get("subtask_id"),
                  "text": h.get("question") or h.get("intent") or ""}
                 for h in bundle.get("hitl_events", [])]
    refusals = [{"id": r.get("id"), "text": r.get("message", "")}
                for r in bundle.get("scope_refusals", [])]
    return {
        "schema_version": "1.0",
        "engagement": eng,
        "assets": extract_assets(bundle),
        "findings": [],
        "control_evidence": {"approvals": approvals, "refusals": refusals},
    }
