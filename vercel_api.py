"""Vercel FastAPI entrypoint for a deployment with manual document review."""
import os
import tempfile
from pathlib import Path

os.environ['DOCUPILOT_MANUAL_REVIEW'] = '1'
os.environ.setdefault('DOCUPILOT_DATA_DIR', str(Path(tempfile.gettempdir()) / 'docupilot'))

if os.environ.get('VERCEL_ENV') in {'preview', 'production'}:
    os.environ['DOCUPILOT_ENV'] = 'production'
    if not os.environ.get('DATABASE_URL') or os.environ.get('OBJECT_STORAGE') != 's3':
        raise RuntimeError('Hosted DocuPilot requires PostgreSQL and private S3-compatible storage.')

from apps.api.main import app
