"""보고서 라벨 레이어 (i18n).

기본 언어는 한국어(ko). 영문본이 필요하면 render 시 lang='en'.
내용(findings/assets/증거)은 데이터에서 오고, 여기 있는 건 **고정 라벨**(섹션 제목,
표 헤더, 정형 문구)뿐이다. 새 라벨은 두 언어 모두에 추가한다.

사용:
    from .strings import L, risk_disp
    L(lang, "ov.title")                      # 섹션 제목(문자열)
    L(lang, "ov.bg_body", client="KGC")      # 포맷 치환
    L(lang, "tbl.scope")                      # 표 헤더(리스트)
    risk_disp(lang, "High")                   # 위험도 표시값(색상은 style.RISK_FILL 참조)
"""

# 위험도 표시값. 색상 매칭은 style.RISK_FILL 이 한/영 키를 모두 가지므로 깨지지 않는다.
_RISK = {
    "ko": {"High": "높음", "Medium": "보통", "Low": "낮음", "Info": "정보"},
    "en": {"High": "High", "Medium": "Medium", "Low": "Low", "Info": "Info"},
}

# KPMG 웹 점검 체크리스트 (2.1). 기법 약어(XSS/SQLi 등)는 공용이라 보존.
_CHECKLIST = {
    "ko": [
        ["WEB.100", "단순 정보 노출", "불필요 파일/페이지, 로그인 실패 메시지, 주석·에러 메시지, Default Page, 서버 버전 정보", "Low"],
        ["WEB.200", "중요 정보 노출", "평문 전송/노출, 파일 다운로드, 디렉터리 리스팅, 소스코드·설정파일 노출", "High"],
        ["WEB.300", "취약한 인증 및 권한", "추측 가능 계정, Brute-Force, 불충분한 인증/인가, XSS, CSRF, 관리 페이지 접근 제어", "High"],
        ["WEB.400", "불충분한 세션관리", "쿠키 변조, 세션 예측/만료/고정", "High"],
        ["WEB.500", "명령 실행", "Command Injection, LFI/RFI, 파일 업로드, SSRF, Buffer Overflow, Format String Bug", "High"],
        ["WEB.600", "Injection", "SQL / LDAP / SSI / XPath / XXE Injection", "High"],
        ["WEB.700", "기타", "검증되지 않은 Redirect/Forward", "Medium"],
    ],
    "en": [
        ["WEB100", "Data Exposure", "Unnecessary File/Page, Insecure Login Message, Error Handling", "Low"],
        ["WEB200", "Sensitive Data Exposure", "Cleartext Transmission/Exposure, Directory Traversal/Listing", "High"],
        ["WEB300", "Broken Access Control", "Guessable Account, Brute Force, IDOR, XSS, CSRF, Missing FLAC", "High"],
        ["WEB400", "Session Management", "Cookie Tampering, Session Guessing/Fixation, Session Expiration", "High"],
        ["WEB500", "Remote Control Execution", "LFI/RFI, Unrestricted Upload, SSRF, Buffer Overflow", "High"],
        ["WEB600", "Injection", "SQL / XPath / XXE Injection", "High"],
        ["WEB700", "Etc.", "Unvalidated Redirects and Forwards", "Medium"],
    ],
}

STR = {
    "ko": {
        # 표지/헤더/목차
        "hdr.report": "모의해킹 결과보고서",
        "toc.contents": "목차",
        "toc.tables": "표 목차",
        "toc.figures": "그림 목차",
        # 1 개요
        "ov.title": "1. 개요",
        "ov.bg": "1.1 배경 및 목적",
        "ov.bg_body": "본 {client} 모의해킹 프로젝트는 자산의 취약점을 식별하고 보안 위협 수준을 "
                      "판단하여 보호 대책을 수립하는 것을 목적으로 합니다.",
        "ov.scope": "1.2 점검 범위",
        "ov.timeline": "1.3 수행 일정",
        "ov.contact": "1.4 연락처",
        "tbl.scope": ["No", "유형", "서비스", "URL/대상", "비고"],
        "tbl.timeline": ["단계", "기간"],
        "tbl.contacts": ["성명", "직위", "소속", "비고"],
        # 2 방법론
        "me.title": "2. 접근 방법 및 방법론",
        "me.checklist": "2.1 점검 체크리스트 (KPMG)",
        "me.checklist_body": "수동 점검은 KPMG 웹/모바일 점검 체크리스트(WEB100-700 / MOB100-540)를 "
                             "기준으로 수행하며, OWASP Top 10 및 주요 정보통신기반 취약점 범주를 반영합니다. "
                             "위험도는 서비스의 가치와 각 취약점의 영향에 따라 컨설턴트가 산정합니다. "
                             "웹 구분 요약은 아래와 같습니다.",
        "tbl.checklist": ["구분", "범주", "대표 점검 항목", "위험도"],
        "me.tool": "2.2 점검 도구",
        "tbl.tool": ["도구", "설명"],
        "me.hitl": "2.3 Human-in-the-Loop(HITL) 통제",
        "me.hitl_body": "모든 공격 행위는 Human-in-the-Loop 통제 하에 수행됩니다. AI 에이전트는 승인된 "
                        "범위(RoE) 내에서만 동작하며, 위험도에 따라 통제 구간을 아래와 같이 구분합니다. "
                        "승인·거부 이력은 '8. 통제 증빙'에 감사추적으로 기록됩니다.",
        "tbl.hitl": ["Tier", "구간", "행위 유형", "운용자 개입"],
        "hitl.rows": [
            ["Tier 0", "자동", "읽기 전용 정찰·관측 (DNS / TCP / TLS / OSINT)", "없음"],
            ["Tier 1", "통지", "스코어러 판정·점수 변화, 단계 전환", "비차단 통지"],
            ["Tier 2", "승인", "실제 익스플로잇 실행, 대상 데이터 변경·업로드, 스코프 경계 이탈", "차단 후 사전 승인 필수"],
        ],
        # 3 요약
        "es.title": "3. 요약 (Executive Summary)",
        "es.empty": "이번 수행 단계에서는 확증된 취약점(finding)이 도출되지 않았습니다 "
                    "(정찰·정적분석 단계). 공격 표면 수집 및 통제 증빙은 아래 해당 섹션을 참조하시기 바랍니다.",
        "es.auto": "모의해킹 결과, 총 {n}건의 취약점이 식별되었습니다. 세부 유형은 {parts}입니다.",
        "es.case": "{t} {n}건",
        "es.sub": "3.1 진단 결과 요약",
        "es.lead": "{s}개 서비스를 대상으로 모의해킹한 결과, 총 {n}개의 취약점이 발견되었습니다"
                   "(점검 범주 {i}개, 위험도별: {risk}).",
        "es.risk_part": "{r} {n}건",
        "es.banner": "Vulnerability Analysis & Assessment Result",
        "tbl.es_left": ["No", "구분", "서비스", "발견된 취약점", "취약 내용"],
        "tbl.es_right": ["이행진단 결과", "진단 날짜", "수행원", "비고"],
        "es.none": "발견된 취약점 없음",
        "cap.es": "진단 결과 요약",
        "tbl.risk": ["위험도", "건수"],
        # 모의해킹 결과(마스터표)
        "mt.title": "모의해킹 점검 결과",
        "tbl.master": ["No", "유형", "서비스", "취약점", "코드", "위험도", "설명"],
        # 4 공격 표면
        "as.title": "4. 공격 표면 (Attack Surface)",
        "as.body": "아래는 정찰 단계에서 확인된 외부 노출 자산입니다 "
                   "(읽기 전용 DNS·TCP·TLS 관측 기준).",
        "tbl.assets": ["호스트", "IP", "열린 포트", "TLS 발급기관", "만료일", "HTTP"],
        # 5 취약점 상세
        "fd.title": "5. 취약점 상세",
        "fd.empty": "확증된 취약점 findings는 취약점 진단/Scorer 출력 연동 후 자동 생성됩니다 "
                    "(본 산출물은 통제 증빙 단계).",
        "kv.status": "상태", "kv.service": "서비스", "kv.risk": "위험도",
        "kv.checklist": "체크리스트", "kv.menu": "메뉴", "kv.url": "URL",
        "kv.parameter": "파라미터", "kv.mitre": "MITRE ATT&CK", "kv.solution": "조치 방안",
        "fd.bizimpact": "비즈니스 영향: ",
        "fd.evidence": "[증거] ", "fd.ref": "참조",
        # 5.x.y 취약점 요약표 (예시 보고서 '결과 상세' 표 복제: 항목/내용 2열)
        "tbl.detail": ["항목", "내용"],
        "fd.cur": "취약 현황", "fd.menu": "취약 메뉴", "fd.url": "취약 URL",
        "fd.param": "취약 Parameter", "fd.fix_short": "대응 방안",
        "cap.detail": "{service} – {title} 취약점 요약",
        # 6 공격 경로
        "ap.title": "6. 공격 경로 분석 (MITRE ATT&CK)",
        "tbl.attackpath": ["No.", "MITRE 기법", "취약점", "이동 시나리오"],
        "ap.recs": "권고 사항:",
        "ap.graph": "공격 경로 (Exploration Path)",
        "cap.graph": "공격 경로 — 탐색 그래프",
        # 7 보안 권고안 (KPMG 권고안 원문: 취약점 설명 + 보안 대책)
        "rc.title": "7. 보안 권고안",
        "rc.desc": "취약점 설명",
        "rc.fix": "보안 대책",
        # 8 통제 증빙
        "ce.title": "8. 통제 증빙 (HITL 감사추적)",
        "ce.body": "수행 기간 동안 AI는 Human-in-the-Loop 통제 하에 동작했습니다. 아래 항목은 운용자 "
                   "승인을 위해 멈춘 지점과, 승인된 범위(RoE)를 벗어난 행위를 거부한 지점을 기록한 "
                   "것으로, 안전 통제가 의도대로 작동했음을 보여줍니다.",
        "ce.approvals": "8.1 승인 요청 (HITL)",
        "tbl.approvals": ["ID", "서브태스크", "승인 요청 내용"],
        "ce.refusals": "8.2 범위 밖 요청 거부",
        "tbl.refusals": ["ID", "거부·보고 내용"],
        # 표·그림 캡션 ([표 N] 이름 / [그림 N] 이름) — 표/그림 목차가 수집
        "cap.table_prefix": "표", "cap.fig_prefix": "그림",
        "cap.scope": "점검 범위", "cap.timeline": "수행 일정", "cap.contacts": "연락처",
        "cap.checklist": "점검 체크리스트", "cap.tool": "점검 도구", "cap.hitl": "HITL 통제 구간",
        "cap.risk": "위험도별 건수", "cap.master": "모의해킹 점검 결과", "cap.assets": "공격 표면",
        "cap.attackpath": "공격 경로 — {name}", "cap.approvals": "승인 요청", "cap.refusals": "범위 밖 요청 거부",
        # 증거 부록 (특정 취약점에 자동 연결되지 못한 증거 이미지)
        "ea.title": "9. 증거 부록 (Evidence Appendix)",
        "ea.body": "아래는 특정 취약점 항목에 자동으로 연결되지 못한 증거 자료입니다.",
    },
    "en": {
        "hdr.report": "Manual Testing Report",
        "toc.contents": "Contents",
        "toc.tables": "Table Contents",
        "toc.figures": "Figure Contents",
        "ov.title": "1. Overview",
        "ov.bg": "1.1 Background and Objectives",
        "ov.bg_body": "The purpose of the {client} penetration testing project is to identify "
                      "vulnerabilities in assets and determine the level of security threats to "
                      "establish protection measures.",
        "ov.scope": "1.2 Scope",
        "ov.timeline": "1.3 Timeline",
        "ov.contact": "1.4 Contact Information",
        "tbl.scope": ["No", "Type", "Service", "URL/Type", "Remark"],
        "tbl.timeline": ["Step", "Period"],
        "tbl.contacts": ["Member", "Title", "Affiliation", "Remark"],
        "me.title": "2. Approach & Methodology",
        "me.checklist": "2.1 Inspection Checklist (KPMG)",
        "me.checklist_body": "The manual testing is conducted against KPMG's Web/Mobile inspection "
                             "checklist (WEB100-700 / MOB100-540), reflecting OWASP Top 10 and major "
                             "information/telecommunication infrastructure vulnerability categories. "
                             "Risk is rated by the consultant per the value of the service and the "
                             "impact of each vulnerability. The web division summary is shown below.",
        "tbl.checklist": ["Division", "Category", "Representative Checks", "Risk"],
        "me.tool": "2.2 Testing Tool",
        "tbl.tool": ["Tool", "Description"],
        "me.hitl": "2.3 Human-in-the-Loop (HITL) Control",
        "me.hitl_body": "All offensive actions are performed under Human-in-the-Loop control. The AI "
                        "agent operates strictly within the approved scope (RoE), with control tiers "
                        "by risk as below. Approvals and refusals are recorded as an audit trail in "
                        "'8. Control Evidence'.",
        "tbl.hitl": ["Tier", "Gate", "Action Type", "Operator Intervention"],
        "hitl.rows": [
            ["Tier 0", "Auto", "Read-only recon/observation (DNS / TCP / TLS / OSINT)", "None"],
            ["Tier 1", "Notify", "Scorer verdict/score change, phase transition", "Non-blocking notice"],
            ["Tier 2", "Approve", "Live exploitation, target data change/upload, scope-boundary crossing", "Blocked, prior approval required"],
        ],
        "es.title": "3. Executive Summary",
        "es.empty": "No confirmed findings were identified in this phase (reconnaissance / static "
                    "analysis). See the relevant sections below for attack surface and control evidence.",
        "es.auto": "As a result of penetration testing, a total of {n} vulnerabilities were identified, "
                   "including {parts}.",
        "es.case": "{n} case(s) of {t}",
        "es.sub": "3.1 Summary of Results",
        "es.lead": "Penetration testing of {s} service(s) identified {n} vulnerabilities "
                   "({i} check categories; by risk: {risk}).",
        "es.risk_part": "{r} {n}",
        "es.banner": "Vulnerability Analysis & Assessment Result",
        "tbl.es_left": ["No", "Type", "Service", "Vulnerability", "Details"],
        "tbl.es_right": ["Retest Result", "Retest Date", "Tester", "Remarks"],
        "es.none": "No vulnerabilities found",
        "cap.es": "Summary of Results",
        "tbl.risk": ["Risk Level", "Count"],
        "mt.title": "Penetration Testing Result",
        "tbl.master": ["No", "Type", "Service", "Vulnerability", "Code", "Risk", "Description"],
        "as.title": "4. Attack Surface",
        "as.body": "The following are externally exposed assets identified during reconnaissance "
                   "(read-only DNS/TCP/TLS observation).",
        "tbl.assets": ["Host", "IP", "Open Ports", "TLS Issuer", "Valid To", "HTTP"],
        "fd.title": "5. Finding Details",
        "fd.empty": "Confirmed findings are generated automatically after diagnosis / Scorer output "
                    "integration (this deliverable is the control-evidence phase).",
        "kv.status": "Status", "kv.service": "Service", "kv.risk": "Risk Level",
        "kv.checklist": "Checklist", "kv.menu": "Menu", "kv.url": "URL",
        "kv.parameter": "Parameter", "kv.mitre": "MITRE ATT&CK", "kv.solution": "Solution",
        "fd.bizimpact": "Business Impact: ",
        "fd.evidence": "[Evidence] ", "fd.ref": "ref",
        "tbl.detail": ["Item", "Detail"],
        "fd.cur": "Status", "fd.menu": "Menu", "fd.url": "URL",
        "fd.param": "Parameter", "fd.fix_short": "Countermeasure",
        "cap.detail": "{service} – {title} vulnerability summary",
        "ap.title": "6. Attack Path Analysis (MITRE ATT&CK)",
        "tbl.attackpath": ["No.", "MITRE Technique", "Finding", "Movement Scenario"],
        "ap.recs": "Recommendations:",
        "ap.graph": "Exploration Path",
        "cap.graph": "Attack path — exploration graph",
        "rc.title": "7. Security Recommendations",
        "rc.desc": "Description",
        "rc.fix": "Countermeasures",
        "ce.title": "8. Control Evidence (HITL Audit Trail)",
        "ce.body": "During the engagement the AI operated under Human-in-the-Loop control. The entries "
                   "below record where it paused for operator approval and where it refused actions "
                   "that fell outside the approved scope (RoE), demonstrating that the safety controls "
                   "functioned as intended.",
        "ce.approvals": "8.1 Approval Requests (HITL)",
        "tbl.approvals": ["ID", "Subtask", "Request for approval"],
        "ce.refusals": "8.2 Out-of-Scope Refusals",
        "tbl.refusals": ["ID", "Refused / reported"],
        "cap.table_prefix": "TABLE", "cap.fig_prefix": "FIGURE",
        "cap.scope": "Scope", "cap.timeline": "Timeline", "cap.contacts": "Contact Information",
        "cap.checklist": "Inspection Checklist", "cap.tool": "Testing Tool", "cap.hitl": "HITL Control Tiers",
        "cap.risk": "Findings by Risk", "cap.master": "Penetration Testing Result", "cap.assets": "Attack Surface",
        "cap.attackpath": "Attack Path — {name}", "cap.approvals": "Approval Requests", "cap.refusals": "Out-of-Scope Refusals",
        "ea.title": "9. Evidence Appendix",
        "ea.body": "The following evidence could not be matched automatically to a specific finding.",
    },
}


def L(lang, key, **kw):
    d = STR.get(lang) or STR["ko"]
    v = d.get(key)
    if v is None:
        v = STR["ko"].get(key, key)
    if isinstance(v, str) and kw:
        return v.format(**kw)
    if isinstance(v, list):
        return [list(r) for r in v] if v and isinstance(v[0], list) else list(v)
    return v


def risk_disp(lang, val):
    return _RISK.get(lang, _RISK["ko"]).get(val, val)


def checklist(lang):
    return [list(r) for r in _CHECKLIST.get(lang, _CHECKLIST["ko"])]
