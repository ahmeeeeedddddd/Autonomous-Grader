import json
import threading
from typing import Any, Callable

import httpx


# Raised when the local Ollama server cannot be reached (the API turns this into HTTP 503).
class OllamaUnavailable(RuntimeError):
    pass


# Strip optional markdown code fences and parse a JSON object from model output.
def extract_json_dict(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from Ollama response")
    return parsed


# Thin client for the local Ollama HTTP API: model list, status, and schema-constrained JSON chat.
class OllamaClient:
    def __init__(self, base_url: str = "http://localhost:11434", timeout: float = 180.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # Send one HTTP request, retrying once on a connection error, and map network failures to OllamaUnavailable.
    def _request(self, method: str, path: str, timeout: float | None = None, **kwargs: Any) -> httpx.Response:
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        for _ in range(2):
            try:
                with httpx.Client(timeout=timeout or self.timeout) as client:
                    response = client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except httpx.ConnectError as exc:
                last_exc = exc
                continue
            except httpx.TimeoutException as exc:
                raise OllamaUnavailable(f"Local model timed out at {self.base_url}") from exc
            except httpx.HTTPStatusError as exc:
                detail = exc.response.text[:300]
                if exc.response.status_code == 404 and "model" in detail.lower():
                    raise OllamaUnavailable(f"Model not installed in Ollama: {detail}") from exc
                raise RuntimeError(f"Ollama returned HTTP {exc.response.status_code}: {detail}") from exc
        raise OllamaUnavailable(f"Local model not running (cannot reach Ollama at {self.base_url})") from last_exc

    # Return the names of models installed in Ollama (e.g. "qwen2.5:3b").
    def list_models(self) -> list[str]:
        body = self._request("GET", "/api/tags", timeout=5.0).json()
        return sorted(m.get("name", "") for m in body.get("models", []) if m.get("name"))

    # Report connection status, version, and whether the selected model is installed.
    def status(self, model: str) -> dict[str, Any]:
        result: dict[str, Any] = {
            "connected": False,
            "baseUrl": self.base_url,
            "model": model,
            "modelAvailable": False,
            "version": None,
            "error": None,
        }
        try:
            models = self.list_models()
        except (OllamaUnavailable, RuntimeError) as exc:
            result["error"] = str(exc)
            return result
        result["connected"] = True
        result["modelAvailable"] = model in models or f"{model}:latest" in models
        if not result["modelAvailable"]:
            result["error"] = f"Model '{model}' is not installed. Run: ollama pull {model}"
        try:
            result["version"] = self._request("GET", "/api/version", timeout=5.0).json().get("version")
        except Exception:
            result["version"] = None
        return result

    # Chat with a JSON-schema-constrained response and return the parsed JSON object.
    def chat_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        model: str,
        system_prompt: str = "",
        temperature: float = 0.0,
        seed: int | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        options: dict[str, Any] = {"temperature": temperature}
        if seed is not None:
            options["seed"] = seed
        payload = {"model": model, "messages": messages, "stream": False, "format": schema, "options": options}
        body = self._request("POST", "/api/chat", timeout=timeout, json=payload).json()
        content = body.get("message", {}).get("content", "")
        return extract_json_dict(content)


_lock = threading.Lock()
_client: OllamaClient | None = None
_model_resolver: Callable[[], str] | None = None


# Shared Ollama client for the process (configured by the API at startup, env defaults otherwise).
def get_client() -> OllamaClient:
    global _client
    with _lock:
        if _client is None:
            from app.core.config import get_settings

            settings = get_settings()
            _client = OllamaClient(settings.ollama_base_url, settings.ollama_timeout)
        return _client


# Replace the shared client (used at API startup and in tests).
def configure_client(client: OllamaClient | None) -> None:
    global _client
    with _lock:
        _client = client


# Register a function that returns the currently selected model, read at every call.
def set_model_resolver(resolver: Callable[[], str] | None) -> None:
    global _model_resolver
    _model_resolver = resolver


# Resolve the model to use right now: the professor's saved choice, else the environment default.
def resolve_model() -> str:
    if _model_resolver is not None:
        try:
            chosen = _model_resolver()
            if chosen:
                return chosen
        except Exception:
            pass
    from app.core.config import get_settings

    return get_settings().default_model
