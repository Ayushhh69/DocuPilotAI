"""Run with python -m apps.api.worker. Originals never appear in worker output."""
import os
import subprocess
import sys
import time
import sqlite3
import signal
from threading import Event
from pathlib import Path
from apps.api.jobs import claim, fail
from apps.api.service_lock import service_lock
from apps.api.database import postgres, workspace_ids, heartbeat, retire_worker, unavailable
from apps.api.schema import at_head
from contextlib import nullcontext

ROOT=Path(os.environ.get('DOCUPILOT_DATA_DIR',Path(__file__).resolve().parents[2] / 'data')).resolve()
import uuid
WORKER_ID=os.environ.get('WORKER_INSTANCE_ID') or os.environ.get('HOSTNAME') or uuid.uuid4().hex
STOP=Event()

def run_one(path):
    if not at_head(path,'workspace'):return False
    try:job=claim(path)
    except Exception as error:
        if unavailable(error):return False  # API migrations may still be starting.
        raise
    if not job:return False
    try:
        result=subprocess.run([sys.executable,'-m','apps.api.run_job',str(path),job['document_id'],job['id'],job['lease_token']],timeout=120,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if result.returncode:fail(path,job['id'],job['lease_token'],'Processing worker exited unexpectedly. Retry this document.')
    except subprocess.TimeoutExpired:
        fail(path,job['id'],job['lease_token'],'Processing exceeded the 120-second limit. Try fewer pages or a clearer scan.')
    return True

def work_loop():
    print('DocuPilot extraction worker started',flush=True)
    while not STOP.is_set():
        ROOT.mkdir(parents=True,exist_ok=True)
        try:
            if not at_head(ROOT,'accounts'):
                STOP.wait(2)
                continue
            heartbeat(ROOT,WORKER_ID)
            paths=[ROOT/'workspaces'/identifier for identifier in workspace_ids(ROOT)]
        except Exception as error:
            if not unavailable(error):raise
            print('Worker waiting for metadata database',flush=True)
            STOP.wait(2)
            continue
        worked=False
        for path in paths:
            if STOP.is_set():break
            heartbeat(ROOT,WORKER_ID)
            worked=run_one(path) or worked
        if not worked:STOP.wait(1)

def main():
    for signum in (signal.SIGTERM,signal.SIGINT):signal.signal(signum,lambda *_:STOP.set())
    with nullcontext() if postgres() else service_lock(ROOT,'worker'):
        try:work_loop()
        finally:
            try:retire_worker(ROOT,WORKER_ID)
            except Exception:pass  # A dead connection is handled by heartbeat expiry.

if __name__=='__main__':main()
