"""微信公众号文章爬取模块

支持从 mp.weixin.qq.com 链接抓取文章的标题、作者、正文等内容，
并保存为 Markdown 格式供 Pipeline few-shot 使用。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup, Tag


@dataclass
class ScrapedArticle:
    """爬取到的文章结构"""

    url: str
    title: str = ""
    author: str = ""
    account: str = ""  # 公众号名称
    publish_time: str = ""
    content: str = ""  # 纯文本正文
    content_html: str = ""  # 原始 HTML 正文
    metadata: dict[str, str] = field(default_factory=dict)

    def to_markdown(self) -> str:
        """转换为 Markdown 格式，用于保存为示例文章"""
        parts = [f"# {self.title}", ""]
        if self.account or self.author:
            info_parts = []
            if self.account:
                info_parts.append(f"公众号: {self.account}")
            if self.author:
                info_parts.append(f"作者: {self.author}")
            if self.publish_time:
                info_parts.append(f"发布时间: {self.publish_time}")
            parts.append("> " + " | ".join(info_parts))
            parts.append("")
        parts.append(self.content)
        return "\n".join(parts)


def _validate_wx_url(url: str) -> bool:
    """校验是否为微信公众号文章链接"""
    parsed = urlparse(url)
    return parsed.hostname in ("mp.weixin.qq.com",)


def _clean_text(text: str) -> str:
    """清理文本：合并多余空行、去除首尾空白"""
    # 合并连续空行为最多两个换行
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_text_from_element(element: Tag) -> str:
    """
    从 HTML 元素中提取结构化文本。

    保留段落分隔、列表结构，去除脚本和样式。
    """
    # 移除不需要的标签
    for tag in element.find_all(["script", "style", "noscript"]):
        tag.decompose()

    lines: list[str] = []

    for child in element.descendants:
        if isinstance(child, str):
            text = child.strip()
            if text:
                lines.append(text)
        elif isinstance(child, Tag):
            # 块级元素前后加换行
            if child.name in (
                "p",
                "div",
                "section",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
                "blockquote",
                "ul",
                "ol",
                "li",
                "br",
                "hr",
            ):
                lines.append("\n")
                # 标题加 Markdown 标记
                if child.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    level = int(child.name[1])
                    heading_text = child.get_text(strip=True)
                    if heading_text:
                        lines.append(f"\n{'#' * (level + 1)} {heading_text}\n")
                # 列表项加标记
                elif child.name == "li":
                    li_text = child.get_text(strip=True)
                    if li_text:
                        lines.append(f"- {li_text}")
                # hr 转分隔线
                elif child.name == "hr":
                    lines.append("\n---\n")

    raw = "".join(lines)
    # 去掉重复的标题文本（descendants 遍历会导致标题内容重复）
    # 通过正则去重连续相同行
    raw = re.sub(r"^(.+)\n\1$", r"\1", raw, flags=re.MULTILINE)
    return _clean_text(raw)


async def scrape_wx_article(url: str, *, timeout: float = 30.0) -> ScrapedArticle:
    """
    爬取微信公众号文章。

    Args:
        url: 微信公众号文章链接（mp.weixin.qq.com）
        timeout: 请求超时时间（秒）

    Returns:
        ScrapedArticle 对象

    Raises:
        ValueError: URL 不是微信公众号链接
        httpx.HTTPError: 网络请求失败
    """
    if not _validate_wx_url(url):
        raise ValueError(f"不是有效的微信公众号链接: {url}")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "lxml")
    article = ScrapedArticle(url=url)

    # 标题
    title_el = soup.find("h1", id="activity-name") or soup.find(
        "h1", class_="rich_media_title"
    )
    if title_el:
        article.title = title_el.get_text(strip=True)

    # 公众号名称
    account_el = soup.find("a", id="js_name") or soup.find("span", id="js_name")
    if account_el:
        article.account = account_el.get_text(strip=True)

    # 作者 —— 优先取 js_author_name，回退到 rich_media_meta_text（排除公众号名称）
    author_el = soup.find(id="js_author_name")
    if author_el:
        author_text = author_el.get_text(strip=True)
        if author_text and author_text != article.account:
            article.author = author_text
    if not article.author:
        for meta_el in soup.find_all("span", class_="rich_media_meta_text"):
            text = meta_el.get_text(strip=True)
            # 排除公众号名称本身及其重复拼接
            if text and text.replace(article.account, "").strip():
                article.author = text
                break

    # 发布时间 —— 微信把时间戳藏在 script 里
    publish_time_el = soup.find("em", id="publish_time")
    if publish_time_el:
        article.publish_time = publish_time_el.get_text(strip=True)
    else:
        # 尝试从 script 中提取
        time_match = re.search(r"var\s+ct\s*=\s*\"(\d+)\"", resp.text)
        if time_match:
            ts = int(time_match.group(1))
            article.publish_time = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))

    # 正文
    content_el = soup.find("div", id="js_content") or soup.find(
        "div", class_="rich_media_content"
    )
    if content_el and isinstance(content_el, Tag):
        article.content_html = str(content_el)
        article.content = _extract_text_from_element(content_el)

    return article


def save_article_as_example(
    article: ScrapedArticle,
    examples_dir: str | Path,
) -> Path:
    """
    将爬取的文章保存到 examples 目录。

    文件名格式：{序号}_{标题前20字}.md
    """
    examples_dir = Path(examples_dir)
    examples_dir.mkdir(parents=True, exist_ok=True)

    # 生成安全的文件名
    safe_title = re.sub(r"[^\w\u4e00-\u9fff]", "_", article.title or "untitled")[:20]
    # 找到下一个序号
    existing = list(examples_dir.glob("*.md"))
    next_idx = len(existing) + 1
    filename = f"{next_idx:03d}_{safe_title}.md"

    filepath = examples_dir / filename
    filepath.write_text(article.to_markdown(), encoding="utf-8")
    return filepath
