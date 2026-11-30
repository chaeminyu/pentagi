"""One headless Chromium for the whole capture stage.

Safety (enforced per request, not trusted to the plan):
  - top-level navigations only to in-scope hosts;
  - only GET/HEAD leave the browser, except while the test-account login runs
    (then POST to in-scope hosts is allowed for that one form submit);
  - service workers blocked, downloads refused, every wait bounded.
"""

import html
import io
import time
from urllib.parse import urljoin, urlsplit

from PIL import Image

VIEWPORT = {"width": 1280, "height": 800}
MAX_WIDTH = 1200          # report figure is 15 cm wide; more pixels add only bytes
JPEG_QUALITY = 75

_HIGHLIGHT_JS = """
([fields, texts]) => {
  const box = el => { el.style.outline = '3px solid #e00000'; el.style.outlineOffset = '2px'; };
  const hit = [];
  for (const n of fields) {
    for (const el of document.querySelectorAll(`[name="${CSS.escape(n)}"], #${CSS.escape(n)}`)) {
      box(el); hit.push(el);
    }
  }
  for (const t of texts) {
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = w.nextNode())) {
      const i = node.nodeValue.indexOf(t);
      if (i < 0 || !node.parentElement || node.parentElement.closest('script,style')) continue;
      const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + t.length);
      const s = document.createElement('span');
      s.style.outline = '3px solid #e00000'; s.style.outlineOffset = '1px';
      r.surroundContents(s); hit.push(s); break;
    }
  }
  if (hit.length) hit[0].scrollIntoView({block: 'center'});
  return hit.length;
}
"""


def _trim(im, pad=24, min_w=640, min_h=240):
    """Cut the empty page background around the content (sparse pages are mostly
    white), keep a margin, then frame it with a thin grey border."""
    from PIL import ImageChops, ImageOps
    bg = Image.new("RGB", im.size, im.getpixel((im.width - 1, im.height - 1)))
    box = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox()
    if box:
        l, t, r, b = box
        r = max(r + pad, l + min_w)
        b = max(b + pad, t + min_h)
        im = im.crop((max(l - pad, 0), max(t - pad, 0), min(r, im.width), min(b, im.height)))
    return ImageOps.expand(im, border=1, fill=(154, 164, 178))


def compress(png_bytes, kind):
    """kind='live' -> JPEG q75; 'card' -> palette PNG (text stays crisp). Width <= 1200."""
    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    if kind == "live":
        im = _trim(im)
    if im.width > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    if kind == "live":
        im.convert("RGB").save(buf, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        return buf.getvalue(), ".jpg"
    im.convert("RGB").quantize(colors=64).save(buf, "PNG", optimize=True)
    return buf.getvalue(), ".png"


def _card_html(title, excerpt, marks, max_lines=48):
    lines = (excerpt or "").splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"… ({len(lines) - max_lines} lines omitted)"]
    body = html.escape("\n".join(lines))
    for m in sorted({html.escape(m) for m in marks if m}, key=len, reverse=True):
        body = body.replace(m, f"<mark>{m}</mark>")
    return f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;background:#fff;font-family:'Malgun Gothic','Noto Sans KR',sans-serif}}
#card{{width:1100px;border:1px solid #9aa4b2}}
.h{{background:#00338d;color:#fff;font-size:15px;padding:8px 12px}}
pre{{margin:0;padding:12px 14px;font:13px/1.45 Consolas,'DejaVu Sans Mono',monospace;
white-space:pre-wrap;word-break:break-all;color:#1d2433;background:#f6f8fa}}
mark{{background:#ffe08a;outline:2px solid #e00000;color:#000}}</style>
<div id="card"><div class="h">{html.escape(title)}</div><pre>{body}</pre></div>"""


import os as _os

_MERMAID_JS = None
_VENDOR = _os.path.join(_os.path.dirname(__file__), "vendor", "mermaid.min.js")


def _mermaid_js():
    global _MERMAID_JS
    if _MERMAID_JS is None:
        with open(_VENDOR, encoding="utf-8") as fh:
            _MERMAID_JS = fh.read()
    return _MERMAID_JS


def _diagram_html(mermaid_src, title=""):
    cap = f'<div class="t">{html.escape(title)}</div>' if title else ""
    return f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;background:#fff;font-family:'Malgun Gothic','Noto Sans KR',sans-serif}}
#wrap{{display:inline-block;padding:16px;background:#fff}}
.t{{font-size:15px;color:#00338d;font-weight:700;margin:0 0 10px 2px}}
#d svg{{max-width:1600px;height:auto}}</style>
<div id="wrap">{cap}<div id="d" class="mermaid">{html.escape(mermaid_src)}</div></div>
<script>{_mermaid_js()}</script>
<script>mermaid.initialize({{startOnLoad:true,securityLevel:'loose',flowchart:{{useMaxWidth:false,htmlLabels:true}}}});</script>"""


class Session:
    def __init__(self, scope_hosts, nav_timeout_s=20, delay_s=0.7, log=print):
        from playwright.sync_api import sync_playwright
        self.scope = {h.lower() for h in scope_hosts}
        self.timeout = nav_timeout_s * 1000
        self.delay = delay_s
        self.log = log
        self._login_phase = False
        self._last = 0.0
        self.page = None
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(args=["--disable-dev-shm-usage", "--no-sandbox"])
        self.ctx = self._browser.new_context(viewport=VIEWPORT, ignore_https_errors=True,
                                             service_workers="block", accept_downloads=False,
                                             locale="ko-KR")
        self.ctx.set_default_timeout(self.timeout)
        self.ctx.route("**/*", self._guard)
        self.page = self.ctx.new_page()
        self.blocked = []

    # ---- safety ---------------------------------------------------------
    def in_scope(self, url):
        return (urlsplit(url).hostname or "").lower() in self.scope

    def _guard(self, route):
        req = route.request
        top = req.is_navigation_request() and req.frame == self.page.main_frame if self.page else False
        method_ok = req.method in ("GET", "HEAD") or (self._login_phase and self.in_scope(req.url))
        if (top and not self.in_scope(req.url)) or not method_ok:
            self.blocked.append(f"{req.method} {req.url[:120]}")
            return route.abort()
        if req.is_navigation_request():
            # the browser follows redirects without consulting the router, so fetch
            # this hop ourselves and vet the Location before handing it back
            try:
                resp = route.fetch(max_redirects=0)
            except Exception:
                return route.abort()
            loc = resp.headers.get("location")
            if 300 <= resp.status < 400 and loc and not self.in_scope(urljoin(req.url, loc)):
                self.blocked.append(f"redirect {req.url[:80]} -> {loc[:80]}")
                return route.abort()
            return route.fulfill(response=resp)
        return route.continue_()

    def _pace(self):
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def _goto(self, url):
        self._pace()
        self.page.goto(url, wait_until="domcontentloaded", timeout=self.timeout)
        try:
            self.page.wait_for_load_state("networkidle", timeout=min(self.timeout, 5000))
        except Exception:  # busy pages: domcontentloaded is enough for a screenshot
            pass

    # ---- login ------------------------------------------------------------
    def login(self, auth):
        """auth: {login_url, username, password, [username_field, password_field,
        submit, success_url_contains]} -> True when the login looks successful."""
        url = auth["login_url"]
        if not self.in_scope(url):
            raise ValueError("login_url is not in scope")
        self._goto(url)
        p = self.page
        pw = p.locator(auth.get("password_field") or "input[type=password]").first
        if auth.get("username_field"):
            user = p.locator(auth["username_field"]).first
        else:  # the visible text/email input in the same form, before the password field
            user = pw.locator("xpath=(preceding::input[not(@type='hidden') and not(@type='password')"
                              " and not(@type='checkbox') and not(@type='submit')])[last()]")
        user.fill(auth["username"])
        pw.fill(auth["password"])
        self._login_phase = True
        try:
            self._pace()
            with p.expect_navigation(timeout=self.timeout, wait_until="domcontentloaded"):
                if auth.get("submit"):
                    p.locator(auth["submit"]).first.click()
                else:
                    pw.press("Enter")
        finally:
            self._login_phase = False
        want = auth.get("success_url_contains")
        ok = (want in p.url) if want else (p.locator("input[type=password]").count() == 0)
        self.log(f"[capture] login {'ok' if ok else 'FAILED'} -> {urlsplit(p.url).path}")
        return ok

    # ---- shots ------------------------------------------------------------
    def live(self, url, fields=(), texts=()):
        if not self.in_scope(url):
            raise ValueError("url not in scope")
        self._goto(url)
        if not self.in_scope(self.page.url):   # backstop: never photograph a foreign page
            raise ValueError("page left scope" if not self.page.url.startswith("chrome-error")
                             else "page navigated into a blocked request (e.g. auto-submitted form)")
        n = self.page.evaluate(_HIGHLIGHT_JS, [list(fields), list(texts)])
        return compress(self.page.screenshot(type="png"), "live"), n

    def card(self, title, excerpt, marks):
        """Request/response card rendered locally (no network)."""
        self.page.set_content(_card_html(title, excerpt, marks), wait_until="load")
        png = self.page.locator("#card").screenshot(type="png")
        return compress(png, "card")

    def diagram(self, mermaid_src, title=""):
        """Render a Mermaid flowchart to PNG locally (vendored mermaid.js, no network)."""
        self.page.set_content(_diagram_html(mermaid_src, title), wait_until="load")
        self.page.wait_for_selector("#d svg", timeout=15000)
        self.page.wait_for_timeout(200)
        png = self.page.locator("#wrap").screenshot(type="png")
        return compress(png, "card")

    def close(self):
        for fn in (self.ctx.close, self._browser.close, self._pw.stop):
            try:
                fn()
            except Exception:
                pass
