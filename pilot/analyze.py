"""Pilot: legal standard KIF/CSA games, all positions from ply 35.
Raw candidate scores are root-side USI values; mate scores stay separate.
The candidate count is a preliminary screening metric, not the final quality spec.
"""
import argparse, collections, gzip, hashlib, json, pathlib, queue, re, subprocess, threading, time, zipfile
import shogi
import shogi.KIF
import shogi.CSA
P=pathlib.Path
START=shogi.Board().sfen()
def dump(path,obj):
    P(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
def decode(raw):
    for enc in ('utf-8-sig','cp932','euc_jp','utf-16'):
        try: return raw.decode(enc)
        except UnicodeError: pass
    raise ValueError('encoding')
def prepare(a):
    out=P(a.out); out.mkdir(parents=True,exist_ok=True)
    rejected=[]; accepted=[]; seen=set()
    with zipfile.ZipFile(a.zip) as z:
        entries=[]
        for n in z.namelist():
            if n.endswith('/'): continue
            base=P(n).stem
            ids=re.findall(r'(?<!\d)1\d{4}(?!\d)',base)
            if ids and P(n).suffix.lower() in ('.kif','.kifu','.csa','.txt','.ki2'):
                entries.append((int(ids[0]),n))
        entries.sort()
        if len(entries)<100:
            raise ValueError(f'Only {len(entries)} files matching 10000-19999; sample paths={z.namelist()[:30]}')
        # Exactly 100 source files. Rejections are counted; no replacements.
        for idx,n in entries[:100]:
            try:
                raw=z.read(n); s=decode(raw)
                if P(n).suffix.lower()=='.ki2':
                    s=re.split(r'^\s*変化[：:]',s,maxsplit=1,flags=re.M)[0]
                    if re.search(r'^\s*手合割[：:]\s*(?!平手)[^\r\n]+',s,re.M) and not re.search(r'^\s*手合割[：:]\s*平手',s,re.M):
                        raise ValueError('handicap')
                    res=subprocess.run(['node',str(P(__file__).with_name('parse_ki2.mjs'))],input=s,text=True,capture_output=True,timeout=15)
                    if res.returncode:raise ValueError('ki2_parse: '+res.stderr[-180:])
                    game=json.loads(res.stdout)
                    expected=len(re.findall(r'[▲△▽☗☖]\s*(?:[１２３４５６７８９1-9]|同)',s))
                elif s.lstrip().startswith(('V2.','N+','PI','P1')) or P(n).suffix.lower()=='.csa':
                    game=shogi.CSA.Parser.parse_str(s)[0]
                    expected=len(re.findall(r'^[+-]\d{4}[A-Z]{2}',s,re.M))
                else:
                    # Discard variation sections, not the main line.
                    s=re.split(r'^\s*変化[：:]',s,maxsplit=1,flags=re.M)[0]
                    game=shogi.KIF.Parser.parse_str(s)[0]
                    numbered=re.findall(r'^\s*(\d+)\s+([^\r\n]+)',s,re.M)
                    endings=('投了','中断','千日手','持将棋','詰み','切れ負け','反則','入玉勝ち','不戦','時間切れ')
                    expected=sum(not v.lstrip().startswith(endings) for _,v in numbered)
                b=shogi.Board(game['sfen'])
                if b.sfen()!=START: raise ValueError('nonstandard_start')
                moves=game['moves']
                if not expected or expected!=len(moves): raise ValueError(f'parse_count_{expected}_vs_{len(moves)}')
                for i,m in enumerate(moves,1):
                    if shogi.Move.from_usi(m) not in b.legal_moves: raise ValueError(f'illegal_move_{i}')
                    b.push_usi(m)
                k=hashlib.sha256(' '.join(moves).encode()).hexdigest()
                if k in seen: raise ValueError('duplicate_game')
                seen.add(k)
                accepted.append({'id':idx,'source':n,'hash':k,'moves':moves})
            except Exception as e:
                rejected.append({'id':idx,'source':n,'reason':str(e)[:200]})
        dump(out/'manifest.json',{'zip_sha256':hashlib.sha256(P(a.zip).read_bytes()).hexdigest(),'matched':len(entries),'selected':100,'accepted':len(accepted),'rejected':rejected,'source_files':[n for _,n in entries[:100]],'planned_positions':sum(max(0,len(g['moves'])-34) for g in accepted)})
    for i in range(20): dump(out/f'{i}.json',accepted[i::20])
    print((out/'manifest.json').read_text()[:6000])
    if not accepted: raise SystemExit('No legally replayable games')
class Engine:
    def __init__(self,path):
        path=P(path).resolve()
        self.proc=subprocess.Popen([str(path)],cwd=path.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None,text=True,bufsize=1,encoding='utf8',errors='replace')
        self.q=queue.Queue()
        def reader():
            for l in self.proc.stdout: self.q.put(l.strip())
            self.q.put(None)
        threading.Thread(target=reader,daemon=True).start()
        self.send('usi')
        lines=self.until('usiok',60)
        self.name=next((l[8:] for l in lines if l.startswith('id name ')),'unknown')
        self.opts={l.split(' type ',1)[0][12:] for l in lines if l.startswith('option name ') and ' type ' in l}
        for k,v in [('Threads',1),('USI_Hash',128),('Hash',128),('MultiPV',5),('OwnBook','false'),('BookFile','no_book'),('EvalDir','eval'),('FV_SCALE',24),('USI_Ponder','false'),('NetworkDelay',0),('NetworkDelay2',0),('MinimumThinkingTime',0)]:
            if k in self.opts:self.set(k,v)
        if 'MultiPV' not in self.opts: raise RuntimeError('MultiPV unsupported')
        self.send('isready')
        ready=self.until('readyok',120)
        if any(re.search(r'(failed|error|not found).*(eval|nn\.bin)|(eval|nn\.bin).*(failed|error|not found)',l,re.I) for l in ready): raise RuntimeError('eval load error')
        print('engine:',self.name,flush=True)
    def send(self,s):
        self.proc.stdin.write(s+'\n'); self.proc.stdin.flush()
    def set(self,k,v): self.send(f'setoption name {k} value {v}')
    def until(self,prefix,seconds):
        end=time.monotonic()+seconds; out=[]
        while True:
            l=self.q.get(timeout=max(.001,end-time.monotonic()))
            if l is None: raise RuntimeError('engine exited')
            out.append(l)
            if l.startswith(prefix):return out
    def search(self,b,ms,multipv=5,move=None):
        self.set('MultiPV',multipv)
        self.send('position sfen '+b.sfen())
        self.send(f'go movetime {ms}'+(' searchmoves '+move if move else ''))
        lines=self.until('bestmove',max(30,ms/1000+20))
        # Last complete depth with exact scores, never mix depths.
        depths={}
        for l in lines:
            if not l.startswith('info ') or ' pv ' not in l or ' score ' not in l: continue
            tokens=l.split(); pv=tokens[tokens.index('pv')+1:]
            if not pv or 'lowerbound' in tokens or 'upperbound' in tokens: continue
            try:
                i=tokens.index('score'); typ=tokens[i+1]; score=tokens[i+2]
                if typ not in ('cp','mate'):continue
                score=int(score) if re.fullmatch(r'[+-]?\d+',score) else score
                d=int(tokens[tokens.index('depth')+1])
                rank=int(tokens[tokens.index('multipv')+1]) if 'multipv' in tokens else 1
                depths.setdefault(d,{})[rank]={'rank':rank,'move':pv[0],'score_type':typ,'score':score,'pv':pv,'depth':d}
            except (ValueError,IndexError):continue
        want=min(multipv,len(list(b.legal_moves)))
        if move:want=1
        best=lines[-1].split()[1]
        for depth in sorted(depths,reverse=True):
            rr=depths[depth]
            if not all(i in rr for i in range(1,want+1)):continue
            result=[rr[i] for i in range(1,want+1)]
            if result[0]['move']!=best or len({r['move'] for r in result})!=len(result):continue
            if all(valid_pv(b,r['pv']) for r in result): return result
        return []
    def close(self):
        try: self.send('quit'); self.proc.wait(timeout=5)
        except Exception: self.proc.kill()
def valid_pv(b,pv):
    x=shogi.Board(b.sfen())
    for m in pv:
        try:
            if shogi.Move.from_usi(m) not in x.legal_moves:return False
            x.push_usi(m)
        except ValueError:return False
    return True
def feature(b,m,prev):
    move=shogi.Move.from_usi(m)
    capture=b.piece_at(move.to_square) is not None
    piece=b.piece_at(move.from_square).piece_type if move.from_square is not None else move.drop_piece_type
    x=shogi.Board(b.sfen()); x.push(move)
    return {'capture':capture,'recapture':bool(capture and prev and prev['capture'] and prev['to']==move.to_square),'check':x.is_check(),'piece':piece,'king':piece==shogi.KING}
def classify(b,rr,played,prev):
    if len(rr)<4:return [],[]
    if any(r['score_type']!='cp' or not isinstance(r['score'],int) or len(r['pv'])<2 for r in rr[:4]):return [],[]
    if b.is_check():return [],[]
    a,c=rr[:2]; gap=a['score']-c['score']
    f=feature(b,a['move'],prev); g=feature(b,c['move'],prev)
    base=(-800<=a['score']<=1200 and 200<=gap<=1000)
    if not base:return [],[]
    tags=['base_gap']
    if 250<=gap<=800:tags.append('old_gap')
    if not f['capture'] and g['capture']:tags.append('quiet_vs_capture')
    if f['king']!=g['king']:tags.append('king_vs_nonking')
    if not f['check'] and g['check']:tags.append('quiet_vs_check')
    if played and played['score_type']=='cp' and played['move']!=a['move'] and 250<=a['score']-played['score']<=1200:tags.append('pro_vs_best')
    # Preliminary narrow proxy, not the final T01-T12 scoring.
    screened=(not f['capture'] and not f['recapture'] and len({feature(b,r['move'],prev)['piece'] for r in rr[:4]})>1)
    return tags, ['screened'] if screened else []
def analyze(a):
    out=P(a.out);out.mkdir(parents=True,exist_ok=True)
    games=json.loads(P(a.input).read_text()); counts=collections.Counter(); start=time.monotonic()
    e=Engine(a.engine); counts['games']=len(games)
    try:
        with gzip.open(out/f'raw-{a.shard}.jsonl.gz','wt',encoding='utf8') as raw,gzip.open(out/f'candidates-{a.shard}.jsonl.gz','wt',encoding='utf8') as cand:
            for game in games:
                b=shogi.Board(); prev=None
                e.send('usinewgame')
                for ply,m in enumerate(game['moves'],1):
                    if ply>=35:
                        counts['positions']+=1
                        rr=e.search(b,a.ms)
                        played=next((r for r in rr if r['move']==m),None)
                        if rr and played is None:
                            special=e.search(b,a.ms,1,m)
                            played=special[0] if special and special[0]['move']==m else None
                            counts['played_extra_search']+=1
                        row={'game_id':game['hash'],'source_id':game['id'],'ply':ply,'sfen':b.sfen(),'side_to_move':'black' if b.turn==shogi.BLACK else 'white','played_move':m,'played':played,'previous':prev,'candidates':rr,'score_perspective':'root_side','engine':e.name,'movetime_ms':a.ms,'status':'ok' if rr else 'no_complete_pv'}
                        tags,screened=classify(b,rr,played,prev)
                        row['pilot_tags']=tags+screened
                        raw.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                        counts['usable' if rr else 'no_complete_pv']+=1
                        if played:counts['played_with_eval']+=1
                        if rr:counts['pv_total_plies']+=sum(len(r['pv']) for r in rr);counts['pv_count']+=len(rr);counts['pv_max']=max(counts['pv_max'],max(len(r['pv']) for r in rr))
                        for t in tags+screened:counts[t]+=1
                        if screened:cand.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                    mv=shogi.Move.from_usi(m);prev={'move':m,'to':mv.to_square,'capture':b.piece_at(mv.to_square) is not None}
                    b.push_usi(m)
                print(f"game {game['id']}: positions so far {counts['positions']}",flush=True)
    finally:
        e.close()
        dump(out/f'stats-{a.shard}.json',{'shard':a.shard,'counts':dict(counts),'elapsed_seconds':round(time.monotonic()-start,1)})
    if counts['positions'] and not counts['usable']:raise SystemExit('No usable engine output')
def summarize(a):
    root=P(a.input); manifest=json.loads((root/'manifest.json').read_text())
    stats=[json.loads(p.read_text()) for p in sorted(root.glob('stats-*.json'))]
    if len(stats)!=20:raise ValueError(f'Expected 20 shard stats: {len(stats)}')
    counts=collections.Counter()
    for s in stats:
        for k,v in s['counts'].items():
            if k=='pv_max':counts[k]=max(counts[k],v)
            else:counts[k]+=v
    if counts['positions']!=manifest['planned_positions'] or counts['games']!=manifest['accepted']:raise ValueError('Incomplete run')
    uniq=set()
    for f in root.glob('candidates-*.jsonl.gz'):
        with gzip.open(f,'rt',encoding='utf8') as fp:
            for l in fp:
                r=json.loads(l); uniq.add(' '.join(r['sfen'].split()[:3]))
    result={'manifest':manifest,'counts':dict(counts),'unique_screened_positions':len(uniq),'max_shard_elapsed_seconds':max(s['elapsed_seconds'] for s in stats),'sum_shard_elapsed_seconds':sum(s['elapsed_seconds'] for s in stats),'stats':stats}
    dump(root/'summary.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('stats','manifest')},indent=2))
    with open(a.summary,'a') as f:
        f.write('## 100-game pilot (preliminary candidate screen)\n\n')
        f.write(f"Selected: 100; accepted: {manifest['accepted']}; rejected: {len(manifest['rejected'])}\n\n")
        for k,v in counts.items():f.write(f'- {k}: {v}\n')
        f.write(f'- unique screened: {len(uniq)}\n- longest shard seconds: {result["max_shard_elapsed_seconds"]}\n')
if __name__=='__main__':
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('prepare'); q.add_argument('--zip',required=True);q.add_argument('--out',required=True)
    q=sub.add_parser('analyze');q.add_argument('--input',required=True);q.add_argument('--out',required=True);q.add_argument('--engine',required=True);q.add_argument('--shard',type=int,required=True);q.add_argument('--ms',type=int,default=1000)
    q=sub.add_parser('summarize');q.add_argument('--input',required=True);q.add_argument('--summary',required=True)
    a=p.parse_args();globals()[a.cmd](a)
