# EcoRAMP – U.S. Power Plant Data

Reproducible pipeline that cleans EIA-860 plant and generator data (coordinates,
capacity, technology, operating status) for mapping.

## Data source
EIA Form 860, 2025 data (https://www.eia.gov/electricity/data/eia860/):
- `data/raw/plant.xlsx` – Schedule 2, plant locations
- `data/raw/generator.xlsx` – Schedule 3, generators (Operable, Proposed, Retired and Canceled sheets)

Raw files are never modified.

## Run
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python src/build.py
```

## Outputs (`data/processed/`)
| File | One row per | Contents |
|---|---|---|
| `generators_clean.csv` | generator | capacity, technology + `tech_group`, status + `status_group`, plant coordinates |
| `plants_clean.csv` | plant | location, utility, NERC region, balancing authority |
| `plants_summary.csv` | plant | MW by status group, `primary_tech_group`, `plant_status`, technologies present |
| `dropped_records.csv` | removed record | everything excluded, with `drop_reason` |

## Code
- `src/config.py` – paths, status-code and technology lookups, column selections
- `src/load.py` – read sheets with the correct header row, drop footnote rows
- `src/clean.py` – cleaning, join, plant summary, validation checks
- `src/build.py` – runs everything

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
  - Standby / Out of Service: SB, OS, OA
  - Proposed: P, L, T, U, V, TS
  - Retired: RE
  - Canceled / Postponed: CN, IP
- **Technology groups:** **EIA's ~27 technologies are mapped to 11 groups (Solar, Wind,
  Natural Gas, Coal, Nuclear, Hydro, Storage, Petroleum, Biomass & Waste, Geothermal, Other).
  Pumped hydro is grouped under Storage. See `TECH_GROUPS` in `src/config.py`.**
- **Plant summary:** `primary_tech_group` is the group with the most MW among existing
  (operating + standby) units, falling back to all units. `plant_status` is the most
  active status among the plant's generators (Operating > Standby > Proposed > Retired > Canceled).

## Validation
`build.py` stops with an error if: a status code or technology isn't in the lookup tables,
plant codes or (plant, generator) keys are duplicated, any coordinate is missing or outside
the U.S., any capacity is ≤ 0, or plant-summary MW doesn't add up to generator MW.

## Interactive map (`sample.ipynb`)
A Dash app that maps every existing plant, filterable by generation technology and capacity.
Run the notebook top to bottom; the last cell starts the app at http://127.0.0.1:8050
(set `jupyter_mode="inline"` to show it inside the notebook instead).

**Data used.** Only the *Operable* sheet of `generator.xlsx` (statuses OP, SB, OS, OA),
joined to `plant.xlsx` on Plant Code. Plants without coordinates are dropped first.

**Map table: `plants_by_tech` (one row per plant × category).**
- Generators are grouped by `category` (the notebook's 11-way simplification of `Technology`)
  and `tier` (Renewable / Fossil / Nuclear / Storage / Other).
- A plant with more than one category (e.g. gas + batteries) appears once per category,
  so filtering by category never hides part of a plant under another category's colour.
- Per row: total nameplate MW, generator count, technologies with counts, generator
  statuses with counts (e.g. "Operating (3), Standby / backup (1)"), first and last operating
  year, plus plant location, utility, sector, NERC region and balancing authority.
- Status is kept as detail in the hover rather than collapsed into a single plant status.

**Map design.**
- **Color = category**, with a fixed colour per category so filtering never repaints points.
- **Uniform marker size.** Capacity is shown in the hover, not by marker size: sizes range
  from under 1 MW to 6.5 GW, so sized bubbles either hide small plants or swamp the map.
- **Hover** shows plant, location, utility, category/tier, technologies, capacity,
  status, years online, sector, NERC region and balancing authority. Missing values show as "n/a".

**Filters.**
- **Category checklist** with All / None buttons. Hovering a category name lists the EIA
  technologies it includes.
- **Capacity range slider** on a log scale (0, 1, 10, 100, 1k, 10k MW), because capacity
  is very skewed; a linear slider would put almost every plant in its first few pixels.
  A summary line shows the selected range, plant count and GW currently shown.

**Performance choices.**
- **WebGL map (`go.Scattermap`)** on Carto map tiles, instead of the SVG-based
  `go.Scattergeo`, which slows down with ~15k points. Alaska and Hawaii are reached by
  panning rather than shown as insets.
- **Client-side filtering.** All map data (~6 MB) goes to the browser once in a `dcc.Store`.
  Filters are JavaScript clientside callbacks, so filter changes never call back to Python.
  `uirevision` keeps the zoom/pan position when filters change.

**Dependencies added:** `plotly`, `dash` (in `requirements.txt`).
