"""Offline restore drill against a disposable release-check data volume."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from apps.api.backup import create,validate,restore
from release_smoke import run

with tempfile.TemporaryDirectory() as temporary:
    base=Path(temporary)
    snapshot=base/'snapshot';restored=base/'restored'
    source=Path('/app/data')
    result=create(source,snapshot)
    validate(snapshot)
    restore(snapshot,restored)
    env={**os.environ,'DOCUPILOT_DATA_DIR':str(restored)}
    api=subprocess.Popen([sys.executable,'-m','uvicorn','apps.api.main:app','--host','127.0.0.1','--port','18081'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    worker=subprocess.Popen([sys.executable,'-m','apps.api.worker'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+20
        while True:
            try:
                if httpx.get('http://127.0.0.1:18081/api/v1/health/ready').status_code==200:break
            except httpx.HTTPError:pass
            if time.monotonic()>deadline:raise RuntimeError('Restored release did not become ready')
            time.sleep(.25)
        report=run('http://127.0.0.1:18081')
        print({'snapshot_files':result['files'],'restored_release_checks':report['passed']})
    finally:
        for process in (worker,api):
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
