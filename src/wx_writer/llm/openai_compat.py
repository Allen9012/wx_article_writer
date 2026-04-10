"""OpenAI 兼容协议 LLM 实现

国内主流模型（DeepSeek / 通义千问 / Moonshot / 文心一言）
均支持 OpenAI 兼容 API，统一走这个实现。
"""

from __future__ import annotations

from openai import AsyncOpenAI

from wx_writer.config import LLMConfig

from .base import BaseLLM, LLMResponse, Message


class OpenAICompatLLM(BaseLLM):
    """基于 OpenAI SDK 的兼容实现"""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._client = AsyncOpenAI(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=300.0,
        )

    async def chat(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        resp = await self._client.chat.completions.create(
            model=self._config.model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature or self._config.temperature,
            max_tokens=max_tokens or self._config.max_tokens,
        )
        choice = resp.choices[0]
        usage = {}
        if resp.usage:
            usage = {
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
                "total_tokens": resp.usage.total_tokens,
            }
        return LLMResponse(
            content=choice.message.content or "",
            model=resp.model,
            usage=usage,
        )
