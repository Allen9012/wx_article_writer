"""徒步招募推送生成流水线

三步流程：
1. 亮点文案（HighlightsStep）—— 为每个活动亮点生成吸引人的文案
2. 全文组装（AssembleStep）  —— 将亮点文案 + 结构化信息组装成完整推送
3. 润色排版（PolishStep）    —— 统一风格、优化措辞和排版
"""

from __future__ import annotations

from dataclasses import dataclass, field

from wx_writer.llm.base import BaseLLM
from wx_writer.prompts import PromptManager

from .base import Pipeline, PipelineContext, PipelineStep, StepResult, StepStatus


@dataclass
class ItineraryItem:
    """行程中的单个时间点"""

    time: str
    desc: str


@dataclass
class ItineraryDay:
    """单日行程"""

    label: str  # e.g. "D1 7.26（周六）"
    items: list[ItineraryItem] = field(default_factory=list)


@dataclass
class LeaderProfile:
    """领队信息"""

    name: str
    tagline: str  # 一句话人设
    wechat: str = ""


@dataclass
class LeaderContact:
    """领队联系方式"""

    name: str
    wechat: str


@dataclass
class HikingInput:
    """徒步招募推送的结构化输入"""

    # 基本信息
    topic: str  # 活动主题/标题
    location: str  # 地点
    date: str  # 时间
    trip_type: str = "轻装"  # 类型：轻装/重装/单日

    # 亮点（核心吸引力）
    highlights: list[str] = field(default_factory=list)
    location_intro: str = ""  # 目的地背景介绍

    # 活动信息卡
    team_size: str = ""  # e.g. "18人出队"
    intensity: str = "★"  # 线路强度
    difficulty: str = "★"  # 线路难度
    fun_rating: str = "★★★★★"  # 趣味程度
    scenery_rating: str = "★★★★★"  # 风景指数
    distance: str = ""  # 徒步里程
    elevation: str = ""  # 爬升
    duration: str = ""  # 预计用时
    notes: list[str] = field(default_factory=list)  # 注意事项

    # 行程
    itinerary: list[ItineraryDay] = field(default_factory=list)

    # 领队
    leader_profiles: list[LeaderProfile] = field(default_factory=list)
    leader_contacts: list[LeaderContact] = field(default_factory=list)

    # 费用
    price_normal: str = ""  # 常规价
    price_member: str = ""  # 馒头价
    member_rule: str = ""  # 馒头价说明
    share_rule: str = ""  # 转发/集赞规则
    fee_included: list[str] = field(default_factory=list)
    fee_excluded: list[str] = field(default_factory=list)

    # 报名
    signup_deadline: str = ""
    signup_note: str = ""
    payment_hours: str = "24小时"
    refund_policy: list[str] = field(default_factory=list)

    # 额外要求
    extra_requirements: str = ""


class HighlightsStep(PipelineStep):
    """第一步：亮点文案生成"""

    name = "highlights"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        raw = ctx.raw_input
        prompt = self._prompt_mgr.render(
            "presets/hiking/highlights.j2",
            topic=raw["topic"],
            location=raw["location"],
            date=raw["date"],
            trip_type=raw.get("trip_type", "轻装"),
            highlights=raw.get("highlights", []),
            location_intro=raw.get("location_intro", ""),
            extra_requirements=raw.get("extra_requirements", ""),
        )
        output = await self._llm.generate(
            prompt,
            system=(
                "你是「脆弱馒头冷藏室」的文案写手，擅长用轻松活泼的语气"
                "撰写户外活动招募推送。你的文案有画面感、代入感，"
                "能让读者看完就想报名。"
            ),
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


class AssembleStep(PipelineStep):
    """第二步：全文组装"""

    name = "assemble"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        raw = ctx.raw_input
        highlights_copy = ctx.step_outputs.get("highlights", "")

        # 构建亮点摘要（用于信息卡）
        highlights_summary = "、".join(raw.get("highlights", []))

        # 构建领队名字列表
        leaders = " ".join(p["name"] for p in raw.get("leader_profiles", []))

        prompt = self._prompt_mgr.render(
            "presets/hiking/assemble.j2",
            # 基本信息
            topic=raw["topic"],
            location=raw["location"],
            date=raw["date"],
            trip_type=raw.get("trip_type", "轻装"),
            location_intro=raw.get("location_intro", ""),
            # 亮点
            highlights_copy=highlights_copy,
            highlights_summary=highlights_summary,
            leaders=leaders,
            # 信息卡
            team_size=raw.get("team_size", ""),
            intensity=raw.get("intensity", "★"),
            difficulty=raw.get("difficulty", "★"),
            fun_rating=raw.get("fun_rating", "★★★★★"),
            scenery_rating=raw.get("scenery_rating", "★★★★★"),
            distance=raw.get("distance", ""),
            elevation=raw.get("elevation", ""),
            duration=raw.get("duration", ""),
            notes=raw.get("notes", []),
            # 行程
            itinerary=raw.get("itinerary", []),
            # 领队
            leader_profiles=raw.get("leader_profiles", []),
            leader_contacts=raw.get("leader_contacts", []),
            # 费用
            price_normal=raw.get("price_normal", ""),
            price_member=raw.get("price_member", ""),
            member_rule=raw.get("member_rule", ""),
            share_rule=raw.get("share_rule", ""),
            fee_included=raw.get("fee_included", []),
            fee_excluded=raw.get("fee_excluded", []),
            # 报名
            signup_deadline=raw.get("signup_deadline", ""),
            signup_note=raw.get("signup_note", ""),
            payment_hours=raw.get("payment_hours", "24小时"),
            refund_policy=raw.get("refund_policy", []),
        )
        output = await self._llm.generate(
            prompt,
            system=(
                "你是「脆弱馒头冷藏室」的公众号编辑，负责将素材组装成"
                "完整的徒步活动招募推送。你熟悉馒头的文章结构和风格，"
                "能把结构化信息变成一篇有温度的推送文章。"
            ),
            max_tokens=8192,
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


class HikingPolishStep(PipelineStep):
    """第三步：润色排版"""

    name = "polish"

    def __init__(self, llm: BaseLLM, prompt_mgr: PromptManager) -> None:
        self._llm = llm
        self._prompt_mgr = prompt_mgr

    async def execute(self, ctx: PipelineContext) -> StepResult:
        prompt = self._prompt_mgr.render(
            "presets/hiking/polish.j2",
            draft=ctx.step_outputs.get("assemble", ""),
        )
        output = await self._llm.generate(
            prompt,
            system=(
                "你是「脆弱馒头冷藏室」的主编，负责对徒步招募推送做最终润色。"
                "你的目标是让文章读起来像朋友在安利好去处，而不是旅行社广告。"
            ),
            max_tokens=8192,
        )
        return StepResult(
            step_name=self.name, status=StepStatus.COMPLETED, output=output
        )


def create_hiking_pipeline(llm: BaseLLM, prompt_mgr: PromptManager) -> Pipeline:
    """创建徒步招募推送生成流水线"""
    steps: list[PipelineStep] = [
        HighlightsStep(llm, prompt_mgr),
        AssembleStep(llm, prompt_mgr),
        HikingPolishStep(llm, prompt_mgr),
    ]
    return Pipeline(steps)


def build_hiking_context(hiking_input: HikingInput) -> PipelineContext:
    """将 HikingInput 转换为 PipelineContext"""
    # 将 dataclass 转为 dict，保留嵌套结构
    raw: dict = {
        "topic": hiking_input.topic,
        "location": hiking_input.location,
        "date": hiking_input.date,
        "trip_type": hiking_input.trip_type,
        "highlights": hiking_input.highlights,
        "location_intro": hiking_input.location_intro,
        "team_size": hiking_input.team_size,
        "intensity": hiking_input.intensity,
        "difficulty": hiking_input.difficulty,
        "fun_rating": hiking_input.fun_rating,
        "scenery_rating": hiking_input.scenery_rating,
        "distance": hiking_input.distance,
        "elevation": hiking_input.elevation,
        "duration": hiking_input.duration,
        "notes": hiking_input.notes,
        "itinerary": [
            {
                "label": day.label,
                "steps": [{"time": it.time, "desc": it.desc} for it in day.items],
            }
            for day in hiking_input.itinerary
        ],
        "leader_profiles": [
            {"name": lp.name, "tagline": lp.tagline}
            for lp in hiking_input.leader_profiles
        ],
        "leader_contacts": [
            {"name": lc.name, "wechat": lc.wechat}
            for lc in hiking_input.leader_contacts
        ],
        "price_normal": hiking_input.price_normal,
        "price_member": hiking_input.price_member,
        "member_rule": hiking_input.member_rule,
        "share_rule": hiking_input.share_rule,
        "fee_included": hiking_input.fee_included,
        "fee_excluded": hiking_input.fee_excluded,
        "signup_deadline": hiking_input.signup_deadline,
        "signup_note": hiking_input.signup_note,
        "payment_hours": hiking_input.payment_hours,
        "refund_policy": hiking_input.refund_policy,
        "extra_requirements": hiking_input.extra_requirements,
    }
    return PipelineContext(raw_input=raw)


def parse_hiking_input(raw: dict) -> HikingInput:
    """从 dict（通常来自 YAML 解析）构建 HikingInput"""
    from typing import Any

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
