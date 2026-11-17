"""LLM client abstraction.

Provider-swappable: any OpenAI-compatible chat-completions endpoint works by
changing LLM_BASE_URL / LLM_MODEL / LLM_API_KEY (config.llm_config). MockLLM
lets the synthesis pipeline be tested offline with no network or key.
"""

import json
import re


class LLMError(RuntimeError):
    pass


def extract_json(text: str) -> dict:
    """Parse a JSON object from a model reply, tolerating ```json fences / prose."""
    if not text:
        raise LLMError("empty LLM response")
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else text
    if not fence:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start != -1 and end != -1:
            candidate = candidate[start:end + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as e:
        raise LLMError(f"could not parse JSON from response: {e}")


class OpenAICompatClient:
    def __init__(self, base_url, api_key, model, temperature=0.2, timeout=120):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.timeout = timeout

    def complete(self, system: str, user: str) -> str:
        import requests

        if not self.api_key:
            raise LLMError("LLM_API_KEY is not set")
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={
                "model": self.model,
                "temperature": self.temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "response_format": {"type": "json_object"},
            },
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise LLMError(f"LLM HTTP {resp.status_code}: {resp.text[:300]}")
        return resp.json()["choices"][0]["message"]["content"]


class MockLLM:
    """Returns a canned reply (or a callable(system, user) -> str) for tests."""

    def __init__(self, reply):
        self._reply = reply

    def complete(self, system: str, user: str) -> str:
        return self._reply(system, user) if callable(self._reply) else self._reply


def default_client():
    from config import llm_config

    cfg = llm_config()
    return OpenAICompatClient(**cfg)
