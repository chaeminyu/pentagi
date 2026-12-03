"""What to photograph for each finding.

The LLM proposes, per finding: the page to open (live shot), the form fields /
on-page text to box in red, and which PoC evidence to turn into a request/response
card plus the strings to mark in it. Every proposal is validated against the
finding itself so nothing is invented:

  - the live URL must be an http(s) URL that already appears in the finding
    (url / status / description / evidence) and whose host is in scope;
  - card highlights must be literal substrings of the chosen evidence excerpt;
  - field names are plain identifiers.

Anything that fails validation falls back to the deterministic plan (finding.url +
finding.parameter, first PoC excerpt, payload-looking strings).
"""

import json
import re
from urllib.parse import urlsplit

from llm import extract_json

_URL = re.compile(r"https?://[^\s`'\"<>)\]|]+")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-\[\]]{0,63}$")
# payload-ish fragments worth marking in a card when the LLM gives nothing
_PAYLOAD = re.compile(r"('\s*OR\s*'?1'?\s*=\s*'?1'?|<script[^>]*>|onerror=|\.\./|UNION\s+SELECT|"
                      r"HTTP/1\.[01] [0-9]{3}[^\n]*|Set-Cookie:[^\n]*|Location:[^\n]*)", re.I)

SYS = """You plan evidence screenshots for a penetration-test report. For each finding
choose what a reviewer should SEE as proof. Return JSON only:
{"plans": [{"key": "<key>",
  "live_url": "<one http(s) URL copied verbatim from the finding, or empty>",
  "fields": ["<form field / parameter name to box on the page>", ...],
  "page_text": ["<short visible text on that page to box, e.g. an error string>", ...],
  "card_evidence": <index into the finding's evidence list for the request/response card>,
  "card_marks": ["<exact substring of that evidence excerpt to highlight>", ...]}]}
Rules:
- live_url: the vulnerable page itself (a GET-able page such as the form or the page
  that leaks data). Never invent URLs; copy one that appears in the finding.
- The browser only performs GET page loads (plus the test-account login); it never
  re-submits attack payloads. So choose a page that shows the weakness's location
  (form, endpoint, leaked text), and let the card show the payload and response.
- card_marks: payload, decisive response line (status, Location, leaked value).
  Max 4, each copied EXACTLY from the excerpt.
"""


def _host(u):
    try:
        return (urlsplit(u).hostname or "").lower()
    except ValueError:
        return ""


def _finding_text(f):
    parts = [f.get("url", ""), f.get("status", ""), f.get("description", "")]
    parts += [e.get("caption", "") + "\n" + e.get("excerpt", "") for e in f.get("evidence", [])]
    return "\n".join(p for p in parts if p)


def _card_candidates(f):
    """Indexes of evidence items usable as a request/response card."""
    return [i for i, e in enumerate(f.get("evidence", []))
            if e.get("type") in ("termlog", "packet", "file", "agentlog") and (e.get("excerpt") or "").strip()]


def default_plan(f, scope):
    urls = [u.rstrip(".,") for u in _URL.findall(_finding_text(f))]
    urls = [u for u in ([f.get("url")] if f.get("url") else []) + urls if _host(u) in scope]
    cands = _card_candidates(f)
    card = cands[0] if cands else None
    marks = []
    if card is not None:
        ex = f["evidence"][card]["excerpt"]
        marks = list(dict.fromkeys(m.group(0).strip() for m in _PAYLOAD.finditer(ex)))[:4]
    fields = [p.strip() for p in re.split(r"[,/ ]+", f.get("parameter", "")) if _IDENT.match(p.strip())]
    live_urls = list(dict.fromkeys(urls))[:2]   # distinct in-scope pages to photograph
    return {"live_url": urls[0] if urls else "", "live_urls": live_urls,
            "fields": fields[:4], "page_text": [],
            "card_evidence": card, "card_marks": marks, "source": "default"}


def validate(raw, f, scope):
    """LLM proposal -> safe plan (falls back field by field to the default)."""
    base = default_plan(f, scope)
    if not isinstance(raw, dict):
        return base
    text = _finding_text(f)
    out = dict(base, source="llm")
    u = str(raw.get("live_url") or "").strip().rstrip(".,")
    if u and u in text and _host(u) in scope and u.lower().startswith(("http://", "https://")):
        out["live_url"] = u
        out["live_urls"] = list(dict.fromkeys([u] + base["live_urls"]))[:2]
    fields = [str(x).strip() for x in raw.get("fields") or [] if _IDENT.match(str(x).strip())]
    if fields:
        out["fields"] = fields[:4]
    out["page_text"] = [str(x).strip() for x in raw.get("page_text") or []
                        if 2 <= len(str(x).strip()) <= 80][:3]
    ci = raw.get("card_evidence")
    if isinstance(ci, int) and ci in _card_candidates(f):
        out["card_evidence"] = ci
    if out["card_evidence"] is not None:
        ex = f["evidence"][out["card_evidence"]]["excerpt"]
        marks = [str(m) for m in raw.get("card_marks") or [] if str(m).strip() and str(m) in ex]
        if marks:
            out["card_marks"] = marks[:4]
        elif out["card_evidence"] != base["card_evidence"]:
            out["card_marks"] = list(dict.fromkeys(m.group(0).strip() for m in _PAYLOAD.finditer(ex)))[:4]
    return out


def plan(findings, scope, client=None, log=print):
    """-> list of plans, one per finding (same order)."""
    if client is None or not findings:
        return [default_plan(f, scope) for f in findings]
    items = [{"key": str(i), "title": f.get("title"), "url": f.get("url", ""),
              "parameter": f.get("parameter", ""), "status": (f.get("status") or "")[:500],
              "evidence": [{"index": j, "type": e.get("type"), "caption": (e.get("caption") or "")[:120],
                            "excerpt": (e.get("excerpt") or "")[:900]}
                           for j, e in enumerate(f.get("evidence", []))]}
             for i, f in enumerate(findings)]
    try:
        got = extract_json(client.complete(SYS, json.dumps(items, ensure_ascii=False))).get("plans") or []
        by_key = {str(p.get("key")): p for p in got if isinstance(p, dict)}
    except Exception as e:  # unusable reply -> deterministic plans
        log(f"[capture] plan reply unusable ({type(e).__name__}); using default plans")
        by_key = {}
    return [validate(by_key.get(str(i)), f, scope) for i, f in enumerate(findings)]
