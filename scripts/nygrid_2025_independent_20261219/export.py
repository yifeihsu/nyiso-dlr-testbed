"""Store replacement columns for the independent prior, with no P32/control targets."""

from base import *


def main():
    z, u, d, b = data()
    base = loadmat(F / "joint.mat", variable_names=["pg"])["pg"] / float(z["gamma"])
    pg = np.load(CACHE / "independent.npy")
    mask = (pg != base).any(0)
    dl = np.load(CACHE / "independent_dl.npy")
    for label, part in [
        ("dispatch", u["unit_category"] < 5),
        ("renewables", u["unit_category"] >= 5),
    ]:
        ix = np.flatnonzero(mask & part)
        dest = OUT / ("prior_" + label + ".npz")
        np.savez_compressed(
            dest,
            utc=z["utc"],
            eligible=z["eligible"],
            gamma=z["gamma"],
            joint_sha256=sha(F / "joint.mat"),
            unit_index0=ix,
            gen_row=u["gen_rows"][ix],
            gen_bus=u["bus"][ix],
            gen_mw=pg[:, ix].T,
        )
        a = np.load(dest)
        base[:, a["unit_index0"]] = a["gen_mw"].T
        print(dest.name, dest.stat().st_size, len(ix))
    dest = OUT / "prior_load.npz"
    np.savez_compressed(
        dest,
        utc=z["utc"],
        eligible=z["eligible"],
        gamma=z["gamma"],
        spatial_sha256=sha(O / "plans/spatial.npz"),
        load_bus=d["load_bus"],
        load_group=d["load_group"],
        load_delta_mw=dl.T,
    )
    v = loadmat(CACHE / "independent.mat", variable_names=["pg", "load_delta"])
    assert np.array_equal(base, pg)
    check(v["pg"], base * z["gamma"], 1.0e-10)
    check(v["load_delta"], np.load(dest)["load_delta_mw"].T * z["gamma"], 1.0e-10)
    print("Verified prior columns")


if __name__ == "__main__":
    main()
