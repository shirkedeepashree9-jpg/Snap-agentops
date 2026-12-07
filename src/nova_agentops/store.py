import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .models import Event, Investigation, Status


def record(run: Investigation, name: str) -> None:
    run.events.append(Event(at=time.time(), name=name))


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS investigations "
                "(id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL)"
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=1)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def insert(self, run: Investigation) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO investigations VALUES (?, ?, ?)",
                (run.id, run.status, run.model_dump_json()),
            )

    def update(self, run: Investigation, expected: Status) -> bool:
        with self.connection() as conn:
            result = conn.execute(
                "UPDATE investigations SET status = ?, payload = ? WHERE id = ? AND status = ?",
                (run.status, run.model_dump_json(), run.id, expected),
            )
            return result.rowcount == 1

    def get(self, run_id: str) -> Investigation | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT payload FROM investigations WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        run = Investigation.model_validate_json(row[0])
        if run.deadline is not None and time.time() >= run.deadline:
            expected = run.status
            run.deadline = None
            run.status = "failed"
            run.failure = "execution_deadline"
            record(run, "supervisor.execution_expired")
            if not self.update(run, expected):
                return self.get(run_id)
        return run
