-- FHFA county values that differ between the two most recent releases
CREATE OR REPLACE VIEW hpi_revisions AS
WITH latest AS (
    SELECT release_date FROM releases ORDER BY release_date DESC LIMIT 1
), previous AS (
    SELECT release_date FROM releases ORDER BY release_date DESC LIMIT 1 OFFSET 1
), prev_hpi AS (
    SELECT fips, year, hpi FROM fhfa_county_hpi WHERE release_date = (SELECT release_date FROM previous)
), latest_hpi AS (
    SELECT fips, year, hpi FROM fhfa_county_hpi WHERE release_date = (SELECT release_date FROM latest)
)
SELECT
    COALESCE(n.fips, o.fips)          AS fips,
    COALESCE(n.year, o.year)          AS year,
    o.hpi                             AS old_hpi,
    n.hpi                             AS new_hpi,
    (n.hpi / o.hpi - 1) * 100         AS pct_change,
    CASE WHEN o.fips IS NULL THEN 'added'
         WHEN n.fips IS NULL THEN 'removed'
         ELSE 'revised' END           AS change_type,
    (SELECT release_date FROM previous) AS old_release,
    (SELECT release_date FROM latest)   AS new_release
FROM prev_hpi AS o
FULL OUTER JOIN latest_hpi AS n ON n.fips = o.fips AND n.year = o.year
WHERE EXISTS (SELECT 1 FROM previous)
  AND (o.fips IS NULL OR n.fips IS NULL OR o.hpi IS DISTINCT FROM n.hpi);

-- Counties whose layer status differs between the two most recent releases
CREATE OR REPLACE VIEW status_changes AS
WITH latest AS (
    SELECT release_date FROM releases ORDER BY release_date DESC LIMIT 1
), previous AS (
    SELECT release_date FROM releases ORDER BY release_date DESC LIMIT 1 OFFSET 1
), prev_layer AS (
    SELECT geoid, status FROM county_layer WHERE release_date = (SELECT release_date FROM previous)
), latest_layer AS (
    SELECT geoid, status FROM county_layer WHERE release_date = (SELECT release_date FROM latest)
)
SELECT
    COALESCE(n.geoid, o.geoid)          AS geoid,
    c.name,
    c.state,
    o.status                            AS old_status,
    n.status                            AS new_status,
    (SELECT release_date FROM previous) AS old_release,
    (SELECT release_date FROM latest)   AS new_release
FROM prev_layer AS o
FULL OUTER JOIN latest_layer AS n ON n.geoid = o.geoid
LEFT JOIN counties AS c ON c.geoid = COALESCE(n.geoid, o.geoid)
WHERE EXISTS (SELECT 1 FROM previous)
  AND o.status IS DISTINCT FROM n.status;
