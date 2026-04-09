"""Pipeline 基类

定义多步流水线的抽象框架，每个 Step 是一个独立的处理阶段。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class StepResult:
    """单步执行结果"""

    step_name: str
    status: StepStatus
    output: str = ""
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelineContext:
    """流水线上下文，在各步骤间传递数据"""

    # 原始输入
    raw_input: dict[str, Any] = field(default_factory=dict)
    # 各步骤的输出，key 为 step_name
    step_outputs: dict[str, str] = field(default_factory=dict)
    # 全局元数据
    metadata: dict[str, Any] = field(default_factory=dict)


class PipelineStep(ABC):
    """流水线中的单个步骤"""

    @property
    @abstractmethod
    def name(self) -> str:
        """步骤名称"""
        ...

    @abstractmethod
    async def execute(self, ctx: PipelineContext) -> StepResult:
        """执行该步骤"""
        ...


class Pipeline:
    """多步流水线执行器"""

    def __init__(self, steps: list[PipelineStep]) -> None:
        self._steps = steps

    async def run(
        self,
        ctx: PipelineContext,
        *,
        on_step_start: Any | None = None,
        on_step_done: Any | None = None,
    ) -> list[StepResult]:
        """
        顺序执行所有步骤。

        回调函数签名：
        - on_step_start(step_name: str, step_index: int)
        - on_step_done(result: StepResult, step_index: int)
        """
        results: list[StepResult] = []
        for i, step in enumerate(self._steps):
            if on_step_start:
                await on_step_start(step.name, i)

            try:
                result = await step.execute(ctx)
                # 将输出写入上下文，供后续步骤使用
                if result.status == StepStatus.COMPLETED:
                    ctx.step_outputs[step.name] = result.output
            except Exception as e:
                result = StepResult(
                    step_name=step.name,
                    status=StepStatus.FAILED,
                    error=str(e),
                )

            results.append(result)

            if on_step_done:
                await on_step_done(result, i)

            # 某步失败则终止流水线
            if result.status == StepStatus.FAILED:
                break

        return results
