"""Ingest an ARTEX task into the same evidence bundle the PentAGI path produces.

ARTEX (Go + Postgres) differs from PentAGI in one important way: it already
stores *confirmed* findings (findings table: vulnclass/name/severity/summary/
evidence/report). So the bundle carries them as ``artex_findings`` — the
authoritative finding list — next to the usual evidence index (actions /
terminal) built from the ``activity`` table.

Two stages, like ingest/db.py:
  fetch_raw(conn, task_id) / load_export(path)  -> raw dict (scripts/artex_export.sql)
  normalize(raw)                                -> bundle

Plus ``direct_doc(bundle)``: a deterministic, no-LLM findings document that maps
every ARTEX finding 1:1 onto the KPMG schema (used as the offline mode and as
the backfill when the LLM output misses an ARTEX finding).

Access is strictly read-only (a read-only session; SELECT only).
"""

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import checklist as CL

HERE = Path(__file__).resolve().parent.parent
_EXPORT_SQL = HERE / "scripts" / "artex_export.sql"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

# ARTEX orchestration / bookkeeping tools — not actions against the target.
CONTROL_TOOLS = frozenset({
    "TodoWrite", "list_assets", "get_worker_trace", "node_detail", "add_intent",
    "insert_assets", "report_finding", "prove_goal", "search_all_worker_traces",
    "Skill", "list_untested_assets", "get_worker_output", "set_constraints",
    "list_findings", "add_task_scope", "set_goals", "graph_overview", "TaskOutput",
    "add_hint", "record_fact", "LS", "ToolSearch",
})
TERMINAL_TOOLS = frozenset({"Bash"})

# ARTEX severity -> KPMG risk level (the KPMG scale has no Critical).
RISK_MAP = {"critical": "High", "high": "High", "medium": "Medium", "low": "Low", "info": "Info", "": "Info"}

# vulnclass keyword -> checklist item. Used ONLY in the no-LLM direct mode; with an LLM
# the item is judged by synthesize/classify.py. First match wins.
_CLASS_MAP = [
    (("fixation",), "WEB.440"),
    (("expir", "logout", "timeout"), "WEB.430"),
    (("cookie", "session"), "WEB.410"),
    (("xxe",), "WEB.650"), (("xpath",), "WEB.640"), (("ldap",), "WEB.620"), (("ssi",), "WEB.630"),
    (("sql",), "WEB.610"), (("command", "rce", "remote code"), "WEB.510"),
    (("upload",), "WEB.530"), (("ssrf",), "WEB.540"), (("lfi", "rfi", "file inclusion"), "WEB.520"),
    (("enumeration", "login fail"), "WEB.120"),
    (("authentication bypass", "auth bypass", "unauthenticated", "missing auth"), "WEB.330"),
    (("password", "default cred", "weak cred"), "WEB.310"),
    (("brute", "rate limit"), "WEB.320"),
    (("idor", "direct object", "privilege", "authoriz", "access control"), "WEB.340"),
    (("csrf",), "WEB.360"), (("xss", "cross site script", "cross-site script"), "WEB.350"),
    (("admin",), "WEB.370"),
    (("traversal", "download"), "WEB.230"), (("listing",), "WEB.240"),
    (("cleartext", "plaintext", "http "), "WEB.210"), (("sensitive",), "WEB.220"),
    (("source", "config", ".git", "backup"), "WEB.250"),
    (("redirect", "forward"), "WEB.710"),
    (("error", "stack trace", "exception"), "WEB.140"),
    (("version", "banner", "fingerprint", "header"), "WEB.160"),
    (("comment",), "WEB.130"), (("default page",), "WEB.150"),
    (("disclosure", "misconfiguration", "information", "exposure"), "WEB.110"),
]

# Category-level standard guidance, used ONLY when ARTEX left the finding's
# detailed report empty (direct mode). Labelled as standard guidance in the doc.
_STD_GUIDE = {
    "ko": {
        "WEB100": ("시스템 내부 정보가 노출되어 공격자가 대상 환경을 파악하고 후속 공격을 정교화하는 데 악용될 수 있습니다.",
                   "오류 응답을 공통 오류 페이지로 일원화하고, 스택트레이스·내부 클래스명·서버 버전 등 내부 정보 노출을 차단하며, 보안 응답 헤더를 적용하십시오."),
        "WEB200": ("민감정보가 노출되어 개인정보 유출 및 2차 공격으로 이어질 수 있습니다.",
                   "민감정보는 응답에서 제거하거나 마스킹하고, 전송 구간 암호화와 디렉터리 접근 통제를 적용하십시오."),
        "WEB300": ("인가되지 않은 사용자가 기능·데이터에 접근하여 계정 탈취, 개인정보 유출, 권한 상승으로 이어질 수 있습니다.",
                   "모든 요청에 대해 서버 측에서 인증 여부와 객체 단위 권한을 검증하고, 계정 관련 기능(비밀번호 재설정·변경 등)에는 본인 확인 절차와 요청 횟수 제한을 적용하십시오."),
        "WEB400": ("세션이 탈취·재사용되어 공격자가 정상 사용자로 위장할 수 있으며 계정 탈취로 이어질 수 있습니다.",
                   "로그인 성공 시 세션 ID를 반드시 재발급하고, 세션 쿠키에 Secure·HttpOnly·SameSite 속성을 설정하며, 적절한 세션 만료 정책을 적용하십시오."),
        "WEB500": ("서버에서 임의 코드 실행 또는 내부망 접근이 가능해져 시스템 장악으로 이어질 수 있습니다.",
                   "업로드 파일의 확장자·MIME·저장 경로를 검증하고, 서버 측 요청 대상 주소를 허용 목록으로 제한하십시오."),
        "WEB600": ("입력값이 쿼리·파서에 그대로 반영되어 데이터 유출·변조가 발생할 수 있습니다.",
                   "파라미터화된 쿼리(Prepared Statement)를 사용하고, 입력값 검증 및 외부 엔티티 처리를 비활성화하십시오."),
        "WEB700": ("공격자가 정상 서비스를 경유한 피싱 등 2차 공격에 악용할 수 있습니다.",
                   "리다이렉트·포워드 대상은 허용 목록으로 제한하고 사용자 입력을 직접 사용하지 마십시오."),
    },
    "en": {
        "WEB100": ("Internal details are exposed, helping an attacker profile the environment and refine follow-up attacks.",
                   "Serve a generic error page, suppress stack traces, internal class names and server versions, and apply security response headers."),
        "WEB200": ("Sensitive data is exposed, which can lead to personal-data leakage and follow-up attacks.",
                   "Remove or mask sensitive values in responses, encrypt transport, and restrict directory access."),
        "WEB300": ("Unauthorised users can reach functions or data, leading to account takeover, data leakage or privilege escalation.",
                   "Enforce server-side authentication and object-level authorisation on every request; add identity verification and rate limiting to account functions (password reset/change)."),
        "WEB400": ("Sessions can be hijacked or reused so an attacker can impersonate a legitimate user.",
                   "Always issue a new session ID on login, set Secure/HttpOnly/SameSite on session cookies, and enforce session expiry."),
        "WEB500": ("Arbitrary code execution or internal network access on the server may be possible.",
                   "Validate upload extension/MIME/storage path and restrict server-side request targets to an allow-list."),
        "WEB600": ("Input reaches a query or parser unchanged, enabling data theft or tampering.",
                   "Use parameterised queries, validate input, and disable external entity resolution."),
        "WEB700": ("Attackers can abuse the legitimate service for phishing or other follow-up attacks.",
                   "Restrict redirect/forward targets to an allow-list; never use raw user input."),
    },
}
_STD_LABEL = {"ko": "[표준 권고] ", "en": "[Standard guidance] "}


def _guide(lang, key):
    g = _STD_GUIDE.get(lang, _STD_GUIDE["ko"])
    return g.get(key) or g["WEB700"]

_URL = re.compile(r"https?://[^\s`'\"<>)\]]+")
_STEP = re.compile(r"step_id[:\s=]*?(\d+)")
_PATH_TOKEN = re.compile(r"/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+")


# ---- stage 1: fetch -------------------------------------------------------

def fetch_raw(conn, task_id: int) -> dict:
    """Run scripts/artex_export.sql through psycopg2 (read-only session)."""
    sql = _EXPORT_SQL.read_text(encoding="utf-8").replace(":task_id", "%(task_id)s")
    sql = "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--"))
    conn.set_session(readonly=True, autocommit=True)
    with conn.cursor() as cur:
        cur.execute(sql, {"task_id": int(task_id)})
        (raw,) = cur.fetchone()
    return raw if isinstance(raw, dict) else json.loads(raw)


def artex_db_params() -> dict:
    return {
        "host": os.getenv("ARTEX_PGHOST", "127.0.0.1"),
        "port": int(os.getenv("ARTEX_PGPORT", "5432")),
        "user": os.getenv("ARTEX_PGUSER", "artex"),
        "password": os.getenv("ARTEX_PGPASSWORD", ""),
        "dbname": os.getenv("ARTEX_PGDATABASE", "artex"),
    }


def llm_profile(profile_id: int) -> dict:
    """OpenAI-compatible client config from ARTEX's llm_profiles (read-only).
    Lets the report run with the key ARTEX already holds, without copying it."""
    import psycopg2

    with psycopg2.connect(**artex_db_params()) as conn:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SELECT format, base_url, model, api_key FROM llm_profiles WHERE id=%s",
                        (profile_id,))
            row = cur.fetchone()
    if not row:
        raise RuntimeError(f"ARTEX llm_profiles id={profile_id} not found")
    fmt, base_url, model, api_key = row
    # "openai-responses" = same OpenAI key/model; we call it via chat completions
    if fmt not in ("openai", "openai-responses"):
        raise RuntimeError(f"ARTEX profile {profile_id} is format={fmt!r}; only OpenAI formats are supported")
    return {"base_url": base_url or "https://api.openai.com/v1", "api_key": api_key or "",
            "model": os.getenv("LLM_MODEL") or model,
            "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2"))}


def load_export(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---- stage 2: normalize ---------------------------------------------------

def _clean(text):
    if text is None:
        return ""
    return _ANSI.sub("", str(text)).replace("\r\n", "\n").replace("\r", "\n")


def _payload(node):
    p = node.get("payload")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except json.JSONDecodeError:
            p = {"summary": p}
    return p or {}


def _command(tool, detail):
    try:
        d = json.loads(detail) if detail else {}
    except (json.JSONDecodeError, TypeError):
        return _clean(detail)
    if not isinstance(d, dict):
        return _clean(detail)
    return _clean(d.get("command") or d.get("url") or d.get("file_path") or d.get("path")
                  or json.dumps(d, ensure_ascii=False))


def _pairs(activity):
    """tool_use rows paired with their tool_result (by tool_use_id)."""
    results = {}
    for a in activity:
        if a.get("kind") == "tool_result" and a.get("tool_use_id"):
            results[a["tool_use_id"]] = a
    for a in activity:
        if a.get("kind") == "tool_use":
            yield a, results.get(a.get("tool_use_id"))


def _node_label(n):
    """Short human label for an exploration node, from its payload."""
    p = _payload(n)
    txt = p.get("text") or p.get("summary") or p.get("name") or p.get("goal") or p.get("fact") or ""
    return _clean(str(txt))


def _exploration_graph(nodes, edges):
    """Compact goal→intent→fact→finding graph for the report diagram (item 7):
    the ARTEX 'Exploration path'. Nodes carry a short label + kind + state; edges
    keep src/dst/rel. Only nodes that appear are kept."""
    ids = {n["id"] for n in nodes if n.get("id") is not None}
    gnodes = [{"id": n["id"], "kind": n.get("kind"), "state": n.get("state"),
               "label": _node_label(n)} for n in nodes if n.get("id") is not None]
    gedges = [{"src": e.get("src_id"), "dst": e.get("dst_id"), "rel": e.get("rel")}
              for e in edges if e.get("src_id") in ids and e.get("dst_id") in ids]
    return {"nodes": gnodes, "edges": gedges}


def normalize(raw: dict) -> dict:
    task = raw.get("task") or {}
    nodes = raw.get("nodes") or []
    activity = raw.get("activity") or []

    # worker narration per intent node (last text = the worker's own wrap-up)
    last_text = {}
    for a in activity:
        if a.get("kind") == "text" and a.get("node_id") and (a.get("detail") or a.get("summary")):
            last_text[a["node_id"]] = _clean(a.get("detail") or a.get("summary"))

    subtasks = []
    for n in nodes:
        if n.get("kind") != "intent":
            continue
        p = _payload(n)
        summary = _clean(p.get("summary") or p.get("text") or "")
        subtasks.append({
            "id": n["id"], "title": summary[:160], "description": summary,
            "status": n.get("state"), "owner": n.get("owner"),
            "result": last_text.get(n["id"], ""),
        })

    actions, terminal = [], []
    for use, res in _pairs(activity):
        tool = use.get("tool") or ""
        if tool in CONTROL_TOOLS:
            continue
        output = _clean((res or {}).get("detail") or (res or {}).get("summary") or "")
        cmd = _command(tool, use.get("detail"))
        if tool in TERMINAL_TOOLS:
            terminal.append({
                "stdin_id": use["id"], "stdout_ids": [res["id"]] if res else [],
                "command": cmd, "output": output, "task_id": task.get("id"),
                "subtask_id": use.get("node_id"), "worker": use.get("worker"),
                "created_at": use.get("created_at"),
            })
        else:
            actions.append({
                "id": use["id"], "name": tool, "status": "failed" if (res or {}).get("is_error") else "finished",
                "task_id": task.get("id"), "subtask_id": use.get("node_id"),
                "intent": _clean(use.get("summary"))[:300], "command": cmd,
                "duration_seconds": None, "result": output, "worker": use.get("worker"),
                "created_at": use.get("created_at"),
            })

    # facts the agents recorded = the narrative "conclusions" of the run
    trail = []
    for n in nodes:
        if n.get("kind") == "fact":
            p = _payload(n)
            text = p.get("text") or p.get("fact") or p.get("summary") or p.get("goal") or json.dumps(p, ensure_ascii=False)
            trail.append({"id": n["id"], "initiator": n.get("origin"), "executor": "pentester",
                          "task": "fact", "result": _clean(text)})

    bundle = {
        "source": "artex",
        "flow_id": task.get("id"),
        "flow": {"title": task.get("name") or "", "status": task.get("status"),
                 "language": "Korean", "model": raw.get("llm_model")},
        "tasks": [{
            "id": task.get("id"), "status": task.get("status"), "title": task.get("name"),
            "input": _clean(f"{task.get('description') or ''}\n\nGOAL:\n{task.get('goal') or ''}"),
            "result": f"ARTEX confirmed findings: {len(raw.get('findings') or [])}",
            "subtasks": subtasks,
        }],
        "actions": actions,
        "terminal": terminal,
        "agent_trail": trail,
        "hitl_events": [],
        "scope_refusals": [],
        "screenshots": [],
        "artex": {
            "task": {k: task.get(k) for k in ("id", "name", "status", "company", "first_run_at",
                                              "completed_at", "created_at")},
            "assets": raw.get("assets") or [],
            "scope": raw.get("scope") or [],
            "graph": _exploration_graph(nodes, raw.get("edges") or []),
        },
    }
    bundle["artex_findings"] = _findings(raw, bundle)
    return bundle


def _ts(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def _evidence_refs(f, terminal, limit=3):
    """Activity ids that back an ARTEX finding: explicit step_id citations first,
    else the same worker's Bash runs shortly before the finding was recorded,
    ranked by overlap with the URL paths / tokens in its PoC."""
    text = f"{f.get('evidence') or ''}\n{f.get('report') or ''}"
    known = {t["stdin_id"] for t in terminal} | {i for t in terminal for i in t["stdout_ids"]}
    refs = []
    for s in _STEP.findall(text):
        s = int(s)
        if s in known and s not in refs:
            refs.append(s)
    if refs:
        return refs[:limit]

    created = _ts(f.get("created_at"))
    paths = {p.lower() for p in _PATH_TOKEN.findall(f.get("evidence") or "")}
    words = {w.lower() for w in re.findall(r"[A-Za-z_]{6,}", f.get("evidence") or "")}
    scored = []
    for t in terminal:
        if f.get("worker") and t.get("worker") != f.get("worker"):
            continue
        ts = _ts(t.get("created_at"))
        if created and ts and not (created - timedelta(minutes=45) <= ts <= created):
            continue
        hay = f"{t['command']}\n{t['output'][:4000]}".lower()
        score = 3 * sum(p in hay for p in paths) + sum(w in hay for w in words)
        if score and len(t["output"].strip()) >= 20:
            scored.append((score, t["stdin_id"]))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [i for _s, i in scored[:limit]]


def _findings(raw, bundle):
    out = []
    for f in raw.get("findings") or []:
        refs = _evidence_refs(f, bundle["terminal"])
        out.append({
            "id": f["id"], "node_id": f.get("node_id"), "vulnclass": f.get("vulnclass") or "",
            "name": f.get("name") or "", "severity": (f.get("severity") or "").lower(),
            "summary": _clean(f.get("summary")), "evidence": _clean(f.get("evidence")),
            "report": _clean(f.get("report")), "worker": f.get("worker"),
            "asset_ids": f.get("asset_ids") or [], "status": f.get("status"),
            "created_at": f.get("created_at"), "evidence_refs": refs,
            "traffic": [t for t in (raw.get("traffic") or []) if t.get("finding_id") == f["id"]],
        })
    return out


def build_bundle(task_id: int) -> dict:
    import psycopg2

    with psycopg2.connect(**artex_db_params()) as conn:
        return normalize(fetch_raw(conn, task_id))


def build_bundle_from_export(path: str) -> dict:
    return normalize(load_export(path))


# ---- deterministic findings doc (no LLM) ---------------------------------

def classify(vulnclass: str, name: str = ""):
    """Keyword guess of the checklist item (direct mode only). None = no match."""
    hay = f"{vulnclass} {name}".lower()
    for keys, item in _CLASS_MAP:
        # word-start match: "rce" must not hit "brute fo-rce", "header" still hits "headers"
        if any(re.search(r"\b" + re.escape(k), hay) for k in keys):
            return item
    return None


def _md_sections(md: str) -> dict:
    """'## heading' -> body text, markdown lightly flattened for docx paragraphs."""
    secs, cur = {}, None
    for line in (md or "").splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            cur = m.group(1)
            secs[cur] = []
        elif cur:
            secs[cur].append(line)
    return {k: _flatten("\n".join(v)) for k, v in secs.items()}


def _flatten(md: str) -> str:
    out = []
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("```") or re.fullmatch(r"-{3,}|\|?[\s:|-]+\|?", s or "x"):
            continue
        s = re.sub(r"^#+\s*", "", s)
        s = s.replace("**", "").replace("`", "")
        if s.startswith("|") and s.endswith("|"):
            s = " / ".join(c.strip() for c in s.strip("|").split("|") if c.strip())
        out.append(s)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _pick(secs: dict, *prefixes, limit=1800):
    for k, v in secs.items():
        if any(k.startswith(p) for p in prefixes) and v:
            return v if len(v) <= limit else v[:limit].rsplit("\n", 1)[0] + " …"
    return ""


def _service(url: str) -> str:
    m = re.match(r"https?://([^/]+)", url or "")
    return m.group(1) if m else ""


def _assets(bundle):
    """ARTEX assets -> schema assets[]: one row per service/host; endpoints
    are rolled up as a count on their host:port."""
    raw = bundle.get("artex", {}).get("assets", [])
    hosts = {}
    for a in raw:
        host = a.get("domain") or a.get("ip") or _service(a.get("url"))
        if not host:
            continue
        key = f"{host}:{a['port']}" if a.get("port") else host
        h = hosts.setdefault(key, {"host": key, "ports": set(), "ip": a.get("ip"), "ids": [],
                                   "endpoints": 0, "title": "", "tech": set(), "status": None})
        h["ids"].append(a["id"])
        if a.get("port"):
            h["ports"].add(int(a["port"]))
        if a.get("type") == "endpoint":
            h["endpoints"] += 1
        if a.get("page_title"):
            h["title"] = a["page_title"]
        h["tech"].update(a.get("technologies") or [])
        if a.get("status_code"):
            h["status"] = str(a["status_code"])
    assets, id_map = [], {}
    for i, key in enumerate(sorted(hosts), 1):
        h = hosts[key]
        notes = "; ".join(x for x in (
            h["title"], ", ".join(sorted(h["tech"])),
            f"endpoints: {h['endpoints']}" if h["endpoints"] else "") if x)
        asset = {"asset_id": f"A{i}", "host": key, "source": "ARTEX assets"}
        if h["ip"]:
            asset["ip"] = h["ip"]
        if h["ports"]:
            asset["open_ports"] = sorted(h["ports"])
        if h["status"]:
            asset["http_status"] = h["status"]
        if notes:
            asset["notes"] = notes
        assets.append(asset)
        for aid in h["ids"]:
            id_map[aid] = asset["asset_id"]
    return assets, id_map


def engagement(bundle, lang="ko"):
    t = bundle.get("artex", {}).get("task", {})
    title = t.get("name") or (bundle.get("flow") or {}).get("title") or "ARTEX"
    client = os.getenv("REPORT_CLIENT") or t.get("company") or title.split(" ")[0]
    eng = {
        "client": client,
        "project_code": os.getenv("REPORT_PROJECT_CODE") or "WEB",
        "project_title": title,
        "language": "Korean" if lang == "ko" else "English",
        "flow_ids": [bundle["flow_id"]] if bundle.get("flow_id") else [],
    }
    hosts = sorted({_service(u) for f in bundle.get("artex_findings", [])
                    for u in _URL.findall(f.get("summary", "") + " " + f.get("evidence", ""))} - {""})
    in_scope = {a.get("domain") for a in bundle.get("artex", {}).get("assets", []) if a.get("domain")}
    hosts = [h for h in hosts if h.split(":")[0] in in_scope] or hosts
    scope = [{"no": i, "type": "Web", "url_or_target": f"https://{h}/"} for i, h in enumerate(hosts, 1)]
    if scope:
        eng["scope"] = scope
    period = [x for x in (t.get("first_run_at") or t.get("created_at"), t.get("completed_at")) if x]
    if period:
        eng["timeline"] = [{"step": "ARTEX 자동 점검" if lang == "ko" else "ARTEX automated test",
                            "period": " ~ ".join(str(p)[:10] for p in period)}]
    return eng


_CD_PREFIX = re.compile(r"^\s*cd\s+\S+\s*(?:&&|;)\s*")
_HTML_NOISE = re.compile(r"^\s*<(?:meta|link|script|/script|style|/style|!--)[^>]*>.*$", re.I)


def tidy_command(cmd):
    """'cd /app/data/tasks/16/i111 && curl ...' -> 'curl ...' (worker dir is noise)."""
    return _CD_PREFIX.sub("", (cmd or "").strip())


def command_caption(cmd, lang="ko"):
    """Short caption for a terminal step: the command itself when it is one short line,
    otherwise 'Terminal output (<first URL>)' instead of a multi-line shell script."""
    c = tidy_command(cmd)
    if "\n" not in c and len(c) <= 100:
        return c
    label = "터미널 실행 결과" if lang == "ko" else "Terminal output"
    m = _URL.search(c)
    if m:
        url = m.group(0).rstrip(".,;'\")")
        return f"{label} ({url})"
    first = c.split("\n", 1)[0].strip()
    return f"{label} ({first[:80]}…)" if first else label


def tidy_output(text, max_lines=25, max_chars=1500, lang="ko"):
    """Terminal output for the report: HTTP status/headers kept, an HTML body reduced
    to its visible lines (no <head>, scripts, styles, meta/link tags), indentation and
    blank-line runs removed, then capped with an 'N lines omitted' note."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"<!doctype html|<html", text, re.I):
        text = re.sub(r"<head\b.*?</head>", "", text, flags=re.I | re.S)
        text = re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.I | re.S)
    lines, blank = [], False
    for ln in text.split("\n"):
        ln = ln.rstrip()
        if _HTML_NOISE.match(ln) or re.fullmatch(r"\s*<(?:!doctype html|/?html|/?head|/?body)[^>]*>\s*", ln, re.I):
            continue
        ln = ln.strip() if ln.lstrip().startswith("<") else ln
        if not ln:
            if not blank and lines:
                lines.append("")
            blank = True
            continue
        blank = False
        lines.append(ln)
    while lines and not lines[-1]:
        lines.pop()
    out, size = [], 0
    for ln in lines:
        if len(out) >= max_lines or size + len(ln) > max_chars:
            break
        out.append(ln)
        size += len(ln) + 1
    if len(out) < len(lines):
        rest = len(lines) - len(out)
        out.append(f"… ({rest}줄 생략)" if lang == "ko" else f"… ({rest} lines omitted)")
    return "\n".join(out)


def map_finding(f, bundle, code, asset_map, lang="ko"):
    """One ARTEX finding -> one schema finding (deterministic)."""
    item = CL.item(classify(f["vulnclass"], f["name"]))  # provisional; LLM re-judges (classify.py)
    guide = (item["division"].replace(".", "") if item else "WEB700")
    mitre, enr = CL.enrichment(item["code"]) if item else (None, {})
    secs = _md_sections(f["report"])
    urls = _URL.findall(f"{f['summary']}\n{f['evidence']}\n{f['report']}")
    scope = {a.get("domain") for a in bundle.get("artex", {}).get("assets", []) if a.get("domain")}
    urls = [u for u in urls if _service(u).split(":")[0] in scope] or urls  # skip attacker/3rd-party URLs
    url = urls[0].rstrip(".,") if urls else ""
    sev = f["severity"] or "info"
    by_id = {t["stdin_id"]: t for t in bundle.get("terminal", [])}

    poc = {"type": "termlog", "caption": "ARTEX PoC" if lang != "ko" else "ARTEX 검증 PoC",
           "excerpt": tidy_output(f["evidence"], max_lines=40, max_chars=2000, lang=lang)}
    if f["evidence_refs"]:
        poc["db_ref_id"] = f["evidence_refs"][0]
    evidence = [poc]
    for ref in f["evidence_refs"][1:]:
        t = by_id.get(ref)
        if t:
            evidence.append({"type": "termlog", "db_ref_id": ref, "caption": command_caption(t["command"], lang),
                             "excerpt": tidy_output(t["output"], lang=lang)})
    for tr in f.get("traffic", []):
        evidence.append({"type": "packet", "caption": f"{tr.get('method')} {tr.get('url')} -> {tr.get('status')}",
                         "excerpt": f"{tr.get('req_head', '')}\n\n{tr.get('resp_head', '')}"[:1500]})

    sev_note = (f"[ARTEX 원 심각도: {sev.capitalize()}] " if lang == "ko" else f"[ARTEX severity: {sev.capitalize()}] ") \
        if sev == "critical" else ""
    out = {
        "code": code,
        "title": f["name"] or f["vulnclass"] or "Unclassified",
        # no URL in the text -> the host of an ARTEX asset the finding is linked to
        "service": _service(url) or next(
            (f"{a['domain']}:{a['port']}" if a.get("port") else a["domain"]
             for a in bundle.get("artex", {}).get("assets", [])
             if a.get("id") in (f.get("asset_ids") or []) and a.get("domain")),
            (bundle.get("flow") or {}).get("title", "")),
        "type": "Web",
        "checklist_code": item["code"] if item else "",
        "division": CL.division_label(item["division"], lang) if item
            else CL.OUT_OF_CHECKLIST.get(lang, CL.OUT_OF_CHECKLIST["ko"]),
        "risk_level": RISK_MAP.get(sev, "Info"),
        "status": f["summary"],
        "description": sev_note + (_pick(secs, "개요", "Overview", "Summary") or f["summary"]),
        "business_impact": _pick(secs, "영향", "Impact")
            or _STD_LABEL.get(lang, "") + _guide(lang, guide)[0],
        "solution": _pick(secs, "수정 권고", "권고", "대응", "Remediation", "Recommendation")
            or _STD_LABEL.get(lang, "") + _guide(lang, guide)[1],
        "evidence": evidence,
        "mitre": mitre,
    }
    if url:
        out["url"] = url
    aff = sorted({asset_map[a] for a in f.get("asset_ids", []) if a in asset_map})
    if aff:
        out["affected_assets"] = aff
    if enr:
        out["enrichment"] = enr
    return {k: v for k, v in out.items() if v not in ("", None, [])}


def direct_doc(bundle, lang="ko") -> dict:
    eng = engagement(bundle, lang)
    assets, asset_map = _assets(bundle)
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    fs = sorted(bundle.get("artex_findings", []), key=lambda f: (order.get(f["severity"], 4), f["id"]))
    findings = [map_finding(f, bundle, f"{eng['project_code']}-{i:02d}", asset_map, lang)
                for i, f in enumerate(fs, 1)]
    doc = {"schema_version": "1.0", "engagement": eng, "assets": assets, "findings": findings,
           "exploration_graph": (bundle.get("artex") or {}).get("graph"),
           "_meta": {"mode": "artex-direct",
                     "artex_coverage": {fd["code"]: [f["id"]] for fd, f in zip(findings, fs)}}}
    # no LLM here: the keyword guess stands in for the checklist judgement
    from synthesize import classify as C
    decisions = {i: ((CL.item(fd["checklist_code"])["division"], fd["checklist_code"], "keyword")
                     if CL.item(fd.get("checklist_code")) else None) for i, fd in enumerate(findings)}
    return C.apply(doc, decisions, lang, log=lambda m: None)


def backfill(doc, bundle, lang="ko"):
    """Guarantee every ARTEX finding is represented: any ARTEX finding id not
    claimed by the LLM's coverage map is appended via the deterministic mapping."""
    cov = (doc.get("_meta") or {}).get("artex_coverage") or {}
    codes = {f.get("code") for f in doc.get("findings", [])}
    covered = {int(i) for code, ids in cov.items() if code in codes for i in (ids or [])
               if str(i).isdigit()}
    missing = [f for f in bundle.get("artex_findings", []) if f["id"] not in covered]
    if not missing:
        return doc, []
    _assets_list, asset_map = _assets(bundle)
    prefix = (doc.get("engagement") or {}).get("project_code") or engagement(bundle, lang)["project_code"]
    n = len(doc.get("findings", []))
    for k, f in enumerate(missing, 1):
        code = f"{prefix}-{n + k:02d}"
        doc.setdefault("findings", []).append(map_finding(f, bundle, code, asset_map, lang))
        cov[code] = [f["id"]]
    doc.setdefault("_meta", {})["artex_coverage"] = cov
    return doc, [f["id"] for f in missing]
