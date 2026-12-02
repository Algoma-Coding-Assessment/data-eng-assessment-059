-- PostGIS adds the geometry type and spatial functions (ST_...)
CREATE EXTENSION IF NOT EXISTS postgis;

-- One row per FHFA release
CREATE TABLE IF NOT EXISTS releases (
    release_date date    PRIMARY KEY,       -- FHFA's "Last updated" date
    source       text    NOT NULL,          -- folder it was loaded from, e.g. data/fhfa/next_release
    data_year    integer NOT NULL           -- latest year in the release
);

-- FHFA's county index exactly as published, one row per county-year per release
CREATE TABLE IF NOT EXISTS fhfa_county_hpi (
    release_date date    NOT NULL REFERENCES releases (release_date),
    fips         text    NOT NULL,
    year         integer NOT NULL,
    hpi          double precision,          -- NULL where FHFA left the value blank
    PRIMARY KEY (release_date, fips, year)
);

-- County boundaries (2024 Census), stored once
CREATE TABLE IF NOT EXISTS counties (
    geoid text PRIMARY KEY,
    name  text NOT NULL,
    state text NOT NULL,
    geom  geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS counties_geom_idx ON counties USING gist (geom);

-- Our layer (Part 2 output) for each release
CREATE TABLE IF NOT EXISTS county_layer (
    release_date             date    NOT NULL REFERENCES releases (release_date),
    geoid                    text    NOT NULL REFERENCES counties (geoid),
    data_year                integer NOT NULL,
    hpi_yoy_pct              double precision,
    hpi_cagr_5y_pct          double precision,
    status                   text    NOT NULL CHECK (status IN ('published', 'estimated_yoy', 'estimated_cagr_5y',
                                                                'estimated_both', 'ct_crosswalk', 'no_data')),
    yoy_confidence           text    CHECK (yoy_confidence IN ('published', 'high', 'medium')),
    cagr_5y_confidence       text    CHECK (cagr_5y_confidence IN ('published', 'high', 'medium')),
    yoy_zip_coverage_pct     double precision,
    cagr_5y_zip_coverage_pct double precision,
    in_fhfa_release          boolean NOT NULL,
    PRIMARY KEY (release_date, geoid)
);
