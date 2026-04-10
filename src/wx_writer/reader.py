"""文件读取模块

支持从多种格式读取文本内容：
- .txt / .md — 直接读取
- .pdf — 使用 pymupdf 提取文本
"""

from __future__ import annotations

from pathlib import Path

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf"}


def read_raw_file(path: Path) -> str:
    """
    读取文件内容，根据扩展名自动选择解析方式。

    Raises:
        ValueError: 不支持的文件格式
        FileNotFoundError: 文件不存在
    """
    if not path.exists():
        msg = f"文件不存在: {path}"
        raise FileNotFoundError(msg)

    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        msg = (
            f"不支持的文件格式: {ext}，支持: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
        raise ValueError(msg)

    if ext == ".pdf":
        return _read_pdf(path)
    return path.read_text(encoding="utf-8")


def _read_pdf(path: Path) -> str:
    """使用 pymupdf 提取 PDF 中的文本"""
    import pymupdf

    text_parts: list[str] = []
    with pymupdf.open(str(path)) as doc:
        for page in doc:
            text = page.get_text()
            if text.strip():
                text_parts.append(text.strip())

    if not text_parts:
        msg = f"PDF 文件中未提取到文本内容: {path}"
        raise ValueError(msg)

    return "\n\n".join(text_parts)
