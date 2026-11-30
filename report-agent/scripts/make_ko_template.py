"""Regenerate templates/kpmg_template_ko.docx from the English template: section-2
headings get literal Korean numbers with the style's auto-number suppressed, and the
methodology tables/intro are translated. Acronyms (XSS/CSRF/SSRF/SQL/LFI/RFI/XXE) kept."""
import copy
import os
import re
import shutil
import sys

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import checklist as CL  # noqa: E402  — the official Korean checklist (웹 34 / 모바일 14)
SRC = os.path.join(HERE, "templates", "kpmg_template.docx")
DST = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "templates", "kpmg_template_ko.docx")


def norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


# headings -> (korean literal-numbered, is_heading)
HEAD = {
    "Approach & Methodology": "2. 접근 방법 및 방법론",
    "Inspection Checklist(KPMG)": "2.1 점검 체크리스트 (KPMG)",
    "Web": "2.1.1 웹",
    "Mobile": "2.1.2 모바일",
    "Testing Tool": "2.2 점검 도구",
}
INTRO = {
    "The software or tools used to conduct manual testing are as follows.":
        "수동 점검에 사용된 소프트웨어 또는 도구는 다음과 같습니다.",
}
WEB_INTRO = ("OWASP(Open Web Application Security Project)에서 지정한 10대 웹 어플리케이션 취약점과 "
             "국정원 8대 취약점을 이용한 공격을 병행하여 수행하며, 각 점검 내역은 다음과 같습니다.")
MOB_NOTE = "* Server Side 점검은 WEB 진단항목 참고"
PREFIX = [
    ("The manual testing is conducted",
     "수동 점검은 OWASP Top 10 및 주요 정보통신기반 취약점 범주를 반영한 아래 항목에 따라 수행됩니다."),
    ("(※ Risk is determined",
     "(※ 위험도는 서비스의 가치와 각 취약점의 영향에 따라 컨설턴트가 산정합니다.)"),
    ("[TABLE 4]", "[표 4] 웹 애플리케이션 점검 체크리스트"),
    ("[TABLE 5]", "[표 5] 모바일 애플리케이션 점검 체크리스트"),
    ("[TABLE 6]", "[표 6] 수동 점검 도구"),
]
CELL = {
    # table headers
    "No.": "번호", "No": "번호", "Division": "구분", "Code": "코드",
    "Types of vulnerabilities": "취약점 유형", "Types of Vulnerability": "취약점 유형",
    "Risk": "위험도", "Remark": "비고", "Tool": "도구", "Description": "설명",
    "Application": "적용 대상", "WEB": "웹", "MOBILE": "모바일",
    # risk
    "High": "높음", "Med": "보통", "Mid": "보통", "Low": "낮음",
    # web divisions
    "WEB.100 Data Exposure": "WEB.100 / 정보 노출",
    "WEB.200 Sensitive Data Exposure": "WEB.200 / 민감정보 노출",
    "WEB.300 Broken Access Control": "WEB.300 / 접근통제 취약",
    "WEB. 400 Session Management": "WEB.400 / 세션 관리",
    "WEB.500 Remote Control Execution": "WEB.500 / 원격 명령 실행",
    "WEB.600 Injection": "WEB.600 / 인젝션",
    "WEB.700 Etc.": "WEB.700 / 기타",
    # mobile divisions
    "MOB.100 /Data Transfer": "MOB.100 / 데이터 전송",
    "MOB.200 /Data Management": "MOB.200 / 데이터 관리",
    "MOB.400 /Insufficient Settings": "MOB.400 / 설정 미흡",
    "MOB.500 /Other": "MOB.500 / 기타",
    # web vuln types
    "Unnecessary File or Page Exposure": "불필요한 파일 또는 페이지 노출",
    "Insecure Login Failed Message": "안전하지 않은 로그인 실패 메시지",
    "Sensitive Data Exposure in Comment": "주석 내 민감정보 노출",
    "Error Handling": "오류 처리", "Default Page Exposure": "기본 페이지 노출",
    "Fingerprint Web Server": "웹 서버 핑거프린팅",
    "Cleartext Transmission of Sensitive Information": "민감정보 평문 전송",
    "Cleartext Exposure of Sensitive Information": "민감정보 평문 노출",
    "Directory Traversal": "디렉터리 트래버설", "Directory Listing": "디렉터리 리스팅",
    "Source Code Exposure": "소스코드 노출",
    "Guessable Account or Password": "추측 가능한 계정 또는 비밀번호",
    "Brute-Force Attack": "무차별 대입 공격", "Broken Access Control": "접근통제 취약",
    "Cross Site Script": "크로스 사이트 스크립트 (XSS)",
    "Cross-site Request Forgery(CSRF)": "크로스 사이트 요청 위조 (CSRF)",
    "Access Control for Administrative Page": "관리자 페이지 접근통제",
    "Missing Function Level Access Control": "기능 수준 접근통제 누락",
    "Cookie Tampering": "쿠키 변조", "Session ID Guessing": "세션 ID 추측",
    "Session Expiration": "세션 만료", "Session Fixation": "세션 고정",
    "Command Injection": "명령어 인젝션", "LFI/RFI": "LFI/RFI (로컬/원격 파일 삽입)",
    "Unrestricted File Upload": "무제한 파일 업로드",
    "Server Side Request Forgery(SSRF)": "서버 사이드 요청 위조 (SSRF)",
    "Buffer Overflow": "버퍼 오버플로", "Format String Bug": "포맷 스트링 버그",
    "SQL Injection": "SQL 인젝션", "XPath Injection": "XPath 인젝션",
    "XXE Injection": "XXE 인젝션",
    "Unvalidated Redirects and Forward": "검증되지 않은 리다이렉트 및 포워드",
    # mobile vuln types
    "Plain text transfer of sensitive data": "민감 데이터 평문 전송",
    "Plain text storage of sensitive information in device": "기기 내 민감정보 평문 저장",
    "Sensitive Data Exposure in Clipboard": "클립보드 내 민감정보 노출",
    "Plain text storage of sensitive information in source code": "소스코드 내 민감정보 평문 저장",
    "Implicit Intent Vulnerability": "암시적 인텐트 취약점",
    "Activity/Controller View Force Call Vulnerability": "액티비티/컨트롤러 뷰 강제 호출 취약점",
    "Broadcast Receiver Vulnerability": "브로드캐스트 리시버 취약점",
    "Service Vulnerability": "서비스 컴포넌트 취약점",
    "Content Provider Vulnerability": "콘텐츠 프로바이더 취약점",
    "Vulnerable WebView Settings": "취약한 WebView 설정",
    "URI Scheme Insufficient Validation": "URI 스킴 검증 미흡",
    "Sensitive Data Exposure in APP Log": "앱 로그 내 민감정보 노출",
    "Vulnerable Backup Settings": "취약한 백업 설정",
    # tool descriptions
    "Web proxy that tampers request, response messages": "요청·응답 메시지를 변조하는 웹 프록시",
    "Dynamic instrumentation toolkit": "동적 계측 툴킷",
    "Android Emulator": "안드로이드 에뮬레이터",
}


def set_text(p, text, suppress_num=False):
    if p.runs:
        p.runs[0].text = text
        for r in p.runs[1:]:
            r.text = ""
    else:
        p.add_run(text)
    if suppress_num:
        pPr = p._p.find(qn("w:pPr"))
        if pPr is None:
            pPr = OxmlElement("w:pPr")
            p._p.insert(0, pPr)
        for old in pPr.findall(qn("w:numPr")):
            pPr.remove(old)
        numPr = OxmlElement("w:numPr")
        ilvl = OxmlElement("w:ilvl"); ilvl.set(qn("w:val"), "0")
        numId = OxmlElement("w:numId"); numId.set(qn("w:val"), "0")  # 0 = no list numbering
        numPr.append(ilvl); numPr.append(numId)
        pPr.append(numPr)


shutil.copyfile(SRC, DST)
d = Document(DST)

# paragraphs within section 2
inrange = False
for p in d.paragraphs:
    t = norm(p.text)
    if t == "Approach & Methodology":
        inrange = True
    elif "Executive Summary" in t and t != "Approach & Methodology":
        inrange = False
    if not inrange:
        continue
    if t in HEAD:
        set_text(p, HEAD[t], suppress_num=True)
        continue
    if t in INTRO:
        set_text(p, INTRO[t])
        continue
    for pre, tr in PREFIX:
        if t.startswith(pre):
            set_text(p, tr)
            break

# tables: translate cells by exact normalized match
hit = miss = 0
for tb in d.tables:
    for row in tb.rows:
        for cell in row.cells:
            key = norm(cell.text)
            if key in CELL:
                set_text(cell.paragraphs[0], CELL[key])
                hit += 1
            elif key and re.search(r"[A-Za-z]{3,}", key) and "WEB." not in key and "MOB." not in key:
                miss += 1


# ---- 2.1 checklist tables: rebuilt row by row from checklist.py -----------------
# The Korean checklist differs from the English template (WEB.620 LDAP / WEB.630 SSI
# added, MOB.300 설정 미흡), so the rows are regenerated, not translated.

def _cells(tr):
    return tr.findall(qn("w:tc"))


def _set_cell(tc, lines):
    """Write lines into the cell's paragraphs (reusing their formatting)."""
    ps = tc.findall(qn("w:p"))
    from docx.text.paragraph import Paragraph
    for i, p in enumerate(ps):
        set_text(Paragraph(p, None), lines[i] if i < len(lines) else "")
    for extra in lines[len(ps):]:
        np = copy.deepcopy(ps[-1])
        tc.append(np)
        set_text(Paragraph(np, None), extra)


def _vmerge(tc, val):
    pr = tc.find(qn("w:tcPr"))
    if pr is None:
        pr = OxmlElement("w:tcPr")
        tc.insert(0, pr)
    for old in pr.findall(qn("w:vMerge")):
        pr.remove(old)
    vm = OxmlElement("w:vMerge")
    if val:
        vm.set(qn("w:val"), val)
    # schema order: tcW, gridSpan, vMerge ... -> after tcW/gridSpan
    anchor = pr.find(qn("w:gridSpan"))
    if anchor is None:
        anchor = pr.find(qn("w:tcW"))
    if anchor is not None:
        anchor.addnext(vm)
    else:
        pr.insert(0, vm)


def _drop_column(tbl, idx, into):
    grid = tbl.find(qn("w:tblGrid"))
    cols = grid.findall(qn("w:gridCol"))
    w = int(cols[into].get(qn("w:w"))) + int(cols[idx].get(qn("w:w")))
    cols[into].set(qn("w:w"), str(w))
    grid.remove(cols[idx])
    for tr in tbl.findall(qn("w:tr")):
        tcs = _cells(tr)
        tr.remove(tcs[idx])
        tw = tcs[into].find(qn("w:tcPr") + "/" + qn("w:tcW"))
        if tw is not None:
            tw.set(qn("w:w"), str(w)); tw.set(qn("w:type"), "dxa")


def rebuild(tbl, prefix, header, row_fn):
    trs = tbl.findall(qn("w:tr"))
    head, proto = trs[0], trs[1]
    for tc, text in zip(_cells(head), header):
        _set_cell(tc, [text])
    for tr in trs[1:]:
        tbl.remove(tr)
    prev = None
    items = [it for c, it in CL.ITEMS.items() if c.startswith(prefix)]
    for n, it in enumerate(items, 1):
        last_in_div = n == len(items) or items[n]["division"] != it["division"]
        tr = copy.deepcopy(proto)
        tcs = _cells(tr)
        first = it["division"] != prev
        dko = CL.DIVISIONS[it["division"]][0]
        for i, val in enumerate(row_fn(n, it, dko)):
            _set_cell(tcs[i], val if i == 1 and first else ([] if i == 1 else [val]))
        _vmerge(tcs[1], "restart" if first else None)
        if not last_in_div:   # keep a division's rows on one page (no split merged label)
            for p in tr.iter(qn("w:p")):
                ppr = p.find(qn("w:pPr"))
                if ppr is None:
                    ppr = OxmlElement("w:pPr")
                    p.insert(0, ppr)
                if ppr.find(qn("w:keepNext")) is None:
                    kn = OxmlElement("w:keepNext")
                    sty = ppr.find(qn("w:pStyle"))
                    (sty.addnext(kn) if sty is not None else ppr.insert(0, kn))
        prev = it["division"]
        tbl.append(tr)
    # the template's header row uses double rules; the checklist tables use single lines
    for el in tbl.iter():
        if el.get(qn("w:val")) == "double" and el.getparent().tag in (qn("w:tcBorders"), qn("w:tblBorders")):
            el.set(qn("w:val"), "single")
    return len(items)


def _table_with(prefix):
    for tb in d.tables:
        if any(norm(r.cells[2].text).startswith(prefix + ".") for r in tb.rows[1:3] if len(r.cells) > 2):
            return tb
    raise SystemExit(f"checklist table {prefix} not found")


web = _table_with("WEB")._tbl
_drop_column(web, 4, 3)                     # Korean checklist has no 위험도 column for web
n_web = rebuild(web, "WEB", ["번호", "분류", "Code", "취약점 항목", "비고"],
                lambda n, it, dko: [str(n), [it["division"], dko], it["code"], it["ko"], ""])
mob = _table_with("MOB")._tbl
o = lambda b: "○" if b else ""  # noqa: E731
n_mob = rebuild(mob, "MOB", ["번호", "분류", "Code", "취약점 항목", "위험도", "Android", "iOS", "비고"],
                lambda n, it, dko: [str(n), [it["division"], dko], it["code"], it["ko"], "",
                                    o(it["android"]), o(it["ios"]), ""])

# web intro sentence (official Korean wording) and the mobile footnote
from docx.text.paragraph import Paragraph  # noqa: E402
body = d.element.body
seen_web = False
for el in list(body.iterchildren()):
    if el.tag == qn("w:p"):
        t = norm("".join(x.text or "" for x in el.iter(qn("w:t"))))
        if t == "2.1.1 웹":
            seen_web = True
        elif seen_web and t.startswith("수동 점검은 OWASP"):
            set_text(Paragraph(el, None), WEB_INTRO)
            seen_web = False
    if el is mob:
        note_src = next(p for p in body.iterchildren() if p.tag == qn("w:p") and
                        norm("".join(x.text or "" for x in p.iter(qn("w:t")))).startswith("(※ 위험도"))
        note = copy.deepcopy(note_src)
        set_text(Paragraph(note, None), MOB_NOTE)
        el.addnext(note)
print(f"checklist tables rebuilt: web {n_web} rows, mobile {n_mob} rows")

d.save(DST)
print("ko template rebuilt. cells translated:", hit, "| untranslated english-ish cells:", miss)
print("size MB:", round(os.path.getsize(DST) / 1024 / 1024, 1))
