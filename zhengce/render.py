"""输出渲染：结构化结果 → 人能直接看的 Markdown。"""

from __future__ import annotations

from typing import Optional

from .drift import DriftReport
from .schema import PolicyDoc

_BADGE = {"high": "高", "medium": "中", "low": "低"}


def _q(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def to_markdown(doc: PolicyDoc, with_source: bool = True) -> str:
    out: list[str] = [f"# {doc.title or '（未识别标题）'}", ""]

    meta = [f"**层级**：{doc.level}"]
    if doc.region:
        meta.append(f"**地区**：{doc.region}")
    if doc.issuer:
        meta.append(f"**发文机关**：{doc.issuer}")
    if doc.doc_number:
        meta.append(f"**发文字号**：{doc.doc_number}")
    if doc.publish_date:
        meta.append(f"**发布日期**：{doc.publish_date}")
    out.append("　|　".join(meta))
    out.append("")

    if doc.audiences:
        out.append("## 谁可以申报")
        out.extend(f"- {a.name}" for a in doc.audiences)
        out.append("")

    if doc.requirements:
        out.append("## 硬性门槛")
        out.append("")
        out.append("| 类别 | 指标 | 要求 | 期限 | 原文依据 |")
        out.append("|---|---|---|---|---|")
        for r in doc.requirements:
            req = (f"{r.op or ''} {r.threshold:g}{r.unit or ''}".strip()
                   if r.threshold is not None else "定性要求")
            src = _q(r.span.text) if (with_source and r.span) else "—"
            out.append(f"| {r.category} | {r.metric or '—'} | {req} | {r.period or '—'} | {src} |")
        out.append("")

    if doc.materials:
        out.append("## 材料清单")
        out.extend(
            f"- [{'x' if m.required else ' '}] {m.name}"
            + (f"（{m.copies} 份）" if m.copies else "")
            for m in doc.materials
        )
        out.append("")

    if doc.deadlines:
        out.append("## 时间节点")
        out.extend(f"- **{d.kind}**：{d.date or d.raw}" for d in doc.deadlines)
        out.append("")

    if doc.amounts:
        out.append("## 资助额度")
        for a in doc.amounts:
            cap = "最高" if a.is_cap else ""
            out.append(f"- {a.kind}：{cap} {a.value:g}{a.unit or '万元'}")
        out.append("")

    if doc.basis:
        out.append("## 政策依据")
        out.extend(f"- 《{b.name}》" for b in doc.basis)
        out.append("")

    out.append(f"> 引擎 `{doc.engine}`　可溯源比例 {doc.confidence:.0%}")
    if doc.warnings:
        out.append(">")
        out.extend(f"> ⚠ {w}" for w in doc.warnings)
    return "\n".join(out).rstrip() + "\n"


def drift_to_markdown(report: DriftReport) -> str:
    out: list[str] = [
        f"# 政策口径变化：{report.old_id} → {report.new_id}",
        "",
        f"**风险等级**：{_BADGE[report.severity] if report.severity in _BADGE else '无'}",
        "",
        f"**结论**：{report.headline()}",
        "",
    ]
    if not report.changes:
        out.append("两版文件在申报条件、材料、时限、额度上没有识别到实质差异。")
        return "\n".join(out) + "\n"

    out.append("| 风险 | 类型 | 领域 | 变化前 | 变化后 | 说明 |")
    out.append("|---|---|---|---|---|---|")
    for c in report.changes:
        out.append(
            f"| {_BADGE.get(c.severity, c.severity)} | {c.kind} | {c.area} | "
            f"{_q(c.before, 30) or '—'} | {_q(c.after, 30) or '—'} | {_q(c.detail, 50) or '—'} |"
        )
    return "\n".join(out) + "\n"
