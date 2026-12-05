# 维护者备忘

上传、更新、发版都走 `tools/gh.py`，不需要手动点 GitHub 网页。

## 一次性准备：拿到 token

**不要**用密码，也不要装 gh CLI。只需要一个 Personal Access Token。

### 方式 A：Classic token（推荐，最省事）

1. 打开 https://github.com/settings/tokens/new
2. Note 填 `zhengce-release`
3. Expiration 选 90 天（到期换新的，别选 No expiration）
4. 勾选 scope：**`repo`** 和 **`workflow`**
   - `workflow` 必须勾，否则推 `.github/workflows/ci.yml` 会被拒
5. Generate token，复制 `ghp_` 开头那一串

### 方式 B：Fine-grained token

1. https://github.com/settings/personal-access-tokens/new
2. Repository access 选 **All repositories**（选单个仓库就建不了新仓库）
3. Permissions 里给：Contents `Read and write`、Workflows `Read and write`、
   Administration `Read and write`、Metadata `Read-only`（默认已给）
4. Generate 后复制 `github_pat_` 开头那一串

## 把 token 放在本地

仓库根目录建文件 `.gh_token`，只写一行 token，不加引号、不留空行。
该文件已在 `.gitignore` 里，不会进仓库。

也可以 `setx GH_TOKEN xxx`，但需要重开终端。

## 三条命令

```bash
# 验证 token 是谁的
python tools/gh.py whoami

# 首次：建仓库 + 改占位符 + 提交作者改成你 + push
python tools/gh.py bootstrap --repo zhengce

# 以后每次改完代码
python tools/gh.py sync -m "feat: 增加区县级政策支持"

# 发版
python tools/gh.py release --tag v0.1.1 --title "v0.1.1" --notes "修了什么"
```

`bootstrap` 会自动做这些事：把 README 和 pyproject 里的 `OWNER` 换成你的账号、
把首个 commit 的作者改到你名下、用 API 建公开仓库、设置 remote、推送。
**不需要**先去 https://github.com/new 建空仓库。

## 成果展示页

线上地址：https://xuhanyao.github.io/zhengce/

页面由 `site/template.html` + 仓库里的真实样例数据构建，不手写数字：

```bash
python tools/build_site.py     # 重新生成 docs/index.html
python tools/gh.py sync -m "docs: 更新展示页"
```

`build_site.py` 会重跑一遍 drift 与 bench，所以页面上的指标永远和 CLI 输出一致。
改了 `fixtures/` 或 `examples/` 之后必须重建一次，否则页面还是旧数据。

## 安全约束

- token 只在 push 那一刻临时拼进 remote URL，push 结束（成功或失败）立刻还原，
  不会留在 `.git/config` 里
- 工具不执行 force push，远端有分叉就停下来报错
- token 权限只覆盖 `repo` + `workflow`，不给 `delete_repo`、不给 `admin:org`
- 怀疑泄露就立刻去 https://github.com/settings/tokens 撤销，换新的
