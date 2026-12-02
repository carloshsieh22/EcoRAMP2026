# Data notes: comparison with EIA, assumptions and limitations

How far the numbers in this project can be trusted, how they relate to figures EIA
publishes, and what the data does not cover. Reproduce the comparison with:

```bash
python src/build.py
python src/validate_eia.py   # writes reports/eia_comparison_by_source.csv and _by_state.csv
```

`validate_eia.py` exits with an error if any energy source or state differs from EIA by more
than 0.5%, so it can run as a check after every rebuild.

## 1. Comparison with EIA published statistics

**Reference figures** (unmodified copies in `data/reference/eia/`):
- *Electric Power Annual 2025*, Table 4.3 "Existing Capacity by Energy Source, 2025"
  (released 2026-10-21): https://www.eia.gov/electricity/annual/xls/epa_04_03.xlsx
- "Existing Nameplate and Net Summer Capacity by Energy Source, Producer Type and State,
  1990–2025" (released 2026-10-07): https://www.eia.gov/electricity/data/state/existcapacity_annual.xlsx

**What is compared:** existing generators (statuses OP + SB + OS + OA, the EIA-860
"Operable" sheet), utility scale, 50 states + DC. Each generator is assigned to EIA's
energy-source category from its primary energy source code, following the notes under
Table 4.3. For example, propane counts as Petroleum, waste heat as Other Energy Sources,
and black liquor as Wood. See `EPA_CATEGORY` in `src/validate_eia.py`.

### National, by energy source: exact match

| EIA category | Generators | Nameplate MW | Net summer MW | Difference vs EIA |
|---|---:|---:|---:|---|
| Natural Gas | 6,758 | 578,378.8 | 513,400.6 | none |
| Coal | 448 | 182,490.1 | 168,598.5 | none |
| Wind | 1,573 | 159,732.2 | 159,032.0 | none |
| Solar Photovoltaic | 7,999 | 152,894.7 | 151,956.9 | none |
| Nuclear | 96 | 103,698.4 | 98,423.3 | none |
| Hydroelectric Conventional | 3,981 | 80,060.9 | 79,970.5 | none |
| Other Energy Sources (incl. batteries) | 1,091 | 45,344.9 | 44,854.9 | none |
| Petroleum | 3,826 | 31,993.7 | 27,616.4 | none |
| Hydroelectric Pumped Storage | 150 | 22,224.1 | 23,035.1 | none |
| Wood and Wood-Derived Fuels | 271 | 8,011.1 | 7,103.9 | none |
| Other Biomass | 1,483 | 4,511.8 | 3,962.6 | none |
| Geothermal | 163 | 4,049.2 | 2,683.9 | none |
| Other Fossil Gas | 67 | 1,947.1 | 1,773.1 | none |
| Solar Thermal | 12 | 1,405.0 | 1,392.0 | none |
| **Total** | **27,918** | **1,376,742.0** | **1,283,803.7** | **none** (EIA: 1,283,803.8, rounding) |

Investigated along the way: before the mapping was corrected, one 1.5 MW unit was
counted as solar PV instead of solar thermal. Tooele Army Depot (UT, plant 59817) reports
technology "Solar Thermal without Energy Storage" but prime mover OT and generator ID "PV1".
EIA classifies by technology, and so does the comparison. The unit's own record is
inconsistent, so it may really be PV.

### By state: within 1 generator and 2 MW of EIA

All 51 states match EIA's state file to within **1 generator, 1 facility and 1.9 MW**
(largest difference: Nebraska, +1 generator / +1.9 MW). No state differs by more than
0.02%. The small differences are between EIA's own products, not caused by the pipeline:
- EIA's state file totals 27,916 generators and 1,376,740.7 MW. That is 2 generators and
  1.3 MW fewer than EIA's own Table 4.3, which matches this project exactly.
- The leftover net summer differences (≤ 1.1 MW per state) are rounding: the state file sums
  values rounded to two decimals.
- California: EIA's state file has one more facility and generator (0.9 MW). Nebraska, New
  York and Wyoming have one more generator each in EIA-860 than in the state file.

**Facility counts:** this project counts 14,327 unique existing plants; EIA's state file
counts 14,328. A plant with several technologies is counted once, as EIA does.

### Why the explorer's numbers can look different from EIA headlines

The data matches EIA. The differences people notice come from **which** figure is quoted:

| Figure | Value | Why it differs |
|---|---:|---|
| Explorer default (Operating only) | 1,350.2 GW | Standby (8.8 GW) and out-of-service units (17.7 GW: 10.6 OS + 7.1 OA) are unticked by default. Tick all three to get EIA's total. |
| EIA existing capacity, nameplate | 1,376.7 GW | Same as the explorer with all three statuses ticked. |
| EIA existing capacity, net summer | 1,283.8 GW | The figure most EIA summaries quote. Net summer is what a unit can deliver at summer peak after its own station use, about 7% below nameplate overall (gas −11%, geothermal −34%, wind/solar < 1%). The explorer uses nameplate. |
| Including small-scale solar | +59.1 GW (net summer, estimate) | Rooftop and other systems under 1 MW are not in EIA-860. EIA estimates them separately; they are not in this data or any total here. |

**Technology groups vs EIA categories.** The explorer's 11 groups regroup EIA's categories
with no capacity lost. Grouping is by technology; EIA's table groups by primary fuel.

| Explorer group | = EIA categories | GW |
|---|---|---:|
| Natural Gas | Natural Gas (incl. compressed-air storage) | 578.4 |
| Coal / Wind / Nuclear / Geothermal / Petroleum | the same-named category | 182.5 / 159.7 / 103.7 / 4.0 / 32.0 |
| Hydro | Hydroelectric Conventional | 80.1 |
| Solar | Solar Photovoltaic + Solar Thermal | 154.3 |
| Storage | Pumped Storage (22.2) + batteries/flywheels (43.7, inside "Other Energy Sources") | 65.9 |
| Biomass & Waste | Wood (8.0) + Other Biomass (4.5) | 12.5 |
| Other | Other Fossil Gas (1.9) + rest of Other Energy Sources (hydrogen, purchased steam, waste heat, other: 1.7) | 3.6 |

## 2. Assumptions

- **"Installed capacity" = nameplate MW** (manufacturer rating; for solar PV, the AC rating).
  It is not what plants produce (generation) or what they can deliver at peak (net summer).
- **"Existing" = Operating + Standby + Out of Service** (EIA's "operable"). Out-of-service
  units count even if they never return (OS), as in EIA's totals. The explorer shows
  Operating only by default; the other two are opt-in checkboxes.
- **Status is per generator, not per plant.** A plant can have operating and standby units;
  its capacity is split by status. Every plant count uses unique plant codes, so a plant with
  several technologies or statuses counts once in totals. In the per-technology chart it
  counts once in each technology it has, so those counts add up to more than the total.
- **State = the state EIA reports for the plant**, even when its coordinates fall elsewhere
  (see §3). Capacity is assigned to a single point, the plant location.
- **Technology grouping** is a presentation choice (see the table above). Pumped hydro is
  shown as Storage, not Hydro, so "Hydro" is about 22 GW lower than "all hydro" figures.
- **Snapshot date:** EIA-860 2025 reflects units as of 31 Dec 2025 (final data released
  10 Sep 2026). HIFLD lines have source dates from 1996 to Sep 2024; Census borders are 2024.

## 3. Limitations and known data issues

**Coverage**
- **Plants under 1 MW are excluded** by EIA-860's reporting threshold. That leaves out most
  rooftop solar (≈ 59 GW nationally) and small batteries and generators. In states with
  lots of rooftop solar (CA, AZ, NJ, MA…), true solar capacity is far higher than shown.
- **No Puerto Rico or other territories:** the 2025 EIA-860 files used here contain no plants
  outside the 50 states + DC. HIFLD does include Puerto Rico lines (shown on the map).
- **Behind-the-meter and off-grid** generation not connected to the grid is not reported.

**Location quality** (`data/processed/plant_state_check.csv`, checked at every build)
- 23 plants have coordinates more than 5 km outside their reported state:
  - **14 are offshore wind or coastal plants** correctly located in the sea or a lake
    (e.g. Vineyard Wind 1, Coastal Virginia Offshore Wind, South Fork Wind).
  - **About 9 look like coordinate errors in EIA's data.** Examples: Big Creek Solar (reported
    AR) plotted in California, 2,600 km away; Mullin Creek #1 (MO) in Kansas, 356 km;
    Okolona Solar (MS) in Kentucky, 308 km; Delta Solar Plant (LA) in Mississippi;
    Deckerville Solar Park (MI) in Lake Huron. These dots appear in the wrong place on the map.
    Capacity and state totals are unaffected, because they use the reported state.
- 28 placeholder plants ("Unsited", "Future Gen Plant 1") have no coordinates; all 69 of
  their generators are canceled, so no existing capacity is lost.

**Capacity semantics**
- **Nameplate overstates deliverable capacity**, especially for thermal and geothermal plants
  (see above). Wind and solar nameplate says nothing about how often they actually produce.
- **Battery MW measures power, not energy:** a 100 MW / 400 MWh battery shows as 100 MW.
  Hours of storage are not in this data.
- **Standby and out-of-service capacity** uses estimates "based on historical performance"
  (EIA-860 instructions), so it is less reliable than operating capacity.
- **Some records are internally inconsistent** (e.g. the Tooele solar unit above). Values
  are kept as reported; there is no attempt to correct EIA's data.

**Transmission lines (HIFLD)**
- About 62% of line voltages are **inferred** by HIFLD, and 9% are unknown. Voltage classes
  are good for broad patterns, not authoritative for any single line.
- 22% of lines have status "Unknown"; they are shown as existing.
- **HIFLD's own errors:** the Pacific DC Intertie is recorded as 1000 kV; it is a ±500 kV line.
- Lines are not yet assigned to states, so the state filter does not filter lines and the
  transmission tile is always nationwide. The Census borders now in the pipeline make this
  possible.
- No line capacity (MW ratings), ownership shares or planned lines.

**Boundaries**
- Census 1:5,000,000 borders are generalized; coastal and riverside plants can sit just
  outside them. The location check therefore allows 5 km.
