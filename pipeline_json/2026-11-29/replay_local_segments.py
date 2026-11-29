"""CPU work/semantics study; run with a MOON workspace containing the listed snapshots."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch


def digest(array):
    data = np.asarray(array, dtype="<i4", order="C")
    return hashlib.sha256(data.tobytes()).hexdigest()


def replay(top, dem, rem, order, rank, width):
    """Decide from placement and input counts; never read reference output here."""
    ranks, experts = dem.shape
    epn = experts // ranks
    # Recover the Greedy source for this diagnostic. A device implementation
    # would record it on a positive move, as the DSL does, not rescan order.
    compact = np.full((ranks, epn), -1, dtype=int)
    copy_list = np.full((ranks, epn), -1, dtype=int)
    observed_sources = 0
    for dst in range(ranks):
        registered = np.flatnonzero(order[:,dst] >= 2)
        if len(registered):
            homes = np.unique(registered//epn)
            assert len(homes) == 1
            observed_sources += 1
            src = int(homes[0]); nrep = 0
            for j in range(epn):
                if order[src*epn+j,dst] >= 2:
                    compact[dst,j] = nrep
                    copy_list[dst,nrep] = src*epn+j
                    nrep += 1
    dense = (order >= 2).cumsum(axis=0)-1
    for expert, dst in np.argwhere(order>=2):
        assert compact[dst,expert%epn] == dense[expert,dst]
    predicted = np.full(len(top), -1, dtype=np.int32)
    stats = dict(global_split_routes=0, local_split_routes=0, mixed_chunk_routes=0,
                 global_split_local_rows=0, local_split_rows=0, mixed_chunk_expert_pairs=0)
    fallback_chunks = set()
    for e in range(experts):
        idx = np.flatnonzero(top == e)
        if not len(idx):
            continue
        hosts = sorted(np.flatnonzero(order[e] > 0), key=lambda d: order[e,d])
        preference = hosts + [d for d in range(ranks) if d not in hosts]
        base = sum(int(dem[d,e]) for d in preference[:preference.index(rank)])
        ends = np.cumsum(rem[e,hosts])
        vids = [d*2*epn + (e % epn if order[e,d]==1 else epn+compact[d,e%epn]) for d in hosts]
        assert len(idx) == dem[rank,e] and base+len(idx) <= ends[-1]
        if np.count_nonzero(rem[e]) > 1:
            stats['global_split_routes'] += len(idx)
            stats['global_split_local_rows'] += 1
        # Half-open local interval, including quota-zero registered copies in slot numbering.
        first, last = np.searchsorted(ends, [base, base+len(idx)-1], side='right')
        if first == last:
            predicted[idx] = vids[first]
            continue
        stats['local_split_routes'] += len(idx)
        stats['local_split_rows'] += 1
        chunks,counts = np.unique(idx//width, return_counts=True)
        cursor = 0
        for c,n in zip(chunks,counts):
            positions = idx[cursor:cursor+n]
            lo, hi = np.searchsorted(ends,[base+cursor,base+cursor+n-1],side='right')
            if lo == hi:
                predicted[positions] = vids[lo]
            else:
                stats['mixed_chunk_routes'] += int(n)
                stats['mixed_chunk_expert_pairs'] += 1
                fallback_chunks.add(int(c))
                segs = np.searchsorted(ends,base+cursor+np.arange(n),side='right')
                predicted[positions] = np.asarray(vids)[segs]
            cursor += n
    assert (predicted >= 0).all()
    stats['mixed_chunks'] = len(fallback_chunks)
    stats["receivers_with_registered_replicas"] = observed_sources
    return predicted, copy_list, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('workspace', type=Path)
    ap.add_argument('out', type=Path)
    args = ap.parse_args()
    root = args.workspace.resolve()
    old = root/'agent-team-20261128'
    sys.path[:0] = [str(root/'pypto-gym/ops/pypto_pro/experimental/moonep_plan/tests'),
                    str(old/'dsl-network/moonep_plan_standalone/src')]
    from test_moonep_latest_cpu import Array, H
    from assets.moonep_plan_golden_latest_cpu import golden
    from moonep_golden import RouteShape, make_router_inputs
    board = json.loads((old/'weekly/board-compat.json').read_text())['samples']
    archive = {(s['S'],s['route'],s['rank']):s for s in board if s['impl']=='dsl'}
    assert len(archive)==24
    torch.set_num_threads(1)
    records=[]
    for seed in (42,7,73):
        for s,k,e in ((1024,4,16),(8192,16,112)):
            if seed!=42 and e==16:
                continue
            for route in ('balanced','skewed','extreme'):
                top = make_router_inputs(RouteShape(4,s,k,e),mode=route,seed=seed)[0].numpy().reshape(4,-1)
                dem = np.stack([np.bincount(t,minlength=e) for t in top])
                a=Array((4,e)); a.data=dem.ravel().tolist()
                rem, order, loads = Array((e,8)),Array((e,8)),Array((1,8))
                flag=Array((4,))
                H['_stage_zero_ub'](a,rem,order,loads,Array((1,)),Array((1,)),flag,s*k,0)
                quotas = np.array([[rem[i,d] for d in range(4)] for i in range(e)])
                registration = np.array([[order[i,d] for d in range(4)] for i in range(e)])
                gold=golden(top.reshape(4,s,k).tolist(),e)
                for rank in range(4):
                    y, copy_list, counts=replay(top[rank],dem,quotas,registration,rank,256)
                    assert np.array_equal(y,gold['vtopk'][rank]) and np.array_equal(copy_list,gold['etc'])
                    if seed==42:
                        ref=archive[s,route,rank]
                        assert digest(top[rank])==ref['top_sha'] and digest(y)==ref['hashes'][4] and digest(copy_list)==ref['hashes'][2]
                    records.append(dict(S=s,K=k,E=e,route=route,rank=rank,seed=seed,mode=flag[0],
                                        vtopk_sha=digest(y),etc_sha=digest(copy_list),input_sha=digest(top[rank]),**counts))
                print(seed,s,route,'exact',flush=True)
    args.out.write_text(json.dumps(records,indent=2)+'\n')

if __name__=='__main__':
    main()
