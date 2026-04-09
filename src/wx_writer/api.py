"""FastAPI Web 入口"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from wx_writer.config import AppConfig
from wx_writer.llm.openai_compat import OpenAICompatLLM
from wx_writer.pipeline.article import (
    ArticleInput,
    build_context,
    create_article_pipeline,
)
from wx_writer.pipeline.base import StepResult, StepStatus
from wx_writer.prompts import PromptManager
from wx_writer.scraper import save_article_as_example, scrape_wx_article

app = FastAPI(title="微信公众号文章生成 Agent", version="0.1.0")

# 全局配置，启动时加载
_cfg: AppConfig | None = None
_llm: OpenAICompatLLM | None = None
_prompt_mgr: PromptManager | None = None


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


@app.on_event("startup")
async def startup() -> None:
    global _cfg, _llm, _prompt_mgr
    _cfg = AppConfig.load()
    _llm = OpenAICompatLLM(_cfg.llm)
    base_dir = Path.cwd()
    _prompt_mgr = PromptManager(
        base_dir / _cfg.prompts_dir,
        base_dir / _cfg.examples_dir,
    )


@app.post("/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest) -> GenerateResponse:
    """生成微信公众号文章"""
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


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# ---- 爬取相关 ----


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


@app.post("/scrape", response_model=ScrapeResponse)
async def scrape(req: ScrapeRequest) -> ScrapeResponse:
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
