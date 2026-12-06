"""Adopt the recognized pre-Alembic schema or create a new database scope."""
import re
import time
import uuid
import sqlalchemy as sa
from alembic import op,context

revision='20261115_01'
down_revision=None
branch_labels=None
depends_on=None

# Frozen baseline definitions. Later schema changes belong in new revisions.
ACCOUNTS={
 'users':('id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,salt TEXT,workspace TEXT,email_verified INTEGER NOT NULL DEFAULT 0','id email password salt workspace email_verified'),
 'sessions':('token TEXT PRIMARY KEY,user_id TEXT,expires REAL,workspace_id TEXT','token user_id expires workspace_id'),
 'organizations':('id TEXT PRIMARY KEY,name TEXT,customer_type TEXT,owner_id TEXT,created REAL','id name customer_type owner_id created'),
 'memberships':('user_id TEXT,workspace_id TEXT,role TEXT,PRIMARY KEY(user_id,workspace_id)','user_id workspace_id role'),
 'service_heartbeats':('id TEXT PRIMARY KEY,updated REAL','id updated'),
 'invitations':('token TEXT PRIMARY KEY,email TEXT,workspace_id TEXT,role TEXT,expires REAL,accepted INTEGER DEFAULT 0','token email workspace_id role expires accepted'),
 'account_tokens':('hash TEXT PRIMARY KEY,user_id TEXT,purpose TEXT,expires REAL,used INTEGER DEFAULT 0','hash user_id purpose expires used'),
}
WORKSPACE={
 'documents':('id TEXT PRIMARY KEY,name TEXT,mime TEXT,pages INTEGER,status TEXT,created TEXT,result TEXT,version INTEGER DEFAULT 1,error TEXT,object_backend TEXT NOT NULL DEFAULT \'local\'','id name mime pages status created result version error object_backend'),
 'settings':('key TEXT PRIMARY KEY,value TEXT','key value'),
 'exports':('id TEXT PRIMARY KEY,created TEXT,format TEXT,count INTEGER,object_backend TEXT NOT NULL DEFAULT \'local\'','id created format count object_backend'),
 'revisions':('id INTEGER PRIMARY KEY,document_id TEXT,created TEXT,changes TEXT','id document_id created changes'),
 'audit':('id INTEGER PRIMARY KEY,created TEXT,action TEXT,document_id TEXT,actor_id TEXT','id created action document_id actor_id'),
 'jobs':('id TEXT PRIMARY KEY,document_id TEXT NOT NULL,state TEXT NOT NULL DEFAULT \'queued\',attempts INTEGER NOT NULL DEFAULT 0,lease_token TEXT,lease_until REAL,created REAL NOT NULL,completed REAL,error TEXT','id document_id state attempts lease_token lease_until created completed error'),
}
OPTIONAL={
 'accounts':{'users':{'email_verified':sa.Column('email_verified',sa.Integer(),nullable=False,server_default='0')},'sessions':{'workspace_id':sa.Column('workspace_id',sa.Text())}},
 'workspace':{'audit':{'actor_id':sa.Column('actor_id',sa.Text())},'documents':{'object_backend':sa.Column('object_backend',sa.Text(),nullable=False,server_default='local')},'exports':{'object_backend':sa.Column('object_backend',sa.Text(),nullable=False,server_default='local')}},
}
PRIMARY_KEYS={'users':['id'],'sessions':['token'],'organizations':['id'],'memberships':['user_id','workspace_id'],'service_heartbeats':['id'],'invitations':['token'],'account_tokens':['hash'],'documents':['id'],'settings':['key'],'exports':['id'],'revisions':['id'],'audit':['id'],'jobs':['id']}

def definition(kind):return ACCOUNTS if kind=='accounts' else WORKSPACE

def validate_types(inspector,schema,kind):
    integers={'users':{'email_verified'},'invitations':{'accepted'},'account_tokens':{'used'},'documents':{'pages','version'},'exports':{'count'},'revisions':{'id'},'audit':{'id'},'jobs':{'attempts'}}
    decimals={'sessions':{'expires'},'organizations':{'created'},'service_heartbeats':{'updated'},'invitations':{'expires'},'account_tokens':{'expires'},'jobs':{'lease_until','created','completed'}}
    for table in definition(kind):
        if not inspector.has_table(table,schema=schema):continue
        for column in inspector.get_columns(table,schema=schema):
            expected=sa.Integer if column['name'] in integers.get(table,set()) else sa.Float if column['name'] in decimals.get(table,set()) else sa.Text
            if not isinstance(column['type'],expected):raise RuntimeError('Unrecognized column type in '+table+'.'+column['name'])

def validate_uniqueness(bind,schema,kind):
    inspector=sa.inspect(bind)
    if kind=='accounts':
        unique=inspector.get_unique_constraints('users',schema=schema)+inspector.get_indexes('users',schema=schema)
        if not any(item['column_names']==['email'] and item.get('unique',True) for item in unique):raise RuntimeError('Account email uniqueness is missing')
    else:
        indexes={index['name']:index for index in inspector.get_indexes('jobs',schema=schema)}
        index=indexes.get('one_active_job',{})
        predicate=str(index.get('dialect_options',{}).get(bind.dialect.name+'_where',''))
        normalized=re.sub(r'::text|[\s\[\](),]','',predicate.lower())
        if not index.get('unique') or index.get('column_names')!=['document_id'] or normalized not in ("statein'queued''running'","state=anyarray'queued''running'"):
            raise RuntimeError('Active-job uniqueness predicate is missing or changed')

def upgrade():
    bind=op.get_bind();kind=context.config.attributes['kind'];schema=context.config.attributes.get('schema')
    tables=definition(kind);inspector=sa.inspect(bind)
    existing=set(inspector.get_table_names(schema=schema))
    unmanaged=existing-set(tables)-{'alembic_version','schema_migration_log'}
    if unmanaged:raise RuntimeError('Unrecognized tables in legacy database scope: '+', '.join(sorted(unmanaged)))
    validate_types(inspector,schema,kind)
    # Fail closed on unknown/newer layouts; never stamp an arbitrary schema.
    for table in existing&set(tables):
        present={column['name'] for column in inspector.get_columns(table,schema=schema)}
        expected=set(tables[table][1].split());optional=OPTIONAL[kind].get(table,{})
        if present-expected or expected-present-set(optional):raise RuntimeError('Unrecognized legacy columns in '+table)
        if inspector.get_pk_constraint(table,schema=schema)['constrained_columns']!=PRIMARY_KEYS[table]:raise RuntimeError('Unrecognized primary key in '+table)
    for table,(body,_) in tables.items():
        if table not in existing:
            if bind.dialect.name=='postgresql':
                body=body.replace('id INTEGER PRIMARY KEY','id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY')
                body=re.sub(r'\bREAL\b','DOUBLE PRECISION',body)
            op.execute(sa.text(f'CREATE TABLE {table} ({body})'))
        else:
            present={column['name'] for column in inspector.get_columns(table,schema=schema)}
            for name,column in OPTIONAL[kind].get(table,{}).items():
                if name not in present:
                    fresh=sa.Column(column.name,column.type,nullable=column.nullable,server_default=column.server_default.arg if column.server_default else None)
                    op.add_column(table,fresh,schema=schema)
    if kind=='accounts':
        # Existing password hashes, sessions, memberships and owner IDs survive.
        bind.execute(sa.text("INSERT INTO organizations(id,name,customer_type,owner_id,created) SELECT id,workspace,'finance',id,:created FROM users WHERE NOT EXISTS (SELECT 1 FROM organizations WHERE organizations.id=users.id)"),{'created':time.time()})
        op.execute(sa.text("INSERT INTO memberships(user_id,workspace_id,role) SELECT id,id,'owner' FROM users WHERE NOT EXISTS (SELECT 1 FROM memberships WHERE memberships.user_id=users.id AND memberships.workspace_id=users.id)"))
        op.execute(sa.text('UPDATE sessions SET workspace_id=user_id WHERE workspace_id IS NULL'))
    else:
        indexes={index['name']:index for index in sa.inspect(bind).get_indexes('jobs',schema=schema)}
        if 'one_active_job' in indexes:
            if not indexes['one_active_job']['unique'] or indexes['one_active_job']['column_names']!=['document_id']:raise RuntimeError('Invalid active-job uniqueness index')
        else:op.create_index('one_active_job','jobs',['document_id'],unique=True,schema=schema,sqlite_where=sa.text("state IN ('queued','running')"),postgresql_where=sa.text("state IN ('queued','running')"))
        rows=bind.execute(sa.text("SELECT id FROM documents WHERE status IN ('queued','processing') AND id NOT IN (SELECT document_id FROM jobs WHERE state IN ('queued','running'))")).all()
        for row in rows:bind.execute(sa.text('INSERT INTO jobs(id,document_id,created) VALUES(:id,:document,:created)'),{'id':str(uuid.uuid4()),'document':row[0],'created':time.time()})
    validate_uniqueness(bind,schema,kind)

def downgrade():
    raise RuntimeError('The adoption baseline cannot be downgraded without deleting customer schema. Restore a verified backup instead.')
