"""Prompt 模板管理

使用 Jinja2 模板引擎，支持：
- 从文件加载模板
- 注入示例文章（few-shot）
- 动态变量渲染
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape


class PromptManager:
    """管理所有 Prompt 模板"""

    def __init__(self, prompts_dir: str | Path, examples_dir: str | Path) -> None:
        self._prompts_dir = Path(prompts_dir)
        self._examples_dir = Path(examples_dir)
        self._env = Environment(
            loader=FileSystemLoader(str(self._prompts_dir)),
            autoescape=select_autoescape(disabled_extensions=("j2",)),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(self, template_name: str, **kwargs) -> str:
        """渲染指定模板"""
        tpl = self._env.get_template(template_name)
        # 自动注入示例文章
        if "examples" not in kwargs:
            kwargs["examples"] = self._load_examples()
        return tpl.render(**kwargs)

    def _load_examples(self) -> list[str]:
        """加载 examples 目录下所有 .md / .txt 文件作为示例"""
        if not self._examples_dir.exists():
            return []
        examples = []
        for ext in ("*.md", "*.txt"):
            for f in sorted(self._examples_dir.glob(ext)):
                examples.append(f.read_text(encoding="utf-8"))
        return examples
