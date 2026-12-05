# zhengce

**把中国政策文件转成可溯源的申报条件数据。**

![python](https://img.shields.io/badge/python-3.10%2B-7C8F4E)
![dependencies](https://img.shields.io/badge/dependencies-0-C05F2C)
![license](https://img.shields.io/badge/license-Apache--2.0-8A6B45)
[![ci](https://github.com/xuhanyao/zhengce/actions/workflows/ci.yml/badge.svg)](https://github.com/xuhanyao/zhengce/actions/workflows/ci.yml)

`zhengce` 读一份政策文件（`docx` / `txt` / `md` / `html`），输出结构化 JSON：**谁能申报、卡哪几条门槛、要交什么材料、什么时候截止、能拿多少钱**。

**[在线成果展示 →](https://xuhanyao.github.io/zhengce/)**　可点击原文与结论互跳、两版政策漂移比对、评测基线。页面数据由仓库里的样例实时构建，不是截图。

每一条结论都带原文的字符区间（`span`），可以一键跳回原文核对。这一点是它和现有政策问答工具的主要区别——那些工具能给你答案，但没法让你验证答案。

---

## 为什么做这个

中文政策工具目前大多停在两步：

1. **摘要**：把 8000 字压成 300 字。读完还是不知道"我到底能不能报"。
2. **问答**：问"营业收入要求多少"，答"5000 万元"。但你不知道它是从哪句话读出来的，也不知道有没有别的条款把它推翻了。

申报现场真正需要的是第三种东西：**条款级、可核对、能跨版本比对**的结构化数据。这类工作目前基本靠人肉做，一份政策读半小时，一个区县一年几百份。

`zhengce` 做的就是这件事。它不追求"读懂政策"，只做三件确定的事：抽条件、标出处、比版本。

---

## 30 秒看效果

```bash
python -m zhengce extract fixtures/zjtx-2026.txt --engine rule --format md
```

真实输出（节选，省略了「谁可以申报」「材料清单」「政策依据」三节）：

```markdown
# 示例市工业和信息化局关于组织开展2026年度专精特新中小企业认定工作的通知

**层级**：市级　|　**地区**：示例市　|　**发文字号**：〔2026〕18号　|　**发布日期**：2026-11-28

## 硬性门槛

| 类别 | 指标 | 要求 | 期限 | 原文依据 |
|---|---|---|---|---|
| 主体资格 | — | 定性要求 | — | 在本市注册登记、具有独立法人资格的中小企业 |
| 规模门槛 | 营业收入 | >= 5000万元 | 上年度 | （二）上年度营业收入不低于5000万元 |
| 成长性 | 营收年均增速 | >= 5% | 近两年 | （三）近两年营收年均增速不低于5% |
| 研发投入 | 研发费用占营业收入比重 | >= 3% | 近两年 | （四）近两年研发费用占营业收入比重不低于3% |
| 知识产权 | 发明专利 | >= 2件 | — | （五）拥有与主导产品相关的有效发明专利2件以上 |
| 信用合规 | — | 定性要求 | 近三年 | （六）企业未被列入经营异常名录，近三年无重大安全、质量、环保事故 |

## 时间节点
- **申报截止**：2026-12-20

## 资助额度
- 奖励：最高 50万元

> 引擎 `rule`　可溯源比例 100%
```

换成 `--format json` 就是带 `span` 的机读版本：

```json
{
  "category": "规模门槛",
  "metric": "营业收入",
  "op": ">=",
  "threshold": 5000.0,
  "unit": "万元",
  "period": "上年度",
  "span": { "start": 197, "end": 216, "text": "（二）上年度营业收入不低于5000万元" }
}
```

`text[197:216]` 一定等于 `span.text`。这一点有测试守着（`test_every_span_points_to_real_text`）。

---

## 版本漂移比对

申报人真正关心的不是政策今天写了什么，而是**和去年比，什么地方变难了**。

```bash
python -m zhengce drift fixtures/jg-butie-2025.txt fixtures/jg-butie-2026.txt
```

```markdown
# 政策口径变化：jg-butie-2025 → jg-butie-2026

**风险等级**：高

**结论**：共 7 处变化：新增 1 处，收紧 3 处，删除 1 处，金额变化 1 处，时间变化 1 处

| 风险 | 类型 | 领域 | 变化前 | 变化后 | 说明 |
|---|---|---|---|---|---|
| 高 | 收紧 | 条件 | 营业收入 >= 3000万元 | 营业收入 >= 5000万元 | 营业收入 由 3000万元 调整为 5000万元 |
| 高 | 收紧 | 条件 | 设备投资额 >= 500万元 | 设备投资额 >= 800万元 | 设备投资额 由 500万元 调整为 800万元 |
| 高 | 收紧 | 条件 | 研发费用占营业收入比重 >= 2% | 研发费用占营业收入比重 >= 3% | 研发费用占营业收入比重 由 2% 调整为 3% |
| 中 | 新增 | 材料 | — | 第三方机构出具的设备投资额专项审计报告 | 新增材料：第三方机构出具的设备投资额专项审计报告 |
| 中 | 金额变化 | 金额 | 500万元 | 300万元 | 补贴上限由 500 万元调整为 300 万元 |
| 低 | 时间变化 | 截止 | 2025-11-30 | 2026-12-15 | 申报截止由 2025-11-30 调整为 2026-12-15 |
| 低 | 删除 | 材料 | 项目竣工验收报告 | — | 取消材料：项目竣工验收报告 |
```

加 `--fail-on-high`，风险等级为「高」时退出码为 `2`，可以直接卡在发布流程里：

```bash
python -m zhengce drift 旧版.docx 新版.docx --fail-on-high || echo "口径变了，先复核再发"
```

---

## 安装

零第三方依赖，标准库就够了。

```bash
git clone https://github.com/xuhanyao/zhengce.git
cd zhengce
python -m zhengce bench --engine rule     # 不用装任何东西就能跑
```

装成命令：

```bash
pip install -e .
zhengce extract 政策.docx
```

要求 Python ≥ 3.10。`docx` 用标准库 `zipfile` 直接解，**不需要 `python-docx`**。

---

## 两个引擎

| 引擎 | 依赖 | 特点 | 用途 |
|---|---|---|---|
| `rule` | 无 | 确定性、可复现、离线、微秒级 | CI 回归、无网络环境、批量粗筛 |
| `llm` | 一个模型 API | 能处理复合句、非标准表述 | 真实红头文件、单份精读 |
| `hybrid` | 同一个 | 模型为主，规则补空缺类别 | 日常默认 |
| `auto` | 无 | 有模型就用 `hybrid`，没有就降级 `rule` | 别人 clone 你的仓库时不会挂 |

配置任意一个通道即可：

```bash
# xAI Grok（首选）
export XAI_API_KEY=xai-xxx
export XAI_MODEL=grok-4.7

# NVIDIA NIM（约 40 req/min，无每日 token 上限）
export NVIDIA_API_KEY=nvapi-xxx

# Google AI Studio
export GEMINI_API_KEY=xxx

# 任意 OpenAI 兼容服务（硅基流动、火山方舟、通义等，需自己指定 BASE_URL）
export OPENAI_API_KEY=xxx
export OPENAI_BASE_URL=https://your-endpoint/v1
export OPENAI_MODEL=your-model

# 本地 ollama（会自动探测端口，没起服务就跳过，不会卡住）
export OLLAMA_MODEL=qwen2.5:7b
```

查看当前哪些通道可用：

```bash
python -m zhengce providers
```

多个通道按优先级自动降级：

```bash
export ZHENGCE_PROVIDERS=nvidia,openai,ollama
```

某个通道报 401/403 会立即跳过（重试没有意义），网络抖动才重试。

---

## 模型为什么不会瞎编

模型只负责「读懂」，不负责「定位」。

`llm` 通道的提示词强制每条结论带一个 `quote` 字段，要求逐字复制原文。代码拿到 `quote` 之后，自己在原文里做字符串定位：

- 定位成功 → 记下 `span`，可核对
- 定位失败（模型改了字、拼了句、加了省略号）→ `span` 为 `None`，`confidence` 下降，并写进 `warnings`

所以**"模型编造了一条不存在的门槛"会以"不可溯源"的形式暴露出来**，而不是混在结果里被当成真的。这是这个项目唯一不允许妥协的设计。

---

## 评测

```bash
python -m zhengce bench --engine rule                      # 规范文本
python -m zhengce bench --dir fixtures/hard --engine rule   # 脏文本
```

当前基线（`v0.1.0`，规则通道，离线）：

| 分组 | 样例数 | micro F1 | 可溯源 |
|---|---|---|---|
| `fixtures/` 规范文本 | 3 | **1.00** | 100% |
| `fixtures/hard/` 复合长句 + ①②③ 枚举 + 非标截止 | 1 | **0.92** | 100% |

**这组数字要打折看。** 样例是我为回归测试写的合成文本，不是真实政策分布，样本量也只有 4 份。真实红头文件里有扫描件、无边框表格、附件条款、字号错乱、上下级文件互相引用，规则通道会明显退化——`hard` 组比 `clean` 组低 8 个点，就是退化的开始。

指标的作用只有一个：**任何一次改动，本地 3 秒内能验证有没有把已修好的东西改坏**。它不是用来对外宣称准确率的。

扩大评测集是当前最需要外部输入的事，见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 架构

```
zhengce/
├── schema.py      数据模型；每个字段都能挂 span
├── normalize.py   中文数字、日期、金额单位、句子切分（纯函数，可单测）
├── loader.py      docx/txt/md/html → 纯文本（docx 用 zipfile 解）
├── rules.py       确定性规则抽取器（基线，也是保底通道）
├── providers.py   多 provider 抽象 + 自动降级 + 端口探测
├── llm.py         提示词、JSON 解析、quote → span 定位
├── drift.py       两版比对：新增/删除/收紧/放宽/金额/时限
├── render.py      结构化数据 → Markdown 申报清单
├── bench.py       字段级 P/R/F1
└── cli.py         命令行
```

数据流：

```
政策文件 ──loader──> 纯文本 ──rules──┐
                          └─llm─────┴─> PolicyDoc ──render──> Markdown
                                             └──drift──────> DriftReport
```

`PolicyDoc` 是唯一的数据契约，JSON 可以序列化后落库、进版本库、做 diff。

---

## 它不做什么

明确划界，避免误用：

- **不抓政策**。数据来源的合规性由使用者负责，项目里不带任何爬虫。
- **不内置 PDF 解析**。PDF 需要 `pdftotext -layout` 先转文本。引入二进制依赖会让"clone 就能跑"失效。
- **不判断企业是否符合条件**。它只抽条件、不裁决。核验是另一个问题（见 Roadmap）。
- **不输出政策全文**。原文的汇编权、数据库权归属有争议，仓库里只放合成样例。
- **不做政策解读**。它给的是条款和出处，不替你做判断。

---

## Roadmap

- [ ] docx 表格结构保留（现在表格被压成段落，`| 指标 | 数值 |` 型政策会掉条件）
- [ ] PDF 适配器（检测到 `pdftotext` 才启用，不打包）
- [ ] 企业画像 × 政策 → 缺口报告（"这条差 1200 万营收"）
- [ ] 国家 / 省 / 市三级同主题政策的口径叠加分析
- [ ] 评测集从 4 份扩到 100 份，公开标注规范
- [ ] `zhengce serve`：本地 HTTP 接口，供前端高亮原文

---

## 贡献

最需要的三样东西，按价值排序：

1. **真实政策样本**（脱敏后）：一个区县的完整年度文件，比十份合成样例有用。
2. **金标修正**：跑一遍 `bench`，指出哪条抽错了、正确答案是什么。
3. **规则补充**：新的表述变体（"不低于"/"达到"/"应不少于"这类同义句式）。

提交前请确认：

```bash
python -m unittest discover -s tests -t . -v
python -m zhengce bench --engine rule --min-f1 0.90
```

细节见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 关于样例数据

`fixtures/` 下所有文件都是**合成的测试数据**，地名一律用"示例市""示例区"，内容为构造，不对应任何真实政策或真实机构。目的是给回归测试一个稳定输入，不是提供政策文本。

---

## License

Apache-2.0，见 [LICENSE](LICENSE)。

---

## English

`zhengce` converts Chinese policy documents into traceable, machine-readable eligibility data: who may apply, what thresholds apply, which documents are required, deadlines, and funding caps. Every extracted field carries a character-level `span` pointing back to the source sentence, so results can always be verified. It also diffs two versions of the same policy and reports what got stricter.

Zero dependencies. Standard library only. `docx` is parsed with `zipfile`, no `python-docx` needed. `python -m unittest discover -s tests -t .` runs the full suite in under a second.
