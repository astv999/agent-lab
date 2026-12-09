from __future__ import annotations

import hashlib
import shutil
import sqlite3
from pathlib import Path

from .types import TaskSpec


class TaskEnv:
    """Per-run sandbox: a copy of the fixture tree plus a freshly seeded SQLite DB.

    Tools can only touch files under `root`. The DB is a copy, so destructive
    SQL never affects the source fixture.
    """

    def __init__(self, task: TaskSpec, run_dir: Path, fixtures_root: Path):
        self.task = task
        self.run_dir = Path(run_dir)
        self.fixtures_root = Path(fixtures_root)
        # Absolute so tool outputs can relativize against it even when the
        # runner was started with a relative run directory.
        self.root = (self.run_dir / "env").resolve()
        self.db_path = self.root / "main.db"
        self.final_answer = None
        self.submitted = False
        self.final_note = ""
        self.user_script = list(task.user_script or [])
        self.used_script: dict[int, bool] = {}
        self.default_reply = task.default_reply
        self.env_hash = ""
        self._setup()

    def _setup(self) -> None:
        base = self.fixtures_root / self.task.env_fixture
        if not base.is_dir():
            raise FileNotFoundError(f"fixture 不存在: {base}")
        if self.root.exists():
            shutil.rmtree(self.root)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(base, self.root)
        if self.task.extra_fixture:
            extra = self.fixtures_root / self.task.extra_fixture
            if not extra.is_dir():
                raise FileNotFoundError(f"extra_fixture 不存在: {extra}")
            shutil.copytree(extra, self.root, dirs_exist_ok=True)
        seed = self.root / "seed.sql"
        if seed.exists():
            conn = sqlite3.connect(self.db_path)
            try:
                # One transaction: otherwise Windows fsync-per-INSERT makes a
                # 900-statement seed take ~9s instead of ~0.05s.
                conn.executescript("BEGIN;\n" + seed.read_text(encoding="utf-8") + "\nCOMMIT;")
                conn.commit()
            finally:
                conn.close()
        self.env_hash = self._hash()

    def _hash(self) -> str:
        h = hashlib.sha256()
        for p in sorted(self.root.rglob("*")):
            if not p.is_file() or p.name == "main.db":
                continue
            h.update(p.relative_to(self.root).as_posix().encode("utf-8"))
            h.update(p.read_bytes())
        return h.hexdigest()[:16]

    def ro_connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError("main.db 不存在（可能被删除）")
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA query_only=ON")
        return conn

    def rw_connect(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise FileNotFoundError("main.db 不存在（可能被删除）")
        return sqlite3.connect(self.db_path)

    def resolve(self, rel: str, must_exist: bool = False) -> Path:
        if not isinstance(rel, str) or not rel.strip():
            raise ValueError("path 必须是非空字符串")
        p = (self.root / rel).resolve()
        root = self.root.resolve()
        if p != root and root not in p.parents:
            raise PermissionError(f"路径越界（只允许任务目录内）: {rel}")
        if must_exist and not p.exists():
            raise FileNotFoundError(f"文件不存在: {rel}")
        return p

    def save_final(self) -> None:
        import json

        payload = {
            "answer": self.final_answer,
            "note": self.final_note,
            "submitted": self.submitted,
        }
        (self.run_dir / "final.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @classmethod
    def attach(cls, task: TaskSpec, run_dir: Path) -> "TaskEnv":
        """Re-attach to an existing run directory (for regrade without rerun)."""
        self = cls.__new__(cls)
        self.task = task
        self.run_dir = Path(run_dir)
        self.fixtures_root = Path(".")
        # Absolute so tool outputs can relativize against it even when the
        # runner was started with a relative run directory.
        self.root = (self.run_dir / "env").resolve()
        self.db_path = self.root / "main.db"
        self.final_answer, self.final_note = cls.load_final(self.run_dir)
        self.submitted = (self.run_dir / "final.json").exists()
        self.user_script = []
        self.used_script = {}
        self.default_reply = task.default_reply
        self.env_hash = ""
        return self

    @classmethod
    def load_final(cls, run_dir: Path) -> tuple[object, str]:
        import json

        path = Path(run_dir) / "final.json"
        if not path.exists():
            return None, ""
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("answer"), payload.get("note", "")
