# ASM 외부 자산 지도 — 산출물 템플릿

PentAGI 를 정찰/ASM 모드로 돌렸을 때 나오는 외부 자산 식별 결과를, 고객 제출 가능한
**대화형 HTML 산출물**(가로 트리 + 호스트별 표 + 증거 참조)로 만드는 재사용 템플릿.

report-agent 전체 설계와 같은 원칙을 따른다: **결정적(deterministic), LLM 미사용, 데이터/렌더링 분리.**
정찰 결과(DB/로그)를 스키마에 맞는 JSON 으로 만들면 지도·표·요약·상세가 자동 생성된다.

## 구성

| 파일 | 역할 |
|---|---|
| `asm_map_template.html` | 렌더링 로직(고정). 데이터는 `/*__ASM_DATA__*/` 플레이스홀더로 주입. 호스트별 하드코딩 없음. |
| `schema.json` | 입력 데이터 JSON Schema (draft-07). 필드 정의·집계 규칙의 기준. |
| `render_asm.py` | 렌더러. 검증 → 주입 → HTML 출력. 검증 가드레일 포함. |
| `sample_asm.json` | 합성 샘플(`acme.example.com`). **실제 고객 데이터 아님** — 구조 데모용. |

## 사용

```bash
# JSON → HTML
python render_asm.py sample_asm.json -o out/asm_map.html

# 검증만 하고 싶으면 (오류 있으면 종료코드 1)
python render_asm.py mydata.json -o /dev/null
```

프로그램에서:

```python
import json, render_asm
data = json.loads(open("mydata.json", encoding="utf-8").read())
errs = render_asm.validate(data)      # 납품 전 점검
html = render_asm.render(data)         # 완성 HTML 문자열
```

ingest 단계(DB→bundle)에서 `build_asm_data(bundle)` 로 이 스키마의 dict 를 만들어
`render()` 에 넘기면 report-agent 파이프라인에 그대로 붙는다.

## 집계 규칙 (요약 문장이 데이터와 항상 일치)

상단 요약·하단 카운트는 **데이터에서 계산**한다. 숫자를 본문에 고정하지 않는다.

- **TCP 연결 확인** = 범위 내(`scope='in'`) 중 `state='confirmed'`.
- **TCP 타임아웃** = 범위 내 `state='timeout'`.
- **OSINT 후보** = 범위 내 `state='osint'`.
- **범위 외 참고** = `scope='out'`.
- **유형별 후보(예: "VPN 후보 N")** = 해당 유형 중 **범위 내 `state='osint'`만**.
  유형 전체 개수가 아니다 — 연결이 확인된 동일 유형 호스트가 섞여도 후보 수가 틀어지지 않는다.
- **HTTP 확보** = `httpOk=true` 개수. 0이면 "TCP 는 확인됐으나 HTTP 응답 미확보"를 상단에 명시.

## 증거 추적 (별첨 대조)

- 표의 **증거 열 = 짧은 ID(`REC-xx`)**. 상세 패널 = **실제 위치(`파일 › HOST …`)**.
- 직접 관측(`direct=true`)은 반드시 `recId` 를 가진다 → 검증에서 누락 시 오류.
  이 ID 는 별첨 원본 로그(`meta.evidenceFile`)의 동일 레코드에 **1:1 대응**해야 한다.
- OSINT 후보(`direct=false`)는 `recId='—'`, 상세에 "공개 출처 상세 미기록"을 그대로 노출.

## 디자인 기준 (심사 반영으로 확정)

고객 단독 제출본 기준으로 다음을 지킨다. 임의로 바꾸지 말 것.

1. **정적·컨설팅 문서 톤.** 흰 배경, 연회색 지도 캔버스, 회색 연결선. 네이비는 제목·루트·선택
   상태에만. 상태는 작은 색점 + 짙은 텍스트(색만으로 구분하지 않음 — 접근성).
2. **가로 트리(좌→우).** 루트 → 유형 카드(이름만) → 호스트 노드. 유형 카드에 집계 중복 표기 금지.
3. **지도와 표의 순서 일치.** `types` 순서. 범위 외 유형은 끝(표 맨 아래).
4. **호스트명 = 버튼.** 키보드 접근(Tab/Enter), 분명한 밑줄·포커스 테두리. 행 전체 클릭에 의존 금지.
5. **배율.** 데스크톱 기본 화면에서 호스트명이 읽히도록 캔버스 높이·세로 간격을 유지
   (호스트 글꼴 실표시 ≈12~13px 목표). 세로가 길어져 글자가 작아지면 `rowH`/캔버스 높이 조정.
6. **요약 문장은 해석 중심.** 이번 결과의 핵심(예: TCP 는 열렸으나 HTTP 응답 미확보)을 앞세운다.
   특정 유형을 강조할 땐 화면에서 이유를 알 수 있어야 한다.
7. **다크 모드·모바일 대응.** CSS 토큰으로 테마 전환, 좁은 화면에서 증거 열은 숨기고 상세에서 제공.

## 납품 패키지 (HTML 단독으로 끝나지 않는 부분)

이 HTML 은 지도·요약·증거 ID 까지 담지만, 증거 **원본**은 패키지로 함께 제공해야 기능한다:

- `asm_map.html` (이 산출물)
- `meta.evidenceFile` 원본 정찰 로그 (예: `observations.txt`) — `REC-xx` 레코드 포함
- 승인 범위(scope) 정의 자료
- (권장) `REC-xx → 로그 파일 → 레코드 위치` 대조표

## 실 데이터 주의

이 폴더의 샘플은 전부 합성(`example.com`)이다. **실제 고객(KGC 등) 정찰 데이터를 이 저장소에
커밋하지 말 것** — 이 fork 는 공개될 수 있다. 실 데이터 산출물은 비공개 경로에서만 생성한다.
