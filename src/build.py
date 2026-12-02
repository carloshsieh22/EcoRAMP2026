"""Run the full pipeline:  python src/build.py

Reads data/raw/ (EIA-860, HIFLD, Census) and writes to data/processed/:
  generators_clean.csv   one row per generator, with coordinates, tech/status groups
  plants_clean.csv       one row per plant with valid coordinates
  plants_summary.csv     one row per plant: MW by status, primary technology
  transmission_lines.geojson  one feature per HIFLD line: voltage class, status, owner, length
  transmission_lines.csv      same attributes, no geometry
  states.geojson         50 states + DC boundaries (Census, 1:5M) for the map
  plant_state_check.csv  plants whose coordinates fall outside their reported state
  dropped_records.csv    every plant/generator/line removed and why
  manifest.json          hashes of the inputs + pipeline code this build used
"""
import logging

import pandas as pd

import boundaries
from clean import (clean_generators, clean_plants, join_coordinates,
                   summarize_plants, validate)
from config import PROCESSED_DIR
from load import load_generators, load_plants
from manifest import write_manifest
from transmission import clean_lines, load_lines, to_geojson, validate_lines

log = logging.getLogger("build")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    plants, dropped_plants = clean_plants(load_plants())
    gens, dropped_gens = clean_generators(load_generators())
    gens, unmatched = join_coordinates(gens, plants)
    summary = summarize_plants(gens, plants)
    validate(gens, plants, summary)

    states, state_geoms = boundaries.clean_states(*boundaries.load_states(), plants["state"])
    boundaries.validate_states(states, state_geoms, plants["state"])
    plant_state_check = boundaries.check_plant_states(plants, states, state_geoms)

    lines, line_geoms, dropped_lines = clean_lines(*load_lines())
    validate_lines(lines, line_geoms)

    dropped = pd.concat([
        dropped_plants.assign(record_type="plant"),
        dropped_gens.assign(record_type="generator"),
        unmatched.assign(record_type="generator", drop_reason="plant missing or has no valid coordinates"),
        dropped_lines.assign(record_type="transmission_line"),
    ], ignore_index=True)

    outputs = {
        "generators_clean.csv": gens,
        "plants_clean.csv": plants,
        "plants_summary.csv": summary,
        "transmission_lines.csv": lines,
        "dropped_records.csv": dropped,
        "plant_state_check.csv": plant_state_check,
    }
    for name, df in outputs.items():
        df.to_csv(PROCESSED_DIR / name, index=False)
        log.info("Wrote %-22s %6d rows", name, len(df))

    to_geojson(lines, line_geoms, PROCESSED_DIR / "transmission_lines.geojson")
    log.info("Wrote transmission_lines.geojson %6d features", len(lines))
    boundaries.to_geojson(states, state_geoms, PROCESSED_DIR / "states.geojson")
    log.info("Wrote states.geojson %6d features", len(states))
    write_manifest()   # last: only a complete build is marked fresh

    log.info("Transmission lines by voltage class:\n%s",
             lines.groupby("voltage_class")["length_km"].agg(["count", "sum"]).round(0).to_string())
    log.info("Generators by status:\n%s",
             gens.groupby("status_group")["nameplate_mw"].agg(["count", "sum"]).round(0).to_string())


if __name__ == "__main__":
    main()
