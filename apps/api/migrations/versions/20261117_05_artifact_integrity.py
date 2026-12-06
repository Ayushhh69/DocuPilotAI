"""Record trusted artifact fingerprints without silently trusting legacy bytes."""
import sqlalchemy as sa
from alembic import op,context

revision='20261117_05'
down_revision='20261116_04'
branch_labels=None
depends_on=None
EXTRA_TABLES={'accounts':{},'workspace':{'artifact_integrity':('name object_backend sha256 size created',['name'])}}
EXTRA_COLUMN_TYPES={'workspace':{'artifact_integrity':{'size':sa.BigInteger}}}

def upgrade():
    if context.config.attributes['kind']!='workspace':return
    op.create_table('artifact_integrity',sa.Column('name',sa.Text(),primary_key=True),sa.Column('object_backend',sa.Text(),nullable=False),sa.Column('sha256',sa.Text(),nullable=False),sa.Column('size',sa.BigInteger(),nullable=False),sa.Column('created',sa.Text(),nullable=False),schema=context.config.attributes.get('schema'))

def validate_schema(bind,schema,kind):
    if kind!='workspace':return
    if any(column['nullable'] for column in sa.inspect(bind).get_columns('artifact_integrity',schema=schema) if column['name']!='name'):raise RuntimeError('Artifact integrity fields must not be nullable')

def downgrade():
    if context.config.attributes['kind']!='workspace':return
    if op.get_bind().execute(sa.text('SELECT 1 FROM artifact_integrity LIMIT 1')).first():raise RuntimeError('Populated artifact fingerprints cannot be dropped. Preserve a verified backup before changing integrity policy.')
    op.drop_table('artifact_integrity',schema=context.config.attributes.get('schema'))
