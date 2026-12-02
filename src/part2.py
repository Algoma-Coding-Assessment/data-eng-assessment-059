"""Part 2: fewer blanks.

    python -m src.part2 [release_dir]

Rewrites output/counties.parquet and output/counties.geojson with blanks filled only where an estimate beats a naive
guess: a ZIP + neighbouring-county blend (confidence tiers set by a backtest) and, when a release still uses CT's old
counties, the CT town crosswalk. Every value is labelled.

Goal: fewer blanks without lowering trust in the layer. Key choices:
- method chosen by backtest on counties FHFA does publish: the blend is best or tied-best against ZIP-only,
  neighbours-only and the state median at every level of ZIP coverage;
- confidence tiers come from measured skill vs. the state median (high >= 50% of its error removed, medium 25-50%);
  below that the value stays blank, because on a map a guess looks as real as an FHFA figure;
- published values are never overwritten; `status` names which value is estimated, with per-value confidence
  and the ZIP coverage behind each estimate.
Reasoning, backtest tables and validation: notebooks/part2.ipynb, NOTES.md (sections 3-4).
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

from src.common import (DATA_DIR, METRICS, assemble, base_layer, growth, load_boundaries, load_ct_weights,
                        load_fhfa_county, load_fhfa_zip, load_housing_units, load_zip_county_weights,
                        validate_layer, write_outputs)


def zip_estimate(zip_growth: pd.DataFrame, weights: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Housing-weighted average of ZIP growth rates in each county, and the share of housing covered by ZIPs with data."""
    w = weights[weights.hu_weight > 0]
    total = w.groupby("fips").hu_weight.sum()
    m = w.merge(zip_growth[[metric]].dropna(), left_on="zip", right_index=True)
    m["wx"] = m.hu_weight * m[metric]
    g = m.groupby("fips")
    est = g.wx.sum() / g.hu_weight.sum()
    return pd.DataFrame({"est": est, "cov": (g.hu_weight.sum() / total).reindex(est.index)})


def build_adjacency(bnd) -> pd.DataFrame:
    """(geoid, neighbor) pairs for counties sharing a border line (corner-only contact excluded)."""
    g = bnd[["GEOID", "geometry"]].reset_index(drop=True)
    a, b = g.sindex.query(g.geometry, predicate="touches")
    keep = a < b
    a, b = a[keep], b[keep]
    edges = shapely.boundary(g.geometry.to_numpy())
    shared = shapely.length(shapely.intersection(edges[a], edges[b])) > 0
    a, b = a[shared], b[shared]
    ids = g.GEOID.to_numpy()
    return pd.DataFrame({"geoid": np.r_[ids[a], ids[b]], "neighbor": np.r_[ids[b], ids[a]]})


def neighbor_estimate(pairs: pd.DataFrame, published: pd.Series, hu_county: pd.Series) -> pd.Series:
    """Housing-weighted average of neighbours' published values (estimates never feed estimates)."""
    m = pairs.assign(value=pairs.neighbor.map(published), w=pairs.neighbor.map(hu_county)).dropna()
    m = m[m.w > 0]
    m["wx"] = m.w * m.value
    g = m.groupby("geoid")
    return g.wx.sum() / g.w.sum()


def estimates(layer, zip_growth, weights, pairs, hu_county, metric) -> pd.DataFrame:
    """Blend = zip_cov * ZIP + (1 - zip_cov) * neighbours; whichever exists if only one does."""
    e = pd.DataFrame(index=pd.Index(layer.geoid, name="geoid"))
    z = zip_estimate(zip_growth, weights, metric)
    e["zip_est"], e["zip_cov"] = z.est, z["cov"]
    e["zip_cov"] = e.zip_cov.fillna(0)
    e["nb_est"] = neighbor_estimate(pairs, layer.set_index("geoid")[f"pub_{metric}"], hu_county)
    both = e.zip_est.notna() & e.nb_est.notna()
    e["blend_est"] = np.where(both, e.zip_cov * e.zip_est + (1 - e.zip_cov) * e.nb_est, e.zip_est.fillna(e.nb_est))
    return e


def ct_crosswalk_estimates(county: pd.DataFrame, latest: int, ct_weights: pd.DataFrame) -> pd.DataFrame:
    """CT planning regions from the old counties their towns came from, housing-weighted. Empty if not needed."""
    old = county[county.fips.isin(ct_weights.old_fips)]
    if old.empty:                                   # release already uses planning regions
        return pd.DataFrame(columns=METRICS, dtype=float)
    m = ct_weights[ct_weights.hu > 0].merge(growth(old, "fips", latest), left_on="old_fips", right_index=True)
    out = {}
    for metric in METRICS:
        x = m.dropna(subset=[metric])
        out[metric] = (x.hu * x[metric]).groupby(x.new_fips).sum() / x.hu.groupby(x.new_fips).sum()
    return pd.DataFrame(out)


def build(release_dir: Path):
    county, zips = load_fhfa_county(release_dir), load_fhfa_zip(release_dir)
    latest = int(county.year.max())
    assert int(zips.year.max()) == latest, "county and ZIP files must end in the same year"
    bnd = load_boundaries()
    hu = load_housing_units()
    weights = load_zip_county_weights(hu["zcta"])
    pairs = build_adjacency(bnd)

    layer = base_layer(bnd, county, latest)
    zip_growth = growth(zips, "zip", latest)
    est = {m: estimates(layer, zip_growth, weights, pairs, hu["county"], m) for m in METRICS}
    ct = ct_crosswalk_estimates(county, latest, load_ct_weights(hu["cousub"]))
    final = assemble(layer, est, ct)
    validate_layer(final, layer)
    return final


def main(release_dir: Path) -> None:
    final = build(release_dir)
    print(f"Part 2 | {release_dir} | data through {int(final.data_year.iloc[0])} |",
          final.status.value_counts().to_dict())
    write_outputs(final)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "fhfa")
