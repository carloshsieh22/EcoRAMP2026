"""Read the raw EIA-860 spreadsheets into DataFrames with proper headers."""
import logging

import pandas as pd

from config import GENERATOR_FILE, HEADER_ROW, PLANT_FILE

log = logging.getLogger(__name__)


def _drop_footnotes(df: pd.DataFrame, name: str) -> pd.DataFrame:
    """EIA sheets end with 'NOTE: ...' rows; real rows always have a numeric Plant Code."""
    is_data = pd.to_numeric(df["Plant Code"], errors="coerce").notna()
    if (~is_data).any():
        log.info("%s: dropped %d footnote row(s)", name, (~is_data).sum())
    return df[is_data].reset_index(drop=True)


def _read_sheet(path, sheet) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name=sheet, header=HEADER_ROW,
                       engine="openpyxl", dtype={"Generator ID": str})
    df.columns = df.columns.astype(str).str.strip()
    return df


def load_plants(path=PLANT_FILE) -> pd.DataFrame:
    df = _drop_footnotes(_read_sheet(path, "Plant"), "Plant")
    log.info("Loaded %d plants from %s", len(df), path.name)
    return df


def load_generators(path=GENERATOR_FILE) -> pd.DataFrame:
    """All three sheets stacked, with a `source_sheet` column."""
    sheets = pd.ExcelFile(path, engine="openpyxl").sheet_names
    frames = []
    for sheet in sheets:
        df = _drop_footnotes(_read_sheet(path, sheet), sheet)
        df["source_sheet"] = sheet
        log.info("Loaded %d generators from sheet '%s'", len(df), sheet)
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
