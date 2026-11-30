"""Checklist classification: every finding -> one KPMG checklist item (2.1), judged by
the LLM, validated against the catalog, then codes are renumbered.

  classify(client, findings)   LLM picks division + detailed item per finding.
                               A reply item outside the catalog is retried once; what
                               still does not fit is NOT dropped — it becomes a
                               reference finding listed after all checklist findings.
  apply(doc, decisions, lang)  title := checklist item name, checklist_code/division
                               set, MITRE/CWE/OWASP follow the item; findings ordered
                               by checklist order then risk, codes = <project>-NN, and
                               every code reference (attack paths, coverage, narrative)
                               rewritten to the new code.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor

import checklist as CL
from llm import extract_json

_RISK = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}

SYS = """You are a senior penetration tester filing confirmed findings into the KPMG
inspection checklist for a Korean security assessment report. For EACH finding pick the
single checklist item that names its ROOT weakness — what the finding actually proves —
and the division that item belongs to.

Checklist (division, then its items):
{catalog}

Rules:
- Judge by meaning (what was demonstrated), not by words in the title. A title can be
  vague or misleading; read the status/description/PoC.
- "item" must be one of the item codes above and must belong to "division".
- Classify by the vulnerable MECHANISM, not by its impact: when an injection or
  execution technique is what made it work (SQL/LDAP/XPath/SSI/XXE injection, command
  injection, file inclusion, upload, SSRF, XSS), use that technique's item even if the
  result was an authentication bypass, data leak or account takeover. E.g. login
  bypassed with ' OR 1=1 -- -> WEB.610, not WEB.330.
- Useful distinctions: viewing/changing another user's data or a privileged function
  while logged in as a normal user -> WEB.340; a function/API usable with no or a
  bypassable login -> WEB.330; an admin page reachable from outside -> WEB.370; reading
  arbitrary server files via a parameter -> WEB.230 (directory listing -> WEB.240);
  login messages that reveal whether an account exists -> WEB.120; stack traces / DB
  errors -> WEB.140; version banners -> WEB.160; session not renewed at login -> WEB.440;
  session still valid after logout/timeout -> WEB.430; client-side cookie/token values
  that can be edited to change identity or privilege -> WEB.410.
- If no item genuinely fits, use "item": "NONE" and "division": "NONE". Do not force a
  fit; such findings are reported separately as reference items.
Return JSON only:
{{"results": [{{"key": "<key>", "division": "WEB.300", "item": "WEB.350",
  "reason": "<one short sentence>"}}]}}  — one entry per given key."""


def _cap(s, n):
    s = s or ""
    return s if len(s) <= n else s[:n] + "…"


def _entry(key, f):
    return {"key": key, "title": f.get("title", ""), "type": f.get("type", ""),
            "url": f.get("url", ""), "parameter": f.get("parameter", ""),
            "cwe": (f.get("enrichment") or {}).get("cwe", ""),
            "status": _cap(f.get("status"), 600), "description": _cap(f.get("description"), 700),
            "poc": _cap(next((e.get("excerpt") for e in f.get("evidence", []) if e.get("excerpt")), ""), 300)}


def _check(r):
    """Validated (division, item, reason) or None for NONE/invalid."""
    it = CL.item(r.get("item"))
    if not it:
        return None
    return it["division"], it["code"], str(r.get("reason") or "")


def classify(client, findings, *, chunk=8, workers=4, log=print):
    """-> {index: (division, item, reason) | None}. None = outside the checklist."""
    platforms = ("MOB",) if findings and all(f.get("type") == "Mobile" for f in findings) else \
        ("WEB", "MOB") if any(f.get("type") == "Mobile" for f in findings) else ("WEB",)
    system = SYS.format(catalog=CL.catalog_text(platforms))
    keys = [str(i) for i in range(len(findings))]
    out = {}

    def run(batch):
        got = {}
        user = json.dumps([_entry(k, findings[int(k)]) for k in batch], ensure_ascii=False)
        pending = list(batch)
        for attempt in range(2):
            try:
                res = extract_json(client.complete(system, user)).get("results") or []
            except Exception as e:  # malformed reply -> retry once
                log(f"[classify] reply unusable ({type(e).__name__}); retry {attempt + 1}")
                continue
            bad = []
            for r in res:
                k = str(r.get("key"))
                if k not in pending:
                    continue
                v = _check(r)
                if v:
                    if r.get("division") != v[0]:
                        log(f"[classify] {k}: division {r.get('division')} != item {v[1]}; using {v[0]}")
                    got[k] = v
                    pending.remove(k)
                elif str(r.get("item", "")).upper() == "NONE":
                    got[k] = None          # an explicit "does not fit" is an answer
                    pending.remove(k)
                else:
                    bad.append(f"{k}: '{r.get('item')}' is not a checklist item code")
            if not pending:
                break
            user = (json.dumps([_entry(k, findings[int(k)]) for k in pending], ensure_ascii=False)
                    + "\n\nPrevious reply problems: " + ("; ".join(bad) or "missing keys")
                    + ". Use only item codes from the checklist, or NONE.")
        for k in pending:
            got[k] = None
        return got

    batches = [keys[i:i + chunk] for i in range(0, len(keys), chunk)]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for got in ex.map(run, batches):
            out.update(got)
    return {int(k): v for k, v in out.items()}


def keyword_decisions(findings, classify_fn):
    """No-LLM mode only (--artex-direct): classify_fn(finding) -> item code or None."""
    out = {}
    for i, f in enumerate(findings):
        it = CL.item(classify_fn(f))
        out[i] = (it["division"], it["code"], "keyword") if it else None
    return out


def clean_prefix(code):
    """Project code without the tool name (e.g. 'ARTEX-WEB' -> 'WEB')."""
    parts = [p for p in re.split(r"[-_\s]+", code or "") if p and p.upper() != "ARTEX"]
    return "-".join(parts) or "WEB"


def _replace_codes(text, mapping):
    if not text or not mapping:
        return text
    pat = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
                     + r"(?![0-9])")
    return pat.sub(lambda m: mapping[m.group(0)], text)


def apply(doc, decisions, lang="ko", *, item_enrichment=True, log=print):
    """Set checklist fields from decisions, reorder, renumber, rewrite references."""
    findings = doc.get("findings") or []
    eng = doc.setdefault("engagement", {})
    prefix = clean_prefix(eng.get("project_code"))
    eng["project_code"] = prefix
    ref = CL.OUT_OF_CHECKLIST.get(lang, CL.OUT_OF_CHECKLIST["ko"])
    for i, f in enumerate(findings):
        d = decisions.get(i)
        if d:
            div, code, _reason = d
            f["checklist_code"] = code
            f["division"] = CL.division_label(div, lang)
            f["title"] = CL.name(code, lang)
            if item_enrichment or not f.get("mitre"):
                mitre, enr = CL.enrichment(code)
                if mitre:
                    f["mitre"] = mitre
                elif item_enrichment:
                    f.pop("mitre", None)
                if enr:
                    f["enrichment"] = {**(f.get("enrichment") or {}), **enr}
        else:
            f.pop("checklist_code", None)
            f["division"] = ref
    n_ref = sum(1 for i in range(len(findings)) if not decisions.get(i))
    if n_ref:
        log(f"[classify] {n_ref} finding(s) outside the checklist -> listed last as reference")

    order = sorted(range(len(findings)), key=lambda i: (
        CL.ORDER.get(findings[i].get("checklist_code"), 10_000),
        _RISK.get(findings[i].get("risk_level"), 9), i))
    mapping = {}
    new = []
    for n, i in enumerate(order, 1):
        f = findings[i]
        code = f"{prefix}-{n:02d}"
        if f.get("code"):
            mapping[f["code"]] = code
        f["code"] = code
        new.append(f)
    doc["findings"] = new

    # every place that cites a finding code
    for p in doc.get("attack_paths") or []:
        for s in p.get("steps") or []:
            if s.get("finding_ref") in mapping:
                s["finding_ref"] = mapping[s["finding_ref"]]
            for k in ("movement_scenario", "description"):
                if isinstance(s.get(k), str):
                    s[k] = _replace_codes(s[k], mapping)
    es = doc.get("executive_summary")
    if isinstance(es, dict) and isinstance(es.get("narrative"), str):
        es["narrative"] = _replace_codes(es["narrative"], mapping)
    meta = doc.get("_meta") or {}
    if isinstance(meta.get("artex_coverage"), dict):
        meta["artex_coverage"] = {mapping.get(k, k): v for k, v in meta["artex_coverage"].items()}
    meta["checklist"] = {f["code"]: f.get("checklist_code", "REF") for f in new}
    if meta:
        doc["_meta"] = meta
    return doc


def classify_and_apply(doc, client, lang="ko", *, item_enrichment=True, log=print):
    findings = doc.get("findings") or []
    if not findings:
        return doc
    decisions = classify(client, findings, log=log)
    for i, f in enumerate(findings):
        d = decisions.get(i)
        log(f"[classify] {f.get('code')} '{_cap(f.get('title'), 50)}' -> "
            + (f"{d[1]} ({d[2]})" if d else "REFERENCE"))
    return apply(doc, decisions, lang, item_enrichment=item_enrichment, log=log)
