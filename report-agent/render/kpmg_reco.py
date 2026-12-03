"""Verbatim copy of a KPMG recommendation item into the report's 보안 권고안 section.

The two source recommendation .docx (web / mobile) are the authoritative house
documents; the 보안 권고안 part must read EXACTLY like them — same fonts, tables,
code boxes and figures at their original sizes. So instead of re-flowing extracted
text, we deep-copy the source body elements (취약점 설명 + 보안 대책 of the matching
[WEB.NNN]/[MOB.NNN] item) straight into the report, carrying image parts, referenced
styles and hyperlink relationships across the package boundary.

Sources live under templates/ (proprietary, ro volume mount): kpmg_web_reco.docx and
kpmg_mobile_reco.docx. Absent → has()/copy_block() report nothing and the caller falls
back to its own text. Only this section is verbatim; the rest of the report is ours.
"""
import copy
import re
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

_SPACING = qn("w:spacing")
_SPACING_ATTRS = ("w:line", "w:lineRule", "w:after", "w:before",
                  "w:afterLines", "w:beforeLines", "w:afterAutospacing", "w:beforeAutospacing")

_DIR = Path(__file__).resolve().parent.parent / "templates"
_SOURCES = ("kpmg_web_reco.docx", "kpmg_mobile_reco.docx")
_CODE_RE = re.compile(r"^\[\s*(WEB|MOB)\.?\s*(\d{3})\s*\]")
_REL_ATTRS = (qn("r:embed"), qn("r:link"), qn("r:id"))
_STYLE_REFS = (qn("w:pStyle"), qn("w:rStyle"), qn("w:tblStyle"))

_cache = None  # {code: (src_doc, [elements])}


def _txt(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _load():
    """Parse the sources once into {code: (doc, [body elements for 설명+대책])}."""
    global _cache
    if _cache is not None:
        return _cache
    _cache = {}
    for name in _SOURCES:
        p = _DIR / name
        if not p.exists():
            continue
        try:
            doc = Document(str(p))
        except Exception:
            continue
        kids = [c for c in doc.element.body.iterchildren()
                if c.tag.endswith("}p") or c.tag.endswith("}tbl")]
        marks = []  # (index, code) of each item heading
        for i, c in enumerate(kids):
            if c.tag.endswith("}p"):
                m = _CODE_RE.match(_txt(c).strip())
                if m:
                    marks.append((i, f"{m.group(1).upper()}.{m.group(2)}"))
        for k, (i, code) in enumerate(marks):
            end = marks[k + 1][0] if k + 1 < len(marks) else len(kids)
            block = kids[i + 1:end]           # content after the item heading, before the next
            if block and code not in _cache:
                _cache[code] = (doc, block)
    return _cache


def has(code):
    return bool(code) and code in _load()


def _remap_relationships(src_doc, dst_doc, el):
    """Re-point every image / hyperlink reference in the copied element at a new
    relationship in the destination package (image parts are copied across)."""
    src_rels = src_doc.part.rels
    seen = {}
    for node in el.iter():
        for attr in _REL_ATTRS:
            rid = node.get(attr)
            if not rid or rid not in src_rels:
                continue
            if rid in seen:
                node.set(attr, seen[rid])
                continue
            rel = src_rels[rid]
            try:
                if rel.is_external:
                    new = dst_doc.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
                elif "image" in rel.reltype:
                    new, _img = dst_doc.part.get_or_add_image(BytesIO(rel.target_part.blob))
                else:
                    continue
            except Exception:
                continue
            seen[rid] = new
            node.set(attr, new)


def _import_styles(src_doc, dst_doc, el):
    """Copy any paragraph/run/table style the element references (and its basedOn /
    link chain) from the source styles.xml into the report, if not already present,
    so the house fonts and sizes resolve instead of degrading to Normal."""
    dst_styles = dst_doc.styles.element
    have = {s.get(qn("w:styleId")) for s in dst_styles.findall(qn("w:style"))}
    src_by_id = {s.get(qn("w:styleId")): s for s in src_doc.styles.element.findall(qn("w:style"))}
    want = set()
    for node in el.iter():
        if node.tag in _STYLE_REFS:
            v = node.get(qn("w:val"))
            if v:
                want.add(v)

    def pull(sid, acc):
        if sid in acc or sid not in src_by_id:
            return
        acc.add(sid)
        s = src_by_id[sid]
        for ref in (qn("w:basedOn"), qn("w:link"), qn("w:next")):
            r = s.find(ref)
            if r is not None:
                pull(r.get(qn("w:val")), acc)

    chain = set()
    for sid in want:
        pull(sid, chain)
    for sid in chain:
        if sid not in have:
            dst_styles.append(copy.deepcopy(src_by_id[sid]))
            have.add(sid)


def _style_map(doc):
    return {s.get(qn("w:styleId")): s for s in doc.styles.element.findall(qn("w:style"))}


def _docdefault_spacing(doc):
    dd = doc.styles.element.find(qn("w:docDefaults"))
    pprd = dd.find(qn("w:pPrDefault")) if dd is not None else None
    pp = pprd.find(qn("w:pPr")) if pprd is not None else None
    return pp.find(_SPACING) if pp is not None else None


def _style_spacing(styles, sid, seen=None):
    """First <w:spacing> found walking the style's basedOn chain, or None."""
    seen = seen or set()
    if not sid or sid in seen or sid not in styles:
        return None
    seen.add(sid)
    s = styles[sid]
    pPr = s.find(qn("w:pPr"))
    sp = pPr.find(_SPACING) if pPr is not None else None
    if sp is not None:
        return sp
    bo = s.find(qn("w:basedOn"))
    return _style_spacing(styles, bo.get(qn("w:val")) if bo is not None else None, seen)


def _freeze_spacing(src_doc, el):
    """Bake each copied paragraph's EFFECTIVE line spacing (direct → style chain →
    docDefaults, resolved in the SOURCE) onto the paragraph as direct attributes, so the
    report's own Normal/docDefaults can't change it. Fixes the slightly-off 줄 간격 that
    came from inheriting our template's spacing instead of the recommendation's."""
    styles = _style_map(src_doc)
    dd = _docdefault_spacing(src_doc)
    if dd is None and not styles:
        return
    for p in el.iter(qn("w:p")):
        pPr = p.find(qn("w:pPr"))
        sid = None
        direct = None
        if pPr is not None:
            st = pPr.find(qn("w:pStyle"))
            sid = st.get(qn("w:val")) if st is not None else None
            direct = pPr.find(_SPACING)
        cascade = [s for s in (direct, _style_spacing(styles, sid), dd) if s is not None]
        if not cascade:
            continue
        merged = {}
        for sp in cascade:                       # earlier sources win (direct > style > default)
            for a in _SPACING_ATTRS:
                k = qn(a)
                if k in sp.attrib:
                    merged.setdefault(k, sp.get(k))
        if not merged:
            continue
        if pPr is None:
            pPr = OxmlElement("w:pPr")
            p.insert(0, pPr)
        target = pPr.find(_SPACING)
        if target is None:
            target = OxmlElement("w:spacing")
            pPr.insert(0, target)
        for k, v in merged.items():
            target.set(k, v)


def _strip_numbering(el):
    """Drop list numbering from copied paragraphs: the source numIds do not exist in
    the report, so Word would show stale/foreign numbers (the content, not the number,
    is what must match)."""
    for npr in list(el.iter(qn("w:numPr"))):
        parent = npr.getparent()
        if parent is not None:
            parent.remove(npr)


def copy_block(dst_doc, code):
    """Append the verbatim 설명+대책 of `code` to dst_doc (before the final sectPr).
    Returns True when something was copied."""
    entry = _load().get(code)
    if not entry:
        return False
    src_doc, block = entry
    sect_pr = dst_doc.element.body.find(qn("w:sectPr"))
    copied = 0
    for src_el in block:
        new = copy.deepcopy(src_el)
        _remap_relationships(src_doc, dst_doc, new)
        _import_styles(src_doc, dst_doc, new)
        _freeze_spacing(src_doc, new)
        _strip_numbering(new)
        if sect_pr is not None:
            sect_pr.addprevious(new)
        else:
            dst_doc.element.body.append(new)
        copied += 1
    return copied > 0


def short_fix(code):
    """One-line '대응 방안' for the section-5 summary table: the first paragraph of
    text under a 보안 대책 / 대응 방안 heading in the source item, else ''."""
    entry = _load().get(code)
    if not entry:
        return ""
    _doc, block = entry
    capturing = False
    for el in block:
        if not el.tag.endswith("}p"):
            continue
        t = _txt(el).strip()
        if not t:
            continue
        if t.startswith("보안 대책") or t.startswith("대응 방안"):
            capturing = True
            continue
        if capturing and not re.match(r"^\[(그림|표)\s*\d+\]", t):
            return t
    return ""
