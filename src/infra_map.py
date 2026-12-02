"""Interactive infrastructure map (power plants + transmission lines), built only
from the pipeline's cleaned outputs.

    python src/build.py        # first: raw EIA / HIFLD files -> data/processed/
    python src/infra_map.py    # then:  data/processed/ -> index.html, served at http://127.0.0.1

No cleaning happens here: every filter, lookup and drop rule lives in the pipeline
(config.py / clean.py / transmission.py), so the map always matches data/processed/.
This module only aggregates, simplifies geometry for drawing, and packs compact data
for the page. The page itself (layout, controls, charts) lives in src/map_ui/:

    map_ui/template.html   page skeleton with placeholders
    map_ui/style.css       styles
    map_ui/core.js         pure logic: decode lines, apply filters, aggregate (no DOM; testable in node)
    map_ui/ui.js           controls, map, KPI tiles, charts, table

Open the page through serve() (or `python src/infra_map.py`), not by double-clicking
index.html: the map engine bundled with Plotly (MapLibre 6) cannot load any map data on a
file:// page, so the map renders blank there. The page shows a notice if opened that way.

Adding a layer: write a `load_<layer>_layer()` that reads data/processed/, a
`_<layer>_payload()` that packs it, then handle it in core.js (filter/aggregate)
and ui.js (controls/drawing).
"""
import functools
import http.server
import json
import re
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import shape

from config import (DC_CLASS, EXISTING_LINE_STATUSES, EXISTING_STATUS_GROUPS,
                    PROCESSED_DIR, ROOT, TECH_GROUP_TIERS, TECH_GROUPS,
                    UNKNOWN_VOLTAGE, VOLTAGE_CLASSES)
from manifest import check_manifest

GENERATORS_CSV = "generators_clean.csv"
PLANTS_CSV = "plants_clean.csv"
LINES_GEOJSON = "transmission_lines.geojson"
STATES_GEOJSON = "states.geojson"
UI_DIR = Path(__file__).resolve().parent / "map_ui"

# ---- presentation only (no data rules) -----------------------------------
TECH_GROUP_COLORS = {   # fixed per group so colours never change when filtering
    "Solar": "#eda100", "Wind": "#1baf7a", "Hydro": "#2a78d6", "Geothermal": "#e34948",
    "Biomass & Waste": "#008300", "Natural Gas": "#eb6834", "Petroleum": "#8a5a3c",
    "Coal": "#52514e", "Nuclear": "#6250d6", "Storage": "#e87ba4", "Other": "#a3a29b",
}
STATUS_LABELS = {"OP": "Operating", "SB": "Standby / backup", "OS": "Out of service",
                 "OA": "Out of service, expected back next year"}
# Status filter: (label in UI, status_group in the pipeline, on by default)
STATUS_FILTERS = [("Operating", "Operating", True),
                  ("Standby", "Standby", False),
                  ("Out of service", "Out of Service", False)]
assert [s[1] for s in STATUS_FILTERS] == EXISTING_STATUS_GROUPS, "keep in step with config"

# Voltage is ordered, so AC classes use one hue light -> dark (validated ordinal gray
# ramp; grays keep the grid recessive under the coloured plant points) plus width.
LINE_STYLE = {   # class -> (colour, width px)
    "Under 100 kV":     ("#b4b2ab", 0.6),
    "100–161 kV":       ("#97958e", 0.9),
    "220–287 kV":       ("#7a7973", 1.3),
    "345 kV":           ("#5f5e59", 1.8),
    "500 kV":           ("#44433f", 2.3),
    "735 kV and above": ("#2a2927", 3.0),
    DC_CLASS:           ("#b5179e", 2.3),   # not on the AC scale -> its own hue
    UNKNOWN_VOLTAGE:    ("#cfcdc6", 0.6),
}
LINE_CLASS_ORDER = [label for label, _ in VOLTAGE_CLASSES] + [DC_CLASS, UNKNOWN_VOLTAGE]
LINE_CLASSES_ON_BY_DEFAULT = [c for c in LINE_CLASS_ORDER if c not in ("Under 100 kV", UNKNOWN_VOLTAGE)]

SIMPLIFY_DEG = 0.001   # ~110 m; drawing only (cuts 2.85M vertices to ~0.5M); data keeps full detail
COORD_SCALE = 10_000   # browser coordinates rounded to 1e-4 deg (~11 m), delta-encoded as ints

# Capacity runs from rooftop scale to 6.5 GW, so the slider works in log10(MW).
LOG_MIN, LOG_MAX = -1, 4          # 0.1 MW .. 10,000 MW; the left end means "0"

PLANT_ATTRS = ["plant_code", "plant_name", "utility_name", "city", "state", "county",
               "latitude", "longitude", "sector", "nerc_region", "balancing_authority_name"]
TITLE = "U.S. Power Infrastructure Explorer"

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "PR": "Puerto Rico", "VI": "U.S. Virgin Islands", "GU": "Guam",
}
NERC_NAMES = {
    "MRO": "Midwest Reliability Organization", "NPCC": "Northeast Power Coordinating Council",
    "RFC": "ReliabilityFirst", "SERC": "SERC Reliability Corporation",
    "TRE": "Texas Reliability Entity", "WECC": "Western Electricity Coordinating Council",
    "ASCC": "Alaska Systems Coordinating Council", "HICC": "Hawaii Coordinating Council",
}


# ---- data ------------------------------------------------------------------
def _check_fresh(processed_dir: Path, outputs: list[str]) -> None:
    """Stop if cleaned files are missing or were built from different inputs / code."""
    missing = [o for o in outputs if not (processed_dir / o).exists()]
    if missing:
        raise FileNotFoundError(f"{missing} not found in {processed_dir}. Run: python src/build.py")
    if processed_dir == PROCESSED_DIR:
        check_manifest()


def _counts(s: pd.Series) -> str:
    """'Natural Gas Fired Combined Cycle (4), Batteries (1)' style counts."""
    return ", ".join(f"{k} ({v})" for k, v in s.value_counts().items())


def load_plant_layer(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    """One row per plant x tech_group over existing generators, with MW split by status.

    Columns mw_operating / mw_standby / mw_out_of_service let the page add up only the
    statuses a user ticks. A plant with several groups (e.g. gas + batteries) appears
    once per group; plant counts in the page use unique plant codes, never rows.
    """
    _check_fresh(processed_dir, [GENERATORS_CSV, PLANTS_CSV])
    gens = pd.read_csv(processed_dir / GENERATORS_CSV, dtype={"generator_id": "string"})
    plants = pd.read_csv(processed_dir / PLANTS_CSV)
    gens = gens[gens["status_group"].isin(EXISTING_STATUS_GROUPS)]

    keys = ["plant_code", "tech_group", "tier"]
    by_status = (gens.pivot_table(index=keys, columns="status_group", values="nameplate_mw",
                                  aggfunc="sum", fill_value=0.0)
                     .reindex(columns=EXISTING_STATUS_GROUPS, fill_value=0.0))
    by_status.columns = [f"mw_{c.lower().replace(' ', '_')}" for c in by_status.columns]
    layer = (
        gens.groupby(keys)
            .agg(capacity_mw=("nameplate_mw", "sum"),
                 n_generators=("generator_id", "count"),
                 technologies=("technology", _counts),
                 status=("status_code", lambda s: _counts(s.map(STATUS_LABELS).fillna(s))),
                 first_year=("operating_year", "min"),
                 last_year=("operating_year", "max"))
            .join(by_status)
            .reset_index()
            .merge(plants[PLANT_ATTRS], on="plant_code", how="left", validate="many_to_one")
    )
    # join_coordinates() in the pipeline guarantees every generator has a clean plant
    assert layer["latitude"].notna().all(), "generator without a plant in plants_clean.csv"
    mw_cols = [c for c in layer.columns if c.startswith("mw_")]
    assert np.allclose(layer[mw_cols].sum(axis=1), layer["capacity_mw"]), "status split must add up"
    return layer


def load_line_layer(processed_dir: Path = PROCESSED_DIR) -> tuple[pd.DataFrame, np.ndarray]:
    """Existing transmission lines (status in EXISTING_LINE_STATUSES): attributes + geometries."""
    _check_fresh(processed_dir, [LINES_GEOJSON])
    with open(processed_dir / LINES_GEOJSON, encoding="utf-8") as f:
        features = json.load(f)["features"]
    attrs = pd.DataFrame([ft["properties"] for ft in features])
    geoms = np.array([shape(ft["geometry"]) for ft in features], dtype=object)
    keep = attrs["status"].isin(EXISTING_LINE_STATUSES).to_numpy()
    unknown = set(attrs["voltage_class"]) - set(LINE_STYLE)
    if unknown:
        raise ValueError(f"No style for voltage class(es) {unknown}; add to LINE_STYLE")
    return attrs[keep].reset_index(drop=True), geoms[keep]


def load_state_layer(processed_dir: Path = PROCESSED_DIR) -> dict:
    """State boundaries as GeoJSON for the map: simplified for drawing (~110 m), each
    feature tagged with its 2-letter code `s`. Outlines + the selected-state highlight."""
    _check_fresh(processed_dir, [STATES_GEOJSON])
    with open(processed_dir / STATES_GEOJSON, encoding="utf-8") as f:
        features = json.load(f)["features"]
    geoms = np.array([shape(ft["geometry"]) for ft in features], dtype=object)
    geoms = shapely.set_precision(shapely.simplify(geoms, SIMPLIFY_DEG, preserve_topology=True), 1e-4)
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"s": ft["properties"]["state"]}, "geometry": json.loads(g)}
        for ft, g in zip(features, shapely.to_geojson(geoms))]}


# ---- plant payload ---------------------------------------------------------
def _text(df: pd.DataFrame, c: str) -> pd.Series:
    """Text version of a column; blanks / NaN become 'n/a' so the hover never breaks."""
    return df[c].astype("string").str.strip().replace("", pd.NA).fillna("n/a")


def _years(a, b) -> str:
    if pd.isna(a):
        return "n/a"
    return f"{int(a)}" if a == b else f"{int(a)}–{int(b)}"


def _codes(s: pd.Series, labels: list[str]) -> list[int]:
    idx = {v: i for i, v in enumerate(labels)}
    return [idx[v] for v in s]


def _plant_payload(layer: pd.DataFrame) -> dict:
    """Column-oriented rows (one per plant x tech_group) + lookup lists.

    Hover is split around the capacity line, which the page fills in for the
    statuses currently ticked.
    """
    unknown = set(layer["tech_group"]) - set(TECH_GROUP_COLORS)
    if unknown:
        raise ValueError(f"No colour for tech_group(s) {unknown}; add to TECH_GROUP_COLORS")
    t = lambda c: _text(layer, c)
    groups = [g for g in TECH_GROUP_COLORS if g in set(layer["tech_group"])]
    state = layer["state"].fillna("??")
    nerc = layer["nerc_region"].fillna("Unknown")
    states = sorted(state.unique(), key=lambda s: STATE_NAMES.get(s, s))
    nercs = sorted(nerc.unique(), key=lambda n: (n == "Unknown", n))
    years = pd.Series([_years(a, b) for a, b in zip(layer["first_year"], layer["last_year"])],
                      index=layer.index)
    head = ("<b>" + t("plant_name") + "</b><br>"
            + t("city") + ", " + t("county") + " County, " + t("state") + "<br>"
            + "Utility: " + t("utility_name") + "<br>"
            + "Category: " + t("tech_group") + " (" + t("tier") + ")<br>"
            + "Technology: " + t("technologies"))
    tail = ("Generators: " + t("status") + "<br>"
            + "Online: " + years + "<br>"
            + "Sector: " + t("sector") + "<br>"
            + "NERC region: " + t("nerc_region") + " · BA: " + t("balancing_authority_name"))
    return {
        "groups": groups,
        "colors": [TECH_GROUP_COLORS[g] for g in groups],
        "tiers": [TECH_GROUP_TIERS[g] for g in groups],
        "techs": [sorted(tech for tech, tg in TECH_GROUPS.items() if tg == g) for g in groups],
        "statuses": [{"label": label, "on": on} for label, _, on in STATUS_FILTERS],
        "states": states,
        "stateNames": [STATE_NAMES.get(s, s) for s in states],
        "nercs": nercs,
        "nercNames": [NERC_NAMES.get(n, n) for n in nercs],
        "rows": {
            "g": _codes(layer["tech_group"], groups),
            "lat": layer["latitude"].round(5).tolist(),
            "lon": layer["longitude"].round(5).tolist(),
            # MW by status, same order as "statuses"
            "mw": [layer[f"mw_{s.lower().replace(' ', '_')}"].round(3).tolist()
                   for _, s, _ in STATUS_FILTERS],
            "plant": layer["plant_code"].tolist(),
            "name": t("plant_name").tolist(),
            "st": _codes(state, states),
            "ne": _codes(nerc, nercs),
            "head": head.tolist(),
            "tail": tail.tolist(),
        },
    }


# ---- line payload ----------------------------------------------------------
def _encode_parts(geoms: np.ndarray) -> tuple[list[int], list[int], list[int]]:
    """Simplify, then flatten every line part into one delta-encoded int stream.

    Returns (deltas, vertices per part, owning line index per part). Each part
    starts with absolute lon/lat * COORD_SCALE, then per-vertex differences, which
    are mostly 1-3 digit ints: far smaller than raw floats in the page.
    """
    simple = shapely.simplify(geoms, SIMPLIFY_DEG, preserve_topology=False)
    deltas, nverts, owner = [], [], []
    for i, g in enumerate(simple):
        for part in getattr(g, "geoms", [g]):
            xy = np.round(np.asarray(part.coords)[:, :2] * COORD_SCALE).astype(np.int64)
            xy = xy[np.r_[True, (np.diff(xy, axis=0) != 0).any(axis=1)]]   # drop repeats after rounding
            if len(xy) < 2:
                xy = np.vstack([xy, xy])
            d = np.vstack([xy[:1], np.diff(xy, axis=0)])
            deltas.extend(d.ravel().tolist())
            nverts.append(len(xy))
            owner.append(i)
    return deltas, nverts, owner


def _nullable(s: pd.Series) -> list:
    """List with missing values as None (-> JSON null); pandas .where(..., None) can leave NaN."""
    return [None if pd.isna(v) else v for v in s]


def _line_payload(attrs: pd.DataFrame, geoms: np.ndarray) -> dict:
    """Per voltage class: geometry stream + compact per-line fields; hover is assembled in JS."""
    owners = sorted(attrs["owner"].dropna().unique())
    owner_idx = {o: i for i, o in enumerate(owners)}
    classes = [c for c in LINE_CLASS_ORDER if c in set(attrs["voltage_class"])]
    data = []
    for cls in classes:
        sel = (attrs["voltage_class"] == cls).to_numpy()
        a, g = attrs[sel], geoms[sel]
        deltas, nverts, part_line = _encode_parts(g)
        color, width = LINE_STYLE[cls]
        data.append({
            "name": cls, "color": color, "width": width,
            "xy": deltas, "nv": nverts, "pl": part_line,
            "kv": [None if pd.isna(v) else round(v, 1) for v in a["voltage_kv"]],
            "inf": a["voltage_inferred"].map({True: 1, False: 0}).fillna(-1).astype(int).tolist(),
            "own": [owner_idx.get(o, -1) for o in a["owner"]],
            "s1": _nullable(a["substation_1"]),
            "s2": _nullable(a["substation_2"]),
            "km": a["length_km"].round(1).tolist(),
            "st": a["status"].tolist(),
            "ug": a["underground"].astype(int).tolist(),
        })
    return {"classes": classes, "on": [c for c in LINE_CLASSES_ON_BY_DEFAULT if c in classes],
            "owners": owners, "scale": COORD_SCALE, "data": data}


# ---- page ------------------------------------------------------------------
def build_payload(plant_layer: pd.DataFrame, line_layer: tuple[pd.DataFrame, np.ndarray] | None = None,
                  state_layer: dict | None = None) -> dict:
    """Everything the page needs. Lines and states are optional so plants-only still works."""
    return {
        "plants": _plant_payload(plant_layer),
        "lines": _line_payload(*line_layer) if line_layer is not None else None,
        "states": state_layer,
        "logMin": LOG_MIN, "logMax": LOG_MAX,
    }


def write_html(payload: dict, path: Path = ROOT / "index.html") -> Path:
    """Single self-contained page: data, Plotly and the UI inlined (works offline except map tiles)."""
    from plotly.offline import get_plotlyjs

    def code(name: str) -> str:
        # Only "</script" can end an inline script early; escaping every "</" would
        # also rewrite regexes like /</g and break the code.
        return re.sub(r"</(script)", r"<\\/\1", (UI_DIR / name).read_text(encoding="utf-8"), flags=re.I)

    parts = {
        "__TITLE__": TITLE,
        "__CSS__": (UI_DIR / "style.css").read_text(encoding="utf-8"),
        # allow_nan=False: NaN is not JSON and the page would treat it as a real value.
        # "</" -> "<\\/" is always safe inside JSON strings and keeps </b> etc. from closing <script>.
        "__PAYLOAD__": json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("</", "<\\/"),
        "__CORE_JS__": code("core.js"),
        "__UI_JS__": code("ui.js"),
        "__PLOTLY__": get_plotlyjs(),   # last, since it's the biggest
    }
    html_out = (UI_DIR / "template.html").read_text(encoding="utf-8")
    for key, value in parts.items():
        html_out = html_out.replace(key, value)
    path.write_text(html_out, encoding="utf-8")
    return path


def build_page(path: Path = ROOT / "index.html") -> Path:
    """Load both layers from data/processed/ and write the page."""
    return write_html(build_payload(load_plant_layer(), load_line_layer(), load_state_layer()), path)


_server: http.server.ThreadingHTTPServer | None = None


class _PageHandler(http.server.SimpleHTTPRequestHandler):
    """Serves only the explorer page, nothing else from the project folder."""
    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            self.path = "/" + self.page
            return super().do_GET()
        self.send_error(404)

    def log_message(self, *args):   # keep notebook / terminal output quiet
        pass


def serve(path: Path = ROOT / "index.html", port: int = 8050) -> str:
    """Serve the page at http://127.0.0.1:<port>/ in a background thread; returns the URL.
    Reuses the running server on repeat calls (e.g. re-running the notebook cell)."""
    global _server
    path = Path(path).resolve()
    if _server is None:
        handler = functools.partial(type("H", (_PageHandler,), {"page": path.name}),
                                    directory=str(path.parent))
        for p in (port, 0):   # fall back to any free port if the preferred one is taken
            try:
                _server = http.server.ThreadingHTTPServer(("127.0.0.1", p), handler)
                break
            except OSError:
                continue
        threading.Thread(target=_server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_server.server_address[1]}/"


if __name__ == "__main__":
    import sys
    import webbrowser

    out = build_page()
    print(f"Wrote {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.1f} MB)")
    if "--no-serve" not in sys.argv:
        url = serve(out)
        print(f"Explorer running at {url}  (Ctrl+C to stop)")
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
