"""Export the data-prior checks and verify the lecture examples. Use --refresh PROJECT_ROOT only in the research checkout."""
from pathlib import Path
import sys,json,hashlib,shutil
import pandas as pd
import numpy as np
D=Path(__file__).resolve().parent/'data'
def sha(f):
    with f.open('rb') as ins:return hashlib.file_digest(ins,'sha256').hexdigest()
def same(x,y):np.testing.assert_allclose(x,y,rtol=0,atol=1.e-6)
if '--refresh' in sys.argv:
    root=Path(sys.argv[sys.argv.index('--refresh')+1]).resolve()
    O=root/'output'; X=O/'nygrid_2025_observed_joint_20261216'; C=X/'cems'
    extra = {
        'bus_allocation.csv': O/'nygrid_2025_inputs/model/bus_allocation.csv',
        'generator_fuel_map.csv': O/'nygrid_2025_joint_energy_20261216/generator_fuel_map.csv',
        'cems_01.json': C/'qp/cems_01.json',
        **{f:C/f for f in ['expansion_point_check.csv','rates.csv','conversion.csv','source_checks.json']},
    }
    for name,source in extra.items():
        shutil.copyfile(source,D/name)
    z=np.load(O/'nygrid_2025_joint_energy_20261216/data/schedule.npz')
    sp=np.load(X/'plans/spatial.npz')
    bus=pd.read_csv(D/'bus_allocation.csv').set_index('bus_id')
    w=bus.loc[sp['load_bus'],'weight'].copy()
    w.loc[[41,42,81,82]]=[.60,.40,.35,.65]
    q=z['eligible']
    assert q.sum()==8651
    same(sp['load0'][q],z['load'][q][:,sp['load_group']-1]*w.values)
    a=pd.read_csv(X/'load_anchor/examples_hourly.csv')
    assert np.array_equal(a.timestamp_utc,z['utc'])
    a=a[['hour_index','timestamp_utc','local_timestamp','J','K','AC_eligible','curve_link_bus81_mw','curve_link_bus82_mw','curve_link_bus79_pct']].copy()
    a['prior81']=.35*a.J;a['prior82']=.65*a.J
    a.columns=['hour','utc','local','J','K','valid','stage1_81','stage1_82','stage1_79pct','prior81','prior82']
    same((a.stage1_81+a.stage1_82)[q],a.J[q])
    a.to_csv(D/'priors.csv',index=False)
    from scipy.io import loadmat
    details=[]
    for arm in ['curve_link','ramp_only','cems','cems9']:
        p=loadmat(X/f'plans/{arm}.mat',simplify_cells=True,variable_names=['pg'])['pg']/z['gamma']
        for h in range(3709,3717):details.append((arm,h+1,z['utc'][h],*p[h,[248,249]],p[h,[248,249]].sum()))
    pd.DataFrame(details,columns=['case','hour','utc','unit1','unit2','total']).to_csv(D/'bowline_units.csv',index=False)
    paths=[root/'scripts'/X.name/f for f in ['solve.py','proposal.py','cems_plan.py','cems_source.py','assemble.py','expansion_point_check.py']]
    paths+=[root/'scripts/nygrid_2025_dispatch'/f for f in ['build_dispatch.py','build_dispatch_priors.py','build_fleet.py']]
    paths+=[root/'scripts/nygrid_2025_inputs'/f for f in ['build_operating_inputs.py','generation_priors.py']]
    paths+=[O/'nygrid_2025_moses_repair/generation/generation_policy.json',O/'nygrid_2025_western_audit/boundary_actuals/source_audit_receipt.json',X/'load_anchor/examples_hourly.csv',X/'plans/spatial.npz',C/'anchors.npz',O/'nygrid_2025_joint_energy_20261216/data/schedule.npz']
    paths+=list(extra.values())
    files={k:sha(D/k) for k in list(extra)+['priors.csv','bowline_units.csv']}
    (D/'supplement.json').write_text(json.dumps(dict(project={str(k.relative_to(root)):sha(k) for k in paths},files=files),indent=2))
for k,h in json.loads((D/'supplement.json').read_text())['files'].items():assert sha(D/k)==h
t=pd.read_csv(D/'priors.csv')
print(t.query('hour in [4518,4519]').to_string(index=False))
print(pd.read_csv(D/'bowline_units.csv').query('hour==3713').to_string(index=False))
p=pd.read_csv(D/'expansion_point_check.csv').query("interface=='POOLED_7'")
assert p.n.eq(60557).all()
for row in p.query("schedule in ('curve_link','cems')").itertuples():
    g=pd.read_csv(D/'stages.csv').query("period=='Annual' and arm==@row.schedule").iloc[0]
    same([row.ac_minus_P32_mae_MW,row.ac_minus_P32_rmse_MW],[g.MAE_MW,g.RMSE_MW])
a=pd.read_csv(D/'generator_fuel_map.csv')
print(a.mapping_method.value_counts())
print('Fossil and nuclear records',a.fuel_category.isin(['Combined Fossil','Nuclear']).sum())
print('Ramp-limited entries',pd.read_csv(D/'rates.csv').binding_proxy.sum())
print('Verified supplementary sources and common annual errors.')
