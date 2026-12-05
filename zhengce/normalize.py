"""文本归一化：中文数字、日期、金额单位、句子切分。

这些函数是纯确定性逻辑，不依赖任何模型，因此可以在离线环境下单测。
"""

from __future__ import annotations

import re
from typing import Iterator, Optional

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

# 句子边界：中文句号/分号/换行/问叹号。分号也切，因为政策里常用分号列举条件。
_SENT_SPLIT = re.compile(r"[。；;\n\r！？!?]")

DATE_PATTERNS = (
    re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
    re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"),
)

AMOUNT_UNIT_TO_WAN = {"万元": 1.0, "万": 1.0, "亿元": 10000.0, "亿": 10000.0, "元": 0.0001}


def parse_cn_int(s: str) -> Optional[int]:
    """解析常见中文整数，支持「三」「十五」「二十一」「两」。"""
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if "十" in s:
        head, _, tail = s.partition("十")
        tens = 1 if head == "" else _CN_DIGITS.get(head)
        ones = 0 if tail == "" else _CN_DIGITS.get(tail)
        if tens is None or ones is None:
            return None
        return tens * 10 + ones
    if len(s) == 1 and s in _CN_DIGITS:
        return _CN_DIGITS[s]
    return None


def parse_date(text: str) -> Optional[str]:
    """从任意文本里取第一个日期，返回 ISO 格式。"""
    for pat in DATE_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        y, mo, d = (int(x) for x in m.groups())
        if not (1900 <= y <= 2200 and 1 <= mo <= 12 and 1 <= d <= 31):
            continue
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def to_wan(value: float, unit: str) -> Optional[float]:
    """把金额统一折算成万元。"""
    factor = AMOUNT_UNIT_TO_WAN.get(unit)
    if factor is None:
        return None
    return round(value * factor, 4)


def iter_sentences(text: str) -> Iterator[tuple[int, int, str]]:
    """按句切分，产出 (start, end, sentence)。offset 相对全文。"""
    pos = 0
    for m in _SENT_SPLIT.finditer(text):
        start, end = pos, m.start()
        if end > start:
            seg = text[start:end].strip()
            if seg:
                # 修正 strip 带来的偏移
                lead = len(text[start:end]) - len(text[start:end].lstrip())
                yield start + lead, start + lead + len(seg), seg
        pos = m.end()
    if pos < len(text):
        seg = text[pos:].strip()
        if seg:
            lead = len(text[pos:]) - len(text[pos:].lstrip())
            yield pos + lead, pos + lead + len(seg), seg


def sentence_at(text: str, offset: int) -> tuple[int, int, str]:
    """取包含指定位置的整句，用于把短匹配扩展成可读的证据句。"""
    for start, end, seg in iter_sentences(text):
        if start <= offset < end:
            return start, end, seg
    return offset, offset, text[offset:offset + 80]


def clean(s: str) -> str:
    """压缩空白，去掉首尾的标点噪音。"""
    s = re.sub(r"[\s\u3000]+", " ", s).strip()
    return s.strip("，,、：:;； ")
