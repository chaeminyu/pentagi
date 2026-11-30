"""Render the ARTEX exploration graph as NATIVE, EDITABLE Word shapes (item 7).

The graph (goal/intent/fact/finding nodes + edges) is drawn as a DrawingML group of
rounded-rectangle text boxes and straight-line connectors with arrowheads. Because it
is real Office drawing XML (not a picture), the reader can move the boxes, edit the
text, and recolour them in Word. No image, no browser, no network.

Public entry: add_exploration_shapes(doc, graph, lang) -> bool (False if nothing drawn).
"""
from xml.sax.saxutils import escape

from docx.oxml import parse_xml

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"'
)

EMU_CM = 360000
_PAGE_W = int(16.2 * EMU_CM)       # usable content width (portrait A4 ~ 16.5cm)

# layout (natural coordinates, EMU)
_BOX_W = int(3.9 * EMU_CM)
_LINE_H = int(0.40 * EMU_CM)
_BOX_MIN_H = int(1.0 * EMU_CM)
_COL_GAP = int(1.5 * EMU_CM)
_ROW_GAP = int(0.55 * EMU_CM)
_CHARS_PER_LINE = 13               # ~ at 8pt in a 3.9cm box (CJK)
_MAX_LINES = 5

# ARTEX-ish palette per kind: (fill, border, text) hex, + white-on-red for findings
_STYLE = {
    "goal":    ("E8F0FE", "1A73E8", "174EA6"),
    "intent":  ("E6F4EA", "34A853", "1E6B34"),
    "fact":    ("FEF7E0", "F9AB00", "7A5900"),
    "finding": ("C8102E", "7A0A1C", "FFFFFF"),
}
_TAG = {
    "ko": {"goal": "목표", "intent": "수행", "fact": "사실", "finding": "취약점"},
    "en": {"goal": "Goal", "intent": "Task", "fact": "Fact", "finding": "Finding"},
}
_REL = {
    "ko": {"spawns": "파생", "derived_from": "기반", "proves": "입증"},
    "en": {"spawns": "spawns", "derived_from": "from", "proves": "proves"},
}


def _label(n, tag):
    kind = n.get("kind") or "fact"
    txt = " ".join((n.get("label") or "").split())
    head = tag.get(kind, kind)
    full = f"{head}: {txt}" if txt else head
    cap = _CHARS_PER_LINE * _MAX_LINES
    return full[:cap - 1] + "…" if len(full) > cap else full


def _ranks(nodes, edges):
    """Longest-path layering (left→right). Robust to cycles via a visit cap."""
    ids = [n["id"] for n in nodes]
    parents = {i: [] for i in ids}
    idset = set(ids)
    for e in edges:
        if e.get("src") in idset and e.get("dst") in idset and e["src"] != e["dst"]:
            parents[e["dst"]].append(e["src"])
    rank = {i: 0 for i in ids}
    for _ in range(len(ids) + 1):
        changed = False
        for i in ids:
            r = max((rank[p] + 1 for p in parents[i]), default=0)
            if r != rank[i]:
                rank[i] = r
                changed = True
        if not changed:
            break
    return rank


def _box_h(label):
    lines = min(_MAX_LINES, max(1, -(-len(label) // _CHARS_PER_LINE)))
    return max(_BOX_MIN_H, lines * _LINE_H + int(0.3 * EMU_CM))


def layout(graph, lang):
    """-> (positions {id:(x,y,w,h)}, nat_cx, nat_cy, nodes_by_id, tag, rel)."""
    tag, rel = _TAG.get(lang, _TAG["ko"]), _REL.get(lang, _REL["ko"])
    nodes = [n for n in graph.get("nodes", []) if n.get("id") is not None]
    rank = _ranks(nodes, graph.get("edges", []))
    cols = {}
    for n in nodes:
        cols.setdefault(rank[n["id"]], []).append(n)
    pos, col_x = {}, 0
    nat_cy = 0
    for c in sorted(cols):
        y = 0
        colw = _BOX_W
        for n in cols[c]:
            lbl = _label(n, tag)
            h = _box_h(lbl)
            pos[n["id"]] = (col_x, y, colw, h)
            y += h + _ROW_GAP
        nat_cy = max(nat_cy, y - _ROW_GAP)
        col_x += colw + _COL_GAP
    nat_cx = col_x - _COL_GAP if cols else 0
    return pos, max(nat_cx, 1), max(nat_cy, 1), {n["id"]: n for n in nodes}, tag, rel


def _node_xml(n, box, tag, sid):
    x, y, w, h = box
    fill, border, text = _STYLE.get(n.get("kind") or "fact", _STYLE["fact"])
    label = escape(_label(n, tag))
    bold = ' w:val="1"' if n.get("kind") == "finding" else ' w:val="0"'
    return f"""<wps:wsp>
<wps:cNvPr id="{sid}" name="n{n['id']}"/><wps:cNvSpPr/>
<wps:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>
<a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" fmla="val 10000"/></a:avLst></a:prstGeom>
<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>
<a:ln w="12700"><a:solidFill><a:srgbClr val="{border}"/></a:solidFill></a:ln></wps:spPr>
<wps:txbx><w:txbxContent><w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="0" w:after="0"/></w:pPr>
<w:r><w:rPr><w:b{bold}/><w:sz w:val="15"/><w:szCs w:val="15"/><w:color w:val="{text}"/></w:rPr>
<w:t xml:space="preserve">{label}</w:t></w:r></w:p></w:txbxContent></wps:txbx>
<wps:bodyPr rot="0" anchor="ctr" wrap="square" lIns="54864" tIns="27432" rIns="54864" bIns="27432"/>
</wps:wsp>"""


def _conn_xml(x1, y1, x2, y2, sid):
    ox, oy = min(x1, x2), min(y1, y2)
    cx, cy = abs(x2 - x1), abs(y2 - y1)
    flip = (' flipH="1"' if x2 < x1 else "") + (' flipV="1"' if y2 < y1 else "")
    return f"""<wps:wsp>
<wps:cNvPr id="{sid}" name="e{sid}"/><wps:cNvCnPr/>
<wps:spPr><a:xfrm{flip}><a:off x="{ox}" y="{oy}"/><a:ext cx="{max(cx,1)}" cy="{max(cy,1)}"/></a:xfrm>
<a:prstGeom prst="straightConnector1"><a:avLst/></a:prstGeom>
<a:ln w="9525"><a:solidFill><a:srgbClr val="9AA0A6"/></a:solidFill>
<a:tailEnd type="triangle" w="med" len="med"/></a:ln></wps:spPr><wps:bodyPr/></wps:wsp>"""


def _relbox_xml(cx, cy, label, sid):
    w, h = int(1.6 * EMU_CM), int(0.42 * EMU_CM)
    return f"""<wps:wsp>
<wps:cNvPr id="{sid}" name="r{sid}"/><wps:cNvSpPr/>
<wps:spPr><a:xfrm><a:off x="{cx - w // 2}" y="{cy - h // 2}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
<a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></wps:spPr>
<wps:txbx><w:txbxContent><w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="0" w:after="0"/></w:pPr>
<w:r><w:rPr><w:sz w:val="12"/><w:szCs w:val="12"/><w:color w:val="5F6368"/></w:rPr>
<w:t xml:space="preserve">{escape(label)}</w:t></w:r></w:p></w:txbxContent></wps:txbx>
<wps:bodyPr rot="0" anchor="ctr" wrap="none" lIns="9144" tIns="9144" rIns="9144" bIns="9144"/></wps:wsp>"""


def build_drawing_xml(graph, lang):
    pos, nat_cx, nat_cy, by_id, tag, rel = layout(graph, lang)
    if not pos:
        return None, 0, 0
    scale = min(1.0, _PAGE_W / nat_cx)
    ext_cx, ext_cy = int(nat_cx * scale), int(nat_cy * scale)

    shapes, sid = [], 100
    # connectors + rel labels under the nodes
    idset = set(by_id)
    for e in graph.get("edges", []):
        s, d = e.get("src"), e.get("dst")
        if s not in idset or d not in idset or s == d:
            continue
        sx, sy, sw, sh = pos[s]
        dx, dy, dw, dh = pos[d]
        # leave from the source's right-middle, arrive at the target's left-middle
        x1, y1 = sx + sw, sy + sh // 2
        x2, y2 = dx, dy + dh // 2
        shapes.append(_conn_xml(x1, y1, x2, y2, sid)); sid += 1
        rl = rel.get(e.get("rel"), e.get("rel") or "")
        if rl:
            shapes.append(_relbox_xml((x1 + x2) // 2, (y1 + y2) // 2, rl, sid)); sid += 1
    for nid, box in pos.items():
        shapes.append(_node_xml(by_id[nid], box, tag, sid)); sid += 1

    xml = f"""<w:drawing {_NS}>
<wp:inline distT="0" distB="0" distL="0" distR="0">
<wp:extent cx="{ext_cx}" cy="{ext_cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>
<wp:docPr id="900" name="ExplorationPath"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
<wpg:wgp><wpg:cNvGrpSpPr/>
<wpg:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{ext_cx}" cy="{ext_cy}"/>
<a:chOff x="0" y="0"/><a:chExt cx="{nat_cx}" cy="{nat_cy}"/></a:xfrm></wpg:grpSpPr>
{''.join(shapes)}
</wpg:wgp></a:graphicData></a:graphic></wp:inline></w:drawing>"""
    return xml, ext_cx, ext_cy


def add_exploration_shapes(doc, graph, lang="ko"):
    """Append the exploration graph as an editable shape group. Returns True if drawn."""
    if not graph or not graph.get("nodes"):
        return False
    xml, _, _ = build_drawing_xml(graph, lang)
    if not xml:
        return False
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run()._r.append(parse_xml(xml))
    return True
