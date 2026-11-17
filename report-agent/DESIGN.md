# 보고서 생성 Agent — 설계서 (DESIGN)

> 살아있는 설계 문서. 현재 설계 상태를 담는다. 시간순 결정·이유는 [DEVLOG.md](./DEVLOG.md) 참조.

## 1. 목적

AI Hybrid Pentest 파이프라인(PentAGI 기반 Attacker↔Scorer)의 수행 결과를 읽어, **KPMG 진단 보고서**를 자동 생성한다. 담당: 유채민.

## 2. 아키텍처 결정

- **독립 Python 서비스.** PentAGI Go 코어에 넣지 않는다. (매니저의 코어 작업과 분리, 빠른 반복, docx/pdf 생태계, 블래스트 반경 격리, 업스트림 절연)
- **PentAGI DB를 주 입력(읽기 전용).** `/work` flat 파일은 보조 증거. DB가 완전·구조화·추적 가능하기 때문. (근거: DEVLOG 2026-11-09)
- **배포:** EC2 위 별도 컨테이너 (pgvector와 같은 네트워크, `/work` 읽기전용 마운트, 외부 LLM 아웃바운드).
- 나중에 PentAGI로 넣고 싶으면 **HTTP 호출 연동**(경로 A)으로 재작성 없이 가능. 모듈 경계를 깨끗이 유지.

## 3. 입력

| 입력 | 출처 | 역할 |
|---|---|---|
| `toolcalls` | PentAGI DB | 행위 추적 (제어용 tool은 필터: subtask_list/done/subtask_patch/*_result) |
| `termlogs` | PentAGI DB | 명령 증거 (ANSI 제거, stdin↔stdout 페어링) |
| `screenshots` | PentAGI DB | 시각 증거 |
| `subtasks`/`tasks`/`flows` | PentAGI DB | 작업 뼈대·메타 |
| `agentlogs`/`msglogs` | PentAGI DB | 에이전트 협업·판단, HITL(`ask`) 추적 |
| `/work/<flow>/*` | 파일 | 보조 증거 첨부 (observations.txt 등) |
| Scorer 출력 | 매니저(미정) | 심각도·성공여부 → `adapters/scorer.py`로 흡수 |

## 4. 출력 포맷 (두 템플릿 분리)

- **Word 스타일/브랜딩:** 무선AP 크랙 매뉴얼 docx의 KPMG 스타일(`[삼정KPMG] 제목1/2/3`, 목차, 그림 캡션, 명령어 박스)을 **템플릿으로 로드**해 재사용.
- **내용 구조:** J&J MyACUVUE 보고서 구조.
  - 1 Overview (Background/Scope/Timeline/Contact)
  - 2 Approach & Methodology (KPMG 체크리스트 WEB100-700 / MOB100-540, Testing Tool) — 거의 보일러플레이트
  - 3 Executive Summary (카테고리별 집계 + 서술) — findings에서 자동 집계
  - Penetration Testing Result (마스터 표: No/Type/Service/Vulnerability/Code/Risk/Description/Business Impact)
  - 4 Finding Details (건별: `[AC-WEB-2501]` + Status/Menu/URL/Parameter/Solution 표 + 서술 + Fig.)
  - **5 Attack Path Analysis (MITRE ATT&CK)** ← 신규 (매니저 요구)

## 5. findings 스키마 (계약)

- 정의: [`schema/findings.schema.json`](./schema/findings.schema.json) (JSON Schema 2020-12)
- 예시: [`fixtures/sample_findings.json`](./fixtures/sample_findings.json) (합성 데이터, 검증 통과)
- **설계 원칙:** KPMG 집하우스 코어 + **MITRE ATT&CK 1급 레이어 (Option A — 기존 구조 유지 + MITRE 얹기).**
  - Finding = code, title, service, type, checklist_code(WEB/MOB), division, risk_level(High/Med/Low), status, menu, url, parameter, solution, description, business_impact, evidence[]{type, db_ref_id, path}, **mitre{tactic,technique}**
  - `attack_paths[]` = MITRE kill-chain (steps + movement_scenario + recommendations)
  - CVSS/OWASP/CWE = `enrichment` 옵션
  - `evidence[].db_ref_id` 로 DB 레코드 추적성 확보 (증거 입증)

## 6. 모듈 구성

```
report-agent/
├── schema/findings.schema.json   # [계약] ✅
├── fixtures/sample_findings.json # 합성 샘플 ✅
├── ingest/db.py                  # DB → 정규화 (예정)
├── ingest/files.py               # /work → evidence (예정)
├── adapters/scorer.py            # Scorer 출력 흡수 (예정)
├── synthesize/report_agent.py    # LLM findings 생성 (예정)
├── render/                       # findings → docx (예정)
├── cli.py                        # generate-report --flow-id N (예정)
└── config.py                     # DB·LLM 공급자(교체가능)·경로 (예정)
```

## 7. 개발 순서 (의존성 낮고 피드백 빠른 것 먼저)

1. **스키마 + fixtures** ✅
2. **렌더러** (fixtures로 보고서 모양 데모 → 조기 피드백)
3. **DB ingestion** (현존 recon 데이터로 검증)
4. **합성 (LLM)** — Scorer 출력 확정 후
5. **통합/API/HITL 감사추적**

## 8. 리스크 / 트레이드오프

| 리스크 | 완화 |
|---|---|
| Scorer 출력 미정 | `adapters/scorer.py` 어댑터로 격리, 매니저 조기 합의 |
| 실데이터(취약점) 부재 | recon+fixtures로 1~3단계 선진행 |
| LLM 환각 | 모든 finding에 evidence `db_ref_id` 필수, 스키마 validation, 최종 HITL 검토 |
| 민감 데이터(실고객) | dev는 합성/가상환경. fixtures는 합성만. 외부 LLM 전송은 dev 한정 |
| DB 스키마 변경 | DB 접근을 `ingest/db.py` 한 곳에 격리 |

## 9. 미결정 / 대기

- Scorer/진단 Agent 출력 형식 (매니저)
- 과거 실제 "진단 결과 보고서" 추가 샘플 (현재 J&J 1건으로 충분)
