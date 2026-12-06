import os
import sqlite3
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from threading import Event,Thread
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry,generate_latest
from prometheus_client.parser import text_string_to_metric_families
from apps.api import processing_metrics as metrics
from apps.api.hardening import install_hardening
from apps.api.schema import ensure_scope

class ProcessingMetricsTests(unittest.TestCase):
    def setUp(self):
        self.environment=patch.dict(os.environ,{'DATABASE_URL':'','METRICS_TOKEN':'','DOCUPILOT_ENV':'development'});self.environment.start()
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        ensure_scope(self.root,'accounts',provision=True)
        self.identifiers=[uuid.uuid4().hex,uuid.uuid4().hex]
        self.now=time.time()
        c=sqlite3.connect(self.root/'accounts.db')
        try:
            with c:
                for identifier in self.identifiers:
                    c.execute('INSERT INTO organizations VALUES(?,?,?,?,?)',(identifier,'PRIVATE-workspace','finance',identifier,self.now))
                    path=self.root/'workspaces'/identifier;ensure_scope(path,'workspace',provision=True)
        finally:c.close()

    def tearDown(self):self.temp.cleanup();self.environment.stop()

    def insert_job(self,workspace,state,created,lease=None):
        c=sqlite3.connect(self.root/'workspaces'/workspace/'docupilot.db')
        try:
            with c:c.execute('INSERT INTO jobs(id,document_id,state,created,lease_until) VALUES(?,?,?,?,?)',(uuid.uuid4().hex,'PRIVATE-document-'+uuid.uuid4().hex,state,created,lease))
        finally:c.close()

    def values(self,monitor):
        registry=CollectorRegistry();registry.register(monitor)
        text=generate_latest(registry).decode()
        return text,[sample for family in text_string_to_metric_families(text) for sample in family.samples]

    def test_read_only_snapshot_aggregates_states_ages_leases_and_local_heartbeat_without_labels(self):
        first,second=self.identifiers
        self.insert_job(first,'queued',self.now-120);self.insert_job(second,'queued',self.now-30)
        self.insert_job(first,'running',self.now-40,self.now-1)
        self.insert_job(second,'running',self.now-20,self.now+180)
        self.insert_job(first,'completed',self.now-200);self.insert_job(first,'failed',self.now-150)
        self.insert_job(second,'PRIVATE-unknown-state',self.now-100)
        heartbeat=self.root/'worker.heartbeat';heartbeat.touch();os.utime(heartbeat,(self.now-20,self.now-20))
        monitor=metrics.ProcessingMetrics(self.root);monitor.refresh_once()
        snapshot=monitor.snapshot;self.assertEqual(snapshot.jobs,{'queued':2,'running':2,'completed':1,'failed':1,'other':1})
        self.assertEqual(snapshot.oldest_queued,self.now-120);self.assertEqual(snapshot.expired_leases,1)
        self.assertEqual(snapshot.fresh_workers,1);self.assertEqual(snapshot.workspaces,2)
        text,samples=self.values(monitor)
        self.assertNotIn('PRIVATE',text)
        for identifier in self.identifiers:self.assertNotIn(identifier,text)
        self.assertTrue(all(not sample.labels or set(sample.labels)=={'state'} for sample in samples))
        # A second collection is observational: it cannot claim jobs or update a lease.
        self.assertEqual(metrics.read_snapshot(self.root,Event()).jobs,snapshot.jobs)

    def test_failed_scan_retains_previous_snapshot_and_does_not_publish_partial_empty_queue(self):
        self.insert_job(self.identifiers[0],'queued',self.now-100)
        monitor=metrics.ProcessingMetrics(self.root);monitor.refresh_once();before=monitor.snapshot
        missing=self.root/'workspaces'/self.identifiers[1]/'docupilot.db';missing.unlink()
        monitor.refresh_once()
        self.assertIs(monitor.snapshot,before);self.assertEqual(monitor.success,0);self.assertEqual(monitor.failures,1)
        self.assertFalse(missing.exists())
        _,samples=self.values(monitor)
        queued=next(sample for sample in samples if sample.name=='docupilot_jobs' and sample.labels=={'state':'queued'})
        self.assertEqual(queued.value,1)
        self.assertEqual(next(sample.value for sample in samples if sample.name=='docupilot_processing_snapshot_success'),0)

    def test_first_scan_failure_exports_unknown_status_without_fabricated_queue_samples(self):
        monitor=metrics.ProcessingMetrics(self.root/'missing');monitor.refresh_once()
        self.assertFalse((self.root/'missing').exists())
        text,samples=self.values(monitor)
        self.assertNotIn('docupilot_jobs',text);self.assertEqual(monitor.failures,1)
        self.assertEqual(next(sample.value for sample in samples if sample.name=='docupilot_processing_snapshot_timestamp_seconds'),0)

    def test_sqlite_reader_cannot_modify_account_or_job_metadata(self):
        with metrics.sqlite_reader(self.root/'accounts.db',Event()) as connection:
            with self.assertRaises(sqlite3.OperationalError):connection.execute('DELETE FROM organizations')
        self.assertEqual(metrics.read_snapshot(self.root,Event()).workspaces,2)

    def test_stale_or_far_future_local_heartbeat_is_not_counted_as_available(self):
        heartbeat=self.root/'worker.heartbeat';heartbeat.touch()
        for timestamp in (self.now-200,self.now+100):
            os.utime(heartbeat,(timestamp,timestamp))
            self.assertEqual(metrics.read_snapshot(self.root,Event()).fresh_workers,0)

    def test_scrapes_are_nonblocking_and_cannot_trigger_parallel_database_scans(self):
        monitor=metrics.ProcessingMetrics(self.root);monitor.refresh_once();before=monitor.snapshot
        entered=Event();release=Event()
        def held(*args):entered.set();release.wait(2);return before
        with patch.object(metrics,'read_snapshot',side_effect=held) as reader:
            thread=Thread(target=monitor.refresh_once);thread.start()
            try:
                self.assertTrue(entered.wait(1));monitor.refresh_once()
                text,_=self.values(monitor)
                self.assertIn('docupilot_processing_snapshot_collecting 1.0',text)
                self.assertEqual(reader.call_count,1)
            finally:release.set();thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_collector_lifecycle_stops_its_sampler_and_metrics_stays_operator_only(self):
        app=FastAPI();app.state.data_root=self.root
        token='synthetic-metrics-token-'+uuid.uuid4().hex
        with patch.dict(os.environ,{'METRICS_TOKEN':token}):install_hardening(app)
        with TestClient(app) as client:
            monitor=app.state.processing_metrics;deadline=time.monotonic()+3
            while monitor.snapshot is None and time.monotonic()<deadline:Event().wait(.01)
            self.assertIsNotNone(monitor.snapshot)
            self.assertEqual(client.get('/internal/metrics').status_code,401)
            response=client.get('/internal/metrics',headers={'Authorization':'Bearer '+token});response.raise_for_status()
            self.assertIn('docupilot_workspaces_observed 2.0',response.text)
            self.assertNotIn('PRIVATE',response.text)
            self.assertNotIn(str(self.root),response.text)
        self.assertFalse(monitor.thread.is_alive())
        with TestClient(app):
            self.assertTrue(monitor.thread.is_alive());self.assertFalse(monitor.stop.is_set())
        self.assertFalse(monitor.thread.is_alive())

    def test_cancellation_publishes_no_partial_sample_or_failure_and_disabled_metrics_starts_no_sampler(self):
        stop=Event();stop.set()
        with self.assertRaises(metrics.CollectionStopped):metrics.read_snapshot(self.root,stop)
        monitor=metrics.ProcessingMetrics(self.root);monitor.stop.set();monitor.refresh_once()
        self.assertIsNone(monitor.snapshot);self.assertEqual(monitor.failures,0)
        app=FastAPI();app.state.data_root=self.root;install_hardening(app)
        self.assertFalse(hasattr(app.state,'processing_metrics'))
