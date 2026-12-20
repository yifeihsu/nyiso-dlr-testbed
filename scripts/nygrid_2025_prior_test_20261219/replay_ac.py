"""Parallel AC replay. Cache is kept outside the original AC folders."""
from base import *
import subprocess
from concurrent.futures import ThreadPoolExecutor
def export(tag,p,dl,de,pumps):
    z,u,d,b=data();g=float(z['gamma'])
    savemat(CACHE/(tag+'.mat'),dict(pg=p*g,load_delta=dl*g,ext_delta=de*g,pumps=pumps*g,
             load_bus=d['load_bus'],ext_row=d['ext_row']),oned_as='column')
def replay(tag,jobs):
    def worker(months):
        cmd=f"addpath('scripts/{HERE.name}');replay('{tag}',[{' '.join(map(str,months))}]);"
        p=CACHE/f'{tag}_job{months[0]}.log'
        with open(p,'w') as stream:
            run=subprocess.run(['matlab','-wait','-singleCompThread','-batch',cmd],cwd=ROOT,
                stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        print(p.read_text(errors='replace')[-900:],flush=True)
        run.check_returncode()
    with ThreadPoolExecutor(max_workers=jobs) as pool:list(pool.map(worker,[list(range(i,13,jobs)) for i in range(1,jobs+1)]))
if __name__=='__main__':
    name=sys.argv[1]
    if name in ['both','load','generation','epa']:
        z,u,d,b=data()
        gen={'load':'original','epa':'epa'}.get(name,'spatial')
        p=np.load(CACHE/(gen+'.npy'))
        dl=np.load(CACHE/'dl.npy') if name in ['both','load'] else np.zeros_like(d['load0'])
        pumps=loadmat(F/'joint.mat',variable_names=['pumps'])['pumps']/z['gamma']
        export(name,p,dl,np.zeros_like(d['ext0']),pumps)
    replay(name,int(sys.argv[2]))
