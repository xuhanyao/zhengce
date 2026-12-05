"""zhengce — 中文政策文本结构化引擎。

把政策文件转成可溯源的申报条件数据，并支持版本漂移比对。

    >>> from zhengce import extract
    >>> doc = extract(open("政策.txt", encoding="utf-8").read(), engine="rule")
    >>> [(r.metric, r.threshold, r.unit) for r in doc.requirements]
    [('营业收入', 5000.0, '万元'), ('发明专利', 2.0, '件')]
"""

from .api import (
    ENGINES,
    compare_files,
    compare_texts,
    extract,
    extract_file,
)
from .drift import Change, DriftReport, compare
from .render import drift_to_markdown, to_markdown
from .schema import (
    Amount,
    Deadline,
    Entity,
    Material,
    PolicyDoc,
    Requirement,
    Span,
)

__version__ = "0.1.0"

__all__ = [
    "extract",
    "extract_file",
    "compare",
    "compare_texts",
    "compare_files",
    "to_markdown",
    "drift_to_markdown",
    "PolicyDoc",
    "Requirement",
    "Material",
    "Deadline",
    "Amount",
    "Entity",
    "Span",
    "DriftReport",
    "Change",
    "ENGINES",
    "__version__",
]
