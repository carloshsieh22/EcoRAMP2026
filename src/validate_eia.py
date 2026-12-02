"""Compare the pipeline's capacity totals with EIA's published 2025 statistics.

    python src/validate_eia.py     # after python src/build.py

Reference files (downloaded from eia.gov, kept unmodified in data/reference/eia/):
  epa_04_03.xlsx            Electric Power Annual 2025, Table 4.3 "Existing Capacity by
                            Energy Source, 2025" (released 2026-10-21)
                            https://www.eia.gov/electricity/annual/xls/epa_04_03.xlsx
  existcapacity_annual.xlsx "Existing Nameplate and Net Summer Capacity by Energy Source,
                            Producer Type and State, 1990-2025" (released 2026-10-07)
                            https://www.eia.gov/electricity/data/state/existcapacity_annual.xlsx

What is compared: "existing" = EIA-860 Operable sheet = statuses OP + SB + OS + OA,
utility scale (plants >= 1 MW), 50 states + DC. Writes reports/eia_comparison_*.csv and
prints a summary. Exits non-zero if any difference exceeds TOLERANCE, so it can run in CI.
"""
import sys

import pandas as pd

from config import EXISTING_STATUS_GROUPS, PROCESSED_DIR, ROOT
from manifest import check_manifest

REF_DIR = ROOT / "data" / "reference" / "eia"
REPORT_DIR = ROOT / "reports"
TOLERANCE = 0.005   # 0.5% relative difference flags a category / state for investigation

# EIA-860 primary energy source code -> Electric Power Annual Table 4.3 category, following
# the table's own notes (e.g. propane PG counts as Petroleum, waste heat WH as Other).
# Water and sun are split by prime mover below.
EPA_CATEGORY = {
    **dict.fromkeys(["ANT", "BIT", "SUB", "LIG", "WC", "RC", "SGC"], "Coal"),
    **dict.fromkeys(["DFO", "RFO", "JF", "KER", "PC", "WO", "SGP", "PG"], "Petroleum"),
    "NG": "Natural Gas",
    **dict.fromkeys(["BFG", "OG"], "Other Fossil Gas"),
    "NUC": "Nuclear",
    "WND": "Wind",
    **dict.fromkeys(["WDS", "WDL", "BLQ"], "Wood and Wood-Derived Fuels"),
    "GEO": "Geothermal",
    **dict.fromkeys(["MSW", "MSB", "LFG", "OBG", "OBL", "OBS", "AB", "SLW"], "Other Biomass"),
    **dict.fromkeys(["MWH", "H2", "MSN", "PUR", "SUN_OTHER", "SU", "TDF", "OTH", "WH"], "Other Energy Sources"),
}


def epa_category(gens: pd.DataFrame) -> pd.Series:
    cat = gens["energy_source"].map(EPA_CATEGORY)
    water, sun = gens["energy_source"].eq("WAT"), gens["energy_source"].eq("SUN")
    cat[water] = gens.loc[water, "prime_mover"].map({"PS": "Hydroelectric Pumped Storage"}) \
        .fillna("Hydroelectric Conventional")
    # EIA files solar by technology, not prime mover (e.g. Tooele Army Depot: technology
    # "Solar Thermal", prime mover OT, generator id "PV1" -> counted as Solar Thermal)
    cat[sun] = gens.loc[sun, "technology"].str.startswith("Solar Thermal").map(
        {True: "Solar Thermal", False: "Solar Photovoltaic"})
    missing = sorted(set(gens.loc[cat.isna(), "energy_source"]))
    if missing:
        raise ValueError(f"No Table 4.3 category for energy source code(s) {missing}; add to EPA_CATEGORY")
    return cat


def load_existing() -> pd.DataFrame:
    check_manifest()
    g = pd.read_csv(PROCESSED_DIR / "generators_clean.csv", low_memory=False)
    return g[g["status_group"].isin(EXISTING_STATUS_GROUPS)].assign(category=lambda d: epa_category(d))


def published_by_source() -> pd.DataFrame:
    t = pd.read_excel(REF_DIR / "epa_04_03.xlsx", header=1)
    t = t[t["Facility Type"].eq("Utility Scale")]
    return t.rename(columns={"Energy Source": "category", "Number of Generators": "eia_generators",
                             "Generator Nameplate Capacity": "eia_nameplate_mw",
                             "Net Summer Capacity": "eia_summer_mw"})[
        ["category", "eia_generators", "eia_nameplate_mw", "eia_summer_mw"]]


def published_by_state() -> pd.DataFrame:
    x = pd.read_excel(REF_DIR / "existcapacity_annual.xlsx", header=1)
    x = x[(x["Year"] == 2025) & (x["Producer Type"] == "Total Electric Power Industry")
          & (x["Fuel Source"] == "All Sources") & (x["State Code"] != "US")]
    x = x.copy()
    for c in ["Generators", "Facilities", "Nameplate Capacity (Megawatts)", "Summer Capacity (Megawatts)"]:
        x[c] = pd.to_numeric(x[c])
    return x.rename(columns={"State Code": "state", "Generators": "eia_generators", "Facilities": "eia_facilities",
                             "Nameplate Capacity (Megawatts)": "eia_nameplate_mw",
                             "Summer Capacity (Megawatts)": "eia_summer_mw"})[
        ["state", "eia_generators", "eia_facilities", "eia_nameplate_mw", "eia_summer_mw"]]


def _diff(df: pd.DataFrame, pairs: dict[str, str]) -> pd.DataFrame:
    for ours, eia in pairs.items():
        df[f"{ours}_diff"] = (df[ours] - df[eia]).round(1)
        df[f"{ours}_diff_pct"] = (100 * df[f"{ours}_diff"] / df[eia]).round(2)
    return df


def compare() -> tuple[pd.DataFrame, pd.DataFrame]:
    g = load_existing()
    by_source = (g.groupby("category").agg(generators=("nameplate_mw", "size"), nameplate_mw=("nameplate_mw", "sum"),
                                           summer_mw=("summer_mw", "sum"))
                 .reset_index())
    pub = published_by_source()
    for c in ["eia_generators", "eia_nameplate_mw", "eia_summer_mw"]:
        pub[c] = pd.to_numeric(pub[c])
    src = pub.merge(by_source, on="category", how="outer")
    total = src[src["category"] != "Total"].drop(columns="category").sum(numeric_only=True)
    src = src[src["category"] != "Total"]
    src = pd.concat([src, pd.DataFrame([{"category": "Total", **total}])], ignore_index=True)
    src = _diff(src, {"generators": "eia_generators", "nameplate_mw": "eia_nameplate_mw", "summer_mw": "eia_summer_mw"})

    by_state = (g.groupby("state").agg(generators=("nameplate_mw", "size"), facilities=("plant_code", "nunique"),
                                       nameplate_mw=("nameplate_mw", "sum"), summer_mw=("summer_mw", "sum"))
                .reset_index())
    st = published_by_state().merge(by_state, on="state", how="outer")
    st = _diff(st, {"generators": "eia_generators", "facilities": "eia_facilities",
                    "nameplate_mw": "eia_nameplate_mw", "summer_mw": "eia_summer_mw"})
    return src.round(1), st.round(1)


def main() -> int:
    src, st = compare()
    REPORT_DIR.mkdir(exist_ok=True)
    src.to_csv(REPORT_DIR / "eia_comparison_by_source.csv", index=False)
    st.to_csv(REPORT_DIR / "eia_comparison_by_state.csv", index=False)
    pd.set_option("display.width", 200)
    print("By energy source (EPA Table 4.3), existing = OP+SB+OS+OA, MW:")
    print(src[["category", "generators", "eia_generators", "nameplate_mw", "eia_nameplate_mw",
               "nameplate_mw_diff_pct", "summer_mw", "eia_summer_mw", "summer_mw_diff_pct"]].to_string(index=False))
    flagged = st[(st[["nameplate_mw_diff_pct", "summer_mw_diff_pct", "facilities_diff_pct"]].abs() > 100 * TOLERANCE)
                 .any(axis=1) | st.isna().any(axis=1)]
    print(f"\nBy state: {len(st)} states compared; {len(flagged)} differ by more than {TOLERANCE:.1%} "
          f"(nameplate, net summer or facility count):")
    if len(flagged):
        print(flagged[["state", "facilities", "eia_facilities", "nameplate_mw", "eia_nameplate_mw",
                       "nameplate_mw_diff_pct", "summer_mw_diff_pct"]].to_string(index=False))
    bad_src = src[(src[["nameplate_mw_diff_pct", "summer_mw_diff_pct"]].abs() > 100 * TOLERANCE).any(axis=1)]
    print(f"\nWrote reports/eia_comparison_by_source.csv and reports/eia_comparison_by_state.csv")
    return 1 if len(bad_src) or len(flagged) else 0


if __name__ == "__main__":
    sys.exit(main())
