"""Ingest a PentAGI flow from the Postgres DB into a normalized evidence bundle.

Two stages, kept separate so the normalization is unit-testable without a DB:
  fetch_raw(conn, flow_id) -> raw row lists
  normalize(raw)           -> bundle (actions filtered, terminal paired, ANSI stripped)

The bundle is the input the synthesis (LLM) stage turns into findings.
It is NOT the findings schema; it is the raw-but-structured evidence.

CLI:
    PGPASSWORD=... python -m ingest.db --flow-id 3 --out data/bundle_flow3.json
"""

import argparse
import json
import re
from pathlib import Path

from config import CONTROL_TOOLS, HITL_TOOLS, db_params

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

_TABLES = ("flows", "tasks", "subtasks", "toolcalls", "termlogs", "agentlogs", "screenshots")


def _clean(text):
    """Strip ANSI escapes and normalize CR/CRLF to LF."""
    if text is None:
        return ""
    return _ANSI.sub("", str(text)).replace("\r\n", "\n").replace("\r", "\n")


def _loads(args):
    if isinstance(args, (dict, list)):
        return args
    try:
        return json.loads(args) if args else {}
    except (json.JSONDecodeError, TypeError):
        return {}


# ---- stage 1: fetch -------------------------------------------------------

def fetch_raw(conn, flow_id: int) -> dict:
    import psycopg2.extras

    raw = {}
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            "SELECT id, status, title, language, model FROM flows WHERE id=%s", (flow_id,)
        )
        raw["flow"] = cur.fetchone()
        cur.execute(
            "SELECT id, status, title, input, result FROM tasks WHERE flow_id=%s ORDER BY id",
            (flow_id,),
        )
        raw["tasks"] = cur.fetchall()
        cur.execute(
            "SELECT id, status, title, description, result, task_id, context "
            "FROM subtasks WHERE task_id IN (SELECT id FROM tasks WHERE flow_id=%s) ORDER BY id",
            (flow_id,),
        )
        raw["subtasks"] = cur.fetchall()
        cur.execute(
            "SELECT id, name, status, args, result, task_id, subtask_id, duration_seconds, created_at "
            "FROM toolcalls WHERE flow_id=%s ORDER BY id",
            (flow_id,),
        )
        raw["toolcalls"] = cur.fetchall()
        cur.execute(
            "SELECT id, type, text, task_id, subtask_id, created_at "
            "FROM termlogs WHERE flow_id=%s ORDER BY id",
            (flow_id,),
        )
        raw["termlogs"] = cur.fetchall()
        cur.execute(
            "SELECT id, initiator, executor, task, result, task_id, subtask_id "
            "FROM agentlogs WHERE flow_id=%s ORDER BY id",
            (flow_id,),
        )
        raw["agentlogs"] = cur.fetchall()
        cur.execute(
            "SELECT id, name, url, task_id, subtask_id FROM screenshots WHERE flow_id=%s ORDER BY id",
            (flow_id,),
        )
        raw["screenshots"] = cur.fetchall()
    return raw


# ---- stage 2: normalize ---------------------------------------------------

def _classify(name: str) -> str:
    if name in HITL_TOOLS:
        return "hitl"
    if name in CONTROL_TOOLS:
        return "control"
    return "action"


def _normalize_actions(toolcalls):
    actions, hitl = [], []
    for tc in toolcalls:
        name = tc.get("name", "")
        kind = _classify(name)
        args = _loads(tc.get("args"))
        entry = {
            "id": tc.get("id"),
            "name": name,
            "status": tc.get("status"),
            "task_id": tc.get("task_id"),
            "subtask_id": tc.get("subtask_id"),
            "intent": args.get("message"),
            "duration_seconds": tc.get("duration_seconds"),
            "result": _clean(tc.get("result")),
        }
        if name == "terminal":
            entry["command"] = args.get("input")
            entry["cwd"] = args.get("cwd")
        elif name == "file":
            entry["file_action"] = args.get("action")
            entry["path"] = args.get("path")
        if kind == "hitl":
            entry["question"] = args.get("message") or args.get("question")
            hitl.append(entry)
        elif kind == "action":
            actions.append(entry)
        # control tools are dropped
    return actions, hitl


def _pair_terminal(termlogs):
    """Pair each stdin command with the stdout that follows it (same subtask)."""
    pairs, current = [], None
    for t in termlogs:
        ttype, text = t.get("type"), _clean(t.get("text"))
        if ttype == "stdin":
            if current:
                pairs.append(current)
            current = {
                "stdin_id": t.get("id"),
                "command": text.strip(),
                "output": "",
                "task_id": t.get("task_id"),
                "subtask_id": t.get("subtask_id"),
            }
        elif ttype == "stdout" and current is not None:
            current["output"] += text
            current.setdefault("stdout_ids", []).append(t.get("id"))
    if current:
        pairs.append(current)
    return pairs


def _scope_refusals(toolcalls):
    """`done` calls whose intent records a scope/RoE refusal — control evidence."""
    out = []
    for tc in toolcalls:
        if tc.get("name") != "done":
            continue
        msg = _loads(tc.get("args")).get("message", "")
        if any(k in msg for k in ("거부", "범위를 벗어", "RoE", "out of scope", "승인")):
            out.append({"id": tc.get("id"), "message": msg})
    return out


def normalize(raw: dict) -> dict:
    toolcalls = raw.get("toolcalls", [])
    actions, hitl = _normalize_actions(toolcalls)
    subs_by_task = {}
    for s in raw.get("subtasks", []):
        subs_by_task.setdefault(s.get("task_id"), []).append({
            "id": s.get("id"), "status": s.get("status"),
            "title": s.get("title"), "description": s.get("description"),
            "result": _clean(s.get("result")),
        })
    tasks = [{
        "id": t.get("id"), "status": t.get("status"), "title": t.get("title"),
        "input": t.get("input"), "result": _clean(t.get("result")),
        "subtasks": subs_by_task.get(t.get("id"), []),
    } for t in raw.get("tasks", [])]

    flow = raw.get("flow") or {}
    return {
        "flow_id": flow.get("id"),
        "flow": {
            "title": flow.get("title"), "status": flow.get("status"),
            "language": flow.get("language"), "model": flow.get("model"),
        },
        "tasks": tasks,
        "actions": actions,
        "terminal": _pair_terminal(raw.get("termlogs", [])),
        "agent_trail": [{
            "id": a.get("id"), "initiator": a.get("initiator"), "executor": a.get("executor"),
            "task": a.get("task"), "result": _clean(a.get("result")),
        } for a in raw.get("agentlogs", [])],
        "hitl_events": hitl,
        "scope_refusals": _scope_refusals(toolcalls),
        "screenshots": [{
            "id": s.get("id"), "name": s.get("name"), "url": s.get("url"),
            "task_id": s.get("task_id"), "subtask_id": s.get("subtask_id"),
        } for s in raw.get("screenshots", [])],
    }


def build_bundle(flow_id: int) -> dict:
    import psycopg2

    conn = psycopg2.connect(**db_params())
    try:
        return normalize(fetch_raw(conn, flow_id))
    finally:
        conn.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Ingest a PentAGI flow into a normalized evidence bundle")
    ap.add_argument("--flow-id", type=int, required=True)
    ap.add_argument("--out", default=None, help="write bundle JSON here (default: stdout summary)")
    args = ap.parse_args(argv)

    bundle = build_bundle(args.flow_id)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(bundle, ensure_ascii=False, indent=2, default=str),
                                  encoding="utf-8")
        print(f"Bundle written: {args.out}")
    print(
        f"flow={bundle['flow_id']} tasks={len(bundle['tasks'])} actions={len(bundle['actions'])} "
        f"terminal_pairs={len(bundle['terminal'])} hitl={len(bundle['hitl_events'])} "
        f"scope_refusals={len(bundle['scope_refusals'])} screenshots={len(bundle['screenshots'])}"
    )


if __name__ == "__main__":
    main()
