import gzip,json,os,math
from pathlib import Path
from statistics import median
from collections import Counter,defaultdict
B={500:10,1000:10,2000:10,3000:10,5000:10,10000:10,30000:3,60000:3}
sample=json.loads(Path('sample.json').read_text())
ids=set(range(100))
assert len(sample)==100 and {r['id'] for r in sample}==ids
D=defaultdict(list)
keys=set()
for p in Path('.').glob('trial-*.jsonl.gz'):
    for line in gzip.open(p,'rt'):
        r=json.loads(line)
        k=r['id'],r['ms'],r['rep']
        assert k not in keys
        keys.add(k)
        D[k[:2]].append(r)
assert keys=={(i,t,j) for i in ids for t,n in B.items() for j in range(n)}
def pct(a,b):
    return f'{100*a/b:.1f}% ({a}/{b})' if b else '—'
def rate(xs):return pct(sum(xs),len(xs))
def med(xs):return f'{median(xs):g}' if xs else '—'
def spread(xs):return med(xs)+' / '+(str(sorted(xs)[math.ceil(.9*len(xs))-1]) if xs else '—')
def mode(rs):
    return Counter(r['best'] for r in rs if r['best']).most_common(1) or [(None,0)]
ref={}; screen={}; unanimous=0
for i in sorted(ids):
    rs=D[i,60000]
    m,n=mode(rs)[0]
    if n<2:continue
    unanimous+=n==3
    ref[i]=m
    same=[r for r in rs if r['best']==m and r['c']]
    for v in (False,True):
        if sum(r['screen']==v for r in same)>=2:screen[i]=v
out=[]
def table(names):
    out.extend(['','|'+names+'|','|'+('---|'*(1+names.count('|')))])
def row(*xs):out.append('|'+'|'.join(map(str,xs))+'|')
out.extend(['# 棋眼　解析時間と読み筋の再現性',f'全{len(keys):,}試行を照合。{len(set(x["game_id"] for x in sample))}局から100局面。やねうら王・水匠5、1スレッド、MultiPV5、毎回新規プロセス。',f'60秒で同じ最善手が2回以上出たのは{len(ref)}局面、3回とも同じは{unanimous}局面。多数決は比較用で、正解の保証はない。','手数別無作為抽出と候補の重点抽出を併用。全棋譜での出題率は推定できない。抽出内訳 '+str(dict(Counter(x['group'] for x in sample)))])
natural={r['id'] for r in sample if r['group'].endswith('+')}
def trials(t):return [r for i in sorted(ids) for r in D[i,t]]
def agreement(rs,group):
    return rate([r['best']==ref[r['id']] for r in rs if r['best'] and r['id'] in group and r['id'] in ref])
table('秒|有効初手|合法5候補|最多手の占有率¹|全回一致局面|60秒多数と一致|手数別抽出|重点・補充')
for t,n in B.items():
    rs=trials(t)
    counts=[mode(D[i,t])[0][1] for i in ids if all(r['best'] for r in D[i,t])]
    row(t/1000,sum(bool(r['best']) for r in rs),sum(bool(r['c']) for r in rs),pct(sum(counts),len(counts)*n),pct(counts.count(n),100),*[agreement(rs,g) if t!=60000 else '—' for g in (ids,natural,ids-natural)])
out.append('\n¹ 初手が全回有効な局面で集計。60秒比較は有効な試行単位で集計。')
table('秒|探索実測ms中央値²|深さ中央値|ノード中央値|同一局面の評価幅 中央 / P90|60秒との絶対差 中央 / P90')
def cp(r):return r['c'][0]['score'] if r['c'] and r['c'][0]['score_type']=='cp' else None
for t,n in B.items():
    rs=trials(t);delta=[];ranges=[]
    for i in sorted(ids):
        vals=[cp(r) for r in D[i,t] if cp(r)!=None]
        if len(vals)==n:ranges.append(max(vals)-min(vals))
        base=[cp(r) for r in D[i,60000] if cp(r)!=None and r['best']==ref.get(i)]
        if len(base)>=2:delta.extend(abs(v-median(base)) for v in vals)
    row(t/1000,med([r['actual_ms'] for r in rs]),med([r['c'][0]['depth'] for r in rs if r['c']]),med([r['stats']['nodes'] for r in rs if 'nodes' in r['stats']]),spread(ranges),spread(delta) if t!=60000 else '—')
out.append('\n² 探索呼び出しから合法性検査まで。評価は各探索の最善値、詰みを除く。60秒側は多数手の評価値の中央値。')
lens=[2,3,5,10,15,20]
table('秒|最善PV長中央値|'+ '|'.join(str(k)+'手一致' for k in lens)+'|別候補の応手一致')
for t in B:
    if t==60000:continue
    pv={k:[] for k in lens};alt=[];length=[]
    for r in trials(t):
        if not r['c']:continue
        i=r['id'];a=r['c'][0]['pv'];length.append(len(a))
        if i not in ref:continue
        for q in D[i,60000]:
            if not q['c'] or q['best']!=ref[i]:continue
            b=q['c'][0]['pv']
            if a[0]==b[0]:
                for k in lens:
                    if min(len(a),len(b))>=k:pv[k].append(a[:k]==b[:k])
            other={x['move']:x['pv'][1] for x in q['c'][1:] if len(x['pv'])>=2}
            alt.extend(x['pv'][1]==other[x['move']] for x in r['c'][1:] if x['move'] in other and len(x['pv'])>=2)
    row(t/1000,med(length),*[rate(pv[k]) for k in lens],rate(alt))
out.append('\n同じ初手かつ双方に必要な長さがある全ペアで先頭から完全一致を集計。別候補は双方の2〜5位で共通する手の直後を比較。分岐の違いだけで誤りとは判断できず、途中局面の独立再解析は未実施。')
table('秒|仮採用試行|うち60秒でも採用かつ初手一致³|60秒採用の取り逃し率³|仮採用後に初手変更³')
for t in B:
    if t==60000:continue
    rs=[r for r in trials(t) if r['screen']!=None and r['id'] in screen]
    pos=[r for r in rs if r['screen']]
    true=[r for r in rs if screen[r['id']]]
    hit=sum(screen[r['id']] and r['best']==ref[r['id']] for r in pos)
    row(t/1000,sum(bool(r['screen']) for r in trials(t)),pct(hit,len(pos)),pct(len(true)-hit,len(true)),rate([r['best']!=ref[r['id']] for r in pos]))
out.extend(['',f'³ 前回の仮選別。最善値−800〜1200、差200〜1000、最善は駒取り以外、上位4手に複数の駒種、各2手以上の通常評価。60秒で多数手と採否が2回以上揃った{len(screen)}局面中、採用は{sum(screen.values())}局面。比較率は双方判定可能な試行に限定。取り逃しには初手変更も含む。','繰り返しは同一局面に依存するため、試行数を独立標本数と解釈しない。多段階方式の検証・本番反映は対象外。'])
s='\n'.join(out)+'\n'
Path('report.md').write_text(s)
if os.getenv('GITHUB_STEP_SUMMARY'):
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write(s)
print('REPORT_BEGIN\n'+s+'REPORT_END')
