"""Part 4: answers.

    python -m src.part4

Reads the newest release loaded by Part 3 (layer_as_of(current_date)) and writes:
- output/rankings.csv: counties ranked by 5-year growth per year (hpi_cagr_5y_pct), best first, only where the value
  is FHFA's own or a high-confidence estimate;
- output/clusters.csv: every county with a Local Moran's I cluster label (p < 0.05) and a false-discovery-rate flag,
  tested on FHFA's own values only (estimates are partly built from neighbours and would manufacture clustering).

Key choices: 5-year growth, not 1-year change (the 1-year top 50 shares no counties with the previous year's);
the newest release, because analysts want the latest data; ties share a rank and geoid fixes row order;
clusters reported at p < 0.05 plus a Benjamini-Hochberg flag, so the product team can choose "suggestive" vs.
"strongly supported" findings.
Reasoning, evidence and answers: notebooks/part4.ipynb, NOTES.md (section 6).
"""

import numpy as np
import pandas as pd
import psycopg2
import shapely
import geopandas as gpd
import libpysal
import esda

from src.common import DATABASE_URL, OUTPUT_DIR, load_housing_units

ALPHA = 0.05
PERMUTATIONS = 9_999        # smallest possible p-value 1 / 10,000: small enough for the FDR correction
SEED = 42                   # fixed so reruns give identical p-values
RANKABLE = {"published", "high"}
QUADRANT = {1: "high_high", 2: "low_high", 3: "low_low", 4: "high_low"}   # esda's numbering of lisa.q
CLUSTER_LABELS = {"high_high", "low_low", "high_low", "low_high", "not_significant", "no_neighbours", "not_analysed"}


def load_latest_layer():
    conn = psycopg2.connect(DATABASE_URL)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT max(release_date) FROM releases WHERE release_date <= current_date")
            release = cur.fetchone()[0]
            if release is None:
                raise SystemExit("No release loaded. Run python -m src.part3 first.")
            cur.execute("""
                SELECT geoid, name, state, data_year, hpi_yoy_pct, hpi_cagr_5y_pct, status,
                       yoy_confidence, cagr_5y_confidence, in_fhfa_release, ST_AsBinary(geom) AS wkb
                FROM layer_as_of(current_date)
            """)
            cols = [c.name for c in cur.description]
            rows = cur.fetchall()
    finally:
        conn.close()
    df = pd.DataFrame(rows, columns=cols)
    geoms = shapely.from_wkb([bytes(b) for b in df.pop("wkb")])
    layer = gpd.GeoDataFrame(df, geometry=geoms, crs=4326)
    layer.index = layer.geoid.to_numpy()
    return layer, release


def rank_counties(layer, release) -> pd.DataFrame:
    """Rank 5-year growth among published + high-confidence values. Ties share a rank; geoid fixes row order."""
    eligible = layer[layer.cagr_5y_confidence.isin(RANKABLE)].copy()
    eligible["rank"] = eligible.hpi_cagr_5y_pct.rank(ascending=False, method="min").astype(int)
    return (eligible.sort_values(["rank", "geoid"])
            [["rank", "geoid", "name", "state", "hpi_cagr_5y_pct", "hpi_yoy_pct", "cagr_5y_confidence",
              "status", "housing_units"]]
            .assign(data_year=int(layer.data_year.iloc[0]), release_date=release)
            .reset_index(drop=True))


def bh_cutoff(p: np.ndarray, alpha: float) -> float:
    """Benjamini-Hochberg: largest p_(k) with p_(k) <= alpha * k / m (0 if none)."""
    p_sorted = np.sort(p)
    passed = p_sorted <= alpha * np.arange(1, len(p_sorted) + 1) / len(p_sorted)
    return float(p_sorted[passed].max()) if passed.any() else 0.0


def find_clusters(layer, release) -> pd.DataFrame:
    """Local Moran's I on FHFA's own 5-year values (+ CT crosswalk); shared-border neighbours, row-standardised."""
    analysis = layer[(layer.cagr_5y_confidence.eq("published") | layer.status.eq("ct_crosswalk"))
                     & layer.hpi_cagr_5y_pct.notna()]
    w = libpysal.weights.Rook.from_dataframe(analysis, use_index=True, silence_warnings=True)
    islands = list(w.islands)                          # no tested neighbour: can't be tested
    analysis = analysis.drop(index=islands)
    w = libpysal.weights.Rook.from_dataframe(analysis, use_index=True, silence_warnings=True)
    w.transform = "r"

    y = analysis.hpi_cagr_5y_pct.to_numpy()
    np.random.seed(SEED)                               # esda.Moran has no seed argument
    moran = esda.Moran(y, w, permutations=999)
    lisa = esda.Moran_Local(y, w, permutations=PERMUTATIONS, seed=SEED)
    cutoff = bh_cutoff(lisa.p_sim, ALPHA)

    res = pd.DataFrame({"geoid": list(w.id_order), "local_i": lisa.Is, "p_value": lisa.p_sim,
                        "quadrant": pd.Series(lisa.q).map(QUADRANT).to_numpy()})
    res["cluster"] = np.where(res.p_value < ALPHA, res.quadrant, "not_significant")
    res["significant_fdr"] = (res.p_value <= cutoff) & (res.cluster != "not_significant")

    clusters = layer[["geoid", "name", "state", "hpi_cagr_5y_pct"]].reset_index(drop=True).merge(
        res[["geoid", "cluster", "significant_fdr", "p_value", "local_i"]], on="geoid", how="left")
    clusters.loc[clusters.geoid.isin(islands), "cluster"] = "no_neighbours"
    clusters["cluster"] = clusters.cluster.fillna("not_analysed")
    clusters["significant_fdr"] = clusters.significant_fdr.fillna(False).astype(bool)
    clusters = clusters.assign(data_year=int(layer.data_year.iloc[0]), release_date=release)
    print(f"global Moran's I {moran.I:.3f} | tested {len(analysis)} | islands {len(islands)} | "
          f"FDR cutoff {cutoff:.4f} | FDR-significant {int(res.significant_fdr.sum())}")
    return clusters.sort_values("geoid").reset_index(drop=True)[
        ["geoid", "cluster", "significant_fdr", "name", "state", "hpi_cagr_5y_pct", "p_value", "local_i",
         "data_year", "release_date"]]


def main() -> None:
    layer, release = load_latest_layer()
    layer["housing_units"] = layer.geoid.map(load_housing_units()["county"])
    print(f"Part 4 | release {release} | data through {int(layer.data_year.iloc[0])} | {len(layer)} counties")

    rankings = rank_counties(layer, release)
    clusters = find_clusters(layer, release)

    assert rankings.geoid.is_unique and rankings.hpi_cagr_5y_pct.is_monotonic_decreasing
    assert clusters.geoid.is_unique and set(clusters.geoid) == set(layer.geoid)
    assert set(clusters.cluster) <= CLUSTER_LABELS

    OUTPUT_DIR.mkdir(exist_ok=True)
    rankings.to_csv(OUTPUT_DIR / "rankings.csv", index=False, float_format="%.4f")
    clusters.to_csv(OUTPUT_DIR / "clusters.csv", index=False, float_format="%.4f")
    print(f"wrote rankings.csv ({len(rankings)} counties) and clusters.csv:", clusters.cluster.value_counts().to_dict())


if __name__ == "__main__":
    main()
