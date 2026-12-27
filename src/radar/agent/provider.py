"""Cliente mínimo para proveedores de LLM con API compatible con OpenAI (chat completions, streaming).

DeepSeek, OpenAI, OpenRouter y Ollama comparten este formato. La clave la paga el usuario (BYOK) y
se guarda fuera de la base (`radar.settings.write_secret`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from radar.settings import get_setting, read_secret

# Verifica modelos y precios vigentes en la documentación de cada proveedor antes de fijarlos.
PROVIDERS: dict[str, dict[str, Any]] = {
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash",
                 "models": ["deepseek-flash", "deepseek-v4-pro"],
                 "model_names": {"deepseek-flash": "DeepSeek V4.1 Flash", "deepseek-v4-pro": "DeepSeek V4 Pro"},
                 "reasoning_efforts": ["none", "low", "high", "max"]},
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "models": ["gpt-4o-mini"]},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat", "models": []},
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b", "models": []},
    "custom": {"base_url": "", "model": "", "models": []},
}
NO_KEY_PROVIDERS = {"ollama"}
REASONING_EFFORTS = ("none", "low", "high", "max")
DEEPSEEK_FLASH_MODELS = {"deepseek-flash", "deepseek-v4-flash"}


class ProviderError(RuntimeError):
    """Fallo del proveedor mostrable al usuario (sin secretos)."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        # Transitorio = vale la pena reintentar solas (caída de red, 429, 5xx); una clave mala o sin saldo no.
        self.transient = transient


@dataclass(frozen=True, slots=True)
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str | None
    reasoning_effort: str | None = None

    @property
    def ready(self) -> bool:
        return bool(self.base_url and self.model and (self.api_key or self.provider in NO_KEY_PROVIDERS))


    def effort_for(self, model: str) -> str | None:
        if self.provider != "deepseek":
            return None
        return self.reasoning_effort or ("low" if model in DEEPSEEK_FLASH_MODELS else None)


def load_config() -> LLMConfig:
    provider = get_setting("llm_provider") or "deepseek"
    preset = PROVIDERS.get(provider, PROVIDERS["custom"])
    return LLMConfig(
        provider=provider,
        base_url=(get_setting("llm_base_url") or preset["base_url"]).rstrip("/"),
        model=get_setting("llm_model") or preset["model"],
        api_key=read_secret(f"llm_key_{provider}"),
        reasoning_effort=(get_setting("llm_reasoning_effort") if get_setting("llm_reasoning_effort") in REASONING_EFFORTS else None),
    )


RETRY_BACKOFF_S = 0.7


def stream_chat(
    config: LLMConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    client: httpx.Client | None = None,
) -> Iterator[dict[str, Any]]:
    """Emite {"text": str} por fragmento, luego {"tool_calls": [...]} y {"usage": {...}}.

    Ante una caída transitoria (red, 429, 5xx) reintenta una vez, pero solo si aún no se emitió
    nada de la respuesta: una vez que el modelo empezó a hablar, reintentar duplicaría texto.
    """
    owns = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))
    try:
        for attempt in range(2):
            produced = False
            try:
                for event in _stream_once(config, messages, tools, client):
                    if "text" in event or "reasoning" in event or "tool_calls" in event:
                        produced = True
                    yield event
                return
            except ProviderError as exc:
                if produced or attempt == 1 or not exc.transient:
                    raise
                time.sleep(RETRY_BACKOFF_S)
    finally:
        if owns:
            client.close()


def _has_images(messages: list[dict[str, Any]]) -> bool:
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in content):
            return True
    return False


def _request_body(config: LLMConfig, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
    # En DeepSeek V4, la visión multimodal nativa vive en deepseek-flash (DeepSeek V4.1 Flash).
    model = (
        "deepseek-flash"
        if config.provider == "deepseek" and config.model == "deepseek-v4-pro" and _has_images(messages)
        else config.model
    )
    effort = config.effort_for(model)
    if config.provider == "deepseek":
        # DeepSeek expects the assistant reasoning back on tool-enabled requests.
        if tools and effort != "none":
            messages = [
                {**msg, "reasoning_content": msg.get("reasoning_content") or ""}
                if msg["role"] == "assistant" else msg
                for msg in messages
            ]
        elif effort == "none":
            messages = [{k: v for k, v in msg.items() if k != "reasoning_content"} for msg in messages]
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        body["tools"] = tools
    if effort:
        body["thinking"] = {"type": "disabled" if effort == "none" else "enabled"}
        if effort != "none":
            body["reasoning_effort"] = effort
    return body


def _check_response(response: httpx.Response) -> None:
    code = response.status_code
    if code < 400:
        return
    if code in (401, 403):
        raise ProviderError("El proveedor rechazó la clave de API.")
    if code == 402:
        raise ProviderError("Saldo insuficiente en el proveedor.")
    if code == 429:
        raise ProviderError("Límite de uso del proveedor alcanzado; reintenta luego.", transient=True)
    detail = response.read().decode("utf-8", "replace")[:300]
    raise ProviderError(f"Error {code} del proveedor: {detail}", transient=code >= 500)


def _stream_once(
    config: LLMConfig,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    client: httpx.Client,
) -> Iterator[dict[str, Any]]:
    body = _request_body(config, messages, tools)
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    calls: dict[int, dict[str, Any]] = {}
    try:
        with client.stream(
            "POST", f"{config.base_url}/chat/completions", json=body, headers=headers
        ) as response:
            _check_response(response)
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                chunk = json.loads(payload)
                if chunk.get("usage"):
                    yield {"usage": chunk["usage"]}
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if delta.get("reasoning_content"):
                        yield {"reasoning": delta["reasoning_content"]}
                    if delta.get("content"):
                        yield {"text": delta["content"]}
                    for part in delta.get("tool_calls") or []:
                        slot = calls.setdefault(
                            part.get("index", 0), {"id": None, "name": "", "arguments": ""}
                        )
                        slot["id"] = part.get("id") or slot["id"]
                        fn = part.get("function") or {}
                        slot["name"] += fn.get("name") or ""
                        slot["arguments"] += fn.get("arguments") or ""
    except httpx.HTTPError as exc:
        # Conexión, timeout o DNS: transitorio, vale la pena reintentar una vez.
        raise ProviderError(f"No se pudo contactar al proveedor: {type(exc).__name__}", transient=True) from exc
    if calls:
        yield {
            "tool_calls": [
                {"id": c["id"] or f"call_{i}", "name": c["name"], "arguments": c["arguments"] or "{}"}
                for i, c in sorted(calls.items())
            ]
        }
