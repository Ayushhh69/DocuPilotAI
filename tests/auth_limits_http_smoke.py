"""Synthetic invalid-token attempts against two loopback API instances only."""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import httpx
from release_smoke import wait_ready

def run(base,peer,expect_blocked=False):
    for address in (base,peer):
        if urlparse(address).hostname not in ('127.0.0.1','localhost'):raise ValueError('Use isolated loopback API instances')
        wait_ready(address)
    if not expect_blocked:
        # Avoid intentionally testing across a fixed-minute boundary. Server and
        # database clocks must be synchronized as in the deployment runbook.
        remaining=60-time.time()%60
        if remaining<20:time.sleep(remaining+.3)
    def attempt(index):
        address=base if index%2 else peer
        return httpx.post(address+'/api/v1/auth/verify-email',json={'token':'invalid-synthetic-token-only'},headers={'X-Forwarded-For':f'198.51.100.{index+1}'},timeout=8)
    if expect_blocked:
        response=attempt(0);assert response.status_code==429,response.text
        assert int(response.headers['Retry-After'])>0
        return {'passed':1,'checks':['API restart preserves the shared authentication budget']}
    with ThreadPoolExecutor(max_workers=8) as pool:responses=list(pool.map(attempt,range(20)))
    assert sum(response.status_code==400 for response in responses)==10,[r.status_code for r in responses]
    assert sum(response.status_code==429 for response in responses)==10,[r.status_code for r in responses]
    for response in responses:
        if response.status_code==429:assert 1<=int(response.headers['Retry-After'])<=60
    for address in (base,peer):httpx.get(address+'/api/v1/health/ready',timeout=5).raise_for_status()
    return {'passed':3,'checks':['two API instances admit exactly one shared ten-attempt budget','changing untrusted forwarded headers cannot bypass admission and retry timing is returned','ordinary readiness remains available after authentication throttling']}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--base',default='http://127.0.0.1:18080');parser.add_argument('--peer',default='http://127.0.0.1:18081');parser.add_argument('--expect-blocked',action='store_true');args=parser.parse_args()
    print(json.dumps(run(args.base,args.peer,args.expect_blocked),indent=2))
