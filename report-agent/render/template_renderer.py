"""Option B renderer: use example_report.docx as the template.

Keeps the template's two real cover pages (photos, KPMG logo, legal text) and its
running headers, replaces the cover title/date and header client name with the
engagement values, strips the template's old TOC + body, then appends our
generated sections. The template lives at templates/kpmg_template.docx and is
gitignored (proprietary); when absent, render_report falls back to the code cover.
"""

import re
from datetime import date
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from . import docx_renderer as R
from .strings import L
from .style import ensure_styles, toc_page

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "kpmg_template.docx"


def _fill_cover(body, client, project, date_str):
    """Replace the cover textbox placeholders. Runs are split by Word, so the
    project title spans several runs: set the first, blank the rest."""
    client_line = f"[{client}]" if client else "[Company Name]"
    blocks = list(body.iterchildren())
    for block in blocks[:2]:
        state = None
        proj_set = False
        for t in block.iter(qn("w:t")):
            s = t.text or ""
            if client and "JnJ" in s:  # legal text: "...work undertaken for JnJ..."
                t.text = s.replace("JnJ", client)
                continue
            if s == "[Company Name]":
                t.text = client_line
                state, proj_set = "proj", False
                continue
            if state == "proj":
                if s == "M" or "anual Testing Report" in s:
                    state = None
                else:
                    t.text = project if (project and not proj_set) else ""
                    proj_set = proj_set or bool(project)
                    continue
            if s == "January":
                t.text = date_str
                state = "date"
                continue
            if state == "date":
                if s.strip() in ("202", "2026", "6", "5") or s == " 202":
                    t.text = ""
                    continue
                state = None


def _strip_after_cover(body):
    """Keep the first two cover paragraphs and the trailing section properties;
    remove the template's old TOC and body content in between."""
    sect_pr = body.find(qn("w:sectPr"))
    kept = 0
    for child in list(body.iterchildren()):
        if child is sect_pr:
            continue
        if child.tag.endswith("}p") and kept < 2:
            kept += 1
            continue
        if child.tag.endswith("}p") or child.tag.endswith("}tbl"):
            body.remove(child)


_HDR_MARKER = re.compile(r"Johnson|Testing Report|모의해킹|KPS|JnJ")


def _set_para_text(p, text):
    """Replace a paragraph's text with `text`, keeping the first run's formatting."""
    if p.runs:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r.text = ""
    else:
        p.add_run(text)


def _update_header(doc, eng, lang):
    """Rebuild the template's running-header title line from the engagement, so it
    reads e.g. '[<client>] <region>_모의해킹 결과보고서' instead of the J&J template's."""
    client = (eng.get("client") or "").strip()
    region = (eng.get("region") or "").strip()
    label = L(lang, "hdr.report")
    if client and region:
        head = f"[{client}] {region}_{label}"
    elif client:
        head = f"[{client}] {label}"
    else:
        head = label
    for sec in doc.sections:
        for hdr in (sec.header, sec.first_page_header, sec.even_page_header):
            for p in hdr.paragraphs:
                if _HDR_MARKER.search(p.text):
                    _set_para_text(p, head)


def render_from_template(data, output_path, lang="ko"):
    eng = data["engagement"]
    doc = Document(str(TEMPLATE))
    _fill_cover(doc.element.body, eng.get("client", ""), eng.get("project_title", ""),
                date.today().strftime("%B %Y"))
    _strip_after_cover(doc.element.body)
    ensure_styles(doc)
    _update_header(doc, eng, lang)

    toc_page(doc, L(lang, "toc.contents"), 'TOC \\o "1-3" \\h \\z \\u')
    toc_page(doc, L(lang, "toc.tables"), 'TOC \\h \\z \\c "TABLE"')
    toc_page(doc, L(lang, "toc.figures"), 'TOC \\h \\z \\c "FIG"')
    R._reset_captions()
    R._overview(doc, eng, lang)
    R._methodology(doc, data.get("methodology"), lang)
    R._executive_summary(doc, data, lang)
    R._master_table(doc, data["findings"], lang)
    R._attack_surface(doc, data, lang)
    R._finding_details(doc, data["findings"], lang)
    R._attack_paths(doc, data.get("attack_paths"), lang)
    R._control_evidence(doc, data, lang)
    R._evidence_appendix(doc, data, lang)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return str(out)
