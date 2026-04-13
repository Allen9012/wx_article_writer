"""FastAPI Web 入口

包含两部分：
1. JSON API（/api/*）—— 原有的程序化接口
2. Web UI（/）—— 交互式页面，支持文件上传、信息提取、缺失字段补全、一键生成
"""

from __future__ import annotations

import json
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader
from pydantic import BaseModel, Field

from wx_writer.config import AppConfig
from wx_writer.extract import (
    FIELD_META,
    ExtractionResult,
    resolve_input,
    validate_extracted,
)
from wx_writer.llm.openai_compat import OpenAICompatLLM
from wx_writer.pipeline.article import (
    ArticleInput,
    build_context,
    create_article_pipeline,
)
from wx_writer.pipeline.base import Pipeline, PipelineContext, StepResult, StepStatus
from wx_writer.pipeline.hiking import (
    build_hiking_context,
    create_hiking_pipeline,
    parse_hiking_input,
)
from wx_writer.prompts import PromptManager
from wx_writer.scraper import save_article_as_example, scrape_wx_article

app = FastAPI(title="微信公众号文章生成 Agent", version="0.1.0")

# ---- 全局状态 ----

_cfg: AppConfig | None = None
_llm: OpenAICompatLLM | None = None
_prompt_mgr: PromptManager | None = None
_jinja_env: Environment | None = None

# 会话存储：session_id -> ExtractionResult
# 用于在"提取 → 补全 → 生成"多步流程中保持状态
_sessions: dict[str, ExtractionResult] = {}


# ---- 启动 ----


@app.on_event("startup")
async def startup() -> None:
    global _cfg, _llm, _prompt_mgr, _jinja_env
    _cfg = AppConfig.load()
    _llm = OpenAICompatLLM(_cfg.llm)
    base_dir = Path.cwd()
    _prompt_mgr = PromptManager(
        base_dir / _cfg.prompts_dir,
        base_dir / _cfg.examples_dir,
    )
    # Jinja2 模板引擎（Web UI 用）
    templates_dir = Path(__file__).parent / "templates"
    _jinja_env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=True,
    )


def _render(template_name: str, **kwargs: Any) -> HTMLResponse:
    """渲染 Jinja2 模板"""
    if not _jinja_env:
        raise HTTPException(status_code=500, detail="模板引擎未初始化")
    tpl = _jinja_env.get_template(template_name)
    return HTMLResponse(tpl.render(**kwargs))


# ---- Web UI 路由 ----


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    """首页：文件上传"""
    return _render("index.html")


@app.post("/upload", response_class=HTMLResponse)
async def upload(file: UploadFile = File(...)) -> HTMLResponse:
    """
    上传文件 → LLM 提取 → 返回预览 + 补全表单。
    HTMX 会把返回的 HTML 片段插入页面。
    """
    if not _llm or not _prompt_mgr:
        return _render("_error.html", message="服务未初始化，请检查配置")

    # 保存上传文件到临时目录
    suffix = Path(file.filename or "upload.txt").suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        result = await resolve_input(tmp_path, llm=_llm, prompt_mgr=_prompt_mgr)
    except Exception as e:
        return _render("_error.html", message=f"提取失败: {e}")
    finally:
        tmp_path.unlink(missing_ok=True)

    # 存入会话
    session_id = uuid.uuid4().hex[:12]
    _sessions[session_id] = result

    return _render(
        "_review.html",
        session_id=session_id,
        result=result,
        field_meta=FIELD_META,
        filename=file.filename,
    )


@app.post("/supplement", response_class=HTMLResponse)
async def supplement(request: Request) -> HTMLResponse:
    """
    接收用户补全的表单数据，合并到提取结果中。
    如果仍有必填缺失，返回更新后的表单；否则进入生成确认。
    """
    form = await request.form()
    session_id = str(form.get("session_id", ""))
    result = _sessions.get(session_id)
    if not result:
        return _render("_error.html", message="会话已过期，请重新上传文件")

    # 从表单中收集补充数据
    supplement_data: dict[str, Any] = {}
    for key in form.keys():
        if key == "session_id":
            continue
        raw_value = form.get(key, "")
        meta = FIELD_META.get(key)
        if meta and meta["type"] == "list":
            # 列表字段：按换行分割
            supplement_data[key] = [
                line.strip() for line in str(raw_value).split("\n") if line.strip()
            ]
        elif meta and meta["type"] == "object_list":
            # 复杂对象列表：从 JSON 解析
            try:
                supplement_data[key] = json.loads(str(raw_value))
            except json.JSONDecodeError:
                pass
        else:
            supplement_data[key] = str(raw_value).strip()

    result.merge_supplement(supplement_data)

    if not result.is_complete:
        return _render(
            "_review.html",
            session_id=session_id,
            result=result,
            field_meta=FIELD_META,
            filename="(已上传)",
        )

    # 所有必填字段已齐全，显示确认页
    return _render(
        "_confirm.html",
        session_id=session_id,
        result=result,
    )


@app.post("/generate-article", response_class=HTMLResponse)
async def generate_article(request: Request) -> HTMLResponse:
    """从完整数据生成文章"""
    form = await request.form()
    session_id = str(form.get("session_id", ""))
    preset = str(form.get("preset", "hiking"))
    result = _sessions.get(session_id)

    if not result:
        return _render("_error.html", message="会话已过期，请重新上传文件")
    if not _llm or not _prompt_mgr or not _cfg:
        return _render("_error.html", message="服务未初始化")

    try:
        pipeline: Pipeline
        ctx: PipelineContext

        if preset == "hiking":
            hiking_input = parse_hiking_input(result.data)
            pipeline = create_hiking_pipeline(_llm, _prompt_mgr)
            ctx = build_hiking_context(hiking_input)
        else:
            return _render("_error.html", message=f"未知 preset: {preset}")

        results: list[StepResult] = await pipeline.run(ctx)
        final = results[-1] if results else None

        if final and final.status == StepStatus.COMPLETED:
            article = final.output
            # 保存到 output 目录
            base_dir = Path.cwd()
            output_dir = base_dir / _cfg.output_dir
            output_dir.mkdir(parents=True, exist_ok=True)
            topic = result.data.get("topic", "untitled")
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            safe_topic = re.sub(r"[^\w\u4e00-\u9fff]", "_", topic)[:30]
            output_path = output_dir / f"{timestamp}_{safe_topic}.md"
            output_path.write_text(article, encoding="utf-8")

            # 清理会话
            _sessions.pop(session_id, None)

            return _render(
                "_result.html",
                article=article,
                output_path=str(output_path),
                steps=[
                    {"name": r.step_name, "status": r.status.value} for r in results
                ],
            )

        error_msg = final.error if final else "未知错误"
        return _render("_error.html", message=f"生成失败: {error_msg}")

    except Exception as e:
        return _render("_error.html", message=f"生成过程出错: {e}")


# ---- JSON API（保留原有接口，路径迁移到 /api/*） ----


class GenerateRequest(BaseModel):
    """文章生成请求"""

    topic: str = Field(..., description="文章主题")
    key_points: list[str] | None = Field(default=None, description="关键要点")
    background: str = Field(default="", description="背景资料")
    style: str = Field(default="formal", description="写作风格")
    target_words: int = Field(default=1500, description="目标字数")
    extra_requirements: str = Field(default="", description="额外要求")


class StepOutput(BaseModel):
    """单步输出"""

    step_name: str
    status: str
    output: str = ""
    error: str = ""


class GenerateResponse(BaseModel):
    """文章生成响应"""

    article: str = Field(default="", description="最终文章")
    steps: list[StepOutput] = Field(default_factory=list, description="各步骤输出")


@app.post("/api/generate", response_model=GenerateResponse)
async def api_generate(req: GenerateRequest) -> GenerateResponse:
    """生成微信公众号文章（JSON API）"""
    if not _llm or not _prompt_mgr:
        raise HTTPException(status_code=500, detail="服务未初始化")

    article_input = ArticleInput(
        topic=req.topic,
        key_points=req.key_points,
        background=req.background,
        style=req.style,
        target_words=req.target_words,
        extra_requirements=req.extra_requirements,
    )

    pipeline = create_article_pipeline(_llm, _prompt_mgr)
    ctx = build_context(article_input)
    results: list[StepResult] = await pipeline.run(ctx)

    steps = [
        StepOutput(
            step_name=r.step_name,
            status=r.status.value,
            output=r.output,
            error=r.error,
        )
        for r in results
    ]

    final = results[-1] if results else None
    if final and final.status == StepStatus.COMPLETED:
        return GenerateResponse(article=final.output, steps=steps)

    error_msg = final.error if final else "未知错误"
    raise HTTPException(status_code=500, detail=f"生成失败: {error_msg}")


@app.get("/api/health")
async def api_health() -> dict[str, str]:
    return {"status": "ok"}


# ---- 爬取 API ----


class ScrapeRequest(BaseModel):
    """文章爬取请求"""

    urls: list[str] = Field(..., description="微信公众号文章链接列表")
    save: bool = Field(default=True, description="是否保存到 examples 目录")


class ScrapedArticleResponse(BaseModel):
    """单篇爬取结果"""

    url: str
    title: str = ""
    account: str = ""
    author: str = ""
    word_count: int = 0
    content: str = ""
    saved_path: str = ""
    error: str = ""


class ScrapeResponse(BaseModel):
    """爬取响应"""

    articles: list[ScrapedArticleResponse] = Field(default_factory=list)
    success_count: int = 0
    total: int = 0


@app.post("/api/scrape", response_model=ScrapeResponse)
async def api_scrape(req: ScrapeRequest) -> ScrapeResponse:
    """爬取微信公众号文章并保存为示例"""
    if not _cfg:
        raise HTTPException(status_code=500, detail="服务未初始化")

    examples_dir = Path.cwd() / _cfg.examples_dir
    articles: list[ScrapedArticleResponse] = []
    success_count = 0

    for url in req.urls:
        try:
            article = await scrape_wx_article(url)
            saved_path = ""
            if req.save:
                filepath = save_article_as_example(article, examples_dir)
                saved_path = str(filepath)
            success_count += 1
            articles.append(
                ScrapedArticleResponse(
                    url=url,
                    title=article.title,
                    account=article.account,
                    author=article.author,
                    word_count=len(article.content),
                    content=article.content,
                    saved_path=saved_path,
                )
            )
        except Exception as e:
            articles.append(ScrapedArticleResponse(url=url, error=str(e)))

    return ScrapeResponse(
        articles=articles,
        success_count=success_count,
        total=len(req.urls),
    )
