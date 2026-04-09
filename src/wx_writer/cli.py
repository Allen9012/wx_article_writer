"""CLI 入口"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

from wx_writer.config import AppConfig
from wx_writer.llm.openai_compat import OpenAICompatLLM
from wx_writer.pipeline.article import (
    ArticleInput,
    build_context,
    create_article_pipeline,
)
from wx_writer.pipeline.base import StepResult, StepStatus
from wx_writer.prompts import PromptManager

app = typer.Typer(help="微信公众号文章生成 Agent")
console = Console()

STEP_LABELS = {
    "analyze": "📊 素材分析",
    "outline": "📝 大纲生成",
    "write": "✍️  正文撰写",
    "polish": "✨ 润色排版",
}


def _resolve_dir(base: Path, rel: str) -> Path:
    """解析相对路径，基于配置文件所在目录"""
    p = Path(rel)
    return p if p.is_absolute() else base / p


@app.command()
def generate(
    topic: str = typer.Argument(..., help="文章主题"),
    key_points: list[str] | None = typer.Option(
        None, "--point", "-p", help="关键要点，可多次指定"
    ),
    background: str = typer.Option("", "--bg", help="背景资料"),
    style: str = typer.Option(
        "formal", "--style", "-s", help="写作风格: formal / casual / storytelling"
    ),
    words: int = typer.Option(1500, "--words", "-w", help="目标字数"),
    extra: str = typer.Option("", "--extra", "-e", help="额外要求"),
    config_path: Path | None = typer.Option(
        None, "--config", "-c", help="配置文件路径"
    ),
    output: Path | None = typer.Option(None, "--output", "-o", help="输出文件路径"),
) -> None:
    """根据输入素材生成微信公众号文章"""
    cfg = AppConfig.load(config_path)

    if not cfg.llm.api_key or cfg.llm.api_key == "your-api-key-here":
        console.print("[red]错误：请先在 config.yaml 中配置 LLM API Key[/red]")
        raise typer.Exit(1)

    # 解析目录路径
    base_dir = config_path.parent if config_path else Path.cwd()
    prompts_dir = _resolve_dir(base_dir, cfg.prompts_dir)
    examples_dir = _resolve_dir(base_dir, cfg.examples_dir)

    article_input = ArticleInput(
        topic=topic,
        key_points=key_points,
        background=background,
        style=style,
        target_words=words,
        extra_requirements=extra,
    )

    asyncio.run(_run_pipeline(cfg, prompts_dir, examples_dir, article_input, output))


async def _run_pipeline(
    cfg: AppConfig,
    prompts_dir: Path,
    examples_dir: Path,
    article_input: ArticleInput,
    output: Path | None,
) -> None:
    llm = OpenAICompatLLM(cfg.llm)
    prompt_mgr = PromptManager(prompts_dir, examples_dir)
    pipeline = create_article_pipeline(llm, prompt_mgr)
    ctx = build_context(article_input)

    console.print(Panel(f"主题: {article_input.topic}", title="🚀 开始生成文章"))

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        current_task = None

        async def on_start(name: str, idx: int) -> None:
            nonlocal current_task
            label = STEP_LABELS.get(name, name)
            current_task = progress.add_task(f"{label}...", total=None)

        async def on_done(result: StepResult, idx: int) -> None:
            if current_task is not None:
                label = STEP_LABELS.get(result.step_name, result.step_name)
                if result.status == StepStatus.COMPLETED:
                    progress.update(
                        current_task, description=f"{label} ✅", completed=True
                    )
                else:
                    progress.update(
                        current_task, description=f"{label} ❌ {result.error}"
                    )

        results = await pipeline.run(ctx, on_step_start=on_start, on_step_done=on_done)

    # 输出结果
    final = results[-1] if results else None
    if final and final.status == StepStatus.COMPLETED:
        article = final.output
        if output:
            output.write_text(article, encoding="utf-8")
            console.print(f"\n[green]文章已保存到: {output}[/green]")
        else:
            console.print("\n")
            console.print(Panel(article, title="📄 生成结果", border_style="green"))
    else:
        console.print(f"\n[red]生成失败: {final.error if final else '未知错误'}[/red]")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
