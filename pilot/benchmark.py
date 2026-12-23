"""Fixed sample, independent cold USI processes. Run only on the pilot corpus."""
import random,sys,json,gzip,time,collections,re,os
from pathlib import Path
from analyze import Engine,valid_pv,shogi,classify
BUDGETS={500:10,1000:10,2000:10,3000:10,5000:10,10000:10,30000:3,60000:3}
def prepare():
    rng=random.Random(20261224)
    rows={}
    n=0
    for f in sorted(Path('raw').glob('raw-*.jsonl.gz')):
        for line in gzip.open(f,'rt'):
            r=json.loads(line);n+=1
            b=shogi.Board(r['sfen'])
            if b.is_check() or len(list(b.legal_moves))<5:continue
            rows.setdefault(tuple(r['sfen'].split()[:3]),r)
    assert n==7089,n
    pool=list(rows.values());rng.shuffle(pool)
    chosen=[]
    def take(group,num,test):
        matches=[r for r in pool if test(r)][:num]
        print(group,len(matches))
        for r in matches:
            pool.remove(r)
            chosen.append(dict(id=len(chosen),group=group,**{k:r[k] for k in ('game_id','source_id','ply','sfen','played_move','previous','pilot_tags')}))
    def tactical(r):
        if not r['candidates']:return False
        pv=r['candidates'][0]['pv']
        if len(pv)<2:return False
        b=shogi.Board(r['sfen']);m=shogi.Move.from_usi(pv[0])
        quiet=not b.piece_at(m.to_square)
        b.push(m)
        return (quiet and shogi.Move.from_usi(pv[1]).to_square==m.to_square) or b.is_check()
    def edge(r):
        c=r['candidates']
        return len(c)>=4 and all(x['score_type']=='cp' for x in c[:4]) and -800<=c[0]['score']<=1200 and abs(c[0]['score']-c[1]['score']-200)<=30
    for lo,hi,num in [(35,59,15),(60,89,15),(90,9999,20)]:
        take(str(lo)+'+',num,lambda r:lo<=r['ply']<=hi)
    take('quiet',15,lambda r:'quiet_vs_capture' in r['pilot_tags'])
    take('pro',10,lambda r:'pro_vs_best' in r['pilot_tags'])
    take('edge',10,edge)
    take('tactical',15,tactical)
    take('reserve',100-len(chosen),lambda r:True)
    assert len(chosen)==100
    Path('sample.json').write_text(json.dumps(chosen))
    print('games',len(set(r['game_id'] for r in chosen)))
class Trial(Engine):
    def until(self,prefix,seconds):
        lines=super().until(prefix,seconds)
        if prefix=='bestmove':
            self.best=lines[-1].split()[1]
            self.stats={}
            for l in lines:
                if l.startswith('info '):
                    for key,v in re.findall(r'\b(nodes|nps|time|depth) (\d+)',l):
                        self.stats[key]=max(self.stats.get(key,0),int(v))
        return lines
def run(shard):
    rows=json.loads(Path('sample.json').read_text())
    jobs=[(r,ms,i) for r in rows for ms,n in BUDGETS.items() for i in range(n) if (r['id']+i*7+list(BUDGETS).index(ms)*3)%20==shard]
    random.Random(777+shard).shuffle(jobs)
    assert len(jobs)==330
    start=time.monotonic()
    with gzip.open(f'trial-{shard}.jsonl.gz','wt') as out:
        for j,(r,ms,i) in enumerate(jobs):
            b=shogi.Board(r['sfen'])
            e=Trial('engine/yaneuraou')
            try:
                e.send('usinewgame')
                t=time.monotonic()
                c=e.search(b,ms)
                elapsed=round((time.monotonic()-t)*1000)
                best=e.best if e.best not in ("resign","win","none","0000") and valid_pv(b,[e.best]) else None
                out.write(json.dumps(dict(id=r['id'],ms=ms,rep=i,shard=shard,best=best,actual_ms=elapsed,stats=e.stats,c=c,engine=e.name,screen=bool(classify(b,c,None,r["previous"])[1]) if c else None))+'\n')
            finally:e.close()
            if j%20==0:print('progress',j+1,'of 330',round(time.monotonic()-start),flush=True)
if __name__=='__main__':
    if sys.argv[1]=='prepare':prepare()
    else:run(int(sys.argv[1]))
