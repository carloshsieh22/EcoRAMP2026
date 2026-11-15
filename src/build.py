"""Run the full pipeline:  python src/build.py

Reads data/raw/*.xlsx and writes to data/processed/:
  generators_clean.csv   one row per generator, with coordinates, tech/status groups
  plants_clean.csv       one row per plant with valid coordinates
  plants_summary.csv     one row per plant: MW by status, primary technology
  dropped_records.csv    every plant/generator removed and why
"""
import logging

import pandas as pd

from clean import (clean_generators, clean_plants, join_coordinates,
                   summarize_plants, validate)
from config import PROCESSED_DIR
from load import load_generators, load_plants

log = logging.getLogger("build")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    plants, dropped_plants = clean_plants(load_plants())
    gens, dropped_gens = clean_generators(load_generators())
    gens, unmatched = join_coordinates(gens, plants)
    summary = summarize_plants(gens, plants)
    validate(gens, plants, summary)

    dropped = pd.concat([
        dropped_plants.assign(record_type="plant"),
        dropped_gens.assign(record_type="generator"),
        unmatched.assign(record_type="generator", drop_reason="plant missing or has no valid coordinates"),
    ], ignore_index=True)

    outputs = {
        "generators_clean.csv": gens,
        "plants_clean.csv": plants,
        "plants_summary.csv": summary,
        "dropped_records.csv": dropped,
    }
    for name, df in outputs.items():
        df.to_csv(PROCESSED_DIR / name, index=False)
        log.info("Wrote %-22s %6d rows", name, len(df))

    log.info("Generators by status:\n%s",
             gens.groupby("status_group")["nameplate_mw"].agg(["count", "sum"]).round(0).to_string())


if __name__ == "__main__":
    main()
