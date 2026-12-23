"""Write immutable data first; activate exactly one D1 pointer via a short-lived R2 capability."""
from storage import Store,PENDING,PROGRESS,ROOT,LIVE,encode,zipdata,note,digest
from select_questions import select
import collections,gzip,json,secrets,time,urllib.request,urllib.error

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a):return None

def request(token=None):
    headers={'Accept':'application/json','User-Agent':'Kigan-assets/1.0'}
    if token:headers.update({'Authorization':'Bearer '+token,'Origin':LIVE})
    path='publish' if token else 'status'
    req=urllib.request.Request(LIVE+'/factory/'+path,headers=headers,method='POST' if token else 'GET')
    for attempt in range(4):
        try:
            with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as f:return json.load(f)
        except urllib.error.HTTPError as ex:
            note('Worker returned HTTP '+str(ex.code))
            if ex.code<500 or attempt==3:raise
        except OSError:
            if attempt==3:raise
        time.sleep(2**attempt)

def prepare(state,meta,blob):
    seen=set(state['positions']); batch=[];refs=collections.defaultdict(list)
    for raw in gzip.decompress(blob).splitlines():
        result=select(json.loads(raw))
        if not result:continue
        q,groups=result
        if q['id'] in seen:continue
        seen.add(q['id'])
        for group in groups:refs[group].append(len(batch))
        batch.append(q)
    v=meta['version']
    groups={k:len(ref) for k,ref in refs.items()}
    state['positions']=sorted(seen)
    state['games'].extend(meta['games'])
    state['scanned']+=meta['end']-meta['cursor']
    state['archives'][meta['key']]=dict(cursor=meta['end'],done=meta['end']==meta['total'])
    n=len(batch)
    if n:state['catalog'].append(dict(version=v,groups=groups,count=n))
    totals=collections.Counter()
    for b in state['catalog']:totals.update(b['groups'])
    assert totals['all']==len(seen)
    catalog=dict(version=v,parent=state['head'],total=len(seen),added=n,scanned=state['scanned'],groups=dict(totals),batches=state['catalog'])
    manifest=dict(version=v,format=1,blockSize=256,count=n,ms=30000,refs=dict(refs),groups=groups)
    note(f"Input {meta['end']}/{meta['total']}, 1s {meta['positions']}, 30s {meta['deep']}, accepted {n}: {groups}")
    return batch,manifest,catalog

def main():
    store=Store()
    pending=json.loads(store.read(PENDING))
    version=pending['version']
    state=store.state()
    status=request()
    live=(status['current'] or {}).get('version','')
    if status['factory']!=1 or live not in (pending['parent'],version):raise ValueError('publication conflict')
    if state.get('last')!=version:
        if state['head']!=pending['parent']:raise ValueError('stale parent')
        prefix=ROOT+version+'/'
        meta=json.loads(store.read(prefix+'meta.json'))
        blob=store.read(prefix+'search.jsonl.gz')
        if meta['version']!=version or meta['parent']!=state['head'] or digest(blob)!=meta['checksum']:raise ValueError('stage mismatch')
        entry=state['archives'].get(meta['key'],{'cursor':0})
        if entry['cursor']!=meta['cursor']:raise ValueError('cursor mismatch')
        batch,manifest,cat=prepare(state,meta,blob)
        root='datasets/'+version+'/'
        if cat['total']:
            if live!=version:
                for i in range(0,len(batch),256):store.put(root+f'blocks/{i//256:06d}.json.gz',zipdata(batch[i:i+256]))
                store.put(root+'manifest.json',encode(manifest))
                store.put(root+'catalog.json',encode(cat))
                token=secrets.token_hex(32)
                grant=dict(hash=digest(token.encode()),version=version,parent=state['head'],until=int(time.time()*1000)+180000)
                store.put(ROOT+'grant.json',encode(grant))
                try:result=request(token)
                finally:store.put(ROOT+'grant.json',b'{}')
                if result['version']!=version:raise ValueError('activation failed')
            status=request()
            if not status['readable'] or status['current']['version']!=version or status['groups']!=cat['groups']:raise ValueError('live verification failed')
            state['head']=version
        state['last']=version
        store.put(PROGRESS,zipdata(state))
    elif live!=state['head']:raise ValueError('checkpoint mismatch')
    store.s.delete_object(Bucket='kigan-teacher-data',Key=PENDING)
    note(f"Verified production: {status}. Checkpoint {state['scanned']} input entries.")
if __name__=='__main__':main()
