"""Paths and lookup tables shared by the pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"

PLANT_FILE = RAW_DIR / "plant.xlsx"
GENERATOR_FILE = RAW_DIR / "generator.xlsx"

# EIA-860 spreadsheets have a title line above the real header row.
HEADER_ROW = 1

# Rough bounding box for the U.S. incl. Alaska and Hawaii (west of the
# antimeridian is excluded; no EIA-860 plant sits there).
LAT_RANGE = (17.0, 72.0)
LON_RANGE = (-180.0, -64.0)

# EIA-860 generator status codes -> (broad group, description)
STATUS_CODES = {
    "OP": ("Operating", "Operating"),
    "SB": ("Standby / Out of Service", "Standby/backup: available but not normally used"),
    "OS": ("Standby / Out of Service", "Out of service, not expected to return next year"),
    "OA": ("Standby / Out of Service", "Out of service, expected to return next year"),
    "P":  ("Proposed", "Planned; regulatory approvals not initiated"),
    "L":  ("Proposed", "Regulatory approvals pending"),
    "T":  ("Proposed", "Regulatory approvals received; not under construction"),
    "U":  ("Proposed", "Under construction, <=50% complete"),
    "V":  ("Proposed", "Under construction, >50% complete"),
    "TS": ("Proposed", "Construction complete, not yet in commercial operation"),
    "RE": ("Retired", "Retired"),
    "CN": ("Canceled / Postponed", "Canceled (previously reported as planned)"),
    "IP": ("Canceled / Postponed", "Indefinitely postponed or no longer in resource plan"),
}

# EIA technology -> broad group used for map filters
TECH_GROUPS = {
    "Solar Photovoltaic": "Solar",
    "Solar Thermal without Energy Storage": "Solar",
    "Solar Thermal with Energy Storage": "Solar",
    "Onshore Wind Turbine": "Wind",
    "Offshore Wind Turbine": "Wind",
    "Natural Gas Fired Combined Cycle": "Natural Gas",
    "Natural Gas Fired Combustion Turbine": "Natural Gas",
    "Natural Gas Internal Combustion Engine": "Natural Gas",
    "Natural Gas Steam Turbine": "Natural Gas",
    "Natural Gas with Compressed Air Storage": "Natural Gas",
    "Other Natural Gas": "Natural Gas",
    "Conventional Steam Coal": "Coal",
    "Coal Integrated Gasification Combined Cycle": "Coal",
    "Nuclear": "Nuclear",
    "Conventional Hydroelectric": "Hydro",
    "Hydroelectric Pumped Storage": "Storage",
    "Batteries": "Storage",
    "Flywheels": "Storage",
    "Petroleum Liquids": "Petroleum",
    "Petroleum Coke": "Petroleum",
    "Landfill Gas": "Biomass & Waste",
    "Wood/Wood Waste Biomass": "Biomass & Waste",
    "Other Waste Biomass": "Biomass & Waste",
    "Municipal Solid Waste": "Biomass & Waste",
    "Geothermal": "Geothermal",
    "Other Gases": "Other",
    "All Other": "Other",
}

# Generator columns kept in the clean table (raw name -> clean name).
# Columns missing from a sheet (e.g. retirement year on Operable) become NaN.
GENERATOR_COLUMNS = {
    "Plant Code": "plant_code",
    "Generator ID": "generator_id",
    "Plant Name": "plant_name",
    "Utility ID": "utility_id",
    "Utility Name": "utility_name",
    "State": "state",
    "County": "county",
    "Technology": "technology",
    "Prime Mover": "prime_mover",
    "Energy Source 1": "energy_source",
    "Nameplate Capacity (MW)": "nameplate_mw",
    "Summer Capacity (MW)": "summer_mw",
    "Winter Capacity (MW)": "winter_mw",
    "Status": "status_code",
    "Operating Year": "operating_year",
    "Planned Retirement Year": "planned_retirement_year",
    "Retirement Year": "retirement_year",
    "Current Year": "expected_online_year",   # Proposed sheet
    "Sector Name": "sector",
}

PLANT_COLUMNS = {
    "Plant Code": "plant_code",
    "Plant Name": "plant_name",
    "Utility ID": "utility_id",
    "Utility Name": "utility_name",
    "Street Address": "street_address",
    "City": "city",
    "State": "state",
    "Zip": "zip",
    "County": "county",
    "Latitude": "latitude",
    "Longitude": "longitude",
    "NERC Region": "nerc_region",
    "Balancing Authority Code": "balancing_authority",
    "Sector Name": "sector",
}
