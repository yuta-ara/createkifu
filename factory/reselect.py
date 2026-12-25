"""Rebuild training only, from verified search blobs. Never move the engine cursor."""
import os,json,gzip,collections,re
from storage import Store,ROOT,encode,zipdata,note,digest
from quality import select4,RARE
from analyse import normal,shogi,sha
KEY='factory/selection-v2/current.json'
MODES=('general','only_best','heaven_hell','endurance','close_call','avoid_blunder')
def validate(q):
    opts=q['candidates']; lines=q['lines']; metrics=q['quality']
    if len(lines)!=5 or len(opts)!=4 or len(set(m for m,p in opts))!=4:raise ValueError('invalid options')
    if q['best_move']!=opts[0][0] or q['win_rate']!=opts[0][1]:raise ValueError('invalid answer')
    if not all(any(l['pv'][0]==m and l['rate']==p for l in lines) for m,p in opts):raise ValueError('wrong choice rate')
    if metrics['points']!=sum(metrics[k] for k in ('ambiguity','surprise','explanation')) or not 60<=metrics['points']<=100:raise ValueError('quality')
    rates=[round(p,1) for m,p in opts]
    if rates!=sorted(rates,reverse=True) or (rates[-2]<=rates[-1] if 'avoid_blunder' in q['modes'] else rates[0]<=rates[1]):raise ValueError('ambiguous answer')

def rebuild(store,version,force=False):
    state=store.state()
    if not state['head']:raise ValueError('no source')
    old=json.loads(store.read(KEY,b'{}'))
    force=force or old.get('revision')!='2.1'
    active={} if force else old
    prior_ids=set(json.loads(gzip.decompress(store.read('datasets/'+old['version']+'/ids.json.gz')))) if force and old else set()
    seen=set(); reserved=set()
    if active:
        seen=set(json.loads(gzip.decompress(store.read('datasets/'+active['version']+'/ids.json.gz'))))
        if len(seen)!=active['total']:raise ValueError('bad previous index')
    if active:reserved=set(active.get('reserved',[]))
    previous=active.get('source',''); src=state['head']; todo=[]
    while src and src!=previous:
        if not re.fullmatch('kf-[0-9]+-[0-9]+',src) or src in todo:raise ValueError('invalid ancestry')
        todo.append(src)
        src=json.loads(store.read(ROOT+src+'/meta.json'))['parent']
    if src!=previous:raise ValueError('source chain diverged')
    if not todo:
        note('Selection already current: '+previous);return
    rows=[];refs=collections.defaultdict(list);stats=collections.Counter()
    practice={}; practice_version=active.get('practice',version)
    for src in reversed(todo):
        prefix=ROOT+src+'/'
        meta=json.loads(store.read(prefix+'meta.json')); blob=store.read(prefix+'search.jsonl.gz')
        if meta['version']!=src or digest(blob)!=meta['checksum']:raise ValueError('search integrity')
        raw=gzip.decompress(blob).splitlines()
        if len(raw)!=meta['positions']:raise ValueError('incomplete source')
        stats['positions']+=len(raw)
        records=list(map(json.loads,raw))
        predecessors={(r[0],r[1]+1):(r[2],r[3]) for r in records}
        for rec in records:
            if rec[6] is None:continue
            stats['deep']+=1
            found=select4(rec,predecessors.get((rec[0],rec[1])))
            # Report the result of the silver-retreat regression without publishing a board or move.
            if not active and rec[1]<100 and '2P' in rec[2].split()[2].upper():
                k=' '.join(normal(shogi.Board(rec[2])).split()[:3])
                if sha(k.encode())[:24]=='0ba962f21805ced848ce19c6':
                    if found:raise ValueError('obvious silver retreat admitted')
                    note('Silver regression matched; selected='+str(bool(found)))
            if not found:continue
            q,groups=found
            if q['id'] in seen or q['id'] in reserved:continue
            validate(q)
            if not active:
                # Keep one fixed example per mode out of ranked play. Prefer scarce modes first.
                key=next((m for m in ('avoid_blunder','heaven_hell','endurance','close_call','general','only_best') if m in groups and m not in practice),None)
                if key is not None:
                    reserved.add(q['id'])
                    moves=[m for m,p in q['candidates']]
                    offset=int(q['id'][:4],16)%4
                    options=moves[offset:]+moves[:offset]
                    practice[key]=dict(sfen=q['sfen'],options=options,candidates=q['candidates'],
                        accepted=[moves[-1 if key=='avoid_blunder' else 0]],bestMove=moves[0],win_rate=q['win_rate'])
                    continue
            seen.add(q['id'])
            for group in groups:refs[group].append(len(rows))
            stats[q['grade']]+=1
            stats['capture']+=int(q['quality']['capture'])
            stats['retake']+=int(q['quality']['retake'])
            stats['risky_capture']+=int('risky_capture' in q['themes'])
            stats['general_capture']+=int('general' in groups and q['quality']['capture'])
            metrics=q['quality']
            if metrics['exchange']:stats['settled']+=1
            if metrics['hitLast']:stats['hit_last']+=1
            if metrics['direct']:stats['direct']+=1
            if set(q['themes'])&RARE:stats['sacrifice_family']+=1
            for tag in set(q['themes']):
                refs['theme_'+tag].append(len(rows))
            rows.append(q)
        note(f"Read {src}: {len(raw)} positions; cumulative accepted {len(rows)}")
    batches=active.get('batches',[]).copy()
    groups={k:len(v) for k,v in refs.items()}
    if rows:batches.append(dict(version=version,groups=groups,count=len(rows)))
    totals=collections.Counter()
    for batch in batches:totals.update(batch['groups'])
    note('Selection counts: '+str(dict(stats))+'; modes: '+str(dict(totals)))
    if totals['general']<5 or any(not totals[m] for m in MODES):raise ValueError('insufficient mode coverage')
    if not active and not stats['general_capture']:raise ValueError('missing capture answers')
    if sum(x['count'] for x in batches)!=len(seen):raise ValueError('count mismatch')
    if force and old:
        note(f"Compared with {old['version']}: retained={len(seen&prior_ids)}, new={len(seen-prior_ids)}, retired={len(prior_ids-seen)}")
    if force and old.get('revision')=='2.1' and totals['general']<old['groups']['general']//2:raise ValueError('unexpected drop in coverage')
    base='datasets/'+version+'/'
    if store.read(base+'manifest.json'):raise ValueError('immutable version already written')
    if not active:
        if len(practice)!=len(MODES):raise ValueError('missing tutorial')
        practice['mixed']=practice.pop('general')
        store.put(base+'practice.json',encode(practice))
    if len(rows)>36000:raise ValueError('split this full rebuild into multiple batches')
    for i in range(0,len(rows),256):
        obj=zipdata(rows[i:i+256])
        store.put(base+f'blocks/{i//256:06d}.json.gz',obj)
    store.put(base+'manifest.json',encode(dict(format=1,version=version,ms=30000,count=len(rows),blockSize=256,groups=groups,refs=dict(refs))))
    store.put(base+'ids.json.gz',zipdata(sorted(seen)))
    stats.update(active.get('stats',{}))
    cat=dict(version=version,reserved=sorted(reserved),practice=practice_version,source=state['head'],policy=2,revision='2.1',choices=4,total=len(seen),groups=dict(totals),batches=batches,stats=dict(stats))
    if old and old.get('revision')!='2.1' and (totals['general']<50 or len(seen)<100):
        raise ValueError('insufficient coverage after revision')
    store.put(base+'catalog.json',encode(cat))
    if json.loads(store.read(KEY,b'{}'))!=old:raise ValueError('another selection was published')
    store.put(KEY,encode(cat))
    note(f"Activated four-choice catalog {version} for {state['head']}, total {len(seen)}, stats {dict(stats)}")

if __name__=='__main__':
    v='q4-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ['GITHUB_RUN_ATTEMPT']
    store=Store()
    rebuild(store,v,os.getenv('REBUILD')=='true')
