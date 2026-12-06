import sys
import os
os.environ['DOCUPILOT_WORKER_CHILD']='1'
from pathlib import Path
from apps.api.auth import tenant_path
from apps.api.main import process

if __name__=='__main__':
    marker=tenant_path.set(Path(sys.argv[1]))
    try:process(sys.argv[2],sys.argv[3],sys.argv[4])
    finally:tenant_path.reset(marker)
