# GTFS Data Sources

All feeds are downloaded once and stored offline in `data/feeds/`. No network calls happen at runtime.

## Primary Feed (Train — §12.1)

| Field | Value |
|---|---|
| File | `data/feeds/madison.zip` |
| Feed ID | `madison` |
| Agency | Metro Transit – City of Madison (`http://mymetrobus.com/`) |
| Download URL | `http://transitdata.cityofmadison.com/GTFS/mmt_gtfs.zip` |
| Feed Version | `S074_202612081558` (valid `2026-12-06` to `2027-03-06`) |
| Downloaded Date | `2026-12-10` |
| Licence | City of Madison Metro Transit Data Developer License Agreement and Terms of Use (`terms_of_use.txt` in zip; free reuse/redistribution to promote public transit; optional attribution: "Data provided under license granted by City of Madison, WI, Metro Transit.") |
| Time Zone | `US/Central` (single zone) |
| Size / Structure | 1,682 stops (599 duplicate stop names with distinct platform IDs), `shapes.txt` present, `block_id` on 100% of trips, `calendar.txt` + `calendar_dates.txt` (257 exceptions), `stop_times.txt` includes `>=24:00` times (up to `26:16`) |
| Selected Service Dates | `2026-12-10` (weekday, 1,704 trips, 211 `block_id` blocks), `2026-12-12` (saturday, 943 trips, 79 blocks), `2026-12-13` (sunday, 819 trips, 62 blocks) |

## Validation Feed (§12.1)

| Field | Value |
|---|---|
| File | `data/feeds/kingston.zip` |
| Feed ID | `kingston` |
| Agency | Kingston Transit (City of Kingston, ON) |
| Download URL | `https://api.cityofkingston.ca/gtfs/gtfs.zip` |
| Feed Version | `1/20261208 13:28:16/20261209 04:00:00` (valid `2026-12-07` to `2027-12-08`) |
| Downloaded Date | `2026-12-10` |
| Licence | Open Data Licence – City of Kingston (open reuse with attribution) |
| Time Zone | `America/Toronto` (single zone) |
| Size / Structure | 795 stops (213 duplicate stop names with distinct IDs), `shapes.txt` present, `block_id` on 100% of trips, `calendar_dates.txt` (367 rows), `stop_times.txt` includes `>=24:00` times (up to `25:27`) |
| Selected Service Dates | `2026-12-10` (weekday, 1,485 trips, 103 blocks), `2026-12-12` (saturday, 1,228 trips, 66 blocks), `2026-12-13` (sunday, 1,026 trips, 58 blocks) |

## Selection Checklist (§6.4)

- Weekday trips between 800 and 3,000: **Yes** (Madison: 1,704; Kingston: 1,485)
- `block_id` present on most trips: **Yes** (100% on both)
- `shapes.txt` present: **Yes** (both)
- Licence allows reuse: **Yes** (both documented above)
- Single time zone: **Yes** (`US/Central` / `America/Toronto`)

## Synthetic Edge-Case Fixtures (Tests)

Because neither `madison.zip` nor `kingston.zip` has non-empty `frequencies.txt` rows (Madison has a header-only `frequencies.txt`), acceptance test `T09` (frequency expansion) and `T13` (5,000-trip stress benchmark) generate deterministic in-memory/temporary GTFS `.zip` fixtures inside `tests/` while exercising the exact same `fleetkit.ingest` pipeline.

## Population demand (coverage screening, Phase 10)

| Field | Value |
|---|---|
| File | `data/demand/madison_census2020_blocks.csv` (`geoid,lat,lon,population`; 8,199 populated blocks, 561,504 residents = Dane County, WI) |
| Dataset | US Census Bureau, 2020 Decennial Census, P.L. 94-171 redistricting data, block-level total population (`POP100`) with internal points (`INTPTLAT`, `INTPTLON`) |
| Resolution | Census block (one internal point per block); binned into 250 m cells by `fleetkit/coverage.py` |
| Retrieved via | TIGERweb REST, `https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Census2020/MapServer/10/query?where=STATE='55' AND COUNTY='025' AND POP100>0&outFields=GEOID,INTPTLAT,INTPTLON,POP100&returnGeometry=false&f=json` (paged with `resultOffset`) |
| Download date | 2026-12-11 |
| Licence | US federal government work, public domain (17 U.S.C. § 105) |
| Clipping | At run time, points outside the Madison stop-network bounding box + 1.5 km are dropped (the share is "residents of the service area", not of the county); the clip counts are recorded in `metrics.json` → `coverage.demand_clip` |
| Used as | default demand for feed `madison` (`config.yaml` → `coverage.demand_files`) |

**Kingston has no population file.** Its coverage uses the stop-density proxy, which the app shows with a red banner and which is reported as `stop_access_share` (never as people). Manual steps to add it: download Statistics Canada 2021 Census dissemination-area population (Census Profile, geography "Dissemination area", CSD Kingston 3510010) and the DA representative points from the 2021 Geographic Attribute File, join on `DAUID`, write `lat,lon,population` to `data/demand/kingston_census2021_da.csv`, and add it under `coverage.demand_files` in `config.yaml`.
