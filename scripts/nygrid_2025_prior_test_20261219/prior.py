"""Build spatial priors without using the target month's interface observations.
All hour numbers in archived inputs are one-based. Numerical arrays are zero-based.
"""
from base import *
from scipy.sparse import csr_matrix

def map_rows(ids,n):
    k=np.flatnonzero(ids>=0)
    return csr_matrix((np.ones(len(k)),(k,ids[k])),shape=(len(ids),n))

def smooth(x):
    return pd.DataFrame(x).rolling(24,min_periods=1,center=True).mean().to_numpy()

def transfer(z,Y):
    # Each pair of adjacent calendar months shares a training exclusion.
    # Cross-fading the two admissible models avoids jumps at month boundaries.
    h=z['hour'];m=z['month'];n=len(m);ok=z['eligible']
    basis=np.c_[np.ones(n),np.sin(2*np.pi*np.arange(n)/n),np.cos(2*np.pi*np.arange(n)/n),
                np.sin(2*np.pi*h/24),np.cos(2*np.pi*h/24)]
    L=smooth(z['load'])
    pred=np.zeros_like(Y);wgt=np.zeros(n)
    for j in range(1,13):
        k=j%12+1
        train=ok&(m!=j)&(m!=k)
        X=np.c_[basis,(L-L[train].mean(0))/L[train].std(0)]
        R=np.eye(X.shape[1])*(.10*train.sum());R[0,0]=0.
        A=X[train]
        fit=np.linalg.solve(A.T@A+R,A.T@Y[train])
        for month in (j,k):
            ix=np.flatnonzero(m==month)
            assert not train[ix].any()
            w=(.5+np.arange(len(ix)))/len(ix)
            if month==k:w=1-w
            pred[ix]+=w[:,None]*(X[ix]@fit)
            wgt[ix]+=w
    check(wgt,1)
    pred[~ok]=0
    return pred

def clamp_sum(y,upper,total):
    """Weighted capped simplex projection, diagonal variance proportional to capacity."""
    cap=np.maximum(0,upper)
    y=np.clip(y,0,cap)
    lo=np.full(len(total),-1.0);hi=-lo
    for _ in range(38):
        mid=.5*(lo+hi)
        q=np.clip(y+mid[:,None]*cap,0,cap)
        low=q.sum(1)<total
        lo[low]=mid[low];hi[~low]=mid[~low]
    check(q.sum(1),total)
    return q

def adjust_units(pg,cap,delta):
    room=np.maximum(0,np.where(delta[:,None]>0,cap-pg,pg))
    return np.clip(pg+room*(delta/np.maximum(1.e-12,room.sum(1)))[:,None],0,cap)

def build():
    z,u,d,b=data()
    ok=z['eligible'];g=float(z['gamma']);upper=u['upper'];gid=z['groupid']
    x=loadmat(F/'joint.mat',variable_names=['pg'])['pg']/g
    A=np.load(O/'cems/anchors.npz')
    assert np.array_equal(A['gen_rows'],u['gen_rows']) and np.array_equal(A['utc'],z['utc'])
    net=A['net'];ids=A['groupid']
    eb=map_rows(ids,net.shape[1])
    bm=map_rows(b['gi'],len(b['bus']))
    check(x@bm,b['x'])
    # One net-output proxy per connected group. Cross-fuel groups enter once.
    # Move half the confidence-weighted distance, then restore every pool total.
    epa=x.copy()
    for group in range(net.shape[1]):
        rows=np.flatnonzero(ids==group)
        cap=upper[:,rows];p=x[:,rows]
        total=p.sum(1);target=np.clip(net[:,group],0,cap.sum(1))
        step=np.where(np.isfinite(target)&ok,.5*A['group_confidence'][group]*(target-total),0.)
        epa[:,rows]=adjust_units(p,cap,step)
    for k in range(56):
        rows=np.flatnonzero(gid==k)
        if not np.any(ids[rows]>=0):continue
        epa[:,rows]=clamp_sum(epa[:,rows],upper[:,rows],x[:,rows].sum(1))
    epa[~ok]=x[~ok]
    # Training schedules are the within-month share fits BEFORE month-end links.
    # Fit relative load shares and dispatch adjustments by bus for the four
    # multi-bus thermal / hydro pools. No direct P-32 values enter these features.
    obs=loadmat(O/'plans/curve.mat',variable_names=['load_delta','pg'])
    L=z['load'][:,d['load_group']-1]
    sh=obs['load_delta']/g/L
    old=b['x']; gg=obs['pg']/g@bm
    cap=b['cap'];pools=np.array([gid[np.where(b['gi']==i)[0][0]] for i in range(old.shape[1])])
    sel=(pools>=0)&(pools<4)
    preds=transfer(z,np.c_[sh,gg[:,sel]-old[:,sel]])
    dl=preds[:,:sh.shape[1]]*L
    for key in np.unique(d['load_group']):
        rows=d['load_group']==key
        factor=abs(dl[:,rows])/np.maximum(d['load0'][:,rows]*.20,1.e-10)
        dl[:,rows]/=np.maximum(1,factor.max(1))[:,None]
        check(dl[:,rows].sum(1),0)
    assert np.max(np.abs(dl[ok])-.2*d['load0'][ok])<1.e-5
    # Shrink the transferred generation signal by half before projection.
    y=epa@bm
    proposed=y.copy()
    proposed[:,sel]+=.50*preds[:,sh.shape[1]:]
    for k in range(4):
        ii=pools==k
        proposed[:,ii]=clamp_sum(proposed[:,ii],cap[:,ii],y[:,ii].sum(1))
    spatial=epa.copy()
    for i in np.where(sel)[0]:
        jj=np.flatnonzero(b['gi']==i)
        spatial[:,jj]=adjust_units(epa[:,jj],upper[:,jj],proposed[:,i]-y[:,i])
    spatial[~ok]=x[~ok]
    check(spatial@bm,proposed)
    metrics=[]
    for name,p in [('original',x),('epa',epa),('spatial',spatial)]:
        for k in range(56):
            ix=gid==k
            check(p[:,ix].sum(1),x[:,ix].sum(1))
        check(p[:,gid<0],x[:,gid<0]);check(p[~ok],x[~ok])
        check(p[ok].sum(1),z['required'][ok])
        assert np.max(abs(p)-upper)<1e-6 and np.min(p[:,gid>=0])>-1e-6
        fit=p@eb;mask=(A['quality']==1)&(net>0)&ok[:,None]
        assert mask.sum()==302002
        err=fit[mask]-net[mask]
        metrics.append(dict(prior=name,group_MAE=abs(err).mean(),group_RMSE=np.mean(err**2)**.5,
             offline_TWh=fit[(A['quality']==3)&(net==0)&ok[:,None]].sum()/1.e6,
             unit_movement_MW=.5*abs(p[ok]-x[ok]).sum(1).mean()))
        np.save(CACHE/f'{name}.npy',p)
    np.save(CACHE/'dl.npy',dl)
    frame=pd.DataFrame(metrics)
    frame.to_csv(OUT/'generation.csv',index=False);print(frame)
    print('load MW moved',.5*abs(dl[ok]).sum(1).mean(),flush=True)

def screen():
    z,u,d,b=data();ok=z['eligible'];m=z['month'];dl=np.load(CACHE/'dl.npy')
    ix0=np.load(CACHE/'jac01.npz')['buses']
    bus=map_rows(np.searchsorted(ix0,u['bus']),len(ix0))
    net={k:np.load(CACHE/f'{k}.npy')@bus for k in ('original','epa','spatial')}
    cases=[('baseline','original',0),('load','original',1),('CEMS','epa',0),
           ('generation','spatial',0),('CEMS_load','epa',1),('both','spatial',1)]
    err={k:np.full((8760,7),np.nan) for k,_,_ in cases}
    for mon in range(1,13):
        h=np.load(CACHE/f'jac{mon:02}.npz')
        assert h['source_hash']==sha(O/f'monthly/locked_{mon:02}.mat')
        check(ix0,h['buses']);ix=h['hrs']-1
        for key,g,l in cases:
            delta=np.c_[net[g][ix]-net['original'][ix],l*dl[ix]]
            err[key][ix]=h['pred']-d['target'][ix]+np.einsum('ijk,ik->ij',h['H'][:,:,:delta.shape[1]],delta)
    rows=[]
    for key,a in err.items():
        for label,mons in [('year',range(1,13)),('winter',[1,2,12]),('summer',[6,7,8])]+[(str(i),[i]) for i in range(1,13)]:
            v=a[ok&np.isin(m,mons)]
            assert np.isfinite(v).all()
            for k,gate in enumerate(NAMES+['all']):
                f=v[:,k] if k<7 else v
                rows.append(dict(case=key,period=label,gate=gate,MAE=abs(f).mean(),RMSE=np.mean(f**2)**.5))
    f=pd.DataFrame(rows)
    f.to_csv(OUT/'linear_screen.csv',index=False)
    print(f.query("gate=='all' and period in ('year','winter','summer')").round(2).to_string(index=False))
if __name__=='__main__':
    build();screen()
