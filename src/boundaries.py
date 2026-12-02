"""Load, clean and validate U.S. state boundaries (Census cartographic boundary file).

Input : data/raw/census/cb_2024_us_state_5m.zip (shapefile, read straight from the zip)
Output: (attributes DataFrame [state, state_name], numpy array of shapely geometries)

Cleaning decisions (see README):
- Keep the 50 states + DC, the same set as the EIA plants; territories are dropped.
- Drop polygon parts east of the antimeridian (Alaska's westernmost Aleutian islands at
  ~+179 lon), using the same U.S. bounding box as plants and lines, so maps don't draw
  a band across the whole world.
- The file is NAD83 lon/lat; NAD83 and WGS84 differ by ~1-2 m, far below the 1:5M
  scale of the file, so coordinates are used as-is.

Also used to check plant coordinates against the state EIA reports for each plant.
"""
import io
import logging
import zipfile

import numpy as np
import pandas as pd
import shapefile
import shapely
from shapely.geometry import shape

from config import LAT_RANGE, LON_RANGE, STATES_FILE

log = logging.getLogger(__name__)

N_STATES = 51   # 50 states + DC


def load_states(path=STATES_FILE) -> tuple[pd.DataFrame, np.ndarray]:
    with zipfile.ZipFile(path) as z:
        stem = next(n[:-4] for n in z.namelist() if n.endswith(".shp"))
        prj = z.read(stem + ".prj").decode()
        if "GCS_North_American_1983" not in prj:
            raise ValueError(f"Expected NAD83 lon/lat boundaries, got: {prj[:80]}")
        r = shapefile.Reader(shp=io.BytesIO(z.read(stem + ".shp")), dbf=io.BytesIO(z.read(stem + ".dbf")),
                             shx=io.BytesIO(z.read(stem + ".shx")))
        attrs = pd.DataFrame([rec.as_dict() for rec in r.records()])
        geoms = np.array([shape(s.__geo_interface__) for s in r.shapes()], dtype=object)
    log.info("Loaded %d boundary features from %s", len(attrs), path.name)
    return attrs, geoms


def _inside_box(geom):
    parts = getattr(geom, "geoms", [geom])
    keep = [p for p in parts
            if LON_RANGE[0] <= p.centroid.x <= LON_RANGE[1] and LAT_RANGE[0] <= p.centroid.y <= LAT_RANGE[1]]
    return shapely.MultiPolygon(keep) if len(keep) > 1 else keep[0]


def clean_states(attrs: pd.DataFrame, geoms: np.ndarray, plant_states) -> tuple[pd.DataFrame, np.ndarray]:
    """Keep the states that appear in the plant data (50 + DC)."""
    keep = attrs["STUSPS"].isin(set(plant_states)).to_numpy()
    df = (attrs.loc[keep, ["STUSPS", "NAME"]].rename(columns={"STUSPS": "state", "NAME": "state_name"})
          .reset_index(drop=True))
    geoms = np.array([_inside_box(g) for g in geoms[keep]], dtype=object)
    log.info("States kept: %d (dropped territories: %s)", len(df),
             ", ".join(sorted(attrs.loc[~keep, "STUSPS"])))
    order = df["state"].argsort().to_numpy()
    return df.iloc[order].reset_index(drop=True), geoms[order]


def validate_states(df: pd.DataFrame, geoms: np.ndarray, plant_states) -> None:
    minx, miny, maxx, maxy = shapely.bounds(geoms).T
    checks = {
        "50 states + DC": len(df) == N_STATES and df["state"].is_unique,
        "every plant state has a boundary": set(plant_states) <= set(df["state"]),
        "geometries valid": bool(shapely.is_valid(geoms).all()),
        "within U.S. bounding box": bool(((minx >= LON_RANGE[0]) & (maxx <= LON_RANGE[1])
                                          & (miny >= LAT_RANGE[0]) & (maxy <= LAT_RANGE[1])).all()),
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise AssertionError(f"State boundary validation failed: {failed}")
    log.info("All %d state boundary validation checks passed", len(checks))


def check_plant_states(plants: pd.DataFrame, states: pd.DataFrame, geoms: np.ndarray,
                       coast_km: float = 5.0) -> pd.DataFrame:
    """Compare each plant's reported state with the state its coordinates fall in.

    Returns the plants that disagree, with `located_state` (None when the point is in no
    state, e.g. offshore) and `issue`. Points within `coast_km` of their reported state
    (coastal / riverside plants on a generalized 1:5M border) count as agreeing.
    Nothing is dropped: EIA's reported state stays the state used everywhere.
    """
    pts = shapely.points(plants["longitude"].to_numpy(), plants["latitude"].to_numpy())
    tree = shapely.STRtree(geoms)
    pi, si = tree.query(pts, predicate="intersects")
    located = pd.Series(None, index=range(len(plants)), dtype="object")
    located.iloc[pi] = states["state"].to_numpy()[si]
    reported = plants["state"].to_numpy()
    mismatch = located.to_numpy() != reported

    # tolerance: distance to the reported state's polygon (degrees -> km, rough at mid-latitudes)
    by_state = dict(zip(states["state"], geoms))
    idx = np.flatnonzero(mismatch)
    dist_km = np.array([shapely.distance(pts[i], by_state[reported[i]]) * 111.0 for i in idx])
    far = idx[dist_km > coast_km]

    out = plants.iloc[far][["plant_code", "plant_name", "state", "latitude", "longitude"]].copy()
    out["located_state"] = located.iloc[far].to_numpy()
    out["distance_km"] = dist_km[dist_km > coast_km].round(1)
    out["issue"] = np.where(out["located_state"].isna(), "outside every state (offshore?)",
                            "coordinates in a different state")
    log.info("Plants whose coordinates disagree with their reported state (> %.0f km): %d "
             "(%d in another state, %d outside every state)", coast_km, len(out),
             (out["issue"] != "outside every state (offshore?)").sum(),
             (out["issue"] == "outside every state (offshore?)").sum())
    return out.reset_index(drop=True)


def to_geojson(df: pd.DataFrame, geoms: np.ndarray, path) -> None:
    """Write states as GeoJSON (coordinates rounded to 5 decimals, ~1 m)."""
    geoms = shapely.set_precision(geoms, 1e-5)
    feats = [f'{{"type":"Feature","properties":{{"state":"{s}","state_name":"{n}"}},"geometry":{g}}}'
             for s, n, g in zip(df["state"], df["state_name"], shapely.to_geojson(geoms))]
    path.write_text('{"type":"FeatureCollection","name":"states",'
                    '"crs":{"type":"name","properties":{"name":"urn:ogc:def:crs:OGC:1.3:CRS84"}},'
                    '"features":[\n' + ",\n".join(feats) + "\n]}\n", encoding="utf-8")
