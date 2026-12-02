"""Paths and lookup tables shared by the pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"

PLANT_FILE = RAW_DIR / "plant.xlsx"
GENERATOR_FILE = RAW_DIR / "generator.xlsx"
# HIFLD Electric Power Transmission Lines (ORNL, data through 2024-09-26), GeoJSON in WGS84.
# The shapefile in the same folder is the same 94,619 records in Web Mercator; not used.
TRANSMISSION_FILE = RAW_DIR / "hifld" / "transmission-lines-1-geojson.zip"
# U.S. Census cartographic boundary file, states, 1:5,000,000 (2024 vintage)
STATES_FILE = RAW_DIR / "census" / "cb_2024_us_state_5m.zip"

# EIA-860 spreadsheets have a title line above the real header row.
HEADER_ROW = 1

# Rough bounding box for the U.S. incl. Alaska and Hawaii (west of the
# antimeridian is excluded; no EIA-860 plant sits there).
LAT_RANGE = (17.0, 72.0)
LON_RANGE = (-180.0, -64.0)

# EIA-860 generator status codes -> (broad group, description)
STATUS_CODES = {
    "OP": ("Operating", "Operating"),
    "SB": ("Standby", "Standby/backup: available but not normally used"),
    "OS": ("Out of Service", "Out of service, not expected to return next year"),
    "OA": ("Out of Service", "Out of service, expected to return next year"),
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

# Status groups that count as existing capacity (used for the plant summary and the map)
EXISTING_STATUS_GROUPS = ["Operating", "Standby", "Out of Service"]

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

# Technology group -> tier
TECH_GROUP_TIERS = {
    "Solar": "Renewable", "Wind": "Renewable", "Hydro": "Renewable",
    "Geothermal": "Renewable", "Biomass & Waste": "Renewable",
    "Natural Gas": "Fossil", "Petroleum": "Fossil", "Coal": "Fossil",
    "Nuclear": "Nuclear", "Storage": "Storage", "Other": "Other",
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
    "Balancing Authority Name": "balancing_authority_name",
    "Sector Name": "sector",
}


# ---- transmission lines (HIFLD) --------------------------------------------
# Voltage classes, lowest to highest: (label, lower bound in kV inclusive).
# Bounds are contiguous so every reported AC voltage lands in exactly one class;
# labels follow HIFLD's VOLT_CLASS names. DC lines get their own class.
VOLTAGE_CLASSES = [
    ("Under 100 kV", 0),
    ("100–161 kV", 100),
    ("220–287 kV", 162),
    ("345 kV", 288),
    ("500 kV", 400),
    ("735 kV and above", 600),
]
DC_CLASS = "DC"
UNKNOWN_VOLTAGE = "Unknown voltage"

# HIFLD VOLT_CLASS -> our class, used only when VOLTAGE is missing (-999999)
HIFLD_VOLT_CLASS = {
    "UNDER 100": "Under 100 kV",
    "SUB 100": "Under 100 kV",
    "100-161": "100–161 kV",
    "220-287": "220–287 kV",
    "345": "345 kV",
    "500": "500 kV",
    "735 AND ABOVE": "735 kV and above",
    "DC": DC_CLASS,
    "NOT AVAILABLE": UNKNOWN_VOLTAGE,
    "": UNKNOWN_VOLTAGE,
}

LINE_STATUS = {
    "IN SERVICE": "In service",
    "NOT AVAILABLE": "Unknown",
    "INACTIVE": "Inactive",
    "UNDER CONSTRUCTION": "Under construction",
}
# Shown on the map (Unknown is ~22% of lines and almost certainly mostly in service)
EXISTING_LINE_STATUSES = ["In service", "Unknown"]

HIFLD_MISSING_NUMBER = -999999
