"""CLI 入口

子命令：
  generate  根据素材生成公众号文章（支持 --preset 切换模板）
  extract   从非结构化文本提取信息，生成 YAML 输入文件
  scrape    爬取微信公众号文章作为示例
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Any

import typer
import yaml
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
from wx_writer.pipeline.base import Pipeline, PipelineContext, StepResult, StepStatus
from wx_writer.pipeline.hiking import (
    HikingInput,
    ItineraryDay,
    ItineraryItem,
    LeaderContact,
    LeaderProfile,
    build_hiking_context,
    create_hiking_pipeline,
)
from wx_writer.extract import extract_from_raw
from wx_writer.prompts import PromptManager
from wx_writer.reader import read_raw_file
from wx_writer.scraper import save_article_as_example, scrape_wx_article

# invoke_without_command=True 让无子命令时显示 help
app = typer.Typer(help="微信公众号文章生成 Agent", invoke_without_command=True)
console = Console()

STEP_LABELS = {
    "analyze": "📊 素材分析",
    "outline": "📝 大纲生成",
    "write": "✍️  正文撰写",
    "polish": "✨ 润色排版",
    "highlights": "🏔️  亮点文案",
    "assemble": "📋 全文组装",
}

# 已注册的 preset 列表
AVAILABLE_PRESETS = ("hiking",)


def _resolve_dir(base: Path, rel: str) -> Path:
    """解析相对路径，基于配置文件所在目录"""
    p = Path(rel)
    return p if p.is_absolute() else base / p


def _auto_output_path(base_dir: Path, output_dir_rel: str, topic: str) -> Path:
    """生成自动输出文件路径"""
    output_dir = _resolve_dir(base_dir, output_dir_rel)
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_topic = re.sub(r"[^\w\u4e00-\u9fff]", "_", topic)[:30]
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    return output_dir / f"{timestamp}_{safe_topic}.md"


# ---- generate 子命令 ----


@app.command()
def generate(
    topic: str = typer.Argument("", help="文章主题（使用 preset 时可省略）"),
    key_points: list[str] | None = typer.Option(
        None, "--point", "-p", help="关键要点，可多次指定"
    ),
    background: str = typer.Option("", "--bg", help="背景资料"),
    style: str = typer.Option(
        "formal", "--style", "-s", help="写作风格: formal / casual / storytelling"
    ),
    words: int = typer.Option(1500, "--words", "-w", help="目标字数"),
    extra: str = typer.Option("", "--extra", "-e", help="额外要求"),
    preset: str | None = typer.Option(
        None, "--preset", help=f"使用预设模板: {', '.join(AVAILABLE_PRESETS)}"
    ),
    input_file: Path | None = typer.Option(
        None, "--input", "-i", help="YAML 输入文件（配合 --preset 使用）"
    ),
    raw_file: Path | None = typer.Option(
        None, "--raw", "-r", help="原始文本文件，AI 自动提取信息（配合 --preset 使用）"
    ),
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

    base_dir = config_path.parent if config_path else Path.cwd()
    prompts_dir = _resolve_dir(base_dir, cfg.prompts_dir)
    examples_dir = _resolve_dir(base_dir, cfg.examples_dir)

    if preset:
        # preset 模式
        if preset not in AVAILABLE_PRESETS:
            console.print(
                f"[red]错误：未知 preset '{preset}'，"
                f"可选: {', '.join(AVAILABLE_PRESETS)}[/red]"
            )
            raise typer.Exit(1)

        if raw_file:
            # --raw 模式：先提取信息生成 YAML，再跑 pipeline
            asyncio.run(
                _run_raw_to_generate(
                    cfg, preset, raw_file, prompts_dir, examples_dir, output
                )
            )
        elif input_file:
            # --input 模式：直接从 YAML 跑 pipeline
            asyncio.run(
                _run_preset(cfg, preset, input_file, prompts_dir, examples_dir, output)
            )
        else:
            console.print(
                "[red]错误：使用 --preset 时需要 --input 或 --raw 指定输入[/red]"
            )
            template_path = prompts_dir / "presets" / preset / "input_template.yaml"
            if template_path.exists():
                console.print(f"[dim]参考模板: {template_path}[/dim]")
            raise typer.Exit(1)
    else:
        # 通用模式
        if not topic:
            console.print("[red]错误：请提供文章主题[/red]")
            raise typer.Exit(1)

        if output is None:
            output = _auto_output_path(base_dir, cfg.output_dir, topic)

        article_input = ArticleInput(
            topic=topic,
            key_points=key_points,
            background=background,
            style=style,
            target_words=words,
            extra_requirements=extra,
        )
        asyncio.run(
            _run_pipeline(cfg, prompts_dir, examples_dir, article_input, output)
        )


# ---- extract 子命令 ----


@app.command()
def extract(
    raw_file: Path = typer.Argument(..., help="原始文本文件路径"),
    preset: str = typer.Option(
        "hiking", "--preset", help=f"预设类型: {', '.join(AVAILABLE_PRESETS)}"
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="输出 YAML 文件路径"
    ),
    config_path: Path | None = typer.Option(
        None, "--config", "-c", help="配置文件路径"
    ),
) -> None:
    """从非结构化文本提取信息，生成 YAML 输入文件供编辑后使用"""
    if preset not in AVAILABLE_PRESETS:
        console.print(
            f"[red]错误：未知 preset '{preset}'，"
            f"可选: {', '.join(AVAILABLE_PRESETS)}[/red]"
        )
        raise typer.Exit(1)

    cfg = AppConfig.load(config_path)

    if not cfg.llm.api_key or cfg.llm.api_key == "your-api-key-here":
        console.print("[red]错误：请先在 config.yaml 中配置 LLM API Key[/red]")
        raise typer.Exit(1)

    base_dir = config_path.parent if config_path else Path.cwd()
    prompts_dir = _resolve_dir(base_dir, cfg.prompts_dir)
    examples_dir = _resolve_dir(base_dir, cfg.examples_dir)

    asyncio.run(_run_extract(cfg, raw_file, prompts_dir, examples_dir, output))


async def _run_extract(
    cfg: AppConfig,
    raw_file: Path,
    prompts_dir: Path,
    examples_dir: Path,
    output: Path | None,
) -> None:
    """执行信息提取，生成 YAML 文件"""
    try:
        raw_text = read_raw_file(raw_file)
    except (FileNotFoundError, ValueError) as e:
        console.print(f"[red]错误：{e}[/red]")
        raise typer.Exit(1) from e

    llm = OpenAICompatLLM(cfg.llm)
    prompt_mgr = PromptManager(prompts_dir, examples_dir)

    console.print(Panel(f"源文件: {raw_file}", title="🔍 开始提取信息"))

    with console.status("[bold]AI 正在分析文本..."):
        yaml_text, data, missing_required, missing_recommended = await extract_from_raw(
            raw_text, llm, prompt_mgr
        )

    # 确定输出路径
    if output is None:
        stem = raw_file.stem
        output = raw_file.parent / f"{stem}_extracted.yaml"

    output.write_text(yaml_text, encoding="utf-8")
    console.print(f"\n[green]YAML 已保存到: {output}[/green]")

    # 报告缺失字段
    if missing_required:
        console.print("\n[bold red]以下必填字段未提取到，请手动补充：[/bold red]")
        for field in missing_required:
            console.print(f"  [red]✗[/red] {field}")

    if missing_recommended:
        console.print("\n[yellow]以下字段建议补充（可选）：[/yellow]")
        for field in missing_recommended:
            console.print(f"  [yellow]○[/yellow] {field}")

    if missing_required or missing_recommended:
        console.print(f"\n[dim]请编辑 {output} 补充缺失信息，然后运行：[/dim]")
        console.print(
            f"[bold]wx-writer generate --preset hiking --input {output}[/bold]"
        )
    else:
        console.print("\n[green]所有字段已提取完整！[/green]")
        console.print(f"[dim]请检查 {output} 确认信息无误，然后运行：[/dim]")
        console.print(
            f"[bold]wx-writer generate --preset hiking --input {output}[/bold]"
        )


# ---- raw → extract → generate 一步到位 ----


async def _run_raw_to_generate(
    cfg: AppConfig,
    preset: str,
    raw_file: Path,
    prompts_dir: Path,
    examples_dir: Path,
    output: Path | None,
) -> None:
    """从原始文本一步到位：提取 → 确认 → 生成"""
    try:
        raw_text = read_raw_file(raw_file)
    except (FileNotFoundError, ValueError) as e:
        console.print(f"[red]错误：{e}[/red]")
        raise typer.Exit(1) from e

    llm = OpenAICompatLLM(cfg.llm)
    prompt_mgr = PromptManager(prompts_dir, examples_dir)

    console.print(Panel(f"源文件: {raw_file}", title="🔍 第一步：提取信息"))

    with console.status("[bold]AI 正在分析文本..."):
        yaml_text, data, missing_required, missing_recommended = await extract_from_raw(
            raw_text, llm, prompt_mgr
        )

    # 保存提取结果
    extracted_path = raw_file.parent / f"{raw_file.stem}_extracted.yaml"
    extracted_path.write_text(yaml_text, encoding="utf-8")
    console.print(f"[green]提取结果已保存: {extracted_path}[/green]")

    if missing_required:
        console.print("\n[bold red]以下必填字段未提取到：[/bold red]")
        for field in missing_required:
            console.print(f"  [red]✗[/red] {field}")
        console.print(f"\n[yellow]请编辑 {extracted_path} 补充后重新运行：[/yellow]")
        console.print(
            f"[bold]wx-writer generate --preset {preset} "
            f"--input {extracted_path}[/bold]"
        )
        raise typer.Exit(0)

    if missing_recommended:
        console.print("\n[yellow]以下字段建议补充（可选）：[/yellow]")
        for field in missing_recommended:
            console.print(f"  [yellow]○[/yellow] {field}")

    # 让用户确认是否继续
    proceed = typer.confirm(
        f"\n提取结果已保存到 {extracted_path}，是否直接生成文章？"
        "\n（选 N 可先编辑 YAML 再用 --input 生成）",
        default=True,
    )

    if not proceed:
        console.print(
            f"\n[dim]编辑完成后运行：[/dim]\n"
            f"[bold]wx-writer generate --preset {preset} "
            f"--input {extracted_path}[/bold]"
        )
        raise typer.Exit(0)

    # 继续生成
    console.print()
    await _run_preset_from_data(cfg, preset, data, prompts_dir, examples_dir, output)


async def _run_preset_from_data(
    cfg: AppConfig,
    preset: str,
    data: dict[str, Any],
    prompts_dir: Path,
    examples_dir: Path,
    output: Path | None,
) -> None:
    """从已解析的 dict 数据执行 preset pipeline"""
    llm = OpenAICompatLLM(cfg.llm)
    prompt_mgr = PromptManager(prompts_dir, examples_dir)

    pipeline: Pipeline
    ctx: PipelineContext
    topic: str

    if preset == "hiking":
        hiking_input = _parse_hiking_input(data)
        topic = hiking_input.topic
        pipeline = create_hiking_pipeline(llm, prompt_mgr)
        ctx = build_hiking_context(hiking_input)
    else:
        console.print(f"[red]未知 preset: {preset}[/red]")
        raise typer.Exit(1)

    if output is None:
        base_dir = Path.cwd()
        output = _auto_output_path(base_dir, cfg.output_dir, topic)

    console.print(Panel(f"主题: {topic}\n预设: {preset}", title="🚀 第二步：生成文章"))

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

    final = results[-1] if results else None
    if final and final.status == StepStatus.COMPLETED:
        article = final.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(article, encoding="utf-8")
        console.print(f"\n[green]文章已保存到: {output}[/green]")
    else:
        console.print(f"\n[red]生成失败: {final.error if final else '未知错误'}[/red]")
        raise typer.Exit(1)


# ---- preset 执行 ----


def _parse_hiking_input(raw: dict[str, Any]) -> HikingInput:
    """从 YAML dict 解析 HikingInput"""
    itinerary = []
    for day_raw in raw.get("itinerary", []):
        items = [
            ItineraryItem(time=str(it["time"]), desc=it["desc"])
            for it in day_raw.get("items", [])
        ]
        itinerary.append(ItineraryDay(label=day_raw["label"], items=items))

    leader_profiles = [
        LeaderProfile(
            name=lp["name"],
            tagline=lp.get("tagline", ""),
            wechat=lp.get("wechat", ""),
        )
        for lp in raw.get("leader_profiles", [])
    ]

    leader_contacts = [
        LeaderContact(name=lc["name"], wechat=lc["wechat"])
        for lc in raw.get("leader_contacts", [])
    ]

    return HikingInput(
        topic=raw["topic"],
        location=raw["location"],
        date=raw["date"],
        trip_type=raw.get("trip_type", "轻装"),
        highlights=raw.get("highlights", []),
        location_intro=raw.get("location_intro", ""),
        team_size=raw.get("team_size", ""),
        intensity=raw.get("intensity", "★"),
        difficulty=raw.get("difficulty", "★"),
        fun_rating=raw.get("fun_rating", "★★★★★"),
        scenery_rating=raw.get("scenery_rating", "★★★★★"),
        distance=raw.get("distance", ""),
        elevation=raw.get("elevation", ""),
        duration=raw.get("duration", ""),
        notes=raw.get("notes", []),
        itinerary=itinerary,
        leader_profiles=leader_profiles,
        leader_contacts=leader_contacts,
        price_normal=str(raw.get("price_normal", "")),
        price_member=str(raw.get("price_member", "")),
        member_rule=raw.get("member_rule", ""),
        share_rule=raw.get("share_rule", ""),
        fee_included=raw.get("fee_included", []),
        fee_excluded=raw.get("fee_excluded", []),
        signup_deadline=raw.get("signup_deadline", ""),
        signup_note=raw.get("signup_note", ""),
        payment_hours=raw.get("payment_hours", "24小时"),
        refund_policy=raw.get("refund_policy", []),
        extra_requirements=raw.get("extra_requirements", ""),
    )


async def _run_preset(
    cfg: AppConfig,
    preset: str,
    input_file: Path,
    prompts_dir: Path,
    examples_dir: Path,
    output: Path | None,
) -> None:
    """执行 preset 流水线"""
    # 加载 YAML 输入
    with input_file.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    llm = OpenAICompatLLM(cfg.llm)
    prompt_mgr = PromptManager(prompts_dir, examples_dir)

    pipeline: Pipeline
    ctx: PipelineContext
    topic: str

    if preset == "hiking":
        hiking_input = _parse_hiking_input(raw)
        topic = hiking_input.topic
        pipeline = create_hiking_pipeline(llm, prompt_mgr)
        ctx = build_hiking_context(hiking_input)
    else:
        console.print(f"[red]未知 preset: {preset}[/red]")
        raise typer.Exit(1)

    # 自动输出路径
    if output is None:
        base_dir = Path.cwd()
        output = _auto_output_path(base_dir, cfg.output_dir, topic)

    console.print(
        Panel(
            f"主题: {topic}\n预设: {preset}",
            title="🚀 开始生成文章",
        )
    )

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

    final = results[-1] if results else None
    if final and final.status == StepStatus.COMPLETED:
        article = final.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(article, encoding="utf-8")
        console.print(f"\n[green]文章已保存到: {output}[/green]")
    else:
        console.print(f"\n[red]生成失败: {final.error if final else '未知错误'}[/red]")
        raise typer.Exit(1)


# ---- 通用 pipeline 执行 ----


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

    final = results[-1] if results else None
    if final and final.status == StepStatus.COMPLETED:
        article = final.output
        if output:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(article, encoding="utf-8")
            console.print(f"\n[green]文章已保存到: {output}[/green]")
        else:
            console.print("\n")
            console.print(Panel(article, title="📄 生成结果", border_style="green"))
    else:
        console.print(f"\n[red]生成失败: {final.error if final else '未知错误'}[/red]")
        raise typer.Exit(1)


# ---- scrape 子命令 ----


@app.command()
def scrape(
    urls: list[str] = typer.Argument(..., help="微信公众号文章链接，支持多个"),
    config_path: Path | None = typer.Option(
        None, "--config", "-c", help="配置文件路径"
    ),
    examples_dir: Path | None = typer.Option(
        None, "--dir", "-d", help="保存目录（默认使用配置中的 examples_dir）"
    ),
    show: bool = typer.Option(False, "--show", help="爬取后在终端显示文章内容"),
) -> None:
    """爬取微信公众号文章，保存为示例供生成时参考"""
    cfg = AppConfig.load(config_path)
    base_dir = config_path.parent if config_path else Path.cwd()
    save_dir = examples_dir or _resolve_dir(base_dir, cfg.examples_dir)

    asyncio.run(_run_scrape(urls, save_dir, show))


async def _run_scrape(urls: list[str], save_dir: Path, show: bool) -> None:
    success_count = 0
    for url in urls:
        console.print(f"\n[bold]正在爬取:[/bold] {url}")
        try:
            article = await scrape_wx_article(url)
            filepath = save_article_as_example(article, save_dir)
            success_count += 1
            console.print(f"  [green]标题:[/green] {article.title}")
            console.print(f"  [green]公众号:[/green] {article.account}")
            console.print(f"  [green]字数:[/green] {len(article.content)} 字")
            console.print(f"  [green]已保存:[/green] {filepath}")
            if show:
                console.print()
                console.print(
                    Panel(
                        article.content[:2000]
                        + ("..." if len(article.content) > 2000 else ""),
                        title=article.title,
                        border_style="cyan",
                    )
                )
        except Exception as e:
            console.print(f"  [red]爬取失败:[/red] {e}")

    console.print(f"\n[bold]完成:[/bold] 成功 {success_count}/{len(urls)} 篇")


@app.command()
def web(
    host: str = typer.Option("127.0.0.1", "--host", "-h", help="监听地址"),
    port: int = typer.Option(8000, "--port", "-p", help="监听端口"),
) -> None:
    """启动交互式 Web 界面"""
    import uvicorn

    console.print(
        Panel(
            f"Web 界面启动中...\n"
            f"地址: [bold]http://{host}:{port}[/bold]\n"
            f"按 Ctrl+C 停止",
            title="🌐 交互式 Web 界面",
        )
    )
    uvicorn.run("wx_writer.api:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
