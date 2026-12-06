"""Verified offline snapshots. Never overwrite an existing restore destination."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import uuid
import os
from contextlib import ExitStack
from datetime import datetime,timezone
from pathlib import Path
from apps.api.service_lock import service_lock

def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()

def safe_path(root,relative):
    target=(root/relative).resolve()
    if not target.is_relative_to(root.resolve()) or target==root.resolve():raise ValueError('Unsafe snapshot path')
    return target

def validate(snapshot):
    snapshot=Path(snapshot).resolve()
    manifest=json.loads((snapshot/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('version')!=1:raise ValueError('Unsupported snapshot format')
    if 'accounts.db' not in manifest.get('files',{}):raise ValueError('Snapshot has no account database')
    for relative,expected in manifest['files'].items():
        if (snapshot/relative).is_symlink():raise ValueError('Snapshot symlinks are not allowed')
        target=safe_path(snapshot,relative)
        if not target.is_file() or target.is_symlink() or sha(target)!=expected:raise ValueError('Snapshot integrity check failed: '+relative)
        if target.suffix=='.db':
            c=sqlite3.connect(f'{target.as_uri()}?mode=ro',uri=True)
            try:
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Database integrity check failed')
            finally:c.close()
    return manifest

def create(source,destination):
    if os.environ.get('DATABASE_URL'):raise ValueError('Use PostgreSQL-native backups for DATABASE_URL deployments; this tool snapshots SQLite only')
    source=Path(source).resolve();destination=Path(destination).resolve()
    if destination.exists():raise ValueError('Snapshot destination must not exist')
    if destination.is_relative_to(source):raise ValueError('Snapshots must be outside the data directory')
    if os.environ.get('OBJECT_STORAGE','local')!='local':raise ValueError('This offline snapshot tool only supports local artifacts; configure object-store backups separately')
    with ExitStack() as locks:
        locks.enter_context(service_lock(source,'api'))
        locks.enter_context(service_lock(source,'worker'))
        if not (source/'accounts.db').is_file():raise ValueError('No account database at source')
        for database in (source/'workspaces').glob('*/docupilot.db'):
            c=sqlite3.connect(f'{database.as_uri()}?mode=ro',uri=True)
            try:
                for table in ('documents','exports'):
                    columns=[row[1] for row in c.execute(f'PRAGMA table_info({table})')]
                    if 'object_backend' in columns and c.execute(f"SELECT 1 FROM {table} WHERE object_backend!='local' LIMIT 1").fetchone():raise ValueError('Workspace references remote artifacts; use a coordinated database/object-store backup')
            finally:c.close()
        destination.mkdir(parents=True)
        files={}
        try:
            for item in source.rglob('*'):
                if item.is_symlink():raise ValueError('Symlinks are not supported in snapshots')
                if not item.is_file() or item.name.endswith(('.lock','.heartbeat','-journal','-wal','-shm')):continue
                relative=item.relative_to(source).as_posix()
                target=safe_path(destination,relative)
                target.parent.mkdir(parents=True,exist_ok=True)
                if item.suffix=='.db':
                    src=sqlite3.connect(f'{item.as_uri()}?mode=ro',uri=True)
                    dst=sqlite3.connect(target)
                    try:src.backup(dst)
                    finally:src.close();dst.close()
                else:shutil.copy2(item,target)
                files[relative]=sha(target)
            (destination/'manifest.json').write_text(json.dumps({'version':1,'created':datetime.now(timezone.utc).isoformat(),'files':files},indent=2),encoding='utf-8')
            validate(destination)
        except Exception:
            # Retain incomplete artifacts for diagnosis; they cannot validate.
            raise
    return {'files':len(files),'snapshot':str(destination)}

def restore(snapshot,destination):
    if os.environ.get('DATABASE_URL'):raise ValueError('This restore tool targets SQLite only; unset DATABASE_URL for an isolated local restore')
    snapshot=Path(snapshot).resolve();destination=Path(destination).resolve()
    if destination.exists():raise ValueError('Restore destination must not exist')
    if destination.is_relative_to(snapshot):raise ValueError('Restore must be outside the snapshot')
    manifest=validate(snapshot)
    staging=destination.with_name(destination.name+'.restoring-'+uuid.uuid4().hex)
    staging.mkdir(parents=True)
    for relative in manifest['files']:
        target=safe_path(staging,relative)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(safe_path(snapshot,relative),target)
        if sha(target)!=manifest['files'][relative]:raise ValueError('Restored file failed integrity check')
    # Restored accounts must sign in again; historical session cookies cannot replay.
    c=sqlite3.connect(staging/'accounts.db')
    try:
        with c:
            c.execute('DELETE FROM sessions')
            c.execute('UPDATE account_tokens SET used=1')
            c.execute('UPDATE invitations SET accepted=1')
    finally:c.close()
    staging.rename(destination)
    return {'files':len(manifest['files']),'restored':str(destination)}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['create','verify','restore'])
    parser.add_argument('source')
    parser.add_argument('destination',nargs='?')
    args=parser.parse_args()
    if args.action=='verify':print(json.dumps({'valid':bool(validate(args.source))}));return
    if not args.destination:parser.error('destination required')
    print(json.dumps(create(args.source,args.destination) if args.action=='create' else restore(args.source,args.destination)))

if __name__=='__main__':main()
