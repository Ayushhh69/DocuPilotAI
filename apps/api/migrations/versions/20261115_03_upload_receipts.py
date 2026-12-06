"""Remember workspace-scoped upload attempts so interrupted transfers can retry safely."""
import sqlalchemy as sa
from alembic import op,context

revision='20261115_03'
down_revision='20261115_02'
branch_labels=None
depends_on=None
EXTRA_TABLES={'accounts':{},'workspace':{'upload_receipts':('idempotency_hash document_id payload_hash created',['idempotency_hash'])}}

def upgrade():
    if context.config.attributes['kind']=='workspace':
        op.create_table('upload_receipts',sa.Column('idempotency_hash',sa.Text(),primary_key=True),sa.Column('document_id',sa.Text(),nullable=False,unique=True),sa.Column('payload_hash',sa.Text(),nullable=False),sa.Column('created',sa.Text(),nullable=False),schema=context.config.attributes.get('schema'))

def validate_schema(bind,schema,kind):
    if kind!='workspace':return
    unique=sa.inspect(bind).get_unique_constraints('upload_receipts',schema=schema)
    if not any(item['column_names']==['document_id'] for item in unique):raise RuntimeError('Upload receipt document uniqueness is missing')

def downgrade():
    if context.config.attributes['kind']=='workspace':
        if op.get_bind().execute(sa.text('SELECT 1 FROM upload_receipts LIMIT 1')).first():raise RuntimeError('Upload receipts cannot be dropped after accepting uploads. Restore a coordinated backup instead.')
        op.drop_table('upload_receipts',schema=context.config.attributes.get('schema'))
