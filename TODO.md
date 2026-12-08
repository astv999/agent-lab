# TODO / 交接板

> 更新：2026-12-09　｜　跨电脑恢复上下文就看这一页；每完成一项就改这里。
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

**P0（骨架）完成 → W1（闭环 + 20 条 + 首次真跑）进行中**（12/09–12/14）。
代码可离线跑；真实模型跑批需要 API key，且只能在网络可达的机器上执行。

## 2. 已完成（P0，2026-12-09）

- [x] 自研 ReAct Agent：11 工具、上下文预算、停滞检测、错误恢复、全量 trace
- [x] 任务环境：fixture 复制、SQLite seed、`env_hash`、终态快照
- [x] 12 条种子任务：L1 4 / L2 4 / L3 2 / L4 2，digest `4303d225da662d1a`
- [x] 判分器：状态 50 / 答案 30 / 轨迹 20 + 硬熔断 + F1–F7 标签
- [x] 五道门：schema / oracle / gold_sql / 负例 / 泄漏与重复，12/12 全绿
- [x] Runner：并发、断点续跑、缓存、成本汇总；`report` / `compare` / `regrade`
- [x] 29 个离线单测全过；mock oracle k=2 全过、lazy/wrong 负例全拒
- [x] 文档：计划、设计、建集手册；life 侧索引
- [x] GitHub 发布脚本 + `.gitignore` / `.gitattributes`；本地仓库已初始化并暂存

## 3. 下一步（W1，按日期）

- [ ] **12/10 三**：读 `docs/01-design.md`；跑 §0 两条命令；记 3 个疑问
- [ ] **12/11 四**：改 T101 容差（0.02→100）看断言变红再改回；读 `graders.py::_answer_checks`
- [ ] **12/12 五**：用模板写 1 条 L2 任务（复用 base fixture），过 `validate`
- [ ] **12/13 六**：写 1 条 L3 任务（政策/歧义）+ 2 条负例，跑 `validate`
- [ ] **12/14 日**：真实 API 跑 20 条；挑 3 条失败 trace 写归因（现象→证据→根因层→改进项）
- [ ] 更新 `report_v0`，把 3 条归因写进报告第 6 节

## 4. W2 / W3

- [ ] **12/18 检查点**：任务数不足 30 就冻结 30 条，不拖
- [ ] 补到 40 条并冻结（`validate --freeze`，更新 `meta.json`）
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

- [x] GitHub 推送：<https://github.com/astv999/agent-lab>（public / main / `ef73a08`）
- [ ] ⚠️ 撤销 2026-12-09 在会话中暴露的 PAT，改用新 token 或 git 凭据后再推送
- [ ] 真实跑批：需 `DEEPSEEK_API_KEY`；先跑 `--repeats 3 --concurrency 2`，预算上限 ¥200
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
| 任务集版本 | `v1-seed`，12 条，digest `4303d225da662d1a`，`frozen: false` |
| 判分权重 | state 50 / answer 30 / trajectory 20；pass ≥ 80 且无硬熔断 |
| 工具数 | 11（含 `submit_answer` 终止信号） |
| 当前模型配置 | `configs/models.yaml` → `deepseek-chat`（价格占位，未核实） |
| 已验证 | `validate` 12/12；单测 29 个；mock oracle k=2 24/24 |
| 远端 | <https://github.com/astv999/agent-lab>（public，main） |
| 未验证 | 真实模型分数、judge 一致性、40 条统计功效 |
| 关键命令 | `validate` / `batch` / `report` / `compare` / `regrade` |
