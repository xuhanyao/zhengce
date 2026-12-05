"""大模型抽取通道。

模型只负责「读懂」，不负责「定位」：模型返回的每条结论都必须带 ``quote``，
由本模块在原文里做字符级定位，定位失败即降置信度。
这是避免模型编造条款的第一道闸门。
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from . import providers
from .normalize import clean, parse_date, to_wan
from .schema import (
    Amount,
    Deadline,
    Entity,
    Material,
    PolicyDoc,
    Requirement,
    Span,
    locate,
)

MAX_CHARS = int(__import__("os").getenv("ZHENGCE_MAX_CHARS", "24000"))

SYSTEM_PROMPT = """你是中文政策文本结构化引擎。你的唯一任务是把政策原文转换成 JSON。
硬性规则：
1. 只输出 JSON，不要任何解释、不要 markdown 代码块。
2. 每一条结论都必须带 "quote" 字段，内容必须逐字复制原文中的连续片段，不得改写、不得拼接、不得加省略号。
3. 原文没有提到的内容，整条不要输出，不要推测。
4. 条件类（requirements）只收录会让企业"通不过"的硬性门槛，不收支持方向、工作流程、职责分工。
5. 金额一律折算成万元；日期一律输出 YYYY-MM-DD。"""

USER_TEMPLATE = """请抽取以下政策文本，输出 JSON：

{{
  "title": "文件标题",
  "level": "国家级|省级|市级|区县级|未知",
  "region": "行政区名称或 null",
  "issuer": "发文机关或 null",
  "doc_number": "发文字号或 null",
  "audiences": [{{"name": "申报对象", "quote": "原文片段"}}],
  "requirements": [{{
    "category": "主体资格|规模门槛|研发投入|知识产权|成长性|信用合规|行业限定|其他",
    "text": "一句话说明这条门槛",
    "metric": "指标名，如 营业收入 / 研发费用占比 / 发明专利",
    "op": ">=|<=|=="或 null,
    "threshold": 数字或 null,
    "unit": "万元|%|件|人|年"或 null,
    "period": "上年度 / 近3年"或 null,
    "quote": "原文片段"
  }}],
  "materials": [{{"name": "材料名称", "required": true, "copies": null, "quote": "原文片段"}}],
  "deadlines": [{{"kind": "申报截止|材料补正|公示|生效", "date": "YYYY-MM-DD", "raw": "原文表述", "quote": "原文片段"}}],
  "amounts": [{{"kind": "资助|补贴|奖励|贴息", "value": 数字, "unit": "万元", "is_cap": true, "quote": "原文片段"}}],
  "basis": [{{"name": "政策依据文件名", "quote": "原文片段"}}]
}}

政策原文：
---
{text}
---"""


class LLMParseError(RuntimeError):
    pass


def _strip_fence(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        return raw[start:end + 1]
    return raw


def call_llm(text: str, doc_id: str = "") -> tuple[dict[str, Any], providers.LLMResult]:
    """调模型并解析 JSON。返回 (payload, 调用元信息)。"""
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_TEMPLATE.format(text=text)},
    ]
    res = providers.chat(messages, temperature=0.0)
    try:
        payload = json.loads(_strip_fence(res.text))
    except json.JSONDecodeError as exc:
        raise LLMParseError(f"模型返回的不是合法 JSON：{exc}；前 200 字：{res.text[:200]}") from exc
    return payload, res


def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_doc(payload: dict[str, Any], text: str, doc_id: str,
           provider: str = "llm") -> PolicyDoc:
    """把模型 JSON 落到数据模型上，同时做原文定位。"""
    doc = PolicyDoc(
        doc_id=doc_id or "untitled",
        title=clean(str(payload.get("title") or "")),
        level=str(payload.get("level") or "未知"),
        region=payload.get("region") or None,
        issuer=payload.get("issuer") or None,
        doc_number=payload.get("doc_number") or None,
        engine=f"llm:{provider}",
    )

    for a in payload.get("audiences") or []:
        name = clean(str(a.get("name", "")))
        if not name:
            continue
        doc.audiences.append(Entity(name=name, span=locate(text, str(a.get("quote", "")))))

    for r in payload.get("requirements") or []:
        threshold = _num(r.get("threshold"))
        unit = r.get("unit")
        # 模型有时给"2亿元"这种，统一折成万元
        if unit in ("亿元", "亿") and threshold is not None:
            threshold = to_wan(threshold, "亿元")
            unit = "万元"
        doc.requirements.append(
            Requirement(
                category=str(r.get("category") or "其他"),
                text=clean(str(r.get("text") or ""))[:140],
                metric=r.get("metric") or None,
                op=r.get("op") or None,
                threshold=threshold,
                unit=unit or None,
                period=r.get("period") or None,
                span=locate(text, str(r.get("quote", ""))),
            )
        )

    for m in payload.get("materials") or []:
        name = clean(str(m.get("name", "")))
        if not name:
            continue
        doc.materials.append(
            Material(name=name, required=bool(m.get("required", True)),
                     copies=_num(m.get("copies")), span=locate(text, str(m.get("quote", ""))))
        )

    for d in payload.get("deadlines") or []:
        raw = str(d.get("raw") or "")
        iso = d.get("date") or parse_date(raw)
        if not iso:
            continue
        doc.deadlines.append(
            Deadline(kind=str(d.get("kind") or "申报截止"), date=str(iso), raw=raw,
                     span=locate(text, str(d.get("quote", "")) or raw))
        )

    for a in payload.get("amounts") or []:
        value = _num(a.get("value"))
        if value is None:
            continue
        unit = str(a.get("unit") or "万元")
        if unit in ("亿元", "亿"):
            value, unit = to_wan(value, "亿元"), "万元"
        doc.amounts.append(
            Amount(kind=str(a.get("kind") or "资助"), value=value, unit=unit,
                   is_cap=bool(a.get("is_cap", True)),
                   span=locate(text, str(a.get("quote", ""))))
        )

    for b in payload.get("basis") or []:
        name = clean(str(b.get("name", "")))
        if name:
            doc.basis.append(Entity(name=name, span=locate(text, str(b.get("quote", "")))))

    untraced = sum(
        1 for it in (doc.requirements + doc.materials + doc.deadlines + doc.amounts)
        if it.span is None
    )
    if untraced:
        doc.warnings.append(f"{untraced} 条结论未能在原文中定位，已标记为不可溯源")
    doc.confidence = doc.score_confidence()
    return doc
