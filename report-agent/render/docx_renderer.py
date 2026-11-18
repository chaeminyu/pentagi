"""Render a findings document (schema v1) into a KPMG-style .docx.

Structure follows the J&J MyACUVUE report:
  1 Overview, 2 Approach & Methodology, 3 Executive Summary,
  Penetration Testing Result (master table), 4 Attack Surface,
  5 Finding Details, 6 Attack Path Analysis (MITRE ATT&CK), 7 Control Evidence.

라벨은 strings.py 라벨 레이어에서 온다. 기본 언어 ko, 영문본은 lang='en'.
"""

import os
from collections import Counter
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from .strings import L, risk_disp, checklist
from .style import (FIGURE_CAPTION_STYLE, TABLE_CAPTION_STYLE, caption,
                    cover_page, ensure_styles, kv_table, running_header,
                    setup_page, styled_table, toc_page)

RISK_ORDER = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}


# Per-render caption counters; reset at the start of each document so numbers
# are written as correct cached SEQ results (not all "1") without a field update.
_CAP_SEQ = {"TABLE": 0, "FIG": 0}


def _reset_captions():
    _CAP_SEQ["TABLE"] = 0
    _CAP_SEQ["FIG"] = 0


def _tcap(doc, lang, key, **kw):
    """Table caption below a table, feeding the table contents (TOC \\c TABLE)."""
    _CAP_SEQ["TABLE"] += 1
    caption(doc, "TABLE", L(lang, "cap.table_prefix"), L(lang, key, **kw),
            TABLE_CAPTION_STYLE, _CAP_SEQ["TABLE"])


def _fcap(doc, lang, text):
    """Figure caption below an image, feeding the figure contents (TOC \\c FIG).
    Dormant until the screenshot tool adds evidence images."""
    _CAP_SEQ["FIG"] += 1
    caption(doc, "FIG", L(lang, "cap.fig_prefix"), text, FIGURE_CAPTION_STYLE, _CAP_SEQ["FIG"])


def _overview(doc, eng, lang="ko"):
    doc.add_heading(L(lang, "ov.title"), level=1)
    doc.add_heading(L(lang, "ov.bg"), level=2)
    doc.add_paragraph(L(lang, "ov.bg_body", client=eng.get("client", "")))
    if eng.get("scope"):
        doc.add_heading(L(lang, "ov.scope"), level=2)
        styled_table(doc, L(lang, "tbl.scope"),
                     [[s.get("no", ""), s.get("type", ""), s.get("service", ""),
                       s.get("url_or_target", ""), s.get("remark", "")] for s in eng["scope"]],
                     widths=[0.99, 2.2, 3.5, 7.0, 3.31])
        _tcap(doc, lang, "cap.scope")
    if eng.get("timeline"):
        doc.add_heading(L(lang, "ov.timeline"), level=2)
        styled_table(doc, L(lang, "tbl.timeline"),
                     [[t.get("step", ""), t.get("period", "")] for t in eng["timeline"]],
                     widths=[5.96, 11.04])
        _tcap(doc, lang, "cap.timeline")
    if eng.get("contacts"):
        doc.add_heading(L(lang, "ov.contact"), level=2)
        styled_table(doc, L(lang, "tbl.contacts"),
                     [[c.get("member", ""), c.get("title", ""), c.get("affiliation", ""),
                       c.get("remark", "")] for c in eng["contacts"]])
        _tcap(doc, lang, "cap.contacts")


def _methodology(doc, method, lang="ko"):
    doc.add_heading(L(lang, "me.title"), level=1)
    doc.add_heading(L(lang, "me.checklist"), level=2)
    doc.add_paragraph(L(lang, "me.checklist_body"))
    rows = [[d[0], d[1], d[2], risk_disp(lang, d[3])] for d in checklist(lang)]
    styled_table(doc, L(lang, "tbl.checklist"), rows, risk_col=3, widths=[2.0, 3.6, 9.1, 2.3])
    _tcap(doc, lang, "cap.checklist")

    tools = (method or {}).get("testing_tools") or []
    if tools:
        doc.add_heading(L(lang, "me.tool"), level=2)
        styled_table(doc, L(lang, "tbl.tool"),
                     [[t.get("tool", ""), t.get("description", "")] for t in tools],
                     widths=[4.74, 12.26])
        _tcap(doc, lang, "cap.tool")

    doc.add_heading(L(lang, "me.hitl"), level=2)
    doc.add_paragraph(L(lang, "me.hitl_body"))
    styled_table(doc, L(lang, "tbl.hitl"), L(lang, "hitl.rows"),
                 widths=[1.5, 1.5, 9.5, 4.5])
    _tcap(doc, lang, "cap.hitl")


def _executive_summary(doc, data, lang="ko"):
    doc.add_heading(L(lang, "es.title"), level=1)
    findings = data["findings"]
    if not findings:
        doc.add_paragraph(L(lang, "es.empty"))
        return
    counts = Counter(f.get("title", "Unknown") for f in findings)
    risk_counts = Counter(f.get("risk_level", "Info") for f in findings)
    override = (data.get("executive_summary") or {}).get("narrative")
    if override:
        doc.add_paragraph(override)
    else:
        parts = ", ".join(L(lang, "es.case", n=n, t=t) for t, n in counts.most_common())
        doc.add_paragraph(L(lang, "es.auto", n=len(findings), parts=parts))
    styled_table(doc, L(lang, "tbl.risk"),
                 [[risk_disp(lang, lvl), risk_counts.get(lvl, 0)]
                  for lvl in ("High", "Medium", "Low", "Info") if risk_counts.get(lvl, 0)],
                 risk_col=0)
    _tcap(doc, lang, "cap.risk")


def _master_table(doc, findings, lang="ko"):
    if not findings:
        return
    doc.add_heading(L(lang, "mt.title"), level=2)
    rows = []
    for i, f in enumerate(sorted(findings, key=lambda x: RISK_ORDER.get(x.get("risk_level"), 9)), 1):
        rows.append([i, f.get("type", ""), f.get("service", ""), f.get("title", ""),
                     f.get("code", ""), risk_disp(lang, f.get("risk_level", "")), f.get("description", "")])
    styled_table(doc, L(lang, "tbl.master"),
                 rows, risk_col=5, widths=[0.8, 1.58, 1.58, 4.72, 2.1, 1.74, 4.5])
    _tcap(doc, lang, "cap.master")


def _mitre_label(m):
    if not m:
        return ""
    return f"{m.get('tactic_name','')} / {m.get('technique_id','')} {m.get('technique_name','')}".strip(" /")


def _attack_surface(doc, data, lang="ko"):
    assets = data.get("assets") or []
    if not assets:
        return
    doc.add_heading(L(lang, "as.title"), level=1)
    doc.add_paragraph(L(lang, "as.body"))
    rows = []
    for a in assets:
        tls = a.get("tls") or {}
        ports = ", ".join(str(p) for p in a.get("open_ports", [])) or "-"
        rows.append([a.get("host", ""), a.get("ip", "-"), ports,
                     tls.get("issuer", "-"), tls.get("not_after", "-"),
                     a.get("http_status", "-")])
    styled_table(doc, L(lang, "tbl.assets"), rows,
                 widths=[4.0, 2.8, 1.23, 5.0, 3.0, 1.0])
    _tcap(doc, lang, "cap.assets")


def _resolve_image(ev):
    """Local path of an evidence screenshot, or None. Only image-bearing evidence
    (type screenshot/figure) with an existing file. The PentAGI browser tool writes
    PNGs under .../data/screenshots/<flow>/; point SCREENSHOTS_DIR at that tree
    (volume mount on EC2, or a pulled copy) so a bare filename in `path` resolves."""
    if ev.get("type") not in ("screenshot", "figure"):
        return None
    ref = ev.get("path") or ev.get("image") or ev.get("image_path")
    if not ref:
        return None
    base = os.getenv("SCREENSHOTS_DIR")
    cands = [ref] if os.path.isabs(ref) else ([os.path.join(base, ref), ref] if base else [ref])
    for cand in cands:
        if cand and os.path.isfile(cand):
            return cand
    return None


def _finding_details(doc, findings, lang="ko"):
    doc.add_heading(L(lang, "fd.title"), level=1)
    if not findings:
        doc.add_paragraph(L(lang, "fd.empty"))
        return
    for f in sorted(findings, key=lambda x: x.get("code", "")):
        doc.add_heading(f"[{f.get('code','')}] {f.get('title','')}", level=2)
        pairs = [
            (L(lang, "kv.status"), f.get("status", "")),
            (L(lang, "kv.service"), f.get("service", "")),
            (L(lang, "kv.risk"), risk_disp(lang, f.get("risk_level", ""))),
            (L(lang, "kv.checklist"), f"{f.get('checklist_code','')}  {f.get('division','')}".strip()),
            (L(lang, "kv.menu"), f.get("menu", "")),
            (L(lang, "kv.url"), f.get("url", "")),
            (L(lang, "kv.parameter"), f.get("parameter", "")),
            (L(lang, "kv.mitre"), _mitre_label(f.get("mitre"))),
            (L(lang, "kv.solution"), f.get("solution", "")),
        ]
        kv_table(doc, [(k, v) for k, v in pairs if v], left_width=3.24)
        if f.get("description"):
            doc.add_paragraph(f["description"])
        if f.get("business_impact"):
            p = doc.add_paragraph()
            p.add_run(L(lang, "fd.bizimpact")).bold = True
            p.add_run(f["business_impact"])
        for ev in f.get("evidence", []):
            cap = ev.get("caption") or ev.get("type")
            ref = f" ({L(lang, 'fd.ref')}: {ev['db_ref_id']})" if ev.get("db_ref_id") is not None else ""
            img = _resolve_image(ev)
            if img:
                pic = doc.add_paragraph()
                pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pic.add_run().add_picture(img, width=Cm(15))
                _fcap(doc, lang, f"{cap}{ref}")
                continue
            ep = doc.add_paragraph()
            ep.add_run(f"{L(lang, 'fd.evidence')}{cap}{ref}").italic = True
            if ev.get("excerpt"):
                code_p = doc.add_paragraph(ev["excerpt"])
                code_p.style = doc.styles["Normal"]
                for run in code_p.runs:
                    run.font.name = "Consolas"
                    run.font.size = Pt(8)


def _attack_paths(doc, paths, lang="ko"):
    if not paths:
        return
    doc.add_heading(L(lang, "ap.title"), level=1)
    for p in paths:
        doc.add_heading(f"[{p.get('path_id','')}] {p.get('name','')}", level=2)
        rows = []
        for s in sorted(p.get("steps", []), key=lambda x: x.get("order", 0)):
            rows.append([s.get("order", ""), _mitre_label(s.get("mitre")),
                         s.get("finding_ref", ""), s.get("movement_scenario", "")])
        styled_table(doc, L(lang, "tbl.attackpath"), rows,
                     widths=[0.95, 5.0, 2.5, 8.55])
        _tcap(doc, lang, "cap.attackpath", name=p.get("name", ""))
        if p.get("recommendations"):
            doc.add_paragraph(L(lang, "ap.recs")).runs[0].bold = True
            for rec in p["recommendations"]:
                doc.add_paragraph(f"• {rec}")


def _control_evidence(doc, data, lang="ko"):
    ce = data.get("control_evidence") or {}
    approvals = ce.get("approvals") or []
    refusals = ce.get("refusals") or []
    if not approvals and not refusals:
        return
    doc.add_heading(L(lang, "ce.title"), level=1)
    doc.add_paragraph(L(lang, "ce.body"))
    if approvals:
        doc.add_heading(L(lang, "ce.approvals"), level=2)
        styled_table(doc, L(lang, "tbl.approvals"),
                     [[a.get("id", ""), a.get("subtask_id", ""), a.get("text", "")] for a in approvals],
                     widths=[0.91, 1.57, 14.5])
        _tcap(doc, lang, "cap.approvals")
    if refusals:
        doc.add_heading(L(lang, "ce.refusals"), level=2)
        styled_table(doc, L(lang, "tbl.refusals"),
                     [[r.get("id", ""), r.get("text", "")] for r in refusals],
                     widths=[1.08, 15.9])
        _tcap(doc, lang, "cap.refusals")


def _evidence_appendix(doc, data, lang="ko"):
    items = data.get("evidence_appendix") or []
    shown = [(ev, _resolve_image(ev)) for ev in items]
    shown = [(ev, img) for ev, img in shown if img]
    if not shown:
        return
    doc.add_heading(L(lang, "ea.title"), level=1)
    doc.add_paragraph(L(lang, "ea.body"))
    for ev, img in shown:
        pic = doc.add_paragraph()
        pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pic.add_run().add_picture(img, width=Cm(15))
        _fcap(doc, lang, ev.get("caption") or ev.get("type", ""))


def render_report(data: dict, output_path: str, lang: str = "ko") -> str:
    from .template_renderer import render_from_template, template_exists
    if template_exists(lang):
        return render_from_template(data, output_path, lang=lang)

    doc = Document()
    ensure_styles(doc)
    sec = setup_page(doc)
    eng = data["engagement"]
    region = eng.get("region", "")
    running_header(sec, f"[{eng.get('client','')}] {region}_{L(lang, 'hdr.report')}".replace("[] ", "["))
    cover_page(doc, eng)
    toc_page(doc, L(lang, "toc.contents"), 'TOC \\o "1-3" \\h \\z \\u')
    toc_page(doc, L(lang, "toc.tables"), 'TOC \\h \\z \\c "TABLE"')
    toc_page(doc, L(lang, "toc.figures"), 'TOC \\h \\z \\c "FIG"')
    _reset_captions()
    _overview(doc, data["engagement"], lang)
    _methodology(doc, data.get("methodology"), lang)
    _executive_summary(doc, data, lang)
    _master_table(doc, data["findings"], lang)
    _attack_surface(doc, data, lang)
    _finding_details(doc, data["findings"], lang)
    _attack_paths(doc, data.get("attack_paths"), lang)
    _control_evidence(doc, data, lang)
    _evidence_appendix(doc, data, lang)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return str(out)
