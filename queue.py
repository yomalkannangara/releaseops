"""Persistent two-step approvals. This module never performs external writes."""
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from datetime import datetime, timezone
from .config import CFG

ACTIONS = {'jira_create', 'jira_comment', 'confluence_meeting', 'confluence_decision', 'confluence_append', 'jira_update', 'jira_transition'}


@contextmanager
def connection():
    path = Path(CFG.db).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=30000')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('''CREATE TABLE IF NOT EXISTS pending (
        id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL,
        payload TEXT NOT NULL, submitted_by TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL, reviewed_by TEXT, result TEXT)''')
    try:
        yield db
    finally:
        db.close()


def enqueue(action: str, payload: dict, actor: str) -> int:
    if action not in ACTIONS:
        raise ValueError('Unsupported action')
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > 16000:
        raise ValueError('Proposal too long (16 KB limit)')
    with connection() as db:
        row = db.execute('INSERT INTO pending(action,payload,submitted_by,created_at) VALUES (?,?,?,?)',
                         (action, encoded, actor[:160], datetime.now(timezone.utc).isoformat()))
        return int(row.lastrowid)


def pending(limit=20):
    with connection() as db:
        return [dict(x) for x in db.execute("SELECT id,action,submitted_by,created_at,payload FROM pending WHERE status='pending' ORDER BY id DESC LIMIT ?", (min(int(limit), 50),))]


def get(proposal_id: int):
    with connection() as db:
        row = db.execute('SELECT * FROM pending WHERE id=?', (proposal_id,)).fetchone()
        return dict(row) if row else None


def claim(proposal_id: int, reviewer: str) -> dict | None:
    """Atomically claim exactly once, preventing concurrent double execution."""
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM pending WHERE id=? AND status=?', (proposal_id, 'pending')).fetchone()
        if not row:
            db.execute('ROLLBACK')
            return None
        db.execute("UPDATE pending SET status='processing',reviewed_by=? WHERE id=?", (reviewer, proposal_id))
        db.execute('COMMIT')
        return dict(row)


def finish(proposal_id: int, status: str, result: str):
    if status not in ('approved', 'failed'):
        raise ValueError('Invalid final status')
    with connection() as db:
        db.execute("UPDATE pending SET status=?,result=? WHERE id=? AND status='processing'", (status, result[:2500], proposal_id))


def reject(proposal_id: int, reviewer: str) -> bool:
    with connection() as db:
        row = db.execute("UPDATE pending SET status='rejected', reviewed_by=? WHERE id=? AND status='pending'", (reviewer, proposal_id))
        return row.rowcount == 1
