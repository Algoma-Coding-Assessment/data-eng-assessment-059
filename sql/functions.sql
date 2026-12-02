-- FHFA county values as published, from the newest release published on or before d
CREATE OR REPLACE FUNCTION hpi_as_of(d date)
RETURNS TABLE (fips text, year integer, hpi double precision)
LANGUAGE sql STABLE
AS $$
    SELECT h.fips, h.year, h.hpi
    FROM fhfa_county_hpi AS h
    WHERE h.release_date = (SELECT max(r.release_date) FROM releases AS r WHERE r.release_date <= d)
    ORDER BY h.fips, h.year
$$;

-- The county layer as it was for that same release (with names and geometry, so it can be mapped)
CREATE OR REPLACE FUNCTION layer_as_of(d date)
RETURNS TABLE (
    geoid text, name text, state text, data_year integer,
    hpi_yoy_pct double precision, hpi_cagr_5y_pct double precision, status text,
    yoy_confidence text, cagr_5y_confidence text,
    yoy_zip_coverage_pct double precision, cagr_5y_zip_coverage_pct double precision,
    in_fhfa_release boolean, release_date date, geom geometry
)
LANGUAGE sql STABLE
AS $$
    SELECT l.geoid, c.name, c.state, l.data_year,
           l.hpi_yoy_pct, l.hpi_cagr_5y_pct, l.status,
           l.yoy_confidence, l.cagr_5y_confidence,
           l.yoy_zip_coverage_pct, l.cagr_5y_zip_coverage_pct,
           l.in_fhfa_release, l.release_date, c.geom
    FROM county_layer AS l
    JOIN counties AS c ON c.geoid = l.geoid
    WHERE l.release_date = (SELECT max(r.release_date) FROM releases AS r WHERE r.release_date <= d)
    ORDER BY l.geoid
$$;
