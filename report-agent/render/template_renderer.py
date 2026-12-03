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
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

_REDACT = re.compile(r"\[\s*redacted\s*([^\]]*?)\s*\]", re.I)


def _redaction_value(keyword, eng):
    k = keyword.lower()
    if any(w in k for w in ("company", "client", "organization", "org", "name", "회사", "기업", "고객", "업체")):
        return eng.get("client") or ""
    if "date" in k or "날짜" in k or "일자" in k:
        return date.today().strftime("%Y-%m-%d")
    if any(w in k for w in ("timeline", "period", "schedule", "duration", "일정", "기간")):
        tl = eng.get("timeline") or []
        if isinstance(tl, list) and tl and isinstance(tl[0], dict):
            span = f"{tl[0].get('period', '')} ~ {tl[-1].get('period', '')}".strip(" ~")
            return span or (eng.get("client") or "")
        return eng.get("client") or ""
    return eng.get("client") or ""


def _fill_redactions(doc, eng):
    """Replace the template's [redacted ...] / [ redacted ...] placeholders with the
    engagement values (company->client, date->today, timeline->schedule span). Walks
    every paragraph in the document XML, so cover text boxes and table cells are
    covered too (doc.paragraphs alone misses text boxes)."""
    p_tag, t_tag = qn("w:p"), qn("w:t")
    for p in doc.element.body.iter(p_tag):
        if p.find(".//" + p_tag) is not None:
            continue  # a container (e.g. text-box anchor); its inner paragraphs are visited too
        ts = p.findall(".//" + t_tag)
        if not ts:
            continue
        txt = "".join(t.text or "" for t in ts)
        if not _REDACT.search(txt):
            continue
        ts[0].text = _REDACT.sub(lambda m: _redaction_value(m.group(1), eng), txt)
        for t in ts[1:]:
            t.text = ""

from . import docx_renderer as R
from .strings import L
from .style import ensure_styles, single_line_tables, toc_page

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
TEMPLATE = _TEMPLATE_DIR / "kpmg_template.docx"  # English / fallback


def _template_path(lang="ko"):
    """Per-language template: kpmg_template_<lang>.docx, else the base (English)."""
    for name in (f"kpmg_template_{lang}.docx", "kpmg_template.docx"):
        p = _TEMPLATE_DIR / name
        if p.exists():
            return p
    return _TEMPLATE_DIR / "kpmg_template.docx"


def template_exists(lang="ko"):
    return _template_path(lang).exists()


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


def _el_text(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _el_style(el):
    pPr = el.find(qn("w:pPr"))
    if pPr is None:
        return ""
    st = pPr.find(qn("w:pStyle"))
    return (st.get(qn("w:val")) or "") if st is not None else ""


def _is_toc_entry(el, txt):
    """A table-of-contents line, not a real heading: a TOC-styled paragraph, a
    trailing '...  <page#>', or a paragraph carrying a field (PAGEREF/hyperlink)."""
    if "toc" in _el_style(el).lower():
        return True
    if re.search(r"\t\s*\d+\s*$", txt) or re.search(r"\.{2,}\s*\d+\s*$", txt):
        return True
    return el.find(".//" + qn("w:fldChar")) is not None


def _extract_methodology(body):
    """Detach the template's static '2. Approach & Methodology' block (the real
    heading through the element before section 3 / the section properties) so it can
    be re-inserted verbatim. Skips the template's TOC entries for section 2. Returns
    [] when absent, so the agent falls back to generating section 2 itself."""
    children = list(body.iterchildren())
    start = start_style = None
    for i, el in enumerate(children):
        if not el.tag.endswith("}p"):
            continue
        t = _el_text(el).strip()
        if _is_toc_entry(el, t):
            continue
        # the section number is often a Word auto-number (absent from the text), so
        # match the real heading by keyword on a short, non-TOC paragraph
        if len(t) < 70 and re.search(r"Approach|Methodology|방법론", t, re.I):
            start, start_style = i, _el_style(el)
            break
    if start is None:
        return []
    # the template reuses the section-heading style for sub-items (Web/Mobile), so the
    # section ends at section 3's heading, found by keyword, not by style
    end = len(children)
    for j in range(start + 1, len(children)):
        el = children[j]
        if el.tag.endswith("}sectPr"):
            end = j
            break
        if el.tag.endswith("}p"):
            t = _el_text(el).strip()
            if not _is_toc_entry(el, t) and len(t) < 70 \
                    and re.search(r"Executive\s*Summary|요\s*약", t, re.I):
                end = j
                break
    block = children[start:end]
    for el in block:
        body.remove(el)
    return block


_CAP_RE = re.compile(r"^\s*\[\s*(?:표|TABLE)\s*\d+\s*\]\s*(.+)$")


def _convert_template_captions(block, doc, lang):
    """Turn the template's literal '[표 N] name' caption lines into the same SEQ-field
    captions the agent emits, so they share the style and the table contents collects
    them. Numbering continues the agent's SEQ sequence (document order)."""
    from docx.text.paragraph import Paragraph

    from .style import TABLE_CAPTION_STYLE, caption_into
    for el in block:
        if not el.tag.endswith("}p"):
            continue
        p = Paragraph(el, doc)
        m = _CAP_RE.match(p.text.strip())
        if m:
            R._CAP_SEQ["TABLE"] += 1
            caption_into(p, doc, "TABLE", L(lang, "cap.table_prefix"), m.group(1).strip(),
                         TABLE_CAPTION_STYLE, R._CAP_SEQ["TABLE"])


def _page_break_before(p_el):
    """Force a page break before this paragraph element (the carried section 2 heading
    uses the template's own heading style, which may lack page-break-before)."""
    if not p_el.tag.endswith("}p"):
        return
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        pPr = OxmlElement("w:pPr")
        p_el.insert(0, pPr)
    if pPr.find(qn("w:pageBreakBefore")) is None:
        pPr.append(OxmlElement("w:pageBreakBefore"))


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


_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"


def _pin_full_page_images(doc):
    """Full-page background art (cover, page 2) is anchored to a paragraph at minus the
    top margin, so it starts below the page edge whenever that paragraph does not sit
    exactly at the margin — a white strip at the top. Pin such images to the page."""
    page_h = doc.sections[0].page_height
    for a in doc.element.body.iter(_WP + "anchor"):
        ext, pv = a.find(_WP + "extent"), a.find(_WP + "positionV")
        if ext is None or pv is None or int(ext.get("cy", 0)) < 0.95 * page_h:
            continue
        pv.set("relativeFrom", "page")
        for child in list(pv):
            pv.remove(child)
        off = OxmlElement("wp:posOffset")
        off.text = "0"
        pv.append(off)


def render_from_template(data, output_path, lang="ko"):
    eng = data["engagement"]
    doc = Document(str(_template_path(lang)))
    body = doc.element.body
    _pin_full_page_images(doc)
    _fill_cover(body, eng.get("client", ""), eng.get("project_title", ""),
                date.today().strftime("%B %Y"))
    methodology_block = _extract_methodology(body)  # keep the template's section 2 verbatim
    _strip_after_cover(body)
    ensure_styles(doc)
    _update_header(doc, eng, lang)

    toc_page(doc, L(lang, "toc.contents"), 'TOC \\o "1-3" \\h \\z \\u')
    toc_page(doc, L(lang, "toc.tables"), 'TOC \\h \\z \\c "TABLE"')
    toc_page(doc, L(lang, "toc.figures"), 'TOC \\h \\z \\c "FIG"')
    R._reset_captions()
    R._overview(doc, eng, lang)
    if methodology_block:
        sect_pr = body.find(qn("w:sectPr"))
        for el in methodology_block:
            sect_pr.addprevious(el)
        _page_break_before(methodology_block[0])  # section 2 starts on a new page
        _convert_template_captions(methodology_block, doc, lang)
    else:
        R._methodology(doc, data.get("methodology"), lang)
    R._executive_summary(doc, data, lang)
    R._attack_surface(doc, data, lang)
    R._finding_details(doc, data["findings"], lang)
    R._attack_paths(doc, data, lang)
    R._security_recommendations(doc, data["findings"], lang)
    R._control_evidence(doc, data, lang)
    R._evidence_appendix(doc, data, lang)

    _fill_redactions(doc, eng)
    single_line_tables(doc)   # the English template's checklist/tool tables use double rules
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return str(out)
