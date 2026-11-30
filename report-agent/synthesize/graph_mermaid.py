"""Turn an ARTEX exploration graph (goal/intent/fact/finding nodes + edges) into a
Mermaid flowchart string — the report's '공격 경로(Exploration path)' diagram (item 7).

Pure string building, no network. The diagram is rendered to an image by the capture
browser (capture/diagram.py); when that is unavailable the renderer embeds this source
as editable text instead.
"""

_KIND_TAG = {
    "ko": {"goal": "목표", "intent": "수행", "fact": "사실", "finding": "취약점"},
    "en": {"goal": "Goal", "intent": "Task", "fact": "Fact", "finding": "Finding"},
}
_REL = {
    "ko": {"spawns": "파생", "derived_from": "기반", "proves": "입증"},
    "en": {"spawns": "spawns", "derived_from": "from", "proves": "proves"},
}
# node shape per kind: (open, close)
_SHAPE = {"goal": ("([", "])"), "intent": ("[", "]"), "fact": (">", "]"),
          "finding": ("[[", "]]")}
_MAXLEN = 42


def _sanitize(text):
    """Make a label safe inside a Mermaid "..." node: no quotes/newlines/brackets."""
    t = " ".join((text or "").split())
    t = t.replace('"', "'").replace("[", "(").replace("]", ")")
    t = t.replace("{", "(").replace("}", ")").replace("|", "/").replace("#", "＃")
    t = t.replace("<", "(").replace(">", ")").replace("&", "+")
    if len(t) > _MAXLEN:
        t = t[:_MAXLEN - 1] + "…"
    return t


def _node_class(n):
    state = (n.get("state") or "").lower()
    if n.get("kind") == "finding":
        return "finding"
    if state in ("met", "confirmed", "done", "proved"):
        return "done"
    if state in ("open", "running", "pending"):
        return "open"
    return "other"


def build(graph, lang="ko"):
    """graph {nodes:[{id,kind,state,label}], edges:[{src,dst,rel}]} -> mermaid str, or ''."""
    if not graph:
        return ""
    nodes = [n for n in graph.get("nodes", []) if n.get("id") is not None]
    if not nodes:
        return ""
    tag = _KIND_TAG.get(lang, _KIND_TAG["ko"])
    rel = _REL.get(lang, _REL["ko"])
    lines = ["flowchart LR"]
    for n in nodes:
        kind = n.get("kind") or "fact"
        op, cl = _SHAPE.get(kind, ("[", "]"))
        label = f"{tag.get(kind, kind)}: {_sanitize(n.get('label'))}".strip()
        lines.append(f'  n{n["id"]}{op}"{label}"{cl}:::{_node_class(n)}')
    ids = {n["id"] for n in nodes}
    for e in graph.get("edges", []):
        s, d = e.get("src"), e.get("dst")
        if s not in ids or d not in ids:
            continue
        rl = rel.get(e.get("rel"), e.get("rel") or "")
        lines.append(f'  n{s} -->|{rl}| n{d}' if rl else f"  n{s} --> n{d}")
    lines += [
        "  classDef finding fill:#C8102E,stroke:#7a0a1c,color:#fff;",
        "  classDef done fill:#DFF2E1,stroke:#2f8f46,color:#17331f;",
        "  classDef open fill:#F2F2F2,stroke:#9aa0a6,color:#333;",
        "  classDef other fill:#E8EEF7,stroke:#5b7aa6,color:#1d2b40;",
    ]
    return "\n".join(lines)
