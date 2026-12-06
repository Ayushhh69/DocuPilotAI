"""Read-only workspace storage inspection. Findings never authorize deletion."""
import argparse
import json
import os
import uuid
from contextlib import ExitStack
from datetime import datetime,timezone
from pathlib import Path

from apps.api import schema
from apps.api.database import postgres
from apps.api.object_store import ArtifactStore,StorageError
from apps.api.artifact_integrity import read as verified_read
from apps.api.service_lock import service_lock

class AuditError(RuntimeError):pass

def query(connection,statement,parameters=()):
    return connection.exec_driver_sql(statement.replace('?','%s') if postgres() else statement,parameters).mappings()

def pages(connection,table,columns):
    cursor=''
    while True:
        rows=list(query(connection,f'SELECT {columns} FROM {table} WHERE id>? ORDER BY id LIMIT 100',(cursor,)))
        if not rows:return
        yield from rows;cursor=rows[-1]['id']

def read_only(connection):
    if postgres():
        connection.exec_driver_sql('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        connection.exec_driver_sql("SET LOCAL statement_timeout='5000ms'")
        connection.exec_driver_sql("SET LOCAL lock_timeout='1000ms'")

def audit_workspace(root,workspace):
    root=Path(root).resolve()
    if not root.is_dir() or (not postgres() and not (root/'accounts.db').is_file()):raise AuditError('No account metadata exists at the storage root')
    try:workspace=uuid.UUID(workspace).hex
    except (ValueError,TypeError,AttributeError):raise AuditError('Use a valid workspace ID') from None
    path=root/'workspaces'/workspace
    if not path.resolve().is_relative_to(root/'workspaces'):raise AuditError('Workspace symlinks outside storage are not supported')
    if not postgres() and ((root/'accounts.db').is_symlink() or (path/'docupilot.db').is_symlink()):raise AuditError('Database symlinks are not supported')
    counts={};findings=[];complete=True;backends={'local'}
    def finding(status,name=None,backend=None):
        counts[status]=counts.get(status,0)+1
        if status!='verified' and len(findings)<1000:
            item={'status':status}
            if name is not None:item['artifact']=name
            if backend is not None:item['backend']=backend
            findings.append(item)
    with ExitStack() as stack:
        if not postgres():
            stack.enter_context(service_lock(root,'api'));stack.enter_context(service_lock(root,'worker'))
        with schema.connection(root,'accounts') as (accounts,_):
            read_only(accounts)
            if not query(accounts,'SELECT id FROM organizations WHERE id=?',(workspace,)).first():raise AuditError('Workspace is not registered')
        if schema.status_scope(path,'workspace')['status']!='current':raise AuditError('Workspace schema must be upgraded before auditing')
        with schema.connection(path,'workspace') as (connection,_):
            read_only(connection);store=ArtifactStore(path)
            def valid(name):
                try:store.key(name);return True
                except (StorageError,ValueError,AttributeError):return False
            def referenced(name,backend):
                if '.' in name:
                    identifier,format=name.split('.')
                    return bool(query(connection,'SELECT id FROM exports WHERE id=? AND format=? AND object_backend=?',(identifier,format,backend)).first())
                return bool(query(connection,"SELECT id FROM documents WHERE id=? AND object_backend=? AND status!='purged'",(name,backend)).first())
            def inspect(name,backend,pending=False):
                if backend not in ('local','s3') or not valid(name):finding('invalid_metadata');return
                backends.add(backend)
                if pending:finding('pending_deletion',name,backend);return
                if backend=='local':
                    target=path/name
                    if target.is_symlink():finding('unsafe_entry',name,backend);return
                    if not target.is_file():finding('missing',name,backend);return
                row=query(connection,'SELECT object_backend,sha256,size FROM artifact_integrity WHERE name=?',(name,)).first()
                legacy=row is None and query(connection,'SELECT name FROM legacy_artifacts WHERE name=? AND object_backend=?',(name,backend)).first() is not None
                try:verified_read(store,name,backend,row,legacy)
                except (StorageError,OSError):finding('unavailable_or_invalid',name,backend)
                else:finding('verified' if row else 'legacy_unverified',name,backend)
            for row in pages(connection,'documents','id,object_backend,status'):
                if row['status']!='purged':inspect(row['id'],row['object_backend'],row['status']=='purging')
            for row in pages(connection,'exports','id,format,object_backend'):inspect(row['id']+'.'+row['format'],row['object_backend'])
            # Physical inventory is checked against metadata, including legacy rows.
            if path.exists():
                for item in path.iterdir():
                    if not valid(item.name):
                        if '.uploading-' in item.name:finding('staging_observed')
                        elif item.name not in ('docupilot.db','docupilot.db-wal','docupilot.db-shm','docupilot.db-journal'):finding('unrecognized_entry')
                        continue
                    if item.is_symlink():
                        if not referenced(item.name,'local'):finding('unsafe_entry',item.name,'local')
                    elif not referenced(item.name,'local'):finding('unreferenced_observed',item.name,'local')
            if os.environ.get('S3_BUCKET') or os.environ.get('OBJECT_STORAGE')=='s3':backends.add('s3')
            if 's3' in backends:
                try:
                    prefix=f'workspaces/{workspace}/'
                    for page in store.client().get_paginator('list_objects_v2').paginate(Bucket=os.environ['S3_BUCKET'],Prefix=prefix):
                        for item in page.get('Contents',[]):
                            key=item['Key'];parts=key[len(prefix):].split('/')
                            if len(parts)!=2 or parts[0] not in ('originals','exports') or not valid(parts[1]) or store.key(parts[1])!=key:finding('unrecognized_entry');continue
                            if not referenced(parts[1],'s3'):finding('unreferenced_observed',parts[1],'s3')
                except Exception:complete=False;finding('remote_inventory_unavailable')
            cursor=''
            while True:
                rows=list(query(connection,'SELECT name,object_backend FROM artifact_integrity WHERE name>? ORDER BY name LIMIT 100',(cursor,)))
                if not rows:break
                for row in rows:
                    if row['object_backend'] not in ('local','s3') or not valid(row['name']):finding('invalid_metadata')
                    elif not referenced(row['name'],row['object_backend']):finding('unreferenced_fingerprint',row['name'],row['object_backend'])
                cursor=rows[-1]['name']
    return {'version':1,'created':datetime.now(timezone.utc).isoformat(),'workspace_id':workspace,'consistency':'live-observation' if postgres() else 'offline-local','complete':complete,'healthy':complete and all(status=='verified' or not count for status,count in counts.items()),'inventories':sorted(backends),'counts':counts,'findings':findings,'details_truncated':sum(count for status,count in counts.items() if status!='verified')>len(findings),'deletion_authorized':False}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True);parser.add_argument('--workspace',required=True);parser.add_argument('--report',required=True)
    args=parser.parse_args();root=Path(args.root).resolve();report=Path(args.report).resolve()
    if report.is_relative_to(root):parser.error('Write the report outside the data directory')
    try:
        if report.exists():raise AuditError('Report destination already exists')
        result=audit_workspace(root,args.workspace)
        descriptor=os.open(report,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'w',encoding='utf-8',newline='\n') as output:json.dump(result,output,indent=2);output.write('\n')
    except AuditError as error:print(json.dumps({'complete':False,'healthy':False,'error':str(error)}));return 1
    except Exception:print(json.dumps({'complete':False,'healthy':False,'error':'Audit could not complete. Check offline service locks, schema, database and storage access.'}));return 1
    print(json.dumps({'complete':result['complete'],'healthy':result['healthy'],'counts':result['counts'],'report':str(report)}))
    return 0 if result['healthy'] else 2 if result['complete'] else 1

if __name__=='__main__':raise SystemExit(main())
