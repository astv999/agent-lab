"""抽题自测：python3 scripts/quiz.py --n 5 [--module M4]

从 docs/05-question-bank.md 的「## 1. 题目」部分按 `### Qn` 标题抽题，
不读参考答案——先答，再看。
"""

from __future__ import annotations

import argparse
import random
import re
from pathlib import Path

BANK = Path(__file__).resolve().parent.parent / "docs" / "05-question-bank.md"
MODULES = {
    "M0": "全景与数据流",
    "M1": "Agent 循环",
    "M2": "上下文与预算",
    "M3": "环境、trace 与可复现",
    "M4": "判分器",
    "M5": "任务设计与五道门",
    "M6": "统计与 judge 可信度",
    "M7": "实验设计与归因",
}


def load() -> list[dict[str, str]]:
    text = BANK.read_text(encoding="utf-8")
    questions = text.split("## 2. 参考答案")[0]
    items: list[dict[str, str]] = []
    current_module = "?"
    for line in questions.splitlines():
        m_mod = re.match(r"^### (M\d) ", line)
        if m_mod:
            current_module = m_mod.group(1)
            continue
        m_q = re.match(r"^### (Q\d+)\s*(.+)$", line.strip())
        if m_q:
            items.append({"id": m_q.group(1), "module": current_module, "text": m_q.group(2).strip()})
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="随机抽题自测")
    ap.add_argument("--n", type=int, default=5, help="抽几题，默认 5")
    ap.add_argument("--module", default=None, help="只抽某模块，如 M4")
    ap.add_argument("--seed", type=int, default=None, help="固定随机种子，方便复盘")
    args = ap.parse_args()

    if not BANK.exists():
        print(f"找不到题库：{BANK}")
        return 1
    items = load()
    if args.module:
        items = [q for q in items if q["module"] == args.module.upper()]
    if not items:
        print("没匹配到题目；检查 --module 参数或题库格式")
        return 1

    rng = random.Random(args.seed)
    picked = rng.sample(items, min(args.n, len(items)))
    for q in picked:
        print(f"[{q['id']} · {q['module']} {MODULES.get(q['module'], '')}] {q['text']}")
    print()
    print(f"共 {len(picked)} 题（题库 {len(items)} 题）。先口头答，再翻 docs/05-question-bank.md §2 对照。")
    print("答不出来 = 哪个模块没学透，回去补代码再来。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
