"""Part 1: a layer analysts can trust.

    python -m src.part1 [release_dir]

Builds the county layer for one FHFA release folder (default data/fhfa) with FHFA's own values only, and writes
output/counties.parquet (full resolution) and output/counties.geojson (RFC 7946, <= 8 MB, no gaps or overlaps).
Same 12-column layout as Part 2; here every value is published or blank.

Goal: a county layer analysts can trust, for a web map. Key choices:
- the 2024 boundary file is the spine (exactly 3,144 counties, 50 states + DC); FHFA joined on FIPS, names from Census;
- latest year read from the release, not hard-coded; 5-year growth from L-5 (five full years);
- no filling here: a blank means FHFA published nothing usable;
- GeoJSON simplified as one coverage (shared borders stay identical), coordinates rounded pointwise, and the
  tolerance chosen by code as the smallest that passes the size, validity and no-gaps checks.
Reasoning and evidence: notebooks/part1.ipynb, NOTES.md (sections 1-2).
"""

import sys
from pathlib import Path

import pandas as pd

from src.common import (DATA_DIR, METRICS, assemble, base_layer, load_boundaries, load_fhfa_county,
                        validate_layer, write_outputs)


def build(release_dir: Path):
    county = load_fhfa_county(release_dir)
    latest = int(county.year.max())                      # latest year comes from the release, not hard-coded
    layer = base_layer(load_boundaries(), county, latest)
    final = assemble(layer, est={}, ct=pd.DataFrame(columns=METRICS, dtype=float))
    validate_layer(final, layer)
    return final


def main(release_dir: Path) -> None:
    final = build(release_dir)
    print(f"Part 1 | {release_dir} | data through {int(final.data_year.iloc[0])} |",
          final.status.value_counts().to_dict())
    write_outputs(final)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_DIR / "fhfa")
