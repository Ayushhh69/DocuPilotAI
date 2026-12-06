"""Connections and trusted tenant scope are supplied by apps.api.schema."""
from alembic import context

config=context.config
connection=config.attributes.get('connection')
if connection is None:raise RuntimeError('Use python -m apps.api.schema to select and lock database scopes')
context.configure(connection=connection,version_table_schema=config.attributes.get('schema'),on_version_apply=config.attributes['record_migration'],transactional_ddl=True)
with context.begin_transaction():context.run_migrations()
