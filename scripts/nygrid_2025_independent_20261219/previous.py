"""Import only the previous comparator, never as a feature of the new prior."""

from base import *
from replay_ac import export

z, u, d, b = data()
data0 = loadmat(F / "joint.mat", variable_names=["pg", "pumps"])
a = np.load(PREV / "prior_columns.npz")
assert str(a["joint_sha256"]) == sha(F / "joint.mat")
assert str(a["spatial_sha256"]) == sha(O / "plans/spatial.npz")
assert np.array_equal(a["utc"], z["utc"])
p = data0["pg"] / z["gamma"]
p[:, a["unit_index0"]] = a["gen_mw"].T
dl = a["load_delta_mw"].T
check(p[z["eligible"]].sum(1), z["required"][z["eligible"]])
np.save(CACHE / "previous.npy", p)
np.save(CACHE / "previous_dl.npy", dl)
export("previous", p, dl, np.zeros_like(d["ext0"]), data0["pumps"] / z["gamma"])
