import json
import os
from typing import Any
import httpx

DEFAULT_OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")


# Strip optional markdown code fences before parsing a JSON string.
def _extract_json_dict(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from Ollama response")
    return parsed


# Temporary Ollama chat shim returning schema-constrained JSON (to be replaced by Task 13).
def chat_json(
    prompt: str,
    schema: dict[str, Any],
    system_prompt: str = "",
    model: str | None = None,
    temperature: float = 0.0,
    seed: int | None = None,
    base_url: str | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    options: dict[str, Any] = {"temperature": temperature}
    if seed is not None:
        options["seed"] = seed
    payload = {
        "model": model or DEFAULT_MODEL,
        "messages": messages,
        "stream": False,
        "format": schema,
        "options": options,
    }
    url = f"{(base_url or DEFAULT_OLLAMA_URL).rstrip('/')}/api/chat"
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=payload)
        response.raise_for_status()
        body = response.json()
    content = body.get("message", {}).get("content", "")
    return _extract_json_dict(content)
