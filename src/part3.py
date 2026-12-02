"""Part 3: release history.

    python -m src.part3 [release_dir]

Builds the Part 2 layer for one FHFA release folder and loads it into PostGIS, together with FHFA's raw county values
as published. Each release is kept as a complete snapshot keyed by its publication date (FHFA's "Last updated" date).
Running it twice for the same release changes nothing: one transaction per release, rows updated only when a value
differs, rows no longer in the source removed. The SQL lives in sql/schema.sql, sql/functions.sql (hpi_as_of,
layer_as_of) and sql/revisions.sql (hpi_revisions, status_changes).

How I read Part 3: each release is a complete point-in-time snapshot. The as-of functions return one snapshot in
isolation (the newest release published on or before the date); the views compare the two newest snapshots.
Key choices: snapshots side by side rather than a change log; FHFA's raw values kept separately from our layer
(they use different county codes); geometry stored once; allowed values enforced by the database.
Reasoning, schema diagram and findings: notebooks/part3.ipynb, notebooks/part3_schema.png, NOTES.md (section 5).
"""

import sys
from pathlib import Path

import pandas as pd
import psycopg2
import psycopg2.extras

from src.common import DATA_DIR, DATABASE_URL, REPO_ROOT, SQL_DIR, load_fhfa_county, release_date
from src import part2

UPSERT_COUNTIES = """
INSERT INTO counties (geoid, name, state, geom)
VALUES %s
ON CONFLICT (geoid) DO NOTHING
RETURNING 1
"""
COUNTY_TEMPLATE = "(%s, %s, %s, ST_Multi(ST_GeomFromWKB(decode(%s, 'hex'), 4326)))"

UPSERT_RELEASE = """
INSERT INTO releases (release_date, source, data_year)
VALUES (%s, %s, %s)
ON CONFLICT (release_date) DO UPDATE
    SET source = EXCLUDED.source, data_year = EXCLUDED.data_year
    WHERE (releases.source, releases.data_year) IS DISTINCT FROM (EXCLUDED.source, EXCLUDED.data_year)
"""

UPSERT_HPI = """
INSERT INTO fhfa_county_hpi (release_date, fips, year, hpi)
VALUES %s
ON CONFLICT (release_date, fips, year) DO UPDATE
    SET hpi = EXCLUDED.hpi
    WHERE fhfa_county_hpi.hpi IS DISTINCT FROM EXCLUDED.hpi
RETURNING 1
"""

# Remove this release's rows that are no longer in the source (deletes nothing on a rerun)
DELETE_STALE_HPI = """
DELETE FROM fhfa_county_hpi AS t
WHERE t.release_date = %s
  AND NOT EXISTS (
      SELECT 1
      FROM unnest(%s::text[], %s::integer[]) AS n(fips, year)
      WHERE n.fips = t.fips AND n.year = t.year
  )
"""

LAYER_COLS = ["geoid", "data_year", "hpi_yoy_pct", "hpi_cagr_5y_pct", "status", "yoy_confidence",
              "cagr_5y_confidence", "yoy_zip_coverage_pct", "cagr_5y_zip_coverage_pct", "in_fhfa_release"]
_value_cols = LAYER_COLS[1:]
UPSERT_LAYER = (
    "INSERT INTO county_layer (" + ", ".join(["release_date"] + LAYER_COLS) + ")\n"
    "VALUES %s\n"
    "ON CONFLICT (release_date, geoid) DO UPDATE SET\n    "
    + ",\n    ".join(f"{c} = EXCLUDED.{c}" for c in _value_cols) + "\n"
    "WHERE (" + ", ".join("county_layer." + c for c in _value_cols) + ")\n"
    "      IS DISTINCT FROM\n"
    "      (" + ", ".join("EXCLUDED." + c for c in _value_cols) + ")\n"
    "RETURNING 1"
)

DELETE_STALE_LAYER = """
DELETE FROM county_layer
WHERE release_date = %s
  AND geoid <> ALL(%s::text[])
"""


def records(df: pd.DataFrame, cols: list) -> list:
    """Rows as plain Python values: numpy types -> Python types, NaN -> None (SQL NULL)."""
    d = df[cols].astype(object)
    return d.where(d.notna(), None).values.tolist()


def run_sql_files(conn) -> None:
    """Schema (CREATE ... IF NOT EXISTS), functions and views (CREATE OR REPLACE): safe to run every time."""
    with conn, conn.cursor() as cur:
        for name in ["schema.sql", "functions.sql", "revisions.sql"]:
            cur.execute((SQL_DIR / name).read_text())


def load_counties(conn, final) -> int:
    """Boundaries are the same for every release: insert once, never touched again."""
    wgs84 = final.to_crs(4326)
    rows = [(r.geoid, r.name, r.state, r.geometry.wkb_hex) for r in wgs84.itertuples()]
    with conn, conn.cursor() as cur:
        res = psycopg2.extras.execute_values(cur, UPSERT_COUNTIES, rows, template=COUNTY_TEMPLATE,
                                             page_size=500, fetch=True)
    return len(res)


def load_release(conn, rel_date, source: str, hpi: pd.DataFrame, layer: pd.DataFrame) -> dict:
    """One release in one transaction: release row, FHFA values, our layer. Returns rows changed per step."""
    changed = {}
    with conn, conn.cursor() as cur:
        cur.execute(UPSERT_RELEASE, (rel_date, source, int(layer.data_year.iloc[0])))
        changed["releases"] = cur.rowcount

        rows = [(rel_date, *r) for r in records(hpi, ["fips", "year", "hpi"])]
        res = psycopg2.extras.execute_values(cur, UPSERT_HPI, rows, page_size=10_000, fetch=True)
        changed["fhfa_county_hpi upserted"] = len(res)
        cur.execute(DELETE_STALE_HPI, (rel_date, hpi.fips.tolist(), hpi.year.astype(int).tolist()))
        changed["fhfa_county_hpi deleted"] = cur.rowcount

        rows = [(rel_date, *r) for r in records(layer, LAYER_COLS)]
        res = psycopg2.extras.execute_values(cur, UPSERT_LAYER, rows, page_size=5_000, fetch=True)
        changed["county_layer upserted"] = len(res)
        cur.execute(DELETE_STALE_LAYER, (rel_date, layer.geoid.tolist()))
        changed["county_layer deleted"] = cur.rowcount
    return changed


def source_label(release_dir: Path) -> str:
    """Folder relative to the repo (e.g. data/fhfa/next_release), so the same release always gets the same label."""
    p = Path(release_dir).resolve()
    try:
        return str(p.relative_to(REPO_ROOT))
    except ValueError:
        return str(p)


def main(release_dir: Path) -> None:
    rel_date = release_date(release_dir)
    final = part2.build(release_dir)                       # the layer as Part 2 builds it for this release
    hpi = load_fhfa_county(release_dir)                    # FHFA's values exactly as published

    conn = psycopg2.connect(DATABASE_URL)
    try:
        run_sql_files(conn)
        new_counties = load_counties(conn, final)
        changed = load_release(conn, rel_date, source_label(release_dir), hpi,
                               pd.DataFrame(final.drop(columns="geometry")))
    finally:
        conn.close()
    print(f"Part 3 | release {rel_date} ({source_label(release_dir)}) | counties inserted: {new_counties} |", changed)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "fhfa")
