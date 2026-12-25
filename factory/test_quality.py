import unittest
from quality import *
from reselect import validate
from test_factory import FactoryTest as Fixture

class QualityTest(unittest.TestCase):
    def test_rook_takes_pawn(self):
        # A rook may take the pawn in front of it even under a silver's protection.
        b=s.Board('8k/9/3s5/4p4/4R4/9/9/9/4K4 b - 35')
        f=features(b,dict(move='5e5d',pv=['5e5d','6c5d','5i5h']),None,attacked(b))
        self.assertEqual(f['take'],100)
        self.assertTrue(f['risk'])
        self.assertFalse(f['free'])
    def test_silver(self):
        b=s.Board('l4k1nl/1r2g1gb1/p1ns1s1p1/2p1ppP1p/1p1p3P1/2PSPS3/PP1G1P2P/2G4R1/LNBK3NL b 2P 39')
        danger=attacked(b)
        f=features(b,dict(move='6f7g',pv=['6f7g','8b8a','7g6f']),None,danger)
        self.assertTrue(f['escape'] and f['quiet'])
        d=dict(f,escape=False,saved=set(),move='3d3c+')
        self.assertIsNone(assess([f,d,d,d],range(4),[350,0,-10,-20],'6f7g','6f7g',danger))
    def test_exclude_shallow(self):
        r=Fixture().fixture();r[-1]=None
        self.assertIsNone(select4(r))
    def test_evidence(self):
        x=dict(step=2,check=False,net=0,value=0,prom=False)
        a=dict(path=[None,x]);d=dict(path=[None,{**x,'check':True}])
        self.assertEqual(evidence(a,d),(2,'check'))
        self.assertEqual(evidence(a,a),(None,None))

    def test_exchange(self):
        b=s.Board('8k/9/3s5/4p4/3GR4/9/9/9/4K4 b - 35')
        m=['5e5d','6c5d','6e5d','1a1b','5i5h']
        a=features(b,dict(move=m[0],pv=m),None,attacked(b))
        self.assertTrue(a['contacted'])
        self.assertEqual(a['cost']['local'],-450)
        self.assertIsNone(cost(a['path'][:3])['end'])
        self.assertEqual(a['cost']['end'],-450)
        d=dict(saved={a['src']},take=0)
        for net,tag in [(0,'risky_capture'),(-800,'minimize')]:
            ex=compare(a['path'],[dict(e,net=net,plain=net) for e in a['path']])
            tags=exchange_tags(a,d,ex,300,True,'material')
            self.assertIn(tag,tags)
            if net<0:self.assertNotIn('risky_capture',tags)
        self.assertIsNone(compare(a['path'][:3],a['path']))
    def test_declined(self):
        b=s.Board('8k/9/3s5/4p4/4R4/9/9/9/4K4 b - 35')
        f=features(b,dict(move='5e5d',pv=['5e5d','1a1b','5d5e']),None,attacked(b))
        self.assertTrue(f['exposed'] and not f['paid'])
        self.assertEqual(exchange_tags(f,f,None,400,False,None),['not_taken'])
    def test_drop(self):
        b=s.Board('8k/9/3s5/9/9/9/9/9/4K4 b S 35')
        f=features(b,dict(move='S*5d',pv=['S*5d','6c5d','5i5h','1a1b']),None,attacked(b))
        self.assertTrue(f['paid'])
        self.assertEqual(f['cost']['end'],-450)
        ex=compare(f['path'],[dict(e,net=0,plain=0) for e in f['path']])
        self.assertIn('sacrifice',exchange_tags(f,dict(saved=set(),take=0),ex,400,True,'prevention'))
        self.assertNotIn('sacrifice',exchange_tags(f,dict(saved=set(),take=0),ex,400,False,'material'))
    def test_short_contrast(self):
        b=s.Board('8k/9/3s5/4p4/3GR4/9/9/9/4K4 b - 35')
        def line(pv):return features(b,dict(move=pv[0],pv=pv),None,attacked(b))
        a=line(['5e5d','6c5d','6e5d','1a1b','5i5h'])
        a['open']=(5,'deflection')
        d=line(['5e4e','1a1b','5i5h'])
        self.assertIsNone(proof(a,d))
    def test_no_future_recovery(self):
        a=dict(path=[dict(net=0,step=i,value=0) for i in range(1,8)],paid=False,
               exposed=False,kind=s.SILVER,cost=dict(low=-450))
        a['path'][4].update(value=300,piece=1)
        a['path'][0].update(piece=1)
        result=exchange_tags(a,dict(take=0),dict(temporary=False,best=0,delta=0,at=5),0,False,None)
        self.assertNotIn('recover',result)
    def test_pinned(self):
        b=s.Board('3k5/9/3s5/4R4/9/9/9/9/3LK4 w - 36')
        self.assertFalse(capture(b,s.WHITE,s.SQUARE_NAMES.index('5d')))
    def test_gold_cleanup(self):
        # 4g5g removes a promoted pawn which otherwise simply takes the gold.
        b=s.Board('8k/9/9/9/9/9/4+pG3/9/4K4 b - 37')
        def line(pv):return features(b,dict(move=pv[0],pv=pv),None,attacked(b))
        a=line(['4g5g','1a1b','5g5f'])
        d=line(['5i4i','5g4g','4i3i'])
        self.assertTrue(a['free'])
        self.assertTrue(a['contacted'])
        for t in (2,3):
            self.assertIsNone(capture_decision(a,d,[],t,'material',True,None,.27,.32,d['move'],None))
    def test_competing_capturers(self):
        b=s.Board('8k/9/9/9/9/9/4+pG3/5S3/4K4 b - 37')
        def line(pv):return features(b,dict(move=pv[0],pv=pv),None,attacked(b))
        a=line(['4g5g','1a1b','5g5f'])
        d=line(['4h5g','1a1b','5g5f'])
        for direct,result in [(False,None),(True,'choice_of_capturer')]:
            self.assertEqual(capture_decision(a,d,[],3,'fork',direct,None,.3,.31,None,None),result)
    def test_keep_costly_rook(self):
        b=s.Board('8k/9/3s5/4p4/3GR4/9/9/9/4K4 b - 35')
        def line(pv):return features(b,dict(move=pv[0],pv=pv),None,attacked(b))
        a=line(['5e5d','6c5d','6e5d','1a1b','5i5h'])
        d=line(['5e4e','1a1b','5i5h'])
        self.assertEqual(capture_decision(a,d,[],3,'fork',True,None,.16,.4,None,None),'costly_trade')
        self.assertEqual(capture_decision(a,d,['risky_capture'],3,'fork',True,None,.16,.4,None,None),'sacrifice')
if __name__=="__main__":unittest.main()
