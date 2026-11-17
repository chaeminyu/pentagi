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
