"""SQLite telemetry: sessions, steps, API calls, errors."""
from __future__ import annotations
import json, sqlite3, threading, time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  goal TEXT NOT NULL,
  started_at REAL NOT NULL,
  ended_at REAL,
  status TEXT NOT NULL DEFAULT 'running',
  dry_run INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  n INTEGER NOT NULL,
  state TEXT NOT NULL,
  action TEXT,
  thought TEXT,
  confidence REAL,
  risk_level TEXT,
  result TEXT,
  ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS api_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT,
  provider TEXT,
  key_id TEXT,
  latency_ms REAL,
  success INTEGER,
  error TEXT,
  ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_steps_session ON steps(session_id, n);
"""

class Telemetry:
    def __init__(self, db_path: str = "./jervis.db"):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        c = sqlite3.connect(self.db_path, check_same_thread=False, timeout=10)
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def start_session(self, session_id: str, goal: str, dry_run: bool = True) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO sessions(id,goal,started_at,dry_run) VALUES(?,?,?,?)",
                      (session_id, goal, time.time(), int(dry_run)))

    def end_session(self, session_id: str, status: str = "done") -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE sessions SET ended_at=?, status=? WHERE id=?",
                      (time.time(), status, session_id))

    def log_step(self, session_id: str, n: int, state: str, action: Optional[str] = None,
                 thought: Optional[str] = None, confidence: Optional[float] = None,
                 risk_level: Optional[str] = None, result: Optional[dict | str] = None) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO steps(session_id,n,state,action,thought,confidence,risk_level,result,ts) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (session_id, n, state, action, thought, confidence, risk_level,
                 json.dumps(result) if isinstance(result, (dict, list)) else result,
                 time.time()),
            )

    def log_api(self, session_id: Optional[str], provider: str, key_id: str,
                latency_ms: float, success: bool, error: str = "") -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO api_calls(session_id,provider,key_id,latency_ms,success,error,ts) "
                "VALUES(?,?,?,?,?,?,?)",
                (session_id, provider, key_id, latency_ms, int(success), error, time.time()),
            )
