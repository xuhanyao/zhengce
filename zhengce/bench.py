"""评测：拿 fixtures/golden 里的金标跑一遍，输出字段级 P/R/F1。

评测集小是刻意的——它只用来防止回归，不是用来吹指标。
任何一次改动都应该能在本地 3 秒内验证有没有把抽取质量搞坏。
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from .api import extract
from .schema import PolicyDoc


def _req_key(category: str, metric: Optional[str], threshold: Optional[float],
             unit: Optional[str]) -> tuple:
    return (
        category or "",
        metric or "",
        None if threshold is None else round(float(threshold), 2),
        unit or "",
    )


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3)}


def score(pred: PolicyDoc, gold: dict[str, Any]) -> dict[str, Any]:
    """按四类字段分别算指标，再给一个 micro 平均。"""
    pd = pred.to_dict()
    result: dict[str, Any] = {}

    def _match(pred_list: list[dict], gold_list: list[dict], keyfn, fuzzy=None):
        gold_left = list(gold_list)
        tp = 0
        for p in pred_list:
            k = keyfn(p)
            hit = next((g for g in gold_left if keyfn(g) == k), None)
            if hit is None and fuzzy:
                hit = next((g for g in gold_left if fuzzy(p, g)), None)
            if hit is not None:
                gold_left.remove(hit)
                tp += 1
        fp = len(pred_list) - tp
        fn = len(gold_left)
        return tp, fp, fn

    def rk(d):
        return _req_key(d.get("category", ""), d.get("metric"), d.get("threshold"), d.get("unit"))

    def fuzzy_req(p, g):
        return (p.get("category") == g.get("category")
                and p.get("threshold") is not None
                and p.get("threshold") == g.get("threshold"))

    tp, fp, fn = _match(pd["requirements"], gold.get("requirements", []), rk, fuzzy_req)
    result["requirements"] = {**_prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn}

    tp, fp, fn = _match(pd["materials"], gold.get("materials", []), lambda d: d.get("name", ""))
    result["materials"] = {**_prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn}

    tp, fp, fn = _match(pd["deadlines"], gold.get("deadlines", []),
                        lambda d: (d.get("kind", ""), d.get("date")))
    result["deadlines"] = {**_prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn}

    tp, fp, fn = _match(pd["amounts"], gold.get("amounts", []),
                        lambda d: (d.get("kind", ""), round(float(d.get("value") or 0), 2)))
    result["amounts"] = {**_prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn}

    total_tp = sum(result[k]["tp"] for k in ("requirements", "materials", "deadlines", "amounts"))
    total_fp = sum(result[k]["fp"] for k in ("requirements", "materials", "deadlines", "amounts"))
    total_fn = sum(result[k]["fn"] for k in ("requirements", "materials", "deadlines", "amounts"))
    result["micro"] = _prf(total_tp, total_fp, total_fn)
    result["traceable"] = round(pred.confidence, 3)
    return result


def run(fixtures_dir: str = "fixtures", engine: str = "rule") -> dict[str, Any]:
    """遍历 fixtures/*.txt，与同名 golden JSON 对比。"""
    golden_dir = os.path.join(fixtures_dir, "golden")
    cases: list[dict[str, Any]] = []

    if not os.path.isdir(golden_dir):
        raise FileNotFoundError(f"找不到金标目录：{golden_dir}")

    for fname in sorted(os.listdir(golden_dir)):
        if not fname.endswith(".json"):
            continue
        stem = fname[:-5]
        src = next(
            (os.path.join(fixtures_dir, f"{stem}{ext}")
             for ext in (".txt", ".md", ".docx", ".html")
             if os.path.exists(os.path.join(fixtures_dir, f"{stem}{ext}"))),
            None,
        )
        if src is None:
            continue
        with open(os.path.join(golden_dir, fname), "r", encoding="utf-8") as f:
            gold = json.load(f)
        pred = extract(open(src, "r", encoding="utf-8").read(), doc_id=stem, engine=engine)
        cases.append({"case": stem, **score(pred, gold)})

    if not cases:
        raise FileNotFoundError("fixtures 里没有可评测的样例")

    micro = [c["micro"] for c in cases]
    return {
        "engine": engine,
        "cases": cases,
        "summary": {
            "n": len(cases),
            "precision": round(sum(m["precision"] for m in micro) / len(micro), 3),
            "recall": round(sum(m["recall"] for m in micro) / len(micro), 3),
            "f1": round(sum(m["f1"] for m in micro) / len(micro), 3),
            "traceable": round(sum(c["traceable"] for c in cases) / len(cases), 3),
        },
    }


def to_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    out = [
        f"# 评测报告（engine=`{report['engine']}`）",
        "",
        f"样例 {s['n']} 个　micro P={s['precision']:.3f} R={s['recall']:.3f} "
        f"F1={s['f1']:.3f}　可溯源 {s['traceable']:.0%}",
        "",
        "| 样例 | 条件 F1 | 材料 F1 | 时限 F1 | 金额 F1 | 可溯源 |",
        "|---|---|---|---|---|---|",
    ]
    for c in report["cases"]:
        out.append(
            f"| {c['case']} | {c['requirements']['f1']:.2f} | {c['materials']['f1']:.2f} | "
            f"{c['deadlines']['f1']:.2f} | {c['amounts']['f1']:.2f} | {c['traceable']:.0%} |"
        )
    return "\n".join(out) + "\n"
