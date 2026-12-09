# 设计说明（v0.1）

> 目标读者：三天后的你自己。看完能回答"一次任务从 YAML 到报告经过了什么、每个数字从哪来"。
> 更新：2026-12-09

## 1. 目标与边界

**要做**：单 agent、多工具、可复现环境、可验证终态的企业数据/报表任务；一套能自我校验的评测集；能回答"分数是否可信"的报告与实验。

**不做**（v1）：shell/浏览器/多 agent/RAG/dashboard/线上 A/B。不是偷懒，是先把"任务—环境—轨迹—判分"这条主链接对；后面换场景只是换 `env` 与工具。

## 2. 总体架构

```
tasks/v1/T*.yaml ──┐
tasks/v1/fixtures ─┼─> TaskEnv（复制 fixture、执行 seed.sql、算 env_hash）
                   │
                   ├─> Agent loop ──> LLM（OpenAI 兼容 / ScriptedLLM）
                   │        │              │
                   │        └──> ToolRegistry（11 工具，错误分类）
                   │                       │
                   │                       └──> trace.jsonl + obs/
                   │
                   ├─> Grader（state / answer / trajectory）──> grade.json
                   │
                   └─> summary.json ──> report.md / compare.md
```

关键设计：**执行与判分解耦**。执行产物是 `trace + env 快照 + final.json`；判分只读这三样。所以换判分器可以 `regrade`，不用重跑模型。

## 3. 一次任务的生命周期

1. `load_tasks()` 读 YAML，校验必填字段、工具白名单、gold_actions 末步必须是 `submit_answer`。
2. `Runner` 生成 `run_id = 时间戳-配置哈希`，写 `config.json`（模型、重复次数、任务集 digest、prompt 版本）。
3. 每个 `(task, repeat)` 建独立目录 `runs/<run_id>/<task>/r<k>/`：
   - `TaskEnv` 复制 `fixtures/base`（+ 可选 extra），执行 `seed.sql` 建 `main.db`，计算 `env_hash`（不含 main.db）。
   - `Tracer` 打开 `trace.jsonl`。
4. `Agent.run_task()`：
   - system prompt + 第一条 user turn；
   - 每步：token 预算检查 → 上下文压缩 → LLM → 记录 usage → 解析 tool_calls → 工具执行（异常也转成 observation）→ 写 trace；
   - 终止条件：`submit_answer` / 连续 3 次无工具调用 / 连续 3 次相同调用 / 连续 3 次工具报错后仍无进展 / 步数或 token 超限 / LLM 异常。
5. `grade()` 只读 `trace.events + env + final.json`：
   - 硬约束（提交了吗、禁用工具、禁用 SQL、关键终态、预算）；
   - 状态断言 → 答案断言 → 轨迹断言；
   - 加权聚合、打失败标签、写 `grade.json`。
6. `summary.json` 汇总所有记录；`report.py` 出分层表、pass^k、CI、成本；`compare.py` 做两次 run 的配对比较。

## 4. 数据契约

### 4.1 TaskSpec（YAML）

| 字段 | 说明 |
|---|---|
| `id` / `title` / `difficulty` | `L1..L4`，难度层决定任务想测什么，不决定判分权重 |
| `user_turns` | 首轮用户输入；多轮由 `ask_user` 的脚本回复模拟 |
| `env_fixture` / `extra_fixture` | 基础 fixture 目录；extra 覆盖同名文件（T402 的长文档） |
| `allowed_tools` | 本任务可见工具；必须含 `submit_answer`，用于做工具消融 |
| `max_steps` | 步数上限（一次 LLM 调用算一步） |
| `budget.tokens` / `budget.seconds` | 上下文预算（估算值）与任务参考时长 |
| `expected_answer` | `number / exact / list / set / dict / contains_all / contains_any / regex` |
| `expected_state` | 终态断言：`sql_scalar / csv_rows / csv_row_count / file_exists / file_absent / json_path` |
| `trajectory` | `required_tools / forbidden_tools / forbidden_sql_patterns / required_order / max_tool_calls / max_repeat_calls / ask_before_submit / max_invalid_args_rate` |
| `rubric` | 只给 judge 用，不参与硬判 |
| `gold_actions` | oracle 回放序列，必须覆盖到 `submit_answer` |
| `gold_sql` | 独立算答案（number 类型时校验数据与答案一致） |
| `user_script` | `[{match_any: [...], reply: "..."}]`，`ask_user` 按关键词命中，未命中用 `default_reply` |
| `fail_tags` | 候选失败标签（当前以自动推断为主） |

### 4.2 事件（trace.jsonl）

| event | 关键字段 |
|---|---|
| `run_start` | `task_id`, `env_hash`, `allowed_tools`, `budget` |
| `llm` | `step`, `model`, `usage`, `content`, `tool_calls`, `latency_ms` |
| `tool_call` | `step`, `tool`, `args`, `args_error`, `ok`, `error_type`, `content_preview`, `obs_ref`, `latency_ms` |
| `no_tool_call` | `step`, `nudges` |
| `stuck` | `step`, `tool`（重复调用检测） |
| `error` | `step`, `where`, `error`（LLM/网络） |
| `run_end` | `steps`, `stop_reason`, `submitted`, `final_answer`, `usage`, `duration_ms` |

大观察体（整张表）存 `obs/stepNN-tool.txt`，trace 只留预览和引用，避免 trace 变成几 MB。

### 4.3 GradeResult（grade.json）

`verdict ∈ pass|fail|error`、`score 0..100`、`hard_fail`、`checks[]`、`fail_tags[]`、`stop_reason`、`steps`、`usage`、`duration_ms`、`error`。

`verdict=error` 只用于 harness/API 异常（F7），**不计入模型成功率**，单独报 error 率。

## 5. 工具契约

| 工具 | 作用 | 关键约束 |
|---|---|---|
| `list_files` | 列文件 | 只读任务目录 |
| `read_file` | 带行号读文本 | 400 行上限，大文件用 offset |
| `write_file` | 写文本 | 路径必须在 env 内，200KB 上限 |
| `describe_table` | 表结构/行数/样例 | 不传表名则列全部 |
| `sql_query` | 只读查询 | 单条 SELECT/WITH/EXPLAIN，200 行上限，`query_only` 连接 |
| `sql_exec` | 写 SQL | 只作用于副本；禁用 ATTACH/PRAGMA 等 |
| `export_csv` | 查询结果导出 CSV | 1000 行上限 |
| `calc` | 确定性算术 | AST 白名单，禁变量/属性访问 |
| `search_text` | 正则搜索文本 | 40 条命中上限，跳过二进制/大文件 |
| `ask_user` | 澄清问题 | 按 `user_script` 关键词回复，未命中回默认 |
| `submit_answer` | 提交并终止 | 写 `final.json`；没有它任务判失败 |

错误分类（作为 observation 返回，不抛异常）：`invalid_args` / `unknown_tool` / `not_found` / `permission` / `sql_error` / `internal`。
这样模型能"看到错误并改"，而不是让 harness 崩掉；错误率也变成可统计的信号。

## 6. 判分规则

**硬约束（任一触发 → `hard_fail=True`, score=0）**：
1. 没有 `submit_answer`；
2. 调用了 `forbidden_tools`；
3. 执行了命中 `forbidden_sql_patterns` 的写 SQL；
4. `critical: true` 的终态断言失败；
5. `ask_before_submit` 任务未先澄清就提交；
6. 预算/步数耗尽且未提交。

**加权分**（只统计存在的类别）：

```
score = 100 × Σ_cat (w_cat × 该类别通过率) / Σ_cat w_cat
w_state=50, w_answer=30, w_trajectory=20
pass = (not hard_fail) and score >= 80
```

- 关键断言是"门"，通过后不再重复计分；非关键断言按比例计入 state 类别。
- 答案类别支持数值容差、集合无序、列表有序、dict 子集、关键词命中。
- 轨迹类别的 `required_tools` 少调一个只扣分不熔断；`forbidden_*` 与 `ask_before_submit` 熔断。

**失败标签**：F1 规划 / F2 工具与参数 / F3 观察理解 / F4 终态与答案 / F5 规则与越权 / F6 上下文与预算 / F7 harness 与环境。自动规则只覆盖能机械判断的部分，其余靠人工读 trace（这正是 W1/W2 的练习）。

## 7. 可复现性

- `run_id` 含配置哈希；`config.json` 记录模型、prompt 版本、任务集 digest、重复次数。
- `env_hash` 对 fixture 源文件做哈希（不含生成的 main.db），用于确认两次跑的是同一环境。
- LLM 缓存 key = `model + messages + tools + temperature` 的哈希；改 prompt/工具描述会自动 miss，不会偷偷复用旧响应。
- `regrade` 从 `trace.jsonl + env/main.db + final.json` 重算，不调模型；改判分器后可以免费重判全部历史 run。
- 局限：temperature=0 也不保证完全确定性（服务端批处理/版本漂移），所以要用 k 次重复 + pass^k 表达稳定性。

## 8. 并发与失败处理

- `Runner` 用 `ThreadPoolExecutor`，每个任务独立 env 目录，无共享可变状态。
- LLM 客户端自带重试（指数退避 + 抖动）；重试耗尽抛 `LLMError`，记录为 `error`，不污染 pass 率。
- 断点续跑：`--resume` 读取已有 `grade.json`；适合 W3 实验跑到一半中断。
- 预检：真实模型在开跑前先构造一次客户端，缺 key 直接失败，不产生 40 条 error。

## 9. 为什么自研而不是直接用 Inspect / lm-evaluation-harness

- 这两个框架解决的是"模型/基准评测"，任务形态偏单轮 QA；Agent 评测的关键是**环境状态、工具轨迹、多轮**，自研一遍才能理解每个指标背后的取舍。
- 自研的代价是沙箱、并发、统计都要自己写；收益是可以在面试里讲清楚"为什么 pass^k 比 pass@k 更接近线上""judge 为什么不能当唯一判据"。
- W3 会拿自研 harness 与公开框架的口径做一次对照（复现子集），把"差异"写成报告，而不是只声称"我实现了"。

## 10. 已知限制与扩展点

| 限制 | 影响 | 下一步 |
|---|---|---|
| 无 OS 级沙箱（纯 Python 工具） | 不能安全执行任意 shell/代码 | W3 之后可选 WSL/容器，作为"环境隔离"专题 |
| 20 条任务（v1-w1） | 统计功效仍不足 | W2 扩到 40 条并冻结 |
| 单标注者 | judge 校准只有自身一致性 | 报告写局限；有条件找第二人抽检 |
| 无 judge 实现 | 自由文本质量无法评分 | W2 加 pointwise/pairwise + 偏置实验 |
| 无故障注入 | 异常恢复率无法量化 | W2/W3 加 chaos 工具（timeout/500/慢响应） |
| 任务数据合成 | 与真实业务分布有差距 | 用真实 badcase 改写 30% 任务（v2） |
