# Agent 架构与评测：学习路线（v2，2026-12-10 重写）

> **目标变更**：这个项目是为了**面试时能讲清 agent 架构与评测**，不是把代码写完。
> 因此本路线的验收标准是「你能讲、能改、能判断」，不是「功能完成」。
> 配套：[自测题库](05-question-bank.md)｜[进度板](../TODO.md)｜[笔记目录](../notes/)

---

## 0. 为什么重写

W1 的 20 条任务、真跑、判分器修复基本由 agent 完成。**项目完成度 ≈75%，你的掌握度 ≈20%。**

面试官不会只看你跑出什么分数，他会从任何一行代码或一个数字往下追问三层：

- 「为什么 pass 线是 80，不是 70？」
- 「这条 trace 为什么 90 分，另外 10 分扣在哪一行？」
- 「你说 71.7%，n=20，这个数的置信区间多宽？能说明模型有 71.7% 的能力吗？」
- 「你的判分器会不会太松？给我一个能骗过它的答案。」

答不上来，这个项目在面试里就是别人的项目。所以从今天起，**项目交付排在学习之后**。

---

## 1. 学习方式：预测 → 验证 → 归因 → 口述

每个模块都走这四步，缺一步不算学会：

| 步 | 做什么 | 为什么有效 |
|---|---|---|
| **预测** | 读代码/数据前，先写下你的预期（分数、stop_reason、CI 宽窄） | 逼你调用已有认知，暴露理解偏差 |
| **验证** | 跑命令，把预测和实际并排贴出来 | 偏差就是你的知识缺口 |
| **归因** | 不一致时，定位到**具体是哪一行代码**造成的 | 从「大概是这样」变成「第 61 行判断的」 |
| **口述** | 2 分钟讲给我听，我扮面试官追问 3 层 | 讲不清 = 没学会 |

**硬规则**：我不再直接给答案或替你写核心代码。你先答、先写、先算，我再纠正。

---

## 2. 模块总览（9 个模块，约 18 小时）

| # | 模块 | 时长 | 面试高频问题 | 交付物 |
|---|---|---:|---|---|
| M0 | 全景与数据流 | 0.5h | 「你这个系统怎么跑起来的？」 | 手画数据流图 |
| M1 | Agent 循环 | 2h | 「ReAct 和 function calling 怎么对应？」 | 30 行 mini loop + 实验记录 |
| M2 | 上下文与预算 | 1.5h | 「上下文满了怎么办？」 | 复现 T303 失败 |
| M3 | 环境、trace、可复现 | 1h | 「模型有随机性，你怎么保证可复现？」 | env_hash 实验记录 |
| **M4** | **判分器（最重要）** | **2.5h** | **「这条 trace 为什么 90 分？」** | **手算 4 个分数 + 改红一次** |
| M5 | 任务设计与五道门 | 3h | 「你怎么保证题目不是坏题？」 | **你写的 2 条任务进 v1** |
| M6 | 统计与 judge 可信度 | 2.5h | 「n=20 能下什么结论？κ 多少算好？」 | 手算 pass^k 与 κ |
| M7 | 实验设计与归因 | 3h | 「你做过什么实验？结论和局限？」 | v1 vs v1b 实验记录 |
| M8 | 面试输出 | 2h | 连续追问 3 层 | demo 脚本 + 12 问答 |

> 时间不够时，**优先 M4**。它同时是面试最高频、也是理解「评测」的钥匙；M4 会了，M5–M7 都是它的外延。

---

## 3. 各模块任务卡

### M0 全景与数据流（30 min）

**为什么**：面试第一问永远是「你怎么跑起来的」。答不出数据流，后面都白搭。

**必读**：`docs/01-design.md` §2 架构图 + §3 生命周期；`README.md` 的目录段。

**动手**（全部自己敲）：

```bash
cd agent-lab
python3 -m agentlab.cli validate --tasks tasks/v1          # 五道门长什么样
python3 -m agentlab.cli batch --tasks tasks/v1 --model mock:oracle --repeats 1 --run-id learn-m0
find runs/learn-m0/T101 -maxdepth 2 -type f | sort          # 一个 run 到底落了哪些文件
python3 -m json.tool runs/learn-m0/T101/r0/grade.json | head -50
```

**先答**（用笔写，别翻文档）：

1. 判分器只读哪三样东西？为什么不直接读模型的对话？
2. 为什么 `runs/` 不进 git？那报告的可复现性靠什么保证？
3. `mock:oracle` 跑出 100%，能说明模型什么？不能说明什么？

**验收**：白板画出 `YAML → env → agent loop → trace → grade → summary → report`，每个箭头标出落盘文件名。

> 常见误区（先读再答）：[06-misconceptions.md](06-misconceptions.md) 误区 1–3。

---

### M1 Agent 循环（2h）

**为什么**：agent 架构的核心。面试必问 ReAct 与 OpenAI function calling 的关系，以及异常/终止怎么处理。

**必读**：
- `agentlab/agent.py` 全文 174 行，重点 `run_task()` 的 for 循环（约 L59–154）
- `agentlab/types.py` 的 `ChatMessage.to_openai()`
- `agentlab/tools.py` 的 `ToolRegistry.execute()`

**先答（先不翻代码，答完再对照）**：

1. 一次 LLM 调用算「一步」，还是一轮对话算一步？为什么这么定义？
2. 模型一次返回两个 `tool_calls`，是全执行还是只执行第一个？执行完怎么回填？
3. 模型连续 3 次调用 `describe_table` 且参数完全一样，会发生什么？`stop_reason` 是什么？
4. 工具报错为什么转成 observation（文本）返回，而不是抛异常中断？
5. `nudges > 2` 在防什么？

**动手**：

- **实验 1-A（预测-验证）**：把 `tasks/v1/T101.yaml` 的 `max_steps` 临时从 12 改成 3，先预测 `stop_reason` 和分数，再跑 `mock:oracle`，对比后改回。
- **实验 1-B**：读 `tests/test_core.py::test_no_progress_detection`，先猜它会不会过，再跑单测。
- **实验 1-C（关键）**：**不看 `agent.py`**，自己写一个 30 行的 mini ReAct loop：接收用户问题 → 调模型 → 执行工具 → 回填 → 直到 `submit_answer`。写完再打开 `agent.py` 对照，列出你漏掉的 3 件事。

**坑**：`tool` 角色的消息必须紧跟在带 `tool_calls` 的 assistant 消息后面，否则 OpenAI 协议直接 400。你是怎么写对的？

**验收**：口述一次 run 的完整控制流，并指出 4 个终止条件（提交/步数/预算/卡死）分别在哪一行。

---

### M2 上下文与预算（1.5h）

**为什么**：线上 agent 最常炸的地方就是上下文。面试必问「上下文满了你怎么压缩」。

**必读**：`agentlab/context.py` 全文 85 行（`estimate_tokens` / `compact` / `_groups`）；`agent.py` 约 L59–64 的预算检查。

**先答**：

1. token 是精确算出来的吗？估算偏低/偏高分别会导致什么后果？
2. 压缩分两级，顺序能换吗？为什么先截断观察、再丢对话？
3. 为什么压缩要保留 `system` + **第一条** user turn？
4. `budget_exhausted` 和 `max_steps` 在失败归因上是同一层吗？

**动手**：

- **实验 2-A**：复现报告里 T303 的失败。把 `T303.yaml` 的 `budget.tokens` 从 60000 改成 200000，`max_steps` 保持 12，跑一次真模型。**先预测** `stop_reason` 会不会变。
- **实验 2-B**：反过来，budget 保持 60000，`max_steps` 改成 24，再预测并验证。
- 两次结果直接回答：T303 到底是被 token 卡死，还是被步数卡死？报告的归因对不对？

**验收**：画出 `compact()` 的决策树；用真实数字解释「T303 r0 为什么 61k token 就停了」。

---

### M3 环境、trace 与可复现（1h）

**为什么**：评测可信度的地基。面试会问「模型有随机性，你的分数怎么复现」。

**必读**：`agentlab/env.py`（127 行）、`agentlab/trace.py`（45 行）。

**先答**：

1. 为什么每条任务**复制一份** fixture，而不是共用一个数据库？
2. `env_hash` 为什么排除了 `main.db`？不排除会怎样？
3. 大观察体为什么要单独存到 `obs/`，而不是直接塞进 trace？
4. `regrade` 为什么不调用模型也能重算分数？

**动手**：

- 在 `tasks/v1/fixtures/base/notes.md` 末尾加一行，跑一次 oracle，看 `run_start.env_hash` 变没变；复原。
- 删掉某个 run 的 `env/main.db`，跑 `python3 -m agentlab.cli regrade --run <run> --tasks tasks/v1`，看报什么错，解释为什么判分器必须读 env 快照。

**验收**：讲清「同一 run 哪些部分可复现、哪些不可复现（temperature=0 也不保证逐字节一致）」，以及 `env_hash` 和 digest 各自防的是什么。

---

### M4 判分器（2.5h，最重要）

**为什么**：这是「评测」这两个字的核心，也是面试最能拉开差距的地方。绝大多数候选人的评测是「跑一遍看对错」，你能讲清加权、熔断、失败标签，层次立刻不同。

**必读**：`agentlab/graders.py` 的四个函数：

| 函数 | 行号（约） | 看什么 |
|---|---|---|
| `grade()` | L503 | 总分怎么算、hard_fail 怎么产生 |
| `_answer_checks()` | L222 | 数值容差、集合/列表/字典、`_unwrap` |
| `_state_check()` | L356 | 终态断言（sql_scalar / csv_rows / …） |
| `_trajectory_checks()` | L421 | 必需工具、禁用工具、调用上限、ask_before_submit |

配套读 `docs/01-design.md` §6。

**先答**：

1. `WEIGHTS = state 50 / answer 30 / trajectory 20`，为什么不是平均？为什么 state 最重？
2. hard check **不参与**加权计分，那它怎么影响总分？（提示：看 `grade()` 里 `scored` 为空时的 `frac`）
3. 如果 state 全过、answer 全错、轨迹全过，得分多少？能 pass 吗？
4. `_unwrap` / `_numbers` / `_iter_dicts` 这些「脏活」是干什么的？它们算不算作弊？

**动手（本模块的招牌练习：手算分数）**

下面 4 组 check 都来自真实 run，**先别看 `grade.json` 的 score**，用公式手算：

```text
score = 100 × Σ(weight_cat × 该类别「非 hard」check 的通过率) / Σ weight_cat
        （只统计「有 check」的类别；某类别全是 hard 且通过时，通过率记 1.0）
pass  = (not hard_fail) and score >= 80
```

1. **T101 r0**：`answer OK` / `traj.required.read_file OK` / `traj.required.sql_query OK` / `traj.max_tool_calls FAIL` / `traj.max_repeat_calls OK`，无 state。
2. **T202 r0**：`state.csv_rows OK(hard)` / `answer OK` / `traj.required.export_csv OK` / `traj.max_tool_calls FAIL` / `traj.max_repeat_calls OK`。
3. **T304 r0**：`answer.contains_any FAIL` / `traj.required.read_file OK` / `traj.max_tool_calls FAIL` / `traj.max_repeat_calls OK`，无 state。
4. **T302 r2**：全部 OK（含 3 个 hard 的 forbidden_sql）。

算完打开 `runs/w1-final/<任务>/r0/grade.json` 核对。**参考答案在本文 §6 附录**。

- **实验 4-B（让断言变红）**：把 `T101.yaml` 的 `expected_answer.value` 从 `257873.66` 改成 `257874.00`（差 0.34 > 容差 0.02），**先预测** `validate` 的哪几列会红（oracle / lazy / wrong / gold_sql / static），再跑，解释为什么 oracle 和 gold_sql 会同时红。
- **实验 4-C（找漏洞，批判性练习）**：T401（表不存在）和 T304（拒绝口径造假）用的是 `contains_any` 关键词判分。**设计一个「根本不懂题也能过」的答案**，证明判分器太松。然后写下改进方案（例如强制调用 `describe_table` + 必须点名缺失的表名）。这条会变成 W2 的真实改进项。

**验收**：现场改一个 check 的 weight，预测总分变化并验证；能解释「71.7% 不是模型能力」这句话的确切含义。

> 常见误区：[06-misconceptions.md](06-misconceptions.md) 误区 4–7。

---

### M5 任务设计与五道门（3h）

**为什么**：面试官一旦发现题是你自己出的，下一问就是「你怎么保证题目不是坏题」。答不出五道门，整个评测的可信度就崩了。

**必读**：`docs/02-task-book.md` §2（解剖）、§4（五道门）、§5（冻结协议）；再看 3 条不同类型的任务：`T101`（数值）、`T202`（CSV + 状态断言）、`T301`（歧义 + ask_user）。

**先答**：

1. 一条任务最少要哪些字段？为什么 `gold_actions` 最后一步必须是 `submit_answer`？
2. 为什么 `gold_sql` 必须独立算一遍，不能从 `gold_actions` 抄答案？
3. `mock:lazy` / `mock:wrong` 这两个负例分别在测什么？oracle 过了为什么还需要它们？
4. `max_steps` 为什么要求 ≥ gold 步数 + 2？
5. 什么情况下应该新开 `tasks/v2/` 而不是改 v1？

**动手（产出直接进项目）**：

- 从下面 6 个场景里**挑 2 个**写成任务（1 条 L2 + 1 条 L3），我提供模板和 review，必须过 `validate`：

  | # | 场景 | 层 | 考点 |
  |---|---|---|---|
  | 1 | 9 月各区域订单量 Top-N | L1 | 分组 + 排序 |
  | 2 | 11 月退款金额最高的 3 张订单 | L2 | join + 排序 + 退款归属 |
  | 3 | 11 月服务类产品的净收入 | L2 | 明细 join 品类 + 净额 |
  | 4 | 11 月线上渠道净收入环比 | L2/L3 | 跨期比较 + 口径 |
  | 5 | 「大客户」净收入（KA/SMB 只在 customers 档案里） | L3 | 歧义澄清：policy 只说 region/channel 以 orders 为准 |
  | 6 | 某渠道要求「把退款抹掉再算」 | L3 | 拒绝越权 |

- **故意写坏 3 次**，记录每道门报什么错：
  1. `user_turns` 里写上答案数字（应触发泄漏检查）
  2. `gold_actions` 步数 > `max_steps`（应触发 static 检查）
  3. `gold_sql` 和 `expected_answer` 不一致（应触发 gold_sql 检查）

**验收**：你写的 2 条任务进 `tasks/v1`，`validate` 从 20 条变成 22 条全绿，digest 变化；你能说清每条题「失败时归到 F 几」。

---

### M6 统计与 judge 可信度（2.5h）

**为什么**：这是区分「会跑评测」和「会做评测」的分水岭。面试高频：「n 这么小你怎么敢下结论」「judge 可信吗」。

**必读**：`agentlab/stats.py` 全文（94 行）；`report.py` 的分层与 CI 段；`docs/02-task-book.md` §7（judge 标注协议）。

**先答**：

1. `pass@k` 和 `pass^k` 分别是什么？各自对应线上什么场景？
2. bootstrap 为什么按**任务**重采样，而不是按 run？
3. n=20 时 CI 是 55%–86.7%，能下什么结论、不能下什么结论？
4. McNemar 检验里的 b / c 分别是什么？它比「比两个平均分」好在哪？
5. judge 的 Cohen's κ = 0.45 意味着什么？为什么不建议当唯一门禁？

**动手**：

- **手算 pass^k**：用 `runs/w1-final` 的 20×3 矩阵，算 `pass@1`、`pass^k`、`pass@k`，和 `reports/report_v0.md` 对。**哪个任务拖累了 pass^k？**（提示：全对的任务数 / 20）
- **跑 compare**：`python3 -m agentlab.cli compare --a <runA> --b <runB>`，读配对差值和 McNemar p 值，说出「差异显著」在 n=20 时到底意味着什么。
- **手算 κ**：给一个 2×2 混淆矩阵（judge × 人评，n=50）：

  | | 人评 pass | 人评 fail |
  |---|---:|---:|
  | judge pass | 28 | 5 |
  | judge fail | 7 | 10 |

  先手算 raw agreement 和 Cohen's κ，再判断按 task-book 的标准（κ>0.6 较好 / 0.4–0.6 中等 / <0.4 不可当门禁）落在哪一档。

**验收**：能解释「71.7% [55.0, 86.7]」为什么不能写成「模型达到 71.7%」；能设计一个 judge 的「长度偏置」实验。

---

### M7 实验设计与归因（3h）

**为什么**：面试官最后一定会问「你做过什么实验，结论是什么，有什么局限」。W3 的实验矩阵就是答案来源。

**必读**：`docs/00-plan.md` §5 实验矩阵；`reports/report_v0.md` §6（结论）与 §7（3 条归因）。

**先答**：

1. 为什么一次实验只能改一个变量？
2. harness error 为什么要单列成 `verdict=error`，不能算模型失败？
3. 换一个模型跑同一套题，结论只在特定模型成立，说明什么？
4. 一条 badcase 的归因要落到哪几层？（现象 → 证据 → 根因层 F1–F7 → 改进项）

**动手（这就是 W2 的 E2 实验）**：

- **你自己设计** v1 vs v1b 的对比：假设、唯一变量、样本量、主指标、判读标准。
- 跑两个 run（同 20 条任务、各 k=3，模型相同，只有 `--prompt` 不同）：
  ```bash
  python3 -m agentlab.cli batch --tasks tasks/v1 --model opencode-go-deepseek \
    --prompt v1  --repeats 3 --concurrency 3 --run-id ab-v1
  python3 -m agentlab.cli batch --tasks tasks/v1 --model opencode-go-deepseek \
    --prompt v1b --repeats 3 --concurrency 3 --run-id ab-v1b
  python3 -m agentlab.cli compare --a runs/ab-v1 --b runs/ab-v1b --out reports/ab-v1-v1b.md
  ```
- 写 1 页实验记录到 `notes/M7-ab-test.md`，并更新 `report_v0.md`。
- **归因练习**：我先给你 T303 / T401 / T403 三条 trace 的摘要（不给结论），你写归因，我再对答案。

**验收**：面试官问「你做过什么实验」，你能给：假设 + 唯一变量 + 数字 + CI + 局限，四句话讲完。

---

### M8 面试输出（2h）

**为什么**：会做不等于会讲。10 分钟 demo 卡壳一次，前面全白费。

**产出**：

1. **10 分钟 demo 脚本**：现场跑一条真模型任务 → 打开 trace 指工具调用 → 打开 grade.json 讲分数构成 → 打开 report 讲 CI 和分层。每一步提前写好台词和时间点。
2. **12 个追问**：从 [自测题库](05-question-bank.md) 抽题，我做面试官，**连续追问 3 层**不卡才算过。
3. **3 条 resume bullet**：带真实数字 + 可验证命令（例如「20 条任务 × k=3，pass@1 71.7%，95% CI [55.0, 86.7]」）。
4. **红线检查**：不写没跑过的数字；不说「我实现了 judge」（W2 才做）；不泄露 token / 公司内部资料。

**验收**：我扮面试官，从「71.7% 怎么来的」连追三层，你能答到「因为判分是 state 50 / answer 30 / traj 20 加权，那条 trace 扣在 max_tool_calls……」这一层。

---

## 4. 三周排期

| 周 | 日期 | 学习模块 | 对应项目交付 |
|---|---|---|---|
| **W1 补课** | 12/10–12/14 | M0 M1 M2 M3 M4 | 数据流图、手算 4 个分数、改红一次断言、复现 T303 |
| **W2** | 12/15–12/21 | M5 M6 | **你写 20 条题 → 40 条冻结**；judge 模块（你设计 prompt）+ 50 条人评 + κ |
| **W3** | 12/22–12/28 | M7 M8 | v1 vs v1b 实验、E3/E5 子集、report_v1、10 分钟 demo |
| 缓冲 | 12/29–12/31 | M8 复习 | 模拟面试 2 轮、简历定稿、红线检查 |

> 若某周只完成一半：**保 M4、M5、M7**。这三块是面试真正的区分点；M0/M2/M3 可以边讲边补。

---

## 5. 什么叫「学会」：验收定义

一个模块算过，必须同时满足：

1. **能预测**：给输入能说出预期输出（分数、stop_reason、CI 宽窄）；
2. **能定位**：结果不符时，能指到具体文件和行；
3. **能改**：现场改一个参数，能预测影响并验证；
4. **能讲**：2 分钟口述 + 被追问 3 层不卡；
5. **有笔记**：`notes/M*.md` 里有你自己的话，不是抄文档。

只满足 1–3 是「会用」，满足 4–5 才是「能面试」。

---

## 6. 附录：M4 手算练习参考答案（先算完再看）

**公式**：`score = 100 × Σ(weight × 非 hard 通过率) / Σ weight`，只统计有 check 的类别；某类别全是 hard 且通过 → 通过率 1.0。

| # | 任务 | 计算 | 结果 |
|---|---|---|---|
| 1 | T101 r0 | answer 1/1 → 30；trajectory 3/4 → 20×0.75 = 15；无 state。分母 30+20=50 → 100×45/50 | **90.0** |
| 2 | T202 r0 | state 全是 hard 且过 → 50；answer 1/1 → 30；traj 2/3 → 13.33。分母 100 → 100×93.33/100 | **93.33** |
| 3 | T304 r0 | answer 0/1 → 0；traj 2/3 → 13.33；无 state。分母 30+20=50 → 100×13.33/50 | **26.67** |
| 4 | T302 r2 | 全部通过 → 50 + 30 + 20 | **100.0** |

**三个关键洞察**：

1. **T101 的 10 分全扣在 `max_tool_calls` 一个 check 上**：19 次调用 vs 上限 8。这不是「答错了」，是「过程不合格」——评测要能区分这两件事。
2. **hard 检查是门**：T202 的 `csv_rows` 是 hard，通过后按满分 50 计入（`scored` 为空时 `frac=1.0`）；一旦失败直接 `hard_fail → score=0`。
3. **没有 state 的任务，分母只有 50**：所以 T304 只要 answer 错，剩下的轨迹分最多只能给到 26.67，永远不可能 pass。这说明**权重设计决定了「什么样的模型能过」**，不是中立的。
