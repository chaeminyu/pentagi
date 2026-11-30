"""Evidence screenshots for the report (runs after the findings are final).

Per finding (max 2 images): one live screenshot of the vulnerable page with the
relevant fields / text boxed in red, and one request/response card built from the
PoC evidence. When the live shot fails (login refused, timeout, out of scope) the
card still gives the finding its picture. Images live in a temp dir only; the
caller deletes it after the docx is written (see cli.py), unless --keep-shots.

Limits (agreed 2026-11-30): <=1200 px wide, live JPEG q75 / card PNG, 2 per finding,
40 per report, 20 s per page, 5 min for the whole stage.
"""

import json
import os
import tempfile
import time
from urllib.parse import urlsplit

from . import plan as P

PER_FINDING = 2
PER_REPORT = 40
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


def _capture_diagram(doc, sess, out_dir, lang, log):
    """Render the ARTEX exploration graph to a PNG and attach its path to the doc
    (item 7). Best-effort: on any failure the renderer falls back to Mermaid text."""
    graph = doc.get("exploration_graph")
    if not graph or not graph.get("nodes"):
        return
    try:
        from synthesize.graph_mermaid import build
        src = build(graph, lang)
        if not src:
            return
        title = "공격 경로 (Exploration path)" if lang == "ko" else "Exploration path"
        data, ext = sess.diagram(src, title)
        path = os.path.join(out_dir, f"exploration_graph{ext}")
        with open(path, "wb") as fh:
            fh.write(data)
        graph["image_path"] = path
        log(f"[capture] exploration diagram rendered ({len(data) // 1024} KB, "
            f"{len(graph['nodes'])} nodes)")
    except Exception as e:
        log(f"[capture] exploration diagram skipped: {type(e).__name__}: {str(e)[:120]}")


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
            if pl["live_url"] and not timed_out:
                try:
                    if auth and logged_in is None:
                        logged_in = sess.login(auth)
                    (data, ext), n = sess.live(pl["live_url"], pl["fields"], pl["page_text"])
                    shots.append(("live", data, ext, f"[{lab['live']}] {pl['live_url']}"
                                  + (f" ({', '.join(pl['fields'])})" if pl["fields"] else "")))
                except Exception as e:
                    stats["live_failed"] += 1
                    log(f"[capture] {f.get('code')} live shot skipped: {type(e).__name__}: {str(e)[:120]}")
            carded = None
            if pl["card_evidence"] is not None and len(shots) < PER_FINDING:
                ev = f["evidence"][pl["card_evidence"]]
                try:
                    title = f"{f.get('code')} {f.get('title')} — {lab['card']}"
                    data, ext = sess.card(title, ev.get("excerpt", ""), pl["card_marks"])
                    shots.append(("card", data, ext, f"[{lab['card']}] {ev.get('caption') or ''}".strip(),
                                  ev.get("db_ref_id")))
                    # the card shows this excerpt in full -> drop the duplicate text block
                    if len((ev.get("excerpt") or "").splitlines()) <= CARD_LINES:
                        carded = pl["card_evidence"]
                except Exception as e:
                    log(f"[capture] {f.get('code')} card skipped: {type(e).__name__}")
            new_ev = []
            for shot in shots[:PER_FINDING]:
                kind, data, ext, caption = shot[:4]
                path = os.path.join(out_dir, f"{f.get('code')}_{kind}{ext}")
                with open(path, "wb") as fh:
                    fh.write(data)
                stats[kind] += 1
                stats["bytes"] += len(data)
                total += 1
                item = {"type": "screenshot", "path": path, "caption": caption}
                if len(shot) > 4 and shot[4] is not None:
                    item["db_ref_id"] = shot[4]        # traceability survives the card
                new_ev.append(item)
            # pictures first, then the remaining text evidence
            rest = [e for j, e in enumerate(f.get("evidence") or []) if j != carded]
            f["evidence"] = new_ev + rest
        _capture_diagram(doc, sess, out_dir, lang, log)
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
