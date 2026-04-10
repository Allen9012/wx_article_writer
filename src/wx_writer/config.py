"""配置管理模块"""

from __future__ import annotations

from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    """LLM 调用配置，兼容所有 OpenAI 协议的国内模型"""

    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = ""
    model: str = "deepseek-chat"
    temperature: float = 0.7
    max_tokens: int = 4096


class ArticleConfig(BaseModel):
    """文章生成相关配置"""

    default_style: str = "formal"
    min_words: int = 800
    max_words: int = 2000


class AppConfig(BaseModel):
    """应用全局配置"""

    llm: LLMConfig = Field(default_factory=LLMConfig)
    article: ArticleConfig = Field(default_factory=ArticleConfig)
    examples_dir: str = "examples"
    output_dir: str = "output"
    prompts_dir: str = "prompts"

    @classmethod
    def from_yaml(cls, path: str | Path) -> Self:
        """从 YAML 文件加载配置"""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"配置文件不存在: {path}")
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return cls.model_validate(raw)

    @classmethod
    def load(cls, config_path: str | Path | None = None) -> Self:
        """
        加载配置，优先级：
        1. 显式指定的路径
        2. 当前目录下的 config.yaml
        3. 全部使用默认值
        """
        if config_path:
            return cls.from_yaml(config_path)

        default_path = Path("config.yaml")
        if default_path.exists():
            return cls.from_yaml(default_path)

        return cls()
