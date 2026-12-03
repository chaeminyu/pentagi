"""Section 3 (Executive Summary) in the house layout of the KPMG pentest result
report: its own landscape B4 section holding one "Vulnerability Analysis &
Assessment Result" table.

  left  (navy 003094): No | 구분 | 서비스 | 발견된 취약점 | 취약 내용
  gap   (narrow, no fill, separates the halves)
  right (teal 00A3A1): 이행진단 결과 | 진단 날짜 | 수행원 | 비고   — left blank; filled at retest

구분/서비스 cells are vertically merged; in-scope services with no finding get a
"-" / "발견된 취약점 없음" row. The two banner rows and the column header row repeat
on every page. Grid, borders, fills and fonts follow the reference report.
"""

import re
from collections import Counter

from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .strings import L, risk_disp

LEFT_FILL, RIGHT_FILL = "003094", "00A3A1"
BORDER = "808080"
FONT = "맑은 고딕"
SIZE = Pt(10)
# twips, 12 grid columns (reference report): 0 No, 1 구분, 2 서비스, 3 취약점, 4-5 취약 내용,
# 6 gap, 7 이행진단 결과, 8 진단 날짜, 9-10 수행원, 11 비고
GRID = [629, 846, 1982, 3542, 2831, 1741, 442, 1846, 1832, 1099, 91, 1191]
GAP = 6
# B4 landscape, 1.27 cm margins (reference report)
PAGE_W, PAGE_H, MARGIN = Cm(36.4), Cm(25.7), Cm(1.27)
RISK_ORDER = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
_TYPE_LABEL = {"Web": "WEB"}


# ---- low-level cell formatting -------------------------------------------

def _el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(f"w:{k}"), str(v))
    return e


# OOXML schema order of children — Word rejects out-of-order properties as corrupt
_TCPR_ORDER = ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap",
               "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark"]
_TBLPR_ORDER = ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize",
                "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders",
                "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption", "tblDescription"]


def _set_ordered(parent, el, order):
    """Replace-or-insert `el` among parent's children at its schema position."""
    name = el.tag.split("}")[1]
    old = parent.find(qn(f"w:{name}"))
    if old is not None:
        parent.remove(old)
    rank = order.index(name)
    for i, child in enumerate(parent):
        cname = child.tag.split("}")[1]
        if cname in order and order.index(cname) > rank:
            parent.insert(i, el)
            return
    parent.append(el)


def _tcpr_set(tc_pr, tag, el):
    _set_ordered(tc_pr, el, _TCPR_ORDER)


def _borders(cell, **sides):
    """sides: top/left/bottom/right = 'nil' | 'single' (size 4, grey). Report tables use
    single rules only (render.style.single_line_tables enforces it before save)."""
    tc_pr = cell._tc.get_or_add_tcPr()
    b = _el("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        v = sides.get(side)
        if v is None:
            continue
        b.append(_el(f"w:{side}", val="nil") if v == "nil"
                 else _el(f"w:{side}", val=v, sz=4, space=0, color=BORDER))
    _tcpr_set(tc_pr, "w:tcBorders", b)


def _fill(cell, hex_fill):
    _tcpr_set(cell._tc.get_or_add_tcPr(), "w:shd", _el("w:shd", val="clear", color="auto", fill=hex_fill))


def _valign(cell):
    _tcpr_set(cell._tc.get_or_add_tcPr(), "w:vAlign", _el("w:vAlign", val="center"))


def _text(cell, text, *, bold=False, italic=False, white=False, align="center", size=SIZE):
    cell.text = ""
    p = cell.paragraphs[0]
    pf = p.paragraph_format
    pf.space_before = pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    p.alignment = {"center": WD_ALIGN_PARAGRAPH.CENTER, "left": WD_ALIGN_PARAGRAPH.LEFT}[align]
    if text in (None, ""):
        # an empty cell's height follows its paragraph mark — size the mark (rPr is last in pPr)
        ppr = p._p.get_or_add_pPr()
        rpr = ppr.find(qn("w:rPr"))
        if rpr is None:
            rpr = _el("w:rPr")
            ppr.append(rpr)
        rpr.append(_el("w:sz", val=int(size.pt * 2)))
        return
    r = p.add_run(str(text))
    r.bold, r.italic = bold, italic
    r.font.size = size
    r.font.name = FONT
    r._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if white else RGBColor(0, 0, 0)


def _row_props(row, *, height=None, header=False):
    tr_pr = row._tr.get_or_add_trPr()
    if height is not None:
        tr_pr.append(_el("w:trHeight", val=height))
    if header:
        tr_pr.append(_el("w:tblHeader"))
    tr_pr.append(_el("w:cantSplit"))


def _table_props(table):
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    old = tbl_pr.find(qn("w:tblStyle"))  # no table style: every look is explicit, like the reference
    if old is not None:
        tbl_pr.remove(old)
    _set_ordered(tbl_pr, _el("w:tblW", w=sum(GRID), type="dxa"), _TBLPR_ORDER)
    _set_ordered(tbl_pr, _el("w:jc", val="center"), _TBLPR_ORDER)
    borders = _el("w:tblBorders")
    for side, sz in (("top", 4), ("left", 4), ("bottom", 4), ("right", 4), ("insideH", 6), ("insideV", 6)):
        borders.append(_el(f"w:{side}", val="single", sz=sz, space=0, color=BORDER))
    _set_ordered(tbl_pr, borders, _TBLPR_ORDER)
    _set_ordered(tbl_pr, _el("w:tblLayout", type="fixed"), _TBLPR_ORDER)
    for i, gc in enumerate(tbl.tblGrid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), str(GRID[i]))


def _widths(row):
    """tcW for each (possibly merged) cell of a row from the grid."""
    col = 0
    for tc in row._tr.findall(qn("w:tc")):
        tc_pr = tc.get_or_add_tcPr()
        span_el = tc_pr.find(qn("w:gridSpan"))
        span = int(span_el.get(qn("w:val"))) if span_el is not None else 1
        _tcpr_set(tc_pr, "w:tcW", _el("w:tcW", w=sum(GRID[col:col + span]), type="dxa"))
        col += span


# ---- content ---------------------------------------------------------------

def _first_sentence(text):
    text = " ".join((text or "").split())
    m = re.match(r"(.+?[.!?。])(\s|$)", text)
    return m.group(1) if m else text


def _host(s):
    s = (s or "").lower()
    s = re.sub(r"^https?://", "", s)
    return s.split("/")[0]


def _matches(f, s):
    """Does finding f belong to scope entry s? Same service name, or same host."""
    if s.get("service") and f.get("service") == s.get("service"):
        return True
    hosts = {_host(f.get("url")), _host(f.get("service"))} - {""}
    sh = _host(s.get("url_or_target"))
    return bool(sh) and sh in hosts


def summary_rows(data):
    """[(type_label, service, title, detail)] grouped by type then service, plus a
    '-' row for each in-scope service that has no finding."""
    findings = data.get("findings") or []
    order_t, order_s = {}, {}
    for f in findings:
        order_t.setdefault(f.get("type") or "", len(order_t))
        order_s.setdefault((f.get("type") or "", f.get("service") or ""), len(order_s))
    fs = sorted(findings, key=lambda f: (order_t[f.get("type") or ""],
                                         order_s[(f.get("type") or "", f.get("service") or "")],
                                         RISK_ORDER.get(f.get("risk_level"), 9), f.get("code") or ""))
    rows = [(f.get("type") or "", f.get("service") or "", f.get("title") or "",
             _first_sentence(f.get("status") or f.get("description") or "")) for f in fs]

    for s in (data.get("engagement") or {}).get("scope") or []:
        name = s.get("service") or s.get("url_or_target") or ""
        if name and not any(_matches(f, s) for f in findings):
            rows.append((s.get("type") or "Web", name, None, None))
    # keep same type together (no-finding rows join their type's block)
    t_rank = {}
    for r in rows:
        t_rank.setdefault(r[0], len(t_rank))
    rows.sort(key=lambda r: t_rank[r[0]])  # stable: preserves service order inside a type
    return rows


def _lead(data, lang):
    findings = data.get("findings") or []
    # count each application once: every scope entry is one service; a finding adds a
    # service only when it matches no scope entry (by service name or by host)
    scope = (data.get("engagement") or {}).get("scope") or []
    extra = {f.get("service") for f in findings
             if f.get("service") and not any(_matches(f, s) for s in scope)}
    services = list(scope) + sorted(extra)
    items = {f.get("checklist_code") or f.get("title") for f in findings}
    rc = Counter(f.get("risk_level", "Info") for f in findings)
    risk = ", ".join(L(lang, "es.risk_part", r=risk_disp(lang, k), n=rc[k])
                     for k in ("High", "Medium", "Low", "Info") if rc.get(k))
    return L(lang, "es.lead", s=len(services), i=len(items), n=len(findings), risk=risk)


# ---- section ---------------------------------------------------------------

def _landscape_section(doc):
    prev = doc.sections[-1]
    keep = dict(w=prev.page_width, h=prev.page_height, l=prev.left_margin, r=prev.right_margin,
                t=prev.top_margin, b=prev.bottom_margin, hd=prev.header_distance,
                fd=prev.footer_distance, o=prev.orientation)
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = PAGE_W, PAGE_H
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = MARGIN
    return keep


def _restore_section(doc, keep):
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = keep["o"]
    sec.page_width, sec.page_height = keep["w"], keep["h"]
    sec.left_margin, sec.right_margin = keep["l"], keep["r"]
    sec.top_margin, sec.bottom_margin = keep["t"], keep["b"]
    sec.header_distance, sec.footer_distance = keep["hd"], keep["fd"]


def _build_table(doc, rows, lang):
    n = len(rows)
    table = doc.add_table(rows=3 + max(n, 1), cols=len(GRID))
    _table_props(table)

    # row 0: banners
    r0 = table.rows[0]
    left = r0.cells[0].merge(r0.cells[5])
    right = r0.cells[7].merge(r0.cells[11])
    for c, fill in ((left, LEFT_FILL), (right, RIGHT_FILL)):
        _text(c, L(lang, "es.banner"), bold=True, italic=True, white=True)
        _fill(c, fill)
        _valign(c)
        _borders(c, top="nil", left="nil", bottom="nil", right="nil")
    _text(r0.cells[GAP], "")
    _borders(r0.cells[GAP], top="nil", left="nil", bottom="nil", right="nil")
    _row_props(r0, height=41, header=True)

    # row 1: thin spacer
    r1 = table.rows[1]
    for c in r1.cells:
        _text(c, "", size=Pt(3))
        _borders(c, top="nil", left="nil", bottom="nil", right="nil")
    _row_props(r1, height=41, header=True)

    # row 2: column headers
    r2 = table.rows[2]
    detail_h = r2.cells[4].merge(r2.cells[5])
    staff_h = r2.cells[9].merge(r2.cells[10])
    heads_l = L(lang, "tbl.es_left")     # No, 구분, 서비스, 발견된 취약점, 취약 내용
    heads_r = L(lang, "tbl.es_right")    # 이행진단 결과, 진단 날짜, 수행원, 비고
    for c, t in zip([r2.cells[0], r2.cells[1], r2.cells[2], r2.cells[3], detail_h], heads_l):
        _text(c, t, bold=True, white=True); _fill(c, LEFT_FILL); _valign(c)
        _borders(c, top="nil", left="single", bottom="single", right="single")
    for c, t in zip([r2.cells[7], r2.cells[8], staff_h, r2.cells[11]], heads_r):
        _text(c, t, bold=True, white=True); _fill(c, RIGHT_FILL); _valign(c)
        _borders(c, top="nil", left="single", bottom="single", right="single")
    _text(r2.cells[GAP], "")
    _borders(r2.cells[GAP], top="nil", left="single", bottom="nil", right="single")
    _row_props(r2, height=41, header=True)

    # data rows
    no = 0
    body = table.rows[3:]
    for row, (typ, service, title, detail) in zip(body, rows):
        detail_c = row.cells[4].merge(row.cells[5])
        staff_c = row.cells[9].merge(row.cells[10])
        if title is None:
            vals = ["-", _TYPE_LABEL.get(typ, typ), service, L(lang, "es.none"), "-"]
        else:
            no += 1
            vals = [no, _TYPE_LABEL.get(typ, typ), service, title, detail]
        cells_l = [row.cells[0], row.cells[1], row.cells[2], row.cells[3], detail_c]
        for i, (c, v) in enumerate(zip(cells_l, vals)):
            _text(c, v, align="left" if (i == 4 and title is not None) else "center")
            _valign(c)
            _borders(c, top="single", left="single", bottom="single", right="single")
        for c in (row.cells[7], row.cells[8], staff_c, row.cells[11]):
            _text(c, "", bold=True)
            _valign(c)
            _borders(c, top="single", left="single", bottom="single", right="single")
        _text(row.cells[GAP], "")
        _borders(row.cells[GAP], top="nil", left="single", bottom="nil", right="single")
        _row_props(row, height=20)
    if not rows:  # keep one empty body row so the table is well-formed
        _row_props(body[0], height=20)

    # vertical merges: 구분 over same type, 서비스 over same (type, service)
    def vmerge(col, key):
        start = 0
        for i in range(1, len(rows) + 1):
            if i == len(rows) or key(rows[i]) != key(rows[start]):
                if i - start > 1:
                    top = table.cell(3 + start, col)
                    keep_text = top.text
                    merged = top.merge(table.cell(3 + i - 1, col))
                    _text(merged, keep_text)
                    _valign(merged)
                    _borders(merged, top="single", left="single", bottom="single", right="single")
                start = i
    vmerge(1, lambda r: r[0])
    vmerge(2, lambda r: (r[0], r[1]))

    for row in table.rows:
        _widths(row)
    return table


def render_executive_summary(doc, data, lang, tcap):
    """Section 3 on its own landscape B4 page(s); `tcap(doc, lang, key)` writes the caption."""
    keep = _landscape_section(doc)
    doc.add_heading(L(lang, "es.title"), level=1)
    doc.add_heading(L(lang, "es.sub"), level=2)
    findings = data.get("findings") or []
    if not findings:
        doc.add_paragraph(L(lang, "es.empty"))
    else:
        doc.add_paragraph(_lead(data, lang))
        narrative = (data.get("executive_summary") or {}).get("narrative")
        if narrative:
            doc.add_paragraph(narrative)
        _build_table(doc, summary_rows(data), lang)
        tcap(doc, lang, "cap.es")
    _restore_section(doc, keep)
