"""Generate Kigan release assets. No access to Cloudflare from search processes."""
import sys, json, gzip, random, re, subprocess, zipfile, hashlib
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[1]/'pilot'))
from analyze import Engine, shogi, feature, decode, START
import shogi.CSA, shogi.KIF

def sha(b):
    return hashlib.sha256(b).hexdigest()

def game(z,n):
    if n.file_size>2_000_000: raise ValueError('oversize')
    raw=z.read(n)
    if raw.startswith(b'\xef\xbb\xbf'): raw=raw[3:]
    s=decode(raw)
    if re.search(r'^\s*手合割[：:][ \t　]*(?!平手)[^\s　]',s,re.M): raise ValueError('handicap')
    n=n.filename
    if P(n).suffix.lower() in ('.ki2','.ki2u'):
        s=re.split(r'^\s*変化[：:]',s,maxsplit=1,flags=re.M)[0]
        if re.search(r'^\s*手合割[：:]\s*(?!平手)[^\r\n]+',s,re.M) and not re.search(r'^\s*手合割[：:]\s*平手',s,re.M):
            raise ValueError('handicap')
        res=subprocess.run(['node',str(P(__file__).resolve().parents[1]/'pilot/parse_ki2.mjs')],input=s,text=True,capture_output=True,timeout=15)
        if res.returncode and ('MODULE_NOT_FOUND' in res.stderr or 'Cannot find package' in res.stderr):raise ImportError('Missing KI2 parser')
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
    if len(moves)>1500 or not expected or expected!=len(moves): raise ValueError(f'parse_count_{expected}_vs_{len(moves)}')
    for i,m in enumerate(moves,1):
        if shogi.Move.from_usi(m) not in b.legal_moves: raise ValueError(f'illegal_move_{i}')
        b.push_usi(m)
    k=hashlib.sha256(' '.join(moves).encode()).hexdigest()
    return k,moves

def plan():
    task=json.loads(P('task.json').read_text())
    seen=set(task.pop('seen'))
    plan=[]; accepted=[]; errors=[]
    # Keep even worst-case 30s searches inside one job. Never skip a partial game.
    limit=155 if task['first'] else 4800
    with zipfile.ZipFile('input.zip') as z:
        entries=[n for n in z.infolist() if P(n.filename).suffix.lower() in ('.ki2','.kif','.kifu','.csa','.txt') and not n.is_dir() and not n.filename.startswith('__MACOSX/')]
        # Use known pilot tranche for initial smoke run, then continue in stable order.
        entries.sort(key=lambda n:(not bool(re.fullmatch('1[0-9]{4}',P(n.filename).stem)),n.filename))
        start=task['cursor']; end=start
        for i,n in enumerate(entries[start:start+160],start):
            if len(plan)>=limit:break
            try:
                k,moves=game(z,n)
                if k in seen:raise ValueError('duplicate')
            except (shogi.KIF.ParserException,ValueError,IndexError,KeyError,TypeError,UnicodeError,AttributeError,RuntimeError,subprocess.TimeoutExpired,zipfile.BadZipFile,AssertionError) as err:
                errors.append([i,type(err).__name__,str(err).splitlines()[0][:80] if str(err) else 'invalid'])
                end=i+1;continue
            if plan and len(plan)+len(moves)-34>5200:break
            end=i+1;seen.add(k);accepted.append(k)
            b=shogi.Board();last=None
            for ply,u in enumerate(moves,1):
                if ply>=35:plan.append([k,ply,b.sfen(),u,last])
                m=shogi.Move.from_usi(u)
                last=m.to_square if b.piece_at(m.to_square) else None
                b.push(m)
    if end==start and end<len(entries): raise RuntimeError('cursor stalled')
    if not accepted and any(e[1]=='RuntimeError' for e in errors): raise RuntimeError('parser unavailable')
    random.Random(35).shuffle(plan)
    task.update(end=end,total=len(entries),games=accepted,rejected=errors,positions=len(plan))
    print('plan',start,end,len(entries),'games',len(accepted),'positions',len(plan),'excluded',len(errors))
    P('plan').mkdir(exist_ok=True)
    P('plan/meta.json').write_text(json.dumps(task))
    for i in range(20):P(f'plan/{i}.json').write_text(json.dumps(plan[i::20]))

def normal(b):
    if b.turn==shogi.BLACK:return b.sfen()
    x=shogi.Board();x.clear()
    for sq in range(81):
        p=b.piece_at(sq)
        if p:x.set_piece_at(80-sq,shogi.Piece(p.piece_type,1-p.color))
    for side in (0,1):
        for p,c in b.pieces_in_hand[side].items():
            for _ in range(c):x.add_piece_into_hand(p,1-side)
    x.move_number=b.move_number
    return x.sfen()

def flip(u):
    return u.translate(str.maketrans('123456789abcdefghi','987654321ihgfedcba'))

def shortlist(b,c,played):
    if b.is_check() or len(list(b.legal_moves))<5:return False
    if len(c)!=5:return True
    if c[0]['score_type']!='cp' or abs(c[0]['score'])>2300:return False
    gap=c[0]['score']-c[1]['score'] if c[1]['score_type']=='cp' else 9999
    a,z=[feature(b,r['move'],None) for r in c[:2]]
    # Both move quizzes and evaluation-only positions are eligible.
    interesting=not a['capture'] and (z['capture'] or z['check'] or a['king']!=z['king'])
    return (65<=gap<=1550 or interesting or
            (gap>=12 and played!=c[0]['move'] and not a['capture']) or
            int(sha(b.sfen().encode())[:8],16)%9==0)

def search(i):
    jobs=json.loads(P(f'plan/{i}.json').read_text())
    e=Engine('engine/yaneuraou') if jobs else None
    total=deep=valid=0
    try:
        with gzip.open(f'trial-{i}.jsonl.gz','wt') as out:
            for k,ply,sfen,u,last in jobs:
                b=shogi.Board(sfen)
                e.send('usinewgame')
                c=e.search(b,1000)
                d=None;total+=1
                if shortlist(b,c,u):
                    e.send('usinewgame')
                    d=e.search(b,30000);deep+=1
                    if len(d)==5:valid+=1
                print(json.dumps([k,ply,sfen,u,last,c,d],separators=(',',':')),file=out)
                if total%25==0:print('progress',total,len(jobs),deep,flush=True)
    finally:
        if e:e.close()
    print('finished',total,deep,valid)
    if deep>=8 and not valid: raise RuntimeError('no valid deep results')
if __name__=='__main__':
    if sys.argv[1]=='plan':plan()
    else:search(int(sys.argv[1]))
