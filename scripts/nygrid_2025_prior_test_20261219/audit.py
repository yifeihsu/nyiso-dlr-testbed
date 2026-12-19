"""Extra descriptive diagnostics, separate from targets. Run after the monthly replays."""
from metrics import *
def guard():
    z,u,d,b=data()
    scope=pd.read_csv(J/'annual_comparison.csv')
    cv=pd.read_csv(O/'cems/conversion.csv')
    omitted=set(cv.loc[cv.scale_source.eq('EIA_annual'),'plant_id'])
    valid=scope.scope.eq('annual_guard')&scope.fuel.eq('Combined Fossil')&~scope.plant_id.isin(omitted)
    g=scope.loc[valid,['plant_id','name','energy']].copy()
    assert len(g)==36
    active=pd.read_csv(O/'cems/groups.csv')
    g['CEMS']=g.plant_id.isin(active.loc[active.active,'plant_id'])
    cases=['locked','epa','both','curve_link','fit','cems','units']
    rows=[]
    for case in cases:
        p=schedule(case,z)[0];ann=pd.Series(p.sum(0),index=u['plant']).groupby(level=0).sum()
        g[case]=g.plant_id.map(ann)
        if case=='locked':check(g[case],scope.loc[valid,'joint'])
        assert g[case].notna().all()
        for sample,t in [('all',g),('with_CEMS',g[g.CEMS]),('without_CEMS',g[~g.CEMS])]:
            diff=t[case]-t.energy
            rows.append(dict(case=case,scope=sample,n=len(t),reported_GWh=t.energy.sum()/1000,
                  modeled_GWh=t[case].sum()/1000,abs_error_GWh=abs(diff).sum()/1000,MAE_GWh=abs(diff).mean()/1000))
    g.to_csv(OUT/'annual_fossil.csv',index=False)
    s=pd.DataFrame(rows);print(s[s.scope=='all'].round(2).to_string(index=False))
    s.to_csv(OUT/'annual_fossil_scores.csv',index=False)
    load=[]
    for tag in ['locked','both','curve_link','fit']:
        dl=schedule(tag,z)[1]
        valid=z['eligible']
        idx=np.where(valid)[0]
        pairs=np.flatnonzero(valid[1:]&valid[:-1])+1
        for k in np.unique(d['load_group']):
            bs=d['load_group']==k
            v=dl[:,bs];L=z['load'][:,k-1,None]
            a=(v+d['load0'][:,bs])/L
            check(a[valid].sum(1),1)
            load.append(dict(case=tag,zone=chr(64+k),MW_moved_from_original=.5*abs(v[valid]).sum(1).mean(),
                        max_adjacent_share_pp=100*abs(a[pairs]-a[pairs-1]).max()))
    pd.DataFrame(load).to_csv(OUT/'zonal.csv',index=False)
def receipts():
    files=[F/f for f in ['joint.mat','schedule.npz','unit.npz','unit_limits.mat']]
    files+=[J/'annual_comparison.csv',J/'generator_fuel_map.csv',O/'cems/anchors.npz',O/'cems/rates.csv',O/'cems/conversion.csv',O/'cems/groups.csv']
    files+=[O/f'plans/{t}' for t in ['curve.mat','blocks.npz','spatial.npz','locked.mat','curve_link.mat','cems.mat']]
    files+=[O/f'monthly/{tag}_{m:02}.mat' for tag in LEGACY for m in range(1,13)]
    files+=[O/f'jac/direct_{i:02}.npz' for i in range(1,13)]
    files+=[SRC/f for f in ['solve.py','direct_input.m','direct_setup.m','proposal.py','cems_plan.py','expansion_point_check.py']]
    files+=[SRC.parent/'nygrid_2025_dlr_relaxed_20261216'/f for f in ['dlr_ac.m','dlr_control.m']]
    states=[]
    for month in range(1,13):
        first=json.loads((CACHE/'qp1'/f'prior_{month:02d}.json').read_text())
        second=json.loads((CACHE/'units/qp'/f'redispatch_{month:02d}.json').read_text())
        assert second['steps'][-1]['missed']==0
        states.append(dict(month=month,step1=first['status'],step1_gap=first['gap_rel'],
           step1_eq_MW=first['max_equality_MW'],step2=second['steps'][-1]['solver'],step2_gap=second['steps'][-1]['gap'],
           rounds=len(second['steps']),step2_balance_MW=second['balance_MW'],ramp_error=second['max_ramp_error_MW']))
    pd.DataFrame(states).to_csv(OUT/'qp_checks.csv',index=False)
    (OUT/'inputs.json').write_text(json.dumps({p.relative_to(ROOT).as_posix():sha(p) for p in files},indent=2)+'\n',encoding='utf-8',newline='\n')
if __name__=='__main__':guard();receipts()
