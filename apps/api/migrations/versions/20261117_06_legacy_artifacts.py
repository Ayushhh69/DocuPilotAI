"""Enroll pre-integrity references explicitly; missing fingerprints then fail closed."""
import sqlalchemy as sa
from alembic import op,context

revision='20261117_06'
down_revision='20261117_05'
branch_labels=None
depends_on=None
EXTRA_TABLES={'accounts':{},'workspace':{'legacy_artifacts':('name object_backend',['name'])}}

def upgrade():
    if context.config.attributes['kind']!='workspace':return
    op.create_table('legacy_artifacts',sa.Column('name',sa.Text(),primary_key=True),sa.Column('object_backend',sa.Text(),nullable=False),schema=context.config.attributes.get('schema'))
    bind=op.get_bind()
    bind.execute(sa.text("INSERT INTO legacy_artifacts SELECT id,object_backend FROM documents WHERE status!='purged' AND NOT EXISTS(SELECT 1 FROM artifact_integrity WHERE name=documents.id)"))
    bind.execute(sa.text("INSERT INTO legacy_artifacts SELECT id||'.'||format,object_backend FROM exports WHERE NOT EXISTS(SELECT 1 FROM artifact_integrity WHERE name=exports.id||'.'||exports.format)"))

def validate_schema(bind,schema,kind):
    if kind=='workspace' and any(column['nullable'] for column in sa.inspect(bind).get_columns('legacy_artifacts',schema=schema) if column['name']=='object_backend'):raise RuntimeError('Legacy artifact backends must not be nullable')

def downgrade():
    if context.config.attributes['kind']!='workspace':return
    if op.get_bind().execute(sa.text('SELECT 1 FROM legacy_artifacts LIMIT 1')).first():raise RuntimeError('Legacy artifact enrollments cannot be dropped while populated. Preserve a verified backup before changing integrity policy.')
    op.drop_table('legacy_artifacts',schema=context.config.attributes.get('schema'))
