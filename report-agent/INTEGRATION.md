# 통합 가이드 (INTEGRATION)

> 이 보고서 Agent는 **서브태스크**다. 매니저님의 PentAGI(EC2)에 붙일 때 **EC2는 바꾸지 않고**, 이 서비스의 **설정(env)만** 바꿔 슬롯인한다. 그 "바꾸는 지점"을 여기 정리한다.

## 원칙

- report-agent는 PentAGI DB를 **읽기 전용**으로만 접근한다(SELECT만). EC2의 코드·컨테이너·데이터를 쓰지 않는다.
- 통합 = "매니저님 결과물(DB 스키마 + 산출물 형식)에 맞춘다". 맞추는 코드는 **한 곳에 격리**한다.

## 통합 시 바꾸는 것 (전부 report-agent 쪽, env/설정)

| 항목 | 어디 | 비고 |
|---|---|---|
| DB 접속 | `PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE` env | SSH 터널 시 PGHOST=127.0.0.1. 읽기 전용 |
| LLM | `OPEN_AI_KEY` / `OPEN_AI_SERVER_URL` (PentAGI .env 재사용) 또는 `LLM_*` | `config.llm_config()` |
| 입력 소스 | `--flow-id`(live) / `--from-export`(오프라인) / `--bundle-in` | |
| 출력 경로 | `--output` | |
| 토큰 예산 | `COMPACT_SNIPPET/NARRATIVE/MAX_ACTIONS/MAX_TERMINAL` env | 비용↔상세 트레이드오프 |

→ EC2에서 바꾸는 것: **없음.** report-agent에서 바꾸는 것: **env 값뿐.**

## 매니저님 아키텍처가 바뀌면 손대는 코드 (스키마 변화 흡수 지점)

매니저님이 **Attacker/Scorer 등 새 에이전트**를 추가하거나 **DB 스키마/산출물 형식을 바꾸면** 아래만 수정한다 (그 외는 불변):

| 변화 | 수정할 파일 | 내용 |
|---|---|---|
| DB 테이블/컬럼명 변경 | `ingest/db.py`의 `fetch_raw` | SELECT 문만 |
| 새 tool 이름 추가 (예: attacker/scorer tool) | `config.py`의 `CONTROL_TOOLS` / `synthesize/compact.py`의 `NARRATIVE_AGENTS`·`ACTION_PRIORITY` | 행위/제어/서사 분류에 반영 |
| **Scorer 출력 연동** | `adapters/scorer.py` (예정) | Scorer 산출물 → findings의 `risk_level`/`status`/`scorer` 매핑. **아직 Scorer 미존재·형식 미정 → 형식 확정 후 작성** |
| 새 agent 역할(MsgchainType) | 필요 시 `agent_trail` 필터 | `NARRATIVE_AGENTS`에 추가 |

## 배포 형태 (미확정, 나중에 결정)

- **옵션 A**: EC2에 report-agent를 **별도 컨테이너**로 올려 pgvector와 같은 네트워크에서 실행 (매니저님 컨테이너는 불변).
- **옵션 B**: PentAGI가 report-agent를 **HTTP로 호출** (report-agent를 작은 API 서비스로). 코어 재작성 없음.
- **옵션 C**: 로컬에서 SSH 터널로 DB 읽어 실행 (현재 개발 방식).
- 공통: 어느 쪽이든 EC2 기존 구조·코드는 변경하지 않는다.

## TODO (flag)

- [ ] Scorer 출력 형식 확정되면 `adapters/scorer.py` 작성 + findings 매핑
- [ ] 매니저님 Attacker/Scorer 에이전트의 tool 이름·agent 타입 확인 → `CONTROL_TOOLS`/`NARRATIVE_AGENTS` 갱신
- [ ] 배포 형태(A/B/C) 확정
- [ ] 최종 merge 체크리스트 작성

## 증거 스크린샷 연결 (5장 findings 이미지)

보고서 5장의 취약점 증거 이미지는 **PentAGI가 flow 실행 중 캡처한 스크린샷**을 재사용한다(사후 재방문 캡처 금지 — 실 고객 대상 scope 재진입).

- **캡처(PentAGI 영역)**: `browser` 툴이 scraper(`vxcontrol/scraper`)로 캡처 → PNG를 `/opt/pentagi/data/screenshots/<flow>/` 에 저장 + `screenshots` DB 테이블 등록.
- **연결(report-agent)**: evidence 항목 `{"type":"screenshot","path":"<파일명 또는 경로>","caption":"...","db_ref_id":<id>}` → `render._finding_details`가 이미지 삽입 + `[그림 N]` 캡션(제목3 본문, SEQ FIG) → 그림 목차 수집.
- **파일 접근**: `SCREENSHOTS_DIR` env로 PNG 트리를 가리킨다(컨테이너=flowfiles 볼륨 읽기전용 마운트, 로컬=pull 복사본). `path`가 상대 파일명이면 `SCREENSHOTS_DIR` 기준으로 해석.
- **폴백**: 이미지가 없거나 type이 screenshot/figure가 아니면 기존 텍스트 excerpt로.

### 현재 상태 / 선행 과제 (매니저 — EC2 .env)
과거 flow들의 `screenshots` 테이블·PNG가 **0건**인 **근본 원인을 확정**했다: backend가 scraper에 보내는 비밀번호 불일치.

- `SCRAPER_PRIVATE_URL=https://someuser:somepass@scraper/` (backend가 보내는 비번 `somepass`)
- scraper 컨테이너 실제 비번: `PASSWORD=somepass_CHANGE_ME` (`docker exec scraper env`)
- 검증: `curl -u someuser:somepass …/screenshot` → `unauthorized`(401); `curl -u someuser:somepass_CHANGE_ME …` → 정상 PNG(~90KB).
- → scraper가 401을 반환하고 `browser.getScreenshot`이 실패를 삼켜("continuing without it") 스크린샷이 전부 누락됨. scraper·캡처 로직 자체는 정상.

**수정(매니저):** EC2 `.env`에서
```
SCRAPER_PRIVATE_URL=https://someuser:somepass_CHANGE_ME@scraper/
```
→ `docker compose up -d pentagi` (backend 재시작). 이후 `browser` 쓰는 flow 1회면 `screenshots`에 PNG가 남고, report-agent가 `SCREENSHOTS_DIR` + evidence `{type:screenshot, path}`로 5장에 자동 임베드.

## ARTEX 연동 (2026-11-24)

ARTEX(Go + Postgres, `~/artex-global`)는 PentAGI와 달리 **확정 취약점을 `findings` 테이블에 이미 저장**한다(심각도·요약·PoC·상세 보고서 Markdown). 그래서 어댑터는 이 목록을 **권위 있는 취약점 목록**으로 bundle에 싣고(`artex_findings`), `activity` 테이블의 Bash/WebFetch 실행 기록을 기존 evidence 인덱스(terminal/actions)로 바꾼다. 렌더러·스키마·템플릿은 그대로다.

| 항목 | 위치 |
|---|---|
| 읽기 전용 추출 SQL | `scripts/artex_export.sql` (SELECT만, read-only 세션) |
| SSH로 추출(서버 무변경) | `ARTEX_PEM=... scripts/artex_export.sh <task_id>` → `data/artex/task<id>_raw.json` |
| 어댑터 | `ingest/artex.py` (normalize · direct_doc · backfill), 테스트 `python -m ingest.test_artex` |
| 라이브 DB | `--artex-task <id>` + `ARTEX_PGHOST/PORT/USER/PASSWORD/DATABASE` (세션 readonly 강제) |

실행:
```
# LLM 없이 ARTEX 취약점을 1:1로 KPMG 양식에 매핑
python cli.py --artex-export data/artex/task9_raw.json --artex-direct --output output/artex_task9.docx
# LLM 정제(synthesize/artex_refine.py): 중복 병합 + 문안 + 공격경로/요약
LLM_API_KEY=... LLM_MODEL=gpt-4.1 REPORT_CLIENT="ACME" python cli.py --artex-export data/artex/task9_raw.json --output output/artex_task9_llm.docx
```

LLM 정제는 한 번에 몰아 쓰지 않고 검증 가능한 작은 호출로 나눈다(일괄 합성은 gpt-4.1이 20건 중 4건만 쓰고 코드·분류를 임의로 바꿨음):
1) 중복 그룹핑 1회 — 입력에 finding별 host:port·엔드포인트 힌트, 모든 id가 정확히 1번이어야 채택(아니면 전부 단독). 이어서 결정적 병합: 같은 host + 같은 1순위 엔드포인트 + 같은 vulnclass(단, 한 host에서 3건 이상이 1순위로 쓰는 로그인 페이지 같은 일반 경로는 제외).
2) 그룹별 문안 1회씩(제목·상태·설명·영향·권고만). 코드·KPMG 분류·MITRE·위험도·증거·자산은 결정적.
3) 공격경로·요약 1회 — 존재하지 않는 finding 코드나 형식이 틀린 MITRE id는 버림.
최종 안전망으로 `backfill()`이 덮이지 않은 ARTEX id를 결정적으로 추가.
`REPORT_CLIENT` / `REPORT_PROJECT_CODE` env로 표지 고객명·코드 접두어 지정(기본: 작업명 첫 단어 / `ARTEX-WEB`).
