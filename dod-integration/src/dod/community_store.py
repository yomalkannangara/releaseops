"""Community state in Oracle's existing durable SQLite database."""
import json
import time
from contextlib import contextmanager
from hashlib import sha256

from .queue import connection


@contextmanager
def database():
    with connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS community_routes (
            guild INTEGER PRIMARY KEY, category INTEGER NOT NULL,
            channels TEXT NOT NULL, approval_cursor INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS community_events (
            guild INTEGER NOT NULL, event TEXT NOT NULL, seen REAL NOT NULL,
            PRIMARY KEY (guild, event))""")
        db.execute("""CREATE TABLE IF NOT EXISTS community_warnings (
            id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, target INTEGER NOT NULL,
            actor INTEGER NOT NULL, reason TEXT NOT NULL, at REAL NOT NULL,
            interaction INTEGER NOT NULL UNIQUE)""")
        db.execute("""CREATE TABLE IF NOT EXISTS community_voice_edges (
            guild INTEGER NOT NULL, member INTEGER NOT NULL, edge TEXT NOT NULL, seen REAL NOT NULL,
            PRIMARY KEY (guild, member))""")
        yield db


def routes(guild_id):
    with database() as db:
        row = db.execute('SELECT * FROM community_routes WHERE guild=?', (guild_id,)).fetchone()
    return (row['category'], json.loads(row['channels'])) if row else (None, {})


def save_routes(guild_id, category_id, channels):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        latest = db.execute('SELECT COALESCE(MAX(id),0) FROM approval_audit').fetchone()[0]
        db.execute("""INSERT INTO community_routes VALUES (?,?,?,?)
            ON CONFLICT(guild) DO UPDATE SET category=excluded.category, channels=excluded.channels""",
            (guild_id, category_id, json.dumps(channels), latest))
        db.execute('COMMIT')


def reserve(guild_id, key, ttl=30 * 86400):
    """Claim before I/O. An ambiguous Discord send is never automatically repeated."""
    fingerprint = sha256(key.encode()).hexdigest()
    now = time.time()
    with database() as db:
        row = db.execute("""INSERT INTO community_events VALUES (?,?,?)
            ON CONFLICT(guild,event) DO UPDATE SET seen=excluded.seen
            WHERE community_events.seen < ?""", (guild_id, fingerprint, now, now - ttl))
        return row.rowcount == 1


def prune(guild_id):
    with database() as db:
        db.execute('DELETE FROM community_events WHERE guild=? AND seen < ?',
                   (guild_id, time.time() - 30 * 86400))
        db.execute('DELETE FROM community_voice_edges WHERE guild=? AND seen < ?',
                   (guild_id, time.time() - 3600))


def new_voice_edge(guild_id, member_id, edge):
    now = time.time()
    with database() as db:
        if edge is None:
            db.execute('DELETE FROM community_voice_edges WHERE guild=? AND member=?', (guild_id, member_id))
            return False
        row = db.execute("""INSERT INTO community_voice_edges VALUES (?,?,?,?)
            ON CONFLICT(guild,member) DO UPDATE SET edge=excluded.edge, seen=excluded.seen
            WHERE community_voice_edges.edge != excluded.edge OR community_voice_edges.seen < ?""",
            (guild_id, member_id, json.dumps(edge), now, now - 10))
        return row.rowcount == 1


def warn(guild_id, target_id, actor_id, reason, interaction_id):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        existing = db.execute('SELECT id FROM community_warnings WHERE interaction=?',
                              (interaction_id,)).fetchone()
        if existing:
            db.execute('COMMIT')
            return existing['id']
        row = db.execute("""INSERT INTO community_warnings(guild,target,actor,reason,at,interaction)
            VALUES (?,?,?,?,?,?)""", (guild_id, target_id, actor_id, reason, time.time(), interaction_id))
        db.execute('COMMIT')
        return row.lastrowid


def pending_audit(guild_id):
    with database() as db:
        return list(db.execute("""SELECT audit.id, audit.proposal_id, audit.actor, audit.event, audit.at, pending.action
            FROM community_routes AS route
            JOIN approval_audit AS audit ON audit.id > route.approval_cursor
            JOIN pending ON pending.id = audit.proposal_id
            WHERE route.guild=? ORDER BY audit.id LIMIT 20""", (guild_id,)))


def advance_audit(guild_id, event_id):
    with database() as db:
        db.execute('UPDATE community_routes SET approval_cursor=MAX(approval_cursor,?) WHERE guild=?',
                   (event_id, guild_id))
