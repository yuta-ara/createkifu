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

if __name__=='__main__':unittest.main()
