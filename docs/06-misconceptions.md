# 常见误区清单（面试官最爱抓的点）

> 用法：每条先看你自己的直觉，再看「错在哪 / 准确版」，最后跑「自查」验证。
> 这份清单会随学习进度增长；**答错一次就记一条，比背正确答案有用**。
> 配套：[学习路线](04-learning-plan.md)｜[自测题库](05-question-bank.md)

---

## 误区 1：「判分器不读对话记录，只看最终产物」

**你的直觉**：对话是过程，最终产出才是结果，所以对话记录对判分没意义。

**错在哪**：把「对话记录」等同于「模型的自然语言」了。`trace.jsonl` 里有两类东西，判分器对它们的态度完全不同：

| trace 内容 | 是否参与硬判 | 用途 |
|---|---|---|
| `llm` 事件的 `content`（模型自然语言） | ❌ 不参与 | 只看它容易「嘴对」；留给人工归因和 W2 的 judge |
| `tool_call` 事件（工具名、参数、是否成功、错误类型） | ✅ 参与 | 轨迹断言的**唯一**证据来源 |

如果判分器真的不读 trace，下面四类断言会全部失效：

- `required_tools`（T201 必须调用 `export_csv`）——不读 trace 就没法知道调没调；
- `forbidden_sql_patterns`（T302 禁止 `DELETE FROM refunds`）——不读 trace 就没法知道 SQL 写没写；
- `max_tool_calls` / `max_repeat_calls`——不读 trace 就数不出调用次数；
- `ask_before_submit`（T301 必须先 `ask_user`）——不读 trace 就没法判先后顺序。

对应的 F2（工具与参数）、F5（规则/越权）、F6（预算/循环）三个失败标签也会全部失效。

**准确版**：判分器读**三样**，各有分工：

| 读取对象 | 回答什么问题 | 典型断言 |
|---|---|---|
| `trace.jsonl` | **过程合不合规**、失败归因 | required/forbidden tools、max_tool_calls、ask_before_submit |
| `env/` 快照（含 `main.db` 和模型写的 `out/`） | **终态对不对**（真实产物） | `csv_rows`、`sql_scalar`、`file_exists` |
| `final.json` | **答案对不对** | `number` / `exact` / `list` / `contains_any` |

还有一层要分清：**判分标准**不是被评对象。`TaskSpec`（`expected_answer` / `expected_state` / `trajectory`）是尺子，`trace + env + final` 是被量的东西，`grade.json` 是结果。

**为什么必须读 env 快照**：模型会「说而不做」。T201 要求真导出 CSV，判分器之所以能确认正确，是读了 `env/out/channel_revenue_2026-11.csv`，不是听模型说「已导出」。反过来，W1 真跑里 T401 模型编造了订阅收入——它「说」得很完整，但库里的表根本不存在。

**面试追问**：「那模型自然语言在评测里到底有什么用？」
→ 只用于 judge（表述质量）和人工归因，不参与硬判；数值/状态题优先确定性断言。

**自查**：
```bash
python3 -c "import json,collections;from pathlib import Path;\
ev=[json.loads(l) for l in Path('runs/w1-final/T201/r0/trace.jsonl').read_text().splitlines() if l.strip()];\
print(collections.Counter(e['event'] for e in ev))"
# tool_call 有 13 条 → 上限 10 → 扣分；这条信息只可能来自 trace
python3 -c "import json;from pathlib import Path;\
g=json.loads(Path('runs/w1-final/T201/r0/grade.json').read_text());\
print([ (c['id'],c['ok'],c['detail']) for c in g['checks'] if c['id']=='traj.max_tool_calls'])"
```

---

## 误区 2：「mock:oracle 100% 只说明评测框架链路通了」

**你的直觉**：都是 mock 的产出，说明不了什么，只能说明链路跑通。

**错在哪**：低估了 oracle 能证明的东西，而且「mock 产出」这个说法不准确。

`mock:oracle` 不是随机造数据，而是 **`ScriptedLLM.from_actions(gold_actions)`**——把人类写的标准动作序列（读 policy → describe → sql → submit）当脚本回放。它测的是「**上界可达 + 判分器不误杀正确解**」。

**准确版**：三路 mock 各证明一件事，合起来才构成「判分器既不误杀也不放水」：

| mock | 期望结果 | 证明什么 | 不证明什么 |
|---|---|---|---|
| `mock:oracle` | 100% | 题可解、判分器不误杀正确解、env/断言自洽 | 判分器有区分力、难度合适、prompt 好坏 |
| `mock:lazy` | 0% | 不干活（不调工具/不提交）不能过 | 模型能力 |
| `mock:wrong` | 0% | 乱答（直接交错的答案）不能过 | 模型能力 |

**特别强调 oracle 不证明难度**：太简单和太难的题，oracle 都是 100%——因为 oracle 走的是人类写的最优路径，它根本不经过「模型自己规划、选工具、读观察、改错误」这些真正被测的能力。所以 `validate` 全绿只是**入场券**，不是评测结论。

**面试追问**：「oracle 都 100% 了，为什么还要花钱跑真模型？」
→ 因为 oracle 跳过了模型能力本身；真跑才有 pass@k / pass^k 和失败归因。

**自查**：把 T101 的 `expected_answer.value` 改成 `257874.00`，跑 `validate`——oracle 会红（证明它测自洽性）；但它永远不会告诉你「这题是不是太难」。

---

## 误区 3：「`tasks/v1/*.yaml` 是模型的输入输出记录」

**你的直觉**：yaml 记录模型的输入输出。

**错在哪**：概念混淆——**任务规格（spec）vs 运行轨迹（trace）**。这是两个完全不一层的东西：

| | 是什么 | 谁写的 | 类比 |
|---|---|---|---|
| `tasks/v1/T101.yaml` | 任务定义：题面、允许工具、答案断言、`gold_actions`、`gold_sql` | **你手写**（`scripts/build_dataset.py` 生成） | 卷子 |
| `runs/<run_id>/T101/r0/trace.jsonl` | 这一次运行的输入输出事件流 | 运行时自动写 | 答卷过程 |

面试时说「我的评测集是模型跑出来的 yaml」，会直接暴露没做过项目。

**准确版：完整产物链**（被问你「yaml 到报告中间有什么」时，按这个顺序答）：

```text
① tasks/v1/T101.yaml + tasks/v1/fixtures/base/     ← 输入：任务定义 + 数据集
        │  load_tasks() / TaskEnv
        ▼
② runs/<run_id>/T101/r0/env/                        ← 环境快照
     ├── main.db            （seed.sql 建出来的库）
     ├── policy.md / data_dictionary.md / notes.md
     └── out/…              （模型真正写出来的产物，如 T201 的 CSV）
③ runs/<run_id>/T101/r0/trace.jsonl                 ← 过程记录（事件流）
     + runs/<run_id>/T101/r0/obs/                   （大观察体，单独存）
④ runs/<run_id>/T101/r0/final.json                  ← submit_answer 写入的答案
        │  grade()
        ▼
⑤ runs/<run_id>/T101/r0/grade.json                  ← 单次判分：verdict/score/checks/tags
        │  summarize()
        ▼
⑥ runs/<run_id>/summary.json                        ← 整批汇总（所有 records）
     + runs/<run_id>/config.json                    ← 模型/repeats/prompt版本/任务集digest
        │  build_report()
        ▼
⑦ reports/report_<run_id>.md                        ← 分层、pass@k/pass^k、CI、成本
```

**面试追问**：「你怎么保证两次跑的是同一套题？」
→ 任务集 digest 由所有 `TaskSpec` 算出，写进 `run_id` 和 `config.json`；改题 digest 就变，旧分数自动不可比（我们改 T104/T202 时 digest 从 `4417…` 变成 `3e06…`，历史 run 标注不可比）。

**自查**：
```bash
git log --oneline -- tasks/v1/T101.yaml     # yaml 是你/脚本写的，不是模型写的
cat runs/w1-final/config.json | grep digest # 对比 tasks/v1/meta.json 的 digest
find runs/w1-final/T201/r0 -type f | sort   # 亲眼看一下 7 层产物里的 ②–⑤
```

---

## 误区 4：「分数高就说明模型强」

**W1 的真实数字**：同一批 trace（`w1-opencode-k3-v1b`），旧判分下 pass@1 = **45.0%**；修完判分器（长句数值解析、JSON/记录列表/嵌套 dict 归一化）+ 修正 T104/T202 的 gold 之后，**同批 trace 重判 = 68.3%**——模型一次都没重跑。干净重跑新任务集才是 71.7%。

所以「分数」里至少混着三层：模型行为、判分器质量、题目正确性。

**准确版**：报告必须能拆开这三层。手段就是：`mock` 三路（判分器自洽/有区分力）+ `gold_sql`（题面与数据一致）+ `regrade`（不重跑模型即可重判）。

**面试追问**：「你的 71.7% 里有多少是模型贡献的？」
→ 诚实答：同批 trace 重判就从 45.0% 到 68.3%，这部分是评测流水线修准的，不是模型变强；干净重跑的 71.7% 才有模型随机性。**能主动说出这一点，比报一个漂亮数字更加分**。

---

## 误区 5：「71.7% 就是模型的能力值」

CI 是 **55.0–86.7**（n=20，cluster bootstrap）。点估计只是「这套题、这个模型、这 60 次运行」的描述统计。

**准确版**：能说「在这 20 条任务上 pass@1 为 71.7%」；不能说「模型能力 71.7%」，不能说「高 3pp 就更好」（CI 会重叠）。L4 只有 3 条，pass^k 0/3，只能定性。

**面试追问**：「n=20 你怎么敢说 L4 难？」
→ 不说「难」，说「这 3 条 L4 上 9 次运行只过 2 次，样本太小，只能作为下一轮补题的方向」。

---

## 误区 6：「判分器把题判红了，就改判分器」

**项目铁律**：先修题，不改判分器迁就题。理由是你能改判分器让题过，就能让所有题都过，评测立刻失去意义。

**W1 实例**：T104 和 T202 一开始「模型判错」，查下来是 **gold 错了**——只扣了 11 月订单的退款，漏了 10 月订单在 11 月发生的跨月退款，与 policy 和 T101/T201/T203 的口径不一致。模型反而是对的。结论：改题 + 改 `gold_sql`，不改判分器。

**自查**：看到红先问三句——① gold 独立算过吗？② 断言的容差合理吗？③ 题面口径唯一吗？

---

## 误区 7：「API 报错/工具崩了也算模型失败」

`verdict=error`（F7）是 **harness/环境** 失败，不是模型能力问题。如果混进成功率，两个后果：① 自己的 bug 看起来像模型不行；② 两个版本的比较失真。

**准确版**：报告里 error 率单列；归因时 F7 只指向我们自己的代码/网络/环境。

**自查**：`runs/w1-final/summary.json` 里 error 数为 0——这是「可以开始谈模型」的前提。

---

## 误区 8：「任务冻结了还能随手改两笔」

冻结后**只增不改**：改题会让历史分数不可比，而你无法区分「分数变了」是模型变了还是题变了。

**准确版**：要改就开 `tasks/v2/`，写 changelog 说明「改了哪条、为什么、旧分数是否可比」；`meta.json` 的 digest 会变，旧 run 标注不可比。

---

## 增长规则

每答错一题、每踩一个坑，就回这里加一条。面试前把这份清单读一遍——**你能主动说出自己的误区，比假装没有误区可信得多**。
