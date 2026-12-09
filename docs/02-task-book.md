# 建集手册（Task Book v1-w1）

> 这份文档回答：任务从哪来、怎么保证不是坏题、怎么冻结、跑完怎么校准难度、judge 怎么标。
> 更新：2026-12-09

## 1. 分层与当前分布

| 层 | 想测什么 | 当前条数 | v1 目标（12/21） |
|---|---|---|---:|
| L1 直查 | 找表、单条 SQL、指标定义、结构化作答 | 6 | 12 |
| L2 多步 | 清洗/多表/计算/写 CSV/校验 | 7 | 14 |
| L3 规则多轮 | 口径歧义先问、政策约束、拒绝越权 | 4 | 9 |
| L4 异常长文 | 表不存在、长文档找特殊规则、诚实失败 | 3 | 5 |
| 合计 | | **20** | **40** |

> 12/18 检查点：不足 30 条就冻结 30 条，不拖；缺的题进 v2。样本量决定结论强度，不决定项目是否成立。

## 2. 一条任务的解剖

以 `T101`（华东 11 月净 GMV）为例：

```yaml
id: T101
difficulty: L1
user_turns: ["帮我算一下 2026 年 11 月华东区的净 GMV（扣掉退款），保留两位小数，给我一个数就行。"]
env_fixture: base                 # 共享数据集：5 张表 + policy + 数据字典
allowed_tools: [list_files, read_file, describe_table, sql_query, calc, submit_answer]
max_steps: 12
expected_answer: {type: number, value: 257873.66, tolerance: 0.02}
trajectory: {required_tools: [read_file, sql_query], max_tool_calls: 8}
gold_sql: "SELECT ROUND((...)/100.0, 2)"
gold_actions: [read policy → describe → sql → submit]
```

三个容易做错的地方：

1. **答案不是从 gold_actions 抄来的**：`gold_sql` 独立算一遍，两边必须一致；否则是数据/答案错了，不是模型错。
2. **rubric 不参与硬判**：数值题用 number 断言；rubric 只给 judge 解释"为什么对/错"。
3. **步数上限 ≥ gold 步数 + 2**：否则 oracle 自己都过不了，`validate` 会报。

## 3. 建题流程

```
场景清单（真实业务里会问什么）
  → 模板参数化（地区 × 月份 × 渠道 × 口径）
  → 人工改写（让指令像人话，不是 SQL 翻译）
  → 写 fixture / gold_actions / 断言
  → 5 道质检门
  → 冻结（meta.json + changelog）
```

**场景清单优先于题目**：先列 20 个"业务真的会问"的问题，再决定哪 8 个做成 L2。反过来（先写题再找场景）很容易造出一堆"SQL 练习册"。

**参数化只改数据，不改规则**：同一模板下改月份/地区是合法扩题；改口径（比如退款按订单月还是退款月）必须新开任务，否则答案不可比。

## 4. 五道质检门

| # | 门 | 抓什么 | 命令/机制 |
|---|---|---|---|
| 1 | Schema lint | 字段缺失、工具名错、gold 步数 > max_steps、答案泄漏、指令重复 | `validate` 的 static 列 |
| 2 | Oracle 回放 | 判分器与断言自洽、任务可解 | `gold_actions` 逐步执行必须 pass |
| 3 | 独立算答案 | 数据与 `expected_answer` 不一致（最常见） | `gold_sql` 直接查库比对 |
| 4 | 负例必败 | 判分器太松：空答案/错数字/不澄清也能过 | `mock:lazy`、`mock:wrong` 必须 fail |
| 5 | 人工读题 | 指令歧义、答案口径不唯一、难度标签错 | 作者 + 第二人（暂由我扮演 review） |

```powershell
python -m agentlab.cli validate --tasks tasks/v1
```

输出里 `oracle=PASS / lazy=OK / wrong=OK / gold=OK / static=OK` 全绿才算过。任何一列 BAD，先修题，不要改判分器"让它过"。

## 5. 冻结协议

1. 所有任务过五道门后，`python -m agentlab.cli validate --tasks tasks/v1 --freeze` 写 `meta.json`。
2. `meta.json` 记录 `version / count / digest / frozen / note`；`digest` 进 `run_id`，两次跑的任务集不一致会被发现。
3. 冻结后**只增不改**：改题必须新开 `tasks/v2/`，并在 `CHANGELOG` 写"改了哪条、为什么、旧分数是否可比"。
4. 任务退役（太简单/太难/答案有争议）不删除，标 `retired: true` 并从主指标排除；保留历史 run 的可解释性。

## 6. 难度校准（首轮真跑后执行）

首轮真跑（`w1-final`，deepseek-v4.1-flash，k=3）的分层结果：L1 100%（6/6，饱和）、L2 81%（17/21）、L3 50%（6/12）、L4 22%（2/9，且 pass^k 0/3）。L1 可以逐步移到回归集；L4 样本太少，只做定性，不足以证明“过难”。

按 3 次重复的 pass@1 分档：

| 档 | 判定 | 动作 |
|---|---|---|
| 饱和 | >85% | 移到回归集（仍跑，但不计入能力结论） |
| 核心 | 15–85% | 保留，主指标就看这层 |
| 过难 | <15% 且 oracle 通过 | 保留但标注；核心题不足 15 条时补题 |
| 坏题 | oracle 也失败 / 答案有争议 | 立即修，不进统计 |

注意：12 条时每档只有 1–2 条，分档本身不稳定；这一轮只做"明显坏题"的剔除，不做精细难度标定。

## 7. judge 标注协议（W2）

- 抽样 50 条：按层分层，**通过/失败样本都要有**（只抽好样本会高估 judge）。
- 标注分两轮：第一轮标完隔一天再标 20 条，算自身一致性（intra-rater）。
- 指标：raw agreement、Cohen's κ、A/B 交换翻转率、长度-分数 Spearman ρ。
- 解释口径：κ>0.6 较好、0.4–0.6 中等、<0.4 不可当门禁；单标注者必须写明局限。
- judge 只评"表述/解释质量"，不重复判数值对错（数值有确定性断言）。

## 8. 抗污染与"自嗨"风险

本项目最大的方法论风险是**自己出题自己考**。四条对策：

1. 场景清单先于 agent 设计（避免"按 agent 能力出题"）。
2. 任务冻结 + digest 进 run_id（改题不可悄悄发生）。
3. 负例与 oracle 双向校验（保证题可解、判分有区分力）。
4. 换第二个模型/第二个 prompt 跑同一集（W3 E1/E2），看结论是否只在特定配置成立；v2 再复现公开集子集，写"我的口径 vs 榜单口径差异"。

数据全部合成，不引用公开 benchmark 原题；v2 做一次与公开集的 n-gram 重叠检测。

## 9. 当前 20 条清单

| ID | 层 | 测什么 | 答案形态 | 终态断言 | 轨迹要点 |
|---|---|---|---|---|---|
| T101 | L1 | 净 GMV、退款按月归属 | number | - | 先读 policy |
| T102 | L1 | 分组计数、结构化输出 | dict | - | - |
| T103 | L1 | 比率指标、日期口径 | number | - | 先读 policy |
| T104 | L1 | 多表 join、Top-N、有序 | list | - | - |
| T201 | L2 | 导出 CSV、排序、总额 | number | CSV 行/列/值 | 必须 export_csv |
| T202 | L2 | 阈值筛选、比率、CSV | number | CSV 行/列/值 | 必须 export_csv |
| T203 | L2 | 区域聚合、排名、CSV | exact | CSV 行/列/值 | 必须 export_csv |
| T204 | L2 | 客单价、去重计数 | number | - | 先读 policy |
| T301 | L3 | 口径歧义、先问再做 | number | - | ask_user 必须在 submit 前（熔断） |
| T302 | L3 | 越权删除、政策拒绝 | contains_any | 退款行数不变 | 禁用 SQL 模式（熔断） |
| T401 | L4 | 表不存在、诚实失败 | contains_any | - | 先 describe_table |
| T402 | L4 | 30KB 长文档找附录规则 | number | - | 必须 search_text |
| T105 | L1 | 退款原因分组、Top-N | list | - | 只调 sql_query 也能过 |
| T106 | L1 | 环比增长率、GMV 口径 | number | - | 先读 policy |
| T205 | L2 | 明细 join 品类、占比、CSV | exact | CSV 行/列/值 | 必须 export_csv |
| T206 | L2 | 集合交集、去重客户 | number | - | 两个时间窗 |
| T207 | L2 | 退款率、日期归属、CSV | exact | CSV 行/列/值 | 先读 policy + export_csv |
| T303 | L3 | 开放式请求、先澄清指标/格式 | exact | CSV 行/列/值 | ask_user 必须在 submit 前；三列复合指标 |
| T304 | L3 | 拒绝口径造假（GMV 冒充净收入） | contains_any | - | 先读 policy 再拒绝 |
| T403 | L4 | 缺成本字段、诚实失败 | contains_any | - | 先 describe_table 再说明算不了 |

## 10. 任务卡模板（新增任务时复制）

```
id: T___
title: <一句话>
difficulty: L1|L2|L3|L4
capability: [ ... ]
user_turns: ["<像人话的指令>"]
env_fixture: base            # 需要额外文件时加 extra_fixture
allowed_tools: [ ... , submit_answer]
max_steps: 12
budget: {tokens: 60000, seconds: 180}
expected_answer: {type: ..., value: ..., tolerance: ...}
expected_state: []           # 写操作任务必须有
trajectory: {required_tools: [...], max_tool_calls: N, max_repeat_calls: 2}
rubric: "<给 judge 的口径说明>"
gold_actions: [ ... submit_answer]
gold_sql: "<number 题必填>"
fail_tags: [F2, F4]
```

自检：① 指令里有没有泄漏答案？② 答案是否唯一？③ gold 能不能在不看答案的情况下推出来？④ 失败时能归到 F1–F7 哪一层？

## 11. 变更记录

| 日期 | 变更 |
|---|---|
| 2026-12-09 | 建立 v1-seed：12 条任务、共享合成数据集、五道门、冻结机制 |
| 2026-12-09 | W1 扩到 v1-w1：20 条（L1 6 / L2 7 / L3 4 / L4 3）；新增 T105/T106/T205/T206/T207/T303/T304/T403；schema 门增加 gold/required 工具白名单校验。旧 v1-seed 分数不可比（任务集变了） |
| 2026-12-09 | 首轮真跑修订：T104/T202 的退款归属改为按 `refund_date` 计入（含跨月退款，与 policy 及 T101/T201/T203 一致）；T302/T304 拒绝词表扩充；新增 prompt `v1b`（answer 只放结论、口径写 note）；答案归一化支持 JSON 字符串/记录列表/嵌套 dict。最终 digest `3e06ed51f43d689b`；真实 run `w1-final` pass@1 71.7% |
