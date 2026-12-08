from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class Tracer:
    """Append-only JSONL event log per task run.

    Large observations are stored in `obs/` and referenced from the event, so
    the trace stays readable while no information is lost.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.obs_dir = self.path.parent / "obs"
        self.obs_dir.mkdir(parents=True, exist_ok=True)
        self.events: list[dict[str, Any]] = []
        self._fh = open(self.path, "w", encoding="utf-8", newline="\n")

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        e: dict[str, Any] = {
            "event": event,
            "ts": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            **fields,
        }
        self.events.append(e)
        self._fh.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")
        self._fh.flush()
        return e

    def save_obs(self, step: int, tool: str, content: str) -> str:
        safe_tool = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in tool)
        path = self.obs_dir / f"step{step:02d}-{safe_tool}.txt"
        path.write_text(content, encoding="utf-8")
        return path.relative_to(self.path.parent).as_posix()

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass
