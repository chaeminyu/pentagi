"""Report jobs: validate a request, run cli.py in a subprocess, store the results.

One worker by default (a capture run takes ~1.5 GB RAM), so requests queue.
Job state is a job.json per job directory, so a restart keeps history; jobs that
were queued/running when the process died are marked failed ("interrupted").
Nothing is ever deleted: each job has its own directory and S3 prefix.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import storage

HERE = Path(__file__).resolve().parent.parent          # report-agent root (cli.py)
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PLACEHOLDER = re.compile(r"^\{\w+\}$")                 # ARTEX leaves "{lang}" when a param is omitted
ACTIVE = ("queued", "running")


class RequestError(ValueError):
    """Bad request; the message is shown to the chat agent as-is, so keep it actionable."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _opt(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if v == "" or _PLACEHOLDER.match(v) or v.lower() in ("null", "none"):
            return None
    return v


def _bool(v, default=False):
    v = _opt(v)
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    s = str(v).lower()
    if s in ("true", "1", "yes", "y", "on", "예", "네"):
        return True
    if s in ("false", "0", "no", "n", "off", "아니오"):
        return False
    raise RequestError(f"capture 값은 true/false 여야 합니다 (받은 값: {v!r})")


def parse_request(body: dict, secrets_dir: Path = None) -> dict:
    """Normalize + validate a POST /reports body."""
    if not isinstance(body, dict):
        raise RequestError("요청 본문은 JSON 객체여야 합니다")
    tid = _opt(body.get("task_id"))
    try:
        tid = int(str(tid))
        assert tid > 0
    except Exception:
        raise RequestError("task_id(ARTEX 태스크 번호, 양의 정수)가 필요합니다")
    lang = (_opt(body.get("lang")) or "ko").lower()
    if lang not in ("ko", "en"):
        raise RequestError("lang은 ko 또는 en 입니다")
    mode = (_opt(body.get("mode")) or "llm").lower()
    if mode not in ("llm", "direct"):
        raise RequestError("mode는 llm(기본, 병합·문안 정리) 또는 direct(LLM 없이 1:1 변환) 입니다")
    # screenshots are part of the KPMG report (per-finding evidence) -> on unless asked off
    capture = _bool(body.get("capture"), os.getenv("REPORT_CAPTURE_DEFAULT", "1") != "0")
    account = _opt(body.get("account"))
    if account is not None:
        if not _NAME.match(str(account)):
            raise RequestError("account는 등록된 점검 계정 이름(영문·숫자·_-)입니다")
        if secrets_dir is None or not (Path(secrets_dir) / f"{account}.json").is_file():
            raise RequestError(f"점검 계정 '{account}'이 서버에 등록되어 있지 않습니다. 담당자에게 계정 파일 등록을 요청하세요")
    group = str(_opt(body.get("group")) or os.getenv("REPORT_S3_GROUP", "00"))
    if not _NAME.match(group):
        raise RequestError("group은 영문·숫자·_- 로 된 폴더 이름입니다")
    client = _opt(body.get("client"))
    if client is not None:
        client = str(client)[:100]
    return {"task_id": tid, "lang": lang, "mode": mode, "capture": capture,
            "account": account, "group": group, "client": client}


def summarize_findings(path: Path) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    fs = doc.get("findings") or []
    risks = Counter(str(f.get("risk_level") or "?") for f in fs)
    shots = sum(1 for f in fs for e in (f.get("evidence") or []) if e.get("type") == "screenshot")
    return {"findings": len(fs), "by_risk": dict(risks), "screenshots_in_report": shots}


_CAP_SKIP = re.compile(r"^\[capture\] (\S+) (live shot|card) skipped: (\w+)(?::\s*(.*))?$")
_CAP_SUM = re.compile(r"^\[capture\] (\d+) live \+ (\d+) card image")


def _reason_ko(kind, err, detail):
    d = (detail or "").lower()
    if err == "TimeoutError" or "timeout" in d:
        return "대상 페이지가 20초 안에 응답하지 않음 (대상 서버가 꺼져 있거나 이 서버에서 접속할 수 없음)"
    if "left scope" in d:
        return "점검 범위 밖 주소로 이동됨 (로그인 페이지로 튕겼다면 점검 계정이 필요)"
    if "err_connection" in d or "net::" in d:
        return "대상 서버에 연결하지 못함"
    return f"{err}" + (f": {detail[:80]}" if detail else "")


def capture_report(log_path) -> dict:
    """What happened in the screenshot stage, in words the chat can pass on."""
    try:
        lines = Path(log_path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    notes, live, card, login = [], None, None, None
    for l in lines:
        m = _CAP_SKIP.match(l.strip())
        if m:
            code, kind, err, detail = m.groups()
            what = "실제 화면" if kind == "live shot" else "요청·응답 카드"
            notes.append(f"{code} {what} 캡처 실패: {_reason_ko(kind, err, detail)}")
            continue
        m = _CAP_SUM.match(l.strip())
        if m:
            live, card = int(m.group(1)), int(m.group(2))
        if l.startswith("[capture] login FAILED"):
            login = "점검 계정 로그인 실패 (계정 정보 확인 필요)"
        elif l.startswith("[capture] login ok"):
            login = "점검 계정 로그인 성공"
    out = {"live": live, "card": card, "notes": notes[:10]}
    if login:
        out["login"] = login
    return out


def default_runner(argv, env, log_path, timeout):
    """Run cli.py; returns the exit code (124 on timeout)."""
    with open(log_path, "ab") as log:
        try:
            p = subprocess.run([sys.executable, str(HERE / "cli.py"), *argv], cwd=str(HERE), env=env,
                               stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            return p.returncode
        except subprocess.TimeoutExpired:
            log.write(f"\n[service] timed out after {timeout}s\n".encode())
            return 124


class JobManager:
    def __init__(self, root, store=None, runner=None, secrets_dir=None, workers=1,
                 timeout=None, task_lookup=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = store or storage.from_env()
        self.runner = runner or default_runner
        self.secrets_dir = Path(secrets_dir) if secrets_dir else None
        self.timeout = int(timeout or os.getenv("REPORT_JOB_TIMEOUT", "1800"))
        self.task_lookup = task_lookup
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)          # queue has work
        self._done = threading.Condition(self._lock)        # a job finished
        self.jobs = {}
        self._queue = []
        self._load()
        for _ in range(max(1, int(workers))):
            threading.Thread(target=self._worker, daemon=True).start()

    # ── persistence ──
    def _load(self):
        for jf in sorted(self.root.glob("*/job.json")):
            try:
                j = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if j.get("status") in ACTIVE:
                j.update(status="failed", error="서비스 재시작으로 중단되었습니다. 다시 요청해 주세요",
                         finished=_now())
                self._save(j)
            self.jobs[j["id"]] = j

    def _save(self, j):
        d = self.root / j["id"]
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / "job.json.tmp"
        tmp.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, d / "job.json")       # atomic rename over the previous state file

    # ── API ──
    def submit(self, body: dict) -> (dict, bool):
        req = parse_request(body, self.secrets_dir)
        task_name = None
        if self.task_lookup:
            info = self.task_lookup(req["task_id"])
            if info is False:
                raise RequestError(f"ARTEX에 {req['task_id']}번 태스크가 없습니다")
            task_name = (info or {}).get("name")
        with self._lock:
            for j in self.jobs.values():     # same request already in flight -> reuse it
                if j["status"] in ACTIVE and j["request"] == req:
                    return j, False
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            jid = f"{stamp}_task{req['task_id']}_{uuid.uuid4().hex[:6]}"
            j = {"id": jid, "status": "queued", "request": req, "task_name": task_name,
                 "created": _now(), "started": None, "finished": None, "error": None,
                 "result": None}
            self.jobs[jid] = j
            self._save(j)
            self._queue.append(jid)
            self._cv.notify()
        return j, True

    def get(self, jid):
        return self.jobs.get(jid)

    def recent(self, task_id=None, limit=5):
        js = [j for j in self.jobs.values() if task_id is None or j["request"]["task_id"] == task_id]
        return sorted(js, key=lambda j: j["created"], reverse=True)[:limit]

    def queue_position(self, jid):
        with self._lock:
            return self._queue.index(jid) + 1 if jid in self._queue else 0

    # ── worker ──
    def _worker(self):
        while True:
            with self._cv:
                while not self._queue:
                    self._cv.wait()
                jid = self._queue.pop(0)
                j = self.jobs[jid]
                j.update(status="running", started=_now())
                self._save(j)
            try:
                self._run(j)
            except Exception as e:                       # never kill the worker
                j.update(status="failed", error=f"{type(e).__name__}: {e}"[:500])
            with self._done:
                j["finished"] = _now()                   # 'finished' set => result is complete
                self._save(j)
                self._done.notify_all()

    def wait(self, jid, timeout) -> bool:
        """Block until the job has finished (True) or `timeout` seconds pass (False).
        Runs in the HTTP request's own thread, so other requests are not held up."""
        end = time.monotonic() + max(0.0, float(timeout))
        with self._done:
            while self.jobs[jid].get("finished") is None:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._done.wait(left)
        return True

    def _run(self, j):
        req = j["request"]
        d = self.root / j["id"]
        name = f"KPMG_report_task{req['task_id']}_{j['id'][:15]}_{req['mode']}_{req['lang']}"
        docx, fjson, shots = d / f"{name}.docx", d / "findings.json", d / "shots"
        argv = ["--artex-task", str(req["task_id"]), "--output", str(docx),
                "--findings-out", str(fjson), "--lang", req["lang"]]
        if req["mode"] == "direct":
            argv.append("--artex-direct")
        if req["capture"]:
            argv += ["--capture", "--shots-dir", str(shots)]
            if req["account"]:
                argv += ["--capture-auth", str(self.secrets_dir / f"{req['account']}.json")]
        env = dict(os.environ)
        if req["client"]:
            env["REPORT_CLIENT"] = req["client"]
        rc = self.runner(argv, env, d / "log.txt", self.timeout)
        if rc != 0 or not docx.is_file():
            j.update(status="failed", error=("시간 초과" if rc == 124 else f"보고서 생성 실패 (exit {rc})"),
                     log_tail=self.log_tail(j))
            return
        prefix = storage.key_prefix(req["task_id"], j["id"], req["group"])
        res = {"docx": self.store.put(docx, f"{prefix}/{docx.name}"), "docx_name": docx.name,
               "summary": summarize_findings(fjson), "storage": self.store.kind}
        if req["capture"]:
            res["capture"] = capture_report(d / "log.txt")
        if fjson.is_file():
            res["findings_json"] = self.store.put(fjson, f"{prefix}/findings.json")
        shot_refs = []
        if shots.is_dir():
            for f in sorted(shots.iterdir()):
                if f.is_file():
                    shot_refs.append(self.store.put(f, f"{prefix}/screenshots/{f.name}"))
        res["screenshots"] = {"count": len(shot_refs),
                              "location": (f"s3://{self.store.bucket}/{prefix}/screenshots/"
                                           if self.store.kind == "s3" else
                                           self.store.put(shots, "")["path"] if shot_refs else None)}
        j.update(status="done", result=res)

    def log_tail(self, j, n=15):
        try:
            lines = (self.root / j["id"] / "log.txt").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        return [l[:300] for l in lines[-n:]]

    # ── what the chat agent sees ──
    def view(self, j) -> dict:
        req = j["request"]
        v = {"job_id": j["id"], "status": j["status"], "task_id": req["task_id"],
             "task_name": j.get("task_name"), "options": {k: req[k] for k in ("lang", "mode", "capture", "account", "group")},
             "created": j["created"], "started": j["started"], "finished": j["finished"]}
        if j["status"] == "queued":
            v["queue_position"] = self.queue_position(j["id"])
            v["message"] = f"대기 중입니다(앞에 {v['queue_position'] - 1}건). 1~2분 뒤 상태를 다시 확인하세요."
        elif j["status"] == "running":
            v["message"] = ("보고서를 만드는 중입니다. 보통 3~10분 걸립니다"
                            + (" (스크린샷 포함이라 더 걸릴 수 있음)" if req["capture"] else "") + ". 1~2분 뒤 다시 확인하세요.")
        elif j["status"] == "failed":
            v["error"] = j.get("error")
            v["log_tail"] = j.get("log_tail") or self.log_tail(j)
            v["message"] = f"보고서 생성에 실패했습니다: {j.get('error')}"
        else:
            r = j["result"]
            s = r.get("summary") or {}
            v["summary"] = s
            v["screenshots"] = r.get("screenshots")
            risk = ", ".join(f"{k} {n}" for k, n in (s.get("by_risk") or {}).items())
            head = f"보고서 생성 완료: 취약점 {s.get('findings', '?')}건" + (f" ({risk})" if risk else "")
            cap = r.get("capture")
            if req["capture"]:
                v["capture"] = cap or {}
                n = s.get("screenshots_in_report", 0)
                head += f", 스크린샷 {n}장"
                if cap and cap.get("notes"):
                    head += " (일부 캡처 실패: " + "; ".join(cap["notes"][:3]) + ")"
                elif n == 0:
                    head += " (캡처할 화면이 없었음)"
            else:
                head += ", 스크린샷 미포함(요청에 따라 제외)"
            if r["docx"]["kind"] == "s3":
                url = self.store.link(r["docx"], r["docx_name"]) if self.store.kind == "s3" else None
                mins = getattr(self.store, "expires", 3600) // 60
                v.update(download_url=url, link_expires_minutes=mins,
                         s3_uri=f"s3://{r['docx']['bucket']}/{r['docx']['key']}")
                v["message"] = (f"{head}. 다운로드 링크는 {mins}분 동안 유효하며, 만료되면 이 job_id로 상태를 다시 조회하면 새 링크가 나옵니다.")
            else:
                v["server_path"] = r["docx"]["path"]
                v["message"] = (f"{head}. 아직 S3가 설정되지 않아 파일은 ARTEX 서버에 있습니다: {r['docx']['path']}")
        return v


def artex_task_lookup(task_id):
    """{'name':..} if the task exists, False if not, None if the DB can't be asked."""
    try:
        import psycopg2
        from ingest.artex import artex_db_params
        with psycopg2.connect(connect_timeout=5, **artex_db_params()) as conn:
            conn.set_session(readonly=True, autocommit=True)
            with conn.cursor() as cur:
                cur.execute("SELECT name, status FROM tasks WHERE id=%s", (int(task_id),))
                row = cur.fetchone()
        return {"name": row[0], "status": row[1]} if row else False
    except Exception as e:
        print(f"[service] task lookup skipped: {type(e).__name__}", file=sys.stderr)
        return None
