"""Share bounded authentication attempt counters across API processes."""
import sqlalchemy as sa
from alembic import op,context

revision='20261116_04'
down_revision='20261115_03'
branch_labels=None
depends_on=None
EXTRA_TABLES={'accounts':{'auth_rate_limits':('bucket_key window_start hits expires',['bucket_key'])},'workspace':{}}
EXTRA_COLUMN_TYPES={'accounts':{'auth_rate_limits':{'window_start':sa.BigInteger,'hits':sa.Integer,'expires':sa.Float}}}

def upgrade():
    if context.config.attributes['kind']!='accounts':return
    schema=context.config.attributes.get('schema')
    op.create_table('auth_rate_limits',sa.Column('bucket_key',sa.Text(),primary_key=True),sa.Column('window_start',sa.BigInteger(),nullable=False),sa.Column('hits',sa.Integer(),nullable=False),sa.Column('expires',sa.Float(),nullable=False),schema=schema)
    op.create_index('ix_auth_rate_limits_expiry','auth_rate_limits',['expires'],schema=schema)

def validate_schema(bind,schema,kind):
    if kind!='accounts':return
    inspector=sa.inspect(bind)
    indexes={item['name']:item for item in inspector.get_indexes('auth_rate_limits',schema=schema)}
    index=indexes.get('ix_auth_rate_limits_expiry')
    if not index or index['column_names']!=['expires'] or index['unique']:raise RuntimeError('Authentication limiter expiry index is missing or changed')
    if any(column['nullable'] for column in inspector.get_columns('auth_rate_limits',schema=schema) if column['name']!='bucket_key'):raise RuntimeError('Authentication limiter counters must not be nullable')

def downgrade():
    if context.config.attributes['kind']!='accounts':return
    if op.get_bind().execute(sa.text('SELECT 1 FROM auth_rate_limits LIMIT 1')).first():raise RuntimeError('Authentication counters cannot be dropped while populated. Use a coordinated backup or explicit offline expiry cleanup.')
    schema=context.config.attributes.get('schema')
    op.drop_index('ix_auth_rate_limits_expiry',table_name='auth_rate_limits',schema=schema)
    op.drop_table('auth_rate_limits',schema=schema)
