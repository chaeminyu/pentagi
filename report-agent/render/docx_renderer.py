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

import re

from .strings import L, risk_disp, checklist
from .style import (FIGURE_CAPTION_STYLE, TABLE_CAPTION_STYLE, caption,
                    cover_page, detail_table, ensure_styles, kv_table,
                    running_header, setup_page, single_line_tables, styled_table,
                    toc_page)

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
    """Section 3 on its own landscape page: the 'Vulnerability Analysis & Assessment
    Result' table (render/exec_summary.py). It also replaces the old master table."""
    from .exec_summary import render_executive_summary
    render_executive_summary(doc, data, lang, _tcap)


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


def _checklist_cell(f, lang="ko"):
    """'WEB.300 취약한 인증 및 권한 > WEB.350 Cross Site Script' (division > detailed item);
    a finding outside the checklist shows its reference label."""
    import checklist as CL
    it = CL.item(f.get("checklist_code"))
    if not it:
        return f.get("division", "")
    return f"{CL.division_label(it['division'], lang)} > {it['code']} {it[lang if lang == 'en' else 'ko']}"


_REMEDIATION = None  # lazy: {code: {"title":str, "desc":[block], "fix":[block]}}
_REMEDIATION_PATH = Path(__file__).resolve().parent.parent / "templates" / "kpmg_remediation.json"
_CODE_RE = re.compile(r"^(WEB|MOB)\.?(\d{3})$", re.I)


def _norm_code(code):
    """Normalize a finding's checklist code to the catalog/remediation key form
    'WEB.610' (accepts 'WEB610', 'web.610', spaces). Non-matching codes pass through."""
    if not code:
        return ""
    m = _CODE_RE.match(str(code).strip())
    return f"{m.group(1).upper()}.{m.group(2)}" if m else str(code).strip()


def _remediation_map():
    """KPMG recommendation blocks keyed by checklist code: {code: {title, desc, fix}}.
    Proprietary → templates/ (gitignored); absent → {} so the LLM text is used."""
    global _REMEDIATION
    if _REMEDIATION is None:
        import json
        try:
            _REMEDIATION = json.loads(_REMEDIATION_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _REMEDIATION = {}
    return _REMEDIATION


def _remediation_entry(code):
    """The {title, desc, fix} entry for a finding's checklist code, or None."""
    entry = _remediation_map().get(_norm_code(code))
    # tolerate the old list-only format ({code: [fix blocks]}) just in case
    if isinstance(entry, list):
        return {"title": "", "desc": [], "fix": entry}
    return entry


def _vuln_name(f, lang):
    """The checklist item's official name (ko/en), falling back to the finding title.
    Used for both the 취약점 상세 and 보안 권고안 headings so they read identically."""
    import checklist as CL
    it = CL.item(_norm_code(f.get("checklist_code")))
    if it:
        return it["en"] if lang == "en" else it["ko"]
    return f.get("title", "")


def _short_fix(f, entry, lang):
    """One-line '대응 방안' for the summary table: the first 보안 대책 sentence from the
    source recommendation, else the KPMG map's first fix paragraph, else the agent's
    own short solution."""
    from . import kpmg_reco
    s = kpmg_reco.short_fix(_norm_code(f.get("checklist_code")))
    if s:
        return s
    if entry:
        for b in entry.get("fix", []):
            if b.get("kind") == "text" and b.get("text", "").strip():
                return b["text"].strip()
    return (f.get("solution") or "").strip()


def _render_blocks(doc, blocks, lang="ko"):
    """Fallback renderer for the KPMG map blocks (used only when the source .docx has
    no matching item): text → paragraph, code → monospace block."""
    for b in blocks:
        if b.get("kind") == "code":
            cp = doc.add_paragraph(b.get("text", ""))
            cp.style = doc.styles["Normal"]
            for run in cp.runs:
                run.font.name = "Consolas"
                run.font.size = Pt(8)
        elif b.get("text", "").strip():
            doc.add_paragraph(b["text"])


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


def _render_evidence(doc, f, lang):
    """Section-5 evidence, example-report style: ONLY the captioned screenshots, each with
    a short description line above the photo. The long '[증거] …' text / PoC excerpt blocks
    are not shown here (they stay in the data for traceability)."""
    for ev in f.get("evidence", []):
        img = _resolve_image(ev)
        if not img:
            continue
        cap = ev.get("caption") or ev.get("type") or ""
        ref = f" ({L(lang, 'fd.ref')}: {ev['db_ref_id']})" if ev.get("db_ref_id") is not None else ""
        _fcap(doc, lang, f"{cap}{ref}".strip())   # brief description above the figure (feeds 그림 목차)
        pic = doc.add_paragraph()
        pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pic.add_run().add_picture(img, width=Cm(15))


def _group_by_service(findings):
    """Findings grouped by service (target system), preserving first-seen order."""
    groups = {}
    for f in findings:
        groups.setdefault(f.get("service") or "-", []).append(f)
    return groups


def _finding_details(doc, findings, lang="ko"):
    """Section 5. Grouped '5.i <대상 시스템> / 5.i.j <취약점명>' (repeated names get a
    (1)(2) suffix), each a KPMG 결과-상세 summary table (항목/내용) + captioned figure,
    cloned from the example report. 조치 방안 moves to section 7 (보안 권고안)."""
    doc.add_heading(L(lang, "fd.title"), level=1)   # "5. 취약점 상세"
    if not findings:
        doc.add_paragraph(L(lang, "fd.empty"))
        return
    sec = 5
    for gi, (svc, items) in enumerate(_group_by_service(findings).items(), 1):
        doc.add_heading(f"{sec}.{gi} {svc}", level=2)
        names = [_vuln_name(f, lang) for f in items]
        counts = Counter(names)
        seen = Counter()
        for fj, f in enumerate(items, 1):
            name = _vuln_name(f, lang)
            if counts[name] > 1:
                seen[name] += 1
                disp = f"{name}({seen[name]})"
            else:
                disp = name
            doc.add_heading(f"{sec}.{gi}.{fj} {disp}", level=3)
            entry = _remediation_entry(f.get("checklist_code"))
            rows = [
                (L(lang, "fd.cur"), f.get("description", "") or "-"),
                (L(lang, "fd.menu"), f.get("menu", "") or "-"),
                (L(lang, "fd.url"), f.get("url", "") or "-"),
                (L(lang, "fd.param"), f.get("parameter", "") or "-"),
                (L(lang, "fd.fix_short"), _short_fix(f, entry, lang) or "-"),
            ]
            detail_table(doc, L(lang, "tbl.detail"), rows)
            _tcap(doc, lang, "cap.detail", service=svc, title=disp)
            _render_evidence(doc, f, lang)


def _security_recommendations(doc, findings, lang="ko"):
    """Section 7 (보안 권고안). One entry per distinct vulnerability (by checklist code).
    Under each '7.i <취약점명>' heading the matching KPMG recommendation item is copied
    VERBATIM from the source .docx — same fonts, tables, code boxes and figures at their
    original sizes (render/kpmg_reco). Only this section is verbatim. When the code has no
    source item, it degrades to the finding's own description / solution text."""
    if not findings:
        return
    from . import kpmg_reco
    sec = 7
    order, first = [], {}
    for f in findings:
        code = _norm_code(f.get("checklist_code"))
        key = code or ("title:" + (f.get("title") or ""))
        if key not in first:
            first[key] = f
            order.append(key)
    doc.add_heading(L(lang, "rc.title"), level=1)   # "7. 보안 권고안"
    for gi, key in enumerate(order, 1):
        f = first[key]
        code = _norm_code(f.get("checklist_code"))
        doc.add_heading(f"{sec}.{gi} {_vuln_name(f, lang)}", level=2)
        if kpmg_reco.has(code) and kpmg_reco.copy_block(doc, code):
            continue  # verbatim 취약점 설명 + 보안 대책 (with the source's own sub-headings)
        # fallback: the finding's own text, split into 설명 / 대책
        entry = _remediation_entry(code)
        doc.add_heading(f"{sec}.{gi}.1 {L(lang, 'rc.desc')}", level=3)
        desc = (entry or {}).get("desc") or (
            [{"kind": "text", "text": f["description"]}] if f.get("description") else [])
        _render_blocks(doc, desc, lang)
        doc.add_heading(f"{sec}.{gi}.2 {L(lang, 'rc.fix')}", level=3)
        fix = (entry or {}).get("fix") or (
            [{"kind": "text", "text": f["solution"]}] if f.get("solution") else [])
        _render_blocks(doc, fix, lang)


def _exploration_graph(doc, data, lang="ko"):
    """ARTEX 'Exploration path' (item 7): the goal→intent→fact→finding graph drawn as
    NATIVE, editable Word shapes (rounded cards + arrow connectors). Falls back to the
    Mermaid source as text only if the shape drawing fails."""
    graph = data.get("exploration_graph")
    if not graph or not graph.get("nodes"):
        return
    doc.add_heading(L(lang, "ap.graph"), level=2)
    try:
        from .shapes_graph import add_exploration_shapes
        if add_exploration_shapes(doc, graph, lang):
            _fcap(doc, lang, L(lang, "cap.graph"))
            return
    except Exception:
        pass
    try:
        from synthesize.graph_mermaid import build
        src = build(graph, lang)
    except Exception:
        src = ""
    if src:
        cp = doc.add_paragraph(src)
        cp.style = doc.styles["Normal"]
        for run in cp.runs:
            run.font.name = "Consolas"
            run.font.size = Pt(8)


def _attack_paths(doc, data, lang="ko"):
    # accepts the full document (preferred) or a bare attack_paths list (back-compat)
    if isinstance(data, dict):
        paths = data.get("attack_paths") or []
        graph = data.get("exploration_graph")
    else:
        paths, graph = (data or []), None
    has_graph = bool(graph and graph.get("nodes"))
    if not paths and not has_graph:
        return
    doc.add_heading(L(lang, "ap.title"), level=1)
    if has_graph:
        _exploration_graph(doc, {"exploration_graph": graph}, lang)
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
    _attack_surface(doc, data, lang)
    _finding_details(doc, data["findings"], lang)
    _attack_paths(doc, data, lang)
    _security_recommendations(doc, data["findings"], lang)
    _control_evidence(doc, data, lang)
    _evidence_appendix(doc, data, lang)
    single_line_tables(doc)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return str(out)
