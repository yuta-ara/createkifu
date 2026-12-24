"""Four plausible moves from five root PVs. All values are mover-relative."""
from itertools import combinations
from math import exp, log2
from analyse import shogi as s, normal, flip, sha, START
from select_questions import rate
from analyze import valid_pv

VALUE=(0,100,300,350,450,550,800,1000,0,550,550,550,550,1000,1200)
def distance(a,b):
    return max(abs(a//9-b//9),abs(a%9-b%9))
def capture(b,side,sq):
    """Can side actually take this piece? Test pins, including mandatory promotion."""
    if sq is None or b.piece_type_at(sq) in (0,s.KING):return False
    old=b.turn
    try:
        b.turn=side
        return any(b.is_legal(s.Move(src,sq,promotion=prom))
                   for src in b.attackers(side,sq) for prom in (False,True))
    finally:b.turn=old

def attacked(b):
    return {i for i in s.SquareSet(b.occupied[b.turn]) if VALUE[b.piece_type_at(i)]>=450
            and capture(b,b.turn^1,i)}

def influence(b,side,ring):
    return sum(b.attacker_mask(side,sq).bit_count() for sq in ring)

def features(b,line,last,danger):
    m=s.Move.from_usi(line['move']); src=m.from_square; dst=m.to_square
    kind=m.drop_piece_type or b.piece_type_at(src)
    side=b.turn; enemy=side^1
    target=VALUE[b.piece_type_at(dst)]
    retake=bool(target and last==dst)
    rings=[[i for i in range(81) if 0<distance(i,b.king_squares[color])<=2] for color in (side,enemy)]
    before=[influence(b,side,rings[0]),influence(b,enemy,rings[0]),influence(b,side,rings[1])]
    guards={sq:b.attacker_mask(side,sq).bit_count() for sq in danger}
    x=s.Board(b.sfen()); x.push(m)
    check=x.is_check(); exposed=capture(x,enemy,dst)
    safe=not exposed
    saved={sq for sq in danger if (sq==src and safe) or (sq!=src and
           (not capture(x,enemy,sq) or x.attacker_mask(side,sq).bit_count()>guards[sq]))}
    escape=src in saved
    hits=x.attacks_from(x.piece_type_at(dst),dst,x.occupied,side)&x.occupied[enemy]
    threat=any(VALUE[x.piece_type_at(sq)]>=450 and capture(x,side,sq) and
               not capture(b,side,sq) for sq in s.SquareSet(hits))
    contact=kind==s.PAWN and not m.promotion and bool(hits or x.is_attacked_by(enemy,dst,[s.PAWN]))
    near=distance(dst,b.king_squares[enemy])<=2
    major=m.drop_piece_type in (s.ROOK,s.BISHOP)
    push=influence(x,side,rings[1])>before[2]
    guard=influence(x,side,rings[0])>before[0] or influence(x,enemy,rings[0])<before[1]
    attack=4*check+2*near+2*push+2*contact+2*threat
    defense=3*(kind==s.KING)+2*guard+2*bool(saved)
    purpose=bool(target or check or m.promotion or saved or threat or contact or major or max(attack,defense)>=3)
    risk=exposed and VALUE[kind]-target>=300 and not check
    flash=(5 if target>=800 else 3 if target>=450 else 2 if target>=300 else int(target>0))+4*check+3*m.promotion+3*retake+3*major
    z=(1.10 if target>=800 else .70 if target>=450 else .30 if target else 0)
    z+=.65*retake+.40*(safe and target>=300)+.55*check+.40*m.promotion+.35*contact+.25*major
    z+=.35*threat+.40*bool(saved)+.15*(kind==s.KING)+.20*(abs(attack-defense)>=3)-.50*risk
    # Replay the first eight plies. Track piece identity through moves and promotion.
    ids=list(range(81)); board=s.Board(b.sfen()); path=[]; balance=0
    for step,u in enumerate(line['pv'][:8],1):
        mv=s.Move.from_usi(u); a=mv.from_square; d=mv.to_square
        taken=ids[d]; val=VALUE[board.piece_type_at(d)]
        if not board.is_legal(mv):raise ValueError('illegal PV')
        ids[d]=ids[a] if a is not None else -step
        if a is not None:ids[a]=None
        board.push(mv); balance+=val if step%2 else -val
        path.append(dict(step=step,move=u,src=a,dst=d,taken=taken if val else None,value=val,
                         piece=ids[d],check=board.is_check(),prom=mv.promotion,net=balance,
                         key=board.zobrist_hash()))
    paid=path[1]['dst']==dst and path[1]['value']>0
    payoff=next((e['step'] for e in path[2:7:2] if e['check'] or e['value']>=800 or e['prom']),None)
    sac=paid and len(path)>=3 and max(path[1]['net'],path[2]['net'])<=-300 and bool(payoff)
    obvious_loss=paid and len(path)>=3 and max(path[1]['net'],path[2]['net'])<=-300 and not payoff and not check
    return dict(move=m.usi(),src=src,dst=dst,kind=kind,take=target,retake=retake,free=safe and bool(target),
                check=check,prom=m.promotion,saved=saved,escape=escape,threat=threat,attack=attack,defense=defense,
                push=push,guard=guard,purpose=purpose,risk=risk,flash=flash,z=z,path=path,sac=sac,
                payoff=payoff,loss=obvious_loss,quiet=not target and not check and not m.promotion and flash<=1)

def evidence(a,d):
    # Earliest concrete difference, never count a capture present on both lines as a refutation.
    for x,y in list(zip(a['path'],d['path']))[1:]:
        ours=x['step']%2
        good,bad=(x,y) if ours else (y,x)
        if good['check'] and not bad['check']:return good['step'],'check'
        if good['value']>=300 and good['value']-bad['value']>=250 and x['net']-y['net']>=250:return good['step'],'material'
        if good['prom'] and not bad['prom'] and x['net']>=y['net']:return good['step'],'promotion'
    return None,None

def classify(a,d,opts,played,gap,step,reason,danger):
    tags=[]
    if not a['take'] and d['take'] and any(e['taken']==d['dst'] for e in a['path'][2:7:2]):tags.append('order')
    if (a['attack']-a['defense'])*(d['attack']-d['defense'])<0 and max(a['attack'],d['attack'])>=3:tags.append('attack_defense')
    if d['move']==played and d['purpose'] and step%2==0 and step<=6:tags.append('played_refuted')
    if a['sac'] and gap>=250:tags.append('sacrifice')
    if a['quiet'] and d['flash']>=4:tags.append('quiet')
    if a['kind']==s.KING and d['attack']>=3 and reason=='check' and step%2==0:tags.append('early_king')
    if a['attack']>=3 and a['defense']>=3 and a['push'] and a['guard']:tags.append('dual')
    if (a['src']==d['src'] and a['kind']==d['kind'] and a['dst']!=d['dst']) or (a['take'] and a['dst']==d['dst']):tags.append('same_goal')
    if not a['take'] and d['take']>=800:tags.append('decline_major')
    if a['kind']==s.PAWN and not a['prom'] and any(e['piece']==a['path'][0]['piece'] and e['prom'] for e in a['path'][2:5:2]):tags.append('pawn')
    if not a['check'] and sum(f['check'] for f in opts)>=2 and a['push'] and step%2 and reason=='check':tags.append('quiet_attack')
    if danger and d['saved']-a['saved'] and a['attack']>=3 and a['payoff']:tags.append('counterattack')
    if a['take'] and a['risk']:tags.append('risky_capture')
    return tags

def assess(fs,indices,scores,played,short,danger,worst=False):
    opts=[fs[i] for i in indices]; a=opts[0]; goal=3 if worst else 0
    # A unique simple retreat from attack with no credible tactical alternative.
    if not worst and a['escape'] and a['quiet'] and not a['threat'] and not any(
        f['saved']&a['saved'] or f['check'] or f['take']>=450 or (f['prom'] and f['payoff'] and f['move'] in (short,played)) for f in opts[1:] if not f['loss']):return
    if any(f['loss'] for f in opts[1:]):return
    if worst and (opts[3]['risk'] and not opts[3]['payoff']):return
    if any(scores[0]-scores[j]>1500 for j in indices[1:]):return
    # A four-choice question cannot be padded with two aimless moves.
    if sum(not f['purpose'] and f['move'] not in (played,short) for f in opts[1:])>=2:return
    weights=[exp(f['z']) for f in opts]; p=[w/sum(weights) for w in weights]
    entropy=-sum(x*log2(x) for x in p)
    if p[goal]>=.68 or min(p)<.055 or entropy<1.35:return
    if any(any(x['key']==y['key'] for x,y in list(zip(u['path'],v['path']))[1:6]) for u,v in combinations(opts,2)):return
    obvious=(a['retake'] or (a['free'] and a['take']>=300)) and not (a['sac'] or a['risk'])
    if not worst and obvious and p[0]>.45:return
    choices=[]
    for i in ([3] if worst else [1,2,3]):
        d=opts[i]; step,reason=evidence(a,d)
        if not step or p[i]<.15 or not (d['purpose'] or d['move'] in (played,short)):continue
        tags=classify(a,d,opts,played,scores[0]-scores[1],step,reason,danger)
        if not worst and obvious and (step<3 or p[i]<.25 or not tags):continue
        if not worst and a['quiet'] and a['escape'] and not a['threat'] and not (
            d['saved']&a['saved'] or d['check'] or d['take']>=450 or (d['prom'] and d['payoff'] and d['move'] in (played,short))):continue
        if d['move']==short and short!=a['move']:tags.append('search_flip')
        direct=(step%2==0 and d['path'][step-1]['taken'] in a['saved']) or 'order' in tags or 'early_king' in tags
        m=(15 if entropy>=1.85 else 10 if entropy>=1.65 else 5)+(10 if p[i]>=.25 else 5)
        m+=10 if set(tags)&{'same_goal','dual','attack_defense'} else 5 if tags else 0
        m+=5 if all(f['purpose'] for f in opts) else 0
        surprise=(10 if p[goal]<=.2 else 5 if p[goal]<=.35 else 0)
        surprise+=10 if set(tags)&{'sacrifice','risky_capture','order','counterattack','early_king','search_flip','decline_major','dual'} else 5 if tags else 0
        surprise+=5 if d['move']==played else 0
        surprise+=5 if scores[0]>=100 and scores[indices[i]]<=-100 else 2.5 if rate(scores[0])-rate(scores[indices[i]])>=12 else 0
        n=(15 if 3<=step<=8 else 7.5)+(10 if direct else 5 if tags or reason=='material' else 0)+5
        total=m+surprise+n
        if total<60:continue
        grade='SSS' if total>=90 else 'SS' if total>=80 else 'S' if total>=70 else 'A'
        if m<20 or n<15:grade='A'
        quality=dict(version=2,grade=grade,points=total,ambiguity=m,surprise=surprise,explanation=n,
                     entropy=round(entropy,4),weights=[round(x,4) for x in p],contrast=i,ply=step,event=reason,
                     capture=bool(a['take']),retake=a['retake'],themes=tags)
        choices.append(((total,n,m,p[i]),quality))
    return max(choices,key=lambda x:x[0]) if choices else None

def select4(row):
    game,ply,sfen,played,last,shallow,lines=row
    if ply<35 or not lines or len(lines)!=5 or any(l['score_type']!='cp' or type(l['score'])!=int or len(l['pv'])<3 or l['move']!=l['pv'][0] for l in lines):return
    scores=[l['score'] for l in lines]; a,b=scores[:2];gap=a-b
    if not -800<=a<=1200 or scores!=sorted(scores,reverse=True) or len(set(l['move'] for l in lines))!=5:return
    p,t=rate(a),rate(b)
    general=200<=gap<=1000 and p-t>=5
    close=1<=p-t<3 and gap>=25 and (p<45 or p>55)
    def trap(ix):
        return p>=72 and rate(scores[ix[2]])>=60 and rate(scores[ix[3]])<49 and rate(scores[ix[2]])-rate(scores[ix[3]])>=18
    combos=[(0,1,*pair) for pair in combinations(range(2,5),2)]
    if not (general or close or any(map(trap,combos))):return
    board=s.Board(sfen)
    if board.is_check():return
    danger=attacked(board)
    fs=[features(board,l,last,danger) for l in lines]
    short=shallow[0]['move'] if shallow else None
    best=None
    for ix in combos:
        worst=trap(ix)
        if not (general or close or worst):continue
        for is_trap in ([False,True] if worst and (general or close) else [worst]):
            result=assess(fs,ix,scores,played,short,danger,is_trap)
            if not result:continue
            rank,q=result
            modes=[]
            if is_trap:modes=['avoid_blunder']
            elif close:modes=['close_call']
            elif general:
                if p>=75 and t<48:modes.append('heaven_hell')
                if 25<=p<45 and t<30:modes.append('endurance')
                modes.append('only_best')
            if not modes:continue
            if not best or rank>best[0]:best=rank,ix,q,modes
    if not best:return
    _,ix,quality,modes=best
    pos=normal(board); key=' '.join(pos.split()[:3])
    if key==' '.join(START.split()[:3]):return
    convert=flip if board.turn==s.WHITE else (lambda m:m)
    data=[dict(cp=l['score'],rate=rate(l['score']),pv=list(map(convert,l['pv']))) for l in lines]
    if not all(valid_pv(s.Board(pos),l['pv']) for l in data):raise ValueError('invalid normalized line')
    options=[[data[i]['pv'][0],data[i]['rate']] for i in ix]
    q=dict(id=sha(key.encode())[:24],ms=30000,sfen=pos,lines=data,eval_black=a,win_rate=p,best_move=data[0]['pv'][0],
           candidates=options,played=convert(played),game=game,ply=ply,modes=modes,primary=modes[0],
           phase='middle' if ply<90 else 'end',grade=quality['grade'],quality=quality,themes=quality['themes'])
    groups=modes.copy()
    if 'only_best' in modes and q['grade']!='A':groups.append('general')
    return q,groups
