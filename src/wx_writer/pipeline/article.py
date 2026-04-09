"""文章生成流水线

四步流程：
1. 素材分析（AnalyzeStep）—— 理解输入素材，提取关键信息
2. 大纲生成（OutlineStep）—— 生成文章结构大纲
3. 正文撰写（WriteStep）  —— 根据大纲逐段撰写
4. 润色排版（PolishStep）  —— 优化措辞、统一风格、添加排版
"""

from __future__ import annotations

from dataclasses import dataclass

from wx_writer.llm.base import BaseLLM
from wx_writer.prompts import PromptManager

from .base import Pipeline, PipelineContext, PipelineStep, StepResult, StepStatus


@dataclass
class ArticleInput:
    """文章生成的输入"""

    # 核心素材：主题、要点、数据等
    topic: str
    key_points: list[str] | None = None
    # 补充素材：背景资料、参考链接等
    background: str = ""
    # 风格要求
    style: str = "formal"
    # 目标字数
    target_words: int = 1500
    # 额外要求
    extra_requirements: str = ""


class AnalyzeStep(PipelineStep):
    """第一步：素材分析"""

    name = "analyze"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        prompt = self._prompt_mgr.render(
            "analyze.j2",
            topic=ctx.raw_input["topic"],
            key_points=ctx.raw_input.get("key_points", []),
            background=ctx.raw_input.get("background", ""),
            style=ctx.raw_input.get("style", "formal"),
        )
        output = await self._llm.generate(
            prompt,
            system="你是一位资深的微信公众号内容策划师。请分析以下素材，提取核心信息、目标受众、情感基调和关键卖点。",
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


class OutlineStep(PipelineStep):
    """第二步：大纲生成"""

    name = "outline"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        prompt = self._prompt_mgr.render(
            "outline.j2",
            analysis=ctx.step_outputs.get("analyze", ""),
            topic=ctx.raw_input["topic"],
            style=ctx.raw_input.get("style", "formal"),
            target_words=ctx.raw_input.get("target_words", 1500),
        )
        output = await self._llm.generate(
            prompt,
            system="你是一位经验丰富的公众号编辑。请根据素材分析结果，生成一份结构清晰的文章大纲。",
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


class WriteStep(PipelineStep):
    """第三步：正文撰写"""

    name = "write"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        prompt = self._prompt_mgr.render(
            "write.j2",
            outline=ctx.step_outputs.get("outline", ""),
            analysis=ctx.step_outputs.get("analyze", ""),
            topic=ctx.raw_input["topic"],
            style=ctx.raw_input.get("style", "formal"),
            target_words=ctx.raw_input.get("target_words", 1500),
            extra_requirements=ctx.raw_input.get("extra_requirements", ""),
        )
        output = await self._llm.generate(
            prompt,
            system="你是一位顶尖的微信公众号写手。请根据大纲撰写完整的文章正文。",
            max_tokens=8192,
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


class PolishStep(PipelineStep):
    """第四步：润色排版"""

    name = "polish"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        prompt = self._prompt_mgr.render(
            "polish.j2",
            draft=ctx.step_outputs.get("write", ""),
            style=ctx.raw_input.get("style", "formal"),
        )
        output = await self._llm.generate(
            prompt,
            system="你是一位专业的公众号内容编辑。请对文章进行最终润色，优化措辞、节奏和排版，使其适合微信公众号发布。",
            max_tokens=8192,
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


def create_article_pipeline(llm: BaseLLM, prompt_mgr: PromptManager) -> Pipeline:
    """创建文章生成流水线"""
    steps: list[PipelineStep] = [
        AnalyzeStep(llm, prompt_mgr),
        OutlineStep(llm, prompt_mgr),
        WriteStep(llm, prompt_mgr),
        PolishStep(llm, prompt_mgr),
    ]
    return Pipeline(steps)


def build_context(article_input: ArticleInput) -> PipelineContext:
    """将 ArticleInput 转换为 PipelineContext"""
    return PipelineContext(
        raw_input={
            "topic": article_input.topic,
            "key_points": article_input.key_points or [],
            "background": article_input.background,
            "style": article_input.style,
            "target_words": article_input.target_words,
            "extra_requirements": article_input.extra_requirements,
        }
    )
