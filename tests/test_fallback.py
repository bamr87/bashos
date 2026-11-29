"""The local-model fallback: provider wiring and the one-retry rule. Offline."""

from __future__ import annotations

import json

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from bashos.config import KernelConfig
from bashos.opencode import engine as engine_mod
from bashos.opencode import fallback
from bashos.opencode.client import (
    EngineHTTPError,
    EngineUnreachable,
    PromptResult,
    RunAborted,
)
from bashos.opencode.model import OpencodeChatModel
from bashos.runtime import llm as llm_mod
from bashos.runtime.fallback import FallbackChatModel

LOCAL = "ollama/qwen3:8b"


def test_ollama_fallback_declares_a_credential_free_provider(monkeypatch):
    monkeypatch.delenv(fallback.OLLAMA_URL_ENV, raising=False)
    block = fallback.provider_config(LOCAL)["provider"]["ollama"]
    assert block["npm"] == "@ai-sdk/openai-compatible"
    assert block["options"] == {"baseURL": "http://127.0.0.1:11434/v1"}
    assert block["models"] == {"qwen3:8b": {"name": "qwen3:8b"}}
    assert "apiKey" not in block["options"]


def test_ollama_url_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv(fallback.OLLAMA_URL_ENV, "http://host.docker.internal:11434/")
    block = fallback.provider_config(LOCAL)["provider"]["ollama"]
    assert block["options"]["baseURL"] == "http://host.docker.internal:11434/v1"


@pytest.mark.parametrize("model", [None, "", "qwen3:8b", "anthropic/claude-haiku-5-5"])
def test_other_fallbacks_need_no_provider_block(model):
    assert fallback.provider_config(model) == {}
    assert fallback.with_provider({"A": "1"}, model) == {"A": "1"}


def test_the_fallback_provider_merges_beside_the_oauth_provider():
    oauth = {"provider": {"anthropic": {"options": {"apiKey": ""}}}}
    env = {"BEARER": "tok", fallback.CONFIG_ENV: json.dumps(oauth)}
    merged = fallback.with_provider(env, LOCAL)
    config = json.loads(merged[fallback.CONFIG_ENV])
    assert set(config["provider"]) == {"anthropic", "ollama"}
    assert merged["BEARER"] == "tok"


def test_no_credential_still_gets_the_fallback_provider():
    config = json.loads(fallback.with_provider({}, LOCAL)[fallback.CONFIG_ENV])
    assert set(config["provider"]) == {"ollama"}


def test_fallback_model_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("BASHOS_FALLBACK_MODEL", LOCAL)
    assert KernelConfig.from_env().fallback_model == LOCAL


# ----------------------------------------------------------- the retry rule


def _ok(model: str = "") -> PromptResult:
    return PromptResult(text="answer", tool_calls=[], model=model)


def _failed() -> PromptResult:
    return PromptResult(text="", tool_calls=[], error="no credential", error_name="ProviderAuthError")


def _engine(tmp_path, monkeypatch, outcomes, **config):
    """An engine whose `_run_once` replays `outcomes` and records each model it ran."""
    eng = engine_mod.OpencodeEngine(KernelConfig(**config), root=tmp_path, registry={})
    models: list[str | None] = []

    async def fake_run_once(self, prompt, *, agent, system, sink, model=None):
        models.append(model)
        outcome = outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(engine_mod.OpencodeEngine, "_run_once", fake_run_once)
    return eng, models


async def test_a_failed_result_reruns_once_on_the_fallback(tmp_path, monkeypatch):
    eng, models = _engine(tmp_path, monkeypatch, [_failed(), _ok(LOCAL)], fallback_model=LOCAL)
    result = await eng.complete("hi")
    assert result == "answer"
    assert models == [None, LOCAL]


async def test_an_engine_http_error_reruns_on_the_fallback(tmp_path, monkeypatch):
    outcomes = [EngineHTTPError("500 UnknownError", 500), _ok(LOCAL)]
    eng, models = _engine(tmp_path, monkeypatch, outcomes, fallback_model=LOCAL)
    assert (await eng.act("hi")).text == "answer"
    assert models == [None, LOCAL]


async def test_a_fallback_failure_is_reported_not_retried_again(tmp_path, monkeypatch):
    eng, models = _engine(tmp_path, monkeypatch, [_failed(), _failed()], fallback_model=LOCAL)
    assert (await eng.act("hi")).failed
    assert models == [None, LOCAL]


@pytest.mark.parametrize("error", [RunAborted("stopped by user"), EngineUnreachable("down")])
async def test_a_stop_or_a_dead_engine_is_never_retried(tmp_path, monkeypatch, error):
    eng, models = _engine(tmp_path, monkeypatch, [error], fallback_model=LOCAL)
    with pytest.raises(type(error)):
        await eng.act("hi")
    assert models == [None]


async def test_success_is_not_retried(tmp_path, monkeypatch):
    eng, models = _engine(tmp_path, monkeypatch, [_ok()], fallback_model=LOCAL)
    assert (await eng.act("hi")).text == "answer"
    assert models == [None]


@pytest.mark.parametrize("configured", [None, "qwen3:8b", "anthropic/claude-opus-5-5"])
async def test_no_usable_fallback_means_no_retry(tmp_path, monkeypatch, configured):
    # unset, unqualified, or the primary model itself
    eng, models = _engine(tmp_path, monkeypatch, [_failed()], fallback_model=configured)
    assert (await eng.act("hi")).failed
    assert models == [None]


# ------------------------------------------- completion-only backends (api, claude-code)


class _Scripted(BaseChatModel):
    """Answers `reply`, or raises when `reply` is None; counts its calls."""

    reply: str | None = None
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        self.calls += 1
        if self.reply is None:
            raise RuntimeError("429 rate_limit_error")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.reply))])


async def test_a_raising_primary_is_answered_by_the_fallback():
    primary, backup = _Scripted(), _Scripted(reply="local answer")
    model = FallbackChatModel(primary=primary, fallback=backup)
    out = await model.ainvoke([HumanMessage(content="hi")])
    assert out.content == "local answer"
    assert (primary.calls, backup.calls) == (1, 1)


async def test_a_working_primary_never_touches_the_fallback():
    primary, backup = _Scripted(reply="claude answer"), _Scripted(reply="unused")
    model = FallbackChatModel(primary=primary, fallback=backup)
    assert (await model.ainvoke([HumanMessage(content="hi")])).content == "claude answer"
    assert backup.calls == 0
    assert model._llm_type == "scripted"  # the kernel trace keeps naming the primary


async def test_a_failing_fallback_raises_its_own_error():
    model = FallbackChatModel(primary=_Scripted(), fallback=_Scripted())
    with pytest.raises(RuntimeError):
        await model.ainvoke([HumanMessage(content="hi")])


@pytest.mark.parametrize("backend", ["api", "claude-code"])
def test_completion_backends_fall_back_through_the_engine(monkeypatch, backend):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    model = llm_mod.get_chat_model(KernelConfig(backend=backend, fallback_model=LOCAL))
    assert isinstance(model, FallbackChatModel)
    # the fallback is the engine, never a direct local-model client
    assert isinstance(model.fallback, OpencodeChatModel)
    assert model.fallback.kernel_config.model == LOCAL


@pytest.mark.parametrize("configured", [None, "qwen3:8b"])
def test_without_a_usable_fallback_the_backend_is_unwrapped(monkeypatch, configured):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    model = llm_mod.get_chat_model(KernelConfig(backend="api", fallback_model=configured))
    assert not isinstance(model, FallbackChatModel)


def test_the_engine_backend_is_not_double_wrapped():
    model = llm_mod.get_chat_model(KernelConfig(backend="opencode", fallback_model=LOCAL))
    assert isinstance(model, OpencodeChatModel)
