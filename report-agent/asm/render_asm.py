#!/usr/bin/env python3
"""
ASM 외부 자산 지도 렌더러
=========================
정찰(ASM) 결과를 받아 대화형 HTML 산출물(가로 트리 + 호스트 표 + 증거 참조)을 생성한다.

설계 원칙 (report-agent 전체와 동일):
  - 결정적(deterministic): 입력 데이터 → 출력 HTML 이 1:1. LLM 없음.
  - 데이터/렌더링 분리: asm_map_template.html 은 고정, 데이터만 주입.
  - 집계는 데이터에서 계산 (요약 문장/카운트가 데이터와 항상 일치).

사용:
    python render_asm.py sample_asm.json -o out/asm_map.html
    # 또는 ingest 단계에서 build_asm_data(bundle) 로 dict 를 만들어 render() 호출

입력 스키마: schema.json 참조. 핵심 규칙:
  - state: 'confirmed'(TCP 연결 확인) | 'timeout'(TCP 타임아웃) | 'osint'(OSINT 후보)
  - scope: 'in'(승인 범위 내) | 'out'(범위 외 참고)
  - recId: 별첨 로그 대조용 짧은 증거 ID. 직접 기록이 없으면 '—'.
  - 상단 요약의 'TCP 연결 확인' 집계 = 범위 내 state=='confirmed'.
    'VPN 후보' 등 유형별 후보 집계 = 해당 유형 중 범위 내 state=='osint' (유형 전체 아님).
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

TEMPLATE = Path(__file__).with_name("asm_map_template.html")
PLACEHOLDER = "/*__ASM_DATA__*/ null"

REQUIRED_META = ("title", "rootLabel", "asOf", "engagement", "evidenceFile")
VALID_STATE = {"confirmed", "timeout", "osint"}
VALID_SCOPE = {"in", "out"}
ASSET_REQUIRED = (
    "id", "host", "cat", "state", "scope", "basis", "direct",
    "httpOk", "ts", "tcp", "tls", "http", "keyobs", "recId", "ev",
)


def validate(data: dict) -> list[str]:
    """반환: 오류 메시지 목록(비어 있으면 통과). 렌더 전에 호출해 납품 사고를 막는다."""
    errs: list[str] = []
    meta = data.get("meta", {})
    for k in REQUIRED_META:
        if not meta.get(k):
            errs.append(f"meta.{k} 누락")
    types = data.get("types") or []
    if not types:
        errs.append("types 비어 있음")
    stat = data.get("stat") or {}
    for st in VALID_STATE:
        if st not in stat:
            errs.append(f"stat.{st} 정의 누락")
    ids = set()
    for i, a in enumerate(data.get("assets") or []):
        where = f"assets[{i}] ({a.get('host','?')})"
        for k in ASSET_REQUIRED:
            if k not in a:
                errs.append(f"{where}: '{k}' 누락")
        if a.get("state") not in VALID_STATE:
            errs.append(f"{where}: state '{a.get('state')}' 비정상")
        if a.get("scope") not in VALID_SCOPE:
            errs.append(f"{where}: scope '{a.get('scope')}' 비정상")
        if a.get("cat") not in types:
            errs.append(f"{where}: cat '{a.get('cat')}' 가 types 에 없음")
        if a.get("id") in ids:
            errs.append(f"{where}: id '{a.get('id')}' 중복")
        ids.add(a.get("id"))
        # 직접 관측인데 증거 ID가 없으면 납품 시 증거 추적 불가
        if a.get("direct") and a.get("recId") in (None, "", "—"):
            errs.append(f"{where}: direct=true 인데 recId 가 없음(별첨 로그 대조 불가)")
    return errs


def render(data: dict, *, strict: bool = True) -> str:
    """ASM 데이터(dict) → 완성된 HTML 문자열."""
    errs = validate(data)
    if errs and strict:
        raise ValueError("ASM 데이터 검증 실패:\n  - " + "\n  - ".join(errs))
    tpl = TEMPLATE.read_text(encoding="utf-8")
    if PLACEHOLDER not in tpl:
        raise RuntimeError(f"템플릿에 플레이스홀더({PLACEHOLDER})가 없음: {TEMPLATE}")
    # JSON 을 JS 리터럴로 안전 주입: </script> 및 유니코드 구분자 이스케이프
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    payload = (payload.replace("</", "<\\/")
                      .replace(" ", "\\u2028")
                      .replace(" ", "\\u2029"))
    return tpl.replace(PLACEHOLDER, payload, 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ASM 외부 자산 지도 HTML 렌더러")
    ap.add_argument("data", help="ASM 데이터 JSON 경로 (schema.json 준수)")
    ap.add_argument("-o", "--out", default="asm_map.html", help="출력 HTML 경로")
    ap.add_argument("--no-strict", action="store_true", help="검증 오류가 있어도 렌더(경고만)")
    args = ap.parse_args(argv)

    data = json.loads(Path(args.data).read_text(encoding="utf-8"))
    errs = validate(data)
    if errs:
        print("검증 경고:", file=sys.stderr)
        for e in errs:
            print("  -", e, file=sys.stderr)
        if not args.no_strict:
            print("렌더 중단 (--no-strict 로 강제 가능).", file=sys.stderr)
            return 1
    html = render(data, strict=False)
    outp = Path(args.out)
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(html, encoding="utf-8")
    print(f"작성: {outp}  ({len(html):,} bytes, 호스트 {len(data.get('assets', []))}개)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
