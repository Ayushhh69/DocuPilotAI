"""Durable, single-host queue. A separate worker owns each leased job."""
import sqlite3
import time
import uuid
from pathlib import Path
from apps.api.database import connect_workspace

SCHEMA = '''CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY,document_id TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'queued',
 attempts INTEGER NOT NULL DEFAULT 0,lease_token TEXT,lease_until REAL,
 created REAL NOT NULL,completed REAL,error TEXT);
 CREATE UNIQUE INDEX IF NOT EXISTS one_active_job ON jobs(document_id) WHERE state IN ('queued','running');'''

def enqueue(connection, document_id):
    job_id=str(uuid.uuid4())
    connection.execute('INSERT INTO jobs(id,document_id,created) VALUES(?,?,?)',(job_id,document_id,time.time()))
    return job_id

def claim(path: Path, lease_seconds=180):
    c=connect_workspace(path)
    try:
        with c:
            c.execute('BEGIN IMMEDIATE')
            # A timed-out worker cannot retain ownership after its lease expires.
            expired=c.execute("SELECT id,document_id,attempts FROM jobs WHERE state='running' AND lease_until<?",(time.time(),)).fetchall()
            for row in expired:
                exhausted=row['attempts']>=3
                c.execute('UPDATE jobs SET state=?,lease_token=NULL,lease_until=NULL,error=? WHERE id=?',('failed' if exhausted else 'queued','Worker lease expired',row['id']))
                c.execute('UPDATE documents SET status=?,error=? WHERE id=? AND status IN (\'queued\',\'processing\')',('processing_failed' if exhausted else 'queued','Worker interrupted. Retrying automatically.' if not exhausted else 'Worker interrupted repeatedly. Please retry.',row['document_id']))
            row=c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if not row:return None
            token=str(uuid.uuid4())
            c.execute("UPDATE jobs SET state='running',attempts=attempts+1,lease_token=?,lease_until=? WHERE id=?",(token,time.time()+lease_seconds,row['id']))
            c.execute("UPDATE documents SET status='processing',error=NULL WHERE id=?",(row['document_id'],))
            return {**dict(row),'lease_token':token}
    finally:c.close()

def fail(path: Path,job_id,token,message):
    c=connect_workspace(path)
    try:
        with c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT document_id FROM jobs WHERE id=? AND state='running' AND lease_token=?",(job_id,token)).fetchone()
            if row:
                c.execute("UPDATE jobs SET state='failed',error=?,completed=? WHERE id=?",(message,time.time(),job_id))
                c.execute("UPDATE documents SET status='processing_failed',error=? WHERE id=?",(message,row[0]))
    finally:c.close()
