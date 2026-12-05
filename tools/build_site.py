#!/usr/bin/env python3
"""把真实抽取结果灌进静态展示页，输出 docs/index.html。

数据全部来自仓库里的样例与评测，不写死数字：
- fixtures/zjtx-2026.txt       原文
- examples/zjtx-2026.json      规则通道抽取结果
- examples/drift-jg-butie.json 两版比对结果
- zhengce.bench.run()          clean / hard 两组评测

用法::

    python tools/build_site.py
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from zhengce import bench  # noqa: E402

TPL = ROOT / "site" / "template.html"
OUT = ROOT / "docs" / "index.html"
MARKER = "/*__DATA__*/ null"


def _count_tests() -> int:
    text = (ROOT / "tests" / "test_all.py").read_text(encoding="utf-8")
    return len(re.findall(r"^\s+def test_", text, flags=re.M))


def _repo_url() -> str:
    res = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                         text=True, capture_output=True)
    url = res.stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", url)
    return f"https://github.com/{m.group(1)}/{m.group(2)}" if m else "https://github.com"


def _stamp_drift() -> None:
    """漂移 JSON 可能过期，构建前重算一次，保证页面和 CLI 输出一致。"""
    out = ROOT / "examples" / "drift-jg-butie.json"
    res = subprocess.run(
        [sys.executable, "-m", "zhengce", "drift",
         "fixtures/jg-butie-2025.txt", "fixtures/jg-butie-2026.txt",
         "--engine", "rule", "--format", "json", "-o", str(out)],
        cwd=ROOT, capture_output=True, text=True,
    )
    if res.returncode != 0:
        sys.exit(f"生成漂移 JSON 失败：{res.stderr or res.stdout}")


def main() -> int:
    _stamp_drift()

    data = {
        "text": (ROOT / "fixtures" / "zjtx-2026.txt").read_text(encoding="utf-8"),
        "doc": json.loads((ROOT / "examples" / "zjtx-2026.json").read_text(encoding="utf-8")),
        "drift": json.loads((ROOT / "examples" / "drift-jg-butie.json").read_text(encoding="utf-8")),
        "bench": {
            "clean": bench.run(str(ROOT / "fixtures"), "rule"),
            "hard": bench.run(str(ROOT / "fixtures" / "hard"), "rule"),
        },
        "meta": {"tests": _count_tests(), "repo": _repo_url()},
    }

    tpl = TPL.read_text(encoding="utf-8")
    if MARKER not in tpl:
        sys.exit("模板里找不到数据占位符 /*__DATA__*/ null")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # </script> 不能出现在内联 JSON 里，否则浏览器会提前截断脚本
    payload = payload.replace("</", "<\\/")
    html = tpl.replace(MARKER, payload)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8", newline="\n")
    (OUT.parent / ".nojekyll").write_text("", encoding="utf-8")

    print(f"[ok] 写入 {OUT.relative_to(ROOT)}　{len(html) / 1024:.1f} KB")
    print(f"     门槛 {len(data['doc']['requirements'])} 条　漂移 {len(data['drift']['changes'])} 处　"
          f"测试 {data['meta']['tests']} 个　clean F1 {data['bench']['clean']['summary']['f1']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
