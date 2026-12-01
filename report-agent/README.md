# Report Agent — KPMG 모의해킹 보고서 생성 에이전트

PentAGI(자동 모의해킹 플랫폼)가 수행한 flow 결과를 읽어 **KPMG 서식의 모의해킹 보고서(.docx)** 를 생성하는 독립 Python 서비스입니다. 오픈소스를 가져다 쓴 것이 아니라 **직접 개발**했으며, PentAGI 코어와 **분리(decoupled)** 되어 DB를 읽기 전용으로만 접근합니다.

> 이 문서는 "이게 어떻게 작동하는가"를 투명하게 설명하기 위한 것입니다. 상세 개발 이력은 [DEVLOG.md](DEVLOG.md), 통합 지점은 [INTEGRATION.md](INTEGRATION.md), 배포는 [DEPLOY.md](DEPLOY.md), QA는 [QA_CHECKLIST.md](QA_CHECKLIST.md)를 참고하세요.

---

## 1. 한눈에

- **입력**: PentAGI PostgreSQL(flow의 toolcall/termlog/subtask/screenshot 등) + flow가 `/work`에 남긴 증거 파일
- **출력**: KPMG 서식 `.docx` 보고서 (국문 기본, 영문 선택)
- **AI 사용 범위**: **오직 "합성(evidence → findings)" 한 단계**에만 LLM 사용. 나머지(수집·압축·공격표면·통제증빙·렌더링)는 전부 **결정론적**.
- **한 줄 실행**: `python cli.py --flow-id 17 --output out/report.docx --lang ko`

---

## 2. 설계 원칙 (왜 이렇게 만들었나)

1. **결정론 우선 (deterministic-first).** AI는 판단이 필요한 "취약점 서술(findings)" 생성에만 가두고, 수집·압축·공격표면·통제증빙·조판은 코드로 결정론 처리합니다. → 추적성↑, 환각 표면↓, 비용↓.
2. **분리 (decoupled).** PentAGI(매니저 영역)의 코드·컨테이너·데이터를 **바꾸지 않습니다.** DB를 **읽기 전용(SELECT)** 으로만 접근하고, 통합 시 report-agent 쪽 env/설정만 바꿉니다.
3. **증거 그라운딩 (traceability).** 모든 finding은 bundle에 실제 존재하는 DB 레코드 id(`db_ref_id`)를 인용해야 하며, 그렇지 못한 finding은 **drop** 됩니다(환각 방어).
4. **보안.** 저장소는 공개 fork일 수 있어, **합성 fixture만 커밋**하고 실 고객 데이터·proprietary 템플릿·생성 산출물은 gitignore 합니다.

---

## 3. 아키텍처 — 파이프라인

```mermaid
flowchart LR
    DB[(PentAGI<br/>PostgreSQL)] -->|SELECT 읽기전용| I[ingest<br/>fetch_raw → normalize]
    I --> B[evidence bundle<br/>정규화 증거 묶음]
    B --> C[compact<br/>토큰 예산 압축]
    C --> S[synthesize<br/>LLM: findings 생성<br/>3중 가드레일]
    B --> A1[assemble<br/>공격표면·통제증빙<br/>결정론 추출]
    VOL[(flow /work<br/>증거 스크린샷)] --> A2[evidence 매칭<br/>스크린샷→finding]
    S --> D
    A1 --> D
    A2 --> D[render<br/>docx 조판]
    TPL[(KPMG 템플릿<br/>ko/en)] --> D
    D --> OUT[report.docx]
```

**3단계 핵심:**

| 단계 | 모듈 | 하는 일 | AI |
|---|---|---|---|
| **ingest** | `ingest/db.py` | flow_id → DB에서 toolcall/termlog/subtask/screenshot을 읽어 **정규화 bundle**로. ANSI 제거, 명령↔출력 페어링, 행위/제어/HITL 분류. | ❌ |
| **synthesize** | `synthesize/report_agent.py` | bundle → **findings(JSON)**. LLM이 증거를 근거로 취약점을 서술. 압축(`compact.py`)으로 토큰 관리. | ✅ (유일) |
| **render** | `render/` | findings + 공격표면 + 통제증빙 + 스크린샷 → **KPMG 서식 docx**. | ❌ |

---

## 4. 디렉터리 구조 / 컴포넌트

```
report-agent/
├── cli.py                     # 진입점: --flow-id / --input / --from-export / --bundle-in, --lang, --control-only
├── config.py                  # env 설정: DB 접속, LLM 공급자, 토큰 예산, tool 분류 집합
├── llm.py                     # OpenAI 호환 클라이언트 + MockLLM(오프라인 테스트) + JSON 추출
├── ingest/
│   ├── db.py                  # fetch_raw(SQL) ↔ normalize(순수함수) 2단 분리 → bundle
│   └── from_export.py         # 오프라인 JSON 덤프 입력 경로(터널 없이)
├── synthesize/
│   ├── report_agent.py        # 합성 프롬프트 + 환각 3중 가드레일 + 언어 지시(ko/en)
│   └── compact.py             # bundle 토큰 압축(거대 덤프 제거, 서사+증거색인 2계층)
├── assemble.py                # (LLM 없이) 공격표면 추출 + 통제증빙 + 증거 스크린샷 매칭
├── render/
│   ├── docx_renderer.py       # 섹션 조립(코드 기반 A안 폴백 경로)
│   ├── template_renderer.py   # KPMG 템플릿 기반(B안): 표지 보존, 섹션2 패스스루, 캡션 정규화
│   ├── style.py               # KPMG 스타일(네이비·맑은고딕·A4·표·캡션 SEQ·TOC 필드)
│   └── strings.py             # i18n 라벨 레이어(ko/en): 제목·표헤더·정형문구·체크리스트
├── schema/findings.schema.json# findings 계약(스키마 v1): KPMG 분류 + MITRE 1급 + 증거
├── fixtures/sample_findings.json  # 합성 샘플(ACME) — 실 고객 데이터 아님
├── templates/                 # kpmg_template.docx(en)·kpmg_template_ko.docx (gitignore)
├── asm/                       # 정찰(ASM) 결과용 대화형 HTML 산출물 템플릿
├── scripts/make_ko_template.py# 한글 템플릿 생성기(번역·번호 수정 버전관리)
└── Dockerfile / DEPLOY.md     # 배포(옵션 A: 독립 컨테이너, 같은 EC2)
```

---

## 5. 보고서 구성 (섹션)

1. **개요** — 배경·목적, 점검 범위, 일정, 연락처 (engagement 메타)
2. **접근 방법 및 방법론** — 웹/모바일 점검 체크리스트, 점검 도구. **KPMG 템플릿에서 그대로 가져옴**(Web/Mobile 공통 정적 내용)
3. **요약 (Executive Summary)** — 위험도별 건수
4. **공격 표면 (Attack Surface)** — 정찰로 확인된 외부 노출 자산(결정론 추출)
5. **취약점 상세** — 건별 Status/URL/조치방안/MITRE + **증거 스크린샷** 임베드
6. **공격 경로 분석 (MITRE ATT&CK)** — 킬체인·이동 시나리오·권고
7. **통제 증빙 (HITL 감사추적)** — 승인 요청·범위 밖 거부 (AI 가드레일 작동 실증)
8. **증거 부록** — finding에 자동 매칭 안 된 증거 이미지

---

## 6. 주요 기능 (어떻게 "직접 개발"했나)

- **국문 기본 i18n** — 라벨은 `strings.py`(ko/en), 내용은 synthesis가 지정 언어로 생성. `--lang`으로 전환.
- **언어별 템플릿 2개** — `--lang ko`→한글 템플릿, `en`→영문 템플릿. 서로 번역 불필요.
- **섹션2 템플릿 패스스루** — 정적 방법론은 템플릿에서 verbatim으로 가져오되, 번호·페이지나누기·캡션·`[redacted]` 치환을 코드로 보정.
- **증거 스크린샷 자동** — flow가 `/work`에 남긴 PNG를 볼륨에서 수집 → subtask 기반으로 finding에 자동 매칭·임베드([그림 N] 캡션·그림 목차).
- **통제 증빙(HITL)** — `ask`(승인 요청)·범위 밖 `done` 거부를 bundle에서 결정론적으로 추출 → "안전성" 실증 섹션.
- **공격 표면** — 정찰 HOST 블록(DNS/TCP/TLS/HTTP)을 정규식 파싱 → assets. LLM 불필요.
- **환각 3중 방어** — ① 증거 그라운딩(미인용 finding drop) ② 스키마 검증 + 재시도 ③ 프롬프트 가드.
- **토큰 압축** — 90MB+ bundle을 "서사 + 증거 색인"으로 ~99% 축소(그라운딩 id 보존).
- **TOC/캡션** — Word 필드(목차·표목차·그림목차) + SEQ 기반 표/그림 자동 번호.
- **ASM 산출물** — 정찰 모드용 대화형 HTML 자산 지도(`asm/`).

---

## 7. 실행

```bash
# 전체 파이프라인(DB + LLM 필요)
python cli.py --flow-id 17 --output out/report.docx --lang ko

# findings JSON에서 렌더만(DB·LLM 불필요, 서식 반복용)
python cli.py --input fixtures/sample_findings.json --output out/sample.docx --lang ko

# LLM 없이 통제증빙만(DB만)
python cli.py --bundle-in data/bundle.json --control-only --output out/ce.docx
```

주요 옵션: `--flow-id`(live DB) / `--from-export`(오프라인) / `--bundle-in`(사전 번들) / `--input`(렌더만) · `--lang ko|en` · `--control-only` · `--findings-out` · `--bundle-out`.

**배포**는 같은 EC2에 독립 컨테이너로 올려 `pentagi-data` 볼륨을 읽기 전용 마운트 → `docker run … --flow-id N`. 상세는 [DEPLOY.md](DEPLOY.md).

---

## 8. 보안 / 프라이버시

- DB는 **읽기 전용**. PentAGI 코드·데이터 **무변경**.
- 공개 fork 보호: **합성 fixture(example.com/ACME)만 커밋**. 실 고객 데이터(`data/`), proprietary 템플릿(`templates/*.docx`), 산출물(`output/`)은 **gitignore**.
- 외부 LLM API는 개발 단계 허용(정확도 우선). `config.llm_config()`에 **공급자 교체 추상화**가 있어 추후 망분리·로컬 모델로 재작성 없이 전환 가능.

---

## 9. 테스트

```bash
python -m ingest.test_normalize       # 정규화(ANSI·페어링·필터) 5
python -m synthesize.test_synthesize  # 합성 가드레일(MockLLM, 오프라인) 3
python -m synthesize.test_compact     # 압축(거대덤프 생략·노이즈 제거) 5
python -m service.test_service        # 보고서 API(작업 큐·S3 경로·삭제 없음·HTTP) 10
```

ARTEX 채팅 연동(보고서 에이전트 (KPMG))은 `ARTEX_AGENT.md` 참고.

DB·LLM 없이 수 초 내 돌며 **13개** 동작을 검증합니다(환각 drop·스키마 재시도·그라운딩 보존 등).

---

## 10. 로드맵 (추후 통합)

- **대시보드 통합** — 별도 EC2 대시보드에서 PentAGI·ARTEX 제어. 흐름: **[버튼 → 보고서 생성] → [S3 버킷 저장] → [대시보드에서 다운로드]**.
- **출력을 S3로** — 현재 `/out` 로컬 마운트 → S3 버킷.
- **engagement 메타 주입** — client/일정/범위를 대시보드가 주입(현재는 synthesis 추론).
- **Scorer 연동** — Attacker↔Scorer 산출물 → findings risk/status 매핑(`adapters/scorer.py`, 매니저 대기).
