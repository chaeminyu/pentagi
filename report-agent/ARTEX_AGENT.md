# ARTEX에 "보고서 에이전트 (KPMG)" 등록하기

ARTEX `/chat`에서 대화로 보고서를 만들 수 있게 하는 연동입니다. 보고서 파이프라인(`cli.py`)은
그대로 두고, 앞에 얇은 HTTP 서비스(`service/`)와 ARTEX 에이전트 하나를 붙입니다.

```
사용자 ──/chat──▶ ARTEX 에이전트 "보고서 에이전트 (KPMG)"   (ARTEX의 LLM이 말을 옵션으로 바꿈)
                     │ HTTP 커스텀 도구 kpmg_report_start (완성될 때까지 최대 10분 기다렸다가 링크 반환)
                     ▼
                report-agent-api 컨테이너 (같은 EC2, ARTEX 도커 네트워크, 공개 포트 없음)
                     │ python cli.py --artex-task N ...   (지금까지 튜닝한 파이프라인 그대로)
                     ▼
                docx · findings.json · 스크린샷 ─▶ S3 s3://threat-intel-api-results-apne2-2026/reports/task-<n>/<job>/
                                                (서버 사본: ~/report-agent/out/jobs/<job>/)
```

## 자연어가 옵션이 되는 원리

ARTEX 에이전트는 "LLM + 프롬프트 + 쓸 수 있는 도구"입니다. 사용자가 "19번 보고서, 스크린샷 포함, 영문으로"라고
쓰면 **이 에이전트에 지정된 ARTEX LLM 프로필**이 도구의 입력 형식(JSON Schema)을 보고
`{"task_id": 19, "capture": true, "lang": "en"}`을 채워 `kpmg_report_start`를 호출합니다(function calling).

- 이 LLM은 **옵션을 고르는 일만** 합니다. 보고서 내용은 report-agent 파이프라인이 만들기 때문에 정확도는 CLI와 같습니다.
- report-agent API가 값을 다시 검사합니다(태스크 존재, lang·mode 허용값, 계정 등록 여부). 잘못되면 이유를 돌려주고, 에이전트가 사용자에게 되묻습니다.
- 보고서 본문 생성에 쓰는 LLM은 지금처럼 ARTEX `llm_profiles` #2(`ARTEX_LLM_PROFILE`)입니다.

## 요청 한 번에 링크까지

`kpmg_report_start`는 `POST /reports?wait=600`을 부릅니다. API는 보고서가 완성될 때까지 응답을 붙잡고 있다가
(최대 600초) **다운로드 링크와 취약점 요약을 한 번에** 돌려줍니다. 보통 30초~10분이면 끝납니다.

- 10분 안에 못 끝나면 `status: "running"`과 작업 ID를 돌려주고, 메시지로 "'보고서 완성본'이라고 말하면 확인해 드립니다"라고
  안내합니다. 사용자가 그렇게 말하면 에이전트가 `kpmg_report_status`로 확인합니다(대비용 도구).
- 같은 요청을 다시 보내면 새로 만들지 않고 진행 중인 작업을 기다립니다.

## 1. 서버에 API 띄우기 (report-agent 담당)

```bash
cd ~/report-agent
sudo docker build -f Dockerfile.api -t report-agent:artex-api .
./scripts/report-api.sh            # 컨테이너 report-agent-api 시작, 처음엔 secrets/api_token 생성
./scripts/report-api.sh status     # {"ok": true, "storage": "s3"} 확인
cat secrets/api_token              # 아래 도구 헤더에 넣을 값
```

- 스크린샷 로그인용 점검 계정은 `~/report-agent/secrets/accounts/<이름>.json`으로 둡니다. 채팅에서는 이름만 말합니다
  ("lab 계정으로"). **비밀번호를 채팅에 쓰지 않습니다**(대화 기록이 ARTEX DB에 남음).

## 2. ARTEX 커스텀 도구 등록 (시스템 → 도구 → 커스텀 도구 추가)

`<TOKEN>` 자리에 `secrets/api_token` 값을 넣습니다.

### kpmg_report_start

- 종류: `http` · 메서드 `POST` · URL `http://report-agent-api:8790/reports?wait=600` · 타임아웃 `660000` ms
  (API가 최대 600초 기다리므로 도구 타임아웃은 그보다 길게)
- 헤더: `Content-Type: application/json`, `X-Report-Token: <TOKEN>`
- 본문 템플릿 (값은 모두 따옴표로 감쌉니다 — 빠진 옵션은 `{lang}`처럼 남고 API가 기본값으로 처리):

```json
{"task_id": "{task_id}", "lang": "{lang}", "mode": "{mode}", "capture": "{capture}", "account": "{account}", "client": "{client}"}
```

- 설명: `KPMG 양식 모의해킹 결과보고서(docx)를 만든다. 완성될 때까지 최대 10분 기다렸다가 다운로드 링크와 취약점 요약을 돌려준다. 10분이 넘으면 status가 running인 채로 job_id를 돌려준다.`
- 입력 스키마:

```json
{
  "type": "object",
  "required": ["task_id"],
  "properties": {
    "task_id": {"type": "integer", "description": "보고서를 만들 ARTEX 태스크 번호"},
    "lang":    {"type": "string", "enum": ["ko", "en"], "description": "보고서 언어. 기본 ko(국문)"},
    "mode":    {"type": "string", "enum": ["llm", "direct"], "description": "llm(기본): 취약점 병합·문안 정리. direct: LLM 없이 ARTEX 결과를 1:1 변환"},
    "capture": {"type": "boolean", "description": "취약점별 웹 화면 스크린샷 포함 여부. 기본 true(항상 보냄). 사용자가 '스크린샷 빼고/없이'라고 할 때만 false"},
    "account": {"type": "string", "description": "스크린샷 로그인에 쓸 등록된 점검 계정 이름(예: lab). 비밀번호 아님"},
    "client":  {"type": "string", "description": "표지에 넣을 고객사 이름(선택, 따옴표 없이)"}
  }
}
```

### kpmg_report_status (대비용)

- 종류: `http` · 메서드 `GET` · URL `http://report-agent-api:8790/reports/{job_id}` · 타임아웃 `10000` ms
- 헤더: `X-Report-Token: <TOKEN>`
- 입력 스키마: `{"type":"object","required":["job_id"],"properties":{"job_id":{"type":"string","description":"kpmg_report_start가 준 job_id"}}}`
- 설명: `보고서 작업 상태를 조회한다. 완료되면 다운로드 링크(만료 시 다시 조회하면 새 링크)와 취약점 요약을 준다.`

### kpmg_report_list (선택)

- `GET` `http://report-agent-api:8790/reports?task_id={task_id}` · 헤더 동일
- 입력 스키마: `{"type":"object","required":["task_id"],"properties":{"task_id":{"type":"integer"}}}`
- 설명: `해당 태스크로 최근 만든 보고서 작업 5건을 보여준다("지난번 보고서 다시 줘").`

> 커스텀 HTTP 도구는 ARTEX 가로채기(intercept) 기본 검사 대상이 아니므로, 이 내부 주소 호출은 가로채기 규칙에 걸리지 않습니다.

## 3. 에이전트 등록 (시스템 → 에이전트 → + New agent)

| 항목 | 값 |
|---|---|
| key | `kpmg-reporter` |
| 이름 | `보고서 에이전트 (KPMG)` |
| 설명 | `ARTEX 태스크 결과로 KPMG 양식 모의해킹 결과보고서(docx)를 만든다. 채팅으로 태스크 번호·언어·스크린샷 여부를 말하면 된다.` |
| 역할(role) | `assistant` |
| LLM 프로필 | 옵션 고르기만 하므로 가벼운 모델로 충분 (예: #2) |
| 최대 턴 / 실행 시간 | 10 / **900초** (보고서 대기 최대 600초 + 여유) |
| 웹 검색 · 대화형 셸 | 끔 · 끔 |
| 도구 | `kpmg_report_start`, `kpmg_report_status`, `kpmg_report_list`, `list_tasks` **만** (Bash 등 다른 도구는 연결하지 않음 — 최소 권한) |
| 트리거 | 없음(채팅에서만) |

프롬프트: **`prompts/kpmg_reporter.txt`를 그대로 붙여 넣습니다**(v2, 2026-12-01). 공유용 원본도 이 파일입니다.

v2에서 바뀐 점(첫 실사용 결과 반영):
- 스크린샷이 **기본 포함**입니다. "스크린샷 빼고/없이"라고 할 때만 뺍니다(API 기본값도 포함).
- 스크린샷이 빠지면 **API가 준 이유(`capture.notes`)만** 전합니다. v1에서는 대상 서버 응답 없음이 원인인데 "계정이 없어서일 수 있다"고 추측했습니다.
- 완료 답변을 정해진 형식(취약점·스크린샷·다운로드 3줄)으로 통일했습니다.
- 대화 기록에 보고서와 관계없는 내용이 보여도 언급하지 않습니다(아래 "알려진 문제" 참고).
- `list_tasks` 도구를 이 에이전트에 연결해야 "이름으로 태스크 찾기"가 됩니다(현재 미연결).

## 대화 예시

보통 (10분 안에 완성):

> **사용자**: 19번 태스크 보고서 영문으로 만들어줘
> **에이전트**: 19번 태스크 · 영문 · 스크린샷 포함 · 정리 모드로 만듭니다(최대 10분). → `kpmg_report_start`
> 19번 태스크(VW 점검) 보고서가 완성되었습니다.
> - 취약점: 전체 14건 (High 3건, Medium 5건, Low 6건)
> - 스크린샷: 22장
> - 다운로드: [KPMG_report_task19_….docx](presigned 링크) (링크 60분 유효, 만료되면 "링크 줘")

대상 서버가 꺼져 있던 경우:

> - 스크린샷: 1장 — 일부 캡처 실패: WEB-01 실제 화면 캡처 실패: 대상 페이지가 20초 안에 응답하지 않음 (대상 서버가 꺼져 있거나 이 서버에서 접속할 수 없음)

10분을 넘긴 경우:

> **에이전트**: 10분이 지나 아직 생성 중입니다. 잠시 뒤 '보고서 완성본'이라고 말씀해 주세요(작업 ID `20261201_101500_task19_a1b2c3`).
> **사용자**: 보고서 완성본
> **에이전트**: → `kpmg_report_status` 19번 태스크(VW 점검) 보고서가 완성되었습니다. (위와 같은 3줄 형식)

## 알려진 문제 (ARTEX 쪽, 2026-12-01 확인)

**새 대화에 예전 대화 기록이 섞여 들어옴.** ARTEX는 채팅 기록을 대화 번호로 디스크에 저장합니다
(`~/artex-global/data/transcripts/conv-<번호>.jsonl`, `data/sessions/conv-<번호>/`). ARTEX DB를 다시 만들면서
대화 번호가 1부터 다시 시작됐는데, 예전 기록 파일(`conv-1` ~ `conv-45`, 2026-11-24 무렵)은 그대로 남아 있습니다.
그래서 새 대화 34번이 예전 34번(보고서 작성 에이전트가 #9 태스크 SameSite 취약점 보고서를 갱신하던 대화)의 기록을
이어받았고, 첫 답변 끝에 그 내용이 붙어 나왔습니다. 대화 번호 45까지는 **어느 에이전트로 시작하든** 같은 일이 생깁니다.

- 해결(ARTEX 관리자 결정 필요, 둘 중 하나):
  1. 대화 번호를 예전 기록보다 크게 넘기기: `SELECT setval('conversations_id_seq', 1000);` (ARTEX DB 쓰기)
  2. 예전 기록 파일을 다른 폴더로 옮겨 보관(삭제 아님): `data/transcripts/conv-*.jsonl`, `data/sessions/conv-*`
- 그 전까지는 v2 프롬프트의 "관계없는 이전 기록은 언급하지 않는다" 규칙으로 답변에 섞이는 것만 막습니다.

**대상 서버가 꺼져 있으면 실제 화면 스크린샷은 빠집니다.** 실제 화면 캡처는 보고서를 만드는 시점에 대상에 다시 접속합니다.
접속이 안 되면 그 사실이 답변에 표시되고, 요청·응답 카드(저장된 증거로 그리는 그림)는 그대로 들어갑니다
(2026-12-01 수정: 이전에는 실제 화면 캡처가 시간 초과되면 카드까지 같이 실패했음).

## S3 연동 (버킷 `threat-intel-api-results-apne2-2026`, ap-northeast-2) — 2026-12-01 적용됨

### 저장 위치

```
reports/task-<n>/<job_id>/KPMG_report_task<n>_..._<mode>_<lang>.docx
reports/task-<n>/<job_id>/findings.json
reports/task-<n>/<job_id>/screenshots/WEB-01_live.jpg, WEB-01_card.png, ...
```

- 보고서마다 `job_id` 폴더가 새로 생기므로 덮어쓰기가 없습니다. 같은 태스크를 다시 만들어도 이전 보고서와 스크린샷이 남습니다.
- 구조는 `REPORT_S3_KEY_TEMPLATE`(현재 `{prefix}/task-{task_id}/{job_id}`)와 `REPORT_S3_PREFIX`(현재 `reports`)로 정합니다.

### AWS 설정 (사용자가 콘솔에서 수행)

- ARTEX EC2에 IAM 역할 `ThreatIntel-S3-Role` 연결, 인라인 정책 `KPMG-Report-S3-Policy`:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "KpmgReportWriteRead",
    "Effect": "Allow",
    "Action": ["s3:PutObject", "s3:GetObject"],
    "Resource": "arn:aws:s3:::threat-intel-api-results-apne2-2026/reports/*"
  }]
}
```

- 역할에 삭제 권한이 없으므로 삭제는 사람 계정으로만 가능합니다. 삭제를 명시적으로 거부하는 버킷 정책은 보류했습니다.
  (나중에 역할 권한이 넓어지면 `s3:DeleteObject`·`s3:DeleteObjectVersion` Deny를 추가)
- IMDSv2 응답 홉 제한은 이미 2라서 컨테이너가 역할 자격 증명을 받습니다. 같은 이유로 ARTEX 점검 에이전트의 셸도 메타데이터
  주소에 닿을 수 있으니, 가로채기 규칙 "클라우드 메타데이터(IMDS) 접근"(승인 요청)을 켜 두기를 권장합니다.
- 퍼블릭 액세스 차단 유지. 다운로드는 presigned 링크(서명된 임시 주소)로 합니다.

### 서버 설정 (`~/report-agent/api.env`)

```
REPORT_S3_BUCKET=threat-intel-api-results-apne2-2026
AWS_REGION=ap-northeast-2
REPORT_S3_PREFIX=reports
REPORT_S3_KEY_TEMPLATE={prefix}/task-{task_id}/{job_id}
REPORT_S3_LINK_SECONDS=3600
```

링크는 60분 유효합니다. 만료되면 상태를 다시 조회하면 새 링크가 나옵니다.

## 운영 규칙

- **삭제 없음**: API는 파일·S3 객체를 지우거나 덮어쓰지 않습니다(작업마다 새 폴더). 스크린샷도 증적으로 보관합니다. 정리는 사람이 합니다.
- **동시 실행 1건**: 스크린샷 단계가 메모리를 많이 써서 요청은 줄을 섭니다. 같은 요청이 진행 중이면 새로 시작하지 않고 그 작업을 기다립니다.
- **재시작**: 컨테이너가 재시작되면 진행 중이던 작업은 "중단됨"으로 표시되고, 다시 요청하면 됩니다.
- **롤백**: `sudo docker stop report-agent-api`(새 것 중지) 후 `sudo docker start report-agent-api.prev-<stamp>`.
