"""LLM refinement for ARTEX tasks: small, checkable calls on top of the
deterministic mapping (ingest.artex.direct_doc).

Why not the one-shot synthesize(): ARTEX already gives confirmed findings, and a
single 70K-token call that must rewrite 20 of them gets lazy (rewrites a few,
invents codes, drifts on taxonomy). Here the LLM only does what needs language
judgement, and every output is validated:

  1. group_duplicates  — one call: ARTEX ids -> groups of the same weakness.
                         Every id exactly once, else fall back to singletons.
  2. write_group       — one call per group: title/status/description/
                         business_impact/solution text only (from the ARTEX
                         reports in that group). Codes, taxonomy, MITRE, risk,
                         evidence and assets stay deterministic.
  3. attack_paths      — one call over the final findings; steps citing an
                         unknown finding code or a malformed MITRE id are dropped.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor

from ingest import artex
from llm import extract_json

_LANG = {"ko": "Korean (한국어)", "en": "English"}
_RISK_ORDER = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
_SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_TA = re.compile(r"^TA[0-9]{4}$")
_T = re.compile(r"^T[0-9]{4}(\.[0-9]{3})?$")


def _cap(s, n):
    s = s or ""
    return s if len(s) <= n else s[:n] + "…"


# ---- 1. duplicates ------------------------------------------------------

GROUP_SYS = """You deduplicate findings from an automated pentest tool. The tool often
reports the SAME weakness several times (same root cause on the same host/application
and endpoint), sometimes under different vulnclass labels or titles.
Each item gives "primary_host" (the application it was found on) and "paths" (endpoints
it involves). Rules:
- Same primary_host AND same weakness (same vulnerable endpoint or same root cause,
  e.g. session ID not renewed on login, a missing header set, the same error leak)
  -> SAME group, even if titles/vulnclass labels differ or one is a "PoC verified" re-report.
- Different primary_host -> different groups.
- Different weakness on the same host -> different groups.
Return JSON only: {"groups": [[id, ...], ...]} — every id exactly once."""

_HOSTPORT = re.compile(r"https?://([A-Za-z0-9.-]+(?::\d+)?)")
_PATHS = re.compile(r"(?<![A-Za-z0-9_.])/[A-Za-z][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)*")


def _primary_host(f, asset_hosts=None):
    hosts = _HOSTPORT.findall(f"{f['summary']}\n{f['evidence']}\n{f['report']}")
    # prefer in-scope hosts (ARTEX assets) over third-party / attacker URLs in the PoC
    scope = {h.split(":")[0] for h in (asset_hosts or {}).values()}
    in_scope = [h for h in hosts if h.split(":")[0] in scope]
    hosts = in_scope or hosts
    if hosts:
        return max(set(hosts), key=lambda h: (f["summary"].find(h) >= 0, hosts.count(h)))
    # no URL in the text: fall back to the ARTEX assets the finding is linked to
    linked = [asset_hosts[a] for a in f.get("asset_ids", []) if a in (asset_hosts or {})]
    return linked[0] if linked else ""


def _asset_hosts(bundle):
    out = {}
    for a in bundle.get("artex", {}).get("assets", []):
        host = a.get("domain") or a.get("ip")
        if host:
            out[a["id"]] = f"{host}:{a['port']}" if a.get("port") else host
    return out


def _paths(f):
    text = re.sub(r"https?://[^\s/]+", "", f"{f['summary']}\n{f['evidence']}")
    seen = []
    for p in _PATHS.findall(text):
        if p not in seen and not p.startswith(("/tmp", "/dev", "/app/data")):
            seen.append(p)
    return seen[:6]


def _merge_same_key(groups, findings, asset_hosts):
    """Deterministic second pass: groups whose findings share host + primary
    endpoint + ARTEX vulnclass are the same weakness, whatever the LLM said."""
    by_id = {f["id"]: f for f in findings}
    first = {}
    for f in findings:
        p = _paths(f)
        h = _primary_host(f, asset_hosts)
        if h and p:
            first.setdefault((h, p[0]), []).append(f["id"])

    def key(i):
        f = by_id[i]
        p = _paths(f)
        h = _primary_host(f, asset_hosts)
        vc = re.sub(r"[^a-z]", "", (f["vulnclass"] or "").lower())
        # a page that leads 3+ findings on one host (e.g. the login page) is too
        # generic to prove two findings are the same weakness — leave those to the LLM
        if not (h and p and vc) or len(first.get((h, p[0]), [])) > 2:
            return None
        return (h, p[0], vc)

    merged, index = [], {}
    for g in groups:
        keys = {key(i) for i in g} - {None}
        target = next((index[k] for k in keys if k in index), None)
        if target is None:
            merged.append(list(g))
            target = len(merged) - 1
        else:
            merged[target].extend(g)
        for k in keys:
            index.setdefault(k, target)
    return merged


def group_duplicates(client, findings, asset_hosts=None):
    items = [{"id": f["id"], "primary_host": _primary_host(f, asset_hosts), "paths": _paths(f),
              "vulnclass": f["vulnclass"], "name": f["name"], "severity": f["severity"],
              "summary": _cap(f["summary"], 400), "poc_head": _cap(f["evidence"], 300)} for f in findings]
    ids = [f["id"] for f in findings]
    host = {it["id"]: it["primary_host"] for it in items}
    user = json.dumps(items, ensure_ascii=False)
    groups, ok = [[i] for i in ids], False
    for _attempt in range(2):
        try:
            got = extract_json(client.complete(GROUP_SYS, user))["groups"]
            got = [[int(i) for i in g] for g in got if g]
        except Exception:  # malformed reply -> retry, then only the deterministic merge
            continue
        if sorted(i for g in got for i in g) != sorted(ids):
            problem = "every id must appear exactly once"
        else:
            mixed = [g for g in got if len({host[i] for i in g if host[i]}) > 1]
            if not mixed:
                groups, ok = got, True
                break
            problem = f"these groups mix different primary_host values, split them: {mixed}"
            groups, ok = got, True  # keep for the host-split fallback below
        user = json.dumps(items, ensure_ascii=False) + f"\n\nYour previous grouping was invalid: {problem}. Return corrected JSON."
    # hard rule: one application per group
    split = []
    for g in groups:
        by_host = {}
        for i in g:
            by_host.setdefault(host[i] or f"?{i}", []).append(i)
        split.extend(by_host.values())
    return _merge_same_key(split, findings, asset_hosts), ok


# ---- 2. per-group text --------------------------------------------------

WRITE_SYS = """You are a senior KPMG penetration-test report writer. You are given one
or more findings an automated tool CONFIRMED (they describe the same weakness).
Write ONE consolidated finding. Use ONLY facts present in the input — never invent
endpoints, parameters, data, or results. Keep technical identifiers verbatim (URLs,
paths, parameter/cookie/header names, class names).
Return JSON only with string fields:
  "title"           — concise finding title
  "status"          — one or two sentences: the condition observed
  "description"     — what the weakness is, where, and how it was verified (several sentences)
  "business_impact" — realistic impact for the business (several sentences)
  "solution"        — concrete remediation steps (several sentences or a short list)
Write every field in the target language."""


def write_group(client, group, lang):
    payload = {"target_language": _LANG.get(lang, _LANG["ko"]), "findings": [{
        "vulnclass": f["vulnclass"], "name": f["name"], "severity": f["severity"],
        "summary": f["summary"], "poc": _cap(f["evidence"], 1500), "report": _cap(f["report"], 5000),
    } for f in group]}
    out = extract_json(client.complete(WRITE_SYS, json.dumps(payload, ensure_ascii=False)))
    return {k: str(out[k]).strip() for k in ("title", "status", "description", "business_impact", "solution")
            if isinstance(out.get(k), str) and out[k].strip()}


def _merge_mapped(mapped):
    """Deterministic merge of several mapped findings (first = primary)."""
    base = dict(mapped[0])
    base["risk_level"] = min((m["risk_level"] for m in mapped), key=lambda r: _RISK_ORDER.get(r, 9))
    ev, seen = [], set()
    for m in mapped:
        for e in m.get("evidence", []):
            key = (e.get("db_ref_id"), e.get("excerpt", "")[:80])
            if key not in seen:
                seen.add(key)
                ev.append(e)
    base["evidence"] = ev[:5]
    aff = sorted({a for m in mapped for a in m.get("affected_assets", [])})
    if aff:
        base["affected_assets"] = aff
    return base


# ---- 3. attack paths + exec summary --------------------------------------

PATHS_SYS = """You are a KPMG red-team lead. From the final findings list, build realistic
attack paths (kill-chains) that chain findings together, mapped to MITRE ATT&CK, and a
short executive-summary narrative. Use ONLY the given findings; reference them by code.
Return JSON only:
{"narrative": "<3-5 sentences>",
 "attack_paths": [{"path_id": "AP-1", "name": "...", "recommendations": ["..."],
   "steps": [{"order": 1, "finding_ref": "<code>", "movement_scenario": "...",
              "mitre": {"tactic_id": "TA####", "tactic_name": "...", "technique_id": "T####[.###]", "technique_name": "..."}}]}]}
1-3 paths. Write all text in the target language."""


def attack_paths(client, findings, lang):
    payload = {"target_language": _LANG.get(lang, _LANG["ko"]), "findings": [{
        "code": f["code"], "title": f["title"], "risk_level": f["risk_level"], "url": f.get("url", ""),
        "status": _cap(f.get("status"), 300), "mitre": f.get("mitre"),
    } for f in findings]}
    out = extract_json(client.complete(PATHS_SYS, json.dumps(payload, ensure_ascii=False)))
    codes = {f["code"] for f in findings}
    paths = []
    for i, p in enumerate(out.get("attack_paths") or [], 1):
        steps = []
        for s in p.get("steps") or []:
            if s.get("finding_ref") not in codes:
                continue
            step = {"order": len(steps) + 1, "finding_ref": s["finding_ref"]}
            m = s.get("mitre") or {}
            if _TA.match(str(m.get("tactic_id", ""))) and _T.match(str(m.get("technique_id", ""))):
                step["mitre"] = {k: str(m[k]) for k in ("tactic_id", "tactic_name", "technique_id", "technique_name")
                                 if m.get(k)}
            for k in ("movement_scenario", "description"):
                if isinstance(s.get(k), str) and s[k].strip():
                    step[k] = s[k].strip()
            steps.append(step)
        if steps and p.get("name"):
            path = {"path_id": f"AP-{i}", "name": str(p["name"]), "steps": steps}
            recs = [str(r) for r in (p.get("recommendations") or []) if str(r).strip()]
            if recs:
                path["recommendations"] = recs
            paths.append(path)
    narrative = out.get("narrative") if isinstance(out.get("narrative"), str) else ""
    return paths, narrative.strip()


# ---- orchestration --------------------------------------------------------

def refine(bundle, client, lang="ko", workers=4, log=print):
    fs = bundle.get("artex_findings", [])
    by_id = {f["id"]: f for f in fs}
    eng = artex.engagement(bundle, lang)
    assets, asset_map = artex._assets(bundle)

    groups, ok = group_duplicates(client, fs, _asset_hosts(bundle))
    log(f"[artex-refine] {len(fs)} ARTEX findings -> {len(groups)} group(s)"
        + ("" if ok else " (grouping reply invalid; kept all separate)"))
    # within a group: most severe first, then the one with the longest report
    groups = [sorted((by_id[i] for i in g),
                     key=lambda f: (_SEV_ORDER.get(f["severity"], 4), -len(f["report"])))
              for g in groups]
    groups.sort(key=lambda g: (_SEV_ORDER.get(g[0]["severity"], 4), g[0]["id"]))

    def build(idx_group):
        idx, group = idx_group
        code = f"{eng['project_code']}-{idx:02d}"
        mapped = [artex.map_finding(f, bundle, code, asset_map, lang) for f in group]
        fd = _merge_mapped(mapped)
        try:
            fd.update(write_group(client, group, lang))
        except Exception as e:  # keep the deterministic text for this group
            log(f"[artex-refine] text for {code} kept deterministic: {type(e).__name__}")
        return fd, [f["id"] for f in group]

    with ThreadPoolExecutor(max_workers=workers) as ex:
        built = list(ex.map(build, enumerate(groups, 1)))
    findings = [b[0] for b in built]
    coverage = {b[0]["code"]: b[1] for b in built}

    doc = {"schema_version": "1.0", "engagement": eng, "assets": assets, "findings": findings,
           "exploration_graph": (bundle.get("artex") or {}).get("graph"),
           "_meta": {"mode": "artex-refine", "artex_coverage": coverage}}
    # checklist item per finding (LLM), then codes renumbered in checklist order —
    # before attack paths so the paths cite the final codes
    from synthesize.classify import classify_and_apply
    doc = classify_and_apply(doc, client, lang, log=log)
    findings = doc["findings"]
    try:
        paths, narrative = attack_paths(client, findings, lang)
        if paths:
            doc["attack_paths"] = paths
        if narrative:
            doc["executive_summary"] = {"narrative": narrative}
    except Exception as e:
        log(f"[artex-refine] attack paths skipped: {type(e).__name__}")
    return doc
