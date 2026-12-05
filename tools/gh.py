#!/usr/bin/env python3
"""GitHub 自动化：建仓库、首次上传、后续同步、发版。只用标准库。

token 来源，按优先级：
1. 环境变量 GH_TOKEN 或 GITHUB_TOKEN
2. 仓库根目录的 .gh_token 文件（已在 .gitignore 里，不会被提交）

用法::

    python tools/gh.py whoami
    python tools/gh.py bootstrap --repo zhengce
    python tools/gh.py sync -m "fix: 修正材料枚举"
    python tools/gh.py status
    python tools/gh.py release --tag v0.1.1 --title "v0.1.1" --notes "变更说明"

设计约束：
- token 不写进 shell 历史，也不留在 .git/config 里：push 时临时拼进 remote URL，
  push 完（无论成败）立刻还原成干净 URL。
- 不 force push，不动历史；远端已有分叉就停下来报告。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"
UA = "zhengce-release-tool"


# ---------------------------------------------------------------- 基础


def token() -> str:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = os.getenv(name, "").strip()
        if val:
            return val
    path = ROOT / ".gh_token"
    if path.exists():
        val = path.read_text(encoding="utf-8").strip()
        if val:
            return val
    sys.exit(
        "没有找到 token。两种放法（任选其一）：\n"
        "  1) 建文件 .gh_token（仓库根目录，一行，只放 token）\n"
        "  2) setx GH_TOKEN xxx（Windows，重开终端生效）"
    )


def api(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(f"{API}{path}", data=body, method=method)
    req.add_header("Authorization", f"Bearer {token()}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", UA)
    if body:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "ignore")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"message": raw[:300]}


def git(*args: str, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess:
    res = subprocess.run(
        ["git", *args], cwd=ROOT, text=True, encoding="utf-8",
        errors="replace", capture_output=True,
    )
    if check and res.returncode != 0:
        sys.exit(f"git {' '.join(args)} 失败：\n{res.stderr.strip() or res.stdout.strip()}")
    if not quiet and res.stdout.strip():
        print(res.stdout.strip())
    return res


def git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode == 0


def git_dirty() -> bool:
    """工作区是否有改动。

    不能看退出码：``git status --porcelain`` 有改动时也返回 0，
    必须看输出是否为空。这个坑踩过一次（status 永远报"有改动"、
    sync 在干净仓库上 commit 失败直接退出）。
    """
    res = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                         text=True, capture_output=True)
    return bool(res.stdout.strip())


def remote_url() -> str:
    res = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                         text=True, capture_output=True)
    return res.stdout.strip() if res.returncode == 0 else ""


def current_branch() -> str:
    res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT,
                         text=True, capture_output=True)
    return res.stdout.strip() or "main"


def clean_remote(owner: str, repo: str) -> str:
    return f"https://github.com/{owner}/{repo}.git"


# ---------------------------------------------------------------- 命令


def cmd_whoami(_: argparse.Namespace) -> int:
    status, data = api("GET", "/user")
    if status != 200:
        sys.exit(f"token 无效或权限不足（HTTP {status}）：{data.get('message')}")
    print(f"登录账号：{data.get('login')}")
    print(f"显示名：　{data.get('name') or '-'}")
    print(f"主页：　　{data.get('html_url')}")
    return 0


def _replace_placeholders(login: str) -> list[str]:
    touched = []
    for rel in ("README.md", "pyproject.toml"):
        path = ROOT / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        new = text.replace("github.com/OWNER/", f"github.com/{login}/")
        if new != text:
            path.write_text(new, encoding="utf-8", newline="\n")
            touched.append(rel)
    return touched


def _set_identity(login: str, uid: int) -> None:
    """把提交作者改到用户账号上；只在首次上传前做，避免改写已发布历史。"""
    if remote_url():
        return
    git("config", "--local", "user.name", login, quiet=True)
    git("config", "--local", "user.email", f"{uid}+{login}@users.noreply.github.com", quiet=True)
    if git_ok("rev-parse", "HEAD"):
        # 只有一个本地 commit 且没推过，重置作者是无害的
        count = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ROOT,
                               text=True, capture_output=True).stdout.strip()
        if count == "1":
            git("commit", "--amend", "--reset-author", "--no-edit", quiet=True)
            print("已把首个 commit 的作者改到你的 GitHub 账号")


def cmd_bootstrap(args: argparse.Namespace) -> int:
    status, me = api("GET", "/user")
    if status != 200:
        sys.exit(f"token 无效或权限不足（HTTP {status}）：{me.get('message')}")
    login, uid = me["login"], me["id"]
    repo = args.repo
    print(f"账号：{login}　目标仓库：{login}/{repo}")

    for rel in _replace_placeholders(login):
        print(f"已替换占位符：{rel}")
    _set_identity(login, uid)

    if not git_ok("rev-parse", "HEAD"):
        git("add", "-A", quiet=True)
        git("commit", "-q", "-m", "chore: 初始化仓库", quiet=True)
        print("已创建首个 commit")

    if git_dirty():
        git("add", "-A", quiet=True)
        git("commit", "-q", "-m", args.message or "chore: 提交仓库内容", quiet=True)
        print("已提交待提交的改动")

    status, data = api("GET", f"/repos/{login}/{repo}")
    if status == 404:
        payload = {
            "name": repo,
            "description": args.description,
            "private": bool(args.private),
            "has_issues": True,
            "has_wiki": False,
            "auto_init": False,
        }
        status, data = api("POST", "/user/repos", payload)
        if status not in (200, 201):
            msg = data.get("message", "")
            if "workflow" in msg.lower():
                sys.exit("token 缺少 workflow 权限，见下方说明")
            sys.exit(f"创建仓库失败（HTTP {status}）：{msg}")
        print(f"已在 GitHub 创建{'私有' if args.private else '公开'}仓库：{data['html_url']}")
    else:
        print(f"仓库已存在，直接复用：{data['html_url']}")

    url = clean_remote(login, repo)
    if remote_url():
        git("remote", "set-url", "origin", url, quiet=True)
    else:
        git("remote", "add", "origin", url, quiet=True)
    print(f"remote origin -> {url}")
    _push(login, repo)
    print(f"\n完成：{data['html_url']}")
    print("开启 Actions：拿 push 上去的 commit 跑一次 CI 即可，失败会发邮件。")
    return 0


def _push(login: str, repo: str) -> None:
    branch = current_branch()
    clean = clean_remote(login, repo)
    dirty = clean.replace("https://", f"https://x-access-token:{token()}@")
    git("remote", "set-url", "origin", dirty, quiet=True)
    try:
        res = subprocess.run(
            ["git", "push", "-u", "origin", branch],
            cwd=ROOT, text=True, encoding="utf-8", errors="replace", capture_output=True,
        )
    finally:
        # 无论成败都还原，token 不落在 .git/config 里
        git("remote", "set-url", "origin", clean, quiet=True)

    blob = (res.stdout + res.stderr).replace(token(), "***")
    if res.returncode == 0:
        print(blob.strip())
        return
    low = blob.lower()
    if "workflow" in low and ("scope" in low or "refusing" in low):
        sys.exit(
            "推送被拒：token 没有 workflow 权限（仓库里有 .github/workflows/ci.yml）。\n"
            "Fine-grained token 请勾选 Permissions -> Workflows: Read and write；\n"
            "Classic token 请勾选 workflow。改完重跑 `python tools/gh.py bootstrap`。"
        )
    sys.exit(f"推送失败：\n{blob.strip()}")


def cmd_sync(args: argparse.Namespace) -> int:
    status, me = api("GET", "/user")
    if status != 200:
        sys.exit(f"token 无效或权限不足（HTTP {status}）：{me.get('message')}")
    login = me["login"]

    url = remote_url()
    if not url:
        sys.exit("还没有 origin，先跑 `python tools/gh.py bootstrap --repo zhengce`")
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", url)
    if not m:
        sys.exit(f"origin 不是 GitHub 地址：{url}")
    repo = m.group(2)

    git("add", "-A", quiet=True)
    if git_dirty():
        msg = args.message or "chore: 同步更新"
        git("commit", "-q", "-m", msg, quiet=True)
        print(f"已提交：{msg}")
    else:
        print("没有文件变化，只检查远端状态")
    _push(login, repo)
    print(f"\n{clean_remote(login, repo).replace('.git', '')}")
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    print("本地分支：", current_branch())
    print("远端地址：", remote_url() or "（未设置）")
    print("工作区：", "有未提交改动" if git_dirty() else "干净")
    res = subprocess.run(["git", "log", "--oneline", "-5"], cwd=ROOT,
                         text=True, capture_output=True)
    print("最近提交：\n" + (res.stdout.strip() or "（无）"))
    if remote_url():
        subprocess.run(["git", "fetch", "--quiet", "origin"], cwd=ROOT, capture_output=True)
        ahead = subprocess.run(["git", "rev-list", "--count", "origin/HEAD..HEAD"],
                               cwd=ROOT, text=True, capture_output=True)
        if ahead.returncode == 0:
            print("领先远端：", ahead.stdout.strip(), "个 commit")
    return 0


def cmd_release(args: argparse.Namespace) -> int:
    status, me = api("GET", "/user")
    if status != 200:
        sys.exit(f"token 无效（HTTP {status}）")
    login = me["login"]
    m = re.search(r"github\.com[:/]([^/]+)/([^/.]+)", remote_url() or "")
    if not m:
        sys.exit("还没有 GitHub remote，先 bootstrap")
    repo = m.group(2)
    payload = {
        "tag_name": args.tag,
        "name": args.title or args.tag,
        "body": args.notes or "",
        "draft": False,
        "prerelease": args.tag.startswith("v0."),
    }
    status, data = api("POST", f"/repos/{login}/{repo}/releases", payload)
    if status not in (200, 201):
        sys.exit(f"发版失败（HTTP {status}）：{data.get('message')}")
    print(f"Release 已发布：{data['html_url']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gh.py", description="zhengce 仓库发布工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("whoami", help="验证 token 并显示账号").set_defaults(func=cmd_whoami)

    b = sub.add_parser("bootstrap", help="建仓库 + 首次上传（一条命令搞定）")
    b.add_argument("--repo", default="zhengce")
    b.add_argument("--description", default="把中文政策文件转成可溯源的申报条件数据")
    b.add_argument("--private", action="store_true")
    b.add_argument("-m", "--message", default="")
    b.set_defaults(func=cmd_bootstrap)

    s = sub.add_parser("sync", help="提交并推送到 GitHub")
    s.add_argument("-m", "--message", default="")
    s.set_defaults(func=cmd_sync)

    sub.add_parser("status", help="查看本地与远端状态").set_defaults(func=cmd_status)

    r = sub.add_parser("release", help="在 GitHub 上发一个 Release")
    r.add_argument("--tag", required=True)
    r.add_argument("--title", default="")
    r.add_argument("--notes", default="")
    r.set_defaults(func=cmd_release)
    return p


if __name__ == "__main__":
    ns = build_parser().parse_args()
    raise SystemExit(ns.func(ns))
