"""Versioned, scope-locked Alembic upgrades and read-only deployment checks."""
import argparse
import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager,ExitStack
from functools import lru_cache
from pathlib import Path
import sqlalchemy as sa
from sqlalchemy.pool import NullPool
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from apps.api.database import postgres,workspace_schema,workspace_ids,connect_accounts,connect_workspace
from apps.api.service_lock import service_lock

LOCATION=Path(__file__).with_name('migrations')
HEAD='20261117_06'
COMMAND_LOCK=threading.RLock()  # Alembic's module-level context is process-global.
METADATA_TABLES={'alembic_version','schema_migration_log'}

class SchemaError(RuntimeError):pass

def config():
    cfg=Config();cfg.set_main_option('script_location',str(LOCATION));return cfg

@lru_cache(maxsize=1)
def scripts():return ScriptDirectory.from_config(config())

@lru_cache(maxsize=1)
def checksums():
    return {revision.revision:hashlib.sha256(Path(revision.path).read_text(encoding='utf-8').replace('\r\n','\n').encode()).hexdigest() for revision in scripts().walk_revisions()}

def mode():
    value=os.environ.get('DOCUPILOT_SCHEMA_MODE','check' if os.environ.get('DOCUPILOT_ENV')=='production' else 'auto')
    if value not in ('auto','check'):raise SchemaError('DOCUPILOT_SCHEMA_MODE must be auto or check')
    if os.environ.get('DOCUPILOT_ENV')=='production' and value!='check':raise SchemaError('Production requires explicit schema upgrades; use DOCUPILOT_SCHEMA_MODE=check')
    return value

def scope_name(path,kind):
    if kind not in ('accounts','workspace'):raise SchemaError('Unknown schema kind')
    return 'accounts' if kind=='accounts' else workspace_schema(path)

@contextmanager
def connection(path,kind,write=False):
    path=Path(path).resolve();schema=scope_name(path,kind) if postgres() else None
    if postgres():
        url=os.environ['DATABASE_URL'].replace('postgresql://','postgresql+psycopg://',1)
        if not url.startswith('postgresql+psycopg://'):raise SchemaError('Unsupported PostgreSQL driver')
        engine=sa.create_engine(url,poolclass=NullPool,connect_args={'connect_timeout':5})
    else:
        file=path/('accounts.db' if kind=='accounts' else 'docupilot.db')
        if write:path.mkdir(parents=True,exist_ok=True)
        engine=sa.create_engine('sqlite+pysqlite://',poolclass=NullPool,creator=lambda:sqlite3.connect(str(file) if write else file.as_uri()+'?mode=ro',uri=not write,timeout=20))
        @sa.event.listens_for(engine,'connect')
        def transaction_control(dbapi,_):dbapi.isolation_level=None
        @sa.event.listens_for(engine,'begin')
        def explicit_begin(conn):conn.exec_driver_sql('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        with engine.begin() as conn:
            if schema:
                if write:
                    conn.execute(sa.text('SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(:key,0))'),{'key':'write:'+schema})
                    conn.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}", pg_catalog')
            yield conn,schema
    finally:engine.dispose()

def log_table(schema):
    return sa.Table('schema_migration_log',sa.MetaData(),sa.Column('revision',sa.Text(),primary_key=True),sa.Column('checksum',sa.Text(),nullable=False),sa.Column('applied_at',sa.Float(),nullable=False),schema=schema)

def _inspect(conn,schema,kind,validate=True):
    inspector=sa.inspect(conn);tables=set(inspector.get_table_names(schema=schema))
    heads=MigrationContext.configure(conn,opts={'version_table_schema':schema}).get_current_heads()
    if len(heads)>1:raise SchemaError('Multiple Alembic heads in one database scope')
    current=heads[0] if heads else None
    if current and current not in checksums():raise SchemaError('Schema revision is newer than or unknown to this application')
    log=log_table(schema)
    applied={row.revision:row.checksum for row in conn.execute(sa.select(log))} if log.name in tables else {}
    expected={item.revision for item in scripts().iterate_revisions(current,'base')} if current else set()
    if set(applied)!=expected:raise SchemaError('Schema revision ledger is missing or inconsistent')
    if any(checksums().get(revision)!=checksum for revision,checksum in applied.items()):raise SchemaError('An applied migration checksum has changed')
    if validate and not current and tables-METADATA_TABLES:
        baseline=scripts().get_revision('20261115_01').module;definitions=baseline.definition(kind)
        if tables-set(definitions)-METADATA_TABLES:raise SchemaError('Unrecognized tables in legacy database scope')
        baseline.validate_types(inspector,schema,kind)
        for table in tables&set(definitions):
            present={column['name'] for column in inspector.get_columns(table,schema=schema)}
            expected=set(definitions[table][1].split());optional=baseline.OPTIONAL[kind].get(table,{})
            if present-expected or expected-present-set(optional):raise SchemaError('Unrecognized legacy columns in '+table)
            if inspector.get_pk_constraint(table,schema=schema)['constrained_columns']!=baseline.PRIMARY_KEYS[table]:raise SchemaError('Unrecognized primary key in '+table)
        if kind=='accounts' and 'users' in tables:baseline.validate_uniqueness(conn,schema,kind)
        if kind=='workspace' and 'jobs' in tables and any(index['name']=='one_active_job' for index in inspector.get_indexes('jobs',schema=schema)):baseline.validate_uniqueness(conn,schema,kind)
    if validate and current:
        baseline=scripts().get_revision('20261115_01').module
        extras={};extra_types={}
        for applied_revision in scripts().iterate_revisions(current,'base'):
            extras.update(getattr(applied_revision.module,'EXTRA_TABLES',{}).get(kind,{}))
            extra_types.update(getattr(applied_revision.module,'EXTRA_COLUMN_TYPES',{}).get(kind,{}))
        if tables-set(baseline.definition(kind))-set(extras)-METADATA_TABLES:raise SchemaError('Unexpected tables in versioned database scope')
        baseline.validate_types(inspector,schema,kind)
        for table,(_,names) in baseline.definition(kind).items():
            if table not in tables:raise SchemaError('Required table is missing: '+table)
            columns={column['name'] for column in inspector.get_columns(table,schema=schema)}
            if columns!=set(names.split()):raise SchemaError('Schema columns do not match the recorded revision: '+table)
            if inspector.get_pk_constraint(table,schema=schema)['constrained_columns']!=baseline.PRIMARY_KEYS[table]:raise SchemaError('Schema primary key does not match: '+table)
        baseline.validate_uniqueness(conn,schema,kind)
        for table,(names,keys) in extras.items():
            if table not in tables:raise SchemaError('Required table is missing: '+table)
            columns=inspector.get_columns(table,schema=schema)
            if {column['name'] for column in columns}!=set(names.split()) or not all(isinstance(column['type'],extra_types.get(table,{}).get(column['name'],sa.Text)) for column in columns):raise SchemaError('Schema columns do not match: '+table)
            if inspector.get_pk_constraint(table,schema=schema)['constrained_columns']!=keys:raise SchemaError('Schema primary key does not match: '+table)
        for applied_revision in scripts().iterate_revisions(current,'base'):
            validator=getattr(applied_revision.module,'validate_schema',None)
            if validator:validator(conn,schema,kind)
        if '20261115_02' in expected:
            indexed=scripts().get_revision('20261115_02').module.INDEXES[kind]
            for name,(table,columns) in indexed.items():
                indexes={index['name']:index for index in inspector.get_indexes(table,schema=schema)}
                if name not in indexes or indexes[name]['column_names']!=columns or indexes[name]['unique']:raise SchemaError('Required schema index is missing or changed: '+name)
    return current,tables

def status_scope(path,kind,validate=True):
    result={'kind':kind,'scope':'accounts' if kind=='accounts' else Path(path).name,'current':None,'target':HEAD,'status':'uninitialized','pending':[],'errors':[]}
    if not postgres() and not (Path(path)/('accounts.db' if kind=='accounts' else 'docupilot.db')).exists():
        result['empty']=True
    else:
        try:
            with connection(path,kind) as (conn,schema):current,tables=_inspect(conn,schema,kind,validate)
            result.update(current=current,empty=not bool(tables-METADATA_TABLES),status='current' if current==HEAD else 'upgrade_required' if current else 'unversioned')
        except Exception as error:
            result.update(status='incompatible',errors=[str(error)],empty=False)
    if not result['errors']:
        result['pending']=[{'revision':revision.revision,'description':revision.doc,'checksum':checksums()[revision.revision]} for revision in reversed(list(scripts().iterate_revisions(HEAD,result['current'] or 'base')))]
    return result

def upgrade_scope(path,kind,target=HEAD,downgrade=False):
    if target not in checksums():raise SchemaError('Select a known revision; the baseline cannot be removed')
    with COMMAND_LOCK:
        with connection(path,kind,write=True) as (conn,schema):
            current,_=_inspect(conn,schema,kind)
            log=log_table(schema);log.create(conn,checkfirst=True)
            cfg=config();cfg.attributes.update(connection=conn,schema=schema,kind=kind)
            def record(ctx,step,heads,run_args):
                revision=step.up_revision_id
                if step.is_upgrade:conn.execute(log.insert().values(revision=revision,checksum=checksums()[revision],applied_at=time.time()))
                else:conn.execute(log.delete().where(log.c.revision==revision))
            cfg.attributes['record_migration']=record
            (command.downgrade if downgrade else command.upgrade)(cfg,target)
            _inspect(conn,schema,kind)
    return status_scope(path,kind)

def ensure_scope(path,kind,provision=False):
    if mode()=='auto':return upgrade_scope(path,kind)
    status=status_scope(path,kind)
    if provision and status.get('empty') and not status['errors']:return upgrade_scope(path,kind)
    if status['status']!='current':raise SchemaError('Database schema needs an explicit upgrade. Run python -m apps.api.schema plan, then upgrade while services are stopped.')
    return status

def at_head(path,kind):
    conn=None
    try:
        if not postgres():
            file=Path(path).resolve()/('accounts.db' if kind=='accounts' else 'docupilot.db')
            if not file.exists():return False
            conn=sqlite3.connect(file.as_uri()+'?mode=ro',uri=True,timeout=2)
        else:conn=connect_accounts(path) if kind=='accounts' else connect_workspace(path)
        return [row[0] for row in conn.execute('SELECT version_num FROM alembic_version')]==[HEAD]
    except Exception:return False
    finally:
        if conn:conn.close()

def scopes(root):
    root=Path(root).resolve();result=[(root,'accounts')]
    if not postgres() and (root/'docupilot.db').exists():result.append((root,'workspace'))
    if at_head(root,'accounts') or status_scope(root,'accounts',validate=False).get('current'):
        ids=workspace_ids(root)
    elif not postgres():ids=[path.parent.name for path in (root/'workspaces').glob('*/docupilot.db')]
    else:
        # A recognized legacy accounts schema can still have registered tenants.
        try:ids=workspace_ids(root)
        except Exception:ids=[]
    result.extend((root/'workspaces'/identifier,'workspace') for identifier in ids)
    return result

def ready(root):
    try:return all(at_head(path,kind) for path,kind in scopes(root))
    except Exception:return False

def status_all(root):return [status_scope(path,kind) for path,kind in scopes(root)]

def upgrade_all(root,target=HEAD,downgrade=False):
    root=Path(root).resolve()
    with ExitStack() as locks:
        if not postgres():
            locks.enter_context(service_lock(root,'api'));locks.enter_context(service_lock(root,'worker'))
        else:
            from apps.api.database import bootstrap_lock
            locks.enter_context(bootstrap_lock(root))
        incompatible=[item for item in status_all(root) if item['errors']]
        if incompatible:raise SchemaError('Preflight failed: '+json.dumps(incompatible))
        # Scope discovery follows account adoption so legacy organizations exist.
        upgrade_scope(root,'accounts',target,downgrade)
        for path,kind in scopes(root)[1:]:upgrade_scope(path,kind,target,downgrade)
    return status_all(root)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['status','plan','check','upgrade','downgrade']);parser.add_argument('--root',default=os.environ.get('DOCUPILOT_DATA_DIR',str(Path(__file__).resolve().parents[2]/'data')));parser.add_argument('--target',default=HEAD);args=parser.parse_args()
    try:
        report=upgrade_all(args.root,args.target,args.action=='downgrade') if args.action in ('upgrade','downgrade') else status_all(args.root)
        print(json.dumps({'target':HEAD,'scopes':report},indent=2))
        if args.action=='check' and any(item['status']!='current' for item in report):raise SystemExit(1)
    except SchemaError as error:parser.exit(1,str(error)+'\n')
