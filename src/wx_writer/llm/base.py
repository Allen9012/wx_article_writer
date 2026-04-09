"""LLM 调用抽象基类"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Message:
    """对话消息"""

    role: str  # system / user / assistant
    content: str


@dataclass
class LLMResponse:
    """LLM 返回结果"""

    content: str
    model: str = ""
    usage: dict[str, int] = field(default_factory=dict)


class BaseLLM(ABC):
    """LLM Provider 抽象接口，所有具体实现继承此类"""

    @abstractmethod
    async def chat(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """发送对话请求"""
        ...

    async def generate(
        self,
        prompt: str,
        *,
        system: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """简化调用：直接传 prompt 返回文本"""
        messages: list[Message] = []
        if system:
            messages.append(Message(role="system", content=system))
        messages.append(Message(role="user", content=prompt))
        resp = await self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        return resp.content
