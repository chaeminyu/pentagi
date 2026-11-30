"""Extract the '보안 대책' (remediation) block of each checklist item from the two
KPMG recommendation .docx files into templates/kpmg_remediation.json.

Keyed by checklist code (WEB.140, MOB.410, ...). Each value is an ordered list of
blocks: {"kind":"text","text":...} for a paragraph, {"kind":"code","text":...} for a
config/code table. Paragraph images are skipped (noted on stderr).

    python extract_remediation.py <web.docx> <mobile.docx> <out.json>
"""
import json
import re
import sys

import docx
from docx.oxml.ns import qn

CODE_RE = re.compile(r"^\[\s*(WEB|MOB)\.?\s*(\d{3})\s*\]")  # [WEB.140] / [MOB. 410]


def _txt(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _has_image(el):
    return el.find(".//" + qn("w:drawing")) is not None or el.find(".//" + qn("w:pict")) is not None


def _cell_text(tc):
    # join the cell's paragraphs by newline so code snippets keep their line breaks
    lines = ["".join(t.text or "" for t in p.iter(qn("w:t"))) for p in tc.findall(qn("w:p"))]
    return "\n".join(lines)


def _table_text(tbl):
    rows = []
    for tr in tbl.findall(qn("w:tr")):
        cells = [_cell_text(tc) for tc in tr.findall(qn("w:tc"))]
        rows.append("\t".join(c for c in cells) if len(cells) > 1 else (cells[0] if cells else ""))
    return "\n".join(r for r in rows if r.strip())


def _style(el):
    pPr = el.find(qn("w:pPr"))
    if pPr is None:
        return ""
    st = pPr.find(qn("w:pStyle"))
    return (st.get(qn("w:val")) or "") if st is not None else ""


def extract(path, out):
    d = docx.Document(path)
    body = d.element.body
    code = None          # current [XXX.NNN] item
    capturing = False    # inside a '보안 대책' subsection
    tag = path.rsplit("\\", 1)[-1]
    for el in body.iterchildren():
        t = _txt(el).strip()
        is_p = el.tag.endswith("}p")
        is_tbl = el.tag.endswith("}tbl")
        m = CODE_RE.match(t) if is_p else None
        if m:  # new item heading
            code = f"{m.group(1)}.{m.group(2)}"
            capturing = False
            out.setdefault(code, [])
            continue
        if is_p and t:
            # a heading starts/stops capture (web: '보안 대책', mobile: '대응 방안')
            if t.startswith("보안 대책") or t.startswith("대응 방안"):
                capturing = True
                continue
            if t in ("취약점 설명", "진단 방법", "점검 방법", "참고", "참고사항") or t.startswith("취약점"):
                capturing = False
                continue
        if not capturing or code is None:
            continue
        if is_p:
            if re.match(r"^\[(그림|표)\s*\d+\]", t):  # figure/table caption without the image
                continue
            if _has_image(el):
                sys.stderr.write(f"[img skipped] {tag} {code}\n")
                if t:
                    out[code].append({"kind": "text", "text": t})
                continue
            if t:
                out[code].append({"kind": "text", "text": t})
        elif is_tbl:
            ct = _table_text(el)
            if ct.strip():
                out[code].append({"kind": "code", "text": ct})


def main():
    web, mob, outpath = sys.argv[1], sys.argv[2], sys.argv[3]
    out = {}
    extract(web, out)
    extract(mob, out)
    # drop empties
    out = {k: v for k, v in out.items() if v}
    with open(outpath, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    codes = sorted(out)
    print("codes:", len(codes))
    print("WEB:", [c for c in codes if c.startswith("WEB")])
    print("MOB:", [c for c in codes if c.startswith("MOB")])


if __name__ == "__main__":
    main()
