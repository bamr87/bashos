"""Local-model fallback: when the primary (Claude) model fails, rerun on another.

Opt in with `BASHOS_FALLBACK_MODEL`, a provider-qualified engine model id such
as `ollama/qwen3:8b`. When a one-shot engine run (`complete()` / `act()`) fails
on the primary model — no credential, an expired token, a provider outage — the
engine reruns the same prompt once, on a fresh session, with the fallback model.

The fallback runs on the same engine, under the same agent and the same
`policy.py` permissions; only the provider behind the model changes. It widens
nothing a loop can touch. Desktop console sessions (`EngineSession` held open
across turns) are not retried.

For an `ollama/...` model the engine is given an OpenAI-compatible provider block
pointing at `BASHOS_OLLAMA_URL` (default `http://127.0.0.1:11434`). It carries no
credential: Ollama needs none.
"""

from __future__ import annotations

import json
import os

OLLAMA_PROVIDER_ID = "ollama"
OLLAMA_URL_ENV = "BASHOS_OLLAMA_URL"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
CONFIG_ENV = "OPENCODE_CONFIG_CONTENT"


def ollama_url() -> str:
    return (os.environ.get(OLLAMA_URL_ENV) or DEFAULT_OLLAMA_URL).rstrip("/")


def split(model: str | None) -> tuple[str, str] | None:
    """`ollama/qwen3:8b` → (`ollama`, `qwen3:8b`); anything unqualified → None."""
    if not model:
        return None
    provider, _, name = model.partition("/")
    return (provider, name) if provider and name else None


def provider_config(model: str | None) -> dict[str, object]:
    """The engine provider block a fallback model needs; empty when it needs none."""
    parsed = split(model)
    if parsed is None or parsed[0] != OLLAMA_PROVIDER_ID:
        return {}
    name = parsed[1]
    return {
        "provider": {
            OLLAMA_PROVIDER_ID: {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Ollama (local)",
                "options": {"baseURL": f"{ollama_url()}/v1"},
                "models": {name: {"name": name}},
            }
        }
    }


def with_provider(env: dict[str, str], model: str | None) -> dict[str, str]:
    """Merge the fallback provider into a spawned engine's inline config.

    The credential wiring in `auth.engine_environment` may already have put a
    `provider.anthropic` block in `OPENCODE_CONFIG_CONTENT`; both must survive.
    """
    extra = provider_config(model)
    if not extra:
        return env
    merged = json.loads(env.get(CONFIG_ENV) or "{}")
    providers = merged.setdefault("provider", {})
    providers.update(extra["provider"])  # type: ignore[arg-type]
    return {**env, CONFIG_ENV: json.dumps(merged)}
