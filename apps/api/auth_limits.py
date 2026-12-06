"""Database-backed, fixed-minute authentication admission limits.

Counters are separate transactions: failed authentication must not roll them back.
The database clock and transaction lock make API processes share one decision.
"""
import hashlib
import logging
import math
from dataclasses import dataclass
from apps.api.database import postgres

WINDOW=60
MAX_BUCKETS=20000
PRUNE_BATCH=256
PROTECTED_ACTIONS={'login','signup','forgot-password','send-verification','reset-password','verify-email','change-password'}
logger=logging.getLogger(__name__)

class LimitsUnavailable(RuntimeError):pass

@dataclass(frozen=True)
class Rule:
    scope:str
    identity:str
    limit:int

@dataclass(frozen=True)
class Decision:
    allowed:bool
    retry_after:int=0

def bucket_key(rule):
    return hashlib.sha256(('auth-limits.v1\0'+rule.scope+'\0'+rule.identity).encode('utf-8')).hexdigest()

def database_time(connection):
    sql="SELECT EXTRACT(EPOCH FROM clock_timestamp())" if postgres() else "SELECT (julianday('now')-2440587.5)*86400.0"
    return float(connection.execute(sql).fetchone()[0])

def consume(connect,rules):
    """Admit all supplied budgets together, without incrementing denied budgets."""
    keyed={bucket_key(rule):rule for rule in rules}
    if not keyed or any(rule.limit<1 for rule in keyed.values()):raise ValueError('Supply positive authentication budgets')
    connection=None
    try:
        connection=connect()
        with connection:
            if postgres():
                connection.execute("SET LOCAL lock_timeout = '1500ms'")
                connection.execute("SET LOCAL statement_timeout = '2500ms'")
                connection.execute("SELECT pg_advisory_xact_lock(hashtextextended('docupilot:auth-limits.v1',0))")
            else:
                connection.execute('PRAGMA busy_timeout=1500')
                connection.execute('BEGIN IMMEDIATE')
            now=database_time(connection)
            if not math.isfinite(now):raise ValueError('Invalid database clock')
            start=int(now//WINDOW)*WINDOW
            connection.execute('DELETE FROM auth_rate_limits WHERE bucket_key IN (SELECT bucket_key FROM auth_rate_limits WHERE expires<=? ORDER BY expires LIMIT ?)',(now,PRUNE_BATCH))
            updates=[];retry=0;new=0
            for key,rule in keyed.items():
                row=connection.execute('SELECT window_start,hits,expires FROM auth_rate_limits WHERE bucket_key=?',(key,)).fetchone()
                if row:
                    window,hits,expires=int(row['window_start']),int(row['hits']),float(row['expires'])
                    if hits<1 or not math.isfinite(expires) or expires!=window+WINDOW:raise ValueError('Invalid stored authentication budget')
                    # A backwards clock adjustment cannot reopen an existing budget.
                    if window<start:window,hits,expires=start,0,start+WINDOW
                else:window,hits,expires=start,0,start+WINDOW;new+=1
                if hits>=rule.limit:retry=max(retry,max(1,math.ceil(expires-now)))
                updates.append((key,window,hits+1,expires))
            if retry:return Decision(False,retry)
            if new and connection.execute('SELECT COUNT(*) FROM auth_rate_limits').fetchone()[0]+new>MAX_BUCKETS:
                raise LimitsUnavailable('Authentication budget capacity reached')
            for values in updates:
                connection.execute('INSERT INTO auth_rate_limits(bucket_key,window_start,hits,expires) VALUES(?,?,?,?) ON CONFLICT(bucket_key) DO UPDATE SET window_start=excluded.window_start,hits=excluded.hits,expires=excluded.expires',values)
        return Decision(True)
    except Exception as error:
        # No bodies, identifiers, tokens, credentials, SQL parameters or DSNs in logs.
        logger.warning('Authentication admission unavailable (%s)',type(error).__name__)
        raise LimitsUnavailable('Authentication protection is temporarily unavailable. Try again shortly.') from None
    finally:
        if connection:connection.close()

def enforce_identifier(connect,action,identity):
    from fastapi import HTTPException
    try:decision=consume(connect,[Rule('identifier:'+action,identity.strip().lower(),10)])
    except LimitsUnavailable as error:raise HTTPException(503,str(error),headers={'Retry-After':'3'}) from None
    if not decision.allowed:raise HTTPException(429,'Too many attempts. Try again shortly.',headers={'Retry-After':str(decision.retry_after)})
