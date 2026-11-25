# 배포 (옵션 A — 같은 EC2, 독립 컨테이너)

PentAGI 코어·컨테이너·데이터는 **건드리지 않는다.** report-agent 이미지를 하나 빌드해
같은 docker 네트워크에서 pgvector를 **읽기 전용**으로 읽고 docx를 볼륨에 떨군다. 수동 CLI 실행.

## EC2에서 확인되는 사실 (docker-compose.yml 기준)

| 항목 | 값 |
|---|---|
| 네트워크 | `pentagi-network` (bridge) |
| DB 호스트/포트 | `pgvector:5432` (서비스·hostname 모두 `pgvector`) |
| DB 유저 | `${PENTAGI_POSTGRES_USER:-postgres}` |
| DB 이름 | `${PENTAGI_POSTGRES_DB:-pentagidb}` (EC2 `.env` 확인) |
| **DB 비밀번호** | `.env` 값이 아니라 **서버 실제 값**: `docker exec pgvector env \| grep POSTGRES_PASSWORD` |

> ⚠️ 비밀번호 함정: `.env`의 `PENTAGI_POSTGRES_PASSWORD`와 컨테이너 생성 시 실제 값이 이 EC2에선
> 다를 수 있다. TCP 접속(컨테이너→컨테이너)은 **서버 실제 값**을 써야 한다. (DEVLOG 트러블슈팅 참조)

## 1) 빌드 (EC2에서, report-agent 폴더를 EC2로 복사한 뒤)

```bash
cd report-agent
docker build -t report-agent .
```

## 2) 실행 (flow-id로 생성)

```bash
PGPW=$(docker exec pgvector env | sed -n 's/^POSTGRES_PASSWORD=//p')
docker run --rm --network pentagi-network \
  -e PGHOST=pgvector -e PGPORT=5432 \
  -e PGUSER=pentagi_user -e PGPASSWORD="$PGPW" -e PGDATABASE=pentagi_db \
  -e OPEN_AI_KEY="$OPEN_AI_KEY" \
  -e EVIDENCE_DIR=/data \
  -v pentagi-data:/data:ro \
  -v "$PWD/out:/out" \
  -v "$PWD/templates:/app/templates:ro" \
  report-agent --flow-id 3 --output /out/kgc.docx --lang ko
```

- 결과: `./out/kgc.docx` (국문 기본). 영문본은 `--lang en`.
- **증거 스크린샷 자동 포함**: `-v pentagi-data:/data:ro -e EVIDENCE_DIR=/data` 가 핵심. report-agent가 볼륨의
  `screenshots/<flow>/` + `flow-<flow>-data/container/`(= 샌드박스 `/work`)에서 해당 flow 이미지만 긁어
  취약점에 자동 매칭·임베드. (전제: 에이전트가 증거를 `/work` 아래 저장.) 로컬 개발에선 `EVIDENCE_DIR`을
  pull 받은 flow 폴더로 지정.
- LLM 키 없이 통제증빙만: `--control-only` (DB만 읽음, 합성 없음).
- 템플릿(`templates/kpmg_template.docx`)은 proprietary라 이미지에 안 넣고 **ro 볼륨**으로 마운트.
  없으면 코드 기반 국문 표지로 폴백.

## 3) (선택) compose 서비스로 등록

PentAGI `docker-compose.yml`을 바꾸지 않고, **별도 override 파일**로 서비스만 추가하는 방식 권장:

```yaml
# docker-compose.report.yml  (別 파일, -f 로 함께 올림)
services:
  report-agent:
    build: ./report-agent
    image: report-agent
    network_mode: "service:pgvector"   # 또는 networks: [pentagi-network]
    profiles: ["report"]               # 기본 up에는 안 뜸(수동 실행 전용)
    environment:
      PGHOST: pgvector
      PGDATABASE: pentagidb
    volumes:
      - ./report-agent/out:/out
      - ./report-agent/templates:/app/templates:ro
    entrypoint: ["python", "cli.py"]
```
```bash
docker compose -f docker-compose.yml -f docker-compose.report.yml run --rm \
  report-agent --flow-id 3 --output /out/kgc.docx --lang ko
```
`profiles: ["report"]`라 평소 `docker compose up`에는 뜨지 않음 → 기존 구조 영향 0.

## 체크리스트

- [ ] report-agent 폴더 EC2로 복사(또는 fork pull)
- [ ] `docker build -t report-agent .`
- [ ] `docker exec pgvector env`로 실제 DB 비번 확인
- [ ] `--control-only`로 DB 접속·읽기 1차 확인(키 불필요)
- [ ] `OPEN_AI_KEY`로 full 파이프라인 1회 → `out/kgc.docx`
- [ ] `templates/kpmg_template.docx` 볼륨 마운트(원본 표지 필요 시)

---

# ARTEX EC2 배포 (CLI 실행)

ARTEX(`~/artex-global`)는 **건드리지 않는다.** report-agent는 `~/report-agent`(별도 폴더)에 두고, 이미지 하나를 빌드해
실행할 때마다 `--rm` 컨테이너로 ARTEX docker 네트워크(`artex-global_default`)에 붙어 Postgres(`postgres:5432`)를
**읽기 전용 세션**으로 읽는다. LLM 키는 ARTEX `llm_profiles`(기본 id 2)에서 실행 시 읽는다 — 파일·env로 복사하지 않음.

## 서버에 생기는 것 (전부 ARTEX 밖)
- `~/report-agent/` : 소스, `templates/`(proprietary, 별도 복사), `out/`(보고서 출력)
- docker 이미지 `report-agent:artex` (베이스 `python:3.12-slim-bookworm`, 서버에 캐시돼 있음)

## 설치
```bash
# 로컬에서
tar --exclude=data --exclude=output --exclude=.git -czf ra.tgz report-agent
scp -i ARTEX.pem ra.tgz ubuntu@<artex-host>:~ && ssh ... 'mkdir -p ~/report-agent && tar xzf ra.tgz -C ~/ && rm ra.tgz'
scp -i ARTEX.pem report-agent/templates/*.docx ubuntu@<artex-host>:~/report-agent/templates/
# 서버에서
cd ~/report-agent && sudo docker build -t report-agent:artex . && chmod +x scripts/artex-report.sh
```

## 실행
```bash
~/report-agent/scripts/artex-report.sh 9                  # LLM 정제, 국문 → ~/report-agent/out/ (sudo 없이 실행)
~/report-agent/scripts/artex-report.sh 9 --artex-direct   # LLM 없이
REPORT_CLIENT="ACME" ~/report-agent/scripts/artex-report.sh 9 --lang en
```

## 제거 (원복)
`sudo docker rmi report-agent:artex && rm -rf ~/report-agent` — ARTEX 쪽은 원래 변경이 없으므로 이걸로 끝.
