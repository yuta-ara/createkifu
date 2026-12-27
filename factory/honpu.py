"""Build a read-only replay companion from published, checksummed searches."""
import gzip,json,re
from storage import Store,ROOT,digest,encode,note

BASE='factory/honpu-v1/'

def games(blob,meta):
    if digest(blob)!=meta['checksum']:raise ValueError('search checksum')
    rows=gzip.decompress(blob).splitlines()
    if len(rows)!=meta['positions']:raise ValueError('position count')
    grouped={}
    for raw in rows:
        game,ply,sfen,move=json.loads(raw)[:4]
        if not re.fullmatch('[a-f0-9]{64}',game) or sfen.split()[1]!=('b' if ply%2 else 'w'):
            raise ValueError('invalid game or side')
        grouped.setdefault(game,[]).append((ply,move))
    result={}
    for game,entries in grouped.items():
        entries.sort()
        if any(p!=35+i for i,(p,m) in enumerate(entries)):raise ValueError('gap in game')
        result[game]=[m for p,m in entries]
    return result

def build(store):
    head=store.state()['head']
    index=json.loads(store.read(BASE+'index.json',b'{}'))
    src=head
    todo=[]
    while src and src!=index.get('head'):
        if not re.fullmatch(r'kf-\d+-\d+',src) or src in todo:raise ValueError('source chain')
        todo.append(src)
        src=json.loads(store.read(ROOT+src+'/meta.json'))['parent']
    if src!=index.get('head',''):raise ValueError('source changed')
    refs=index.get('refs',{})
    for src in list(reversed(todo))[:150]:
        prefix=ROOT+src+'/'
        meta=json.loads(store.read(prefix+'meta.json'))
        if meta['version']!=src:raise ValueError('source mismatch')
        data=games(store.read(prefix+'search.jsonl.gz'),meta)
        key=BASE+src+'.json'
        body=encode(data)
        old=store.read(key)
        if old is None:store.put(key,body)
        elif old!=body:raise ValueError('different replay already saved')
        for game in data:
            if game in refs:raise ValueError('duplicate game')
            refs[game]=src
        index=dict(head=src,refs=refs)
    if todo:store.put(BASE+'index.json',encode(index))
    note(f"Verified replay index: {len(refs)} games, through {index.get('head')}")
if __name__=='__main__':build(Store())
