"""Lossless replacement columns for the existing joint / locked prior in public MW."""
from base import *
def main():
    z,u,d,b=data()
    base=loadmat(F/'joint.mat',variable_names=['pg'])['pg']/float(z['gamma'])
    pg=np.load(CACHE/'spatial.npy')
    ix=np.flatnonzero((pg!=base).any(0))
    dl=np.load(CACHE/'dl.npy')
    dest=OUT/'prior_columns.npz'
    np.savez_compressed(dest,utc=z['utc'],eligible=z['eligible'],gamma=z['gamma'],
        joint_sha256=sha(F/'joint.mat'),spatial_sha256=sha(O/'plans/spatial.npz'),
        unit_index0=ix,gen_row=u['gen_rows'][ix],gen_bus=u['bus'][ix],gen_mw=pg[:,ix].T,
        load_bus=d['load_bus'],load_group=d['load_group'],load_delta_mw=dl.T)
    # Round trip in unscaled MW and compare with the prior actually simulated.
    a=np.load(dest);base[:,a['unit_index0']]=a['gen_mw'].T
    assert np.array_equal(base,pg)
    v=loadmat(CACHE/'both.mat',variable_names=['pg','load_delta'])
    check(v['pg'],base*z['gamma'],1.e-10)
    check(v['load_delta'],a['load_delta_mw'].T*z['gamma'],1.e-10)
    print(dest.name,dest.stat().st_size,len(ix),'replacement columns')
if __name__=='__main__':main()
