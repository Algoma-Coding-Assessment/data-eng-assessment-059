"""Shared building blocks for Parts 1-3: loaders, metrics, the final column layout, and web-ready output.

The reasoning behind every choice here is in notebooks/part1.ipynb, notebooks/part2.ipynb and NOTES.md.
"""

import json
import os
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CENSUS = DATA_DIR / "census"
OUTPUT_DIR = REPO_ROOT / "output"
SQL_DIR = REPO_ROOT / "sql"
BOUNDARIES = CENSUS / "cb_2024_us_county_500k.zip"
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://takehome:takehome@localhost:5432/takehome")

TERRITORIES = {"60", "66", "69", "72", "78"}  # AS, GU, MP, PR, VI: out of scope (50 states + DC)
METRICS = ["yoy", "cagr_5y"]
VALUE_COL = {"yoy": "hpi_yoy_pct", "cagr_5y": "hpi_cagr_5y_pct"}

# Confidence cut-offs on ZIP coverage (% of a county's housing units in ZIPs with data), set by the Part 2 backtest:
# high = removes >= 50% of the state-median baseline's error, medium = 25-50%, below medium = value stays blank.
CUTOFFS = {"yoy": {"high": 90, "medium": 40}, "cagr_5y": {"high": 70, "medium": 20}}

COLUMNS = ["geoid", "name", "state", "data_year", "hpi_yoy_pct", "hpi_cagr_5y_pct", "status",
           "yoy_confidence", "cagr_5y_confidence", "yoy_zip_coverage_pct", "cagr_5y_zip_coverage_pct",
           "in_fhfa_release"]
STATUSES = {"published", "estimated_yoy", "estimated_cagr_5y", "estimated_both", "ct_crosswalk", "no_data"}

MAX_MB = 7.5                                              # README limit is 8 MB; keep headroom
TOLERANCES = (0.003, 0.004, 0.005, 0.006, 0.008, 0.01)    # degrees; smallest one that passes every check wins
GRID = 1e-5                                               # coordinate grid in degrees (~1 m)


# ---------------------------------------------------------------- FHFA

def load_fhfa_county(release_dir: Path) -> pd.DataFrame:
    """FHFA county index, one row per (fips, year). 5 note rows above the header; FIPS kept as text."""
    df = pd.read_excel(Path(release_dir) / "hpi_at_county.xlsx", header=5, dtype={"FIPS code": str})
    df = df.rename(columns={"FIPS code": "fips", "Year": "year", "HPI": "hpi"})
    df["hpi"] = pd.to_numeric(df["hpi"], errors="coerce")          # blanks / "." -> NaN
    return df[["fips", "year", "hpi"]]


def load_fhfa_zip(release_dir: Path) -> pd.DataFrame:
    """FHFA ZIP5 index, one row per (zip, year). Columns A:D only (the sheet has empty trailing columns)."""
    df = pd.read_excel(Path(release_dir) / "hpi_at_zip5.xlsx", header=5, usecols="A:D",
                       dtype={"Five-Digit ZIP Code": str})
    df = df.rename(columns={"Five-Digit ZIP Code": "zip", "Year": "year", "HPI": "hpi"})
    df["hpi"] = pd.to_numeric(df["hpi"], errors="coerce")
    return df[["zip", "year", "hpi"]]


def release_date(release_dir: Path):
    """The release's publication date, from FHFA's 'Last updated: March 25, 2025.' line."""
    notes = pd.read_excel(Path(release_dir) / "hpi_at_county.xlsx", header=None, nrows=5, usecols=[0])[0].dropna()
    line = next(s for s in notes if str(s).startswith("Last updated"))
    return pd.to_datetime(line.split(":", 1)[1].strip(" .")).date()


def growth(df: pd.DataFrame, key: str, latest: int) -> pd.DataFrame:
    """1-year % change and 5-year CAGR (%) per key, both ending in `latest`, from a long (key, year, hpi) table."""
    wide = df.pivot(index=key, columns="year", values="hpi")
    end = wide[latest]
    return pd.DataFrame({
        "yoy": (end / wide[latest - 1] - 1) * 100,
        "cagr_5y": ((end / wide[latest - 5]) ** (1 / 5) - 1) * 100,
    })


# ---------------------------------------------------------------- Census

def load_boundaries() -> gpd.GeoDataFrame:
    """2024 county boundaries for the 50 states + DC (3,144 counties)."""
    bnd = gpd.read_file(BOUNDARIES)
    return bnd[~bnd["STATEFP"].isin(TERRITORIES)].reset_index(drop=True)


def load_housing_units() -> dict:
    """ACS 2020-2024 B25001 housing units by ZCTA, county and county subdivision (GEO_ID prefix tells them apart)."""
    acs = pd.read_csv(CENSUS / "acsdt5y2024-b25001.dat", sep="|", dtype=str, usecols=["GEO_ID", "B25001_E001"])

    def level(prefix: str, n: int) -> pd.Series:
        x = acs[acs.GEO_ID.str.startswith(prefix)]
        return pd.Series(x.B25001_E001.astype(float).values, index=x.GEO_ID.str[-n:].values)

    return {"zcta": level("860Z200US", 5), "county": level("0500000US", 5), "cousub": level("0600000US", 10)}


def load_zip_county_weights(hu_zcta: pd.Series) -> pd.DataFrame:
    """ZIP -> county weights: a ZCTA's housing units split across counties by land share (2020 relationship file)."""
    r = pd.read_csv(CENSUS / "tab20_zcta520_county20_natl.txt", sep="|", dtype=str, encoding="utf-8-sig",
                    usecols=["GEOID_ZCTA5_20", "GEOID_COUNTY_20", "AREALAND_ZCTA5_20", "AREALAND_PART"])
    r = r.dropna(subset=["GEOID_ZCTA5_20"]).rename(columns={"GEOID_ZCTA5_20": "zip", "GEOID_COUNTY_20": "fips"})
    land_zcta, land_part = r.AREALAND_ZCTA5_20.astype(float), r.AREALAND_PART.astype(float)
    r["land_share"] = np.where(land_zcta > 0, land_part / land_zcta, 0.0)
    r["hu_weight"] = r.zip.map(hu_zcta).fillna(0) * r.land_share
    return r[["zip", "fips", "hu_weight"]]


def load_ct_weights(hu_cousub: pd.Series) -> pd.DataFrame:
    """Housing units linking each CT planning region (new) to the old counties its towns came from."""
    x = pd.read_excel(CENSUS / "ct_cou_to_cousub_crosswalk.xlsx", dtype=str)
    x.columns = [c.split("\n")[0] for c in x.columns]
    x["old_fips"] = "09" + x.OLD_COUNTYFP
    x["new_fips"] = "09" + x.NEW_COUNTYFP
    x["hu"] = x.NEW_COUSUB_GEOID.map(hu_cousub).fillna(0)
    return x.groupby(["new_fips", "old_fips"], as_index=False).hu.sum()


# ---------------------------------------------------------------- the layer

def base_layer(bnd: gpd.GeoDataFrame, county: pd.DataFrame, latest: int) -> gpd.GeoDataFrame:
    """FHFA's own values on the boundary spine (left join on FIPS). pub_* are working columns."""
    pub = growth(county, "fips", latest)
    layer = bnd[["GEOID", "NAMELSAD", "STUSPS", "geometry"]].rename(
        columns={"GEOID": "geoid", "NAMELSAD": "name", "STUSPS": "state"})
    layer["data_year"] = latest
    for m in METRICS:
        layer[f"pub_{m}"] = layer.geoid.map(pub[m])
    layer["in_fhfa_release"] = layer.geoid.isin(set(county.fips))
    return layer


def tier(cov_pct, metric: str) -> np.ndarray:
    c = CUTOFFS[metric]
    cov_pct = np.asarray(cov_pct, dtype=float)
    return np.where(cov_pct >= c["high"], "high", np.where(cov_pct >= c["medium"], "medium", ""))


def status_for(src_yoy: str, src_cagr: str) -> str:
    """status names which values are estimated; a null value means blank."""
    if "ct" in (src_yoy, src_cagr):
        return "ct_crosswalk"
    e1, e5 = src_yoy == "estimated", src_cagr == "estimated"
    if e1 and e5:
        return "estimated_both"
    if e1:
        return "estimated_yoy"
    if e5:
        return "estimated_cagr_5y"
    return "published" if "published" in (src_yoy, src_cagr) else "no_data"


def assemble(layer: gpd.GeoDataFrame, est: dict, ct: pd.DataFrame) -> gpd.GeoDataFrame:
    """Final layout. Per value: published -> CT crosswalk -> blend (medium or better) -> blank.
    est = {} and an empty ct give the Part 1 layer (published / no_data only)."""
    out = layer.copy()
    sources = {}
    for m in METRICS:
        pub = out[f"pub_{m}"].to_numpy(dtype=float)
        ctv = out.geoid.map(ct[m]).to_numpy(dtype=float) if m in ct.columns else np.full(len(out), np.nan)
        if m in est:
            e = est[m].reindex(out.geoid)
            blend, cov_pct = e.blend_est.to_numpy(dtype=float), (e.zip_cov * 100).to_numpy(dtype=float)
        else:
            blend = cov_pct = np.full(len(out), np.nan)
        t = tier(cov_pct, m)

        is_pub = ~np.isnan(pub)
        is_ct = ~is_pub & ~np.isnan(ctv)
        is_est = ~is_pub & ~is_ct & ~np.isnan(blend) & (t != "")

        out[VALUE_COL[m]] = np.select([is_pub, is_ct, is_est], [pub, ctv, blend], np.nan)
        conf = pd.Series(None, index=out.index, dtype=object)
        conf[is_est] = t[is_est]
        conf[is_ct] = "high"
        conf[is_pub] = "published"
        out[f"{m}_confidence"] = conf
        out[f"{m}_zip_coverage_pct"] = np.where(is_est, np.round(cov_pct, 1), np.nan)
        sources[m] = np.select([is_pub, is_ct, is_est], ["published", "ct", "estimated"], "")
    out["status"] = [status_for(a, b) for a, b in zip(sources["yoy"], sources["cagr_5y"])]
    return out[COLUMNS + ["geometry"]]


def validate_layer(final: gpd.GeoDataFrame, layer: gpd.GeoDataFrame) -> None:
    """Layout and consistency rules; raises AssertionError if any is broken."""
    assert list(final.columns) == COLUMNS + ["geometry"], "column order"
    assert final.geoid.is_unique and len(final) == len(layer), "one row per boundary county"
    assert set(final.status) <= STATUSES, set(final.status) - STATUSES
    for m in METRICS:
        v, c, cov = final[VALUE_COL[m]], final[f"{m}_confidence"], final[f"{m}_zip_coverage_pct"]
        assert (v.isna() == c.isna()).all(), "a value is blank exactly when its confidence is blank"
        assert set(c.dropna()) <= {"published", "high", "medium"}
        estimated = c.isin(["high", "medium"]) & final.status.ne("ct_crosswalk")
        assert (cov.notna() == estimated).all(), "ZIP coverage only on blend estimates"
        pub = layer[f"pub_{m}"].notna()
        assert np.allclose(v[pub], layer.loc[pub, f"pub_{m}"]), "published values never overwritten"


# ---------------------------------------------------------------- output files

def simplify_for_web(gdf: gpd.GeoDataFrame, tolerance: float) -> gpd.GeoDataFrame:
    """Simplify all counties together (shared borders stay identical), then round coordinates pointwise."""
    web = gdf.copy()
    geoms = shapely.coverage_simplify(web.geometry.values, tolerance=tolerance)
    web["geometry"] = shapely.set_precision(geoms, grid_size=GRID, mode="pointwise")
    return web


def write_geojson(web: gpd.GeoDataFrame, path: Path) -> float:
    path.unlink(missing_ok=True)
    web.to_file(path, driver="GeoJSON", engine="pyogrio",
                layer_options={"RFC7946": "YES", "COORDINATE_PRECISION": "5"})
    return path.stat().st_size / 2**20


def write_outputs(final: gpd.GeoDataFrame, output_dir: Path = OUTPUT_DIR) -> None:
    """counties.parquet (full resolution) and counties.geojson (RFC 7946, <= 8 MB, no gaps or overlaps)."""
    output_dir.mkdir(exist_ok=True)
    final = final.to_crs(4326)
    final.to_parquet(output_dir / "counties.parquet")

    path = output_dir / "counties.geojson"
    for tol in TOLERANCES:
        web = simplify_for_web(final, tol)
        if (~web.is_valid).any() or not shapely.coverage_is_valid(web.geometry.values):
            continue
        mb = write_geojson(web, path)
        if mb <= MAX_MB:
            break
    else:
        raise RuntimeError("no simplification tolerance produced a valid GeoJSON under the size limit")

    gj = gpd.read_file(path)
    assert path.stat().st_size <= 8 * 2**20
    assert json.loads(path.read_text()).get("crs") is None, "RFC 7946: no crs member"
    assert len(gj) == len(final) and gj.geoid.is_unique
    assert gj.is_valid.all() and shapely.coverage_is_valid(gj.geometry.values), "no gaps or overlaps"
    print(f"wrote {output_dir / 'counties.parquet'} and {path} ({mb:.2f} MB, tolerance {tol})")
