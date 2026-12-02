"""Cleaning, joining and validation rules for plants and generators."""
import logging

import pandas as pd

from config import (EXISTING_STATUS_GROUPS, GENERATOR_COLUMNS, LAT_RANGE,
                    LON_RANGE, PLANT_COLUMNS, STATUS_CODES, TECH_GROUP_TIERS,
                    TECH_GROUPS)

log = logging.getLogger(__name__)


def _strip_strings(df: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace in text cells; blank strings -> NA. Non-strings untouched."""
    df = df.copy()
    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].map(lambda v: (v.strip() or pd.NA) if isinstance(v, str) else v)
    return df


def clean_plants(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (clean plants, dropped plants with a `drop_reason`)."""
    df = raw[list(PLANT_COLUMNS)].rename(columns=PLANT_COLUMNS)
    df = _strip_strings(df)
    df["plant_code"] = df["plant_code"].astype("int64")
    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")

    missing = df["latitude"].isna() | df["longitude"].isna()
    out_of_bounds = ~missing & ~(
        df["latitude"].between(*LAT_RANGE) & df["longitude"].between(*LON_RANGE))
    duplicate = df["plant_code"].duplicated()

    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    reason[duplicate] = "duplicate plant_code"
    reason[out_of_bounds] = "coordinates outside U.S."
    reason[missing] = "missing coordinates"

    dropped = df[reason.notna()].assign(drop_reason=reason[reason.notna()])
    for r, n in dropped["drop_reason"].value_counts().items():
        log.info("Plants dropped (%s): %d", r, n)
    return df[reason.isna()].reset_index(drop=True), dropped.reset_index(drop=True)


def clean_generators(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (clean generators, dropped generators with a `drop_reason`)."""
    df = raw.reindex(columns=[*GENERATOR_COLUMNS, "source_sheet"]).rename(columns=GENERATOR_COLUMNS)
    df = _strip_strings(df)
    df["plant_code"] = pd.to_numeric(df["plant_code"]).astype("int64")
    for col in ["nameplate_mw", "summer_mw", "winter_mw"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in ["operating_year", "planned_retirement_year", "retirement_year",
                "expected_online_year", "utility_id"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    unknown_status = set(df["status_code"].dropna()) - set(STATUS_CODES)
    unknown_tech = set(df["technology"].dropna()) - set(TECH_GROUPS)
    if unknown_status or unknown_tech:
        raise ValueError(f"Unmapped values - add them to config.py. "
                         f"Status: {unknown_status or '-'}; Technology: {unknown_tech or '-'}")

    df["status_group"] = df["status_code"].map(lambda s: STATUS_CODES[s][0], na_action="ignore")
    df["status_description"] = df["status_code"].map(lambda s: STATUS_CODES[s][1], na_action="ignore")
    df["tech_group"] = df["technology"].map(TECH_GROUPS)
    df["tier"] = df["tech_group"].map(TECH_GROUP_TIERS)

    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    reason[~(df["nameplate_mw"] > 0)] = "missing or non-positive capacity"
    reason[df["technology"].isna()] = "missing technology"
    reason[df["status_code"].isna()] = "missing status"

    dropped = df[reason.notna()].assign(drop_reason=reason[reason.notna()])
    for r, n in dropped["drop_reason"].value_counts().items():
        log.info("Generators dropped (%s): %d", r, n)
    return df[reason.isna()].reset_index(drop=True), dropped.reset_index(drop=True)


def join_coordinates(gens: pd.DataFrame, plants: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach plant coordinates. Returns (matched, unmatched) generators."""
    coords = plants[["plant_code", "latitude", "longitude", "city", "nerc_region",
                     "balancing_authority"]]
    merged = gens.merge(coords, on="plant_code", how="left", validate="many_to_one",
                        indicator=True)
    unmatched = merged[merged["_merge"] == "left_only"].drop(columns="_merge")
    matched = merged[merged["_merge"] == "both"].drop(columns="_merge").reset_index(drop=True)
    log.info("Generators without a plant with valid coordinates: %d", len(unmatched))
    return matched, unmatched[gens.columns].reset_index(drop=True)


def summarize_plants(gens: pd.DataFrame, plants: pd.DataFrame) -> pd.DataFrame:
    """One row per plant: MW by status group, primary technology, overall status."""
    mw = (gens.pivot_table(index="plant_code", columns="status_group",
                           values="nameplate_mw", aggfunc="sum", fill_value=0))
    mw.columns = [f"{c.lower().replace(' / ', '_').replace(' ', '_')}_mw" for c in mw.columns]

    existing = gens[gens["status_group"].isin(EXISTING_STATUS_GROUPS)]
    # Primary tech = largest MW among existing units; fall back to all units.
    def primary(g):
        return (g.groupby("tech_group")["nameplate_mw"].sum().idxmax())
    primary_tech = existing.groupby("plant_code").apply(primary, include_groups=False)
    fallback = gens.groupby("plant_code").apply(primary, include_groups=False)
    primary_tech = primary_tech.reindex(fallback.index).fillna(fallback)

    order = ["Operating", "Standby", "Out of Service", "Proposed", "Retired", "Canceled / Postponed"]
    rank = gens["status_group"].map({s: i for i, s in enumerate(order)})
    plant_status = gens.assign(rank=rank).groupby("plant_code")["rank"].min().map(dict(enumerate(order)))

    summary = pd.DataFrame({
        "primary_tech_group": primary_tech,
        "plant_status": plant_status,
        "n_generators": gens.groupby("plant_code").size(),
        "technologies": gens.groupby("plant_code")["tech_group"].agg(lambda s: "; ".join(sorted(set(s)))),
    }).join(mw)
    base = plants[["plant_code", "plant_name", "utility_name", "state", "county",
                   "latitude", "longitude"]]
    return base.merge(summary, left_on="plant_code", right_index=True, how="inner")


def validate(gens: pd.DataFrame, plants: pd.DataFrame, summary: pd.DataFrame) -> None:
    """Fail loudly if a data update breaks an assumption."""
    checks = {
        "plant_code unique in plants": plants["plant_code"].is_unique,
        "(plant_code, generator_id) unique": not gens.duplicated(["plant_code", "generator_id"]).any(),
        "all generators have coordinates": gens[["latitude", "longitude"]].notna().all().all(),
        "latitudes within U.S.": gens["latitude"].between(*LAT_RANGE).all(),
        "longitudes within U.S.": gens["longitude"].between(*LON_RANGE).all(),
        "capacity > 0": (gens["nameplate_mw"] > 0).all(),
        "every generator has tech_group": gens["tech_group"].notna().all(),
        "every generator has status_group": gens["status_group"].notna().all(),
        "every tech_group has a tier": set(TECH_GROUPS.values()) <= set(TECH_GROUP_TIERS),
        "summary MW matches generator MW": abs(
            summary.filter(like="_mw").to_numpy().sum() - gens["nameplate_mw"].sum()) < 1e-6,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise AssertionError(f"Validation failed: {failed}")
    log.info("All %d validation checks passed", len(checks))
