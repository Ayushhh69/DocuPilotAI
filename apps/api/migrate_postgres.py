"""Offline SQLite-to-PostgreSQL import into an empty target database."""
import argparse
import json
import os
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from apps.api.database import connect_accounts,connect_workspace,columns,workspace_schema,postgres

ACCOUNT_TABLES=('users','organizations','memberships','auth_rate_limits')
WORKSPACE_TABLES=('documents','settings','exports','revisions','audit','jobs','upload_receipts','artifact_integrity','legacy_artifacts')

def identifier(value):
    if not re.fullmatch('[a-z_][a-z_0-9]*',value):raise ValueError('Unsupported database identifier')
    return '"'+value+'"'

def copy_table(source,target,schema,table):
    names=[row[1] for row in source.execute(f'PRAGMA table_info({table})')]
    if not names:return 0
    target_names=[r[0] for r in target.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=? AND table_name=?',(schema,table))]
    if set(names)-set(target_names):raise ValueError('Source schema is newer than this migration tool')
    qualified=identifier(schema)+'.'+identifier(table)
    query='INSERT INTO '+qualified+'('+','.join(identifier(n) for n in names)+') VALUES('+','.join('?' for _ in names)+')'
    rows=source.execute('SELECT * FROM '+identifier(table)).fetchall()
    for row in rows:target.execute(query,tuple(row))
    if table in ('audit','revisions'):
        next_id=max((row[names.index('id')] for row in rows),default=0)+1
        target.execute("SELECT setval(pg_get_serial_sequence(?, 'id'),?,false)",(schema+'.'+table,next_id))
    return len(rows)

def migrate(source,destination):
    if not postgres():raise ValueError('Set DATABASE_URL to an empty PostgreSQL target')
    source=Path(source).resolve();destination=Path(destination).resolve()
    if destination.exists() or destination.is_relative_to(source):raise ValueError('Use a new data directory outside the SQLite source')
    preflight=connect_accounts(destination,create=True)
    try:
        if 'id' in columns(preflight,'users') and preflight.execute('SELECT 1 FROM users LIMIT 1').fetchone():raise ValueError('PostgreSQL target is not empty')
    finally:preflight.close()
    # Snapshot acquisition enforces both local service locks. The source remains
    # untouched; importing from this immutable copy avoids a moving migration.
    with tempfile.TemporaryDirectory() as temporary:
        from apps.api.backup import create
        snapshot=Path(temporary)/'snapshot'
        url=os.environ.pop('DATABASE_URL')
        try:create(source,snapshot)
        finally:os.environ['DATABASE_URL']=url
        os.environ['DOCUPILOT_DATA_DIR']=str(destination)
        from apps.api.schema import upgrade_scope, METADATA_TABLES
        upgrade_scope(destination,'accounts')
        account_source=sqlite3.connect(f'{(snapshot/"accounts.db").as_uri()}?mode=ro',uri=True)
        try:
            known=set(ACCOUNT_TABLES)|{'sessions','invitations','account_tokens','service_heartbeats','auth_rate_limits','sqlite_sequence'}|METADATA_TABLES
            if {r[0] for r in account_source.execute("SELECT name FROM sqlite_master WHERE type='table'")}-known:raise ValueError('Unsupported source account tables')
            organizations=[row[0] for row in account_source.execute('SELECT id FROM organizations')]
            for workspace in organizations:upgrade_scope(destination/'workspaces'/workspace,'workspace')
            for item in snapshot.rglob('*'):
                if item.is_file() and item.suffix!='.db' and item.name!='manifest.json':
                    target=destination/item.relative_to(snapshot)
                    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item,target)
            connection=connect_accounts(destination)
            rows=0
            try:
                with connection:
                    connection.execute('BEGIN IMMEDIATE')
                    if connection.execute('SELECT 1 FROM users LIMIT 1').fetchone():raise ValueError('Target changed during migration; import cancelled')
                    for table in ACCOUNT_TABLES:rows+=copy_table(account_source,connection,'accounts',table)
                    for workspace in organizations:
                        source_db=snapshot/'workspaces'/workspace/'docupilot.db'
                        if not source_db.exists():raise ValueError('Source is missing a workspace database')
                        data=sqlite3.connect(f'{source_db.as_uri()}?mode=ro',uri=True)
                        try:
                            if {r[0] for r in data.execute("SELECT name FROM sqlite_master WHERE type='table'")}-set(WORKSPACE_TABLES)-{'sqlite_sequence'}-METADATA_TABLES:raise ValueError('Unsupported source workspace tables')
                            for artifact in data.execute("SELECT id FROM documents WHERE status NOT IN ('purging','purged')"):
                                if not (source_db.parent/artifact[0]).is_file():raise ValueError('Source original is missing')
                            for artifact in data.execute('SELECT id,format FROM exports'):
                                if not (source_db.parent/(artifact[0]+'.'+artifact[1])).is_file():raise ValueError('Source export is missing')
                            for table in WORKSPACE_TABLES:rows+=copy_table(data,connection,workspace_schema(Path(workspace)),table)
                            schema=identifier(workspace_schema(Path(workspace)))
                            if not data.execute('PRAGMA table_info(legacy_artifacts)').fetchall():
                                # Pre-enrollment sources have no way to distinguish
                                # legacy bytes from missing integrity records. Mark
                                # them explicitly without hashing/trusting the bytes.
                                connection.execute(f"INSERT INTO {schema}.legacy_artifacts SELECT id,object_backend FROM {schema}.documents d WHERE status!='purged' AND NOT EXISTS(SELECT 1 FROM {schema}.artifact_integrity a WHERE a.name=d.id)")
                                connection.execute(f"INSERT INTO {schema}.legacy_artifacts SELECT id||'.'||format,object_backend FROM {schema}.exports e WHERE NOT EXISTS(SELECT 1 FROM {schema}.artifact_integrity a WHERE a.name=e.id||'.'||e.format)")
                            connection.execute(f"UPDATE {schema}.jobs SET state='queued',lease_token=NULL,lease_until=NULL WHERE state='running'")
                            connection.execute(f"UPDATE {schema}.documents SET status='queued' WHERE status='processing'")
                        finally:data.close()
            finally:connection.close()
        finally:account_source.close()
        receipt={'workspace_count':len(organizations),'rows_imported':rows,'sessions_invalidated':True,'source_data_unchanged':True}
        (destination/'postgres-migration.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        return receipt

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('source');parser.add_argument('destination');args=parser.parse_args()
    print(json.dumps(migrate(args.source,args.destination),indent=2))
