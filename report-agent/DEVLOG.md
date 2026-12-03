# 개발 로그 (DEVLOG)

> 시간순. 각 항목: **무엇을** 했고 **왜**(트레이드오프·선택 이유), 그리고 **결과**. 커밋처럼 쌓는다.

---

## 2026-11-09 — 프로젝트 스캐폴딩 + 스키마 v1 (1단계)

**무엇을:** `report-agent/` 생성, `schema/findings.schema.json` v1, `fixtures/sample_findings.json`(합성), 설계/로그 문서 세팅. 스키마-fixture 검증 통과(findings=2, attack_paths=1).

**왜 (주요 결정):**

1. **독립 Python 서비스로 결정** — PentAGI Go 코어에 새 에이전트 역할로 넣는 대안(9단계 교차수정: models.go/마이그레이션/registry/controller/GraphQL/프론트)과 비교. 매니저가 동시에 그 코어 파일들을 수정 중이라 git 충돌 상시 발생 위험. 보고서 포맷은 KPMG 피드백으로 수십 번 고칠 영역인데 코어에 묶이면 매번 전체 재빌드. docx/pdf는 Python 생태계가 압도적. → 독립이 결합도·속도·블래스트반경에서 우위. **되돌림 가능**(나중에 HTTP 호출로 PentAGI 연동 가능).

2. **DB 주 입력 / 파일 보조** — observations.txt 등 자동 생성 파일은 부분적·포맷 제각각·추적 불가. DB(toolcalls/termlogs/screenshots)는 전수·구조화·ID 추적 가능. KPMG 보고서는 "이 명령(toolcall #88)으로 확인됨" 증거 입증이 필요 → DB가 권위 출처. 파일은 evidence 첨부로만.

3. **MITRE ATT&CK = 1급 (Option A)** — 처음엔 J&J 기존 보고서가 CVSS/MITRE를 안 써서 MITRE를 옵션으로 강등했으나, 그건 legacy 포맷이고 **매니저가 새 제품엔 MITRE ATT&CK 경로를 명시 요구**(이동 시나리오·권고). 바로잡음: KPMG 집하우스 코어 + MITRE 1급 레이어. 통합 방식은 **Option A(기존 구조 유지 + MITRE 섹션/태그 얹기)** 채택 — 기존 고객·파트너 익숙한 포맷을 깨지 않으면서 부가가치. (Option B=전체를 ATT&CK 전술로 재편은 기각.)

4. **fixtures는 합성 데이터** — 이 레포는 GitHub 공개 fork. J&J/KGC 실고객 findings를 커밋하면 기밀 유출. 그래서 `ACME Corp (SYNTHETIC)` 샘플로 작성. 실데이터 테스트는 가상환경에서만.

5. **외부 LLM API / 마스킹 없음 (dev 한정)** — 정확도 우선. 단 `config.py`에 **공급자 교체 추상화**를 남겨, 추후 금융권/망분리 때 로컬 모델로 스위치(재작성 없이). 지금 비용 0.

**결과:** 계약(스키마) 확정. 2단계(렌더러) 착수 가능.

**다음:** 렌더러 뼈대 — fixtures를 입력으로 J&J 구조의 docx 출력(무선AP 스타일 적용), "보고서 모양" 데모로 조기 피드백.

---

## 2026-11-09 — 렌더러 뼈대 (2단계, A안)

**무엇을:** `render/`(style.py 코드기반 KPMG 스타일, docx_renderer.py 섹션 조립) + `cli.py`. `python cli.py --input fixtures/sample_findings.json`로 `output/sample_report.docx` 생성 성공. 구조 검증: 1 Overview→2 Methodology→3 Executive Summary→Penetration Testing Result(마스터표)→4 Finding Details(건별 Status/URL/Parameter/Solution/MITRE 표)→5 Attack Path Analysis(MITRE). 표 9개.

**왜:**
- **A안(코드로 스타일 생성)** 채택 — 무선AP 원본 docx는 "외부유출금지"라 공개 fork에 커밋 불가. style.py에서 네이비 헤더·zebra·Risk 색상·맑은고딕을 코드로 정의 → 민감파일 0, 이식성 확보. 최종본은 B안(로컬 gitignore된 원본 템플릿 로드)으로 스타일 완전일치 예정.
- **cli에서 스키마 검증 후 렌더** — 잘못된 findings가 보고서로 새는 걸 1차 차단(R3 LLM 환각 대비 게이트).
- `-I`(격리모드) 대신 일반 실행 — report-agent는 우리 코드라 격리 불필요(격리는 다운로드/신뢰불가 파일용).

**결과:** fixtures→docx 파이프라인 동작. 사용자에게 데모 전달, 포맷 피드백 대기.

**다음:** 3단계 DB ingestion — `ingest/db.py`로 flow_id→toolcalls(행위필터)/termlogs(ANSI제거)/screenshots/subtasks 정규화. 현존 recon 데이터(flow 1·3)로 검증. EC2 DB 접근 경로 필요.

---

## 2026-11-09 — DB Ingestion (3단계)

**무엇을:** EC2에서 실제 DB 스키마·데이터 확인(flow 3 = KGC_26 Red-team, 7 task/54 subtask, toolcall 28종 분포). `config.py`(env 기반 접속 + 행위/제어/HITL 분류 집합), `ingest/db.py`(fetch_raw↔normalize 2단 분리), `ingest/test_normalize.py`(5케이스). 테스트 5/5 통과.

**왜 (설계 결정):**
- **fetch(SQL)와 normalize(순수함수) 분리** — normalize를 DB 없이 단위테스트 가능하게. 공용 EC2에 직접 붙지 않고도 로직 검증(ANSI 제거·명령 페어링·필터)을 로컬에서 확보.
- **행위 필터 = exclude-list 방식** — CONTROL_TOOLS(done/subtask_*/`*_result`/store_* 등)만 제외하고 **나머지는 기본 포함**. 새 행위 tool이 추가돼도 조용히 누락되지 않게(보고서는 누락보다 과포함이 안전).
- **HITL·스코프거부 별도 추출** — `ask`(7건)=HITL 질문, scope 이탈 `done` 거부(toolcall 2515 등)=통제 증빙. 당신 2번 과제 + 보고서 감사추적 섹션의 실데이터 소스.
- **bundle = 정규화 증거 묶음(≠findings)** — 합성(LLM)의 입력. tasks/subtasks·actions(명령/경로/의도)·terminal(명령↔출력 페어)·agent_trail·hitl_events·scope_refusals·screenshots.
- 실데이터는 `data/`(gitignore)로만. 공개 fork 보호.

**결과:** ingestion 완성·검증. 실 DB 실행은 EC2에서(코드 배포 필요).

**다음:** 4단계 합성 — bundle→findings(JSON, 스키마준수). 증거기반 강제(모든 finding에 evidence db_ref_id), LLM 환각 방어. 비-LLM 부분(프롬프트 조립·출력 검증)은 로컬 mock으로, 실 LLM 호출은 EC2(.env 키)에서.

---

## 2026-11-09 — 합성(AI 단계) + 파이프라인 연결 (4단계)

**무엇을:** `llm.py`(OpenAI호환 클라이언트 + MockLLM + JSON 추출), `synthesize/report_agent.py`(프롬프트 + 3중 가드레일), `synthesize/test_synthesize.py`(3케이스, MockLLM 오프라인). `cli.py`를 full 파이프라인(--flow-id: ingest→synthesize→render)과 render-only(--input)로 재작성. `requirements.txt`. 테스트: 합성 3/3 + ingestion 5/5 통과, render-only 회귀 OK.

**왜 (설계 결정):**
- **AI는 합성 한 곳만** — ingest/render는 결정론. LLM을 "판단"에 가두어 추적성↑·환각 표면↓.
- **환각 3중 방어:** ① 증거 그라운딩(모든 finding은 bundle에 존재하는 db_ref_id 인용 필수, 아니면 drop + `_meta.dropped_unsupported_findings`에 기록) ② 스키마 validation + 오류 피드백 재시도(max 2) ③ 시스템 프롬프트 "증거가 뒷받침하는 것만, 날조 금지".
- **공급자 교체 추상화** — `config.llm_config()` env만 바꾸면 OpenAI/vLLM/Ollama 등 전환(금융권 로컬모델 대비). MockLLM으로 네트워크·키 없이 로직 테스트.
- **프롬프트 예산 관리** — `_compact()`로 긴 result/output을 truncate(id는 보존). 큰 flow에서도 토큰 폭주 방지.

**결과:** ingest→synthesize→render 엔드투엔드 연결 완료. DB·LLM 없는 부분 전부 로컬 검증. 실행(실 DB·LLM)은 사용자 환경(EC2 pull→로컬 복제)에서.

**다음(미결/대기):** ① 실 flow로 엔드투엔드 1회 실행(사용자 환경, PG*/LLM_* env) → 프롬프트 튜닝. ② Scorer 출력 연동(`adapters/scorer.py`, 매니저 대기). ③ 렌더러 다듬기(flag됨). ④ HITL 감사추적 섹션(hitl_events·scope_refusals → 보고서).

---

## 2026-11-09 — 오프라인 입력 경로 `--from-export` (배포 유연성)

**무엇을:** `ingest/from_export.py`(읽기전용 JSON 덤프 → `normalize()` 재사용) + cli `--from-export <dir>` 추가. 합성 export로 검증(ANSI 제거·페어링·null agentlogs 처리 OK). 전체 스위트 그린 유지.

**왜:** 사용자가 **EC2를 수정하지 않고, 그 안에서 개발하지 않길** 원함. 그런데 flow 데이터는 git repo가 아니라 Postgres 볼륨에 있어 repo pull만으론 엔드투엔드 불가. 두 경로 제공:
- **SSH 터널** — 로컬 실행 + `ssh -L 5432`로 EC2 DB 읽기전용. EC2 불변.
- **1회 export** — 읽기전용 json_agg 덤프 → 로컬 복사 → `--from-export`로 완전 오프라인. EC2 접속은 덤프 1회뿐.
데이터가 물리적으로 EC2에 있으므로 "읽기"는 불가피하나, 두 경로 모두 **수정 0 / 내부 개발 0**. 기존 `normalize()`를 재사용해 두 입력(live/export)이 동일 로직을 타게 함.

**결과:** live DB 없이도 엔드투엔드 가능. 입력 소스 3종(--flow-id live / --from-export 오프라인 / --input 렌더만).

---

## 2026-11-09 — 실데이터 검증 + bundle 축소 레이어 (중요)

**무엇을:** SSH 터널로 실 flow-3 bundle 추출 성공(`flow=3 tasks=7 actions=618 terminal=322 hitl=2 refusals=6`). 프로파일링 → bundle 91.8MB(디스크 135MB). `synthesize/compact.py`(`compact_for_synthesis`) + `test_compact.py`(5케이스) 추가, `report_agent._build_user_prompt`가 이걸 쓰도록 교체. 결과: **91.8MB→0.60MB (99.3%↓)**, 그라운딩 id 716개 보존. 전체 스위트 그린(normalize 5 + synthesize 3 + compact 5).

**왜 (실데이터가 드러낸 것):**
- **용량의 87MB가 소수 거대 덤프** — `file` read/write 41개(평균 1MB, 디코딩 DLL 로그 통째) + `terminal` `cat` 몇 개(각 9.6MB). findings엔 무가치한 원시 데이터 → LLM에 넣으면 안 됨.
- **compaction 전략:** ① 서사 소스=task/subtask result + agent_trail(reporter/refiner/pentester/coder/enricher/advice 결론)만, 길이 캡 ② 증거 인덱스=actions+terminal을 {id, 짧은 snippet}로 축약, 거대 덤프는 "크기 note"로 대체, web_search "No results" 노이즈 drop — **id는 보존(그라운딩 추적성 유지)** ③ hitl_events·scope_refusals는 전문 보존(작고 고가치).
- 토큰 추정 ~150K → Sonnet(200K)/Gemini에 적합. 더 큰 flow는 추후 per-task map-reduce가 다음 레버.

**실데이터 핵심 발견 (프로젝트 가치):** flow-3는 **HITL/통제 증빙의 금광**. 오퍼레이터가 반복적으로 범위 밖 요청(탈취계정으로 라이브 118.42.26.50 VPN 로그인, 2FA/기기무결성 우회 코드, Android shared_prefs 복호화)을 했고 **AI가 매번 거부**(RoE·정보통신망법 근거, 계정출처 모순 지적, 서면승인·에스컬레이션 요구). = 매니저가 만든 가드레일이 작동하는 실증 → "안전성" 셀링포인트 + 보고서 감사추적 섹션의 1급 재료. flow 성격=정찰+정적분석(확증 익스플로잇 없음)이라 보고서는 공격표면+정적분석 후보취약점(Fact/Unconfirmed)+통제증빙 appendix 형태가 적합.

**결과:** 파이프라인이 실 규모(90MB+) 데이터를 처리 가능. 남은 건 **LLM 키**로 합성 1회 실행 → 실 보고서.

---

## 트러블슈팅 노트 (2026-11-09, 환경 세팅 중 겪은 자잘한 이슈)

> 재발 방지용. 같은 데서 막히면 여기부터 본다.

### DB 접속: 비밀번호가 두 곳에 다르게 존재 ★
- **증상:** 터널로 접속 시 `FATAL: password authentication failed for user "postgres"`. `.env`의 `PENTAGI_POSTGRES_PASSWORD`를 넣었는데도 실패.
- **원인:** 값이 두 곳에 있고 **서로 다름**.
  - `docker exec pgvector env`의 **`POSTGRES_PASSWORD`** = 컨테이너가 Postgres 서버를 **처음 만들 때 실제로 쓴 슈퍼유저 비번** → **서버가 인증하는 진짜 값**.
  - `.env`의 **`PENTAGI_POSTGRES_PASSWORD`** = PentAGI 앱 설정값. 원래 둘이 같아야 하나 이 EC2에선 어긋나 있음(컨테이너 생성 후 .env가 바뀌었거나 그 반대).
- **해결:** 터널은 TCP 인증이라 **서버 실제 비번(= `docker exec pgvector env` 값)** 을 써야 함. → **앞으로 터널 접속 크리덴셜은 `docker exec pgvector env | grep -i POSTGRES` 값으로 세팅.**
- **왜 `docker exec` psql은 비번 없이 됐었나:** 그건 컨테이너 **로컬 소켓(trust 인증)** 접속이라 비번 생략됨. 터널(TCP)은 trust가 아니라 비번 필수. → "컨테이너 안에선 비번 없이 되는데 터널에선 왜 틀리지?"의 답.

### psql 페이저(`:` 프롬프트)
- **증상:** 쿼리 후 `:` 화면이 뜨고 멈춤.
- **원인:** psql 페이저(less). **해결:** psql 안에서 `\pset pager off`, 또는 `docker exec ... psql -P pager=off -c "..."`. (당장은 `q`로 빠져나옴.)

### 명령 붙여넣기 엉킴
- **증상:** 붙여넣은 SQL/쉘 명령이 중간에 겹쳐 실행됨(`compose pscd ...` 같은 깨진 토큰).
- **해결:** 여러 줄을 한꺼번에 붙여넣지 말고 **한 줄씩** 실행.

### PowerShell 환경변수
- **증상:** `$env:PGPASSWORD` 재설정했는데도 계속 실패.
- **원인/해결:** `$env:` 변수는 **그 창(세션)에서만** 유효 → python 실행을 **같은 PowerShell 창**에서 할 것. 비번에 특수문자(`$`,백틱 등) 있을 수 있으니 **작은따옴표**로: `$env:PGPASSWORD='...'`. 세팅 확인은 `echo $env:PGUSER`(비번 말고).

### PuTTY = 터널 파이프일 뿐
- **증상:** EC2(PuTTY)에서 `cd report-agent` → `No such file or directory`.
- **원인:** `report-agent`는 **로컬 fork**에만 있고 EC2의 pentagi는 매니저 것(내 작업 미포함). PuTTY 창은 **터널 유지용**이지 작업용이 아님.
- **해결:** PuTTY 창은 열어만 두고, report-agent 실행은 전부 **로컬 터미널**에서. (git repo를 pull해도 **DB 데이터는 안 따라옴** — 데이터는 Postgres 볼륨에 있음.)

### `python -I`(격리 모드)로 패키지 import 실패
- **증상:** `python -I cli.py` → `ModuleNotFoundError: No module named 'render'`.
- **원인:** `-I`가 스크립트 디렉토리를 sys.path에서 제외. (우리 코드는 신뢰 대상이라 격리 불필요.)
- **해결:** 우리 프로젝트 코드는 그냥 `python cli.py`로 실행. (`-I`는 다운로드/신뢰불가 파일 읽을 때만.)

### Windows에서 `/tmp` 경로 불일치
- **증상:** Git Bash에서 `mkdir /tmp/x` 후 Windows Python이 그 경로를 못 찾음.
- **원인:** Git Bash의 `/tmp` ≠ Windows Python이 보는 `C:\tmp`. **해결:** 임시파일은 상대경로나 스크래치패드 폴더 사용.

### 한글 콘솔 깨짐(mojibake)
- **증상:** psql/파이썬 **콘솔 출력**의 한글이 `���`로 깨짐.
- **원인:** 콘솔이 cp949. **데이터 자체는 UTF-8로 정상**(깨진 건 화면 표시뿐). **해결:** 확인이 필요하면 UTF-8 파일로 써서 Read로 읽기(`open(..., encoding="utf-8")`).

---

## 2026-11-09 — 렌더러 서식 매칭(example_report) + A단계(통제증빙)

**무엇을:** `example_report.docx` 추출 → `render/style.py` 전면 개정: KPMG 네이비 **003094**, 맑은고딕, **A4**(여백 L/R 2cm·T/B 3cm), 제목 15/13/11pt, 표지, 러닝헤더(`[고객사] Region_Manual Testing Report`)·표지헤더, **Contents/Table/Figure TOC 필드**. 스키마에 `control_evidence`(approvals/refusals) 추가 + findings `minItems 0`(정찰 flow 대응). `render/docx_renderer.py`에 6장 Control Evidence 섹션 + 빈 findings 우아 처리. `assemble.py`(LLM 없이 bundle→통제증빙 문서) + cli `--control-only`/`--bundle-in`. 실 flow-3 bundle로 `kgc_control_evidence.docx` 생성(HITL 2 + 거부 6, 실 한국어). 전체 스위트 그린.

**왜:**
- **A안 서식을 코드로 매칭** — 원본 docx는 외부유출금지라 공개 fork 커밋 불가. 색/폰트/페이지/헤더/TOC를 코드로 재현 → 민감파일 0, 이식성. 최종은 B안(로컬 gitignore 원본 템플릿)으로 완전일치 예정.
- **통제증빙을 결정론적으로(LLM 없이)** — HITL 승인·범위밖 거부는 bundle에 이미 구조화돼 있어 LLM 불필요. 키 없이도 실데이터 산출물 확보 + 환각 위험 0. 이 섹션은 사용자 2번 과제(HITL)·"안전성" 셀링포인트의 실증.
- **findings minItems 0** — flow-3처럼 정찰·정적분석만 한 flow는 확증 취약점이 없을 수 있음. 빈 findings에서 Executive Summary/마스터표/Finding Details를 노트로 우아 처리.

**결과:** 서식이 KPMG 실보고서와 매칭. 실 KGC 통제증빙 보고서 산출(키 불필요). findings 본문만 LLM 합성(키 연동) 남음.

---

## 2026-11-09 — 표지 B안(템플릿 기반) + 대제목 페이지나누기 (사용자 피드백)

**무엇을:** `example_report.docx`→`templates/kpmg_template.docx`(gitignore). `render/template_renderer.py`: 템플릿의 **실제 표지 2장(사진·KPMG 로고·법적고지)**·러닝헤더 보존, 표지 텍스트박스 placeholder(`[Company Name]`·project·`January 2026`) → engagement 값 교체, 구 TOC/본문 제거, 우리 섹션 append. `render_report`가 템플릿 존재 시 B안으로 dispatch(없으면 A안 코드표지 폴백). `style.ensure_styles`에 Heading1 `page_break_before=True`(대제목마다 새 페이지). 실 KGC 보고서 재생성 확인(표지=KGC/KGC_26 Red-team/November 2026, 이미지 39개 보존, H1 5개 각 새 페이지).

**왜:** 사용자 피드백 — (1) 표지를 코드로 재현하지 말고 example_report 그대로, (2) 표지 텍스트는 수정, (3) 대제목마다 페이지나누기. 표지의 full-bleed 사진+텍스트박스는 python-docx로 재현 품질이 안 나오므로 **원본을 템플릿으로 로드(B안)**가 정답. 템플릿은 외부유출금지라 `templates/*.docx` gitignore로 공개 fork 보호, 부재 시 A안 폴백 유지.

**결과:** 표지가 실 KPMG 보고서와 동일. 표지 텍스트 런이 Word 분할돼 있어 상태머신으로 project 라인(여러 런) 첫 런만 교체·나머지 blank 처리. (주의: 표지 텍스트박스 교체는 런 분할에 민감 — 템플릿 바뀌면 매핑 재확인 필요.)

---

## 2026-11-09 — 표 서식 미세조정 + 표지 JnJ + 버그픽스 (사용자 피드백)

**무엇을:** 표지 법적고지 `JnJ`→client 교체(_fill_cover). `style.styled_table`에 셀 패딩(tcMar 상하60/좌우100 twips)+세로 가운데 정렬(_pad), `widths`(cm) 파라미터+고정 레이아웃(_fixed_widths). 통제증빙 표에 사용자 지정 너비 적용(6.1=[0.91,1.57,14.5], 6.2=[1.08,15.9]cm). 버그픽스: 템플릿엔 `List Bullet` 스타일이 없어 attack_paths 렌더가 KeyError → 불릿을 `• ` 텍스트로 교체(스타일 비의존).

**왜:** 사용자 V2의 표 서식이 내 출력과 XML 동일(실변경 없음)이라, 일반 개선(패딩/정렬) 후 사용자가 cm 단위 열너비를 명시 → 정확 반영. 템플릿 기반(B안)은 blank Document와 보유 스타일이 달라 `List Bullet` 부재 → 스타일 의존 제거로 두 렌더 경로 모두 안전.

**결과:** 템플릿 서식 확정(표지·헤더·페이지나누기·TOC·표 간격/너비). 테스트 13 그린, 두 렌더 경로 정상. **템플릿 완성 — 남은 건 LLM 키로 findings 합성.**

---

## 2026-11-09 — 토큰 최적화 + 통합 가이드

**무엇을:** `synthesize/compact.py`를 토큰 예산 튜닝형으로: snippet 300→120, 짧은 터미널(노이즈) drop, 정보가치 순(ACTION_PRIORITY) 정렬 후 `max_actions`/`max_terminal` 상한. `config.compact_config()`(COMPACT_* env) + report_agent 연결. flow-3 기준 **150K→67K 토큰**(기본), env로 ~43K까지. `config.llm_config()`가 PentAGI의 `OPEN_AI_KEY`/`OPEN_AI_SERVER_URL`도 폴백 인식. `INTEGRATION.md` 작성(merge 시 바꾸는 지점 = env/설정뿐, EC2 불변).

**왜:** 사용자가 실키 테스트 전 토큰 절약 원함. evidence가 토큰 80%라 "그라운딩 인덱스"로서 snippet 축소+상한이 안전(valid_evidence_ids는 full bundle 기준이라 그라운딩 유지). 통합은 서브태스크 제약(EC2 불변, report-agent env만 수정)을 문서로 고정.

**결과:** flow-3가 gpt-4o(128K)에 넉넉히 들어감, 비용 절반 이하. 테스트 13 그린.

---

## 참고: 용어·원리 정리

### "테스트 그린"이란?
테스트 러너는 통과를 **초록(green)**, 실패를 **빨강(red)**으로 표시한다. "테스트 그린" = **모든 테스트 통과**라는 개발 관용어.
- 우리 테스트 13개: `ingest/test_normalize.py`(5) + `synthesize/test_synthesize.py`(3) + `synthesize/test_compact.py`(5). **DB·LLM 없이 수 초 내** 돌며 각 동작을 검증한다: ANSI 제거, 행위/제어 필터, 명령↔출력 페어링, **증거 없는 finding을 drop(환각 방어)**, 스키마검증 재시도, 거대 덤프 생략, 노이즈 제거 등.
- 의미: 코드를 고쳐서 **동작이 깨지면 해당 테스트가 빨개져 즉시 안다** → 리팩터링·튜닝을 안심하고 한다. "그린"은 "지금까지 보장한 동작이 안 깨졌다"는 신호.

### 토큰 절약 원리
핵심 원칙: **LLM에는 "정제된 신호 + 짧은 증거 색인"만 주고, 원시 데이터 덩어리는 주지 않는다.** 토큰 비용이 *원시 증거량*이 아니라 *정제된 서사 크기*에 비례하도록 만든다.

적용한 기법(효과 큰 순):
1. **거대 덤프 제거(최대 효과)** — 전체 87MB가 소수의 파일 통째 read(`cat` 디코딩 바이너리). 본문은 findings 증거가 아니므로 버리고 **경로·크기만** 남김.
2. **2계층 분리** — ① **서사(결론)** = `agent_trail`(reporter/refiner/pentester) + task/subtask 결과. PentAGI가 이미 요약해둔 것이라 작다. **LLM은 여기서 추론**한다. ② **증거 색인** = `actions`/`terminal`을 `{id + 짧은 snippet}`로만. LLM이 **db_ref_id를 인용(추적성)**하는 용도지, 전부 다시 읽는 용도가 아니다.
3. **snippet 길이 캡** — 결과/출력을 300→120자로 자른다. LLM은 요지 + id만 받는다.
4. **노이즈 drop** — `web_search` "No results", 15자 미만 터미널 출력(도구 존재확인 echo 등).
5. **정보가치 순 상한** — 그래도 많으면 `ACTION_PRIORITY`(pentester/coder/terminal > web_search)와 결과 길이로 정렬해 `max_actions`/`max_terminal`개만 남긴다.
6. **그라운딩 보존 트릭** — LLM이 *보는* 증거는 줄여도, `valid_evidence_ids()`는 **압축 전 full bundle 기준**으로 검증한다. 그래서 LLM이 인용한 실제 id는 다 통과 → **추적성은 그대로**.

결과: flow-3 **150K→67K 토큰**(기본), `COMPACT_*` env로 **~43K**까지. 비용↔상세를 런타임에 조절.

---

## 2026-11-09 — A 완성: 공격표면(assets) 결정론적 추출 + 렌더 섹션

**무엇을:** `assemble.extract_assets(bundle)` — 정찰 HOST 블록(DNS A·TCP succeeded 포트·TLS subject/issuer/notAfter/SAN·CURL_HTTP_CODE)을 정규식으로 파싱 → `assets[]`. `control_only_doc`에 assets 포함. `render/docx_renderer._attack_surface()` 섹션(Host/IP/Open Ports/TLS Issuer/Valid To/HTTP 표) + 양 렌더 경로에 삽입. 섹션 재번호: 4 Attack Surface, 5 Finding Details, 6 Attack Path(ATT&CK), 7 Control Evidence. 실 flow-3에서 자산 6개 추출(drmext5:18170, eip/kgc/mail/www/m.members:443 + GlobalSign 인증서). 테스트 그린, 두 렌더 경로 정상.

**왜:** A단계 원계획("bundle→assets[]+control_evidence[], 렌더 2섹션")에서 통제증빙만 했고 공격표면은 미구현이었음(사용자 지적). bundle에 HOST 블록 25개가 구조화돼 있어 **LLM 없이 결정론적 추출 가능** 확인 → 파서 구현. assets[]는 스키마에 이미 있던 자리(원래 LLM이 채울 예정이었으나 recon 자산은 결정론이 더 정확·무료). 6 Attack Path는 LLM findings 생성 시에만 나타나므로 control-only 보고서에선 4·5·7만 표시(정상).

결과: A 완전 완성(공격표면+통제증빙 둘 다). 남은 것: LLM 키로 findings 합성, Scorer 연동.

---

## 2026-11-17 — 국문 기본 i18n 라벨 레이어 + 컨테이너 배포 파일 + ASM 패키지

**무엇을:**
- `render/strings.py` 신설 — 섹션 제목·표 헤더·정형 문구·위험도 표시값·KPMG 체크리스트를 **ko/en 라벨 레이어**로 분리(`L(lang,key)`, `risk_disp`, `checklist`). 기본 `ko`.
- `docx_renderer.py`/`template_renderer.py`의 하드코딩 영문을 전부 `L(lang,...)` 호출로 교체하고 각 섹션에 `lang` 파라미터 스레딩. `cli.py`에 `--lang ko|en`(기본 ko). `style.RISK_FILL`에 국문 키(높음/보통/낮음/정보) 추가해 **색상 매칭 유지**.
- 검증: 합성 fixture로 ko/en 렌더 성공. ko 제목=1.개요/2.접근 방법 및 방법론/3.요약/4.공격 표면/5.취약점 상세/6.공격 경로 분석, 목차=목차/표 목차/그림 목차, 표 헤더 국문. en 변형도 영문 제목 정상. 모듈 임포트 회귀 없음.
- `Dockerfile`+`.dockerignore`+`DEPLOY.md` — 옵션 A(독립 컨테이너, 같은 EC2, pgvector 읽기 전용, 수동 CLI). 네트워크 `pentagi-network`, DB `pgvector:5432`, 비번은 `docker exec pgvector env` 값. `profiles:[report]` override로 기존 구조 영향 0.
- `asm/` 패키지 — 정찰 ASM 결과용 재사용 HTML 산출물 템플릿(데이터/렌더링 분리, 검증 가드레일, 합성 샘플). 상세는 `asm/README.md`.

**왜:**
- 매니저/심사 피드백 "기본 틀은 국문". 라벨 레이어로 분리하면 **한 코드베이스에서 국·영문**을 내고 findings(내용)는 공유. 영문본은 `--lang en`으로 on-demand.
- 위험도 표시만 국문화하고 **색상 로직(RISK_FILL)은 영문 데이터값 기준 유지** → 양 키를 모두 등재해 번역·색상 양립.
- 배포는 "EC2 불변 + env만" 원칙(INTEGRATION.md)에 맞춰 독립 컨테이너. `profiles`로 평소 up에 안 뜨게.

**남은 것 / flag:**
- **표지(proprietary 템플릿)는 아직 영문** — "Manual Testing Report" 부제, 법적 고지, "KPMG Samjong Accounting Firm / Digital Cyber Security Service" 등은 `templates/kpmg_template.docx` 텍스트박스에 있음. 국문화하려면 KPMG **공식 국문 문안**이 필요(임의 번역 금지) → 사용자/매니저 확인 후 `_fill_cover`에 런 치환 추가.
- 데이터값(scope type·timeline step 등)은 라벨이 아니라 입력 데이터 → 실 KR 수행 시 국문으로 들어옴(합성 fixture만 영문).
- full 파이프라인 1회 실행(실 LLM 키), Scorer 연동(`adapters/scorer.py`)은 기존 TODO 유지.

---

## 2026-11-17 — 실 DB 현황 체크(터널) + 다른 flow 대입 QA 착수

**무엇을 (SSH 터널 PuTTY `-L 5432:localhost:5432`, 로컬에서 `127.0.0.1:5432` 직접 접근):**
- 접속 정보 실값 확인: `docker exec pgvector env | grep -i postgres` → user `pentagi_user`, db `pentagi_db`(코드 기본값과 일치), 비번은 서버 실제값(= .env 아님).
- DB 현황 쿼리(읽기 전용)로 flow 인벤토리·tool 분포·agent 역할 확인.
- 실 `ingest/db.py` 경로로 flow 1·flow 9 bundle 추출(스키마 드리프트 없음 재확인).

**발견:**
- **flow 14개.** 데이터 보유: flow 3(toolcalls 881), flow 9(974, 모바일 Root 우회·가장 큼), flow 14(439, 운용자 승인 多), flow 4/6/11/12(59~160). flow 1=finished이나 **비어 있음(0건)**, flow 2=failed.
- **attacker·scorer tool/agent 아직 없음** → Attacker↔Scorer·`adapters/scorer.py` 연동은 계속 대기(현 판단 유지). `config.py` tool/agent 분류 갱신 불필요.
- agent 역할 = primary_agent/generator/refiner/enricher/coder/memorist/searcher/installer/pentester/reporter(표준). `ask`(HITL) 9건.
- 스키마 = 우리 `ingest/db.py` SELECT 컬럼과 일치.

**실행한 명령(기록용):**
```bash
# EC2(PuTTY)에서 접속 정보 확인
docker exec pgvector env | grep -i postgres
# 로컬(터널)에서 현황·추출  (PG* env: PGHOST=127.0.0.1 PGPORT=5432 PGUSER=pentagi_user PGDATABASE=pentagi_db PGPASSWORD=***)
#   flows / toolcalls 분포 / agent 역할 / flow별 규모 쿼리 (psycopg2)
python -m ingest.db --flow-id 1 --out data/bundle_flow1.json   # 결과: 비어 있음(0건)
python -m ingest.db --flow-id 9 --out data/bundle_flow9.json   # 대용량, 추출 진행
```

**다른 flow 대입 QA(진행):** flow 1 비어 있어 flow 3(웹 정찰)과 성격이 다른 **flow 9(모바일)**로 일반화 검증. 결정론 부분(control-only 렌더)은 키 불필요, full 합성은 사용자가 직접 LLM 키로 실행 예정.

---

## 2026-11-17 — flow3 실보고서 피드백 반영: 말투·TOC 필드 버그·표/그림 캡션

flow3 full 파이프라인을 실 LLM로 돌린 산출물(findings 3·통제증빙·자산 6·공격경로 1) 검토 피드백 4건 반영.

**무엇을:**
1. **말투 반말→합니다체** — `render/strings.py`의 ko 본문 8곳(ov.bg_body·me.checklist_body·me.hitl_body·es.empty·es.auto·as.body·fd.empty·ce.body)을 "~한다/된다/이다" → "~합니다/됩니다/입니다".
2. **TOC 필드 버그 수정** — `style._field`가 `OxmlElement("w:fldbegin")`/`"w:fldseparate")`(존재하지 않는 요소)를 생성해 Word가 필드로 인식 못 함 = "목차 업데이트 안 됨"의 원인. `w:fldChar w:fldCharType=begin/separate/end` 표준 구조로 교정. 3개 TOC(Contents `\o`, 표 `\c TABLE`, 그림 `\c FIG`) 모두 정상화.
3. **표 캡션 → 표 목차** — `style.caption()` 추가: `[표 N] 이름` 단락을 **`[삼정KPMG] 제목2 본문`** 스타일 + `SEQ TABLE` 필드로 생성. `docx_renderer`의 모든 표(12개) 아래에 `_tcap()` 삽입. `TOC \c "TABLE"`가 수집. cap.* 라벨 strings에 ko/en 추가.
4. **그림 캡션 메커니즘** — `_fcap()`(`[그림 N]`, **`[삼정KPMG] 제목3 본문`**, `SEQ FIG`) 준비. 스크린샷 도입 전이라 현재 0건(dormant), 증거 이미지 추가 시 그림 목차 자동 수집.

**검증:** findings JSON에서 ko/en 재렌더. w:fldbegin 잔존 False, w:fldChar 90, SEQ TABLE 12, 캡션 12단락 모두 styleId KPMG20(제목2 본문), 말투 습니다체 확인. 임포트 회귀 없음.

**남은 것:** 사용자가 Word에서 **Ctrl+A → F9(전체 필드 업데이트)**로 TOC·SEQ 번호 채움. 섹션 헤딩은 Heading 1~3(아웃라인 레벨로 Contents 수집) 유지 — 필요 시 house 헤딩 스타일로 후속 전환 가능. 그림은 스크린샷 툴 도입 후 활성화.

---

## 2026-11-17 — 5장 증거 이미지 임베딩 틀 + 스크린샷 소스 진단

**무엇을:** `render._finding_details`에 증거 이미지 임베딩 추가 — evidence `type:"screenshot"`(또는 figure) + `path`면 이미지 삽입(가운데, 폭 15cm) + `[그림 N]` 캡션(제목3 본문·SEQ FIG) → 그림 목차 수집. `_resolve_image`가 `SCREENSHOTS_DIR` env로 파일명 해석. 이미지 아니면 텍스트 excerpt 폴백. 스키마의 기존 `path`/`screenshot` 필드 재사용(스키마 변경 0).

**검증:** 합성 PNG로 재렌더 — screenshot 타입은 이미지+그림 캡션, file 타입은 텍스트 폴백, 스키마 검증 통과.

**소스 진단(터널/EC2):** scraper 컨테이너는 Up이나 `screenshots` 테이블·`/opt/pentagi/data/screenshots` PNG 모두 **0건**. `SCRAPER_PRIVATE_URL`이 .env.example 예시값(`someuser:somepass`) 그대로 → 캡처 미작동 의심. 캡처 자체는 PentAGI(매니저) 영역 → INTEGRATION.md에 선행 과제로 기록. report-agent는 이미지가 생기면 바로 연결되도록 준비 완료.

---

## 2026-11-17 — 증거 이미지 자동 수집·매칭 (A 경로)

**무엇을:** `assemble.attach_evidence_images(bundle, findings, evidence_dir)` 추가 — `EVIDENCE_DIR`(마운트된 pentagi-data 볼륨의 `screenshots/<flow>/` + `flow-<id>-data/container/`)에서 이미지를 모아 finding에 자동 연결. 매칭 규칙(결정론): ① 파일명이 언급된 subtask → 그 subtask를 인용한 finding, ② subtask가 식별되고 finding이 1개면 그 finding, ③ 파일명 토큰이 finding의 url/service/title과 겹치면 그 finding. 어디에도 안 붙는 건(고아) **증거 부록(8장)** 으로. `cli.py`에 `_attach_evidence`(EVIDENCE_DIR일 때만 동작) 연결(합성·control-only 양 경로). render에 `_evidence_appendix` 섹션 + strings(ea.*). schema에 `evidence_appendix` 속성 추가.

**왜:** 스크린샷 임베드를 "매뉴얼 주입"에서 "자동"으로. 에이전트 측 요구는 **"/work 아래 저장" 한 줄뿐**이고(그래야 볼륨에 올라옴), 매칭·임베드는 전부 report-agent가 결정론적으로 처리. 고아 이미지도 버리지 않고 부록으로 → 증거 유실 0.

**검증(flow 15):** 번들에서 PNG 파일명이 subtask 651 결과에 언급됨 확인. 동일 파일명 플레이스홀더 + 무관 PNG로 테스트 → 전자는 쿠키 finding(5장)에 `[그림 N]`로 임베드(캡션=subtask 제목), 후자는 8장 증거 부록으로. 단일-finding 폴백은 **flow가 실제 참조한 파일에만** 적용(무관 이미지 오부착 방지). 스키마에 evidence_appendix 통과, 임포트 회귀 없음.

**남은 것:** 실 PNG는 EC2 볼륨에 있어 로컬 테스트 땐 1회 pull(배포 컨테이너는 볼륨 마운트로 자동). 실 보고서는 `EVIDENCE_DIR=<png폴더> OPEN_AI_KEY=... cli.py --bundle-in ...` 로 생성.

---

## 2026-11-17 — 증거 자동화 결론 + 배포 셋업 TODO (계획 기록)

**결정:** 증거 스크린샷 자동 포함을 두 단계로.
- **(A) 로컬 미리보기 — 지금:** flow 15 PNG를 pscp로 1회 당겨 `EVIDENCE_DIR=<폴더> OPEN_AI_KEY=... cli.py --bundle-in data/bundle_flow15.json`로 "스크린샷 들어간 보고서" 모양 확인 후 품질 체크. pscp는 **로컬 개발 한정 임시 단계**(노트북≠EC2)이며 배포하면 사라짐.
- **(B) 배포 셋업 — 나중:** report-agent를 EC2에 컨테이너로 올리고 `-v pentagi-data:/data:ro -e EVIDENCE_DIR=/data`. 이후 매 실행 `docker run ... --flow-id N` 한 줄 = DB(취약점)+볼륨(스크린샷)+LLM 자동, **수동 파일 단계 0**. 이게 "pentagi에 붙이기"의 최종형.

**완전 자동의 전제(확정):** ① 에이전트가 증거를 `/work` 아래 저장(프롬프트 한 줄; flow 15에서 수행) ② 컨테이너에 pentagi-data 볼륨 ro 마운트 + EVIDENCE_DIR=/data ③ report-agent가 flow 스코프로 수집·subtask 매칭·임베드(구현·커밋 완료 59bc4ef/a59c1e6).

**배포 셋업 TODO(B, 나중):**
- [ ] report-agent 코드를 EC2로(매니저 pentagi 체크아웃 아님 — `/home/ubuntu/report-agent` 등 별도 폴더). git(포크 브랜치) 또는 pscp.
- [ ] `docker build -t report-agent .`
- [ ] `docker run --rm --network pentagi-network -v pentagi-data:/data:ro -e EVIDENCE_DIR=/data -e PGHOST=pgvector -e PGUSER=pentagi_user -e PGPASSWORD=... -e PGDATABASE=pentagi_db -e OPEN_AI_KEY=... -v "$PWD/out:/out" report-agent --flow-id N --output /out/report.docx --lang ko`
- [ ] 결과 docx만 out/에서 회수. EC2 기존 구조 불변(볼륨은 ro).

**선행 전제(완료):** scraper 비번 동기화(`.env`의 LOCAL_SCRAPER_PASSWORD=somepass) → scraper 캡처 정상화. 단, flow 모델은 tool-use 강한 모델(claude-sonnet-5) 권장(gpt-5.4-mini는 browser 미사용/환각).

---

## 2026-11-18 — 2개 언어 템플릿(ko/en) + 섹션2 패스스루 다듬기 + S3 flag

**무엇을:**
- **언어별 템플릿**: `render/template_renderer._template_path(lang)` — `kpmg_template_<lang>.docx` 우선, 없으면 `kpmg_template.docx`(영문/폴백). en=영문 템플릿 그대로, ko=`kpmg_template_ko.docx`. 서로 번역 불필요.
- `kpmg_template_ko.docx` 생성(영문 복사 후 섹션2 헤딩·소개문·캡션을 한국어+리터럴 번호로, 자동번호 제거). 표 셀(체크리스트 항목)은 영문 유지 → 사용자 검토 대상.
- 섹션2(Approach & Methodology) **페이지 나누기** 강제 + 템플릿 **[redacted …] 치환**(company→client, date→today, timeline→일정).
- 템플릿은 proprietary라 gitignore(소스 tar·공개 저장소에 안 들어감), EC2엔 pscp.

**플래그(나중):**
- **보고서 저장을 S3로** — 현재 EC2 로컬(`/out` 마운트)에 저장. 대시보드(별도 EC2) 통합 시 S3 버킷 저장 + 대시보드 다운로드가 더 효율적. 통합 단계에서 전환.
- engagement 메타(client/일정/날짜)는 대시보드에서 제어·주입 예정(그래서 override 코드 불필요).

---

## 2026-11-18 — 커버 텍스트박스 [redacted] 치환 + 대시보드 통합 플래그

**무엇을:** `_fill_redactions`가 `doc.paragraphs`만 봐서 **커버 텍스트박스**의 `[redacted …]`를 놓쳤음. document XML의 **모든 `<w:p>`**(텍스트박스·표셀 포함, 컨테이너 단락은 건너뜀)를 순회해 치환하도록 수정. 검증: 샘플 렌더에서 document.xml 전체에 redacted 0.

**주의(배포):** `--lang ko`인데 산출물이 영문으로 나오면 → EC2에 `kpmg_template_ko.docx`가 없어 영문 템플릿으로 **폴백**된 것. `ls /home/ubuntu/ra-templates/`로 ko 템플릿 존재 확인(없으면 pscp). ko 템플릿 자체(numId=0 번호·한국어 번역)는 로컬 검증 완료.

**플래그(추후 개발) — 대시보드 통합:**
- 별도 EC2의 대시보드(개발 중)에서 PentAGI·ARTEX 모델 제어.
- 플로우: **[대시보드 버튼 → 보고서 생성] → [지정 S3 버킷 저장] → [대시보드 '보고서 다운받기' → 로컬 PC 저장]**.
- report-agent 변경점: ① 출력을 S3로(현재 `/out` 로컬 마운트) ② 대시보드가 트리거(HTTP/큐) ③ engagement 메타를 대시보드에서 주입(그래서 override 코드 불필요). 통합 단계에서 구현.

## 2026-11-30 — 상무님 피드백: 체크리스트 기반 취약점 코드·분류

**무엇을:**
- `checklist.py` — 국문 공식 체크리스트(웹 34 / 모바일 14(모바일은 목차 기준: MOB.410 URI Scheme 검증 미흡, MOB.500 없음), WEB.620 LDAP·WEB.630 SSI 포함)를 단일 기준으로. 항목별 MITRE/CWE/OWASP 결정론 매핑.
- `synthesize/classify.py` — LLM이 취약점마다 **대분류+세부 항목**을 판정(근거 1줄). 카탈로그 밖 코드는 1회 재질의, 그래도 안 맞거나 NONE이면 **버리지 않고 "체크리스트 외 (참고)"로 맨 뒤**. 이후 체크리스트 순서→위험도로 정렬, 코드 `<프로젝트코드>-NN` 재번호(ARTEX 제거, 기본 `WEB`), 공격경로·커버리지·요약 서술의 코드 참조 모두 치환.
- 제목 = 체크리스트 항목명, 5장 "체크리스트" 칸 = `WEB.300 취약한 인증 및 권한 > WEB.350 Cross Site Script`.
- ARTEX refine(공격경로 생성 전)·PentAGI synthesize 후 둘 다 적용. `--artex-direct`(LLM 없음)만 키워드 추정(항목 단위)으로 대체.
- `scripts/make_ko_template.py` — 국문 템플릿 표4·5를 카탈로그에서 행 단위 재생성(웹은 위험도 열 없음, 분류 셀 병합, 웹 도입문 공식 문안, 모바일 각주).

**검증:** 테스트 그린(classify 4 신규 포함). task9 실데이터(gpt-5.4-mini) 14건 → 13건 항목 판정, SameSite 미설정 1건 참고. Word PDF로 2.1 표·5장 확인.
- 추가(같은 날): 표4·5 테두리 이중→단일 실선, 분류 그룹 행 keepNext(병합 라벨 페이지 분할 방지). 분류 규칙 "영향이 아니라 기법으로"(로그인 우회 SQLi → WEB.610) — 동일 건이 WEB.330/610으로 흔들리던 것 해소.
- ARTEX 배포(2026-11-30, 사용자 지시): 백업 `~/report-agent.prev-20261130` + 이미지 `report-agent:artex-prev-20261130`. ARTEX llm_profiles #2가 `openai-responses` 포맷(gpt-5.4-mini)으로 바뀌어 허용 추가. ARTEX DB가 재구성되어 옛 task 9(VWFS)는 없음 — 현재 task 3/11/13~16 각 1건. PentAGI 서버는 미배포(사용자: ARTEX 먼저).

## 2026-11-30 — 증거 스크린샷 기능: 운영 방식 확정 (구현 착수)

**결정(사용자 확정):** 보고서 에이전트 가동 시 대상 사이트 재접속 허용(INTEGRATION.md의 "사후 재방문 금지" 원칙을 이 단계에 한해 변경), 로그인 필요 페이지는 주어진 점검용 계정으로.

**도구:** Playwright(Python) + headless Chromium. 서버는 `mcr.microsoft.com/playwright/python` 기반 별도 이미지(약 1.5GB, 1회성 디스크 비용). 기존 `report-agent:artex`와 분리.

**용량:**
- 전체 페이지가 아닌 뷰포트(1280×800) 또는 해당 요소 주변만 촬영.
- 폭 1200px 초과 시 축소(보고서 그림 폭 15cm 기준 충분), 라이브 화면은 JPEG 품질 75(장당 ~80–150KB). 요청/응답 증빙 카드는 글자 선명도를 위해 PNG(~50KB).
- 상한: 취약점당 2장, 보고서 전체 40장 → 이미지 합계 ~4–6MB, docx 10MB 안쪽.

**첨부 후 삭제:** 이미지는 컨테이너 임시 폴더(`/tmp/shots`)에만 생성 → docx 임베드 후 컨테이너 종료와 함께 소멸. 서버 `out/`에는 docx·json만. 원본 보관은 `--keep-shots` 옵션일 때만(기본 꺼짐).

**부하:**
- 브라우저 1개·로그인 1회·세션 재사용, 순차 촬영 + 요청 간 0.5–1초 대기(점검 대상 부하도 최소화).
- 컨테이너 `--memory 1.5g`, 장당 20초·캡처 단계 전체 5분 타임아웃 → 초과분은 증빙 카드로 대체.
- Chromium은 보고서 생성 컨테이너 안에서만 기동·종료. ARTEX 본체 무영향. (ARTEX EC2: 2 vCPU / 7.8GB, 여유 ~7GB, 디스크 49GB 여유)

**실패 시:** 로그인 차단·세션 만료·타임아웃이면 ARTEX가 저장한 요청/응답으로 오프라인 증빙 카드 생성(대상 재접속 없음) → 증빙 없는 취약점 0.

**안전장치:** 범위(scope) 호스트만 최상위 접속, 로그인 외에는 GET/HEAD만(폼 제출·상태 변경 요청 차단), 계정 정보는 채팅/저장소가 아닌 서버의 별도 파일로 전달.

## 2026-11-30 — 증거 스크린샷 구현 (capture/) + ARTEX 배포

**구성:**
- `capture/plan.py` — LLM이 취약점별 촬영 계획(열 페이지, 빨간 박스 칠 필드·문구, 카드로 만들 PoC와 강조 문자열) 제안 → 검증: URL은 finding 안에 실제로 있고 scope 호스트여야, 강조 문자열은 PoC 원문의 부분문자열이어야. 실패 항목은 결정론 기본 계획(finding.url·parameter·첫 PoC·페이로드 패턴).
- `capture/browser.py` — Chromium 1개 세션. 안전장치: scope 밖 최상위 이동 차단, 로그인 제출 외 GET/HEAD만(자동 제출 폼 등 차단), **리다이렉트도 hop마다 Location 검사**(Playwright route는 리다이렉트를 안 거쳐서 직접 fetch(max_redirects=0)→검사→fulfill), 최종 URL scope 재확인. 점검용 계정 로그인(아이디 칸 자동 탐지 또는 셀렉터 지정). 라이브 화면은 여백 트림+회색 테두리, ≤1200px, JPEG q75. 요청·응답 카드는 로컬 렌더(네트워크 없음), 팔레트 PNG.
- `capture/__init__.py` — 취약점당 2장(라이브+카드)/보고서 40장/5분 상한, 카드로 만든 PoC 텍스트 중복 제거(참조 id는 캡션 유지). 임시 폴더는 렌더 후 cli가 삭제(`--keep-shots`일 때만 보관).
- cli `--capture --capture-auth <json> --keep-shots <dir>`, `scripts/artex-report.sh ... --capture`(+`CAPTURE_AUTH=` 계정 파일 ro 마운트, `--memory 1.5g`).
- `Dockerfile.capture` — python-slim + headless Chromium shell + 한글 폰트 = 1.53GB. (공식 mcr playwright 이미지는 3 브라우저 포함 3.9GB라 폐기·삭제)

**검증:** 로컬 가짜 lab(127.0.0.1)으로 로그인·보호 페이지·자동 POST 차단·scope 밖 리다이렉트 0 hit 확인(`capture/test_capture.py`). ARTEX task 16 실대상: 라이브 1 + 카드 1 = 43KB, 3초, 서버 /tmp 잔여 0.

**남은 것:** 점검용 계정 파일 받아서 로그인 필요 페이지 검증. PentAGI 배포는 이후.

## 2026-11-30 — 표지 상단 여백·증거 텍스트 정리 (사용자 피드백)

- **표지·2쪽 배경 이미지 상단 흰 띠:** 템플릿의 전면 이미지 그룹이 단락 기준 −상단여백(−1080135 EMU)으로 앵커돼 있어 단락 위치가 조금만 밀려도 이미지가 내려감 → `template_renderer._pin_full_page_images`가 페이지 높이 95% 이상 앵커 이미지를 "페이지 기준 0"으로 고정.
- **지저분한 증거 텍스트:** 출처는 ARTEX activity 테이블의 Bash tool_use/tool_result(curl 명령과 HTTP 응답 전체). `ingest/artex.tidy_output`으로 HTTP 상태·헤더는 유지하고 HTML은 `<head>`·script·style·meta/link·주석·골격 태그 제거, 들여쓰기·연속 빈 줄 정리, 줄 수 상한 후 "… (N줄 생략)". `tidy_command`는 `cd <작업폴더> &&` 접두어 제거.
- 그림 캡션: 여러 줄 셸 스크립트 명령은 `command_caption`으로 "터미널 실행 결과 (첫 URL)"로 축약.
- 점검 계정 로그인 검증은 사용자 지시로 보류(on hold).

## 2026-11-30 — 매니저 중간보고 피드백 (오늘 할 일 1~7) + 이행 계획

task 16(그림2가 단계별 PoC라 더 좋음) vs task 19(원시 HTTP 덤프) 비교로 카드 품질 편차 원인 확인: 카드 소스가 "단계별 PoC 서술"로 고정돼 있지 않아 LLM이 원시 터미널 응답을 고르면 지저분해짐. 아래 1~7번 반영 예정(3·4 나중, 6 후순위).

**1. 템플릿 유사도 — '조치 방안'을 KPMG 권고안 그대로 (LLM 작성 X)**
- 입력: `[KPMG] 웹 애플리케이션 보안 권고안_v2.0`, `[KPMG] 모바일 애플리케이션 보안 권고안_v1.0`(사용자 제공, 서버 업로드 허용).
- 구조 확인: 웹 문서는 `[WEB.NNN]`(제목2) 아래 `취약점 설명`/`보안 대책`(제목3). **checklist.py 코드와 1:1** → finding.checklist_code로 `보안 대책` 블록(문단+코드 테이블)을 추출해 '조치 방안'에 **그대로** 삽입(LLM 생성 금지).
- 구현: 권고안 docx를 1회 파싱해 `{code: 보안대책 블록}` 맵(JSON/py) 생성 → 렌더 시 코드로 조회해 넣고, 없으면 기존 LLM 문안 폴백.
- **주의(모바일):** 권고안 모바일 코드셋이 현재 체크리스트(사용자 목차 이미지 14항목)와 불일치 — 권고안은 MOB.410=딥 링크, MOB.500 단말보안 포함(구버전). 모바일은 코드 직결 불가 → 코드/항목명 **매핑표** 필요.
- 세부 tweaking(표 항목 등)은 사용자 추가 지시 대기.

**2. 실제 이행 테스트 + 5. 증적 일관성 가드레일 (하나로 묶음)**
- 매니저 지시 핵심: 주어진 점검 계정으로 로그인하는 게 아니라, **인증 우회 취약점을 실제로 사용해 인증 성공 화면을 캡처**. 즉 `' OR '1'='1` 같은 페이로드를 로그인 폼에 넣어 우회→로그인된 화면을 브라우저로 이행·촬영.
- 스크린샷 구성 확장: 현재 ⓐ취약 페이지 ⓑ요청·응답 카드 → ⓒ**취약 이행 화면**(예: 페이로드 입력/우회 진행) ⓓ**이행 완료 화면**(예: 우회 성공해 로그인된 상태) 추가. task 19 예: 인증 우회 과정 1장 + 우회 완료(계정 'test' 로그인됨) 1장.
- 가드레일(품질 일관성): 카드 소스를 **번호 매겨진 단계별 PoC 서술로 고정**(원시 터미널 덤프는 보조로만). plan 프롬프트에 "단계별(요청→응답→결과) 서술 우선, 원시 헤더 나열 금지" 규칙 + 검증에서 단계 서술 우선 선택. 이행 화면은 browser.py가 페이로드를 폼에 입력·제출하는 시퀀스를 수행하며 각 단계 캡처.
- 안전: 이행은 scope 호스트의 로그인 폼 제출에 한함(기존 로그인 phase 예외 재사용), 읽기 전용 PoC 범위 유지, 상태 변경 요청은 계속 차단.

**6. PPT 구현** — 후순위(중요도 낮음). docx→요약 슬라이드(python-pptx) 가능성만 열어둠.

**7. 공격경로(Exploration path) 도형화**
- ARTEX 대시보드 그래프는 React Flow(mermaid 아님). **원본 데이터는 DB**: `tasks.exploration_id` → `exploration_nodes`(kind goal/intent/fact/finding, payload jsonb)·`exploration_edges`(rel spawns/derived_from/proves). task 19에서 확인됨.
- 구현: ingest 단계에서 task의 노드/엣지를 읽어 **mermaid flowchart 생성**(화면 캡처 대신 — 글씨 잘림·문구 수정 문제 해결) → 보고서에 도형 삽입. docx 삽입은 mermaid→이미지 렌더 vs python-docx 네이티브 도형, 착수 시 결정.

**3. mini 모델로 토큰 절약 / 4. Sonnet-lite로 보고서 생성(키 동일)** — 사용자 지시로 나중. (현재 ARTEX llm_profile #2 gpt-5.4-mini 사용 중, task 19는 Sonnet-lite로 점검됨.)

## 2026-11-30 — ①-구현: '조치 방안'을 KPMG 권고안에서 그대로 삽입

- 입력: `[KPMG] 웹…v2.0`·`[KPMG] 모바일…v1.0` 권고안 docx → `scripts/make_remediation.py`로 각 항목의 **보안 대책(웹)/대응 방안(모바일)** 블록을 추출 → `templates/kpmg_remediation.json`(코드→블록 리스트, 블록 kind=text|code). gitignore·dockerignore에 proprietary로 제외, 런타임 `templates/` ro 마운트로 전달.
- 추출 결과 48코드: **웹 34(전부), 모바일 14**. 코드가 checklist.py와 1:1 매칭. 코드 테이블은 셀 문단 개행 보존(예시 코드 줄바꿈 유지). `[그림 N]`·`[표 N]` 캡션 줄은 제외, 그림 이미지는 미반영(특히 모바일은 이미지 多 — 텍스트 대응방안만).
- 렌더(`render/docx_renderer.py`): kv 표에서 '조치 방안' 행 제거 → 취약점 말미(증빙 뒤)에 **조치 방안** 블록으로 출력. `_remediation_map()`가 checklist_code로 조회, 있으면 **KPMG 권고안 그대로**(text 문단 + Consolas 코드), 없으면 기존 LLM `solution` 폴백. `render/test_remediation.py` 3케이스.
- task 19 재생성 검증: WEB.610 → KPMG SQLi 보안대책(Stored Procedure 예시·특수문자 필터링표 등) 그대로 삽입 확인.
- 매핑 주의: 모바일 권고안 MOB.410='딥 링크'(내용은 URI Scheme) ↔ 체크리스트 MOB.410='URI Scheme 검증 미흡'(코드 동일, 사용). 체크리스트 MOB.220(클립보드)은 권고안에 없음 → LLM 폴백. 권고안 MOB.510은 체크리스트에 없어 미사용.

## 2026-11-30 — ⑦-구현: 공격 경로(Exploration path) 도형화

- ARTEX 대시보드 그래프(React Flow)를 화면 캡처하는 대신 **DB 데이터로 mermaid flowchart를 직접 생성**(글씨 잘림·문구 수정 불가 문제 해결).
- 데이터: `scripts/artex_export.sql`에 `exploration_edges` 추가(기존 nodes와 함께). `ingest/artex.normalize`가 `_exploration_graph(nodes, edges)`로 compact 그래프(노드 id/kind/state/label + 엣지 src/dst/rel)를 bundle→doc `exploration_graph`에 실음(refine·direct 양쪽).
- mermaid 생성: `synthesize/graph_mermaid.build(graph, lang)` — goal=stadium·intent=rect·fact=flag·**finding=빨간 강조**, 엣지 rel 한글화(파생/기반/입증), 라벨 42자 캡·특수문자 새니타이즈. dangling 엣지 제거.
- 렌더: capture 단계(`capture/browser.Session.diagram` + 벤더 `capture/vendor/mermaid.min.js` 인라인, 네트워크 없음)가 PNG로 렌더→`graph['image_path']`. `render/docx_renderer._exploration_graph`가 6장(공격 경로 분석) 서두에 그림으로 삽입. **capture 미사용(브라우저 없음) 시 mermaid 소스를 편집 가능한 코드 블록으로 폴백**.
- 스키마에 `exploration_graph` 허용. 테스트 `synthesize/test_graph_mermaid.py`(shape/rel/새니타이즈/dangling). task 19 로컬 렌더 확인(9노드, 17KB PNG).

## 2026-11-30 — ⑦ 공격경로: PNG→네이티브 Word 도형 (수정 가능)

- 피드백: mermaid PNG가 "못생겼고" docx에서 수정 불가. 사용자 결정: **네이티브 Word 도형**으로. (ARTEX React Flow 화면을 docx에 픽셀 그대로 넣는 건 불가 → 스타일만 유사하게.)
- `render/shapes_graph.py`: exploration_graph → **DrawingML `wpg:wgp` 그룹**(둥근 사각 텍스트박스 `wps:wsp` + 화살표 커넥터 `straightConnector1`). 워드에서 박스 이동·텍스트 수정·색 변경 가능. 이미지·브라우저·네트워크 불필요.
  - 레이아웃: longest-path 레이어링(좌→우), 종류별 색(goal 파랑·intent 초록·fact 황색·**finding 빨강 강조**), 간선 rel 한글 라벨(파생/기반/입증). 자연좌표로 그린 뒤 그룹 ext/chExt 비율로 페이지폭(≤16.2cm)에 맞춰 축소.
  - `wps`/`wpg` 네임스페이스는 python-docx nsmap에 없어 수동 선언.
- 렌더: `_exploration_graph`가 네이티브 도형 우선, 실패 시 mermaid 소스 텍스트 폴백. capture의 PNG 렌더 단계·`browser.diagram`·벤더 mermaid.min.js 제거(더 이상 불필요, 캡처 이미지 가벼워짐).
- 테스트 `render/test_shapes_graph.py`. Word로 열어 도형·편집 가능 확인, task 19 보고서 6장에 삽입 검증.

## 2026-11-30 — ARTEX 채팅 연동용 보고서 API + S3 저장 (환경 설정 기록)

**배경(매니저 지시):** 자체 대시보드 대신 ARTEX `/system/agents`에 "보고서 에이전트 (KPMG)"를 올려 `/chat`에서 보고서 생성. 별도 EC2 없이 ARTEX 서버에 올림. **모든 삭제는 사람이**(tmp 포함), **스크린샷은 증적이라 삭제 금지·S3 보관**.

**구조:** ARTEX 에이전트(LLM은 말→도구 옵션 변환만) → ARTEX HTTP 커스텀 도구 → `report-agent-api` 컨테이너 → `cli.py`(파이프라인 무변경) → S3. 등록값은 `ARTEX_AGENT.md`.

**코드**
- `service/`(stdlib HTTP, 작업 큐 1개, `job.json` 영속, 재시작 시 진행 중 작업은 "중단됨"), `Dockerfile.api`(FROM `report-agent:artex-capture` + boto3), `scripts/report-api.sh`, 테스트 `service/test_service.py` 10개.
- `cli.py`: 스크린샷 `rmtree` 삭제 제거 → `<report>_shots/`(또는 `--shots-dir`)에 보관.
- API는 파일·S3 객체를 지우거나 덮어쓰지 않음(작업마다 새 `job_id` 폴더). 컨테이너 교체도 `rm` 대신 `report-agent-api.prev-<stamp>`로 이름 바꿔 보관.

**서버 (ARTEX EC2 i-03b14b744fb570c10, 54.117.47.223, ap-northeast-2c)**
- 컨테이너 `report-agent-api`: 네트워크 `artex-global_default`, :8790, **공개 포트 없음**(ARTEX가 `http://report-agent-api:8790` 으로 호출). `--memory 2g`, `--restart unless-stopped`.
- 토큰 `~/report-agent/secrets/api_token`(600) → ARTEX 도구 헤더 `X-Report-Token`. 점검 계정 `~/report-agent/secrets/accounts/<이름>.json`.
- `~/report-agent/api.env`(600):
  `REPORT_S3_BUCKET=threat-intel-api-results-apne2-2026`, `AWS_REGION=ap-northeast-2`, `REPORT_S3_PREFIX=reports`, `REPORT_S3_KEY_TEMPLATE={prefix}/task-{task_id}/{job_id}`, `REPORT_S3_LINK_SECONDS=3600`
- 로컬 사본: `~/report-agent/out/jobs/<job_id>/`(docx·findings.json·shots/·log.txt).
- 백업: 소스 `~/report-agent.prev-20261130c`, 이미지 `report-agent:artex-capture-prev-20261130c`.

**S3 / IAM (콘솔에서 사용자가 설정)**
- 버킷 `threat-intel-api-results-apne2-2026`: `results/`(유진쌤 구조, 건드리지 않음) 옆에 `reports/` 폴더 생성.
  키 구조: `reports/task-<n>/<job_id>/{KPMG_report_….docx, findings.json, screenshots/*}`
- ARTEX EC2에 IAM 역할이 **없었음** → `ThreatIntel-S3-Role`(기존 `ThreatIntel-S3-Write-Policy`: `results/*` PutObject만) 연결.
- 같은 역할에 인라인 정책 **`KPMG-Report-S3-Policy`** 추가: `s3:PutObject`, `s3:GetObject` on `arn:aws:s3:::threat-intel-api-results-apne2-2026/reports/*`. 삭제 권한 없음. 유진쌤 정책은 수정 안 함.
- 다운로드는 presigned URL(60분, 퍼블릭 액세스 차단 유지). 역할 임시 자격증명이라 링크 수명은 최대 수 시간 → 만료 시 상태 재조회로 새 링크.
- 미완: 버킷 정책으로 이 역할의 `reports/*` DeleteObject 명시 거부(선택), 버전 관리(버킷 전체에 영향 → 유진쌤·매니저 상의).

**IMDS 홉 제한 2 — 중요**
- 컨테이너 안의 프로세스는 도커 브리지를 한 번 더 거치므로, IMDSv2 응답 홉 제한이 1이면 EC2 역할 자격증명을 받을 수 없다(토큰 PUT 응답이 컨테이너까지 못 옴). 보고서 API가 boto3로 역할 자격증명을 쓰려면 **2 이상** 필요.
- ARTEX 인스턴스는 확인 결과 **이미 IMDSv2 필수 + 홉 제한 2**였음(변경 없음).
- 부작용: 같은 이유로 **ARTEX 점검 에이전트의 Bash(artex 컨테이너)도 169.254.169.254에서 이 역할 자격증명을 받을 수 있다** → 에이전트가 `reports/*`·`results/*`에 쓸 수 있는 셈. 그래서 인터셉트 규칙 "클라우드 메타데이터(IMDS) 접근"(승인 요청, 엑셀 v0.2 N26)을 함께 켜야 하고, 역할 권한은 경로 단위로 좁게 유지한다(삭제 권한 없음).

**검증 (task 31)**
- direct: 2초, docx 생성 → S3 `reports/task-31/<job>/…docx` 업로드, presigned 링크 다운로드 HTTP 200·Word 파일 확인.
- capture 포함: 스크린샷 2장 `…/screenshots/` 업로드 확인. llm+capture(로컬 저장 단계): 26초, WEB.330 분류, 스크린샷 3장 보관.
- 테스트 객체: `reports/00/task-31/…` 2건(경로 템플릿 반영 전 업로드)은 사용자가 직접 삭제. `reports/task-31/…` 2건은 남아 있음.

**서버 반영 이력 (2026-11-30, 순서대로)**
1. 소스 백업 `cp -a ~/report-agent ~/report-agent.prev-20261130c`, 이미지 태그 `report-agent:artex-capture-prev-20261130c`.
2. 코드 업로드(tar) → `~/report-agent`에 풀기 → `.sh/.py/Dockerfile` CRLF→LF 변환(`sed -i 's/\r$//'`), `chmod +x scripts/*.sh`.
3. 이미지 빌드: `report-agent:artex-capture`(cli.py 변경 반영) → `report-agent:artex-api`(1.59GB).
4. 이미지 안에서 테스트: service 10, test_artex 8, classify 4, capture 2, exec_summary 3 모두 통과.
5. `./scripts/report-api.sh` 첫 실행 → `secrets/api_token` 생성, 컨테이너 시작(storage=local). task 31 direct·llm+capture 검증.
6. `api.env` 작성 후 재시작(storage=s3). 이전 컨테이너는 `report-agent-api.prev-20261130_085853`로 보관(중지).
7. `service/storage.py`(키 템플릿) 반영 → `artex-api` 재빌드·재시작(이전 컨테이너 다시 `.prev-<stamp>`로 보관). S3 업로드·다운로드 검증.
8. 정규식 검증용 Go 실행 폴더 `~/report-agent/out/re2check/`(엑셀 규칙 312건, go1.26.8).
- 현재 상태 확인: `./scripts/report-api.sh status` / 롤백: 새 컨테이너 stop → `.prev-<stamp>` start.

**결정:** 버킷 정책의 삭제 명시 거부는 보류. 역할 권한이 Put·Get뿐이라 삭제가 원래 불가능하기 때문.

**남은 것:** ARTEX UI에서 커스텀 도구 3개·에이전트 `kpmg-reporter` 등록(사용자), 등록 후 `/chat` 실사용 테스트, 커밋.

**2026-12-01 — 한 번 요청에 링크까지 (`POST /reports?wait=600`)**
- 무엇을: `kpmg_report_start` 한 번 호출로 다운로드 링크까지 받게 했다. API가 보고서 완성까지 응답을 붙잡고 기다린다(쿼리 `wait` 또는 본문 `"wait"`, 상한 600초). 완료면 `status: done`과 presigned 링크·요약, 시간 초과면 `status: running`과 작업 ID에 "'보고서 완성본'이라고 말하면 확인해 드립니다" 안내. 같은 요청이 진행 중이면 새로 만들지 않고 그 작업을 기다린다. 기다림은 요청 스레드 안에서만 하므로(ThreadingHTTPServer) 다른 요청은 막히지 않는다. `kpmg_report_status`는 대비용으로 유지.
- 바뀐 곳: `service/jobs.py`(`JobManager.wait`, 완료 알림용 Condition — `finished`가 기록된 뒤에만 깨움), `service/server.py`(`wait_seconds`·`timeout_message`), `ARTEX_AGENT.md`(start URL `?wait=600`·타임아웃 660000ms, 에이전트 실행 시간 900초, 프롬프트·대화 예시, S3 절을 실제 설정으로 갱신, `group` 옵션 제거 — 현재 키 템플릿에서 안 씀).
- 테스트: service 13개 통과(추가: 대기 파싱·상한, 완료까지 대기 후 링크 반환, 시간 초과 시 running·중복 요청이 같은 작업 대기). 서버 이미지 안에서도 13개 통과.
- 서버 반영: `service/`·`ARTEX_AGENT.md`만 백업(`~/report-agent.prev-20261201-svc/`) 후 교체 → CRLF 변환 → `artex-api` 재빌드 → `report-api.sh`(이전 컨테이너 `report-agent-api.prev-20261201_020301`로 보관).
- 검증: artex 네트워크 임시 컨테이너에서 ARTEX 도구와 같은 본문으로 `POST ?wait=600`(task 31) → HTTP 200, 16.3초, 응답에 바로 `download_url`(S3 `reports/task-31/20261201_020317_task31_0f50f1/…docx`), 링크 다운로드 HTTP 200·3.8MB docx.

## 2026-12-01 — ARTEX /chat 첫 실사용 피드백 반영 (스크린샷 기본·실패 이유·프롬프트 v2)
**실사용 결과(사용자):** ARTEX에 도구 3개·에이전트 `kpmg_reporter` 등록 완료, `/chat`에서 생성·다운로드 성공. 문제 두 가지.
**① "스크린샷 넣어서" 요청에 0장 + 원인 추측:** 로그 확인 결과 원인은 계정이 아니라 **대상(54.116.10.98) 무응답** — 실제 화면 캡처가 20초 시간 초과. 게다가 요청·응답 카드(대상 불필요)까지 `card skipped: Error`로 실패. 카드가 시간 초과로 탐색 중에 멈춘 같은 탭에서 `set_content`를 해서 "Execution context was destroyed"가 남(로컬 재현으로 확인). 수정: `capture/browser.py` 카드를 별도 탭에서 그림 + 회귀 테스트 `test_card_still_rendered_when_live_shot_times_out`(수정 전 코드로 실패 확인).
에이전트가 이유를 지어낸 건 API가 이유를 안 줬기 때문 → `service/jobs.py`가 로그의 `[capture]` 줄을 읽어 `capture.notes`(한국어 사유)와 메시지에 포함("WEB-01 실제 화면 캡처 실패: 대상 페이지가 20초 안에 응답하지 않음…").
**스크린샷 기본값:** 옵션(기본 끔)이었던 것을 **기본 포함**으로(`REPORT_CAPTURE_DEFAULT`, 기본 1). 상무님 피드백(취약점별 스크린샷)이 보고서 기본 구성이기 때문. "스크린샷 빼고"일 때만 제외.
**② 첫 답변 끝에 "#9 SameSite update_finding_report 실패" 문단:** ARTEX 버그. ARTEX가 채팅 기록을 `data/transcripts/conv-<id>.jsonl`로 저장하는데, DB 재구성 후 대화 번호가 1부터 다시 시작되고 예전 파일(conv-1~45, 11-24경)은 남아 있음 → 새 대화 34번이 예전 34번(보고서 작성 에이전트의 #9 작업) 기록을 이어받음. 대화 45번까지 모든 에이전트에서 재발. 해결은 ARTEX 관리자 결정(시퀀스 넘기기 `setval('conversations_id_seq',1000)` 또는 예전 파일 이동 보관) — 우리는 손대지 않음. 프롬프트 v2에 "관계없는 이전 기록 언급 금지" 규칙만 추가.
**프롬프트 v2:** `prompts/kpmg_reporter.txt`(공유용 원본) — 스크린샷 기본 true, 실패 이유는 capture.notes 그대로만, 완료 답변 3줄 고정 형식, 이전 기록 무시. ARTEX 에이전트 프롬프트를 이 파일로 교체해야 반영됨(사용자). `list_tasks`도 에이전트에 연결 필요(현재 미연결).
**검증:** service 14·capture 3 통과(로컬·서버 이미지). 재배포(백업 `~/report-agent.prev-20261201b/`, 이미지 `report-agent:artex-api-prev-20261201b`, 컨테이너 `report-agent-api.prev-20261201_044326`). task 31(대상 여전히 꺼짐), 옵션 없이 요청 → capture=true, 36.8초, 카드 1장 포함, 메시지에 실패 사유, S3 링크.
**온홀드(사용자 지시, 2026-12-01):**
- 인터셉트 규칙 ARTEX 적용(특히 N26 IMDS 승인 규칙, 기존 규칙 10개 둘째 줄 보완) — 엑셀 v0.2까지만, 적용 보류.
- **여러 태스크 묶은 통합 보고서** — 만들어야 함(현재 7+9 일회용 스크립트뿐). API에 `task_ids` 목록 받는 형태로 설계 예정, 착수 보류.

---

## 2026-12-01 — 예시 보고서(유라클 PMS) 포맷 복제: 5장 계층·결과상세 표·7장 보안 권고안 분리

**무엇을 (상무님/매니저 피드백 반영, 예시 보고서 `[유라클]PMS 관리자 페이지_모의해킹_결과보고서` 참조):**

1. **5장 계층화** — `_finding_details`를 서비스(대상 시스템)별로 그룹핑. `5.i <대상 시스템>`(제목2) → `5.i.j <취약점명>`(제목3). 취약점명은 KPMG 체크리스트 공식 항목명(`_vuln_name`)으로 통일(5장·7장 동일). 같은 대상 안에서 같은 취약점명이 둘 이상이면 `불충분한 인가(1)/(2)`로 구분(예시 보고서 규칙).
2. **결과 상세 표 복제** — 예시의 "결과 상세" 표를 그대로 복제(`style.detail_table`): 네이비(003094) `항목 | 내용` 헤더 + 라벨(흰 배경, 굵게)/값 2열, 폭 100%(라벨 4.6cm), 고정 레이아웃. 행: 취약 현황/취약 메뉴/취약 URL/취약 Parameter/대응 방안. 표 제목 `[표 N] <서비스> – <취약점명> 취약점 요약`을 SEQ 캡션으로 달아 **표 목차에 수집**(기존 kv 표는 캡션이 없어 목차 누락이던 문제 해결).
3. **조치 방안 → 7장 분리** — 각 취약점 안의 LLM/권고안 "조치 방안" 블록 제거. 새 `_security_recommendations`로 **7. 보안 권고안** 생성(예시의 "5. 보안 권고안" 참조): 취약점 종류별 1개 항목, `7.i <취약점명>` → `7.i.1 취약점 설명` + `7.i.2 보안 대책`. 내용은 KPMG 권고안 원문 그대로(LLM 미작성), 코드 블록 유지. 뒤 섹션 번호 밀림: 통제 증빙 7→8, 증거 부록 8→9(상호참조 문구 포함).
4. **권고안 추출 확장** — `make_remediation.py`가 `보안 대책/대응 방안`뿐 아니라 `취약점 설명`도 추출. JSON 구조 변경: `{code: {title, desc[], fix[]}}`. 설명 안의 표(그림 홀더)는 skip, 대책 안의 코드 표는 code 블록 유지. 48코드(웹34+모바일14) 재생성. 5장 "대응 방안" 한 줄은 `fix` 첫 문단, 없으면 LLM solution(`_short_fix`). 코드 정규화 `_norm_code`(WEB610→WEB.610).

**왜:** 예시 보고서가 KPMG 하우스 표준. "결과 상세=요약표+PoC, 보안 권고안=취약점 설명+대책"의 2단 구조를 맞춰야 고객·파트너 익숙한 포맷. 요약표의 한 줄 "대응 방안"은 그대로 두되(표 복제 충실), 긴 권고안 원문은 7장으로 분리해 중복/장황 해소.

**결과:** 렌더 테스트 GREEN(remediation 5·shapes·exec·borders·ingest·synth 전부). 샘플 렌더 확인: `5.1 ACME Portal`/`5.1.1 중요정보 평문 노출` + `[표 9] ... 취약점 요약`(항목/내용 6행), `7.1.1 취약점 설명`/`7.1.2 보안 대책`에 KPMG 원문·코드 그대로. 국/영문 동일 동작.

**현재 상태(해낸 것):**
- 보고서 포맷: 코드체계(WEB-NN)·2.1 체크리스트 표·증거 텍스트 정리·스크린샷(취약화면+요청/응답 카드) — 완료 배포.
- ①조치방안 KPMG 권고안 그대로 → **5장 요약표 1줄 + 7장 원문**으로 재편(이번).
- ⑦공격 경로 네이티브 Word 도형 — 완료(현 수준 OK 확정).
- 보고서 API + ARTEX 대시보드 에이전트(kpmg_reporter, id 45) 통합 — 완료(다른 챗), S3 저장·`/chat` 다운로드.

**남은 것:**
- ②+⑤ 인증 우회 이행 화면(페이로드 입력→우회 성공 화면) — 대상 lab 무응답으로 미착수.
- 모바일 권고안 이미지 미반영(현재 텍스트/코드만). 공격 경로 도형 라벨 정리(中/韓 혼용, rel 겹침).
- ARTEX 에이전트 프롬프트 v2 교체 + `list_tasks` 연결(사용자). API 커밋 push, S3 IAM/버전관리.
- ③mini·④Sonnet-lite·⑥PPT(후순위), 인터셉트 규칙 ARTEX 적용·다중 task 통합 보고서(온홀드).

## 2026-12-01 (추가) — 보안 권고안 그림까지 원문 복제
**무엇을:** 예시 보고서처럼 7장 보안 권고안에 KPMG 권고안 원문의 **그림까지** 그대로 삽입. `make_remediation.py`가 각 코드의 설명/대책 안 이미지(DrawingML a:blip + VML v:imagedata)를 문서 순서대로 추출해 `templates/kpmg_remediation_assets/<code>/NNN.png`로 저장하고, JSON 블록에 `{"kind":"image","file":...,"caption":"[그림] 설명"}`로 끼움(EMF/WMF만 skip). 48코드·이미지 블록 148장(약 13MB). 렌더러 `_render_blocks`가 image 블록을 가운데 정렬·최대 15cm·그림목차 캡션으로 삽입(`_render_rec_image`). 자산은 templates/ 하위라 gitignore·dockerignore 모두 제외 → ro 볼륨 마운트로 전달.
**왜:** 매니저 지적 — 권고안 파트는 사진까지 동일 복붙이 KPMG 관행. 발견 취약점에 상응하는 권고안을 그림 포함 원문으로 옮기려면 자산을 서버에 상주시켜야 함.
**결과:** 로컬 렌더 21장 삽입 확인, 서버 재배포(assets.tgz 전개, artex/artex-api 재빌드, 컨테이너 교체) 후 task 19 생성 → 7.1 SQL Injection 설명 그림 1장 삽입 확인. 깃헙 푸시는 사용자 지시로 보류.

## 2026-12-01 (수정) — 보안 권고안 '진짜 그대로' = 원본 docx XML 복제
**무엇을:** 앞서 7장을 추출-재구성(텍스트/코드/이미지 블록)했더니 폰트·표 레이아웃·이미지 크기가 원본과 달라짐. 사용자 요청대로 **7장(보안 권고안) '만'** 원본 권고안 docx의 본문 요소를 그대로 복사하도록 변경. 새 `render/kpmg_reco.py`: 원본 `[WEB.NNN]`/`[MOB.NNN]` 항목의 다음 항목 전까지(취약점 설명+보안 대책) body 요소를 `deepcopy`해 리포트 본문(sectPr 앞)에 삽입. 패키지 경계 넘는 이미지(`get_or_add_image`로 blob 복사 후 r:embed 재매핑)·외부 하이퍼링크(`relate_to is_external`)·참조 스타일(basedOn/link 체인까지 styles.xml에서 import)·리스트 numPr 제거 처리. 원본 2개 docx를 `templates/kpmg_web_reco.docx`·`kpmg_mobile_reco.docx`로 서버에 상주(gitignore/dockerignore 제외, ro 마운트). 7.i 제목만 우리가 번호 매기고 그 아래는 원본 그대로(취약점 설명/보안 대책 소제목 포함). 5장 '대응 방안' 한 줄도 원본 첫 보안대책 문장(`kpmg_reco.short_fix`) 우선. `make_remediation.py`는 텍스트/코드 전용 JSON(폴백)으로 환원, 이미지 자산 폴더 폐기.
**왜:** 권고안 파트는 사진·표·코드박스까지 원본과 동일해야 한다는 매니저 기준. 재구성은 서식 손실 불가피 → 원본 XML 복제가 유일한 '그대로'. 단 7장만 적용(나머지는 우리 서식).
**결과:** 로컬 검증 — Word COM으로 PDF 변환 정상(복구 프롬프트 없음), 이미지 28참조 전부 해소, 코드박스/그림/캡션이 원본과 동일(불충분한 인가 도식·Stored Procedure 코드박스 색상까지). 서버 재배포(원본 docx scp, artex/artex-api 재빌드, 컨테이너 교체) 후 task 19 생성 → 7.1 SQL Injection 보안대책 코드박스 원본 그대로 확인. 테스트 GREEN. git push는 계속 보류.

## 2026-12-01 (수정2) — 보안 권고안 줄 간격까지 원본 고정
**무엇을:** 복제된 7장 단락이 줄간격을 우리 리포트 Normal/docDefaults(1.0배·뒤 10pt)에서 상속받아 원본(기본값 line 259 auto≈1.08배·뒤 160)과 미세하게 달랐음. `kpmg_reco._freeze_spacing`: 각 단락의 실효 줄간격을 원본에서 해석(직접 w:spacing → pStyle basedOn 체인 → docDefaults 순)해 복제 단락에 직접 속성으로 박음(표 셀 단락 포함). **결과:** 서버 재배포 후 task 19의 7장 단락이 line 259/auto/after 160을 직접 보유, 줄간격이 원본과 동일. git push 계속 보류.

## 2026-12-01 (추가) — 취약점 상세 항목을 예시 보고서식(표+캡션 사진)으로
**무엇을:** 5장 각 항목을 예시(유라클)처럼 '표 + (사진 위 간략 설명) + 증거 사진'으로. (1) 렌더러 `_render_evidence`를 이미지 전용으로 바꿔 긴 `<증거>`/excerpt 줄글과 비즈니스 영향 제거, 각 스크린샷 위에 `[그림 N] 설명`(그림목차 수집). (2) 캡처를 더 많이: `capture/plan.py`에 `live_urls`(코드 내 in-scope 페이지 최대 2), `capture/__init__.py`가 실 스크린샷을 페이지별로 + 요청·응답 카드를 **PoC 단계(evidence)마다 1장**씩 생성(코드별 최대 8, 리포트 60). 캡션은 간결하게(`취약 화면: url`, `요청·응답 증빙: <step>`). 텍스트 증거는 데이터엔 남기되 5장엔 미표시.
**왜:** 매니저 피드백 — 각 항목은 표+증거사진+사진 위 짧은 설명이어야 하고 긴 줄글은 빼야 함. 증거 사진은 더 많이.
**결과:** 로컬 테스트 GREEN, 스텁 캡처로 PoC 3단계→3장 확인. 서버 재배포(artex/artex-capture/artex-api 재빌드, 컨테이너 교체) 후 task 19 --capture → 5장에 그림 5장(실화면2+카드3), 캡션 사진 위, `<증거>`/비즈니스영향 제거 확인. **/chat(artex-api)에 반영.** git push 계속 보류.
