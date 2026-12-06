"""Add bounded-library and durable-worker lookup indexes without changing data."""
import sqlalchemy as sa
from alembic import op,context

revision='20261115_02'
down_revision='20261115_01'
branch_labels=None
depends_on=None
INDEXES={
 'accounts':{'ix_memberships_workspace':('memberships',['workspace_id']),'ix_sessions_expiry':('sessions',['expires']),'ix_account_tokens_expiry':('account_tokens',['expires'])},
 'workspace':{'ix_documents_created':('documents',['created']),'ix_exports_created':('exports',['created','id']),'ix_revisions_document':('revisions',['document_id','id']),'ix_jobs_claim':('jobs',['state','created']),'ix_jobs_lease':('jobs',['state','lease_until'])},
}

def upgrade():
    bind=op.get_bind();schema=context.config.attributes.get('schema')
    for name,(table,columns) in INDEXES[context.config.attributes['kind']].items():
        existing={index['name']:index for index in sa.inspect(bind).get_indexes(table,schema=schema)}
        if name in existing:
            if existing[name]['column_names']!=columns or existing[name]['unique']:raise RuntimeError('Conflicting index '+name)
        else:op.create_index(name,table,columns,schema=schema)

def downgrade():
    schema=context.config.attributes.get('schema')
    for name,(table,_) in INDEXES[context.config.attributes['kind']].items():op.drop_index(name,table_name=table,schema=schema)
