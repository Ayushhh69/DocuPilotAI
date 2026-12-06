import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from apps.api import schema,auth_limits as limits
from apps.api.database import connect_accounts
from apps.api.auth import install_auth

class AuthLimitTests(unittest.TestCase):
    def setUp(self):
        self.environment=patch.dict(os.environ,{'DOCUPILOT_ENV':'development','DOCUPILOT_SCHEMA_MODE':'auto','OBJECT_STORAGE':'local'});self.environment.start()
        os.environ.pop('DATABASE_URL',None)
        self.temporary=tempfile.TemporaryDirectory();self.root=Path(self.temporary.name)
        schema.upgrade_scope(self.root,'accounts')
        self.connect=lambda:connect_accounts(self.root)

    def tearDown(self):self.temporary.cleanup();self.environment.stop()

    def app(self):
        app=FastAPI();install_auth(app,self.root,lambda path:schema.ensure_scope(path,'workspace',provision=True));return app

    def test_shared_counters_denial_expiry_privacy_and_atomic_budgets(self):
        rules=[limits.Rule('login','203.0.113.9',2),limits.Rule('all','203.0.113.9',8)]
        with patch.object(limits,'database_time',return_value=110):
            self.assertTrue(limits.consume(self.connect,rules).allowed)
            self.assertTrue(limits.consume(self.connect,rules).allowed)
            denied=limits.consume(self.connect,rules);self.assertFalse(denied.allowed);self.assertEqual(denied.retry_after,10)
            # Reopening a connection does not reset the budget; denied sets do not partially charge.
            self.assertFalse(limits.consume(lambda:connect_accounts(self.root),rules).allowed)
        conn=self.connect()
        try:
            rows=conn.execute('SELECT * FROM auth_rate_limits').fetchall()
            self.assertEqual(sorted(row['hits'] for row in rows),[2,2])
            self.assertNotIn('203.0.113.9',str([dict(row) for row in rows]))
        finally:conn.close()
        with patch.object(limits,'database_time',return_value=120):self.assertTrue(limits.consume(self.connect,rules).allowed)

    def test_capacity_is_bounded_and_expired_entries_are_reclaimed(self):
        with patch.object(limits,'MAX_BUCKETS',2),patch.object(limits,'database_time',return_value=110):
            for identity in ('a','b'):limits.consume(self.connect,[limits.Rule('login',identity,1)])
            with self.assertRaises(limits.LimitsUnavailable):limits.consume(self.connect,[limits.Rule('login','c',1)])
        with patch.object(limits,'MAX_BUCKETS',2),patch.object(limits,'database_time',return_value=120):
            self.assertTrue(limits.consume(self.connect,[limits.Rule('login','c',1)]).allowed)

    def test_write_failure_rolls_back_every_counter(self):
        rules=[limits.Rule('login','first',10),limits.Rule('login','second',10)]
        conn=self.connect()
        try:
            conn.execute(f"CREATE TRIGGER fail_limiter BEFORE INSERT ON auth_rate_limits WHEN NEW.bucket_key='{limits.bucket_key(rules[1])}' BEGIN SELECT RAISE(ABORT,'injected failure'); END");conn.commit()
        finally:conn.close()
        with self.assertRaises(limits.LimitsUnavailable):limits.consume(self.connect,rules)
        conn=self.connect()
        try:self.assertEqual(conn.execute('SELECT COUNT(*) FROM auth_rate_limits').fetchone()[0],0)
        finally:conn.close()

    def test_concurrent_independent_processes_cannot_exceed_one_budget(self):
        code="""import json,sys
from pathlib import Path
from unittest.mock import patch
from apps.api.database import connect_accounts
from apps.api import auth_limits as limits
with patch.object(limits,'database_time',return_value=110):
 print(json.dumps([limits.consume(lambda:connect_accounts(Path(sys.argv[1])),[limits.Rule('parallel','same',5)]).allowed for _ in range(4)]))
"""
        def run(_):
            result=subprocess.run([sys.executable,'-c',code,str(self.root)],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr);return json.loads(result.stdout)
        with ThreadPoolExecutor(max_workers=3) as pool:admitted=sum(sum(values) for values in pool.map(run,range(3)))
        self.assertEqual(admitted,5)

    def test_two_app_instances_restart_and_forwarded_header_cannot_reset_ip_limit(self):
        with patch.object(limits,'database_time',return_value=110),TestClient(self.app(),client=('203.0.113.10',1)) as first,TestClient(self.app(),client=('203.0.113.10',2)) as second:
            for index in range(10):self.assertEqual((first if index%2 else second).post('/api/v1/auth/verify-email',json={'token':'invalid-token-for-checks'}).status_code,400)
            denied=second.post('/api/v1/auth/verify-email',json={'token':'invalid-token-for-checks'},headers={'X-Forwarded-For':'198.51.100.25'})
            self.assertEqual(denied.status_code,429);self.assertEqual(denied.headers['Retry-After'],'10')
            with TestClient(self.app(),client=('203.0.113.10',3)) as restarted:self.assertEqual(restarted.post('/api/v1/auth/verify-email',json={'token':'invalid-token-for-checks'}).status_code,429)

    def test_identifier_limit_follows_email_across_ips_without_enumerating_accounts(self):
        with patch.object(limits,'database_time',return_value=110):
            app=self.app()
            for index in range(11):
                with TestClient(app,client=(f'203.0.113.{index+1}',1)) as client:
                    response=client.post('/api/v1/auth/login',json={'email':'Unknown@Example.invalid','password':'incorrect-password'})
                    self.assertEqual(response.status_code,401 if index<10 else 429,response.text)
            with TestClient(app,client=('198.51.100.9',1)) as client:
                self.assertEqual(client.post('/api/v1/auth/login',json={'email':'unknown@example.invalid','password':'incorrect-password'}).status_code,429)
                self.assertEqual(client.post('/api/v1/auth/login',json={'email':'different@example.invalid','password':'incorrect-password'}).status_code,401)

    def test_missing_storage_fails_closed_with_retry_header(self):
        with TestClient(self.app()) as client,patch('apps.api.auth.consume',side_effect=limits.LimitsUnavailable('Protection unavailable')):
            response=client.post('/api/v1/auth/login',json={'email':'person@example.invalid','password':'incorrect-password'})
            self.assertEqual(response.status_code,503);self.assertEqual(response.headers['Retry-After'],'3')

    def test_backwards_database_clock_does_not_reopen_budget(self):
        rule=[limits.Rule('login','clock',1)]
        with patch.object(limits,'database_time',return_value=110):limits.consume(self.connect,rule)
        with patch.object(limits,'database_time',return_value=90):self.assertFalse(limits.consume(self.connect,rule).allowed)

if __name__=='__main__':unittest.main()
