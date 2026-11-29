"""Fallback for the completion-only backends (`api`, `claude-code`).

When `BASHOS_FALLBACK_MODEL` is set and the backend is not the engine, the
backend's chat model is wrapped: a call that raises is answered instead by the
OpenCode engine running the fallback model (e.g. `ollama/qwen3:8b`). The rerun
goes through the engine, under the sealed agent and `policy.py`, so loops still
never call a local model directly. The engine backend has its own retry
(`opencode/fallback.py`); this wrapper is only for the other two.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict


class FallbackChatModel(BaseChatModel):
    """`primary`, or `fallback` when `primary` raises. One retry, no loop."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    primary: BaseChatModel
    fallback: BaseChatModel

    @property
    def _llm_type(self) -> str:
        # the kernel trace names the backend by this; keep the primary's name
        return self.primary._llm_type

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"primary": self.primary._llm_type, "fallback": self.fallback._llm_type}

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        try:
            message = await self.primary.ainvoke(messages, stop=stop, **kwargs)
        except Exception:  # noqa: BLE001 - any provider failure is what the fallback is for
            message = await self.fallback.ainvoke(messages, stop=stop, **kwargs)
        if not isinstance(message, AIMessage):
            message = AIMessage(content=message.content)
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        try:
            message = self.primary.invoke(messages, stop=stop, **kwargs)
        except Exception:  # noqa: BLE001 - see _agenerate
            message = self.fallback.invoke(messages, stop=stop, **kwargs)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=message.content))])
