"""确定性规则抽取器。

不依赖任何模型：给定政策原文，用中文政策的固定句式和关键词出结果。
它是 LLM 通道的基线（baseline），也是没 API key 时的保底通道。
"""

from __future__ import annotations

import re
from typing import Optional

from .normalize import clean, iter_sentences, parse_date, to_wan
from .schema import (
    Amount,
    Deadline,
    Entity,
    Material,
    PolicyDoc,
    Requirement,
    Span,
)

PROVINCES = (
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆",
)

NATIONAL_MARKERS = ("国务院", "中华人民共和国", "工业和信息化部", "财政部",
                    "国家发展改革委", "科技部", "商务部", "国家知识产权局",
                    "国家税务总局", "国家", "全国")

# 申报主体词典。政策里的"谁能报"几乎总落在这些词上。
AUDIENCE_TERMS = (
    "专精特新中小企业", "专精特新“小巨人”企业", "专精特新小巨人企业",
    "制造业单项冠军", "高新技术企业", "科技型中小企业", "创新型中小企业",
    "规上工业企业", "规模以上工业企业", "中小企业", "民营企业", "外资企业",
    "个体工商户", "农民专业合作社", "上市公司", "独角兽企业", "瞪羚企业",
)

# 句子级分类关键词。命中即归入该类别，按顺序取第一个命中。
CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("研发投入", ("研发费用", "研发投入", "研发经费", "研究开发费用", "研发人员")),
    ("知识产权", ("发明专利", "实用新型", "软件著作权", "知识产权", "专利", "商标", "标准")),
    ("规模门槛", ("营业收入", "主营业务收入", "销售收入", "产值", "资产总额", "净资产",
                  "设备投资额", "投资额", "投资总额")),
    ("成长性", ("增长", "增速", "年均复合", "利润率")),
    ("信用合规", ("重大违法", "失信", "行政处罚", "经营异常", "黑名单", "安全生产", "环保")),
    ("行业限定", ("产业目录", "鼓励类", "限制类", "禁止类", "所属行业", "国民经济行业分类")),
    # 年限类条款（"从事细分市场满2年""成立满3年"）常写在条件第一条，
    # 但没有金额也没有百分比，早先被 has_number 过滤掉了
    ("经营年限", ("从事特定细分市场", "从事细分市场", "经营年限", "存续年限",
                  "成立满", "成立时间", "注册满", "经营满")),
    ("主体资格", ("注册", "登记", "法人资格", "成立", "落户", "纳税", "统计关系")),
)

GATE_WORDS = ("不低于", "不少于", "达到", "超过", "以上", "及以上", "不满", "不超过", "以下")

_PERIOD_RE = re.compile(
    r"(上年度|上一年度|近[一二三四五六七八九十两\d]+年|连续[一二三四五六七八九十两\d]+年|"
    r"当年|本年度|申报年度|近[一二三四五六七八九十两\d]+个年度)"
)
_MONEY_RE = re.compile(r"([\d]+(?:\.\d+)?)\s*(亿元|万元|元)")
_PERCENT_RE = re.compile(r"([\d]+(?:\.\d+)?)\s*%")
_COUNT_RE = re.compile(r"([\d]+|[一二三四五六七八九十两]+)\s*(件|项|个|人|名|台|套)")
# 年限门槛：「满2年」「3年以上」「连续经营5年」
_YEAR_RE = re.compile(r"([\d]+(?:\.\d+)?|[一二三四五六七八九十两]+)\s*年(?:以上|及以上)?")
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

_DOC_NO_RE = re.compile(r"[〔\[（(]\s*(20\d{2})\s*[〕\]）)]\s*第?\s*(\d+)\s*号")
_BASIS_RE = re.compile(r"(?:根据|依据|按照)\s*《([^》]{2,60})》")
_TITLE_QUOTE_RE = re.compile(r"《([^》]{2,80})》")
_ENUM_RE = re.compile(
    r"(?:^|[\n。；;])\s*(?:（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\)|"
    r"[一二三四五六七八九十]+、|\d+[.、．]|[①-⑳])[ \t]*([^\n。；;]{4,80})"
)
# 只写月日、年份在另一处的情况：「12月28日24时关闭」
_MDAY_RE = re.compile(
    r"(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:（[^）]{0,8}）)?\s*(?:24\s*时|23\s*时|当日)?\s*"
    r"(?:前|之前|以前|止|截止|关闭|开网)?"
)
_DEADLINE_RE = re.compile(
    r"(?:(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|(\d{4})[-/.](\d{1,2})[-/.](\d{1,2}))"
    r"\s*(?:（[^）]{0,8}）)?\s*(?:前|之前|以前|止|截止)?"
)


def _infer_level(text: str) -> tuple[str, Optional[str]]:
    """从发文机关/标题推断行政层级和地区。"""
    for p in PROVINCES:
        if p in text:
            if f"{p}市" in text and p not in ("北京", "天津", "上海", "重庆"):
                return "市级", f"{p}市"
            return "省级", p if p not in ("北京", "天津", "上海", "重庆") else f"{p}市"
    for m in re.finditer(r"([\u4e00-\u9fa5]{2,4})市", text):
        return "市级", f"{m.group(1)}市"
    for m in re.finditer(r"([\u4e00-\u9fa5]{2,4})[区县]", text):
        return "区县级", m.group(0)
    for marker in NATIONAL_MARKERS:
        if marker in text:
            return "国家级", "全国"
    return "未知", None


def _op_of(sentence: str) -> str:
    # 顺序不能反：「不低于」包含「低于」，先判肯定式再判否定式
    if any(w in sentence for w in ("不低于", "不少于", "及以上", "以上", "至少")):
        return ">="
    if any(w in sentence for w in ("不超过", "不高于", "以下", "不满", "低于")):
        return "<="
    return ">="


def _find_gate_sentence(seg: str) -> bool:
    return any(w in seg for w in GATE_WORDS)


def _classify(seg: str) -> Optional[str]:
    for cat, kws in CATEGORY_KEYWORDS:
        if any(k in seg for k in kws):
            return cat
    return None


def _metric_of(seg: str, cat: str) -> Optional[str]:
    # 先把同一指标的多种写法归一到同一个名字，drift 才能配得上对
    if "研发人员" in seg:
        return "研发人员占比"
    if "研发费用" in seg and "占" in seg and ("营业收入" in seg or "销售收入" in seg):
        return "研发费用占营业收入比重"
    if "研发投入" in seg and "占" in seg and "营业收入" in seg:
        return "研发费用占营业收入比重"
    table = {
        "规模门槛": ("营业收入", "主营业务收入", "销售收入", "产值", "资产总额", "净资产",
                     "设备投资额", "投资总额", "投资额"),
        "研发投入": ("研发费用占营业收入比重", "研发费用", "研发投入", "研发经费", "研发人员占比"),
        "知识产权": ("发明专利", "专利", "软件著作权", "知识产权", "商标", "标准"),
        "成长性": ("营业收入增速", "营收年均增速", "营收增速", "增速", "利润增长率"),
    }
    if cat == "经营年限":
        return "从事细分市场时间" if "细分市场" in seg else "成立年限"
    for name in table.get(cat, ()):
        if name in seg:
            return name
    return None


def _threshold(seg: str, cat: str) -> tuple[Optional[float], Optional[str]]:
    """按类别取最合适的那个数字。金额优先折算成万元。"""
    if cat in ("规模门槛", "成长性", "研发投入", "其他"):
        pm = _PERCENT_RE.search(seg)
        mm = _MONEY_RE.search(seg)
        if cat == "研发投入" and pm:
            return float(pm.group(1)), "%"
        if mm:
            val = to_wan(float(mm.group(1)), mm.group(2))
            return val, "万元"
        if pm:
            return float(pm.group(1)), "%"
        return None, None
    if cat == "经营年限":
        ym = _YEAR_RE.search(seg)
        if ym:
            raw = ym.group(1)
            n = float(raw) if raw.replace(".", "").isdigit() else float(_CN_NUM.get(raw, 0) or 0)
            return n, "年"
        return None, None
    cm = _COUNT_RE.search(seg)
    if cm:
        raw = cm.group(1)
        n = float(raw) if raw.isdigit() else float(_CN_NUM.get(raw, 0) or 0)
        return n, cm.group(2)
    return None, None


def _needs_split(seg: str) -> bool:
    """句内出现两类以上指标，或同时有金额和百分比，说明是复合条件。"""
    hits = sum(1 for _, kws in CATEGORY_KEYWORDS if any(k in seg for k in kws))
    both = bool(_MONEY_RE.search(seg)) and bool(_PERCENT_RE.search(seg))
    return hits > 1 or both


def _atoms(seg: str) -> list[str]:
    """把复合句拆成原子条件。只在 _needs_split 为真时调用。"""
    parts = [p.strip(" ，,；;") for p in re.split(r"[，,；;]|且", seg)]
    parts = [p for p in parts if len(p) >= 8]
    return parts if len(parts) > 1 else [seg]


def _reqs(text: str) -> list[Requirement]:
    out: list[Requirement] = []
    seen: set[tuple[str, Optional[str], Optional[float]]] = set()

    units: list[str] = []
    for _, _, seg in iter_sentences(text):
        units.extend(_atoms(seg) if _needs_split(seg) else [seg])

    offset = 0
    for seg in units:
        # 这些原子多半是从原文切出来的，用 find 重新定位，避免 span 指向偏移错位
        idx = text.find(seg, offset)
        if idx < 0:
            idx = text.find(seg)
        start = idx if idx >= 0 else offset
        end = start + len(seg) if idx >= 0 else offset + len(seg)
        offset = end

        if len(seg) < 8:
            continue
        cat = _classify(seg)
        if cat is None:
            continue
        has_number = bool(_MONEY_RE.search(seg) or _PERCENT_RE.search(seg)
                          or _COUNT_RE.search(seg) or _YEAR_RE.search(seg))
        if cat not in ("主体资格", "信用合规") and not has_number:
            continue
        if has_number and not _find_gate_sentence(seg) and cat not in ("知识产权", "信用合规"):
            if not re.search(r"(拥有|具备|不少于|不低于|达到|超过|以上|至少)", seg):
                continue
        val, unit = _threshold(seg, cat)
        metric = _metric_of(seg, cat)
        key = (cat, metric, val)
        if key in seen:
            continue
        seen.add(key)
        pm = _PERIOD_RE.search(seg)
        out.append(
            Requirement(
                category=cat,
                text=clean(seg)[:140],
                metric=metric,
                op=_op_of(seg) if val is not None else None,
                threshold=val,
                unit=unit,
                period=pm.group(1) if pm else None,
                span=Span(start, end, seg),
            )
        )
    return out


def _materials(text: str) -> list[Material]:
    out: list[Material] = []
    head = re.search(r"(申报材料|提交材料|报送材料|提供材料|材料清单|附件材料|需提交)", text)
    if not head:
        return out

    # 只解析材料区块：从"申报材料"标题起，到下一个一级标题为止。
    # 不做这个截断，"一、申报对象"这类枚举会被误当成材料。
    block = text[head.start():head.start() + 4000]
    nxt = re.search(r"\n\s*[一二三四五六七八九十]+\s*、", block)
    if nxt:
        block = block[:nxt.start()]

    seen: set[str] = set()
    for m in _ENUM_RE.finditer(block):
        name = clean(m.group(1))
        if len(name) < 4 or len(name) > 80:
            continue
        if name in seen:
            continue
        # 枚举项必须落在材料相关上下文里，否则是"支持方向""工作程序"之类的列表
        window = block[max(0, m.start() - 200):m.start() + 200]
        if not re.search(r"(材料|提交|报送|提供|附件|加盖|复印件|原件)", window):
            continue
        seen.add(name)
        required = not re.search(r"(可选|非必需|如有)", name)
        copies = None
        cm = re.search(r"([一二三四五六七八九十\d]+)\s*份", name)
        if cm:
            raw = cm.group(1)
            copies = int(raw) if raw.isdigit() else _CN_NUM.get(raw)
            # 「（一式三份）」已经进了 copies 字段，留在名字里会重复渲染
            name = clean(re.sub(r"[（(][^）)]{0,12}份[）)]", "", name))
        out.append(Material(name=name, required=required, copies=copies,
                            span=Span(head.start() + m.start(1), head.start() + m.end(1), m.group(1))))
    return out


def _deadlines(text: str) -> list[Deadline]:
    out: list[Deadline] = []
    seen: set[str] = set()

    def _kind(window: str) -> Optional[str]:
        if re.search(r"公示", window):
            return "公示"
        if re.search(r"(补正|补齐|补充)", window):
            return "材料补正"
        if re.search(r"(施行|实施|生效|执行)", window):
            return "生效"
        if re.search(r"(申报|报送|提交|受理|截止|关闭)", window):
            return "申报截止"
        return None

    for m in _DEADLINE_RE.finditer(text):
        iso = parse_date(m.group(0))
        if not iso or iso in seen:
            continue
        kind = _kind(text[max(0, m.start() - 60):m.end() + 40])
        if not kind:
            continue
        seen.add(iso)
        out.append(Deadline(kind=kind, date=iso, raw=m.group(0).strip(),
                            span=Span(m.start(), m.end(), m.group(0))))

    # 补「只有月日、年份写在别处」的写法。年份取全文第一个 20xx 年。
    year_ctx = re.search(r"(20\d{2})\s*年", text)
    if year_ctx:
        year = int(year_ctx.group(1))
        for m in _MDAY_RE.finditer(text):
            mo, day = int(m.group(1)), int(m.group(2))
            if not (1 <= mo <= 12 and 1 <= day <= 31):
                continue
            iso = f"{year:04d}-{mo:02d}-{day:02d}"
            if iso in seen:
                continue
            window = text[max(0, m.start() - 40):m.end() + 30]
            if not re.search(r"(关闭|截止|止|前|秒|开网)", window):
                continue
            kind = _kind(window)
            if not kind:
                continue
            seen.add(iso)
            out.append(Deadline(kind=kind, date=iso, raw=m.group(0).strip(),
                                span=Span(m.start(), m.end(), m.group(0))))
    return out


def _amounts(text: str) -> list[Amount]:
    out: list[Amount] = []
    seen: set[tuple[str, float]] = set()
    for start, end, seg in iter_sentences(text):
        if not re.search(r"(资助|补贴|奖励|补助|贴息|支持资金|扶持)", seg):
            continue
        for m in _MONEY_RE.finditer(seg):
            val = to_wan(float(m.group(1)), m.group(2))
            if val is None or val <= 0:
                continue
            kind = "奖励" if "奖励" in seg else ("贴息" if "贴息" in seg else
                                                 ("补贴" if "补贴" in seg else "资助"))
            key = (kind, val)
            if key in seen:
                continue
            seen.add(key)
            out.append(Amount(kind=kind, value=val, unit="万元",
                              is_cap=bool(re.search(r"(最高|不超过|上限)", seg)),
                              span=Span(start + m.start(), start + m.end(), m.group(0))))
    return out


def extract_rule(text: str, doc_id: str = "") -> PolicyDoc:
    """规则通道入口。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = lines[0][:120] if lines else ""

    issuer = None
    if "关于" in title:
        issuer = clean(title.split("关于")[0])
    if not issuer or len(issuer) < 4:
        tail = [ln for ln in lines[-6:] if re.search(r"(局|委|厅|部|政府|办公室|中心)$", ln)]
        if tail:
            issuer = clean(tail[-1])

    level, region = _infer_level(f"{issuer or ''} {title}")

    doc_no = None
    m = _DOC_NO_RE.search(text)
    if m:
        doc_no = f"〔{m.group(1)}〕{m.group(2)}号"

    pub = None
    # 成文日期通常是文末独立成行的那一个日期；不能直接取全文最后一个日期，
    # 否则会把「12月20日前报送」这种截止日当成发文日。
    for ln in reversed(lines[-10:]):
        if re.fullmatch(r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日", ln) or \
           re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", ln):
            pub = parse_date(ln)
            break
    if not pub:
        pub = parse_date("\n".join(lines[-8:]))

    audiences: list[Entity] = []
    seen_a: set[str] = set()
    for term in AUDIENCE_TERMS:
        idx = text.find(term)
        if idx >= 0 and term not in seen_a:
            seen_a.add(term)
            audiences.append(Entity(name=term, span=Span(idx, idx + len(term), term)))

    basis: list[Entity] = []
    seen_b: set[str] = set()
    for m in _BASIS_RE.finditer(text):
        name = m.group(1).strip()
        if name and name not in seen_b:
            seen_b.add(name)
            basis.append(Entity(name=name, span=Span(m.start(1), m.end(1), name)))

    doc = PolicyDoc(
        doc_id=doc_id or "untitled",
        title=title,
        level=level,
        region=region,
        issuer=issuer,
        doc_number=doc_no,
        publish_date=pub,
        engine="rule",
        audiences=audiences,
        requirements=_reqs(text),
        materials=_materials(text),
        deadlines=_deadlines(text),
        amounts=_amounts(text),
        basis=basis,
    )
    if not doc.requirements:
        doc.warnings.append("未识别到申报条件，可能是非申报类文件或版式异常")
    if not doc.materials:
        doc.warnings.append("未识别到材料清单")
    doc.confidence = doc.score_confidence()
    return doc
