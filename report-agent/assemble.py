"""Deterministic (no-LLM) assembly of an attack-surface + control-evidence doc.

Turns a normalized bundle into a schema-valid findings document that carries the
recon attack surface (assets parsed from the HOST observation blocks) and the
HITL audit trail (approvals + scope refusals), with no findings. Lets a real
report be produced before an LLM key is available.
"""

import os
import re

_HOST_SPLIT = re.compile(r"=+\s*HOST:\s*(\S+)\s*=+")

_IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
_FILE_TOKEN = re.compile(r"[\w./-]+\.(?:png|jpg|jpeg|gif|bmp|webp)", re.I)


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


def _collect_images(evidence_dirs) -> list:
    """Image files under one or more dirs (recursive). Each: {path, name}. Dedups by
    basename, since PentAGI mirrors the same evidence file to more than one path."""
    if isinstance(evidence_dirs, str):
        evidence_dirs = [evidence_dirs]
    out, seen = [], set()
    for d in evidence_dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith(_IMG_EXT) and fn not in seen:
                    seen.add(fn)
                    out.append({"path": os.path.join(root, fn), "name": fn})
    return sorted(out, key=lambda x: x["name"])


def evidence_dirs_for_flow(base: str, flow_id) -> list:
    """Flow-scoped evidence dirs under the mounted data tree. Targets the evidence
    subtrees specifically (both the PentAGI mirror flow-<id>/evidence and the
    sandbox /work -> flow-<id>-data/container/.../evidence), so unrelated images
    (e.g. a flow's extracted app resources) are not swept in. Falls back to `base`
    itself for local dev where it already points at one flow's files."""
    if not base:
        return []
    subs = (
        os.path.join("screenshots", str(flow_id)),
        os.path.join(f"flow-{flow_id}", "evidence"),
        os.path.join(f"flow-{flow_id}-data", "container", "work", "evidence"),
        os.path.join(f"flow-{flow_id}-data", "container", "evidence"),
    )
    scoped = [os.path.join(base, s) for s in subs if os.path.isdir(os.path.join(base, s))]
    if scoped:
        return scoped
    # base is a data-volume root (holds flow-*/screenshots trees) but this flow has
    # no evidence -> return nothing rather than sweeping sibling flows. Only when base
    # is a plain folder (local dev, already one flow's files) do we scan it directly.
    try:
        entries = os.listdir(base)
    except OSError:
        return []
    is_volume_root = any(d == "screenshots" or d.startswith("flow-") for d in entries)
    return [] if is_volume_root else [base]


def _iter_subtasks(bundle: dict):
    for t in bundle.get("tasks", []):
        for s in t.get("subtasks", []):
            yield s


def _filename_subtask_index(bundle: dict) -> dict:
    """basename -> subtask_id, from any place a flow records a file it produced
    (subtask results, terminal commands/output, action results)."""
    idx = {}

    def scan(text, sub_id):
        if not text or sub_id is None:
            return
        for m in _FILE_TOKEN.findall(str(text)):
            idx.setdefault(os.path.basename(m), sub_id)

    for s in _iter_subtasks(bundle):
        scan(s.get("result"), s.get("id"))
    for p in bundle.get("terminal", []):
        scan(f"{p.get('command','')}\n{p.get('output','')}", p.get("subtask_id"))
    for a in bundle.get("actions", []):
        scan(f"{a.get('result','')}\n{a.get('path','')}\n{a.get('command','')}", a.get("subtask_id"))
    return idx


def _refid_subtask_index(bundle: dict) -> dict:
    """DB ref id (toolcall / termlog) -> subtask_id, so a finding's evidence
    db_ref_ids map back to the subtasks that produced them."""
    idx = {}
    for a in bundle.get("actions", []):
        if a.get("id") is not None:
            idx[a["id"]] = a.get("subtask_id")
    for p in bundle.get("terminal", []):
        if p.get("stdin_id") is not None:
            idx[p["stdin_id"]] = p.get("subtask_id")
        for oid in p.get("stdout_ids", []) or []:
            idx[oid] = p.get("subtask_id")
    return idx


def _subtask_title(bundle: dict, sub_id) -> str:
    for s in _iter_subtasks(bundle):
        if s.get("id") == sub_id:
            return s.get("title") or ""
    return ""


def attach_evidence_images(bundle: dict, findings: list, evidence_dir: str) -> list:
    """Attach screenshot evidence files to the findings they belong to, in place.

    Matching, best-effort and deterministic:
      1. the subtask that produced the image (filename mentioned in its records)
         maps to a finding whose evidence cites that subtask;
      2. else, with a single finding, attach to it;
      3. else, a filename-token overlap with the finding's url/service/title.
    Returns the images that matched nothing, for an evidence appendix.
    """
    images = _collect_images(evidence_dir)
    if not images:
        return []
    name_sub = _filename_subtask_index(bundle)
    refid_sub = _refid_subtask_index(bundle)
    fsubs = [(f, {refid_sub.get(ev.get("db_ref_id")) for ev in f.get("evidence", [])} - {None})
             for f in findings]

    unmatched = []
    for img in images:
        sub = name_sub.get(img["name"])
        target = None
        if sub is not None:
            # a file the flow actually produced/referenced
            for f, subs in fsubs:
                if sub in subs:
                    target = f
                    break
            if target is None and len(findings) == 1:
                target = findings[0]
        if target is None:
            toks = [t for t in re.split(r"[^a-z0-9]+", img["name"].lower()) if len(t) > 4]
            for f, _subs in fsubs:
                hay = " ".join(str(f.get(k, "")) for k in ("url", "service", "title", "code")).lower()
                if any(t in hay for t in toks):
                    target = f
                    break
        caption = _subtask_title(bundle, sub) or os.path.splitext(img["name"])[0]
        item = {"type": "screenshot", "path": img["path"], "caption": caption}
        if target is not None:
            target.setdefault("evidence", []).append(item)
        else:
            unmatched.append(item)
    return unmatched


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
