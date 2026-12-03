"""Evidence screenshots for the report (runs after the findings are final).

Per finding (max 2 images): one live screenshot of the vulnerable page with the
relevant fields / text boxed in red, and one request/response card built from the
PoC evidence. When the live shot fails (login refused, timeout, out of scope) the
card still gives the finding its picture. Images are written to ``out_dir``
(cli.py: ``<report>_shots/`` next to the docx) and kept: they are evidence, and
every deletion is left to a person (manager's rule, 2026-11-30). The report API
also uploads them to S3 next to the docx.

Limits (agreed 2026-11-30): <=1200 px wide, live JPEG q75 / card PNG, 2 per finding,
40 per report, 20 s per page, 5 min for the whole stage.
"""

import json
import os
import tempfile
import time
from urllib.parse import urlsplit

from . import plan as P

PER_FINDING = 8           # the report shows the table + several captioned figures per finding
PER_REPORT = 60
STAGE_TIMEOUT_S = 300
CARD_LINES = 48           # card shows this many excerpt lines (browser._card_html)


def scope_hosts(doc):
    hosts = set()
    for s in (doc.get("engagement") or {}).get("scope") or []:
        h = urlsplit(s.get("url_or_target") or "").hostname
        if h:
            hosts.add(h.lower())
    if not hosts:  # no declared scope: the hosts the findings themselves name
        for f in doc.get("findings") or []:
            h = urlsplit(f.get("url") or "").hostname
            if h:
                hosts.add(h.lower())
    return hosts


def load_auth(path):
    if not path:
        return None
    with open(path, encoding="utf-8") as fh:
        a = json.load(fh)
    missing = [k for k in ("login_url", "username", "password") if not a.get(k)]
    if missing:
        raise ValueError(f"capture auth file lacks {missing}")
    return a


def _labels(lang):
    return ({"live": "취약 화면", "card": "요청·응답 증빙"} if lang == "ko"
            else {"live": "Vulnerable page", "card": "Request/response evidence"})


def capture_findings(doc, client=None, *, auth=None, lang="ko", out_dir=None, log=print,
                     session_factory=None):
    """Adds {"type":"screenshot","path":...} evidence to findings. Returns the temp dir."""
    findings = doc.get("findings") or []
    scope = scope_hosts(doc)
    out_dir = out_dir or tempfile.mkdtemp(prefix="shots-")
    os.makedirs(out_dir, exist_ok=True)
    if not findings:
        return out_dir
    plans = P.plan(findings, scope, client, log=log)
    lab = _labels(lang)
    started = time.monotonic()
    total = 0
    stats = {"live": 0, "card": 0, "live_failed": 0, "bytes": 0}

    if session_factory is None:
        from .browser import Session as session_factory
    sess = session_factory(scope, log=log)
    try:
        logged_in = None
        for f, pl in zip(findings, plans):
            if total >= PER_REPORT:
                log(f"[capture] report cap {PER_REPORT} reached; remaining findings keep text evidence")
                break
            shots = []
            timed_out = time.monotonic() - started > STAGE_TIMEOUT_S
            # live screenshots: each distinct in-scope page (the vulnerable form, the page
            # that leaks data), with a short caption that reads as the step description.
            live_urls = pl.get("live_urls") or ([pl["live_url"]] if pl.get("live_url") else [])
            for lu in live_urls:
                if len(shots) >= PER_FINDING or timed_out:
                    break
                try:
                    if auth and logged_in is None:
                        logged_in = sess.login(auth)
                    (data, ext), n = sess.live(lu, pl["fields"], pl["page_text"])
                    shots.append(("live", data, ext,
                                  f"{lab['live']}: {lu}"
                                  + (f" ({', '.join(pl['fields'])})" if pl["fields"] else "")))
                except Exception as e:
                    stats["live_failed"] += 1
                    log(f"[capture] {f.get('code')} live shot skipped: {type(e).__name__}: {str(e)[:120]}")
            # one request/response card PER PoC step (evidence), the planner's pick first,
            # so the finding gets several captioned figures instead of one.
            cands = P._card_candidates(f)
            if pl.get("card_evidence") in cands:
                cands = [pl["card_evidence"]] + [c for c in cands if c != pl["card_evidence"]]
            for ci in cands:
                if len(shots) >= PER_FINDING:
                    break
                ev = f["evidence"][ci]
                marks = pl["card_marks"] if ci == pl.get("card_evidence") else []
                try:
                    title = f"{f.get('code')} {f.get('title')} — {lab['card']}"
                    data, ext = sess.card(title, ev.get("excerpt", ""), marks)
                    shots.append(("card", data, ext,
                                  f"{lab['card']}: {ev.get('caption') or ''}".strip().rstrip(":").strip(),
                                  ev.get("db_ref_id")))
                except Exception as e:
                    log(f"[capture] {f.get('code')} card skipped: {type(e).__name__}")
            new_ev = []
            for n_shot, shot in enumerate(shots[:PER_FINDING], 1):
                kind, data, ext, caption = shot[:4]
                path = os.path.join(out_dir, f"{f.get('code')}_{kind}{n_shot}{ext}")
                with open(path, "wb") as fh:
                    fh.write(data)
                stats[kind] += 1
                stats["bytes"] += len(data)
                total += 1
                item = {"type": "screenshot", "path": path, "caption": caption}
                if len(shot) > 4 and shot[4] is not None:
                    item["db_ref_id"] = shot[4]        # traceability survives the card
                new_ev.append(item)
            # section 5 shows only the captioned figures now (the long text evidence is dropped
            # by the renderer); keep the raw text evidence in the data for traceability.
            f["evidence"] = new_ev + list(f.get("evidence") or [])
    finally:
        sess.close()
    log(f"[capture] {stats['live']} live + {stats['card']} card image(s), "
        f"{stats['bytes'] // 1024} KB total, live failures {stats['live_failed']}, "
        f"blocked requests {len(getattr(sess, 'blocked', []))}, "
        f"{time.monotonic() - started:.0f}s")
    doc.setdefault("_meta", {})["capture"] = {**stats, "plans": [
        {"code": f.get("code"), "live_url": p["live_url"], "source": p["source"]}
        for f, p in zip(findings, plans)]}
    return out_dir
