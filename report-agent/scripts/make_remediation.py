"""Extract the '취약점 설명' and '보안 대책/대응 방안' text of each checklist item from the
two KPMG recommendation .docx files into templates/kpmg_remediation.json.

This JSON is a TEXT fallback only: section 7 (보안 권고안) is normally copied verbatim
from the source .docx (render/kpmg_reco.py, which keeps fonts/tables/figures). The JSON
is used just when a source item is missing, and no longer carries images.

Keyed by checklist code: {code: {"title":..., "desc":[block], "fix":[block]}} where a
block is {"kind":"text"|"code","text":...}.

    python make_remediation.py <web.docx> <mobile.docx> <out.json>
"""
import json
import re
import sys

import docx
from docx.oxml.ns import qn

CODE_RE = re.compile(r"^\[\s*(WEB|MOB)\.?\s*(\d{3})\s*\]")
CAP_RE = re.compile(r"^\[(그림|표)\s*\d+\]")


def _txt(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _cell_text(tc):
    lines = ["".join(t.text or "" for t in p.iter(qn("w:t"))) for p in tc.findall(qn("w:p"))]
    return "\n".join(lines)


def _table_text(tbl):
    rows = []
    for tr in tbl.findall(qn("w:tr")):
        cells = [_cell_text(tc) for tc in tr.findall(qn("w:tc"))]
        rows.append("\t".join(c for c in cells) if len(cells) > 1 else (cells[0] if cells else ""))
    return "\n".join(r for r in rows if r.strip())


def extract(path, out):
    d = docx.Document(path)
    code = None
    state = None  # None | "desc" | "fix"
    for el in d.element.body.iterchildren():
        t = _txt(el).strip()
        is_p = el.tag.endswith("}p")
        is_tbl = el.tag.endswith("}tbl")
        m = CODE_RE.match(t) if is_p else None
        if m:
            code = f"{m.group(1)}.{m.group(2)}"
            state = None
            out.setdefault(code, {"title": t[m.end():].strip(), "desc": [], "fix": []})
            continue
        if is_p and t:
            if t.startswith("취약점 설명"):
                state = "desc"; continue
            if t.startswith("보안 대책") or t.startswith("대응 방안"):
                state = "fix"; continue
            if t.startswith(("진단 방법", "점검 방법", "참고", "진단 기준")):
                state = None; continue
        if state is None or code is None:
            continue
        bucket = out[code][state]
        if is_p and t and not CAP_RE.match(t):
            bucket.append({"kind": "text", "text": t})
        elif is_tbl and state == "fix":
            ct = _table_text(el)
            if ct.strip():
                bucket.append({"kind": "code", "text": ct})


def main():
    web, mob, outpath = sys.argv[1], sys.argv[2], sys.argv[3]
    out = {}
    extract(web, out)
    extract(mob, out)
    out = {k: v for k, v in out.items() if v["desc"] or v["fix"]}
    with open(outpath, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    codes = sorted(out)
    print("codes:", len(codes))
    print("WEB:", [c for c in codes if c.startswith("WEB")])
    print("MOB:", [c for c in codes if c.startswith("MOB")])


if __name__ == "__main__":
    main()
