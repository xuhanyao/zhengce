"""版本漂移：两版政策比一比，告诉你今年哪里更难了。

这是整个项目最实用的功能。申报人真正关心的不是政策写了什么，
而是「和去年比，门槛涨了多少、多了哪条、少了哪条」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Optional

from .schema import PolicyDoc, Requirement


@dataclass
class Change:
    kind: str                 # 新增 / 删除 / 收紧 / 放宽 / 时间变化 / 金额变化
    area: str                 # 条件 / 材料 / 截止 / 金额
    before: str = ""
    after: str = ""
    detail: str = ""
    severity: str = "low"     # high / medium / low

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "area": self.area, "before": self.before,
            "after": self.after, "detail": self.detail, "severity": self.severity,
        }


@dataclass
class DriftReport:
    old_id: str
    new_id: str
    changes: list[Change] = field(default_factory=list)

    @property
    def severity(self) -> str:
        if not self.changes:
            return "none"
        rank = {"high": 3, "medium": 2, "low": 1}
        best = max(rank[c.severity] for c in self.changes)
        return {3: "high", 2: "medium", 1: "low"}[best]

    def headline(self) -> str:
        if not self.changes:
            return "两版之间没有识别到实质变化"
        counts: dict[str, int] = {}
        for c in self.changes:
            counts[c.kind] = counts.get(c.kind, 0) + 1
        # 按"对申报人越来越难"的顺序排，先看新增和收紧
        order = ("新增", "收紧", "修改", "放宽", "删除", "金额变化", "时间变化")
        parts = [f"{k} {counts[k]} 处" for k in order if counts.get(k)]
        return f"共 {len(self.changes)} 处变化：" + "，".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_id": self.old_id,
            "new_id": self.new_id,
            "severity": self.severity,
            "headline": self.headline(),
            "changes": [c.to_dict() for c in self.changes],
        }


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _key(r: Requirement) -> str:
    return f"{r.category}|{r.metric or ''}"


def _match(old: list[Requirement], new: list[Requirement]) -> tuple[
        list[tuple[Optional[Requirement], Optional[Requirement]]], list[Requirement], list[Requirement]]:
    """按 (类别, 指标) 优先配对，配不上的用文本相似度兜底。"""
    pairs: list[tuple[Optional[Requirement], Optional[Requirement]]] = []
    pool_new = new[:]
    unmatched_old: list[Requirement] = []

    for o in old:
        hit = next((n for n in pool_new if _key(n) == _key(o) and _key(o).split("|")[1]), None)
        if hit is not None:
            pool_new.remove(hit)
            pairs.append((o, hit))
        else:
            unmatched_old.append(o)

    leftovers_old: list[Requirement] = []
    for o in unmatched_old:
        best, best_score = None, 0.0
        for n in pool_new:
            score = _sim(o.text, n.text)
            if score > best_score:
                best, best_score = n, score
        if best is not None and best_score >= 0.55:
            pool_new.remove(best)
            pairs.append((o, best))
        else:
            leftovers_old.append(o)

    return pairs, leftovers_old, pool_new


def _dir_of(old: Optional[float], new: Optional[float]) -> str:
    if old is None or new is None:
        return "变化"
    if new > old * 1.001:
        return "收紧"
    if new < old * 0.999:
        return "放宽"
    return "不变"


def _fmt(r: Requirement) -> str:
    if r.threshold is None:
        return r.text
    return f"{r.metric or r.category} {r.op or ''} {r.threshold:g}{r.unit or ''}"


def compare(old: PolicyDoc, new: PolicyDoc) -> DriftReport:
    report = DriftReport(old_id=old.doc_id, new_id=new.doc_id)
    pairs, only_old, only_new = _match(old.requirements, new.requirements)

    for o, n in pairs:
        assert o is not None and n is not None
        if o.threshold is None or n.threshold is None:
            if _sim(o.text, n.text) < 0.85:
                report.changes.append(Change("修改", "条件", o.text, n.text, "", "low"))
            continue
        if abs((n.threshold or 0) - (o.threshold or 0)) < 1e-9 and o.unit == n.unit:
            continue
        direction = _dir_of(o.threshold, n.threshold)
        if direction == "不变":
            continue
        # 门槛数字上涨不一定是变严：要看是好指标还是坏指标
        softer = any(w in (o.metric or "") for w in ("失信", "处罚", "违法"))
        if softer:
            direction = "放宽" if direction == "收紧" else "收紧"
        report.changes.append(Change(
            kind=direction, area="条件", before=_fmt(o), after=_fmt(n),
            detail=f"{o.metric or o.category} 由 {o.threshold:g}{o.unit or ''} 调整为 "
                   f"{n.threshold:g}{n.unit or ''}",
            severity="high" if direction == "收紧" else "medium",
        ))

    for o in only_old:
        report.changes.append(Change("删除", "条件", _fmt(o), "", o.text, "medium"))
    for n in only_new:
        report.changes.append(Change("新增", "条件", "", _fmt(n), n.text, "high"))

    old_dates = {(d.kind, d.date) for d in old.deadlines}
    new_dates = {(d.kind, d.date) for d in new.deadlines}
    for kind in sorted({d.kind for d in old.deadlines}):
        od = next((d.date for d in old.deadlines if d.kind == kind), None)
        nd = next((d.date for d in new.deadlines if d.kind == kind), None)
        if od and nd and od != nd:
            report.changes.append(Change(
                "时间变化", "截止", od, nd, f"{kind}由 {od} 调整为 {nd}",
                "medium" if nd < od else "low",
            ))
    for kind, date in new_dates - old_dates:
        if not any(c.area == "截止" and c.after == date for c in report.changes):
            report.changes.append(Change("新增", "截止", "", date, f"新增{kind}：{date}", "medium"))

    for kind in {a.kind for a in old.amounts}:
        oa = next((a for a in old.amounts if a.kind == kind), None)
        na = next((a for a in new.amounts if a.kind == kind), None)
        if oa and na and oa.value and na.value and abs(oa.value - na.value) > 1e-6:
            direction = "放宽" if na.value > oa.value else "收紧"
            report.changes.append(Change(
                "金额变化", "金额", f"{oa.value:g}万元", f"{na.value:g}万元",
                f"{kind}上限由 {oa.value:g} 万元调整为 {na.value:g} 万元", "medium",
            ))

    old_m = {m.name for m in old.materials}
    new_m = {m.name for m in new.materials}
    for name in sorted(new_m - old_m):
        report.changes.append(Change("新增", "材料", "", name, f"新增材料：{name}", "medium"))
    for name in sorted(old_m - new_m):
        report.changes.append(Change("删除", "材料", name, "", f"取消材料：{name}", "low"))

    order = {"high": 0, "medium": 1, "low": 2}
    report.changes.sort(key=lambda c: (order[c.severity], c.area))
    return report
