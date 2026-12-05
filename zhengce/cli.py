"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import bench as bench_mod
from .api import ENGINES, compare_files, extract_file
from .render import drift_to_markdown, to_markdown
from .schema import PolicyDoc


def _setup_stdout() -> None:
    """Windows 控制台默认 GBK，打印中文会炸，这里强制 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def _write(content: str, out: str | None) -> None:
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"已写入 {out}")
    else:
        print(content)


def cmd_extract(args: argparse.Namespace) -> int:
    doc = extract_file(args.path, engine=args.engine)
    payload = json.dumps(doc.to_dict(), ensure_ascii=False, indent=2)
    if args.format == "md":
        _write(to_markdown(doc), args.out)
    else:
        _write(payload, args.out)
    if args.quiet:
        sys.stderr.write(
            f"[ok] {len(doc.requirements)} 条条件 / {len(doc.materials)} 项材料 / "
            f"{len(doc.deadlines)} 个节点 / 可溯源 {doc.confidence:.0%}\n"
        )
    return 0


def cmd_drift(args: argparse.Namespace) -> int:
    report = compare_files(args.old, args.new, engine=args.engine)
    if args.format == "json":
        _write(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), args.out)
    else:
        _write(drift_to_markdown(report), args.out)
    if args.fail_on_high and report.severity == "high":
        return 2
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    with open(args.path, "r", encoding="utf-8") as f:
        data = json.load(f)
    doc = PolicyDoc.from_dict(data)
    _write(to_markdown(doc), args.out)
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    report = bench_mod.run(args.dir, engine=args.engine)
    _write(bench_mod.to_markdown(report) if args.format == "md"
           else json.dumps(report, ensure_ascii=False, indent=2), args.out)
    if args.min_f1 and report["summary"]["f1"] < args.min_f1:
        sys.stderr.write(
            f"[fail] F1 {report['summary']['f1']:.3f} 低于阈值 {args.min_f1}\n")
        return 1
    return 0


def cmd_providers(_: argparse.Namespace) -> int:
    from .providers import configured_providers
    names = configured_providers()
    if not names:
        print("没有可用的模型通道。可用环境变量：NVIDIA_API_KEY / GEMINI_API_KEY / "
              "OPENAI_API_KEY / OLLAMA_HOST\n不配置也能用 --engine rule")
        return 0
    for i, name in enumerate(names, 1):
        print(f"{i}. {name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zhengce",
        description="中文政策文本结构化引擎：把政策转成可溯源的申报条件。",
    )
    p.add_argument("--version", action="version", version="zhengce 0.1.0")
    sub = p.add_subparsers(dest="command", required=True)

    e = sub.add_parser("extract", help="抽取一份政策文件")
    e.add_argument("path")
    e.add_argument("--engine", choices=ENGINES, default="auto")
    e.add_argument("--format", choices=("json", "md"), default="json")
    e.add_argument("-o", "--out")
    e.add_argument("-q", "--quiet", action="store_true")
    e.set_defaults(func=cmd_extract)

    d = sub.add_parser("drift", help="比对同一政策的新旧两版")
    d.add_argument("old")
    d.add_argument("new")
    d.add_argument("--engine", choices=ENGINES, default="auto")
    d.add_argument("--format", choices=("md", "json"), default="md")
    d.add_argument("-o", "--out")
    d.add_argument("--fail-on-high", action="store_true",
                   help="风险等级为 high 时以退出码 2 结束，方便接 CI")
    d.set_defaults(func=cmd_drift)

    r = sub.add_parser("render", help="把 JSON 结果渲染成申报清单")
    r.add_argument("path")
    r.add_argument("-o", "--out")
    r.set_defaults(func=cmd_render)

    b = sub.add_parser("bench", help="跑评测集")
    b.add_argument("--dir", default="fixtures")
    b.add_argument("--engine", choices=ENGINES, default="rule")
    b.add_argument("--format", choices=("md", "json"), default="md")
    b.add_argument("-o", "--out")
    b.add_argument("--min-f1", type=float, default=0.0)
    b.set_defaults(func=cmd_bench)

    s = sub.add_parser("providers", help="查看当前可用的模型通道")
    s.set_defaults(func=cmd_providers)
    return p


def main(argv: list[str] | None = None) -> int:
    _setup_stdout()
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        sys.stderr.write(f"[error] {type(exc).__name__}: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
