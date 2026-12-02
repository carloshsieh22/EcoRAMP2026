"""Load, clean and validate HIFLD transmission lines.

Input : data/raw/hifld/transmission-lines-1-geojson.zip (read straight from the zip)
Output: (attributes DataFrame, numpy array of shapely geometries), row-aligned.

Cleaning decisions (see README):
- voltage_kv: HIFLD's -999999 placeholder -> missing.
- voltage_class: from voltage_kv when reported (contiguous bins in config.VOLTAGE_CLASSES);
  otherwise from HIFLD's VOLT_CLASS; DC lines (VOLT_CLASS or TYPE says DC) -> "DC".
- status: IN SERVICE / NOT AVAILABLE / INACTIVE / UNDER CONSTRUCTION -> readable labels.
- Lines outside the same U.S. bounding box used for plants are dropped (4 lines in Guam).
- length_km is geodesic (haversine); HIFLD's Shape__Length is in Web Mercator metres,
  which overstates length by 1/cos(latitude).
"""
import json
import logging
import zipfile

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape

from config import (DC_CLASS, HIFLD_MISSING_NUMBER, HIFLD_VOLT_CLASS, LAT_RANGE,
                    LINE_STATUS, LON_RANGE, TRANSMISSION_FILE, UNKNOWN_VOLTAGE,
                    VOLTAGE_CLASSES)

log = logging.getLogger(__name__)

LINE_COLUMNS = {
    "ID": "line_id",
    "VOLTAGE": "voltage_kv",
    "VOLT_CLASS": "hifld_volt_class",
    "INFERRED": "voltage_inferred",
    "TYPE": "type",
    "STATUS": "hifld_status",
    "OWNER": "owner",
    "SUB_1": "substation_1",
    "SUB_2": "substation_2",
    "SOURCE": "source",
    "SOURCEDATE": "source_date",
    "VAL_DATE": "validation_date",
}
NA_TEXT = {"NOT AVAILABLE", "UNKNOWN", ""}
EARTH_RADIUS_KM = 6371.0088


def load_lines(path=TRANSMISSION_FILE) -> tuple[pd.DataFrame, np.ndarray]:
    with zipfile.ZipFile(path) as z:
        (name,) = [n for n in z.namelist() if n.endswith(".geojson")]
        fc = json.loads(z.read(name))
    crs = fc.get("crs", {}).get("properties", {}).get("name", "")
    if not crs.endswith("CRS84"):
        raise ValueError(f"Expected WGS84 lon/lat (CRS84) GeoJSON, got {crs!r}")
    features = fc["features"]
    attrs = pd.DataFrame([f["properties"] for f in features])
    geoms = np.array([shape(f["geometry"]) if f["geometry"] else None for f in features], dtype=object)
    log.info("Loaded %d transmission lines from %s", len(attrs), path.name)
    return attrs, geoms


def _length_km(geom) -> float:
    total = 0.0
    for part in getattr(geom, "geoms", [geom]):
        lon, lat = np.radians(np.asarray(part.coords)[:, :2]).T
        h = (np.sin(np.diff(lat) / 2) ** 2
             + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(np.diff(lon) / 2) ** 2)
        total += 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(h)).sum()
    return total


def voltage_class(voltage_kv: pd.Series, hifld_class: pd.Series, line_type: pd.Series) -> pd.Series:
    labels = [label for label, _ in VOLTAGE_CLASSES]
    bins = [lo for _, lo in VOLTAGE_CLASSES] + [np.inf]
    from_voltage = pd.cut(voltage_kv, bins, labels=labels, right=False).astype("string")
    from_hifld = hifld_class.fillna("").map(HIFLD_VOLT_CLASS).astype("string")
    cls = from_voltage.fillna(from_hifld)
    is_dc = hifld_class.eq("DC") | line_type.fillna("").str.startswith("DC")
    return cls.mask(is_dc, DC_CLASS)


def clean_lines(attrs: pd.DataFrame, geoms: np.ndarray) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame]:
    """Returns (clean attributes, matching geometries, dropped lines with `drop_reason`)."""
    df = attrs[list(LINE_COLUMNS)].rename(columns=LINE_COLUMNS)
    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].astype("string").str.strip()
    df["voltage_kv"] = df["voltage_kv"].where(df["voltage_kv"] != HIFLD_MISSING_NUMBER)

    unknown_class = set(df["hifld_volt_class"].fillna("")) - set(HIFLD_VOLT_CLASS)
    unknown_status = set(df["hifld_status"].dropna()) - set(LINE_STATUS)
    if unknown_class or unknown_status:
        raise ValueError(f"Unmapped HIFLD values - add them to config.py. "
                         f"VOLT_CLASS: {unknown_class or '-'}; STATUS: {unknown_status or '-'}")

    df["voltage_class"] = voltage_class(df["voltage_kv"], df["hifld_volt_class"], df["type"])
    hifld_says = df["hifld_volt_class"].fillna("").map(HIFLD_VOLT_CLASS)
    disagree = df["voltage_kv"].notna() & ~hifld_says.isin([UNKNOWN_VOLTAGE, DC_CLASS]) \
        & (hifld_says != df["voltage_class"])
    log.info("Lines where HIFLD VOLT_CLASS disagrees with VOLTAGE (VOLTAGE used): %d", disagree.sum())
    df["status"] = df["hifld_status"].map(LINE_STATUS)
    df["voltage_inferred"] = df["voltage_inferred"].map({"Y": True, "N": False}).astype("boolean")
    df["current_type"] = np.where(df["voltage_class"] == DC_CLASS, "DC", "AC")
    df["underground"] = df["type"].str.contains("UNDERGROUND", na=False)
    for col in ["owner", "substation_1", "substation_2"]:
        df[col] = df[col].mask(df[col].isin(NA_TEXT) | df[col].str.startswith("UNKNOWN", na=False)
                               | df[col].str.startswith("TAP", na=False))
    for col in ["source_date", "validation_date"]:
        df[col] = pd.to_datetime(df[col], errors="coerce").dt.date

    minx, miny, maxx, maxy = shapely.bounds(geoms).T
    in_us = (miny >= LAT_RANGE[0]) & (maxy <= LAT_RANGE[1]) & (minx >= LON_RANGE[0]) & (maxx <= LON_RANGE[1])
    bad_geom = shapely.is_missing(geoms) | shapely.is_empty(geoms) | ~shapely.is_valid(geoms)

    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    reason[df["line_id"].duplicated()] = "duplicate line_id"
    reason[~in_us] = "geometry outside U.S."
    reason[bad_geom] = "missing or invalid geometry"
    keep = reason.isna().to_numpy()

    dropped = df[~keep].assign(drop_reason=reason[~keep])
    for r, n in dropped["drop_reason"].value_counts().items():
        log.info("Transmission lines dropped (%s): %d", r, n)

    df, geoms = df[keep].reset_index(drop=True), geoms[keep]
    df["length_km"] = [round(_length_km(g), 3) for g in geoms]
    return df, geoms, dropped.reset_index(drop=True)


def validate_lines(df: pd.DataFrame, geoms: np.ndarray) -> None:
    allowed = {label for label, _ in VOLTAGE_CLASSES} | {DC_CLASS, UNKNOWN_VOLTAGE}
    minx, miny, maxx, maxy = shapely.bounds(geoms).T
    checks = {
        "line_id unique": df["line_id"].is_unique,
        "geometries aligned with attributes": len(df) == len(geoms),
        "geometries valid": bool(shapely.is_valid(geoms).all()),
        "lines within U.S.": bool(((miny >= LAT_RANGE[0]) & (maxy <= LAT_RANGE[1])
                                   & (minx >= LON_RANGE[0]) & (maxx <= LON_RANGE[1])).all()),
        "every line has a known voltage_class": df["voltage_class"].isin(allowed).all(),
        "every line has a status": df["status"].notna().all(),
        "length > 0": (df["length_km"] > 0).all(),
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise AssertionError(f"Transmission validation failed: {failed}")
    log.info("All %d transmission validation checks passed", len(checks))


def to_geojson(df: pd.DataFrame, geoms: np.ndarray, path) -> None:
    """Write clean lines as GeoJSON (WGS84, coordinates rounded to 6 decimals ~ 0.1 m)."""
    geoms = shapely.set_precision(geoms, 1e-6)
    props = json.loads(df.to_json(orient="records", date_format="iso"))
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"type":"FeatureCollection","name":"transmission_lines_clean",'
                '"crs":{"type":"name","properties":{"name":"urn:ogc:def:crs:OGC:1.3:CRS84"}},'
                '"features":[\n')
        for i, (p, g) in enumerate(zip(props, shapely.to_geojson(geoms))):
            f.write(("," if i else "") + '{"type":"Feature","properties":'
                    + json.dumps(p, ensure_ascii=False) + ',"geometry":' + g + "}\n")
        f.write("]}\n")
