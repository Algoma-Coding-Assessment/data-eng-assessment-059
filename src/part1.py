"""Part 1: a layer analysts can trust.

    python -m src.part1 [release_dir]

Builds the county layer for one FHFA release folder (default data/fhfa) and writes output/counties.parquet
(full resolution) and output/counties.geojson (RFC 7946, <= 8 MB, no gaps or overlaps). Exploration and reasoning:
notebooks/part1.ipynb.
"""

import json
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
OUTPUT_DIR = REPO_ROOT / "output"
BOUNDARIES = DATA_DIR / "census" / "cb_2024_us_county_500k.zip"
TERRITORIES = {"60", "66", "69", "72", "78"}
MAX_MB = 7.5
TOLERANCES = (0.002, 0.003, 0.004, 0.005, 0.006, 0.008)


def load_fhfa_county(release_dir: Path) -> pd.DataFrame:
    df = pd.read_excel(Path(release_dir) / "hpi_at_county.xlsx", header=5, dtype={"FIPS code": str})
    df = df.rename(columns={"FIPS code": "fips", "Year": "year", "HPI": "hpi"})
    df["hpi"] = pd.to_numeric(df["hpi"], errors="coerce")
    return df[["fips", "year", "hpi"]]


def compute_metrics(fhfa: pd.DataFrame) -> pd.DataFrame:
    latest = int(fhfa["year"].max())
    wide = fhfa.pivot(index="fips", columns="year", values="hpi")
    end, prev, base = wide[latest], wide[latest - 1], wide[latest - 5]
    return pd.DataFrame({"hpi_yoy_pct": (end / prev - 1) * 100,
                         "hpi_cagr_5y_pct": ((end / base) ** (1 / 5) - 1) * 100})


def build_layer(bnd: gpd.GeoDataFrame, fhfa: pd.DataFrame) -> gpd.GeoDataFrame:
    layer = bnd.merge(compute_metrics(fhfa), left_on="GEOID", right_index=True, how="left")
    has_yoy, has_cagr = layer.hpi_yoy_pct.notna(), layer.hpi_cagr_5y_pct.notna()
    in_release = layer.GEOID.isin(set(fhfa.fips))
    layer["status"] = np.select([has_yoy & has_cagr, has_yoy | has_cagr, in_release],
                                ["published", "partial", "suppressed"], default="not_in_release")
    layer = layer.rename(columns={"GEOID": "geoid", "NAMELSAD": "name", "STUSPS": "state"})
    return layer[["geoid", "name", "state", "hpi_yoy_pct", "hpi_cagr_5y_pct", "status", "geometry"]]


def simplify_for_web(gdf: gpd.GeoDataFrame, tolerance: float, grid: float = 1e-5) -> gpd.GeoDataFrame:
    web = gdf.copy()
    geoms = shapely.coverage_simplify(web.geometry.values, tolerance=tolerance)
    web["geometry"] = shapely.set_precision(geoms, grid_size=grid, mode="pointwise")
    return web


def write_geojson(web: gpd.GeoDataFrame, path: Path) -> float:
    path.unlink(missing_ok=True)
    web.to_file(path, driver="GeoJSON", engine="pyogrio", layer_options={"RFC7946": "YES", "COORDINATE_PRECISION": "5"})
    return path.stat().st_size / 2**20


def main(release_dir: Path) -> None:
    bnd = gpd.read_file(BOUNDARIES)
    bnd = bnd[~bnd["STATEFP"].isin(TERRITORIES)].reset_index(drop=True)
    layer = build_layer(bnd, load_fhfa_county(release_dir)).to_crs(4326)

    OUTPUT_DIR.mkdir(exist_ok=True)
    layer.to_parquet(OUTPUT_DIR / "counties.parquet")
    path = OUTPUT_DIR / "counties.geojson"
    for tol in TOLERANCES:
        web = simplify_for_web(layer, tol)
        if (~web.is_valid).any() or not shapely.coverage_is_valid(web.geometry.values):
            continue
        if write_geojson(web, path) <= MAX_MB:
            break
    else:
        raise RuntimeError("no tolerance produced a valid GeoJSON under the size limit")
    assert json.loads(path.read_text()).get("crs") is None
    print("Part 1 |", layer.status.value_counts().to_dict(), f"| tolerance {tol}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "fhfa")
