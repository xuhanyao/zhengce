"""数据模型：政策文档的结构化表示。

设计原则：每一个抽出来的字段都带 ``span``（原文起止字符偏移），
调用方可以随时回原文核对。没有溯源的抽取结果一律视为低置信度。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


# 条件类别，覆盖申报审核中最常被卡住的几类
REQUIREMENT_CATEGORIES = (
    "主体资格",   # 注册地、企业性质、成立年限
    "规模门槛",   # 营业收入、产值、资产总额
    "研发投入",   # 研发费用占比、研发人员占比
    "知识产权",   # 专利、软著、标准
    "成长性",     # 营收增速、利润
    "信用合规",   # 无重大违法、非失信被执行人
    "行业限定",   # 所属产业目录、禁止类行业
    "其他",
)


@dataclass
class Span:
    """字段在原文中的位置。start/end 为 Python 字符串下标。"""

    start: int
    end: int
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end, "text": self.text}

    @staticmethod
    def from_dict(d: Optional[dict[str, Any]]) -> Optional["Span"]:
        if not d:
            return None
        return Span(int(d["start"]), int(d["end"]), str(d.get("text", "")))


def locate(text: str, quote: str) -> Optional[Span]:
    """在原文里定位引文。定位失败返回 None，由调用方降置信度。"""
    if not quote:
        return None
    q = quote.strip()
    if not q:
        return None
    idx = text.find(q)
    if idx < 0:
        # 抽取结果常带省略号或全角空格，退一步做模糊归一化再找
        norm_q = q.replace("……", "").replace("…", "").replace("\u3000", " ").strip()
        if norm_q and norm_q != q:
            idx = text.find(norm_q)
            if idx >= 0:
                return Span(idx, idx + len(norm_q), norm_q)
        return None
    return Span(idx, idx + len(q), q)


@dataclass
class Entity:
    """一个名词性实体（申报对象、政策依据、发文机关等）。"""

    name: str
    span: Optional[Span] = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"name": self.name}
        if self.span:
            d["span"] = self.span.to_dict()
        return d


@dataclass
class Requirement:
    category: str
    text: str
    metric: Optional[str] = None
    op: Optional[str] = None          # >=, <=, ==, in
    threshold: Optional[float] = None
    unit: Optional[str] = None        # 万元, 亿元, %, 人, 件
    period: Optional[str] = None      # 近3年 / 上年度
    span: Optional[Span] = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "category": self.category,
            "text": self.text,
            "metric": self.metric,
            "op": self.op,
            "threshold": self.threshold,
            "unit": self.unit,
            "period": self.period,
        }
        if self.span:
            d["span"] = self.span.to_dict()
        return d


@dataclass
class Material:
    name: str
    required: bool = True
    copies: Optional[int] = None
    span: Optional[Span] = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "name": self.name,
            "required": self.required,
            "copies": self.copies,
        }
        if self.span:
            d["span"] = self.span.to_dict()
        return d


@dataclass
class Deadline:
    kind: str                      # 申报截止 / 材料补正 / 公示 / 生效
    date: Optional[str] = None     # ISO 8601 date
    raw: str = ""
    span: Optional[Span] = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "date": self.date, "raw": self.raw}
        if self.span:
            d["span"] = self.span.to_dict()
        return d


@dataclass
class Amount:
    kind: str                      # 资助 / 补贴 / 奖励 / 贴息
    value: Optional[float] = None
    unit: Optional[str] = None     # 万元 / 亿元
    is_cap: bool = True            # 是否"最高不超过"
    span: Optional[Span] = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "is_cap": self.is_cap,
        }
        if self.span:
            d["span"] = self.span.to_dict()
        return d


@dataclass
class PolicyDoc:
    """一份政策文件的结构化结果。"""

    doc_id: str
    title: str
    level: str = "未知"            # 国家级 / 省级 / 市级 / 区县级
    region: Optional[str] = None   # 行政区名称
    issuer: Optional[str] = None
    doc_number: Optional[str] = None
    publish_date: Optional[str] = None
    effective_date: Optional[str] = None
    source_url: Optional[str] = None
    engine: str = "rule"           # rule / llm / hybrid
    audiences: list[Entity] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    deadlines: list[Deadline] = field(default_factory=list)
    amounts: list[Amount] = field(default_factory=list)
    basis: list[Entity] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    confidence: float = 0.0        # 0~1，按有溯源的字段占比计算

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "level": self.level,
            "region": self.region,
            "issuer": self.issuer,
            "doc_number": self.doc_number,
            "publish_date": self.publish_date,
            "effective_date": self.effective_date,
            "source_url": self.source_url,
            "engine": self.engine,
            "audiences": [a.to_dict() for a in self.audiences],
            "requirements": [r.to_dict() for r in self.requirements],
            "materials": [m.to_dict() for m in self.materials],
            "deadlines": [d.to_dict() for d in self.deadlines],
            "amounts": [a.to_dict() for a in self.amounts],
            "basis": [b.to_dict() for b in self.basis],
            "warnings": self.warnings,
            "confidence": self.confidence,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "PolicyDoc":
        return PolicyDoc(
            doc_id=d.get("doc_id", ""),
            title=d.get("title", ""),
            level=d.get("level", "未知"),
            region=d.get("region"),
            issuer=d.get("issuer"),
            doc_number=d.get("doc_number"),
            publish_date=d.get("publish_date"),
            effective_date=d.get("effective_date"),
            source_url=d.get("source_url"),
            engine=d.get("engine", "rule"),
            audiences=[Entity(a["name"], Span.from_dict(a.get("span"))) for a in d.get("audiences", [])],
            requirements=[
                Requirement(
                    category=r.get("category", "其他"),
                    text=r.get("text", ""),
                    metric=r.get("metric"),
                    op=r.get("op"),
                    threshold=r.get("threshold"),
                    unit=r.get("unit"),
                    period=r.get("period"),
                    span=Span.from_dict(r.get("span")),
                )
                for r in d.get("requirements", [])
            ],
            materials=[
                Material(
                    name=m.get("name", ""),
                    required=m.get("required", True),
                    copies=m.get("copies"),
                    span=Span.from_dict(m.get("span")),
                )
                for m in d.get("materials", [])
            ],
            deadlines=[
                Deadline(
                    kind=x.get("kind", ""),
                    date=x.get("date"),
                    raw=x.get("raw", ""),
                    span=Span.from_dict(x.get("span")),
                )
                for x in d.get("deadlines", [])
            ],
            amounts=[
                Amount(
                    kind=x.get("kind", ""),
                    value=x.get("value"),
                    unit=x.get("unit"),
                    is_cap=x.get("is_cap", True),
                    span=Span.from_dict(x.get("span")),
                )
                for x in d.get("amounts", [])
            ],
            basis=[Entity(b["name"], Span.from_dict(b.get("span"))) for b in d.get("basis", [])],
            warnings=list(d.get("warnings", [])),
            confidence=float(d.get("confidence", 0.0)),
        )

    def score_confidence(self) -> float:
        """有原文溯源的条目占比。没有溯源的抽取不该被信任。"""
        items: list[Any] = []
        items += self.requirements
        items += self.materials
        items += self.deadlines
        items += self.amounts
        items += self.audiences
        items += self.basis
        if not items:
            return 0.0
        traced = sum(1 for it in items if getattr(it, "span", None))
        return round(traced / len(items), 3)


assert set(REQUIREMENT_CATEGORIES)  # 保持常量被引用，避免被误删
