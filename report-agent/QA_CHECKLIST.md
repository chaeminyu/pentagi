# QA 체크리스트 — 보고서 에이전트 & ASM 산출물

배포 전 로컬에서 돌려보는 점검 목록. `[ ]` 미확인 / `[x]` 확인 / `[!]` 이슈.
"다른 flow 대입"은 flow-3 외의 데이터로도 사이클이 도는지 확인하는 것이 목적이다.

실행 위치: `report-agent/` (OneDrive 저장소). 테스트용 실행은 `output/`(gitignore)로.

---

## A. 보고서 생성 QA

### A1. 렌더 경로 (LLM·DB 불필요)
- [ ] **국문 렌더** — `python cli.py --input fixtures/sample_findings.json --output output/qa_ko.docx --lang ko --no-validate` → 섹션 제목·표 헤더·본문 국문
- [ ] **영문 렌더** — 같은 명령 `--lang en` → 전부 영문
- [ ] **7개 섹션 동시 렌더** — findings + control_evidence 둘 다 있는 입력으로 1~7장이 한 문서에 모두 나오는지 (현재 fixture는 control_evidence 없음 → 결합 fixture 필요. ⚠️ 기존 경로들이 각각 1~6 / 4·7만 그려서 전 섹션 동시 렌더가 미검증)
- [ ] **빈 findings 우아 처리** — findings=[] 입력 → 3장·5장이 "확증 취약점 없음" 노트로, 마스터표 생략, 깨지지 않음
- [ ] **위험도 색상** — High/Medium/Low/Info가 국문(높음/보통/낮음/정보)으로 표시되고 셀 배경색 유지(RISK_FILL 매칭)
- [ ] **docx 무결성** — 생성물이 Word에서 열리고, 목차 필드 업데이트(F9)로 TOC 채워짐, H1마다 새 페이지

### A2. 합성(LLM) 경로 — 실 키 필요, 최초 실행
- [ ] **flow-3 full 파이프라인 1회** — `OPEN_AI_KEY=... python cli.py --bundle-in data/bundle_flow3.json --output output/qa_flow3_full.docx --findings-out output/qa_flow3_findings.json`
- [ ] **그라운딩 검증** — 생성된 findings의 evidence `db_ref_id`가 전부 bundle에 존재(환각 drop 로그 `[grounding] dropped ...` 확인)
- [ ] **스키마 검증 통과** — `--no-validate` 없이 실행해도 통과(jsonschema)
- [ ] **findings 품질 육안 검토** — 5장 취약점이 실제 관측과 일치하는지, 날조 없는지(정찰 flow라 Fact/Unconfirmed 위주여야)
- [ ] **토큰/비용** — 1회 호출 토큰 수 확인(compact 후 ~67K 예상), 모델/비용 기록

### A3. 다른 flow 대입 (일반화)
- [ ] **flow-3 외 flow로 full 1회** — 아래 DB 체크(D)에서 고른 flow id로 `--flow-id N`(터널) 또는 export로. 섹션이 데이터에 맞게 채워지는지
- [ ] **findings 있는 flow** — 확증 취약점이 있는 flow가 있으면 5·6장(취약점 상세·공격 경로)이 실제로 생성되는지(flow-3는 정찰이라 비어 있음)
- [ ] **언어 필드** — flow.language가 ko/en일 때 출력 언어와 충돌 없는지(현재 `--lang`로 제어, flow.language는 미사용 → 의도된 동작인지 확인)

### A4. 통제 증빙 (결정론, LLM 불필요)
- [ ] **control-only** — `python cli.py --bundle-in data/bundle_flow3.json --control-only --output output/qa_ce.docx` → 7장 HITL 승인/거부 표가 실 한국어로
- [ ] **HITL/거부 건수** — bundle의 hitl_events·scope_refusals 수와 표 행 수 일치

---

## B. ASM 산출물 QA

실행: `cd asm && python render_asm.py <data>.json -o out/qa.html` 후 브라우저 확인.

### B1. 기본
- [ ] **합성 샘플 렌더** — `python render_asm.py sample_asm.json -o out/qa.html` → 지도+표+요약 생성, 호스트 9개
- [ ] **집계 일치** — 상단 요약 숫자 = r2 카운트 = 표 상태. 특히 "유형 후보"는 범위 내 OSINT만(유형 전체 아님)
- [ ] **증거 추적** — 표 REC-xx ↔ 상세 "파일 › HOST". OSINT는 "공개 출처 상세 미기록" 노출
- [ ] **호스트명 버튼** — 키보드(Tab/Enter)로 상세 열림, 밑줄·포커스 표시

### B2. 엣지 데이터 형태 (일반화·견고성)
- [ ] **유형 일부 없음** — types에 있지만 asset 0개인 유형 → 빈 가지 없이 생략되는지
- [ ] **전부 OSINT** — 직접 관측 0개 → 요약이 "TCP 연결 확인 0"으로 정확히
- [ ] **단일 호스트** — asset 1개 → 트리·표 깨지지 않음
- [ ] **SAN 없음** — san 필드 없는 데이터 → 점선 주석 안 뜨고 정상
- [ ] **범위 외만** — 전부 scope=out → 표 전부 "범위 외 참고", HR 처리
- [ ] **검증 가드레일** — direct=true인데 recId 누락 / 잘못된 state → `render_asm.validate`가 오류로 잡고 `--no-strict` 없으면 중단

### B3. 표시·접근성
- [ ] **다크 모드** — prefers-color-scheme dark에서 토큰 전환, 가독성
- [ ] **모바일 폭(~380px)** — 가로 스크롤 없이, 증거 열 숨김·상세에서 제공
- [ ] **팬/줌** — 드래그·휠·핀치·방향키·전체보기 동작, 배율에서 호스트 글꼴 읽힘(~12~13px)

---

## C. 배포 QA (Docker, 옵션 A)

- [ ] **이미지 빌드** — `docker build -t report-agent .` 경고 없이 성공
- [ ] **.dockerignore 확인** — 이미지에 data/·output/·templates/·.env 미포함(`docker run --rm report-agent --help`로 크기·동작)
- [ ] **DB 접속(읽기)** — `--control-only`로 pgvector 접속 성공(키 불필요). 비번은 `docker exec pgvector env`
- [ ] **네트워크** — `--network pentagi-network`로 컨테이너→pgvector 도달
- [ ] **볼륨** — `-v out:/out` 결과 떨어짐, `-v templates:/app/templates:ro` 마운트 시 원본 표지 사용
- [ ] **full 1회** — `-e OPEN_AI_KEY` 로 end-to-end → `out/kgc.docx`
- [ ] **EC2 무영향** — 기존 컨테이너·데이터 변화 없음(`docker ps` 전후 동일, PentAGI 정상)

---

## D. PentAGI DB 현황 체크 (터널 올린 뒤 실행)

목적: ① QA에 쓸 다른 flow 고르기 ② 배포 전 **스키마가 우리 코드와 여전히 일치**하는지 ③ 매니저가 새 agent/tool(attacker·scorer)을 넣었는지. 읽기(SELECT)만.

```sql
-- \pset pager off  (psql 페이저 끄기)

-- 1) flow 목록 + 상태 (QA 대상 고르기)
SELECT id, status, title, language, model FROM flows ORDER BY id;

-- 2) flow별 규모 (compaction 예산 가늠)
SELECT f.id, f.status,
       (SELECT count(*) FROM tasks t      WHERE t.flow_id=f.id) AS tasks,
       (SELECT count(*) FROM toolcalls c  WHERE c.flow_id=f.id) AS toolcalls,
       (SELECT count(*) FROM termlogs  l  WHERE l.flow_id=f.id) AS termlogs,
       (SELECT count(*) FROM screenshots s WHERE s.flow_id=f.id) AS shots
FROM flows f ORDER BY f.id;

-- 3) tool 이름 분포 (새 tool = CONTROL_TOOLS/ACTION 분류 갱신 필요)
SELECT name, count(*) FROM toolcalls GROUP BY name ORDER BY 2 DESC;

-- 4) agent 역할 (attacker/scorer 등 새 MsgchainType 등장 여부)
SELECT DISTINCT initiator, executor FROM agentlogs ORDER BY 1,2;

-- 5) 우리 코드가 읽는 컬럼이 아직 있는지 (스키마 드리프트 감지)
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_name IN ('flows','tasks','subtasks','toolcalls','termlogs','agentlogs','screenshots')
ORDER BY table_name, ordinal_position;

-- 6) findings 있는 flow 찾기 (5·6장 테스트용): 익스플로잇/취약점 관련 tool 쓴 flow
SELECT flow_id, count(*) FROM toolcalls
WHERE name NOT IN ('done','terminal','file','search','web_search')
GROUP BY flow_id ORDER BY 2 DESC;
```

체크:
- [ ] flow 목록 확보 → QA용 flow id 2개 이상 선정(가능하면 findings 있는 것 1개)
- [ ] 5) 결과의 컬럼 = `ingest/db.py`의 SELECT 컬럼과 일치(불일치 시 `fetch_raw` 수정)
- [ ] 3)·4)에 모르는 tool/agent 있으면 `config.py`(CONTROL_TOOLS/HITL_TOOLS)·`compact.py`(NARRATIVE_AGENTS) 갱신
- [ ] Scorer 흔적(agentlogs/toolcalls) 있으면 `adapters/scorer.py` 착수 신호

---

## E. 회귀 (코드 변경 시마다)

- [ ] **단위 테스트 13개** — `pip install pytest && python -m pytest -q` (또는 각 test_*.py 직접) 그린
- [ ] **두 렌더 경로** — 템플릿 있을 때(B안)·없을 때(A안 폴백) 모두 정상
- [ ] **임포트 회귀** — `python -c "import render, cli, assemble, ingest, synthesize"` 성공
- [ ] **국/영 동시** — 같은 입력으로 ko·en 모두 생성, 내용(findings) 공유 확인
