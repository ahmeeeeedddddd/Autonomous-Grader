import os
from typing import Any

from app.services.ollama_client import OllamaClient, extract_json_dict, get_client, resolve_model

# Kept for backward compatibility with scripts that import these names.
DEFAULT_OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")


# Strip optional markdown code fences before parsing a JSON string (kept for existing callers).
def _extract_json_dict(raw: str) -> dict[str, Any]:
    return extract_json_dict(raw)


# Shared Ollama chat returning schema-constrained JSON (Task 13 client).
# Every pipeline module binds this exact function as its default `llm_fn`, so its name and
# signature must not change. The model is resolved at call time from the professor's settings.
def chat_json(
    prompt: str,
    schema: dict[str, Any],
    system_prompt: str = "",
    model: str | None = None,
    temperature: float = 0.0,
    seed: int | None = None,
    base_url: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    client = OllamaClient(base_url, timeout or 180.0) if base_url else get_client()
    return client.chat_json(
        prompt=prompt,
        schema=schema,
        model=model or resolve_model(),
        system_prompt=system_prompt,
        temperature=temperature,
        seed=seed,
        timeout=timeout,
    )
