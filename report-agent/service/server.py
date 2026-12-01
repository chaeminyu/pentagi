"""report-agent HTTP API (stdlib only).

    POST /reports              {"task_id": 19, "lang": "ko", "mode": "llm", "capture": true,
                                "account": "lab", "client": "ACME", "group": "00"}
                               -> 202 job view (or 200 with the job already in flight)
    POST /reports?wait=600     same, but hold the response until the job finishes (or `wait`
                               seconds pass, max 600; body "wait" also works) -> the finished
                               view with the download link in ONE call; on timeout status stays
                               "running" and the message tells the user how to ask again
    GET  /reports/<job_id>     -> job view; when done, a fresh download link
    GET  /reports?task_id=19   -> the 5 most recent jobs for that task
    GET  /health

Every request except /health needs the header X-Report-Token: $REPORT_API_TOKEN.
The service is meant to listen only on ARTEX's docker network (no published port):
ARTEX's HTTP custom tools call http://report-agent-api:8790/...

Run:  python -m service.server            (env: REPORT_API_TOKEN, REPORT_JOBS_DIR=/out/jobs,
                                           REPORT_SECRETS_DIR=/secrets, REPORT_S3_BUCKET, ...)
"""

import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .jobs import JobManager, RequestError, artex_task_lookup

MAX_BODY = 16 * 1024
MAX_WAIT = 600


def wait_seconds(query: str, body: dict) -> int:
    """`wait` from the query string or the JSON body; 0 = don't wait. Capped at MAX_WAIT."""
    raw = parse_qs(query).get("wait", [None])[0]
    if raw is None and isinstance(body, dict):
        raw = body.get("wait")
    try:
        w = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return 0                       # absent, or ARTEX's literal "{wait}" placeholder
    return max(0, min(MAX_WAIT, w))


def timeout_message(seconds: int, job_id: str) -> str:
    span = f"{seconds // 60}분" if seconds >= 60 else f"{seconds}초"
    return (f"{span}이 지나 아직 생성 중입니다. 잠시 뒤 '보고서 완성본'이라고 말하면 확인해 드립니다"
            f"(작업 ID {job_id}).")


def make_handler(mgr: JobManager, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "report-agent-api/1"

        def log_message(self, fmt, *args):      # one line per request, no bodies/headers
            sys.stderr.write("[api] %s %s\n" % (self.address_string(), fmt % args))

        def _send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self):
            if not token:
                return True
            got = self.headers.get("X-Report-Token", "")
            if hmac.compare_digest(got.encode(), token.encode()):
                return True
            self._send(401, {"error": "unauthorized"})
            return False

        def do_GET(self):
            u = urlsplit(self.path)
            if u.path == "/health":
                return self._send(200, {"ok": True, "storage": mgr.store.kind})
            if not self._authorized():
                return
            if u.path == "/reports":
                q = parse_qs(u.query)
                tid = q.get("task_id", [None])[0]
                try:
                    tid = int(tid) if tid not in (None, "") else None
                except ValueError:
                    return self._send(400, {"error": "task_id는 정수입니다"})
                return self._send(200, {"jobs": [mgr.view(j) for j in mgr.recent(tid)]})
            if u.path.startswith("/reports/"):
                jid = u.path[len("/reports/"):].strip("/")
                j = mgr.get(jid)
                if not j:
                    return self._send(404, {"error": f"job_id '{jid}'를 찾을 수 없습니다"})
                return self._send(200, mgr.view(j))
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorized():
                return
            u = urlsplit(self.path)
            if u.path != "/reports":
                return self._send(404, {"error": "not found"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "본문이 올바른 JSON이 아닙니다"})
            try:
                j, new = mgr.submit(body)
            except RequestError as e:
                return self._send(400, {"error": str(e)})
            wait = wait_seconds(u.query, body)
            finished = mgr.wait(j["id"], wait) if wait else False   # a duplicate waits on the same job
            v = mgr.view(j)
            if wait and not finished:
                v["message"] = timeout_message(wait, j["id"])
            elif not new and not finished:
                v["message"] = "같은 요청이 이미 진행 중이라 그 작업을 그대로 안내합니다. " + v.get("message", "")
            self._send(200 if (finished or not new) else 202, v)

    return Handler


def main():
    token = os.getenv("REPORT_API_TOKEN", "")
    tf = os.getenv("REPORT_API_TOKEN_FILE")
    if not token and tf and os.path.isfile(tf):
        with open(tf, encoding="utf-8") as fh:
            token = fh.read().strip()
    if not token and os.getenv("REPORT_API_INSECURE") != "1":
        sys.exit("REPORT_API_TOKEN is required (set REPORT_API_INSECURE=1 only for local testing)")
    mgr = JobManager(os.getenv("REPORT_JOBS_DIR", "/out/jobs"),
                     secrets_dir=os.getenv("REPORT_SECRETS_DIR") or None,
                     workers=int(os.getenv("REPORT_WORKERS", "1")),
                     task_lookup=artex_task_lookup if os.getenv("ARTEX_PGHOST") else None)
    host, port = os.getenv("REPORT_API_HOST", "0.0.0.0"), int(os.getenv("REPORT_API_PORT", "8790"))
    srv = ThreadingHTTPServer((host, port), make_handler(mgr, token))
    print(f"[api] listening on {host}:{port} storage={mgr.store.kind}", file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
