"""R2 state for bounded, serial builds. Never grant the engine any cloud credentials."""
import gzip, json, os, time, hashlib, subprocess, datetime
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

BUCKET='kigan-teacher-data'
ROOT='factory/v1/'
PENDING=ROOT+'ready.json'
PROGRESS=ROOT+'state.gz'
LIVE='https://kigan-battle.businesswar-play-7f2.workers.dev'
def encode(x):return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def zipdata(x):return gzip.compress(encode(x),compresslevel=5,mtime=0)
def digest(data):return hashlib.sha256(data).hexdigest()
def note(s):
    print(s,flush=True)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f: print(s,file=f)

class Store:
    def __init__(self):
        self.s=boto3.client('s3',region_name='auto',endpoint_url='https://'+os.environ['ACCOUNT']+'.r2.cloudflarestorage.com',
            config=Config(retries={'max_attempts':5,'mode':'standard'},request_checksum_calculation='when_required',response_checksum_validation='when_required'))
        self.size=self.count=0
        for page in self.s.get_paginator('list_objects_v2').paginate(Bucket=BUCKET):
            for obj in page.get('Contents',[]):
                self.count+=1;self.size+=obj['Size']
        self.puts=0
        note(f'R2 before step: {self.size} bytes, {self.count} objects')
        self.guard(0)
        # Reserve before the first write; serialized workflow, UTC calendar months.
        # Includes a full step allowance even on failures and bounded S3 retries.
        self.ledger=ROOT+'write-budget/'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m')
        self.reserved=int(self.read(self.ledger,b'0'))
        if self.reserved+1024>800000:raise RuntimeError('monthly factory write budget exhausted')
    def guard(self,n):
        # Conservative cap on entire target bucket and build operations, not a billing meter.
        if self.size+n>=8_000_000_000 or self.count>=70000 or self.puts>=160:
            raise RuntimeError('storage safety stop')
    def read(self,key,default=None):
        try:return self.s.get_object(Bucket=BUCKET,Key=key)['Body'].read()
        except ClientError as e:
            if e.response['Error']['Code'] not in ['NoSuchKey','404']:raise
            return default
    def put(self,key,data):
        self.guard(len(data))
        if not self.puts:
            self.s.put_object(Bucket=BUCKET,Key=self.ledger,Body=str(self.reserved+1024).encode())
        self.s.put_object(Bucket=BUCKET,Key=key,Body=data)
        self.size+=len(data); self.puts+=1;self.count+=1
        if self.read(key)!=data:raise IOError('R2 verification failed: '+key)
    def state(self):
        data=self.read(PROGRESS)
        return json.loads(gzip.decompress(data)) if data else dict(head='',archives={},games=[],positions=[],catalog=[],scanned=0)

def output(value):
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:print('stage='+value,file=f)

def discover():
    store=Store()
    if store.read(PENDING):
        note('Retry pending publication before consuming more input')
        output('publish');return
    state=store.state()
    releases=json.loads(subprocess.check_output(['gh','api','--paginate','--slurp','repos/yuta-ara/createkifu/releases']))
    for page in releases:
        for rel in page:
            if rel['draft'] or rel['prerelease']:continue
            for asset in rel['assets']:
                if asset['state']!='uploaded' or not asset['name'].lower().endswith('.zip'):continue
                key=asset.get('digest') or str(asset['id'])
                entry=state['archives'].get(key,dict(cursor=0))
                if entry.get('done'):continue
                url=asset['browser_download_url']
                if not url.startswith('https://github.com/yuta-ara/createkifu/releases/download/'):raise ValueError('bad asset')
                subprocess.run(['curl','-fsSL','--retry','3','--max-filesize','2147483647',url,'-o','input.zip'],check=True)
                with open('input.zip','rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
                if key.startswith('sha256:') and key!='sha256:'+actual:raise ValueError('zip digest mismatch')
                task=dict(key=key,asset=asset['id'],digest=actual,first=not state['head'],cursor=entry['cursor'],parent=state['head'],seen=state['games'])
                Path('task.json').write_bytes(encode(task))
                output('build');return
    note('All published ZIPs processed. No engine jobs.')
    output('idle')

def stage():
    store=Store()
    meta=json.loads(Path('combined/meta.json').read_text())
    if store.state()['head']!=meta['parent'] or store.read(PENDING):raise ValueError('stale batch')
    key='kf-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ['GITHUB_RUN_ATTEMPT']
    blobs=[];positions=deep=0
    for i in range(20):
        jobs=json.loads(Path(f'combined/{i}.json').read_text())
        raw=Path(f'combined/trial-{i}.jsonl.gz').read_bytes()
        rows=[json.loads(l) for l in gzip.decompress(raw).splitlines()]
        if [r[:5] for r in rows]!=jobs:raise ValueError('incomplete shard')
        positions+=len(rows);deep+=sum(r[6] is not None for r in rows)
        blobs.append(raw)
    if positions!=meta['positions']:raise ValueError('incomplete batch')
    blob=b''.join(blobs)
    meta.update(version=key,checksum=digest(blob),deep=deep,engine=Path('combined/SHA256SUMS').read_text())
    store.put(ROOT+key+'/search.jsonl.gz',blob)
    store.put(ROOT+key+'/meta.json',encode(meta))
    store.put(PENDING,encode(dict(version=key,parent=meta['parent'])))
    note(f"Staged {key}: {positions} positions at 1s, {deep} candidates at 30s. {meta['end']}/{meta['total']} input entries.")
if __name__=='__main__':
    import sys
    {'discover':discover,'stage':stage}[sys.argv[1]]()
