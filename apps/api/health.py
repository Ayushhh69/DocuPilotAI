import os
import shutil
import sqlite3
import tempfile
import time
from fastapi.responses import JSONResponse
from apps.api.object_store import ready as object_storage_ready
from apps.api.database import postgres, connect_accounts, worker_alive
from apps.api.schema import ready as schema_ready

def check(root):
    database=False
    writable=False
    try:
        c=connect_accounts(root) if postgres() else sqlite3.connect(f'{(root/"accounts.db").resolve().as_uri()}?mode=ro',uri=True,timeout=2)
        try:database=c.execute('SELECT 1').fetchone()[0]==1 if postgres() else c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
        finally:c.close()
        with tempfile.TemporaryFile(dir=root) as temporary:
            temporary.write(b'health')
            temporary.flush()
        writable=True
    except Exception:pass
    heartbeat=root/'worker.heartbeat'
    age=max(0,time.time()-heartbeat.stat().st_mtime) if heartbeat.exists() else None
    try:worker=os.environ.get('DOCUPILOT_MANUAL_REVIEW')=='1' or worker_alive(root)
    except Exception:worker=False
    disk=shutil.disk_usage(root).free>=int(os.environ.get('MIN_FREE_DISK_BYTES','104857600'))
    return {'database':database,'schema':schema_ready(root),'storage_writable':writable,'disk_space':disk,'worker':worker,'object_storage':object_storage_ready()}

def install_health(app,root):
    @app.get('/api/v1/health/ready')
    def ready():
        checks=check(root)
        healthy=all(checks.values())
        return JSONResponse({'status':'ready' if healthy else 'degraded','checks':checks},status_code=200 if healthy else 503)
