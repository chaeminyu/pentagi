# report-agent — 독립 컨테이너 (옵션 A)
# PentAGI 코어는 건드리지 않고, 같은 EC2에서 pgvector를 읽기 전용으로 접근해
# 보고서(docx)를 생성한다. 실행은 수동 CLI:
#   docker run --rm --network pentagi-network \
#     -e PGHOST=pgvector -e PGUSER=postgres -e PGPASSWORD=... -e PGDATABASE=pentagidb \
#     -e OPEN_AI_KEY=... \
#     -v "$PWD/out:/out" -v "$PWD/templates:/app/templates:ro" \
#     report-agent --flow-id 3 --output /out/kgc.docx --lang ko
FROM python:3.12-slim-bookworm

# python-docx/psycopg2 런타임만. 빌드 의존성 불필요(psycopg2-binary 사용).
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 소스만 복사(.dockerignore가 data/·output/·templates/·테스트 산출물 제외).
COPY . .

# 비루트 실행 + 출력 디렉터리(볼륨 마운트 지점)
RUN useradd -m -u 10001 reporter && mkdir -p /out && chown reporter /out
USER reporter

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# cli.py로 인자 패스스루: `docker run report-agent --flow-id 3 ...`
ENTRYPOINT ["python", "cli.py"]
CMD ["--help"]
