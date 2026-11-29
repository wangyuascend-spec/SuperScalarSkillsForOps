import unittest
import numpy as np
from replay_local_segments import replay


class SegmentEdges(unittest.TestCase):
    def test_zero_length_leading_segment_and_segment_end_at_chunk_edge(self):
        dem=np.zeros((4,4),dtype=int); dem[:,0]=[4,4,4,0]
        rem=np.zeros((4,4),dtype=int); rem[0]=[0,2,3,7]
        order=np.eye(4,dtype=int); order[0]=[1,2,3,4]
        for rank,expected,mixed in [(0,[3,3,5,5],0),(1,[5,7,7,7],2),(2,[7,7,7,7],0),(3,[],0)]:
            y,_,st=replay(np.zeros(len(expected),dtype=int),dem,rem,order,rank,2)
            self.assertEqual(y.tolist(),expected); self.assertEqual(st['mixed_chunk_routes'],mixed)

    def test_registered_empty_replica_keeps_its_slot(self):
        dem=np.zeros((4,8),dtype=int); dem[0,1]=2
        rem=np.zeros((8,4),dtype=int); rem[1,1]=2
        order=np.zeros((8,4),dtype=int); order[np.arange(8),np.arange(8)//2]=1
        order[:2,1]=2
        y,table,_=replay(np.array([1,1]),dem,rem,order,0,2)
        self.assertEqual(table[1].tolist(),[0,1]); self.assertEqual(y.tolist(),[7,7])

if __name__=='__main__':
    unittest.main()
