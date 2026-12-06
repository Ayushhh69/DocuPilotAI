"""Read-only aggregate processing snapshots, sampled outside HTTP request paths."""
import os
import math
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event,Lock,Thread

from prometheus_client.core import CounterMetricFamily,GaugeMetricFamily

STATES=('queued','running','completed','failed','other')
STATE_GROUP="CASE WHEN state IN ('queued','running','completed','failed') THEN state ELSE 'other' END"
SUMMARY=("SELECT "+STATE_GROUP+",COUNT(*) AS count,MIN(CASE WHEN state='queued' THEN created END) AS oldest, "
 "SUM(CASE WHEN state='running' AND (lease_until IS NULL OR lease_until<?) THEN 1 ELSE 0 END) AS expired "
 "FROM {table} GROUP BY "+STATE_GROUP)

@dataclass(frozen=True)
class Snapshot:
    jobs:dict
    oldest_queued:float
    expired_leases:int
    fresh_workers:int
    last_heartbeat:float
    workspaces:int
    started:float
    finished:float

class CollectionStopped(Exception):pass

def checkpoint(stop):
    if stop.is_set():raise CollectionStopped()

@contextmanager
def sqlite_reader(path,stop):
    # Missing databases must fail collection, never create an empty tenant database.
    connection=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
    deadline=time.monotonic()+2
    connection.set_progress_handler(lambda:int(stop.is_set() or time.monotonic()>deadline),1000)
    try:yield connection
    finally:connection.close()

def read_snapshot(root:Path,stop:Event):
    started=time.time();jobs=dict.fromkeys(STATES,0);oldest=None;expired=0;workspaces=0
    def add(rows):
        nonlocal oldest,expired,workspaces
        for state,count,created,expired_count in rows:
            jobs[state if state in STATES else 'other']+=int(count)
            if created is not None:oldest=float(created) if oldest is None else min(oldest,float(created))
            expired+=int(expired_count or 0)
        workspaces+=1
    checkpoint(stop)
    url=os.environ.get('DATABASE_URL')
    if url:
        import psycopg
        from psycopg import sql
        # A dedicated connection avoids taking an application pool slot or keeping
        # a transaction open across the entire fleet scan. Every query is read-only.
        dsn=url.replace('postgresql+psycopg://','postgresql://',1)
        with psycopg.connect(dsn,autocommit=True,connect_timeout=2,options='-c default_transaction_read_only=on -c statement_timeout=2000 -c lock_timeout=1000',application_name='docupilot-processing-metrics') as connection:
            cursor=''
            while True:
                checkpoint(stop)
                identifiers=connection.execute('SELECT id FROM accounts.organizations WHERE id>%s ORDER BY id LIMIT 100',(cursor,)).fetchall()
                if not identifiers:break
                for (identifier,) in identifiers:
                    checkpoint(stop);schema='ws_'+uuid.UUID(identifier).hex
                    query=sql.SQL(SUMMARY.replace('?','%s')).format(table=sql.Identifier(schema,'jobs'))
                    add(connection.execute(query,(started,)).fetchall())
                cursor=identifiers[-1][0]
            checkpoint(stop)
            fresh,last=connection.execute('SELECT COUNT(CASE WHEN updated>=%s AND updated<=%s THEN 1 END),MAX(updated) FROM accounts.service_heartbeats',(started-180,started+5)).fetchone()
    else:
        cursor=''
        # Page metadata using read-only short-lived connections; no unbounded ID list.
        while True:
            checkpoint(stop)
            with sqlite_reader(root/'accounts.db',stop) as connection:
                identifiers=connection.execute('SELECT id FROM organizations WHERE id>? ORDER BY id LIMIT 100',(cursor,)).fetchall()
            if not identifiers:break
            for (identifier,) in identifiers:
                checkpoint(stop);uuid.UUID(identifier)
                with sqlite_reader(root/'workspaces'/identifier/'docupilot.db',stop) as connection:
                    add(connection.execute(SUMMARY.format(table='jobs'),(started,)).fetchall())
            cursor=identifiers[-1][0]
        heartbeat=root/'worker.heartbeat'
        try:last=heartbeat.stat().st_mtime
        except FileNotFoundError:last=0
        fresh=int(bool(last and started-180<=last<=started+5))
    checkpoint(stop)
    if any(not math.isfinite(value) or value<0 for value in (oldest or 0,last or 0)):raise ValueError('Invalid processing timestamp')
    return Snapshot(jobs,oldest or 0,expired,int(fresh),float(last or 0),workspaces,started,time.time())

class ProcessingMetrics:
    def __init__(self,root,interval=30):
        self.root=Path(root);self.interval=interval;self.stop=Event();self.lock=Lock();self.poll_lock=Lock()
        self.thread=None;self.snapshot=None;self.success=0;self.duration=0;self.failures=0;self.collecting=0

    def refresh_once(self):
        # Concurrent scrapes never queue additional database scans.
        if not self.poll_lock.acquire(blocking=False):return
        started=time.monotonic()
        with self.lock:self.collecting=1
        try:
            snapshot=read_snapshot(self.root,self.stop)
            if self.stop.is_set():return
            with self.lock:self.snapshot=snapshot;self.success=1
        except CollectionStopped:pass
        except Exception:
            # Do not serialize driver messages, schema names, paths or identifiers.
            if not self.stop.is_set():
                with self.lock:self.success=0;self.failures+=1
        finally:
            with self.lock:self.duration=max(0,time.monotonic()-started);self.collecting=0
            self.poll_lock.release()

    def _run(self):
        while not self.stop.is_set():
            self.refresh_once()
            self.stop.wait(self.interval)

    def start(self):
        if self.thread is not None and self.thread.is_alive():return
        self.stop.clear()
        self.thread=Thread(target=self._run,name='docupilot-processing-metrics',daemon=True);self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=3)

    def collect(self):
        # Exposition only copies the latest sample; it never opens a database.
        with self.lock:
            snapshot=self.snapshot;success=self.success;duration=self.duration;failures=self.failures;collecting=self.collecting
        yield GaugeMetricFamily('docupilot_processing_snapshot_success','Whether the latest completed scan succeeded; combine with freshness.',value=success)
        yield GaugeMetricFamily('docupilot_processing_snapshot_timestamp_seconds','Start of the last successful fleet scan; zero before the first sample.',value=snapshot.started if snapshot else 0)
        yield GaugeMetricFamily('docupilot_processing_snapshot_duration_seconds','Duration of the last scan attempt.',value=duration)
        yield GaugeMetricFamily('docupilot_processing_snapshot_collecting','Whether a fleet scan is in progress.',value=collecting)
        yield CounterMetricFamily('docupilot_processing_snapshot_failures','Failed fleet scan attempts since this API process started.',value=failures)
        if snapshot is None:return
        counts=GaugeMetricFamily('docupilot_jobs','Retained job records in a full aggregate snapshot, not lifetime totals.',labels=['state'])
        for state in STATES:counts.add_metric([state],snapshot.jobs[state])
        yield counts
        for name,description,value in (
            ('oldest_queued_job_timestamp_seconds','Oldest queued job creation timestamp; zero if none.',snapshot.oldest_queued),
            ('expired_job_leases','Running jobs with missing or expired leases at scan start.',snapshot.expired_leases),
            ('worker_heartbeats_fresh','Worker heartbeat records within 180 seconds of scan start, with five-second clock-skew tolerance.',snapshot.fresh_workers),
            ('worker_last_heartbeat_timestamp_seconds','Latest recorded heartbeat; zero if none.',snapshot.last_heartbeat),
            ('workspaces_observed','Registered workspaces read by the last successful full scan.',snapshot.workspaces),
        ):yield GaugeMetricFamily('docupilot_'+name,description,value=value)
