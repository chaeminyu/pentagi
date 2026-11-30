"""KPMG 점검 체크리스트 (보고서 2.1) — 취약점 분류의 단일 기준.

Korean names/division names follow the official Korean checklist (웹 34 / 모바일 14
items). English names reuse the English template wording where the item exists there.
Every finding's checklist_code must be one of these codes; the LLM picks it
(synthesize/classify.py) and the code below only validates and looks things up.

Per-item MITRE ATT&CK / CWE / OWASP is deterministic: once the item is chosen, the
enrichment follows from it (mobile items carry CWE only).
"""

# division code -> (ko, en)
DIVISIONS = {
    "WEB.100": ("단순 정보 노출", "Data Exposure"),
    "WEB.200": ("중요 정보 노출", "Sensitive Data Exposure"),
    "WEB.300": ("취약한 인증 및 권한", "Broken Authentication and Access Control"),
    "WEB.400": ("불충분한 세션관리", "Session Management"),
    "WEB.500": ("명령 실행", "Remote Control Execution"),
    "WEB.600": ("Injection", "Injection"),
    "WEB.700": ("기타", "Etc."),
    "MOB.100": ("데이터 전송", "Data Transfer"),
    "MOB.200": ("데이터 관리", "Data Management"),
    "MOB.300": ("설정 미흡", "Insufficient Settings"),
    "MOB.400": ("기타", "Other"),
}

# (code, ko name, en name, android, ios)  — android/ios only meaningful for MOB
_ITEMS = [
    ("WEB.110", "불필요 파일/페이지 노출", "Unnecessary File or Page Exposure"),
    ("WEB.120", "부적절한 로그인 실패 메시지", "Insecure Login Failed Message"),
    ("WEB.130", "주석처리 중요정보 노출", "Sensitive Data Exposure in Comment"),
    ("WEB.140", "에러 메시지 노출", "Error Handling"),
    ("WEB.150", "Default Page 노출", "Default Page Exposure"),
    ("WEB.160", "서버 버전 정보 노출", "Fingerprint Web Server"),
    ("WEB.210", "중요정보 평문 전송", "Cleartext Transmission of Sensitive Information"),
    ("WEB.220", "중요정보 평문 노출", "Cleartext Exposure of Sensitive Information"),
    ("WEB.230", "파일 다운로드", "File Download (Directory Traversal)"),
    ("WEB.240", "디렉터리 리스팅", "Directory Listing"),
    ("WEB.250", "소스코드 노출 및 설정파일 노출", "Source Code and Configuration File Exposure"),
    ("WEB.310", "추측 가능한 계정/비밀번호", "Guessable Account or Password"),
    ("WEB.320", "Brute-Force 허용", "Brute-Force Attack"),
    ("WEB.330", "불충분한 인증", "Insufficient Authentication"),
    ("WEB.340", "불충분한 인가", "Insufficient Authorization"),
    ("WEB.350", "Cross Site Script", "Cross Site Script"),
    ("WEB.360", "크로스 사이트 요청 변조(CSRF)", "Cross-site Request Forgery(CSRF)"),
    ("WEB.370", "관리 페이지 접근 제어", "Access Control for Administrative Page"),
    ("WEB.410", "쿠키 변조", "Cookie Tampering"),
    ("WEB.420", "세션 예측", "Session ID Guessing"),
    ("WEB.430", "세션 만료", "Session Expiration"),
    ("WEB.440", "세션 고정", "Session Fixation"),
    ("WEB.510", "Command Injection", "Command Injection"),
    ("WEB.520", "LFI/RFI", "LFI/RFI"),
    ("WEB.530", "파일 업로드", "Unrestricted File Upload"),
    ("WEB.540", "Server Side Request Forgery(SSRF)", "Server Side Request Forgery(SSRF)"),
    ("WEB.550", "Buffer Overflow", "Buffer Overflow"),
    ("WEB.560", "Format String Bug", "Format String Bug"),
    ("WEB.610", "SQL Injection", "SQL Injection"),
    ("WEB.620", "LDAP Injection", "LDAP Injection"),
    ("WEB.630", "SSI Injection", "SSI Injection"),
    ("WEB.640", "XPath Injection", "XPath Injection"),
    ("WEB.650", "XXE Injection", "XXE Injection"),
    ("WEB.710", "검증되지 않은 Redirect/Forward", "Unvalidated Redirects and Forward"),
    ("MOB.110", "중요정보 평문 전송", "Plain text transfer of sensitive data", True, True),
    ("MOB.210", "중요정보 평문 저장", "Plain text storage of sensitive information in device", True, True),
    ("MOB.220", "클립보드에 중요정보 노출", "Sensitive Data Exposure in Clipboard", True, False),
    ("MOB.230", "소스코드 내 중요정보 평문 저장", "Plain text storage of sensitive information in source code", True, True),
    ("MOB.310", "암시적 Intent 취약점", "Implicit Intent Vulnerability", True, False),
    ("MOB.320", "Activity/Controller View 강제 호출 취약점", "Activity/Controller View Force Call Vulnerability", True, True),
    ("MOB.330", "Broadcast Receiver 취약점", "Broadcast Receiver Vulnerability", True, False),
    ("MOB.340", "Service 취약점", "Service Vulnerability", True, False),
    ("MOB.350", "Content Provider 취약점", "Content Provider Vulnerability", True, False),
    ("MOB.360", "취약한 WebView 설정", "Vulnerable WebView Settings", True, False),
    ("MOB.410", "URI Scheme 검증 미흡", "URI Scheme Insufficient Validation", True, True),
    ("MOB.420", "App Log 내 중요정보 노출", "Sensitive Data Exposure in APP Log", True, True),
    ("MOB.430", "취약한 백업 설정", "Vulnerable Backup Settings", True, False),
    ("MOB.440", "Command Injection", "Command Injection", True, False),
]

# code -> (tactic_id, tactic_name, technique_id, technique_name, cwe, owasp_2021)
_ENRICH = {
    "WEB.110": ("TA0043", "Reconnaissance", "T1595.003", "Active Scanning: Wordlist Scanning", "CWE-538", "A05:2021"),
    "WEB.120": ("TA0043", "Reconnaissance", "T1589", "Gather Victim Identity Information", "CWE-204", "A07:2021"),
    "WEB.130": ("TA0043", "Reconnaissance", "T1592", "Gather Victim Host Information", "CWE-615", "A05:2021"),
    "WEB.140": ("TA0043", "Reconnaissance", "T1592", "Gather Victim Host Information", "CWE-209", "A05:2021"),
    "WEB.150": ("TA0043", "Reconnaissance", "T1592", "Gather Victim Host Information", "CWE-497", "A05:2021"),
    "WEB.160": ("TA0043", "Reconnaissance", "T1592.002", "Gather Victim Host Information: Software", "CWE-497", "A05:2021"),
    "WEB.210": ("TA0006", "Credential Access", "T1040", "Network Sniffing", "CWE-319", "A02:2021"),
    "WEB.220": ("TA0009", "Collection", "T1213", "Data from Information Repositories", "CWE-200", "A01:2021"),
    "WEB.230": ("TA0009", "Collection", "T1213", "Data from Information Repositories", "CWE-22", "A01:2021"),
    "WEB.240": ("TA0007", "Discovery", "T1083", "File and Directory Discovery", "CWE-548", "A05:2021"),
    "WEB.250": ("TA0006", "Credential Access", "T1552.001", "Unsecured Credentials: Credentials In Files", "CWE-540", "A05:2021"),
    "WEB.310": ("TA0001", "Initial Access", "T1078", "Valid Accounts", "CWE-521", "A07:2021"),
    "WEB.320": ("TA0006", "Credential Access", "T1110", "Brute Force", "CWE-307", "A07:2021"),
    "WEB.330": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-287", "A07:2021"),
    "WEB.340": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-285", "A01:2021"),
    "WEB.350": ("TA0001", "Initial Access", "T1189", "Drive-by Compromise", "CWE-79", "A03:2021"),
    "WEB.360": ("TA0002", "Execution", "T1204.001", "User Execution: Malicious Link", "CWE-352", "A01:2021"),
    "WEB.370": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-284", "A01:2021"),
    "WEB.410": ("TA0005", "Defense Evasion", "T1550.004", "Use Alternate Authentication Material: Web Session Cookie", "CWE-565", "A07:2021"),
    "WEB.420": ("TA0006", "Credential Access", "T1539", "Steal Web Session Cookie", "CWE-330", "A07:2021"),
    "WEB.430": ("TA0006", "Credential Access", "T1539", "Steal Web Session Cookie", "CWE-613", "A07:2021"),
    "WEB.440": ("TA0006", "Credential Access", "T1539", "Steal Web Session Cookie", "CWE-384", "A07:2021"),
    "WEB.510": ("TA0002", "Execution", "T1059", "Command and Scripting Interpreter", "CWE-78", "A03:2021"),
    "WEB.520": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-98", "A03:2021"),
    "WEB.530": ("TA0003", "Persistence", "T1505.003", "Server Software Component: Web Shell", "CWE-434", "A04:2021"),
    "WEB.540": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-918", "A10:2021"),
    "WEB.550": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-120", ""),
    "WEB.560": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-134", ""),
    "WEB.610": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-89", "A03:2021"),
    "WEB.620": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-90", "A03:2021"),
    "WEB.630": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-97", "A03:2021"),
    "WEB.640": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-643", "A03:2021"),
    "WEB.650": ("TA0001", "Initial Access", "T1190", "Exploit Public-Facing Application", "CWE-611", "A05:2021"),
    "WEB.710": ("TA0001", "Initial Access", "T1566.002", "Phishing: Spearphishing Link", "CWE-601", "A01:2021"),
    "MOB.110": ("", "", "", "", "CWE-319", ""), "MOB.210": ("", "", "", "", "CWE-312", ""),
    "MOB.220": ("", "", "", "", "CWE-200", ""), "MOB.230": ("", "", "", "", "CWE-798", ""),
    "MOB.310": ("", "", "", "", "CWE-927", ""), "MOB.320": ("", "", "", "", "CWE-926", ""),
    "MOB.330": ("", "", "", "", "CWE-925", ""), "MOB.340": ("", "", "", "", "CWE-926", ""),
    "MOB.350": ("", "", "", "", "CWE-926", ""), "MOB.360": ("", "", "", "", "CWE-749", ""),
    "MOB.410": ("", "", "", "", "CWE-939", ""), "MOB.420": ("", "", "", "", "CWE-532", ""),
    "MOB.430": ("", "", "", "", "CWE-530", ""), "MOB.440": ("", "", "", "", "CWE-78", ""),
}

ITEMS = {}
for _row in _ITEMS:
    _code, _ko, _en = _row[:3]
    ITEMS[_code] = {
        "code": _code, "division": _code[:4] + _code[4] + "00", "ko": _ko, "en": _en,
        "android": _row[3] if len(_row) > 3 else None, "ios": _row[4] if len(_row) > 4 else None,
    }
ORDER = {c: i for i, c in enumerate(ITEMS)}

# label for findings the LLM could not place on any checklist item (kept, listed last)
OUT_OF_CHECKLIST = {"ko": "체크리스트 외 (참고)", "en": "Outside checklist (reference)"}


def item(code):
    return ITEMS.get((code or "").strip().upper())


def name(code, lang="ko"):
    it = item(code)
    return it[lang if lang in ("ko", "en") else "ko"] if it else ""


def division_label(div_code, lang="ko"):
    d = DIVISIONS.get(div_code)
    return f"{div_code} {d[0 if lang == 'ko' else 1]}" if d else ""


def enrichment(code):
    """(mitre dict or None, {'cwe':..,'owasp':..})"""
    e = _ENRICH.get(code)
    if not e:
        return None, {}
    tac, tac_n, tech, tech_n, cwe, owasp = e
    mitre = ({"tactic_id": tac, "tactic_name": tac_n, "technique_id": tech, "technique_name": tech_n}
             if tac else None)
    return mitre, {k: v for k, v in (("cwe", cwe), ("owasp", owasp)) if v}


def catalog_text(platforms=("WEB", "MOB")):
    """Compact catalog for the LLM prompt: one line per item, Korean + English."""
    lines = []
    for div, (dko, den) in DIVISIONS.items():
        if div[:3] not in platforms:
            continue
        lines.append(f"{div} {dko} / {den}")
        for c, it in ITEMS.items():
            if it["division"] == div:
                lines.append(f"  {c}  {it['ko']} / {it['en']}")
    return "\n".join(lines)
