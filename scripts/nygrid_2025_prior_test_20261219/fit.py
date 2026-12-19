"""Run the original monthly Stage 1 code in isolation with a shifted prior.
The coordinate origin, original load box, penalty scales, month-end targets,
Jacobian and all feasibility constraints are frozen to the existing Stage 1.
"""
from base import *
from prior import map_rows,adjust_units
from replay_ac import export
import importlib.util
SCR=CACHE/'qp1'
def prepare():
    SCR.mkdir(exist_ok=True)
    z,u,d,b=data()
    center=np.load(CACHE/'spatial.npy')@map_rows(b['gi'],len(b['bus']))
    dp=center-b['x']
    check(dp.sum(1),0)
    shift=np.c_[dp,np.load(CACHE/'dl.npy'),np.zeros_like(d['ext0'])]
    np.save(SCR/'center.npy',shift)
    # A byte-pinned copy of the archived untracked solver goes into scratch.
    # Only change the prior linear term and redirect the output path.
    src=SRC/'solve.py'
    assert sha(src)=='eadec8ba544ed78d28edd343ff725b82fdae3c03e9eaf8f3234527ef0410648f'
    text=src.read_text(encoding='utf8')
    find='prob=cb.DefaultSolver(P,np.zeros(P.shape[0]),A,y,cones,opt)'
    out="dest=O2/f'qp/{arm}_{mon:02d}.npz'"
    assert text.count(find)==text.count(out)==1
    text=text.replace(find,"""center=np.load(Path(__file__).with_name('center.npy'))[ix]
    assert center.shape==lo.shape and (lo-center).max()<1e-5 and (center-up).max()<1e-5
    q=np.zeros(P.shape[0])
    q[:nf]=-P.diagonal()[:nf]*center.ravel()[use]/100
    prob=cb.DefaultSolver(P,q,A,y,cones,opt)""")
    text=text.replace(out,"dest=Path(__file__).with_name(f'prior_{mon:02d}.npz')")
    (SCR/'shifted.py').write_text(text,encoding='utf8')
def one(m):
    spec=importlib.util.spec_from_file_location('shifted',SCR/'shifted.py')
    variant=importlib.util.module_from_spec(spec);spec.loader.exec_module(variant)
    return variant.solve((m,'curve_link','direct',10.,22.,1.,.02))
def assemble():
    z,u,d,b=data();ok=z['eligible'];upper=u['upper']
    x=b['x'].copy();dl=np.zeros_like(d['load0']);de=np.zeros_like(d['ext0'])
    for m in range(1,13):
        q=np.load(SCR/f'prior_{m:02}.npz');ix=q['hours']
        check(ix,np.flatnonzero(ok&(z['month']==m)))
        x[ix]=q['gen'];dl[ix]=q['dl'];de[ix]=q['de']
    for labels,delta in [(d['load_group'],dl),(d['ext_group'],de)]:
        for k in np.unique(labels):check(delta[:,labels==k].sum(1),0)
    assert np.max(abs(dl[ok])-.2*d['load0'][ok])<1e-5
    assert np.max(abs(de[ok])-np.minimum(.12*d['ext_cap'],400.))<1e-5
    p=np.load(CACHE/'spatial.npy')
    for k in range(x.shape[1]):
        ix=np.flatnonzero(b['gi']==k)
        cap=upper[:,ix]
        if k>=x.shape[1]-2:
            p[:,ix]=x[:,k,None]*cap/np.maximum(cap.sum(1)[:,None],1.e-14)
        else:
            p[:,ix]=adjust_units(p[:,ix],cap,x[:,k]-p[:,ix].sum(1))
    p[~ok]=u['combined'][~ok]
    check(p@map_rows(b['gi'],len(b['bus'])),x)
    check(p[ok].sum(1),z['required'][ok])
    assert (abs(p)-upper).max()<1.e-6
    pumps=np.maximum(-x[:,-2:],0)
    E=np.cumsum(z['eta']*pumps-np.maximum(x[:,-2:],0),axis=0)
    check(E[z['hour']==23],0)
    assert E.min()>-1.e-5 and (E-[12000,2640]).max()<1.e-5
    for m in range(1,13):
        use=z['month']==m
        check(pumps[use].sum(0),z['ps_pump'][m-1])
        check(np.maximum(x[use,-2:],0).sum(0),z['ps_gross'][m-1])
        for k in z['source_plant']:
            sel=b['pid']==k
            check((x[use][:,sel]-b['x'][use][:,sel]).sum(),0)
    export('fit',p,dl,de,pumps)
    print('Stage 1 balances, bounds, storage and monthly energy passed')
if __name__=='__main__':
    if 'assemble' not in sys.argv:
        prepare()
        with ProcessPoolExecutor(max_workers=5) as pool:
            for log in pool.map(one,range(1,13)):print(log,flush=True)
    assemble()
