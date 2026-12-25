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

BASE=(0,100,300,350,450,550,800,1000,0,100,300,350,450,550,800,1000)
def targets(b,ids,focus):
    side=b.turn^1
    return {ids[i] for i in s.SquareSet(b.occupied[b.turn])
            if (VALUE[b.piece_type_at(i)]>=450 or ids[i] in focus)
            and b.is_attacked_by(side,i) and capture(b,side,i)}

def fork(b,dst,ids):
    side=b.turn^1
    hits=b.attacks_from(b.piece_type_at(dst),dst,b.occupied,side)&b.occupied[b.turn]
    return {ids[j] for j in s.SquareSet(hits) if VALUE[b.piece_type_at(j)]>=450 and capture(b,side,j)}

def line_trace(b,line):
    x=s.Board(b.sfen()); ids=list(range(81)); path=[]
    balance=plain=calm=0
    m=s.Move.from_usi(line['move']); focus={m.to_square,m.from_square}
    # Keep both sides' previous targets. For quiet moves also check newly
    # uncovered lines by the opponent and the most recent capturing piece.
    def exposed():
        old=x.turn
        try:
            out=[]
            for side in (0,1):
                x.turn=side
                out.append(targets(x,ids,focus))
            return out
        finally:x.turn=old
    prev=None; holder=None
    for step,u in enumerate(line['pv'][:20],1):
        mv=s.Move.from_usi(u); a=mv.from_square; d=mv.to_square
        k=x.piece_type_at(d); val=VALUE[k]; taken=ids[d] if val else None
        if not x.is_legal(mv):raise ValueError('illegal PV')
        piece=ids[a] if a is not None else -step
        if not val and prev is None:prev=exposed()
        ids[d]=piece
        if a is not None:ids[a]=None
        if val:
            holder=piece
            focus.add(piece)
        x.push(mv)
        check=x.is_check()
        sign=1 if step%2 else -1
        balance+=sign*val;plain+=sign*BASE[k]
        if check or val:
            calm=0;prev=None
        else:
            after=exposed()
            unsafe=any(after[j]-prev[j] or (holder is not None and holder in after[j]) for j in (0,1))
            calm=0 if unsafe else calm+1
            prev=after
        hit=fork(x,d,ids) if step<=12 else set()
        path.append(dict(step=step,move=u,src=a,dst=d,taken=taken,value=val,piece=piece,check=check,
                         prom=mv.promotion,net=balance,plain=plain,stable=calm>=2,targets=hit,
                         fork=len(hit)+int(check)>=2,key=x.zobrist_hash()))
    return path

def cost(path):
    stop=next((e['step'] for e in path if e['stable']),None)
    last=path[0]
    for e in path[1:]:
        if e['dst']!=last['dst'] or not e['value']:break
        last=e
    return dict(low=min(0,min(e['net'] for e in path)),local=last['net'],chain=last['step'],
                stop=stop,end=path[stop-1]['net'] if stop else None,net=[e['net'] for e in path])

def compare(a,d):
    for i,(x,y) in enumerate(zip(a,d)):
        if not x['stable'] or not y['stable']:continue
        delta=y['net']-x['net']
        reversed_sign=(x['net']*x['plain']<0 or y['net']*y['plain']<0 or delta*(y['plain']-x['plain'])<0)
        for u,v in list(zip(a,d))[i+1:i+3]:
            reversed_sign |= (delta*(v['net']-u['net'])<0 or x['net']*u['net']<0)
        return dict(at=i+1,best=x['net'],alternative=y['net'],delta=delta,temporary=reversed_sign)
    return None

def previous_target(b,prior):
    if not prior:return None
    old=s.Board(prior[0]); m=s.Move.from_usi(prior[1])
    if not old.is_legal(m):return None
    old.push(m)
    return m.to_square if old.sfen().split()[:3]==b.sfen().split()[:3] else None

def hits_source(b,m):
    if m.from_square is None or not b.piece_at(m.to_square):return False
    return m.to_square in b.attackers(b.turn^1,m.from_square) and any(
        legal_other(b,s.Move(m.to_square,m.from_square,promotion=p)) for p in (False,True))

def legal_other(b,m):
    old=b.turn
    try:b.turn^=1;return b.is_legal(m)
    finally:b.turn=old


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
    z+=.35*threat+.40*bool(saved)+.15*(kind==s.KING)+.20*(abs(attack-defense)>=3)-(.80 if VALUE[kind]-target>=700 else .50)*risk
    path=line_trace(b,line)
    paid=path[1]['taken']==path[0]['piece']
    lost=next((e['step'] for e in path[1:8:2] if e['taken']==path[0]['piece']),None)
    payoff=next((e['step'] for e in path[2:8:2] if e['fork'] or e['value']>=450 or e['prom']),None)
    contacted=hits_source(b,m)
    return dict(board=b,path=path,cost=cost(path),paid=paid,lost=lost,contacted=contacted,hitLast=None,
                was_attacked=src in danger,exposed=exposed,payoff=payoff,move=m.usi(),src=src,dst=dst,
                kind=kind,take=target,retake=retake,free=safe and bool(target),check=check,prom=m.promotion,
                saved=saved,escape=escape,threat=threat,attack=attack,defense=defense,push=push,guard=guard,
                purpose=purpose,risk=risk,flash=flash,z=z,quiet=not target and not check and not m.promotion and flash<=1)

def response(b,a,d):
    """Compare the actual second ply after both roots, without scoring any invented line."""
    x=s.Board(b.sfen());x.push_usi(a['move'])
    reply=d['path'][1];m=s.Move.from_usi(reply['move'])
    if not x.is_legal(m):
        return bool(a['check'] or a['dst'] in (m.to_square,m.from_square) or
                    (m.from_square is not None and between(m.from_square,m.to_square,a['dst'])))
    victim=VALUE[x.piece_type_at(m.to_square)]
    ids=list(range(81));ids[a['dst']]=a['path'][0]['piece']
    x.push(m)
    return ((reply['check'] and not x.is_check()) or
            (reply['value']>=300 and victim<reply['value']) or
            (reply['fork'] and not reply['targets'].issubset(fork(x,m.to_square,ids))))

def opening(b,f):
    # Did the capture deflect a defender, or clear a line actually used afterwards?
    path=f['path']; lost=f['lost']
    if not lost:return None
    x=s.Board(b.sfen())
    for ev in path[:lost-1]:x.push_usi(ev['move'])
    cap=path[lost-1];src=cap['src']
    guard=x.attacks_from(x.piece_type_at(src),src,x.occupied,x.turn)
    x.push_usi(cap['move'])
    guard &= ~x.attacks_from(x.piece_type_at(cap['dst']),cap['dst'],x.occupied,x.turn^1)
    for ev in path[lost:12]:
        x.push_usi(ev['move'])
        if not ev['step']%2:continue
        through=ev['src'] is not None and f['src'] is not None and between(ev['src'],ev['dst'],f['src'])
        deflected=bool(guard & (1<<ev['dst'])) and not x.is_attacked_by(x.turn,ev['dst'])
        if (through or deflected) and (ev['fork'] or ev['value']>=300 or
            (ev['prom'] and any(z['piece']==ev['piece'] and z['value']>=300 for z in path[ev['step']:12]))):
            return ev['step'],'deflection' if deflected else 'opened_line'
    return None

def between(i,j,k):
    return distance(i,k)+distance(k,j)==distance(i,j) and k not in (i,j) and (
        (i//9-k//9)*(k%9-j%9)==(i%9-k%9)*(k//9-j//9))

def proof(a,d):
    pa,pd=a['path'],d['path']; ex=compare(pa,pd)
    blocked=response(a['board'],a,d)
    events=[]
    if 'open' not in a:a['open']=opening(a['board'],a)
    if a['open']:
        step,reason=a['open']
        # Both study buttons must be able to display the evidence at this ply.
        if step<=len(pd) and not any(e['dst']==pa[step-1]['dst'] and (e['fork'] or e['value']>=300) for e in pd[::2]):
            events.append((True,step,reason))
    for j,(x,y) in enumerate(list(zip(pa,pd))[1:12],1):
        good,bad=(x,y) if j%2==0 else (y,x)
        linked=bool(good['piece'] in (a['src'],d['src']) or good['taken'] in a['saved'] or
                    good['dst'] in (a['dst'],d['dst']) or good['taken']==d['dst'] or
                    (j==1 and blocked))
        if good['fork'] and not (bad['fork'] and good['targets']==bad['targets']):
            if j==1 and not blocked:continue
            events.append((linked,j+1,'fork'))
        if good['value']>=300 and good['value']-bad['value']>=250 and x['net']-y['net']>=250:
            nxt=list(zip(pa,pd))[j+1:j+3]
            if nxt and all(u['net']-v['net']>=250 for u,v in nxt):
                events.append((linked,j+1,'material'))
        if j==1 and blocked and y['check'] and (y['value']>=300 or y['fork'] or
                any(e['value']>=300 and e['piece']==y['piece'] for e in pd[3:8:2])):
            events.append((True,2,'prevention'))
        if good['prom'] and not bad['prom'] and any(e['piece']==good['piece'] and
            (e['value']>=300 or e['fork']) for e in (pa if j%2==0 else pd)[j+1:12]):
            events.append((linked,j+1,'promotion'))
    if not events:return
    direct,step,reason=max(events,key=lambda e:(e[0],3<=e[1]<=8,-e[1]))
    return step,reason,direct,ex

def exchange_tags(a,d,ex,gap,direct,reason):
    tags=[]
    if a['exposed'] and not a['paid']:tags.append('not_taken')
    if not ex or ex['temporary']:return tags
    net,D=ex['best'],ex['delta']
    if net<0 and D<=-300:tags.append('minimize')
    if d['take']>=300 and D<=-300:tags.append('capture_trap')
    prior_low=min(e['net'] for e in a['path'][:ex['at']])
    if (prior_low<=-300 and net>=-100 and prior_low+300<=net
        and any(e['step']>=5 and e['value']>=300 and (e['piece']==a['path'][0]['piece'] or
        e['taken']==a['path'][1]['piece']) for e in a['path'][:ex['at']])):tags.append('recover')
    if not direct or gap<250:return tags
    if a['kind']==s.PAWN and not a['take'] and a['paid'] and reason in ('deflection','opened_line') and a['open'][0]<=8:
        tags.append('pawn_sacrifice')
    if net>-300 or D<300 or not a['lost'] or a['lost']>ex['at']:return tags
    saved=a['src'] in d['saved']
    if a['paid'] and a['contacted'] and saved and VALUE[a['kind']]-a['take']>=300:
        tags.append('risky_capture')
    if a['take'] and (a['cost']['chain']>=3 or (a['lost']>=4 and any(e['check'] for e in a['path'][:a['lost']-1]))):
        tags.append('exchange_loss')
    if not a['take'] and a['paid'] and VALUE[a['kind']]>=300 and a['path'][2]['taken']!=a['path'][1]['piece'] and (
        not a['was_attacked'] or saved):tags.append('sacrifice')
    if 4<=a['lost']<=8 and reason in ('deflection','opened_line'):tags.append('delayed_sacrifice')
    return tags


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
    if a['quiet'] and d['flash']>=4:tags.append('quiet')
    if a['kind']==s.KING and d['attack']>=3 and reason=='check' and step%2==0:tags.append('early_king')
    if a['attack']>=3 and a['defense']>=3 and a['push'] and a['guard']:tags.append('dual')
    if (a['src']==d['src'] and a['kind']==d['kind'] and a['dst']!=d['dst']) or (a['take'] and a['dst']==d['dst']):tags.append('same_goal')
    if not a['take'] and d['take']>=800:tags.append('decline_major')
    if a['kind']==s.PAWN and not a['prom'] and any(e['piece']==a['path'][0]['piece'] and e['prom'] for e in a['path'][2:5:2]):tags.append('pawn')
    if not a['check'] and sum(f['check'] for f in opts)>=2 and a['push'] and step%2 and reason=='check':tags.append('quiet_attack')
    if danger and d['saved']-a['saved'] and a['attack']>=3 and a['payoff']:tags.append('counterattack')
    return tags

RARE={'pawn_sacrifice','delayed_sacrifice','sacrifice','exchange_loss','risky_capture'}
SELECTION='2.2'

def capture_decision(a,d,tags,step,reason,direct,ex,pa,pd,played,short):
    """Keep a capture only when there is a concrete reason to hesitate.

    The opponent simply using the piece we ignored does not prove a dilemma.
    Compare the exact four displayed choices, not the engine's unused fifth.
    """
    if not a['take']:return 'quiet_move'
    if RARE.intersection(tags):return 'sacrifice'
    # A material concession by the capturing piece itself, including recovery
    # later in the line, is different from simply pocketing a loose piece.
    lost=a['lost']
    costly=bool(lost and a['path'][lost-1]['net']<=-300 and
                a['path'][lost-1]['value']-a['take']>=300)
    if costly and direct and (a['src'] in d['saved'] or 'recover' in tags or
            (ex and not ex['temporary'] and ex['delta']>=300)):
        return 'costly_trade'
    if not direct or step<3 or pd<.22 or pd<.8*pa:return None
    line=d['path']; same=a['dst']==d['dst'] and a['src']!=d['src']
    # If ignoring the target immediately costs a silver or more, it isn't
    # a credible alternative just because its first move looks flashy.
    if line[1]['net']<=-300 and line[2]['net']<=-300:return None
    if any(e['piece']==a['dst'] and e['value']>=300 for e in line[1:step:2]):
        return None
    if same:
        # The point here is WHICH piece takes, and what changes afterwards.
        if d['paid'] and line[2]['net']<=-300:return None
        return 'choice_of_capturer'
    # Removing an invading promoted minor, or an ordinary recapture, is
    # especially reflexive. Only stronger evidence can rescue these.
    target=a['board'].piece_type_at(a['dst'])
    cleanup=target in (s.PROM_PAWN,s.PROM_LANCE,s.PROM_KNIGHT,s.PROM_SILVER)
    fork_now=line[0]['fork'] and not d['paid']
    competing_take=d['take']>=max(300,a['take']) and line[2]['net']>=0
    natural=d['move'] in (played,short)
    save_more=any(VALUE[a['board'].piece_type_at(k)]>a['take'] for k in d['saved']-a['saved'])
    if not (fork_now or competing_take or (natural and save_more)):return None
    if (cleanup or a['retake'] or a['free']) and not (natural and pd>=pa):return None
    # Require a new event related to one of the root moves. The initial
    # gain itself and unrelated later trades never qualify as that event.
    e=(a['path'] if step%2 else line)[step-1]
    involved={a['src'],d['src']}-{None}
    if e['piece'] not in involved and e['taken'] not in involved and (
            reason not in ('deflection','opened_line') and e['dst'] not in (a['dst'],d['dst'])):
        return None
    return 'competing_plan'

def assess(fs,indices,scores,played,short,danger,worst=False):
    opts=[fs[i] for i in indices];a=opts[0];goal=3 if worst else 0
    def credible(d):
        return (d['saved']&a['saved'] or d['check'] or d['take']>=450 or
                (d['prom'] and d['payoff'] and d['move'] in (short,played)))
    retreat=not worst and a['escape'] and a['quiet'] and not a['threat']
    if retreat and not any(credible(d) for d in opts[1:]):return
    if worst and opts[3]['risk'] and not opts[3]['payoff']:return
    if any(scores[0]-scores[j]>1500 for j in indices[1:]):return
    if any(any(x['key']==y['key'] for x,y in list(zip(u['path'],v['path']))[1:6]) for u,v in combinations(opts,2)):return
    weights=[exp(f['z']) for f in opts];p=[w/sum(weights) for w in weights]
    entropy=-sum(x*log2(x) for x in p)
    if p[goal]>=.68 or entropy<1.20:return
    useful=sum(f['purpose'] for f in opts[1:])
    if useful<2:return
    gap=scores[0]-scores[1];choices=[]
    for i in ([3] if worst else [1,2,3]):
        d=opts[i]
        if not d['purpose'] or p[i]<.15 or (retreat and not credible(d)):continue
        if 'proof' not in d:d['proof']=proof(a,d)
        if not d['proof']:continue
        step,reason,direct,ex=d['proof']
        tags=classify(a,d,opts,played,gap,step,reason,danger)
        if not worst:tags+=exchange_tags(a,d,ex,gap,direct,reason)
        rare=bool(set(tags)&RARE)
        if entropy<1.35 and not (rare and useful==3 and sum(v>=.18 for v in p[1:])>=2):continue
        obvious=(a['retake'] or (a['free'] and a['take']>=300) or retreat) and not rare
        if not worst and obvious and (p[i]<.25 or not direct):continue
        # Blunder avoidance asks for the worst move, not for the capture.
        decision='find_worst' if worst else capture_decision(
            a,d,tags,step,reason,direct,ex,p[0],p[i],played,short)
        if decision is None:continue
        if d['move']==short and short!=a['move']:tags.append('search_flip')
        opposed=bool(set(tags)&{'attack_defense','order','counterattack','decline_major'} or
                     (a['take'] and a['src'] in d['saved']) or (a['escape'] and d['take']))
        m=(15 if entropy>=1.70 else 7.5 if entropy>=1.35 else 0)+(10 if p[i]>=.25 else 5)
        m+=(10 if opposed else 5 if 'same_goal' in tags else 0)+(5 if useful==3 else 2.5)
        surprise=0
        if not worst:
            surprise=(10 if p[0]<=.20 and p[i]>p[0] else 5 if p[0]<=.35 and p[i]>=.8*p[0] else 0)
            surprise+=10 if rare or (direct and ('order' in tags or step==2)) else 5
            surprise+=2.5*((d['move']==played)+(d['move']==short))
        else:
            surprise=10 if p[i]>=.25 else 5
            surprise+=10 if direct else 5
        surprise+=5 if scores[0]>=100 and scores[indices[i]]<=-100 else 2.5 if rate(scores[0])-rate(scores[indices[i]])>=12 else 0
        n=(15 if 3<=step<=8 else 7.5)+(10 if direct else 5)+(5 if direct or reason=='material' else 2.5 if ex else 0)
        total=m+surprise+n
        if total<60 or (not worst and gap>1000 and not (rare and direct and total>=80 and m>=25 and n>=20)):continue
        grade='SSS' if total>=90 else 'SS' if total>=80 else 'S' if total>=70 else 'A'
        if m<20 or n<15 or (rare and n<20):grade='A'
        # revision is the study payload format used by issued attempts.
        quality=dict(version=2,revision='2.1',selection=SELECTION,captureDecision=decision,grade=grade,points=total,ambiguity=m,surprise=surprise,explanation=n,
                     entropy=round(entropy,4),weights=[round(x,4) for x in p],contrast=i,ply=step,event=reason,
                     capture=bool(a['take']),retake=a['retake'],themes=tags,direct=direct,exchange=ex,
                     sourceValue=VALUE[a['kind']],takenValue=a['take'],hitLast=a['hitLast'],
                     paths=[a['cost'],d['cost']],purposes=[f['purpose'] for f in opts])
        choices.append(((['A','S','SS','SSS'].index(grade),total,n,m,p[i]),quality))
    return max(choices,key=lambda x:x[0]) if choices else None


def select4(row,prior=None):
    game,ply,sfen,played,last,shallow,lines=row
    if ply<35 or not lines or len({l.get("depth") for l in lines})!=1 or len(lines)!=5 or any(l['score_type']!='cp' or type(l['score'])!=int or len(l['pv'])<3 or l['move']!=l['pv'][0] for l in lines):return
    scores=[l['score'] for l in lines]; a,b=scores[:2];gap=a-b
    if not -800<=a<=1200 or scores!=sorted(scores,reverse=True) or len(set(l['move'] for l in lines))!=5:return
    p,t=rate(a),rate(b)
    general=200<=gap<=1500 and p-t>=5
    close=1<=p-t<3 and gap>=25 and (p<45 or p>55)
    def trap(ix):
        return p>=72 and rate(scores[ix[2]])>=60 and rate(scores[ix[3]])<49 and rate(scores[ix[2]])-rate(scores[ix[3]])>=18
    combos=[(0,1,*pair) for pair in combinations(range(2,5),2)]
    if not (general or close or any(map(trap,combos))):return
    board=s.Board(sfen)
    if board.is_check():return
    danger=attacked(board)
    fs=[features(board,l,last,danger) for l in lines]
    if fs[0]['contacted']:
        dst=previous_target(board,prior)
        if dst is not None:fs[0]['hitLast']=dst==fs[0]['dst']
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
    quality['squares']=[data[ix[i]]['pv'][quality['ply']-1][2:4] for i in (0,quality['contrast'])]
    options=[[data[i]['pv'][0],data[i]['rate']] for i in ix]
    q=dict(id=sha(key.encode())[:24],ms=30000,sfen=pos,lines=data,eval_black=a,win_rate=p,best_move=data[0]['pv'][0],
           candidates=options,played=convert(played),game=game,ply=ply,modes=modes,primary=modes[0],
           phase='middle' if ply<90 else 'end',grade=quality['grade'],quality=quality,themes=quality['themes'])
    groups=modes.copy()
    if 'only_best' in modes and q['grade']!='A':groups.append('general')
    return q,groups
