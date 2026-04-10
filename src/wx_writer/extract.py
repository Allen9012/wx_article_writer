"""信息提取模块

从非结构化文本中提取徒步活动信息，输出为 YAML。
支持校验必填字段并标注缺失项。
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from wx_writer.llm.base import BaseLLM
from wx_writer.prompts import PromptManager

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
