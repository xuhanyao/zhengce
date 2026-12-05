"""对外 API：一句话完成抽取和比对，引擎可切换。"""

from __future__ import annotations

import os
from typing import Optional

from . import providers, rules
from .drift import DriftReport, compare
from .loader import load_text
from .schema import PolicyDoc

ENGINES = ("rule", "llm", "hybrid", "auto")


def _merge(rule_doc: PolicyDoc, llm_doc: PolicyDoc) -> PolicyDoc:
    """LLM 结果为主，规则结果补空缺类别。两边的结论都保留溯源。"""
    merged = llm_doc
    merged.engine = f"hybrid:{llm_doc.engine.split(':', 1)[-1]}"
    if not merged.audiences:
        merged.audiences = rule_doc.audiences
    if not merged.requirements:
        merged.requirements = rule_doc.requirements
    else:
        have = {r.category for r in merged.requirements}
        merged.requirements += [r for r in rule_doc.requirements if r.category not in have]
    if not merged.materials:
        merged.materials = rule_doc.materials
    if not merged.deadlines:
        merged.deadlines = rule_doc.deadlines
    if not merged.amounts:
        merged.amounts = rule_doc.amounts
    if not merged.basis:
        merged.basis = rule_doc.basis
    if not merged.issuer:
        merged.issuer = rule_doc.issuer
    if not merged.doc_number:
        merged.doc_number = rule_doc.doc_number
    if merged.level in ("", "未知"):
        merged.level = rule_doc.level
        merged.region = merged.region or rule_doc.region
    merged.confidence = merged.score_confidence()
    return merged


def extract(text: str, doc_id: str = "", engine: str = "auto") -> PolicyDoc:
    """抽取一份政策文本。

    engine:
        rule    只用确定性规则，离线、可复现
        llm     只用模型，失败直接抛错
        hybrid  模型为主 + 规则补缺
        auto    有可用模型则 hybrid，否则自动降级 rule
    """
    if engine not in ENGINES:
        raise ValueError(f"engine 必须是 {ENGINES} 之一，收到 {engine!r}")

    rule_doc = rules.extract_rule(text, doc_id=doc_id)

    if engine == "rule":
        return rule_doc

    if engine in ("llm", "hybrid"):
        from . import llm as llm_mod
        payload, res = llm_mod.call_llm(text, doc_id=doc_id)
        llm_doc = llm_mod.to_doc(payload, text, doc_id, provider=res.provider)
        return llm_doc if engine == "llm" else _merge(rule_doc, llm_doc)

    # auto
    if not providers.configured_providers():
        rule_doc.warnings.append("未配置模型通道，本次使用规则引擎")
        return rule_doc
    try:
        from . import llm as llm_mod
        payload, res = llm_mod.call_llm(text, doc_id=doc_id)
        llm_doc = llm_mod.to_doc(payload, text, doc_id, provider=res.provider)
        return _merge(rule_doc, llm_doc)
    except Exception as exc:
        rule_doc.warnings.append(f"模型通道失败已降级规则引擎：{type(exc).__name__}")
        return rule_doc


def extract_file(path: str, engine: str = "auto") -> PolicyDoc:
    text = load_text(path)
    doc_id = os.path.splitext(os.path.basename(path))[0]
    return extract(text, doc_id=doc_id, engine=engine)


def compare_texts(old_text: str, new_text: str, engine: str = "auto",
                  old_id: str = "old", new_id: str = "new") -> DriftReport:
    return compare(
        extract(old_text, doc_id=old_id, engine=engine),
        extract(new_text, doc_id=new_id, engine=engine),
    )


def compare_files(old_path: str, new_path: str, engine: str = "auto") -> DriftReport:
    old_id = os.path.splitext(os.path.basename(old_path))[0]
    new_id = os.path.splitext(os.path.basename(new_path))[0]
    return compare(
        extract_file(old_path, engine=engine),
        extract_file(new_path, engine=engine),
    )
