# TODO / 交接板

> 更新：2026-12-09（W1 完成：20 条 + 首轮真跑）　｜　跨电脑恢复上下文就看这一页；每完成一项就改这里。
> 设计背景见 [docs/00-plan.md](docs/00-plan.md)，具体规范见 [docs/02-task-book.md](docs/02-task-book.md)。

## 0. 换电脑后 3 分钟恢复

```powershell
git clone <repo-url> agent-lab
cd agent-lab
python -m pip install -r requirements.txt
Copy-Item .env.example .env        # 填 DEEPSEEK_API_KEY
python -m agentlab.cli validate --tasks tasks/v1
python -m unittest discover -s tests
```

两条命令都绿 = 环境正常。`runs/`、`.env`、`.cache/` 不同步（gitignore），换机后重新生成即可。

## 1. 当前阶段

**W1 完成：20 条任务（v1-w1）+ 首轮真跑 20×3 + 3 条失败归因**（12/09）。
模型 `deepseek-v4.1-flash`（OpenCode Go）：pass@1 **71.7%** / pass^k **60.0%** / pass@k 85.0%，error 0；报告 `reports/report_v0.md`。
下一步 W2：40 条冻结、judge 校准、prompt v1 vs v1b 受控对比、max_tool_calls 重标定。

## 2. 已完成（P0 + W1，2026-12-09）

- [x] 自研 ReAct Agent：11 工具、上下文预算、停滞检测、错误恢复、全量 trace
- [x] 任务环境：fixture 复制、SQLite seed、`env_hash`、终态快照
- [x] **20 条任务 v1-w1**：L1 6 / L2 7 / L3 4 / L4 3，digest `3e06ed51f43d689b`
  - 新增 L1：T105 退款金额 Top2 原因、T106 GMV 环比
  - 新增 L2：T205 品类销量占比 CSV、T206 复购客户占比、T207 渠道退款率 CSV
  - 新增 L3：T303 经营情况先澄清再出表、T304 拒绝口径造假
  - 新增 L4：T403 缺失成本数据毛利率（诚实失败）
  - 生成脚本 `scripts/build_dataset.py` 仍是 fixture + 任务的唯一来源
- [x] 判分器：状态 50 / 答案 30 / 轨迹 20 + 硬熔断 + F1–F7 标签
- [x] 五道门：schema / oracle / gold_sql / 负例 / 泄漏与重复，20/20 全绿
- [x] schema 门加固：`gold_actions` / `trajectory.required_tools` 必须在 `allowed_tools` 内（配 2 个单测）
- [x] Runner：并发、断点续跑、缓存、成本汇总；`report` / `compare` / `regrade`
- [x] **真实模型首跑**：20 条 × k=3 = 60 次，0 error；pass@1 71.7% / pass^k 60.0% / pass@k 85.0%，L1 100% / L2 81% / L3 50% / L4 22%；run_id `w1-final`
- [x] **3 条失败归因**（T303 不澄清+预算耗尽、T401 缺表编造订阅收入、T403 无成本字段编造毛利率；另 T304 未拒绝口径造假）
- [x] 真跑修出的问题：T104/T202 gold 退款归属错误、长句数值解析、JSON/记录列表/嵌套 dict 归一化、`list_files` 相对路径 bug、prompt `v1b` 分离 answer/note
- [x] 47 个离线单测全过；mock oracle k=2 40/40 全过、lazy/wrong 负例 0/20 全拒
- [x] 文档：计划、设计、建集手册；life 侧索引
- [x] GitHub 发布脚本 + `.gitignore` / `.gitattributes`；本机已 clone，W1 改动做本地提交（push 待凭据）

## 3. 下一步（W1，按日期）

- [ ] **12/10 三**：读 `docs/01-design.md`；跑 §0 两条命令；记 3 个疑问
- [ ] **12/11 四**：改 T101 容差（0.02→100）看断言变红再改回；读 `graders.py::_answer_checks`
- [x] **12/12 五（已提前完成）**：新增 3 条 L2 任务（T205/T206/T207），复用 base fixture，过 `validate`
- [x] **12/13 六（已提前完成）**：新增 2 条 L3（T303 歧义、T304 口径造假）+ 1 条 L4（T403）+ 2 条 L1（T105/T106）
- [ ] **review 8 条新任务**：业务意图、答案唯一性、断言是否过严/过松（T205“销量是否扣退款”已暴露歧义，W2 修）
- [x] **12/14 日（已完成）**：真实 API 跑 20 条；3 条失败 trace 归因（现象→证据→根因层→改进项）
- [x] 更新 `report_v0`，把 3 条归因写进第 6–7 节
- [ ] W2 待办：max_tool_calls 重标定（59/60 超限）；T205 题面消歧；prompt v1 vs v1b 受控对比

## 4. W2 / W3

- [ ] **12/18 检查点**：任务数不足 30 就冻结 30 条，不拖
- [ ] 补到 40 条并冻结（`validate --freeze`，更新 `meta.json`）；先修 T205 歧义、重标 max_tool_calls
- [ ] prompt v1 vs v1b 受控对比（同模型、同任务、`--prompt` 切换，配对 bootstrap）
- [ ] judge：pointwise + pairwise + A/B 交换；50 条人评；raw agreement + Cohen's κ + 偏置实验
- [ ] 两版本对比（prompt v1 vs v2 或模型 A/B），配对 bootstrap CI
- [ ] E1–E6 实验矩阵（见 `docs/00-plan.md` §5）
- [ ] `report_v1` + 10 分钟 demo + 12 问答 + 3 条简历 bullet
- [ ] 12/29–12/31：补 demo 卡点、简历定稿、红线检查

## 5. 待决策

- [ ] 12/18：40 条还是 30 条冻结（按实际完成度，不硬撑）
- [ ] 第二个模型选谁（E1 模型对比 / 评测集交叉验证）
- [ ] 公开仓库是否加 LICENSE（MIT / Apache-2.0）
- [ ] `docs/00-plan.md` 里“求职/面试”措辞是否保留（公开仓库，无公司名与隐私）
- [ ] 任务 v2 是否引入真实 badcase 改写（占 30%）

## 6. 当前阻塞 / 外部依赖

- [x] GitHub 仓库：<https://github.com/astv999/agent-lab>（public / main / `ef73a08`）；本机已 clone 到 `agent-lab/`
- [ ] ⚠️ 推送凭据：2026-12-09 会话中暴露的 PAT 需撤销；本机 push 需新 token 或 git 凭据（本次只做本地提交）
- [x] 真实跑批：已用 OpenCode Go（`OPENCODE_API_KEY`）完成 `w1-final`（20×3，60 次，0 error）；`.env` 不入库
- [ ] 推送：本机 `gh` 已安装（2.106.1），但登录配置写入 `~/.config/gh` 被沙箱拦截；需重做一次设备授权并把配置写到工作区或 home
- [ ] judge 模块：W2 实现，当前缺失
- [ ] 故障注入（timeout/500）：W2/W3 再加，当前 L4 只有缺表与长文档

## 7. 每次收工前（换电脑必做）

- [ ] `git add -A && git commit -m "..."`（或在 TODO 里记下未提交改动）
- [ ] 更新本页「当前阶段 / 下一步 / 阻塞」
- [ ] 确认没有把 `.env`、`runs/`、`*.log`、token 提交进去：`git status --short`
- [ ] 把新的 run 报告放到 `reports/`，并在本页记下 run_id

## 8. 上下文速查

| 项 | 值 |
|---|---|
| 任务集版本 | `v1-w1`，20 条（L1 6 / L2 7 / L3 4 / L4 3），digest `3e06ed51f43d689b`，`frozen: false` |
| 判分权重 | state 50 / answer 30 / trajectory 20；pass ≥ 80 且无硬熔断 |
| 工具数 | 11（含 `submit_answer` 终止信号） |
| 当前模型配置 | `opencode-go-deepseek` → `deepseek-v4.1-flash`（OpenCode Go；价格按 0 计） |
| 已验证 | `validate` 20/20；单测 47 个；mock oracle k=2 40/40；lazy/wrong 0/20；真跑 60 次 0 error |
| 远端 | <https://github.com/astv999/agent-lab>（public，main） |
| 真跑结果 | pass@1 71.7% / pass^k 60.0% / pass@k 85.0%；L1 100% / L2 81% / L3 50% / L4 22% |
| 未验证 | judge 一致性、40 条统计功效、v1 vs v1b 受控差值 |
| 关键命令 | `validate` / `batch` / `report` / `compare` / `regrade` |
