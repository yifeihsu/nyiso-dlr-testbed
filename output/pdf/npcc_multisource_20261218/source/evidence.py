"""Recalculate all paired metrics for the Moses Repair weekly report.
pandas and NumPy suffice on the supplied extracts. --refresh PROJECT_ROOT
additionally needs the original simulation outputs and scipy.
"""
from pathlib import Path
import hashlib, sys, shutil, json
import numpy as np
import pandas as pd
here=Path(__file__).resolve().parent
D=here/'data'
D.mkdir(exist_ok=True)
G=['dysinger','west_central','total_east','moses_south','central_east_vc','upny_coned','spr_dun']
labels=['Dysinger East','West Central','Total East','Moses South','Central East - VC','UPNY-ConEd','SPR/DUN-South']
def check(x,y,tol=1e-6):
    np.testing.assert_allclose(x,y,rtol=0,atol=tol)
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def refresh(root):
    from scipy.io import loadmat
    out=root/'output'
    X=out/'nygrid_2025_observed_joint_20261216'
    E=out/'nygrid_2025_east_p0_p1'
    W=out/'nygrid_2025_western_replay_20261216'
    J=out/'nygrid_2025_joint_energy_20261216'
    C=X/'cems'
    sources={}
    files={}
    def record(fn):
        sources[fn.relative_to(root).as_posix()]=digest(fn)
        return fn
    specs={'steps':X/'overview.csv','plant_energy':J/'plant_summary.csv','balance':J/'feasibility/balance_conflicts.csv',
       'operation':C/'ac/operation.csv','stages':C/'summary.csv','load':X/'load_anchor/load_check.csv',
       'ramps':C/'ramp/summary.csv','energy':C/'ac/energy.csv','examples':C/'fit/examples.csv',
       'cems_fit':C/'fit/metrics.csv','groups':C/'groups.csv','spatial_qp':X/'optimization_curve_link.csv',
       'generator_qp':C/'cems_optimization.csv','p0_scores':E/'matched_metrics.csv',
       'p1_landing':E/'landing_and_limits.csv','plant_targets':C/'ac/plants.csv',
       'fuel':J/'fuel_fit.csv'}
    for k,v in specs.items():
        name=k+'.csv'
        shutil.copyfile(record(v),D/name)
        files[name]=v.relative_to(root).as_posix()
    for k,v in [('spatial',X/'logs/qp_curve_link.txt'),('unit',C/'logs/solve.txt')]:
        name=k+'_size.txt'
        lines=[line for line in record(v).read_text().splitlines() if line.startswith(('1 starting (','1 1 ('))]
        (D/name).write_text('\n'.join(lines)+'\n')
        files[name]=v.relative_to(root).as_posix()
    a=pd.read_csv(record(E/'hourly_four_cases_MW.csv'))
    b=pd.read_csv(record(W/'western_hourly_MW.csv'))
    j=pd.read_csv(record(J/'hourly_comparison_MW.csv'))
    h=pd.read_csv(record(X/'hourly_comparison_MW.csv.gz'))
    q=a.matched.values
    assert len(a)==8760 and q.sum()==8651
    for t in [b,j]:
        assert np.array_equal(a.timestamp_utc,t.timestamp_utc) and np.array_equal(q,t.matched)
    table=a[['hour_index','timestamp_utc','local_timestamp','matched']].to_dict('series')
    def take(f,tag):return f[[g+'_'+tag for g in G]].values
    def add(key,data):
        for col,g in enumerate(G):table[key+'_'+g]=data[:,col]
    truth=take(a,'nyiso')
    for other in [b,j]:check(truth[q],take(other,'P32')[q])
    check(take(b,'base')[q],take(a,'p0_p1')[q])
    check(take(b,'route_shape')[q],take(j,'route_shape')[q])
    add('nyiso',truth)
    for key in ['base','p0','p1','p0_p1']:add(key,take(a,key))
    for key in ['route_shape','combined','joint']:add(key,take(j,key))
    assert np.array_equal(a.timestamp_utc[q],h.timestamp_utc)
    check(take(h,'P32'),truth[q])
    check(take(h,'joint'),take(j,'joint')[q])
    for key in ['dispatch','zonal','omit','direct','refined','observed']:
        vals=np.full_like(truth,np.nan);vals[q]=take(h,key);add(key,vals)
    for key in ['curve_link','ramp_only','cems','cems9']:
        t=pd.read_csv(record(C/f'ac/hour_index_{key}.csv'))
        assert np.array_equal(a.timestamp_utc,t.timestamp_utc) and np.array_equal(q,t.disposition.ne('source_gap'))
        check(take(t,'P32')[q],truth[q]);add(key,t[G].values)
        table[key+'_pass']=t.disposition.eq('pass')
        table[key+'_41A']=t.L41_series_A
    pf=np.full_like(truth,np.nan);px=np.full(len(q),np.nan);pv=px.copy()
    for m in range(1,13):
        k=loadmat(record(X/f'monthly/cems_{m:02}.mat'),simplify_cells=True,
            variable_names=['pred','pj','pv','p224','hrs','timestamp_utc','solved','gamma','retained_bus_ids'])
        idx=k['hrs']-1
        assert k['solved'].all() and len(k['retained_bus_ids'])==148
        assert np.array_equal(a.timestamp_utc.values[idx],k['timestamp_utc'])
        pf[idx]=k['pred'];px[idx]=k['pj'];pv[idx]=k['pv']
        check(k['pred'][:,2]-k['pred'][:,4],k['p224']+k['pj'])
    table=pd.DataFrame(table)
    check(pf[q],table[['cems_'+g for g in G]].values[q])
    table['east_import_MW']=px;table['pv20_export_MW']=pv
    name='hours.csv.gz'
    table.to_csv(D/name,index=False,compression={'method':'gzip','mtime':0})
    files[name]='Derived hourly extract. Stage prefixes follow the source file labels.'
    for fn in [root/'NYGRID_2025_MOSES_REPAIR.md',root/'deliverables/CURRENT_NYGRID_MODEL.json',
               root/'scripts'/X.name/'solve.py',root/'scripts'/X.name/'cems_plan.py',
               root/'scripts'/X.name/'direct_setup.m',root/'scripts'/X.name/'run_direct_part.m',
               root/'scripts/nygrid_2025_dlr_relaxed_20261216/dlr_ac.m',
               root/'scripts/nygrid_2025_dlr_relaxed_20261216/dlr_control.m',
               root/'scripts/nygrid_2025_western_replay_20261216/west_input.m']:
        record(fn)
    (D/'manifest.json').write_text(json.dumps(dict(sources=sources,extracts=files,hashes={k:digest(D/k) for k in files}),indent=2))
if '--refresh' in sys.argv:refresh(Path(sys.argv[sys.argv.index('--refresh')+1]).resolve())
for f,tag in json.loads((D/'manifest.json').read_text())['hashes'].items():
    assert digest(D/f)==tag,f
def read(name):return pd.read_csv(D/(name+'.csv'))
x=pd.read_csv(D/'hours.csv.gz')
assert x.timestamp_utc.is_unique and pd.to_datetime(x.timestamp_utc,utc=True).diff().iloc[1:].eq(pd.Timedelta(hours=1)).all()
valid=x.matched.values
def get(key):return x[[key+'_'+g for g in G]].to_numpy()
obs=get('nyiso')
report=[]
cases=['base','p0','p1','p0_p1','route_shape','combined','joint','observed','omit','dispatch','zonal','direct','refined','curve_link','ramp_only','cems','cems9','legacy_cems']
for case in cases:
    if case=='legacy_cems':
        value=get('cems').copy()
        value[:,2]-=(x.east_import_MW+x.pv20_export_MW).values
        value[:,4]-=x.pv20_export_MW.values
    else:value=get(case)
    for period,months in [('Annual',range(1,13)),('Winter',[1,2,12]),('Summer',[6,7,8])]:
        mask=valid & pd.to_datetime(x.local_timestamp).dt.month.isin(months).values
        gap=value[mask]-obs[mask]
        assert np.isfinite(gap).all()
        for ix,gate in enumerate(labels+['Pooled']):
            err=gap[:,ix] if ix<7 else gap.ravel()
            report.append(dict(arm=case,period=period,gate=gate,hours=len(gap),n=len(err),
                mae=abs(err).mean(),rmse=np.sqrt(np.mean(err**2)),bias=err.mean()))
r=pd.DataFrame(report)
r.to_csv(D/'scores.csv',index=False)
def texrow(label):
    records=r[r.gate==label].set_index(['period','arm'])
    def fmt(cell):
        return f'{cell.mae:.2f} / {cell.rmse:.2f}'
    vals=[fmt(records.loc[(per,arm)]) for per in ['Winter','Summer'] for arm in ['p0','cems']]
    show=label.replace(' - VC','--VC').replace('-ConEd','--ConEd').replace('-South','--South')
    if label=='Pooled':
        return '\\midrule\n'+' & '.join('\\focus{'+q+'}' for q in ['All seven',*vals])+r' \\'
    return ' & '.join([show,*vals])+r' \\'
(D/'season_rows.tex').write_text('\\newcommand{\\SeasonRows}{%\n'+'\n'.join(texrow(s) for s in labels+['Pooled'])+'%\n}\n',encoding='ascii')
total=r[r.gate.eq('Pooled')].set_index(['arm','period'])
for row in read('steps').itertuples():
    if (row.arm,row.period) in total.index:check(total.loc[(row.arm,row.period),['mae','rmse']].values.astype(float),[row.mae_MW,row.rmse_MW])
for row in read('stages').itertuples():
    check(total.loc[(row.arm,row.period),['mae','rmse']].values.astype(float),[row.MAE_MW,row.RMSE_MW])
for row in read('p0_scores').query("interface=='POOLED_7'").itertuples():
    if (row.arm,row.period) in total.index:check(total.loc[(row.arm,row.period),['mae','rmse']].values.astype(float),[row.mae_MW,row.rmse_MW])
t=read('examples').query('gen_row==250').copy()
t['hour']=t.local_timestamp.str.slice(11,13).astype(int)
v=t.pivot(index='hour',columns='arm',values='plan_MW')
v['proxy']=t.groupby('hour').net_proxy_MW.first()
v[['curve_link','ramp_only','cems','proxy']].to_csv(D/'bowline.csv',float_format='%.5f')
print(total.xs('Annual',level=1)[['mae','rmse']].round(2))
for per in ['Annual','Winter','Summer']:
    a=total.loc['p0',per];b=total.loc['cems',per]
    print(per, (1-b.mae/a.mae)*100,(1-b.rmse/a.rmse)*100)
a=get('ramp_only');b=get('cems')
both=(x.ramp_only_pass&x.cems_pass).values
y=abs(x.ramp_only_41A-x.cems_41A)
result=[]
for tol in [10,20,25,50,100]:
    fit=both&(abs(a-b).max(1)<tol)&(abs(a-obs).max(1)<tol)&(abs(b-obs).max(1)<tol)
    result.append(dict(tolerance_MW=tol,n=int(fit.sum()),p95_A=y[fit].quantile(.95),maximum_A=y[fit].max()))
pd.DataFrame(result).to_csv(D/'paired_current.csv',index=False)
print(pd.DataFrame(result).round(2))
