# EcoRAMP – U.S. Power Infrastructure Data

Reproducible pipeline that cleans EIA-860 plant and generator data (coordinates,
capacity, technology, operating status) and HIFLD transmission lines (geometry,
voltage class, status) for mapping.

## Data source
EIA Form 860, 2025 data (https://www.eia.gov/electricity/data/eia860/):
- `data/raw/plant.xlsx` – Schedule 2, plant locations
- `data/raw/generator.xlsx` – Schedule 3, generators (Operable, Proposed, Retired and Canceled sheets)

HIFLD Electric Power Transmission Lines (Oak Ridge National Laboratory; source dates
1996 – 2024-09-26), `data/raw/hifld/`:
- `transmission-lines-1-geojson.zip` – **used**; 94,619 lines, WGS84 lon/lat, read straight from the zip
- `transmission-lines-1-shapefile.zip` – same records in Web Mercator; kept for reference, not used
- `metadata.xml` – FGDC metadata (field definitions, `-999999` = missing number)

U.S. Census Bureau cartographic boundary file, states, 1:5,000,000 (2024),
`data/raw/census/cb_2024_us_state_5m.zip`
(https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_5m.zip), for state borders on the map.

EIA published statistics used only to check the pipeline (`data/reference/eia/`): Electric
Power Annual 2025 Table 4.3 and the state existing-capacity file.

Raw files are never modified.

## Run
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python src/build.py        # raw EIA + HIFLD files -> data/processed/  (~20 s)
python src/validate_eia.py # compare totals with EIA's published 2025 figures (reports/)
python src/infra_map.py    # data/processed/ -> index.html (~21 MB), opened at http://127.0.0.1:8050/
```

**How accurate is it?** Totals match EIA's published 2025 statistics exactly by energy
source, and within 2 MW for every state. Assumptions and limitations (nameplate vs net
summer, the 1 MW threshold, coordinate errors in EIA's data) are in
[`docs/DATA_NOTES.md`](docs/DATA_NOTES.md).

## Outputs (`data/processed/`)
| File | One row per | Contents |
|---|---|---|
| `generators_clean.csv` | generator | capacity, technology + `tech_group` + `tier`, status + `status_group`, plant coordinates |
| `plants_clean.csv` | plant | location, utility, sector, NERC region, balancing authority code + name |
| `plants_summary.csv` | plant | MW by status group, `primary_tech_group`, `plant_status`, technologies present |
| `transmission_lines.geojson` | line | full-detail geometry (WGS84) + the attributes below |
| `transmission_lines.csv` | line | `voltage_kv`, `voltage_class`, `voltage_inferred`, `current_type`, `underground`, `status`, `owner`, substations, `length_km`, source/validation dates |
| `states.geojson` | state | 50 states + DC borders (Census 1:5M), `state`, `state_name` |
| `plant_state_check.csv` | plant | plants whose coordinates are > 5 km outside their reported state (`located_state`, `distance_km`, `issue`) |
| `dropped_records.csv` | removed record | everything excluded (plants, generators, lines), with `drop_reason` and `record_type` |
| `manifest.json` | input file | SHA-256 of each raw input and pipeline source file used by the build |

## Code
- `src/config.py` – paths, status-code and technology lookups, column selections
- `src/load.py` – read sheets with the correct header row, drop footnote rows
- `src/clean.py` – cleaning, join, plant summary, validation checks
- `src/transmission.py` – HIFLD transmission lines: load, clean, voltage classes, validation, GeoJSON writer
- `src/boundaries.py` – Census state borders: load, keep 50 states + DC, validate; checks plant coordinates against reported state
- `src/validate_eia.py` – compares capacity by energy source and by state with EIA's published tables
- `src/manifest.py` – fingerprints inputs + code so the map can detect stale processed data
- `src/build.py` – runs everything
- `src/infra_map.py` – loads map layers from `data/processed/` only, packs them and writes `index.html`
- `src/map_ui/` – the explorer page: `template.html`, `style.css`, `core.js` (filtering and
  aggregation, no DOM, so it can be tested in node), `ui.js` (controls, map, tiles, charts, table)

## Cleaning decisions
- **Header:** EIA sheets have a title line; the real header is row 2 (`header=1`).
- **Footnotes:** trailing `NOTE: …` rows are dropped (real rows have a numeric Plant Code).
- **Coordinates:** converted to numeric; blanks become missing. Plants with missing
  coordinates or coordinates outside the U.S. bounding box (lat 17–72, lon −180 to −64)
  are dropped. In the 2025 data, 28 placeholder plants (e.g. "Unsited", "Future Gen Plant 1")
  have no coordinates; their 69 generators (all canceled) are dropped too.
- **Capacity:** `nameplate_mw` must be > 0.
- **Status groups** (from EIA status codes):
  - Operating: OP
  - Standby: SB (available, not normally used)
  - Out of Service: OS (not expected back next year), OA (expected back next year)
  - Proposed: P, L, T, U, V, TS
  - Retired: RE
  - Canceled / Postponed: CN, IP
- **Technology groups:** **EIA's ~27 technologies are mapped to 11 groups (Solar, Wind,
  Natural Gas, Coal, Nuclear, Hydro, Storage, Petroleum, Biomass & Waste, Geothermal, Other).
  Pumped hydro is grouped under Storage; compressed-air storage (gas-fired) under Natural Gas.
  See `TECH_GROUPS` in `src/config.py`.**
- **Tiers:** each technology group maps to Renewable / Fossil / Nuclear / Storage / Other
  (`TECH_GROUP_TIERS` in `src/config.py`).
- **Plant summary:** `primary_tech_group` is the group with the most MW among existing
  (operating + standby + out of service) units, falling back to all units. `plant_status` is the most
  active status among the plant's generators (Operating > Standby > Out of Service > Proposed > Retired > Canceled).

### Transmission lines
- **Missing values:** HIFLD's `-999999` (numbers) and `NOT AVAILABLE` (text) become missing.
  Owner and substation placeholders (`UNKNOWN…`, `TAP…`) are treated as missing too.
- **Voltage class:** taken from the reported `VOLTAGE` where present, using contiguous bins
  (Under 100, 100–161, 220–287, 345, 500, 735 kV and above; see `VOLTAGE_CLASSES`), and from
  HIFLD's `VOLT_CLASS` only when `VOLTAGE` is missing. Lines flagged DC (in `VOLT_CLASS` or
  `TYPE`) get their own `DC` class. 5 lines where `VOLT_CLASS` contradicts `VOLTAGE` follow `VOLTAGE`.
  ~9% of lines have no voltage at all (`Unknown voltage`).
- **Inferred voltage:** HIFLD inferred `VOLTAGE`/`VOLT_CLASS` for ~62% of lines from imagery
  and substation connectivity; kept as `voltage_inferred` and shown in the map hover.
- **Status:** In service, Unknown (~22%), Inactive (91), Under construction (25). The map shows
  In service + Unknown (`EXISTING_LINE_STATUSES`); all statuses stay in the processed files.
- **Extent:** same U.S. bounding box as plants; drops 4 lines in Guam. Puerto Rico, Alaska
  and Hawaii are kept.
- **Length:** `length_km` is geodesic. HIFLD's `Shape__Length` is in Web Mercator metres and
  overstates length by 1/cos(latitude) (≈ 1.23 M vs 0.95 M km in total).
- **Geometry:** all geometries valid and non-empty; full detail kept (rounded to 1e-6°).

### State boundaries
- Keep the 50 states + DC (the states in the plant data); territories dropped.
- Alaska's islands past the antimeridian are dropped (same bounding box as plants).
- NAD83 coordinates used as WGS84 (≈ 1–2 m apart, far below the 1:5M scale).
- Plant coordinates are checked against the reported state (5 km tolerance for generalized
  coastlines). Mismatches are listed in `plant_state_check.csv`, not dropped: the reported state
  is always used for totals.

## Validation
`build.py` stops with an error if: a status code or technology isn't in the lookup tables,
plant codes or (plant, generator) keys are duplicated, any coordinate is missing or outside
the U.S., any capacity is ≤ 0, or plant-summary MW doesn't add up to generator MW.
For transmission it stops if a `VOLT_CLASS` or `STATUS` value is unmapped, line IDs repeat,
a geometry is invalid or outside the U.S., or a line lacks a class, status or positive length.
For borders it stops unless there are exactly 50 states + DC, all valid, covering every plant state.
`validate_eia.py` then checks the totals against EIA's published figures (see `docs/DATA_NOTES.md`).

## Infrastructure explorer (`index.html`)
One self-contained page (only the map tiles need internet). Build and open it with
`python src/infra_map.py` (Ctrl+C to stop) or the last cell of `sample.ipynb`. Both serve it at
`http://127.0.0.1:8050/` from your own machine (nothing is exposed to the network).
**Don't double-click `index.html`:** the map engine bundled with Plotly (MapLibre 6) can't load
map data on a `file://` page, so the map stays blank (tooltips still work); the page shows a
notice when opened that way. `python src/infra_map.py --no-serve` only writes the file.

**Layout:** summary tiles across the top, a filter panel on the left, the map, then charts
and a state table below.

**Controls (left panel)**
- **Find a plant:** type part of a name, pick a result, and the map zooms there and shows a
  detail card (location, utility, region, and per technology: MW by status, technologies,
  generator statuses, years online). Clicking a dot on the map opens the same card.
- **Layers:** show or hide Power plants and Transmission lines.
- **Where:** State and NERC region. Picking one filters plants, tiles, charts and table.
  A state zooms the map to its full outline, draws a bold border and fades everything outside
  it (basemap and lines). Thin borders for all states are always shown (Census 1:5M). A NERC
  region zooms to its plants. Transmission lines are not yet filtered by state.
- **Plant status:** Operating (on by default), Standby, Out of service. Capacity, counts and
  charts add up only the ticked statuses. A dot is faded when that technology at that plant
  has no operating capacity (only standby / out of service).
- **Technology:** 11 groups with colour swatches (the panel is the map legend). Hover a
  name to see the EIA technologies in it. All / None shortcuts.
- **Capacity:** log-scale range (0 – 10 GW), applied to each technology's capacity at a
  plant, counting ticked statuses only. Log scale because capacity is very skewed.
- **Transmission voltage:** voltage classes with line swatches; Under 100 kV and Unknown
  voltage start off (~39k mostly short lines that clutter the national view).
- **Reset all filters.**

**Summary indicators**
- **Tiles:** plants shown (unique plants), capacity shown, a per-status breakdown when two
  or more statuses are ticked, and transmission km / line count.
- **Installed capacity by state:** top 15 states, stacked by technology. It keeps showing
  other states when one is selected (the chosen state is highlighted) so it stays comparable.
  Click a bar to focus that state; click again to clear.
- **Capacity by technology:** for the current selection; hover for share and plant count.
- **State table:** every state with plants, capacity shown, per-status GW and largest
  technology; click a row to focus; **Download CSV** exports it.

**Counting rules (no double counting).** Plant counts are always unique plant codes, so a
plant with gas turbines and batteries counts once in totals. Only the per-technology plant
counts overlap, which the chart says. Capacity is summed per generator, so it never repeats.
All totals were reconciled with pandas on `generators_clean.csv` (national, per status,
all 51 states, single-state filter).

**Data used.** Only the cleaned outputs: `generators_clean.csv`, `plants_clean.csv`,
`transmission_lines.geojson`. Plants: generators whose `status_group` is in
`EXISTING_STATUS_GROUPS`; lines: `status` in `EXISTING_LINE_STATUSES`. The loaders stop if
`data/processed/` was built from different raw files or pipeline code (`manifest.json`),
so rerun `python src/build.py` after changes.

**Design choices**
- **Colour = technology** (fixed per group, so filtering never repaints dots); **uniform dot
  size** (capacity spans < 1 MW to 6.5 GW; sized bubbles hide small plants or swamp the map).
- **Transmission:** validated one-hue gray ramp, darker and wider for higher voltage, drawn
  beneath the plants; DC lines in magenta since they are not on the AC scale. Hover shows
  voltage (flagged when inferred), owner, substations, length, status.
- Legend clicks are off, so the panel is the only filter and the numbers always match the map.

**Performance**
- WebGL map on Carto tiles; all filtering runs in the browser. Plants are Plotly
  `scattermap` traces.
- Lines are simplified to ~110 m for drawing (2.85 M → 0.53 M vertices; the processed
  GeoJSON keeps full detail), sent as delta-encoded integers and decoded once into a GeoJSON
  source added directly to the map engine (MapLibre), one layer per voltage class. Filters
  only switch layer visibility. Lines used to be Plotly traces, which re-sent every vertex on
  each filter change and made the page slow; don't move them back into `Plotly.react`.
  Line hover text is built only for the line under the cursor.
- If the background tiles fail to load or the browser drops the WebGL context, a notice
  appears on the map instead of a silent blank.
- Plant hover text is cached per status combination; a filter pass takes ~1–2 ms.
- Page size ~20 MB (Plotly 4.8 MB, plants ~6 MB, lines ~9 MB).

**Adding a layer.** Clean and validate it in the pipeline (writing to `data/processed/`), add
a `load_<layer>_layer()` and `_<layer>_payload()` in `infra_map.py`, then filter/aggregate it
in `map_ui/core.js` and draw it in `map_ui/ui.js`.

**Dependencies added:** `plotly`, `shapely`, `pyshp` (Census shapefile reader) (in `requirements.txt`).
