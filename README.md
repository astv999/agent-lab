# agent-lab：自研 Agent + 自建评测集

从零实现一个企业数据/报表分析 Agent（ReAct + 工具调用 + 上下文预算 + 失败恢复），并为它自建一套可复现的评测集、判分器与实验报告。目标不是"跑通一个 demo"，而是能回答：**这个分数可不可信、失败归因到哪一层、下一版该改什么。**

> **这个仓库同时是面试准备的载体**：代码能跑只是底线，真正的交付物是作者能讲清架构与评测。
> 学习路线见 [docs/04-learning-plan.md](docs/04-learning-plan.md)，自测题库见 [docs/05-question-bank.md](docs/05-question-bank.md)，
> 常见误区见 [docs/06-misconceptions.md](docs/06-misconceptions.md)，进度板见 [TODO.md](TODO.md)。

## 当前状态（W1，2026-12-09）

| 项 | 状态 |
|---|---|
| Agent 循环（ReAct / 工具契约 / 卡死检测 / 预算 / trace） | ✅ 可跑 |
| 任务环境（fixture 复制 + SQLite seed + env hash） | ✅ |
| 任务集 v1-w1 | ✅ 20 条（L1 6 / L2 7 / L3 4 / L4 3），digest `3e06ed51f43d689b` |
| 判分器（状态 / 答案 / 轨迹 + 硬熔断） | ✅ |
| oracle / 负例 / gold_sql 三路校验 | ✅ 20/20 通过 |
| 批量执行（并发 / 断点 / 重试 / 成本） | ✅ |
| 报告（分层 / pass^k / CI / 成本）与两 run 对比 | ✅ |
| 从 trace 重判（不重跑模型） | ✅ |
| LLM-as-Judge + 人评校准 | ⏳ W2 |
| 真实模型全量跑批 | ✅ 20×3，pass@1 71.7% / pass^k 60.0%，error 0（`reports/report_v0.md`） |

> 最新真跑（`w1-final`，`deepseek-v4.1-flash` via OpenCode Go，prompt `v1b`）：pass@1 **71.7%** / pass^k **60.0%** / pass@k 85.0%；分层 L1 100% → L2 81% → L3 50% → L4 22%。详细结论、失败标签与 3 条归因见 [reports/report_v0.md](reports/report_v0.md)。

离线自检（不需要任何 API key）：

```powershell
cd agent-lab
python -m pip install -r requirements.txt
python -m agentlab.cli validate --tasks tasks/v1 --freeze
python -m agentlab.cli batch --tasks tasks/v1 --model mock:oracle --repeats 1
python -m unittest discover -s tests -v
```

换电脑 / 隔几周回来：先看 [TODO.md](TODO.md) 的「恢复步骤」与「下一步」，注意事项见 [docs/03-handover.md](docs/03-handover.md)。

## 真实模型跑批

### OpenCode Go（本机已验证）

```bash
python -m pip install -r requirements.txt
cp .env.example .env          # 填 OPENCODE_API_KEY=oc_sk_...
python -m agentlab.cli batch --tasks tasks/v1 --model opencode-go-deepseek \
  --prompt v1b --repeats 3 --concurrency 3
```

`configs/models.yaml` 里的 `opencode-go-deepseek` 指向 `https://opencode.ai/inference/go/v1`，模型 `deepseek-v4.1-flash`；Go 端点要求 `x-opencode-session`，已在 `default_headers` 里配置。Go 订阅内按 allowance 计费，报告里成本记为 0，token 用量仍完整记录。

### DeepSeek 官方

```powershell
Copy-Item .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY=sk-...
python -m agentlab.cli batch --tasks tasks/v1 --model deepseek-chat --repeats 3 --concurrency 2
```

`.env` 只放 key，不进仓库。

## 发布到 GitHub

仓库已发布到 GitHub；本机用 `gh auth login` 授权后推送。token 只放当前终端的环境变量，不要写进文件或聊天：

```powershell
# 方式一：先设置环境变量（只存在当前终端）
$env:GITHUB_TOKEN = "github_pat_xxx"   # classic token 需要 repo 权限
python scripts/publish_github.py --visibility public

# 方式二：直接运行，脚本用隐藏输入向你索取 token（不回显、不落盘）
python scripts/publish_github.py --visibility public
```

脚本自动从 `HTTPS_PROXY` 或 `git config http.proxy` 读取代理；需要覆盖时加 `--proxy http://127.0.0.1:7897`。

脚本会：校验 token → 用 `<login>@users.noreply.github.com` 配置本仓库提交身份 → 首次提交 → 创建仓库 → 推送；token 不写入 `.git/config`。仓库名默认 `agent-lab`，可用 `-Repo` 改。

## 常用命令

```powershell
# 静态 + oracle + 负例校验（改任务/判分器后必跑）
python -m agentlab.cli validate --tasks tasks/v1

# 跑批：mock:oracle / mock:lazy / mock:wrong / 真实模型名
python -m agentlab.cli batch --model mock:wrong --repeats 1 --run-id mock-wrong

# 生成报告
python -m agentlab.cli report --run runs/<run_id> --out reports/report_v1.md

# 两次 run 的配对对比（bootstrap CI + McNemar）
python -m agentlab.cli compare --a runs/<run_a> --b runs/<run_b>

# 只改判分器、不重跑模型：从 trace + env 快照重判
python -m agentlab.cli regrade --run runs/<run_id> --tasks tasks/v1
```

## 目录

```
agentlab/
  types.py      数据结构（TaskSpec / ChatMessage / GradeResult / Usage）
  llm.py        OpenAI 兼容客户端 + Mock + 缓存 + 重试 + 计费 + .env
  context.py    token 估算与上下文压缩
  prompts.py    系统提示词 v1 / v2（E2 消融用）
  tools.py      11 个工具 + 参数校验 + 错误分类
  env.py        任务沙箱（fixture、seed、hash、终态快照）
  agent.py      ReAct 循环、停滞检测、预算、终止
  trace.py      JSONL 事件流（大观察体单独存 obs/）
  tasks.py      任务加载 / 校验 / digest
  graders.py    状态、答案、轨迹判分 + 熔断 + 聚合
  stats.py      pass^k、cluster bootstrap、配对差、McNemar
  runner.py     并发跑批、断点续跑、成本汇总
  report.py     分层报告
  compare.py    两 run 配对对比
  cli.py        命令行入口
tasks/v1/       任务 YAML + fixtures（base 共享数据集 + T402 长文档）
scripts/        数据/任务生成脚本 + GitHub 发布脚本
tests/          47 个离线单测（无需网络）
docs/           计划、设计、建集手册、交接注意事项
TODO.md         跨电脑交接板：当前阶段 / 下一步 / 阻塞 / 决策
requirements.txt
runs/           每次运行的 trace/grade/env（不入库）
reports/        生成的报告
```

## 设计要点

1. **环境可复现**：每条任务复制一份 fixture、重建 SQLite、记录 `env_hash`；模型只改副本，原始 fixture 不变。
2. **三路校验，不让坏题混进来**：`gold_actions` 回放（判分器自洽）、`gold_sql` 独立算答案（数据与答案一致）、负例必败（判分器有区分力）。`validate` 一条命令全跑。
3. **判分分层 + 熔断**：状态 50 / 答案 30 / 轨迹 20；原始表被改、越权 SQL、未澄清就提交等硬约束一票否决；分数 ≥80 才算 pass。
4. **trace 是第一公民**：每次工具调用、错误类型、token、耗时都落盘；`regrade` 能只改判分器重算历史 run，改判分器不再需要重跑模型。
5. **稳定性和均值分开报**：`pass@k`（至少过一次）与 `pass^k`（k 次全过）并列；CI 按任务聚类 bootstrap，明确写出 n 小的时候只能看大效应。
6. **error ≠ 模型失败**：API/harness 异常记为 `verdict=error`、标签 F7，单独报告 error 率，不混进任务成功率。

## 非目标（v1 明确不做）

shell 执行、浏览器/GUI、多 agent、RAG、Web dashboard、线上 A/B、训练/微调。这些放在 `docs/00-plan.md` 的迭代路线里，按面试反馈再排。

## 已知限制

- 20 条任务（v1-w1）仍不足以做细粒度排名；W2 扩到 40 条再冻结。L4 只有 3 条，pass^k 0/3，结论只适合定性。
- 轨迹效率检查已饱和：60 次真跑中 59 次超过 `max_tool_calls`，分数集中在 86.7–95；W2 需要重标定，或把效率拆成单独指标，不要再用 10 分扣减表达。
- 答案归一化（JSON 字符串、记录列表、嵌套 dict）是工程选择，会让“数据对但表述啰嗦”的答案通过，报告里已注明；T205“销量是否扣退款”仍有题面歧义。
- T304/T403 的拒绝/诚实类答案仍用 `contains_any` 关键词判分，需 W2 judge 校准；当前结论不能完全替代人评。
- 工具全部是进程内 Python 实现，没有 OS 级沙箱；真实业务接入时需要容器/权限隔离（面试可讲这里的取舍）。
- 单标注者校准 judge 时，只能报自身一致性 + 局限，不能假装有双人标注。
- `mock:*` 只验证 harness 与判分器，不代表模型能力。

## 下一步

W1 的**项目部分**已完成（20 条任务、真跑 20×3、3 条失败归因）；W1 的**学习部分**正在补（M0–M4，见学习路线）。
W2：先由作者独立写 20 条任务 → 40 条冻结，再实现 judge 与人评校准；W3：v1 vs v1b 受控实验 + report_v1 + 面试材料。
