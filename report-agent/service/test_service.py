"""report API tests — offline: a fake cli runner, a fake S3 client, a local HTTP server.

    python -m service.test_service
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from service import storage  # noqa: E402
from service.jobs import JobManager, RequestError, parse_request  # noqa: E402
from service.server import make_handler  # noqa: E402

FINDINGS = {"findings": [
    {"code": "WEB-01", "risk_level": "High", "evidence": [{"type": "screenshot", "path": "x"}]},
    {"code": "WEB-02", "risk_level": "High", "evidence": []},
    {"code": "WEB-03", "risk_level": "Low", "evidence": [{"type": "screenshot", "path": "y"}]}]}


def fake_runner(calls=None, rc=0, gate=None):
    def run(argv, env, log_path, timeout):
        if calls is not None:
            calls.append((list(argv), env.get("REPORT_CLIENT")))
        if gate is not None:
            gate.wait(5)
        a = dict(zip(argv[::1], argv[1::1]))
        Path(log_path).write_text("[artex] loaded task\n[render] ok\n", encoding="utf-8")
        if rc:
            return rc
        Path(a["--output"]).write_bytes(b"PK fake docx")
        Path(a["--findings-out"]).write_text(json.dumps(FINDINGS), encoding="utf-8")
        if "--shots-dir" in a:
            Path(a["--shots-dir"]).mkdir(parents=True, exist_ok=True)
            for n in ("WEB-01_live.jpg", "WEB-03_card.png"):
                (Path(a["--shots-dir"]) / n).write_bytes(b"img")
        return 0
    return run


class FakeS3:
    def __init__(self):
        self.calls = []

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.calls.append(("upload", bucket, key, ExtraArgs.get("ContentType")))

    def generate_presigned_url(self, op, Params=None, ExpiresIn=None):
        self.calls.append(("presign", op, Params["Key"], ExpiresIn))
        return f"https://{Params['Bucket']}.s3.amazonaws.com/{Params['Key']}?sig=1"


def wait_done(mgr, jid, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if mgr.get(jid)["status"] not in ("queued", "running"):
            return mgr.get(jid)
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_parse_request_defaults_and_placeholders():
    r = parse_request({"task_id": "19", "lang": "{lang}", "capture": "{capture}", "mode": ""})
    assert r == {"task_id": 19, "lang": "ko", "mode": "llm", "capture": True, "account": None,
                 "group": "00", "client": None}, r          # screenshots are on by default
    assert parse_request({"task_id": 1, "capture": "false"})["capture"] is False
    os.environ["REPORT_CAPTURE_DEFAULT"] = "0"
    try:
        assert parse_request({"task_id": 1})["capture"] is False
    finally:
        del os.environ["REPORT_CAPTURE_DEFAULT"]
    assert parse_request({"task_id": 3, "capture": "true", "lang": "EN"})["capture"] is True
    for bad in ({}, {"task_id": "abc"}, {"task_id": 0}, {"task_id": 1, "lang": "jp"},
                {"task_id": 1, "mode": "fast"}, {"task_id": 1, "capture": "maybe"},
                {"task_id": 1, "group": "../etc"}, {"task_id": 1, "account": "../x"}):
        try:
            parse_request(bad)
            raise AssertionError(f"accepted {bad}")
        except RequestError:
            pass


def test_account_must_exist_in_secrets_dir():
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "lab.json").write_text("{}")
        assert parse_request({"task_id": 1, "account": "lab"}, Path(d))["account"] == "lab"
        try:
            parse_request({"task_id": 1, "account": "other"}, Path(d))
            raise AssertionError("unknown account accepted")
        except RequestError as e:
            assert "등록" in str(e)


def test_key_layout():
    assert storage.key_prefix(19, "20261130_101010_task19_ab12cd", "00") == "00/task-19/report/20261130_101010_task19_ab12cd"
    os.environ["REPORT_S3_PREFIX"] = "results/"
    try:
        assert storage.key_prefix(7, "j1", "A01") == "results/A01/task-7/report/j1"
        os.environ["REPORT_S3_KEY_TEMPLATE"] = "{prefix}/task_{task_id}/kpmg-report/{job_id}"
        assert storage.key_prefix(7, "j1", "00") == "results/task_7/kpmg-report/j1"
        os.environ["REPORT_S3_KEY_TEMPLATE"] = "{prefix}/../{job_id}"
        try:
            storage.key_prefix(7, "j1", "00")
            raise AssertionError("'..' template accepted")
        except ValueError:
            pass
    finally:
        os.environ.pop("REPORT_S3_PREFIX", None)
        os.environ.pop("REPORT_S3_KEY_TEMPLATE", None)


def test_local_job_keeps_screenshots_and_maps_host_path():
    with tempfile.TemporaryDirectory() as d:
        calls = []
        store = storage.LocalStore(host_root="/home/ubuntu/report-agent/out", container_root=d)
        mgr = JobManager(d, store=store, runner=fake_runner(calls))
        j, new = mgr.submit({"task_id": 19, "capture": True, "client": "ACME"})
        assert new and j["status"] == "queued"
        j = wait_done(mgr, j["id"])
        assert j["status"] == "done", j
        argv, client = calls[0]
        assert "--capture" in argv and "--shots-dir" in argv and "--artex-direct" not in argv and client == "ACME"
        shots = Path(d) / j["id"] / "shots"
        assert sorted(p.name for p in shots.iterdir()) == ["WEB-01_live.jpg", "WEB-03_card.png"]  # kept
        v = mgr.view(j)
        assert v["server_path"].startswith("/home/ubuntu/report-agent/out/") and v["server_path"].endswith(".docx")
        assert v["summary"] == {"findings": 3, "by_risk": {"High": 2, "Low": 1}, "screenshots_in_report": 2}
        assert "S3" in v["message"] and v["screenshots"]["count"] == 2


def test_s3_job_uploads_under_group_task_prefix_and_never_deletes():
    with tempfile.TemporaryDirectory() as d:
        s3 = FakeS3()
        store = storage.S3Store("kpmg-reports", client=s3, expires=1800)
        mgr = JobManager(d, store=store, runner=fake_runner())
        j, _ = mgr.submit({"task_id": 19, "capture": True, "group": "00", "mode": "direct", "lang": "en"})
        j = wait_done(mgr, j["id"])
        keys = [c[2] for c in s3.calls if c[0] == "upload"]
        base = f"00/task-19/report/{j['id']}/"
        assert all(k.startswith(base) for k in keys), keys
        assert any(k.endswith("_direct_en.docx") for k in keys)
        assert base + "findings.json" in keys and base + "screenshots/WEB-01_live.jpg" in keys
        docx_ct = [c[3] for c in s3.calls if c[0] == "upload" and c[2].endswith(".docx")][0]
        assert docx_ct.startswith("application/vnd.openxmlformats")
        v1 = mgr.view(j)
        v2 = mgr.view(j)                                  # every status call presigns afresh
        assert v1["download_url"].startswith("https://kpmg-reports.s3.amazonaws.com/" + base)
        assert v1["link_expires_minutes"] == 30
        assert sum(1 for c in s3.calls if c[0] == "presign") == 2
        assert {c[0] for c in s3.calls} == {"upload", "presign"}   # no delete/overwrite calls exist


def test_duplicate_request_reuses_running_job():
    with tempfile.TemporaryDirectory() as d:
        gate = threading.Event()
        mgr = JobManager(d, store=storage.LocalStore(), runner=fake_runner(gate=gate))
        a, new_a = mgr.submit({"task_id": 5})
        b, new_b = mgr.submit({"task_id": "5", "lang": "ko"})
        c, new_c = mgr.submit({"task_id": 5, "lang": "en"})
        assert new_a and not new_b and new_c and a["id"] == b["id"] != c["id"]
        gate.set()
        wait_done(mgr, a["id"]); wait_done(mgr, c["id"])


def test_failure_reports_log_tail_and_restart_marks_interrupted():
    with tempfile.TemporaryDirectory() as d:
        mgr = JobManager(d, store=storage.LocalStore(), runner=fake_runner(rc=2))
        j, _ = mgr.submit({"task_id": 8})
        j = wait_done(mgr, j["id"])
        v = mgr.view(j)
        assert v["status"] == "failed" and "exit 2" in v["error"] and v["log_tail"][-1] == "[render] ok"
        # a job left "running" by a crashed process is failed on restart, not lost or re-run
        jd = Path(d) / "20261130_000000_task9_zzzzzz"
        jd.mkdir()
        (jd / "job.json").write_text(json.dumps({"id": jd.name, "status": "running", "created": "x",
                                                 "request": {"task_id": 9}}), encoding="utf-8")
        mgr2 = JobManager(d, store=storage.LocalStore(), runner=fake_runner())
        assert mgr2.get(jd.name)["status"] == "failed" and "재시작" in mgr2.get(jd.name)["error"]


def test_unknown_task_rejected_by_lookup():
    with tempfile.TemporaryDirectory() as d:
        mgr = JobManager(d, store=storage.LocalStore(), runner=fake_runner(),
                         task_lookup=lambda t: {"name": "VW 점검"} if t == 19 else False)
        j, _ = mgr.submit({"task_id": 19})
        assert j["task_name"] == "VW 점검"
        try:
            mgr.submit({"task_id": 20})
            raise AssertionError("missing task accepted")
        except RequestError as e:
            assert "20번" in str(e)
        wait_done(mgr, j["id"])


def _req(url, method="GET", body=None, token="t0k"):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    if token:
        r.add_header("X-Report-Token", token)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_api_end_to_end():
    with tempfile.TemporaryDirectory() as d:
        mgr = JobManager(d, store=storage.LocalStore(), runner=fake_runner())
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(mgr, "t0k"))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            assert _req(base + "/health", token=None)[0] == 200
            assert _req(base + "/reports/x", token=None)[0] == 401
            assert _req(base + "/reports", "POST", {"task_id": 1}, token="wrong")[0] == 401
            code, v = _req(base + "/reports", "POST", {"task_id": "abc"})
            assert code == 400 and "task_id" in v["error"]
            code, v = _req(base + "/reports", "POST", {"task_id": 19, "lang": "{lang}", "capture": "false"})
            assert code == 202 and v["status"] in ("queued", "running") and v["options"]["lang"] == "ko"
            wait_done(mgr, v["job_id"])
            code, v = _req(base + "/reports/" + v["job_id"])
            assert code == 200 and v["status"] == "done" and v["summary"]["findings"] == 3
            code, lst = _req(base + "/reports?task_id=19")
            assert code == 200 and lst["jobs"][0]["job_id"] == v["job_id"]
            assert _req(base + "/reports/nope")[0] == 404
        finally:
            srv.shutdown()


def test_capture_failures_are_explained_to_the_chat():
    """2026-12-01: '스크린샷 0장' came back with no reason; the agent guessed 'no account'.
    The real cause (target timed out) must reach the chat."""
    log_lines = ("[capture] WEB-01 live shot skipped: TimeoutError: Page.goto: Timeout 20000ms exceeded.\n"
                 "[capture] WEB-01 card skipped: Error\n"
                 "[capture] 0 live + 0 card image(s), 0 KB total, live failures 1, blocked requests 0, 22s\n")

    def runner(argv, env, log_path, timeout):
        rc = fake_runner()(argv, env, log_path, timeout)
        Path(log_path).write_text(log_lines, encoding="utf-8")
        return rc
    with tempfile.TemporaryDirectory() as d:
        mgr = JobManager(d, store=storage.LocalStore(), runner=runner)
        j, _ = mgr.submit({"task_id": 31, "lang": "en"})            # capture by default
        v = mgr.view(wait_done(mgr, j["id"]))
        assert v["capture"]["live"] == 0 and v["capture"]["card"] == 0
        assert "20초 안에 응답하지 않음" in v["capture"]["notes"][0], v["capture"]
        assert "일부 캡처 실패" in v["message"] and "대상 페이지" in v["message"], v["message"]
        j2, _ = mgr.submit({"task_id": 31, "capture": "false"})
        v2 = mgr.view(wait_done(mgr, j2["id"]))
        assert "capture" not in v2 and "스크린샷 미포함" in v2["message"]


def _serve(mgr):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(mgr, "t0k"))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_wait_seconds_parsing():
    from service.server import wait_seconds
    assert wait_seconds("wait=600", {}) == 600
    assert wait_seconds("wait=9999", {}) == 600          # capped
    assert wait_seconds("", {"wait": "30"}) == 30         # body works too
    assert wait_seconds("", {"wait": "{wait}"}) == 0      # ARTEX placeholder left in = no wait
    assert wait_seconds("wait=-5", {}) == 0 and wait_seconds("", {}) == 0


def test_post_wait_blocks_until_done_and_returns_link():
    with tempfile.TemporaryDirectory() as d:
        gate = threading.Event()
        s3 = FakeS3()
        mgr = JobManager(d, store=storage.S3Store("kpmg-reports", client=s3), runner=fake_runner(gate=gate))
        srv, base = _serve(mgr)
        try:
            threading.Timer(0.4, gate.set).start()
            t0 = time.monotonic()
            code, v = _req(base + "/reports?wait=10", "POST", {"task_id": 19, "lang": "{lang}"})
            took = time.monotonic() - t0
            assert code == 200 and v["status"] == "done", (code, v)
            assert took >= 0.35, took                          # it really waited for the job
            assert v["download_url"].startswith("https://kpmg-reports.s3.amazonaws.com/")
            assert v["summary"]["findings"] == 3 and "보고서 생성 완료" in v["message"]
        finally:
            srv.shutdown()


def test_post_wait_timeout_returns_running_and_duplicate_waits_same_job():
    with tempfile.TemporaryDirectory() as d:
        gate = threading.Event()
        mgr = JobManager(d, store=storage.LocalStore(), runner=fake_runner(gate=gate))
        srv, base = _serve(mgr)
        try:
            code, v = _req(base + "/reports", "POST", {"task_id": 31, "wait": "1"})
            assert code == 202 and v["status"] == "running", (code, v)
            jid = v["job_id"]
            assert "보고서 완성본" in v["message"] and jid in v["message"] and "1초" in v["message"]
            # the same request again with wait: no new job, it waits on the running one
            threading.Timer(0.3, gate.set).start()
            code, v2 = _req(base + "/reports?wait=10", "POST", {"task_id": "31"})
            assert code == 200 and v2["job_id"] == jid and v2["status"] == "done", (code, v2)
            assert len(mgr.recent(31)) == 1
            # the fallback status tool still works afterwards
            code, v3 = _req(base + "/reports/" + jid)
            assert code == 200 and v3["status"] == "done"
        finally:
            gate.set()
            srv.shutdown()


def test_cli_keeps_screenshots_after_render():
    """cli.py must not delete the screenshot dir after the docx is written."""
    import cli
    here = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "r.docx"

        def fake_capture(args, data):
            p = cli.shots_dir_for(args)
            p.mkdir(parents=True, exist_ok=True)
            (p / "WEB-01_live.jpg").write_bytes(b"img")
            return str(p)

        orig = cli._capture
        cli._capture = fake_capture
        try:
            cli.main(["--input", str(here / "fixtures" / "sample_findings.json"), "--output", str(out),
                      "--capture", "--no-validate"])
        finally:
            cli._capture = orig
        assert out.is_file()
        assert (Path(d) / "r_shots" / "WEB-01_live.jpg").is_file()


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            import traceback; traceback.print_exc()
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
