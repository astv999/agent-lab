# 交接与注意事项

> 更新：2026-12-10　｜　目的：换电脑、隔几周回来、或把项目交给别人时，不用翻聊天记录。
> 项目进度看 [TODO.md](../TODO.md)，架构看 [01-design.md](01-design.md)，学习路线看 [04-learning-plan.md](04-learning-plan.md)。
>
> **注意**：这个项目的目标是「作者学会 agent 架构与评测」，不是「agent 把代码写完」。
> 接手/恢复时，先看 TODO.md §0 的工作方式，再动代码。

## 1. 这个项目现在是什么状态

- P0 + W1 完成：Agent、11 工具、20 条任务、判分、跑批、报告、47 个单测。
- **首轮真跑已做**（`w1-final`，`deepseek-v4.1-flash` via OpenCode Go，k=3）：pass@1 71.7% / pass^k 60.0% / pass@k 85.0%，error 0；分层 L1 100% / L2 81% / L3 50% / L4 22%。报告 `reports/report_v0.md`。
- 所有 `mock:*` 的 100%/0% 仍只证明 harness 与判分器自洽；judge 与人评校准未做（W2）。
- 任务集 `v1-w1` 20 条（L1 6 / L2 7 / L3 4 / L4 3），digest `3e06ed51f43d689b`，`frozen: false`；W2 扩到 40 条再冻结。

## 2. 跨电脑环境

| 项 | 要求 | 说明 |
|---|---|---|
| Python | ≥ 3.11（本机 3.13.2） | 用了 `X \| None`、`dict[str, Any]` 等语法 |
| 依赖 | `pip install -r requirements.txt` | 只有 `openai` 与 `PyYAML`；测试全用标准库 |
| 测试 | `python -m unittest discover -s tests` | 47 个离线单测；不需要 pytest；不要为跑测试装新包 |
| 真跑依赖 | `.venv/` + `openai` + `OPENCODE_API_KEY` | 本机用 `.venv/bin/python`；OpenCode Go 端点见 `configs/models.yaml` |
| 容器 | 不需要 Docker | 工具是进程内 Python；没有 shell 执行 |
| 编码 | UTF-8 | Windows 控制台若乱码，设 `$env:PYTHONIOENCODING='utf-8'` |
| 路径 | 保持 `agent-lab/` 目录名 | `tasks/v1`、`configs/models.yaml` 是相对路径 |
| 密钥 | 每台机器单独 `.env` | `.env` 被 gitignore，不会随仓库同步 |

换机后先跑 `validate` + `unittest`，都绿再继续；`runs/` 不同步是正常的，历史 run 需要就在旧机器上留着，或把 `reports/` 一起提交。

## 3. 工作流约定（重要）

1. **先修题，不改判分器迁就题**：oracle 过不了、负例过了，先怀疑任务/断言，再怀疑判分器。
2. **改任务或判分器后必跑** `python -m agentlab.cli validate --tasks tasks/v1`。
3. **任务冻结后只增不改**：改题开 `tasks/v2/`，在 `docs/02-task-book.md` 写 changelog，并说明旧分数是否可比。
4. **一次实验只改一个变量**：模型 / prompt / 工具描述 / 上下文策略分开跑，用不同 `--run-id`。
5. **报差异必须带样本量与区间**：n=20 时只看大效应；不要用 3 个点的差异下结论。
6. **失败先归因再改**：F1–F7 必须落到一层；F7（harness/环境）不能算模型失败，要单列。
7. **judge 不能当唯一判据**：数值题优先确定性断言；judge 只评表述质量，并做人评校准。
8. **每个 run 留 config + trace + grade**：`runs/<run_id>/` 是证据，报告里的数字要能指回去。

## 4. 安全与红线

- `.env`、`runs/`、`.cache/`、`*.log` 不进 git；提交前 `git status --short` 看一眼。
- GitHub token 只放终端环境变量或脚本的隐藏输入，不写文件、不发聊天、不写进 `.git/config`。
- 不要把公司内部文档/截图/评测方案放进仓库；本项目数据全部合成。
- 公开仓库前检查 `docs/00-plan.md` 的求职措辞（不含公司名/薪资/联系方式，但会暴露在找工作）。
- 任何 API key 泄露：立刻在厂商控制台吊销并重建，不要只从 git 历史里删。

## 5. 已知的坑与有意为之的取舍

| 现象 | 原因 | 处理 |
|---|---|---|
| 首次跑 `validate` 卡住很久 | 旧版本用 tiktoken，import 时会联网下载词表 | 已移除，改用纯离线估算；不要加回来 |
| 单环境创建要 9 秒 | SQLite 逐条 INSERT，Windows 每条 fsync | `env.py` 把 seed 包在一个事务里；0.02s |
| `mock:oracle` 100%、`mock:wrong` 0% | 脚本回放/错误答案，不是模型 | 只用于冒烟，不能写进简历当模型效果 |
| `pass@k` 与 `pass^k` 差很大 | 模型稳定性差 | 两个都报；差值是"抖动"，不是平均分能解释的 |
| 报告 CI 很宽 | n=20，cluster bootstrap | 明写局限；扩到 40 条再谈排名 |
| 模型把答案包成 JSON/嵌套 dict | 工具调用常把结论序列化成字符串 | 判分器已归一化（JSON 字符串/记录列表/嵌套 dict）；不要把它当模型能力差异 |
| 59/60 次超 `max_tool_calls` | 模型探索偏多，平均 17.7 次调用 | 轨迹效率指标已饱和；W2 重标定或单列，不要用 10 分扣减 |
| OpenCode Go 401/400 | 端点要求 `x-opencode-session`，且 Go 与 Console 余额是两套计费 | 已在 `configs/models.yaml` 的 `default_headers` 里配置；不要用 Zen 的 `/zen/v1` 走 Go 模型 |
| `gh auth login` 写 `~/.config/gh` 失败 | agent 沙箱只放行 workspace 写入 | 用 `GH_CONFIG_DIR=$PWD/.ghconfig` 登录，或让用户在普通终端完成登录 |
| `report` 里成本为 0 | mock 没有真实 token 计费 | 真实模型跑批后看 `usage.cost_cny` |
| `git` 在 agent 沙箱里偶尔报 pipe 错误 | 平台限制，不是仓库问题 | 在普通终端执行 git；本机已验证可用 |
| `T402` 规则在 300 行之后 | 故意的长上下文任务 | 用 `search_text` 找"附录 Z"，不要默认 `read_file` 能读全 |

## 6. 关键设计决策（为什么是这样）

- **场景选企业数据/报表**：终态可精确断言、成本低、能覆盖多轮与权限约束；比 GUI/代码修复更适合 3 周做出可信评测。
- **工具是 Python 函数，不是 shell**：换来可复现与安全，代价是不能测"任意命令执行"类任务；这是 v1 明确边界。
- **prompt v1b 单独命名**：v1b 只改“answer 放结论、口径写 note”，保留 v1 原始版本做 W2 A/B；不要覆盖 v1。
- **答案归一化属于判分器能力**：JSON 字符串、记录列表、嵌套 dict 的解析都放在 graders 里，并在报告里声明；它不是“模型更聪明”。
- **判分三层 + 熔断**：状态断言最硬，答案次之，轨迹最软；原始表被改、越权 SQL、未澄清就提交一票否决。
- **执行与判分解耦**：trace + env 快照 + final.json 落盘，`regrade` 只改判分器不重跑模型。
- **11 个工具而不是更多**：工具越多，评测越像"框架能力"而不是"任务能力"；先固定工具集，再做描述消融。
- **先自研再对照**：W3 再复现公开基准子集，避免一开始就陷入框架细节。

## 7. 交接检查清单

离开一台电脑前：

- [ ] `git status --short` 无 `.env` / `runs/` / 大文件
- [ ] 提交或在本文件记下未提交改动
- [ ] 新增/修改任务后跑 `validate`，并确认 `meta.json` 的 count / digest 已更新
- [ ] 更新 `TODO.md` 的「当前阶段 / 下一步 / 阻塞」
- [ ] 新报告放 `reports/`，记下 `run_id` 与 digest
- [ ] 若换了任务集：`meta.json` 的 `digest` 已更新，旧报告标注"不可比"

接手一台新电脑：

- [ ] `git clone` + `pip install -r requirements.txt`
- [ ] `.env` 填 key（没 key 就只跑 mock）
- [ ] `validate` + `unittest` 全绿
- [ ] 读 `TODO.md` §3，从第一个未完成项继续
