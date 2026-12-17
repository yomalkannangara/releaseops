"""Persistent two-step approvals. This module never performs external writes."""
import json
import hashlib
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
    db.execute('''CREATE TABLE IF NOT EXISTS proposal_reviews (
        proposal_id INTEGER NOT NULL, reviewer_id TEXT NOT NULL,
        payload_sha256 TEXT NOT NULL, shown_at TEXT NOT NULL, confirmed_at TEXT,
        PRIMARY KEY (proposal_id, reviewer_id))''')
    db.execute('''CREATE TABLE IF NOT EXISTS approval_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER NOT NULL,
        actor TEXT NOT NULL, event TEXT NOT NULL, at TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS rich_posts (
        channel_id TEXT NOT NULL, post_key TEXT NOT NULL, message_ids TEXT NOT NULL,
        content_sha256 TEXT NOT NULL, revision TEXT NOT NULL, state TEXT NOT NULL,
        image_filename TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
        PRIMARY KEY(channel_id, post_key))''')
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
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('INSERT INTO pending(action,payload,submitted_by,created_at) VALUES (?,?,?,?)',
                         (action, encoded, actor[:160], datetime.now(timezone.utc).isoformat()))
        proposal_id = int(row.lastrowid)
        _audit(db, proposal_id, actor[:160], 'staged')
        db.execute('COMMIT')
        return proposal_id


def pending(limit=20):
    with connection() as db:
        return [dict(x) for x in db.execute("SELECT id,action,submitted_by,created_at,payload FROM pending WHERE status='pending' ORDER BY id DESC LIMIT ?", (min(int(limit), 50),))]


def get(proposal_id: int):
    with connection() as db:
        row = db.execute('SELECT * FROM pending WHERE id=?', (proposal_id,)).fetchone()
        return dict(row) if row else None


def payload_digest(payload: str) -> str:
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _audit(db, proposal_id: int, actor: str, event: str) -> None:
    db.execute('INSERT INTO approval_audit(proposal_id,actor,event,at) VALUES (?,?,?,?)',
               (proposal_id, actor, event, datetime.now(timezone.utc).isoformat()))


def mark_shown(proposal_id: int, reviewer: str, digest: str) -> bool:
    """Record delivery of the complete exact payload to this reviewer."""
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("SELECT payload FROM pending WHERE id=? AND status='pending'", (proposal_id,)).fetchone()
        if not row or payload_digest(row['payload']) != digest:
            db.execute('ROLLBACK')
            return False
        db.execute('''INSERT INTO proposal_reviews(proposal_id,reviewer_id,payload_sha256,shown_at,confirmed_at)
                      VALUES (?,?,?,?,NULL) ON CONFLICT(proposal_id,reviewer_id) DO UPDATE SET
                      payload_sha256=excluded.payload_sha256,shown_at=excluded.shown_at,confirmed_at=NULL''',
                   (proposal_id, reviewer, digest, datetime.now(timezone.utc).isoformat()))
        _audit(db, proposal_id, reviewer, 'review_shown')
        db.execute('COMMIT')
        return True


def confirm_review(proposal_id: int, reviewer: str) -> bool:
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute("SELECT payload FROM pending WHERE id=? AND status='pending'", (proposal_id,)).fetchone()
        shown = db.execute('SELECT payload_sha256 FROM proposal_reviews WHERE proposal_id=? AND reviewer_id=?',
                           (proposal_id, reviewer)).fetchone()
        if not row or not shown or shown['payload_sha256'] != payload_digest(row['payload']):
            db.execute('ROLLBACK')
            return False
        db.execute('UPDATE proposal_reviews SET confirmed_at=? WHERE proposal_id=? AND reviewer_id=?',
                   (datetime.now(timezone.utc).isoformat(), proposal_id, reviewer))
        _audit(db, proposal_id, reviewer, 'review_confirmed')
        db.execute('COMMIT')
        return True


def claim(proposal_id: int, reviewer: str) -> dict | None:
    """Atomically claim exactly once, preventing concurrent double execution."""
    with connection() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM pending WHERE id=? AND status=?', (proposal_id, 'pending')).fetchone()
        confirmed = db.execute('''SELECT payload_sha256 FROM proposal_reviews
            WHERE proposal_id=? AND reviewer_id=? AND confirmed_at IS NOT NULL''',
            (proposal_id, reviewer)).fetchone()
        if not row or not confirmed or confirmed['payload_sha256'] != payload_digest(row['payload']):
            db.execute('ROLLBACK')
            return None
        db.execute("UPDATE pending SET status='processing',reviewed_by=? WHERE id=?", (reviewer, proposal_id))
        _audit(db, proposal_id, reviewer, 'claimed')
        db.execute('COMMIT')
        return dict(row)


def finish(proposal_id: int, status: str, result: str):
    if status not in ('approved', 'failed'):
        raise ValueError('Invalid final status')
    with connection() as db:
        db.execute("UPDATE pending SET status=?,result=? WHERE id=? AND status='processing'", (status, result[:2500], proposal_id))
        row = db.execute('SELECT reviewed_by FROM pending WHERE id=?', (proposal_id,)).fetchone()
        _audit(db, proposal_id, row['reviewed_by'] if row else 'unknown', status)


def reject(proposal_id: int, reviewer: str) -> bool:
    with connection() as db:
        row = db.execute("UPDATE pending SET status='rejected', reviewed_by=? WHERE id=? AND status='pending'", (reviewer, proposal_id))
        if row.rowcount:
            _audit(db, proposal_id, reviewer, 'rejected')
        return row.rowcount == 1
