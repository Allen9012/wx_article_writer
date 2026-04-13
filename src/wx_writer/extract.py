"""信息提取模块

从多种格式的输入中提取徒步活动信息，输出为结构化数据。
支持：YAML 直接解析、Markdown/PDF/TXT 经 LLM 提取。
校验必填字段并标注缺失项。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from wx_writer.llm.base import BaseLLM
from wx_writer.prompts import PromptManager
from wx_writer.reader import read_raw_file

# 必填字段及其中文提示
REQUIRED_FIELDS: dict[str, str] = {
    "topic": "活动主题",
    "location": "地点",
    "date": "时间",
    "highlights": "活动亮点",
    "price_normal": "常规价",
    "signup_deadline": "报名截止时间",
    "leader_profiles": "领队信息",
}

# 建议填写的字段
RECOMMENDED_FIELDS: dict[str, str] = {
    "price_member": "馒头价/集赞价",
    "team_size": "出队人数",
    "distance": "徒步里程",
    "itinerary": "行程安排",
    "leader_contacts": "领队微信",
    "location_intro": "目的地背景介绍",
    "fee_included": "额外费用包含项（住宿/餐食/向导等）",
}

# 所有字段的元信息，用于 Web 表单动态渲染
FIELD_META: dict[str, dict[str, Any]] = {
    # 必填 - 简单文本
    "topic": {"label": "活动主题", "type": "text", "required": True},
    "location": {"label": "地点", "type": "text", "required": True},
    "date": {"label": "时间", "type": "text", "required": True},
    "price_normal": {"label": "常规价", "type": "text", "required": True},
    "signup_deadline": {"label": "报名截止时间", "type": "text", "required": True},
    # 必填 - 列表/复杂
    "highlights": {"label": "活动亮点", "type": "list", "required": True},
    "leader_profiles": {
        "label": "领队信息",
        "type": "object_list",
        "required": True,
        "fields": {"name": "姓名", "tagline": "一句话人设"},
    },
    # 建议填写
    "price_member": {"label": "馒头价/集赞价", "type": "text", "required": False},
    "team_size": {"label": "出队人数", "type": "text", "required": False},
    "distance": {"label": "徒步里程", "type": "text", "required": False},
    "location_intro": {
        "label": "目的地背景介绍",
        "type": "textarea",
        "required": False,
    },
    "leader_contacts": {
        "label": "领队微信",
        "type": "object_list",
        "required": False,
        "fields": {"name": "姓名", "wechat": "微信号"},
    },
    "fee_included": {
        "label": "费用包含项",
        "type": "list",
        "required": False,
    },
    "itinerary": {
        "label": "行程安排",
        "type": "itinerary",
        "required": False,
    },
}


@dataclass
class ExtractionResult:
    """统一的提取结果"""

    data: dict[str, Any]
    yaml_text: str
    missing_required: list[str] = field(default_factory=list)
    missing_recommended: list[str] = field(default_factory=list)
    source_format: str = ""  # yaml / markdown / pdf / txt

    @property
    def is_complete(self) -> bool:
        """所有必填字段是否已填写"""
        return len(self.missing_required) == 0

    def missing_field_keys(self) -> list[str]:
        """返回缺失字段的 key 列表（必填 + 建议）"""
        keys: list[str] = []
        for item in self.missing_required:
            # 格式: "活动主题（topic）"
            match = re.search(r"（(\w+)）", item)
            if match:
                keys.append(match.group(1))
        for item in self.missing_recommended:
            match = re.search(r"（(\w+)）", item)
            if match:
                keys.append(match.group(1))
        return keys

    def merge_supplement(self, supplement: dict[str, Any]) -> None:
        """合并用户补充的数据，并重新校验"""
        for key, value in supplement.items():
            if value is not None and value != "" and value != []:
                self.data[key] = value
        self.missing_required, self.missing_recommended = validate_extracted(self.data)
        self.yaml_text = yaml.dump(
            self.data, allow_unicode=True, default_flow_style=False, sort_keys=False
        )


def _extract_yaml_block(text: str) -> str:
    """从 LLM 输出中提取 YAML 代码块"""
    # 尝试匹配 ```yaml ... ``` 代码块
    match = re.search(r"```ya?ml\s*\n(.*?)```", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    # 没有代码块标记，整段当 YAML 处理
    return text.strip()


def _is_empty(value: Any) -> bool:
    """判断字段值是否为空"""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == "" or value.strip() == '""'
    if isinstance(value, list):
        return len(value) == 0 or all(
            _is_empty(item)
            if not isinstance(item, dict)
            else all(_is_empty(v) for v in item.values())
            for item in value
        )
    return False


def validate_extracted(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """
    校验提取结果，返回 (缺失必填字段提示, 缺失建议字段提示)
    """
    missing_required = []
    missing_recommended = []

    for field, label in REQUIRED_FIELDS.items():
        if _is_empty(data.get(field)):
            missing_required.append(f"{label}（{field}）")

    for field, label in RECOMMENDED_FIELDS.items():
        if _is_empty(data.get(field)):
            missing_recommended.append(f"{label}（{field}）")

    return missing_required, missing_recommended


def mark_missing_fields(yaml_text: str, data: dict[str, Any]) -> str:
    """在 YAML 文本中为缺失的必填字段添加 TODO 标注"""
    missing_required, _ = validate_extracted(data)
    if not missing_required:
        return yaml_text

    lines = yaml_text.split("\n")
    result = []
    missing_keys = {item.split("（")[1].rstrip("）") for item in missing_required}

    for line in lines:
        # 检查这行是否是缺失字段的 key
        for key in missing_keys:
            if re.match(rf"^{key}\s*:", line):
                # 检查上一行是否已有 TODO 标注
                if not result or "# TODO" not in result[-1]:
                    result.append(f"# TODO: 请补充 - {REQUIRED_FIELDS.get(key, key)}")
                break
        result.append(line)

    return "\n".join(result)


async def extract_from_raw(
    raw_text: str,
    llm: BaseLLM,
    prompt_mgr: PromptManager,
) -> tuple[str, dict[str, Any], list[str], list[str]]:
    """
    从非结构化文本提取信息。

    Returns:
        (yaml_text, parsed_data, missing_required, missing_recommended)
    """
    prompt = prompt_mgr.render(
        "presets/hiking/extract.j2",
        raw_text=raw_text,
        examples=[],  # extract 不需要注入示例文章
    )

    output = await llm.generate(
        prompt,
        system=(
            "你是一个精确的信息提取助手。从用户提供的非结构化文本中"
            "提取徒步活动的结构化信息，输出为 YAML 格式。"
            "只提取文本中明确提到的信息，不要编造任何内容。"
        ),
    )

    yaml_text = _extract_yaml_block(output)
    data = yaml.safe_load(yaml_text) or {}
    missing_required, missing_recommended = validate_extracted(data)

    # 标注缺失字段
    yaml_text = mark_missing_fields(yaml_text, data)

    return yaml_text, data, missing_required, missing_recommended


def _detect_format(path: Path) -> str:
    """根据文件扩展名判断格式"""
    ext = path.suffix.lower()
    format_map = {
        ".yaml": "yaml",
        ".yml": "yaml",
        ".md": "markdown",
        ".pdf": "pdf",
        ".txt": "txt",
    }
    return format_map.get(ext, "txt")


def _try_parse_yaml(text: str) -> dict[str, Any] | None:
    """尝试将文本解析为 YAML，失败返回 None"""
    try:
        data = yaml.safe_load(text)
        if isinstance(data, dict) and "topic" in data:
            return data
    except yaml.YAMLError:
        pass
    return None


async def resolve_input(
    source: str | Path,
    llm: BaseLLM | None = None,
    prompt_mgr: PromptManager | None = None,
    *,
    raw_text: str | None = None,
) -> ExtractionResult:
    """
    统一输入解析入口。

    Args:
        source: 文件路径，或 "direct" 表示直接传入文本
        llm: LLM 实例（非 YAML 格式时必须提供）
        prompt_mgr: Prompt 管理器（非 YAML 格式时必须提供）
        raw_text: 直接传入的文本内容（source="direct" 时使用）

    Returns:
        ExtractionResult 包含提取数据、缺失字段等信息
    """
    path = Path(source) if source != "direct" else None

    # 1. 读取内容
    if raw_text is not None:
        text = raw_text
        fmt = "txt"
        # 尝试判断是否为 YAML 内容
        if _try_parse_yaml(text) is not None:
            fmt = "yaml"
    elif path is not None:
        fmt = _detect_format(path)
        if not path.exists():
            msg = f"文件不存在: {path}"
            raise FileNotFoundError(msg)
        # YAML 文件直接读取（reader 不支持 .yaml 扩展名）
        if fmt == "yaml":
            text = path.read_text(encoding="utf-8")
        else:
            text = read_raw_file(path)
    else:
        msg = "必须提供 source 路径或 raw_text"
        raise ValueError(msg)

    # 2. 根据格式处理
    if fmt == "yaml":
        data = _try_parse_yaml(text)
        if data is None:
            msg = "YAML 解析失败"
            raise ValueError(msg)
        missing_required, missing_recommended = validate_extracted(data)
        yaml_text = mark_missing_fields(
            yaml.dump(
                data, allow_unicode=True, default_flow_style=False, sort_keys=False
            ),
            data,
        )
        return ExtractionResult(
            data=data,
            yaml_text=yaml_text,
            missing_required=missing_required,
            missing_recommended=missing_recommended,
            source_format=fmt,
        )

    # 非 YAML 格式，需要 LLM 提取
    if llm is None or prompt_mgr is None:
        msg = "非 YAML 格式的输入需要提供 llm 和 prompt_mgr 参数"
        raise ValueError(msg)

    yaml_text, data, missing_required, missing_recommended = await extract_from_raw(
        text, llm, prompt_mgr
    )
    return ExtractionResult(
        data=data,
        yaml_text=yaml_text,
        missing_required=missing_required,
        missing_recommended=missing_recommended,
        source_format=fmt,
    )
