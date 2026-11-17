"""Runtime configuration. DB connection and LLM provider are read from env so
the same code runs locally and in the EC2-side container without edits.
"""

import os


def db_params() -> dict:
    """PentAGI Postgres (pgvector) connection. Defaults match a local run;
    override via PG* env vars on the EC2 host."""
    return {
        "host": os.getenv("PGHOST", "127.0.0.1"),
        "port": int(os.getenv("PGPORT", "5432")),
        "user": os.getenv("PGUSER", "postgres"),
        "password": os.getenv("PGPASSWORD", "postgres"),
        "dbname": os.getenv("PGDATABASE", "pentagi_db"),
    }


def compact_config() -> dict:
    """Token budget knobs for the synthesis input. Lower them to spend fewer
    tokens per report (COMPACT_* env). Defaults land flow-3 at ~67K tokens."""
    return {
        "snippet": int(os.getenv("COMPACT_SNIPPET", "120")),
        "narrative": int(os.getenv("COMPACT_NARRATIVE", "900")),
        "max_actions": int(os.getenv("COMPACT_MAX_ACTIONS", "300")),
        "max_terminal": int(os.getenv("COMPACT_MAX_TERMINAL", "200")),
    }


def llm_config() -> dict:
    """OpenAI-compatible endpoint. Swap provider by changing these env vars only
    (e.g. a local vLLM/Ollama gateway for air-gapped financial engagements).

    Falls back to PentAGI's own names (OPEN_AI_KEY / OPEN_AI_SERVER_URL) so the
    existing .env values can be reused as-is."""
    return {
        "base_url": os.getenv("LLM_BASE_URL") or os.getenv("OPEN_AI_SERVER_URL") or "https://api.openai.com/v1",
        "api_key": os.getenv("LLM_API_KEY") or os.getenv("OPEN_AI_KEY") or "",
        "model": os.getenv("LLM_MODEL") or os.getenv("OPEN_AI_MODEL") or "gpt-4o",
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
    }


# Toolcalls that are control-flow / internal bookkeeping, not real actions.
# Everything NOT in this set (and not a HITL barrier) is treated as an action,
# so a newly added action tool is captured by default rather than silently dropped.
CONTROL_TOOLS = frozenset({
    "done", "subtask_list", "subtask_patch",
    "search_answer", "search_guide", "search_result", "search_in_memory", "search_code",
    "code_result", "memorist_result", "maintenance_result", "enricher_result",
    "hack_result", "report_result",
    "store_answer", "store_code", "store_guide",
})

# HITL barriers — surfaced separately as control/approval evidence.
HITL_TOOLS = frozenset({"ask"})
