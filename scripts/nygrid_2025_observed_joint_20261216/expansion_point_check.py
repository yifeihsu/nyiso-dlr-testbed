"""Fixed-schedule sensitivity audit. No new dispatch fits or changes to AC results."""
from inputs import O2, D, J, GATES, P32, np, pd, loadmat, check, sha, json
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ProcessPoolExecutor
import proposal

class AuditPaths:
    """Keep new derivatives local to one worker, read all other records as is."""
    def __init__(self, scratch):
        self.scratch = Path(scratch)

    def __truediv__(self, key):
        return self.scratch / Path(key).name if key.startswith('jac/') else O2 / key

def prior_jac(m):
    old = proposal.O2
    try:
        with TemporaryDirectory(prefix='npcc_prior_') as temp:
            proposal.O2 = AuditPaths(temp)
            proposal.work((m, 'locked'))
            return dict(np.load(Path(temp)/f'locked_{m:02d}.npz'))
    finally:
        proposal.O2 = old

def one(m):
    prior=prior_jac(m)
    src={k:dict(np.load(O2/f'jac/{k}_{m:02d}.npz')) for k in ['observed','direct','curve_link']}
    src['locked']=prior
    hrs=prior['hrs'].astype(int); ix=hrs-1
    buses=prior['buses']; nb=len(buses)
    obs=pd.read_csv(P32)
    truth=obs[GATES].values[ix]
    for name,z in src.items():
        path=(D if name=='observed' else O2)/f'monthly/{name}_{m:02d}.mat'
        assert str(z['source_hash'])==sha(path)
        assert np.array_equal(z['hrs'],hrs) and np.array_equal(z['buses'],buses)
    reg=np.load(J/'data/unit.npz')
    rows=reg['gen_rows']-1
    B=(reg['bus'][:,None]==buses).astype(float)
    check(B.sum(1),1)
    blocks=np.load(O2/'plans/blocks.npz')
    check(prior['offset'][:,:nb],blocks['x'][ix]@(blocks['bus'][:,None]==buses))
    check(prior['offset'][:,nb:],0.)
    data=np.load(O2/'cems/data.npz')
    pg=data['x'][ix]
    native=data['rows']
    check(src['curve_link']['offset'][:,:nb],loadmat(O2/f'monthly/curve_link_{m:02d}.mat',
          variable_names=['Pgen'],simplify_cells=True)['Pgen'][:,rows]@B/np.load(J/'data/schedule.npz')['gamma'])
    result={}
    for case in ['direct','curve_link','ramp_only','cems','cems9']:
        if case in ('direct','curve_link'):
            ctrl=src[case]['offset']
            actual=src[case]['pred']
        else:
            run=loadmat(O2/f'monthly/{case}_{m:02d}.mat',simplify_cells=True,
                        variable_names=['hrs','timestamp_utc','solved','Pgen','pred','gamma','plan_hash'])
            assert run['solved'].all() and np.array_equal(run['hrs'],hrs)
            assert np.array_equal(run['timestamp_utc'],obs.timestamp_utc.values[ix])
            assert run['plan_hash']==json.loads((O2/f'plans/{case}.json').read_text())['plan']
            actual=run['pred']
            out=np.load(O2/f'cems/qp/{case}_{m:02d}.npz')
            assert np.array_equal(out['ix'],ix)
            check(out['pg'],run['Pgen'][:,rows[native]]/run['gamma'])
            ctrl=src['curve_link']['offset'].copy()
            ctrl[:,:nb]+=(out['pg']-pg)@B[native]
            check(ctrl[:,:nb],run['Pgen'][:,rows]@B/run['gamma'])
        for name,z in src.items():
            if name==case:continue
            approx=z['pred']+np.einsum('ijk,ik->ij',z['H'],ctrl-z['offset'])
            if (case,name) in [('curve_link','direct'),('direct','observed')]:
                q=np.load(O2/f'qp/{case}_{m:02d}.npz')
                check(approx-truth,q['linear_gap'],1.e-5)
            if name=='curve_link' and case in ['cems','cems9','ramp_only']:
                receipt=json.loads((O2/f'cems/qp/{case}_{m:02d}.json').read_text())
                check(abs(approx-truth).mean(),receipt['linear_mae'])
                check(np.sqrt(np.mean((approx-truth)**2)),receipt['linear_rmse'])
            result[case,name]=np.stack([approx-actual,approx-truth,actual-truth],axis=-1)
    return hrs,result

def main():
    with ProcessPoolExecutor(max_workers=4) as pool:
        rec=list(pool.map(one,range(1,13)))
    h=np.concatenate([r[0] for r in rec])
    assert np.array_equal(h,np.flatnonzero(np.load(J/'data/schedule.npz')['eligible'])+1)
    rows=[]
    for key in rec[0][1]:
        a=np.concatenate([r[1][key] for r in rec])
        for label,take in [('POOLED_7',slice(None)),*zip(GATES,range(7))]:
            v=a[:,take,:].reshape(-1,3)
            assert np.isfinite(v).all()
            z=dict(schedule=key[0],linearized_at=key[1],interface=label,n=len(v))
            for i,field in enumerate(['linear_minus_ac','linear_minus_P32','ac_minus_P32']):
                x=abs(v[:,i])
                z.update({field+'_mae_MW':x.mean(),field+'_rmse_MW':np.mean(x*x)**.5,
                          field+'_p95_MW':np.quantile(x,.95),field+'_max_MW':x.max()})
            rows.append(z)
    results=pd.DataFrame(rows)
    dest=O2/'cems/expansion_point_check.csv'
    results.to_csv(dest,index=False)
    print(results.query("interface=='POOLED_7'").iloc[:,[0,1,3,4,5,6,7,8,9,12,13]].round(5).to_string(index=False))

if __name__=='__main__':
    main()
