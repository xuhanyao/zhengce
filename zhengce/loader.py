"""文档加载：把 docx / txt / md / html 统一成纯文本。

docx 用标准库 zipfile 直接解 word/document.xml，不依赖 python-docx。
这样项目可以做到零第三方依赖，CI 也不会因为依赖漂移挂掉。
"""

from __future__ import annotations

import os
import re
import zipfile
from xml.etree import ElementTree as ET

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_to_text(path: str) -> str:
    with zipfile.ZipFile(path) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError(f"{os.path.basename(path)} 不是有效的 docx（缺少 word/document.xml）")
        xml = zf.read("word/document.xml")

    root = ET.fromstring(xml)
    paragraphs: list[str] = []
    for p in root.iter(f"{_W}p"):
        buf: list[str] = []
        for node in p.iter():
            if node.tag == f"{_W}t" and node.text:
                buf.append(node.text)
            elif node.tag == f"{_W}tab":
                buf.append("\t")
            elif node.tag == f"{_W}br":
                buf.append("\n")
        line = "".join(buf).strip()
        if line:
            paragraphs.append(line)
    return "\n".join(paragraphs)


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h[1-6]>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", "", raw)
    raw = (raw.replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">")
              .replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'"))
    raw = re.sub(r"[ \t\u3000]+", " ", raw)
    return "\n".join(ln.strip() for ln in raw.splitlines() if ln.strip())


def load_text(path: str, encoding: str = "utf-8") -> str:
    """按扩展名读取并归一化成纯文本。"""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    ext = os.path.splitext(path)[1].lower()

    if ext == ".docx":
        return _docx_to_text(path)
    if ext in (".html", ".htm"):
        with open(path, "r", encoding=encoding, errors="ignore") as f:
            return _html_to_text(f.read())
    if ext == ".pdf":
        raise ValueError(
            "PDF 需要先转成文本：`pdftotext -layout in.pdf out.txt` 或 `zhengce convert`。"
            "项目有意不内置 PDF 解析，避免引入二进制依赖。"
        )
    if ext in (".txt", ".md", ".text", ""):
        for enc in (encoding, "utf-8-sig", "gb18030"):
            try:
                with open(path, "r", encoding=enc) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
        with open(path, "r", encoding=encoding, errors="ignore") as f:
            return f.read()

    raise ValueError(f"不支持的文件类型：{ext}")
