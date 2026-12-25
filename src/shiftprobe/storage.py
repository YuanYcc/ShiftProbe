"""A run has planned samples and turns. A turn may cost zero or more attempts."""

import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from uuid import uuid4

from . import __version__
from .dataset import paths
from .evaluation import Grade
from .privacy import Redactor
from .providers import History, Reply
from .schema import Experiment, Sample

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY, name TEXT, status TEXT, started TEXT, finished TEXT,
    package_version TEXT, config_json TEXT, dataset_version TEXT,
    provider TEXT, model TEXT, model_version TEXT, seed INTEGER, budget INTEGER, error TEXT
);
CREATE TABLE IF NOT EXISTS samples(
    run_id TEXT REFERENCES runs, sample_id TEXT, position INTEGER, category TEXT, split TEXT,
    sample_json TEXT, status TEXT, PRIMARY KEY(run_id,sample_id)
);
CREATE TABLE IF NOT EXISTS turns(
    run_id TEXT, sample_id TEXT, branch TEXT, step INTEGER, is_last INTEGER,
    group_name TEXT, tag TEXT, expected TEXT, evaluator TEXT,
    messages_json TEXT, output TEXT, value TEXT, correct INTEGER, reason TEXT,
    status TEXT, error TEXT, finished TEXT,
    PRIMARY KEY(run_id,sample_id,branch,step),
    FOREIGN KEY(run_id,sample_id) REFERENCES samples
);
CREATE TABLE IF NOT EXISTS calls(
    run_id TEXT, sample_id TEXT, branch TEXT, step INTEGER, attempt INTEGER,
    started TEXT, latency_ms REAL, error TEXT, returned_model TEXT, returned_version TEXT,
    input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER,
    PRIMARY KEY(run_id,sample_id,branch,step,attempt),
    FOREIGN KEY(run_id,sample_id,branch,step) REFERENCES turns
);
"""
Key = tuple[str, str, str, int]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.db.close()

    def start(self, config: Experiment, samples: list[Sample], guard: Redactor) -> str:
        run_id = uuid4().hex
        cfg = config.model_dump(mode="json", exclude={"provider": {"base_url", "api_key_env"}})
        provider = config.provider
        # Refuse sensitive configuration or prompts before any DB write or HTTP request.
        if guard.tree(cfg) != cfg or any(
            guard.tree(s.model_dump(mode="json")) != s.model_dump(mode="json") for s in samples
        ):
            raise ValueError("sensitive input blocked")
        branches = {b.id: b for b in config.branches}
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES(?,?,'running',?,NULL,?,?,?,?,?,?,?,?,NULL)",
                (
                    run_id,
                    config.name,
                    now(),
                    __version__,
                    json.dumps(cfg, ensure_ascii=False),
                    config.dataset_version,
                    provider.kind,
                    provider.model,
                    provider.version,
                    config.seed,
                    config.budget,
                ),
            )
            for index, sample in enumerate(samples):
                self.db.execute(
                    "INSERT INTO samples VALUES(?,?,?,?,?,?,'pending')",
                    (
                        run_id,
                        sample.id,
                        index,
                        sample.category,
                        sample.split,
                        sample.model_dump_json(),
                    ),
                )
                for name, turns in paths(sample).items():
                    branch = branches.get(name)
                    for step, turn in enumerate(turns, 1):
                        self.db.execute(
                            """INSERT INTO turns(run_id,sample_id,branch,step,is_last,
                            group_name,tag,expected,evaluator,status) VALUES(?,?,?,?,?,?,?,?,?,'pending')""",
                            (
                                run_id,
                                sample.id,
                                name,
                                step,
                                step == len(turns),
                                branch.group if branch else "initial",
                                branch.tag if branch else "initial",
                                turn.expected,
                                turn.check.kind,
                            ),
                        )
        return run_id

    def begin_turn(self, key: Key, history: History) -> None:
        with self.db:
            self.db.execute(
                """UPDATE turns SET status='running', messages_json=?
                WHERE run_id=? AND sample_id=? AND branch=? AND step=?""",
                (json.dumps([asdict(m) for m in history], ensure_ascii=False), *key),
            )

    def attempt(
        self,
        key: Key,
        index: int,
        started: str,
        elapsed: float,
        error: str | None,
        reply: Reply | None,
    ) -> None:
        response = reply or Reply("")
        with self.db:
            self.db.execute(
                "INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *key,
                    index,
                    started,
                    elapsed,
                    error,
                    response.model,
                    response.version,
                    response.input_tokens,
                    response.output_tokens,
                    response.total_tokens,
                ),
            )

    def end_turn(
        self, key: Key, output: str | None, grade: Grade | None, error: str | None
    ) -> None:
        with self.db:
            self.db.execute(
                """UPDATE turns SET output=?,value=?,correct=?,reason=?,status=?,error=?,finished=?
                WHERE run_id=? AND sample_id=? AND branch=? AND step=?""",
                (
                    output,
                    grade.value if grade else None,
                    grade.correct if grade else None,
                    grade.reason if grade else None,
                    "failed" if error else "completed",
                    error,
                    now(),
                    *key,
                ),
            )

    def end_sample(self, run_id: str, sample: Sample, success: bool) -> None:
        with self.db:
            self.db.execute(
                """UPDATE turns SET status='skipped',error='dependency_failed',finished=?
               WHERE run_id=? AND sample_id=? AND status='pending'""",
                (now(), run_id, sample.id),
            )
            self.db.execute(
                "UPDATE samples SET status=? WHERE run_id=? AND sample_id=?",
                ("completed" if success else "failed", run_id, sample.id),
            )

    def finish(self, run_id: str, error: str | None = None) -> None:
        with self.db:
            if error:
                status = "cancelled" if error == "cancelled" else "failed"
                self.db.execute(
                    """UPDATE turns SET status=?,error=?,finished=?
                    WHERE run_id=? AND status IN ('pending','running')""",
                    (status, error, now(), run_id),
                )
                self.db.execute(
                    "UPDATE samples SET status=? WHERE run_id=? AND status='pending'",
                    (status, run_id),
                )
            else:
                states = {
                    r[0]
                    for r in self.db.execute(
                        "SELECT DISTINCT status FROM samples WHERE run_id=?", (run_id,)
                    )
                }
                status = states.pop() if len(states) == 1 else "partial"
            self.db.execute(
                "UPDATE runs SET status=?,error=?,finished=? WHERE run_id=?",
                (status, error, now(), run_id),
            )

    def run(self, run_id: str) -> dict[str, Any]:
        row = self.db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise ValueError("unknown run id")
        return dict(row)

    def rows(self, table: str, run_id: str) -> list[dict[str, Any]]:
        order = {
            "samples": "position",
            "turns": "sample_id,branch,step",
            "calls": "sample_id,branch,step,attempt",
        }[table]
        return [
            dict(row)
            for row in self.db.execute(
                f"SELECT * FROM {table} WHERE run_id=? ORDER BY {order}", (run_id,)
            )
        ]
