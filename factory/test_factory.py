import unittest,random
from analyse import normal,shogi,flip
from select_questions import select,rate

class FactoryTest(unittest.TestCase):
    def fixture(self,a=400):
        rng=random.Random(822)
        b=shogi.Board()
        for i in range(35):b.push(rng.choice(list(b.legal_moves)))
        moves=[u for u in b.legal_moves if not b.piece_at(u.to_square)]
        c=[]
        for i,u in enumerate(moves[::max(1,len(moves)//5)][:5]):
            p=shogi.Board(b.sfen());pv=[]
            for j in range(15+i):
                pv.append(u.usi());p.push(u)
                if not list(p.legal_moves):break
                u=rng.choice(list(p.legal_moves))
            c.append(dict(score_type='cp',score=a-300*i,pv=pv,move=pv[0]))
        return ['game',36,b.sfen(),c[1]['move'],None,c,c]
    def test_rate(self):
        for cp,expected in [(0,50),(100,54.157),(500,69.7059),(1000,84.1131),(-500,30.2941)]:
            self.assertAlmostEqual(rate(cp),expected,places=3)
        self.assertAlmostEqual(rate(1000)+rate(-1000),100,places=4)
    def test_pv(self):
        r=self.fixture()
        q,groups=select(r)
        self.assertEqual(q['ms'],30000)
        self.assertIn('shura',groups)
        self.assertEqual(q['sfen'].split()[1],'b')
        for a,b in zip(q['lines'],r[-1]):
            self.assertEqual(list(map(flip,a['pv'])),b['pv'])
        self.assertIn('general',groups)
        self.assertEqual(q['win_rate'],rate(q['eval_black']))
        for line in q['lines']:self.assertEqual(line['rate'],rate(line['cp']))
        self.assertEqual(q['candidates'],[[l['pv'][0],l['rate']] for l in q['lines'] if l['pv'][0] in {c[0] for c in q['candidates']}])
    def test_no_shallow(self):
        r=self.fixture();r[-1]=None;self.assertIsNone(select(r))
    def test_no_neutral(self):
        for v in (-29,0,29):
            q=select(self.fixture(v))
            self.assertTrue(not q or 'shura' not in q[1])
    def test_bad_line(self):
        r=self.fixture();r[-1][3]['pv'][1]=r[-1][3]['pv'][0]
        with self.assertRaises(ValueError):select(r)

if __name__=='__main__':unittest.main()
