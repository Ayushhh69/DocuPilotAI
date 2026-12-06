"""Bounded multi-customer and outage checks for compose.release-check.yaml only."""
import argparse
import json
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx
import pymupdf
from release_smoke import wait_ready

BASE='http://127.0.0.1:18080'
COMPOSE=['docker','compose','-p','docupilot-combined-check','-f',str(Path(__file__).resolve().parents[1]/'compose.release-check.yaml')]

def invoice(number):
    pdf=pymupdf.open();page=pdf.new_page()
    page.insert_text((60,60),f'Supplier: Combined Supplies\nInvoice No: {number}\nDate: 15-11-2026\nSubtotal: 1000.00\nTotal Tax: 180.00\nGrand Total: 1180.00')
    content=pdf.tobytes();pdf.close();return content

def account():
    client=httpx.Client(base_url=BASE,timeout=20)
    email='combined-'+uuid.uuid4().hex+'@example.invalid'
    client.post('/api/v1/auth/signup',json={'email':email,'password':uuid.uuid4().hex}).raise_for_status()
    return client,email

def settled(client,identifiers,deadline):
    while True:
        response=client.get('/api/v1/documents');response.raise_for_status()
        rows={d['id']:d for d in response.json() if d['id'] in identifiers}
        if len(rows)==len(identifiers) and all(d['status'] not in ('queued','processing') for d in rows.values()):return rows
        if time.monotonic()>deadline:raise RuntimeError('Combined stack processing deadline exceeded')
        time.sleep(.3)

def compose(*arguments):subprocess.run(COMPOSE+list(arguments),check=True,capture_output=True,text=True)

def run(disruption):
    clients=[];checks=[]
    try:
        wait_ready(BASE)
        for _ in range(4):clients.append(account()[0])
        start=time.monotonic()
        def submit(pair):
            tenant,index=pair;request_start=time.monotonic()
            response=clients[tenant].post('/api/v1/documents',files={'file':(f'load-{index}.pdf',invoice(f'LOAD-{tenant}-{index}'),'application/pdf')})
            response.raise_for_status()
            return tenant,response.json()['id'],time.monotonic()-request_start
        with ThreadPoolExecutor(max_workers=8) as pool:uploaded=list(pool.map(submit,[(t,i) for t in range(4) for i in range(5)]))
        deadline=time.monotonic()+120
        for tenant,client in enumerate(clients):
            identifiers=[doc_id for owner,doc_id,_ in uploaded if owner==tenant]
            rows=settled(client,identifiers,deadline)
            assert all(d['status']=='review_required' for d in rows.values()),[d.get('error') for d in rows.values()]
            assert all(d['result']['fields']['invoice_total']['value']=='1180.00' for d in rows.values())
            events=client.get('/api/v1/audit').json()
            for identifier in identifiers:assert sum(e['action']=='extraction.completed' and e['document_id']==identifier for e in events)==1
            foreign=next(doc_id for owner,doc_id,_ in uploaded if owner!=tenant)
            assert client.get('/api/v1/documents/'+foreign+'/original').status_code==404
        elapsed=time.monotonic()-start
        checks.extend(['20 native invoices across four customer workspaces','one completion event per document with two workers','cross-customer original access denied'])
        viewer,email=account();clients.append(viewer)
        token=clients[0].post('/api/v1/organization/invitations',json={'email':email,'role':'viewer'}).json()['token']
        viewer.post('/api/v1/auth/accept-invitation',json={'token':token}).raise_for_status()
        workspace=clients[0].get('/api/v1/auth/me').json()['workspace_id']
        viewer.post('/api/v1/auth/switch',json={'workspace_id':workspace}).raise_for_status()
        assert viewer.get('/api/v1/documents').status_code==200
        assert viewer.post('/api/v1/documents',files={'file':('blocked.pdf',invoice('BLOCKED'),'application/pdf')}).status_code==403
        assert viewer.post('/api/v1/exports',json={'ids':[uploaded[0][1]]}).status_code==403
        checks.append('viewer reads shared data but cannot upload or export')
        created=clients[0].post('/api/v1/auth/workspaces',json={'name':'Stale-tab guard check'});created.raise_for_status()
        clients[0].post('/api/v1/auth/switch',json={'workspace_id':created.json()['workspace_id']}).raise_for_status()
        try:
            blocked=clients[0].post('/api/v1/documents',headers={'X-Workspace-ID':workspace},files={'file':('stale.pdf',invoice('STALE-001'),'application/pdf')})
            assert blocked.status_code==409 and blocked.json()['code']=='workspace_changed'
            assert clients[0].get('/api/v1/usage').json()['pages_uploaded']==0
            checks.append('stale tab cannot upload into a newly selected workspace')
        finally:clients[0].post('/api/v1/auth/switch',json={'workspace_id':workspace}).raise_for_status()
        if disruption:
            compose('stop','worker-a','worker-b')
            try:
                response=clients[0].get('/api/v1/health/ready')
                assert response.status_code==503 and not response.json()['checks']['worker']
                queued=clients[0].post('/api/v1/documents',files={'file':('outage.pdf',invoice('OUTAGE-001'),'application/pdf')})
                queued.raise_for_status();identifier=queued.json()['id']
                assert queued.json()['status']=='queued'
                compose('start','worker-b')
                rows=settled(clients[0],[identifier],time.monotonic()+45)
                assert rows[identifier]['status']=='review_required'
                checks.append('queued upload survives full worker outage and recovers with one worker')
            finally:compose('start','worker-a','worker-b')
        assert clients[0].get('/api/v1/health/ready').status_code==200
        times=sorted(t for _,_,t in uploaded)
        return {'checks':checks,'native_documents':20,'workspaces':4,'elapsed_seconds':round(elapsed,2),'upload_p95_seconds':round(times[18],3),'capacity_claim':False}
    finally:
        for client in clients:client.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--disruption',action='store_true',help='Stop/restart only the named disposable integration workers');args=parser.parse_args()
    print(json.dumps(run(args.disruption),indent=2))
