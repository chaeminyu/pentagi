"""capture tests. Plan validation runs anywhere; the browser test needs Playwright +
Chromium and is skipped when they are missing. It runs against a throwaway local
site (127.0.0.1) — never a real target."""
import io
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from capture import plan as P  # noqa: E402

SCOPE = {"127.0.0.1"}


def _finding(port=1):
    base = f"http://127.0.0.1:{port}"
    return {"code": "WEB-01", "title": "SQL Injection", "url": f"{base}/lab/login.jsp",
            "parameter": "username, password", "status": "로그인 우회",
            "evidence": [{"type": "termlog", "caption": "ARTEX 검증 PoC",
                          "excerpt": "POST /lab/login.jsp username=' OR '1'='1\n→ HTTP/1.1 302 \n"
                                     f"Location: {base}/lab/index.jsp"}]}


def test_plan_rejects_invented_and_out_of_scope():
    f = _finding()
    bad = {"live_url": "http://127.0.0.1:1/admin/secret.jsp",        # not in the finding
           "fields": ["username", "x); drop"], "card_evidence": 0,
           "card_marks": ["' OR '1'='1", "not in excerpt"]}
    p = P.validate(bad, f, SCOPE)
    assert p["live_url"] == f["url"] and p["fields"] == ["username"]
    assert p["card_marks"] == ["' OR '1'='1"]
    assert P.validate({"live_url": "http://evil.test/lab/login.jsp"}, dict(f, status="http://evil.test/lab/login.jsp"),
                      SCOPE)["live_url"] == f["url"]
    d = P.default_plan(f, SCOPE)
    assert d["fields"] == ["username", "password"] and d["card_evidence"] == 0
    assert any("OR" in m for m in d["card_marks"]) and any(m.startswith("HTTP/1.1 302") for m in d["card_marks"])


_SEEN = []
_OUTSIDE = [0]
_OUTSIDE_HITS = []


class _Outside(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        _OUTSIDE_HITS.append(self.path)
        self.send_response(200); self.end_headers(); self.wfile.write(b"outside")


class _Lab(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body="", headers=()):
        self.send_response(code)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        _SEEN.append(("GET", self.path))
        authed = "sid=ok" in (self.headers.get("Cookie") or "")
        if self.path.startswith("/lab/login.jsp"):
            return self._send(200, "<h2>JAVA LAB</h2><form method=post action=/lab/login.jsp>"
                                   "<input name=username><input type=password name=password>"
                                   "<button>로그인</button></form>")
        if self.path.startswith("/lab/index.jsp"):
            if not authed:
                return self._send(302, headers=[("Location", "/lab/login.jsp")])
            return self._send(200, "<div>MY ACCOUNT <b>test</b></div><p>Internal error: java.sql.SQLException</p>"
                                   + "<p>row</p>" * 200)
        if self.path.startswith("/lab/autopost.jsp"):   # page that tries to change state on load
            return self._send(200, "<form id=f method=post action=/lab/delete><input name=a value=1></form>"
                                   "<script>document.getElementById('f').submit()</script><p>autopost</p>")
        if self.path.startswith("/lab/away"):   # redirect to a host outside the scope
            return self._send(302, headers=[("Location", f"http://localhost:{_OUTSIDE[0]}/stolen")])
        return self._send(404, "nf")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        _SEEN.append(("POST", self.path, body))
        if self.path == "/lab/login.jsp" and "username=test" in body and "password=pw1" in body:
            return self._send(302, headers=[("Location", "/lab/index.jsp"), ("Set-Cookie", "sid=ok; Path=/")])
        return self._send(200, "<form><input type=password name=password></form>bad login")


def test_browser_end_to_end():
    try:
        from PIL import Image
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print("SKIP test_browser_end_to_end (playwright not installed)")
        return
    from capture import capture_findings
    other = ThreadingHTTPServer(("127.0.0.1", 0), _Outside)     # reached as "localhost" = off scope
    threading.Thread(target=other.serve_forever, daemon=True).start()
    _OUTSIDE[0] = other.server_address[1]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Lab)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        f1 = _finding(port)
        f2 = dict(_finding(port), code="WEB-02", title="에러 메시지 노출", url=f"{base}/lab/index.jsp",
                  parameter="", evidence=[{"type": "termlog", "excerpt": "java.sql.SQLException at line 3"}])
        f3 = dict(_finding(port), code="WEB-03", url=f"{base}/lab/autopost.jsp", evidence=[])
        f4 = dict(_finding(port), code="WEB-04", url=f"{base}/lab/away", evidence=[])
        doc = {"engagement": {"scope": [{"url_or_target": f"{base}/"}]}, "findings": [f1, f2, f3, f4]}
        logs = []
        out = capture_findings(doc, None, lang="ko", log=logs.append,
                               auth={"login_url": f"{base}/lab/login.jsp", "username": "test", "password": "pw1"})
        files = sorted(os.listdir(out))
        def _has(prefix, kind):  # filenames are numbered now: WEB-01_live1.jpg, WEB-01_card3.png
            return any(n.startswith(f"{prefix}_{kind}") for n in files)
        assert _has("WEB-01", "live") and _has("WEB-01", "card"), files
        assert _has("WEB-02", "live"), files         # protected page reached via the login session
        assert not _has("WEB-04", "live"), files     # redirect off-scope was blocked
        assert _OUTSIDE_HITS == [], _OUTSIDE_HITS     # ...before any request left for it
        for name in files:
            im = Image.open(os.path.join(out, name))
            assert im.width <= 1200, (name, im.size)
            assert os.path.getsize(os.path.join(out, name)) < 250_000, name
        # the only POST that reached the server is the test-account login
        posts = [s for s in _SEEN if s[0] == "POST"]
        assert [p[1] for p in posts] == ["/lab/login.jsp"], posts
        assert f1["evidence"][0]["type"] == "screenshot" and "_live" in f1["evidence"][0]["path"]
        assert any("login ok" in m for m in logs), logs
        print("   ", "; ".join(f"{n} {os.path.getsize(os.path.join(out, n)) // 1024}KB" for n in files))
        print("   ", [m for m in logs if "image(s)" in m][0])
    finally:
        srv.shutdown()
        other.shutdown()


class _Hang(BaseHTTPRequestHandler):
    """A target that accepts the connection but never answers in time (like an unreachable lab)."""
    def log_message(self, *a):
        pass

    def do_GET(self):
        import time
        time.sleep(6)
        try:
            self.send_response(200); self.end_headers(); self.wfile.write(b"late")
        except OSError:
            pass


def test_card_still_rendered_when_live_shot_times_out():
    """2026-12-01 regression: target timed out -> the card failed too ('card skipped: Error')
    because it was drawn in the tab still stuck navigating. Cards need no target at all."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print("    (skipped: playwright not installed)")
        return
    from capture.browser import Session
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Hang)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sess = Session({"127.0.0.1"}, nav_timeout_s=2, delay_s=0, log=lambda m: None)
    try:
        try:
            sess.live(f"http://127.0.0.1:{srv.server_address[1]}/lab/mypage.jsp")
            raise AssertionError("live shot should have timed out")
        except AssertionError:
            raise
        except Exception as e:
            assert "Timeout" in type(e).__name__ or "Timeout" in str(e), e
        data, ext = sess.card("WEB-01 test — 요청·응답 증빙", "GET /lab/mypage.jsp\n→ HTTP/1.1 200", [])
        assert ext in (".png", ".jpg") and len(data) > 1000, (ext, len(data))
    finally:
        sess.close()
        srv.shutdown()


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
