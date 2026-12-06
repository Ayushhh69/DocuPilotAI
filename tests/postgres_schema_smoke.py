"""Real Alembic adoption, rollback and cross-process locking on disposable PostgreSQL."""
import json
import os
import subprocess
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse,urlunparse
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql

def run():
    base=os.environ['TEST_POSTGRES_URL'];parsed=urlparse(base)
    if parsed.hostname not in ('localhost','127.0.0.1'):raise ValueError('Use a disposable loopback database')
    name='docupilot_schema_'+uuid.uuid4().hex
    with psycopg.connect(base,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    database=urlunparse(parsed._replace(path='/'+name));checks=[]
    try:
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'DATABASE_URL':database}):
            from apps.api import schema
            from apps.api.database import workspace_schema
            root=Path(temporary);first=root/uuid.uuid4().hex;second=root/uuid.uuid4().hex
            with psycopg.connect(database) as conn:
                conn.execute('CREATE SCHEMA accounts')
                conn.execute('CREATE TABLE accounts.users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,salt TEXT,workspace TEXT)')
                conn.execute("INSERT INTO accounts.users VALUES('owner','test@example.invalid','preserved-hash','preserved-salt','Legacy')")
            schema.upgrade_scope(root,'accounts')
            with psycopg.connect(database) as conn:
                assert conn.execute('SELECT password FROM accounts.users').fetchone()[0]=='preserved-hash'
                assert conn.execute('SELECT role FROM accounts.memberships').fetchone()[0]=='owner'
            checks.append('legacy adoption preserves account credentials and memberships')
            with psycopg.connect(database) as conn:
                assert conn.execute("SELECT data_type FROM information_schema.columns WHERE table_schema='accounts' AND table_name='auth_rate_limits' AND column_name='hits'").fetchone()[0]=='integer'
                conn.execute("INSERT INTO accounts.auth_rate_limits VALUES('migration-check',60,2,120)")
            try:schema.upgrade_scope(root,'accounts','20261115_03',downgrade=True)
            except RuntimeError as error:assert 'populated' in str(error)
            else:raise AssertionError('A populated auth limiter must block rollback')
            with psycopg.connect(database) as conn:conn.execute("DELETE FROM accounts.auth_rate_limits WHERE bucket_key='migration-check'")
            schema.upgrade_scope(root,'accounts','20261115_03',downgrade=True);schema.upgrade_scope(root,'accounts')
            assert schema.status_scope(root,'accounts')['status']=='current'
            checks.append('typed authentication budgets, guarded rollback and re-upgrade')
            def auth_attempts(_):
                code="""import json
from pathlib import Path
from unittest.mock import patch
from apps.api.database import connect_accounts
from apps.api import auth_limits as limits
with patch.object(limits,'database_time',return_value=110):
 print(json.dumps([limits.consume(lambda:connect_accounts(Path('.')),[limits.Rule('process-drill','same',5)]).allowed for _ in range(4)]))
"""
                result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=30)
                assert result.returncode==0,result.stderr
                return sum(json.loads(result.stdout))
            with ThreadPoolExecutor(max_workers=3) as pool:assert sum(pool.map(auth_attempts,range(3)))==5
            checks.append('three independent PostgreSQL processes share one authentication budget')
            def upgrade(_):
                code='from pathlib import Path;from apps.api.schema import upgrade_scope;upgrade_scope(Path('+repr(str(first))+'),"workspace")'
                result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=30)
                assert result.returncode==0,result.stderr
            with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(upgrade,range(3)))
            assert schema.status_scope(first,'workspace')['status']=='current'
            with psycopg.connect(database) as conn:
                assert conn.execute(sql.SQL('SELECT COUNT(*) FROM {}.schema_migration_log').format(sql.Identifier(workspace_schema(first)))).fetchone()[0]==len(schema.checksums())
            checks.append('three independent processes serialize one tenant upgrade')
            with psycopg.connect(database) as conn:
                conn.execute(sql.SQL('INSERT INTO {}.artifact_integrity VALUES(%s,%s,%s,%s,%s)').format(sql.Identifier(workspace_schema(first))),('fixture','local','0'*64,1,'now'))
                assert conn.execute("SELECT data_type FROM information_schema.columns WHERE table_schema=%s AND table_name='artifact_integrity' AND column_name='size'",(workspace_schema(first),)).fetchone()[0]=='bigint'
            try:schema.upgrade_scope(first,'workspace','20261116_04',downgrade=True)
            except RuntimeError as error:assert 'Populated artifact fingerprints' in str(error)
            else:raise AssertionError('Populated fingerprints must block rollback')
            assert schema.at_head(first,'workspace')
            with psycopg.connect(database) as conn:conn.execute(sql.SQL('DELETE FROM {}.artifact_integrity').format(sql.Identifier(workspace_schema(first))))
            schema.upgrade_scope(first,'workspace','20261116_04',downgrade=True);schema.upgrade_scope(first,'workspace')
            checks.append('typed artifact fingerprints and guarded rollback without legacy backfill')
            original=schema.command.upgrade
            def failing(*args,**kwargs):
                original(*args,**kwargs);raise RuntimeError('injected rollback')
            with patch.object(schema.command,'upgrade',side_effect=failing):
                try:schema.upgrade_scope(second,'workspace')
                except RuntimeError as error:assert str(error)=='injected rollback'
                else:raise AssertionError('Expected rollback')
            with psycopg.connect(database) as conn:assert conn.execute('SELECT 1 FROM information_schema.schemata WHERE schema_name=%s',(workspace_schema(second),)).fetchone() is None
            checks.append('failed transaction rolls back tenant schema, revisions and ledger')
            schema.upgrade_scope(second,'workspace')
            schema.upgrade_scope(first,'workspace','20261115_01',downgrade=True)
            assert schema.at_head(second,'workspace') and not schema.at_head(first,'workspace')
            schema.upgrade_scope(first,'workspace');checks.append('tenant isolation and index rollback/re-upgrade')
            with patch.dict(os.environ,{'DOCUPILOT_ENV':'production'}):
                assert schema.ensure_scope(first,'workspace')['status']=='current'
                schema.upgrade_scope(first,'workspace','20261115_01',downgrade=True)
                try:schema.ensure_scope(first,'workspace')
                except schema.SchemaError:pass
                else:raise AssertionError('Production must refuse implicit upgrade')
            checks.append('production starts only against an explicitly upgraded schema')
        return {'passed':len(checks),'checks':checks}
    finally:
        # Close cached DBAPI pools before dropping only this generated database.
        from apps.api.database import engine
        engine.cache_clear()
        with psycopg.connect(base,autocommit=True) as admin:admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))

if __name__=='__main__':print(json.dumps(run(),indent=2))
