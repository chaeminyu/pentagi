"""KPMG report styling, matched to example_report.docx (Option A: built in code).

Matched: KPMG navy #003094, Malgun Gothic, A4 + ~2cm/3cm margins, heading sizes
15/13/11, a cover page, a running header, and an auto TOC field. Option B later
loads the real .docx template (gitignored) for a byte-exact house style.
"""

from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Cm, Mm, Pt, RGBColor

NAVY = RGBColor(0x00, 0x30, 0x94)       # KPMG brand blue (003094)
GREY = RGBColor(0x7F, 0x7F, 0x7F)
HEADER_FILL = "003094"
ALT_ROW_FILL = "EAF0F7"
KO_FONT = "맑은 고딕"

# keyed by both English tokens (data values) and Korean display labels, so risk
# cell coloring keeps working after the display string is localized (see strings.risk_disp)
RISK_FILL = {"High": "C00000", "Medium": "ED7D31", "Low": "FFC000", "Info": "A6A6A6",
             "높음": "C00000", "보통": "ED7D31", "낮음": "FFC000", "정보": "A6A6A6"}


def _shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


# cell padding (twips) for breathing room, and vertical centering
CELL_MARGIN = {"top": 60, "bottom": 60, "start": 100, "end": 100}


def _pad(cell):
    tcPr = cell._tc.get_or_add_tcPr()
    mar = OxmlElement("w:tcMar")
    for side, val in CELL_MARGIN.items():
        e = OxmlElement(f"w:{side}")
        e.set(qn("w:w"), str(val))
        e.set(qn("w:type"), "dxa")
        mar.append(e)
    tcPr.append(mar)
    va = OxmlElement("w:vAlign")
    va.set(qn("w:val"), "center")
    tcPr.append(va)


def _run(p, text, *, bold=False, color=None, size=10, font=KO_FONT):
    r = p.add_run("" if text is None else str(text))
    r.bold = bold
    r.font.size = Pt(size)
    r.font.name = font
    r._element.rPr.rFonts.set(qn("w:eastAsia"), font)
    if color is not None:
        r.font.color.rgb = color
    return r


def _cell_text(cell, text, *, bold=False, color=None, size=9, align=None):
    cell.text = ""
    _pad(cell)
    p = cell.paragraphs[0]
    if align is not None:
        p.alignment = align
    _run(p, text, bold=bold, color=color, size=size)


def ensure_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = KO_FONT
    normal.font.size = Pt(10)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), KO_FONT)
    for lvl, size in ((1, 15), (2, 13), (3, 11)):
        st = doc.styles[f"Heading {lvl}"]
        st.font.name = KO_FONT
        st.font.size = Pt(size)
        st.font.color.rgb = NAVY
        st.font.bold = True
        st.element.rPr.rFonts.set(qn("w:eastAsia"), KO_FONT)
    # each top-level section (Heading 1) starts on a new page
    doc.styles["Heading 1"].paragraph_format.page_break_before = True


def setup_page(doc):
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)  # A4
    sec.left_margin = sec.right_margin = Mm(20)
    sec.top_margin = sec.bottom_margin = Mm(30)
    return sec


def running_header(sec, text):
    sec.different_first_page_header_footer = True  # cover page shows no running header
    p = sec.header.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(p, text, color=GREY, size=9)


def cover_page(doc, eng):
    sec = doc.sections[0]
    client = eng.get("client", "")
    project = eng.get("project_title") or ""
    # first-page (cover) header, matching the sample's "고객사명 프로젝트명 모의해킹 결과보고서"
    fp = sec.first_page_header.paragraphs[0]
    _run(fp, f"{client} {project} 모의해킹 결과보고서".strip(), color=GREY, size=9)

    for _ in range(6):
        doc.add_paragraph()
    t = doc.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(t, f"{client}", bold=True, color=NAVY, size=20)
    t2 = doc.add_paragraph(); t2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(t2, "모의해킹 결과보고서", bold=True, color=NAVY, size=28)
    if project:
        t3 = doc.add_paragraph(); t3.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(t3, project, color=GREY, size=13)
    for _ in range(8):
        doc.add_paragraph()
    from datetime import date
    d = doc.add_paragraph(); d.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(d, date.today().strftime("%Y. %m."), color=GREY, size=12)
    b = doc.add_paragraph(); b.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(b, "KPMG", bold=True, color=NAVY, size=14)
    doc.add_page_break()


def _field(paragraph, instruction, placeholder):
    """Insert a Word field (e.g. a TOC) that updates on open / field refresh."""
    run = paragraph.add_run()
    for kind, val in (("begin", None), ("instrText", instruction), ("separate", None)):
        el = OxmlElement(f"w:fld{kind}" if kind != "instrText" else "w:instrText")
        if kind == "begin":
            el.set(qn("w:fldCharType"), "begin")
        elif kind == "separate":
            el.set(qn("w:fldCharType"), "separate")
        else:
            el.set(qn("xml:space"), "preserve")
            el.text = instruction
        run._r.append(el)
    ph = paragraph.add_run(placeholder)
    ph.italic = True
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    paragraph.add_run()._r.append(end)


def toc_page(doc, title, instruction):
    h = doc.add_paragraph(); h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(h, title, bold=True, color=RGBColor(0, 0, 0), size=28)
    p = doc.add_paragraph()
    _field(p, instruction, "  [오른쪽 클릭 → 필드 업데이트로 생성됩니다]")
    doc.add_page_break()


def _fixed_widths(table, widths_cm):
    """Pin column widths (cm). Word honors per-cell widths under a fixed layout."""
    table.autofit = False
    tblPr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    for row in table.rows:
        for i, wcm in enumerate(widths_cm):
            row.cells[i].width = Cm(wcm)


def styled_table(doc, headers, rows, *, risk_col=None, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for i, head in enumerate(headers):
        c = table.rows[0].cells[i]
        _shade(c, HEADER_FILL)
        _cell_text(c, head, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF), align=WD_ALIGN_PARAGRAPH.CENTER)
    for r_idx, row in enumerate(rows):
        cells = table.add_row().cells
        for i, val in enumerate(row):
            if r_idx % 2 == 1:
                _shade(cells[i], ALT_ROW_FILL)
            if risk_col is not None and i == risk_col and str(val) in RISK_FILL:
                _shade(cells[i], RISK_FILL[str(val)])
                _cell_text(cells[i], val, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF),
                           align=WD_ALIGN_PARAGRAPH.CENTER)
            else:
                _cell_text(cells[i], val)
    if widths:
        _fixed_widths(table, widths)
    return table


def kv_table(doc, pairs, *, left_width=3.24, total_width=17.0):
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for key, val in pairs:
        cells = table.add_row().cells
        _shade(cells[0], ALT_ROW_FILL)
        _cell_text(cells[0], key, bold=True)
        _cell_text(cells[1], val)
    if len(table.rows):
        _fixed_widths(table, [left_width, total_width - left_width])
    return table
