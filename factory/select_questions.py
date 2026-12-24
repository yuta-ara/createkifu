"""Only publish legal five-line, 30-second records. Normalize the side to move."""
import math
from analyse import normal,flip,shogi,feature,sha,START
from analyze import valid_pv

def rate(v):
    # Logistic with scale 600, not tanh(v/600) (equivalent to scale 300).
    # tanh is used here to remain stable at large negative engine scores.
    return round(50+50*math.tanh(v/1200),4)

def selection_strength(v):
    # Keep the original category boundaries in evaluation space, so old immutable
    # indexes and new batches select the same positions. This is NOT a win rate.
    return round(50+50*math.tanh(v/600),4)
def select(row):
    game,ply,sfen,u,last,short,c=row
    if not c or len(c)!=5 or any(l['score_type']!='cp' or not isinstance(l['score'],int) or len(l['pv'])<2 for l in c):return
    if not all(l['move']==l['pv'][0] for l in c):raise ValueError('wrong pv root')
    b=shogi.Board(sfen)
    if b.is_check():return
    scores=[l['score'] for l in c]
    a=scores[0];gap=a-scores[1]
    if scores!=sorted(scores,reverse=True) or abs(a)>1600:return
    f=[feature(b,l['move'],None) for l in c]
    # Keep best and runner-up. Prefer a plausible human alternative with a different idea.
    def lure(j):
        return (len({f[i]['piece'] for i in [0,1,j]}),u==c[j]['move'],len({(f[i]['king'],f[i]['capture'],f[i]['check']) for i in [0,1,j]}),-j)
    j=max(range(2,5),key=lure)
    if len({f[i]['piece'] for i in [0,1,j]})<2:j=2
    p,t,v=map(selection_strength,(a,scores[1],scores[j]))
    modes=[];primary=None
    distinct=len({f[i]['piece'] for i in [0,1,j]})>=2
    quiet=not f[0]['capture'] and not f[0]['check']
    pro=next((l for l in c if l['move']==u),None)
    tags=[]
    if quiet and f[1]['capture']:tags.append('quiet_vs_capture')
    if quiet and f[1]['check']:tags.append('quiet_vs_check')
    if f[0]['king']!=f[1]['king']:tags.append('attack_or_defend')
    if pro and 250<=a-pro['score']<=1200:tags.append('pro_vs_best')
    if last is not None and shogi.Move.from_usi(c[1]['move']).to_square==last:tags.append('recapture_lure')
    if not f[0]['capture'] and shogi.Move.from_usi(c[0]['pv'][1]).to_square==shogi.Move.from_usi(c[0]['move']).to_square:tags.append('offered_piece')
    if distinct and not f[0]['capture'] and -800<=a<=1200 and min(len(c[i]['pv']) for i in (0,1,j))>=3:
        if (250<=gap<=800 or (200<=gap<=1000 and tags)) and round(rate(a),1)>round(rate(scores[1]),1):
            if 90<=p<=98 and t<45:modes.append('heaven_hell')
            if 30<=p<45 and t<25:modes.append('endurance')
            modes.append('only_best')
            primary=modes[0]
        if 90<=p<=98 and t>=80 and v<=49:modes.append('avoid_blunder')
        if 2<p<98 and (p<45 or p>55) and 1<=p-t<3 and gap>=30:modes.append('close_call')
    groups=modes.copy()
    if primary:groups.append('general')
    if 30<=abs(a)<=1600:groups.append('shura')
    if not groups:return
    pos=normal(b)
    if pos.split()[:3]==START.split()[:3]:return
    key=sha(' '.join(pos.split()[:3]).encode())[:24]
    convert=flip if b.turn==shogi.WHITE else (lambda m:m)
    lines=[dict(cp=l['score'],rate=rate(l['score']),pv=[convert(m) for m in l['pv']]) for l in c]
    if len(set(l['pv'][0] for l in lines))!=5 or not all(valid_pv(shogi.Board(pos),l['pv']) for l in lines):
        raise ValueError('invalid normalized line')
    options=[[lines[i]['pv'][0],lines[i]['rate']] for i in (0,1,j)]
    q=dict(id=key,ms=30000,sfen=pos,lines=lines,eval_black=a,win_rate=lines[0]['rate'],best_move=lines[0]['pv'][0],
           candidates=options,played=convert(u),game=game,ply=ply,modes=modes,primary=primary,phase='middle' if ply<90 else 'end')
    if modes:q.update(grade='S' if tags else 'A',themes=tags)
    return q,groups+['all']
