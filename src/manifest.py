"""Fingerprint of everything data/processed/ is built from.

build.py writes data/processed/manifest.json; the map compares it with the current
fingerprint and refuses to draw stale data. Content hashes (not file times) so it
is unaffected by git checkouts, copied files or clock/timezone quirks.
"""
import hashlib
import json

from config import GENERATOR_FILE, PLANT_FILE, PROCESSED_DIR, ROOT, STATES_FILE, TRANSMISSION_FILE

MANIFEST = PROCESSED_DIR / "manifest.json"
RAW_INPUTS = [PLANT_FILE, GENERATOR_FILE, TRANSMISSION_FILE, STATES_FILE]
PIPELINE_CODE = ["config.py", "load.py", "clean.py", "transmission.py", "boundaries.py", "build.py", "manifest.py"]


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint() -> dict[str, str]:
    files = [*RAW_INPUTS, *(ROOT / "src" / name for name in PIPELINE_CODE)]
    return {str(p.relative_to(ROOT)): _sha256(p) for p in files}


def write_manifest() -> None:
    MANIFEST.write_text(json.dumps(fingerprint(), indent=1) + "\n")


def check_manifest() -> None:
    """Raise if data/processed/ was not built from the current inputs and code."""
    if not MANIFEST.exists():
        raise FileNotFoundError(f"{MANIFEST.relative_to(ROOT)} not found. Run: python src/build.py")
    built, now = json.loads(MANIFEST.read_text()), fingerprint()
    changed = sorted(k for k in built.keys() | now.keys() if built.get(k) != now.get(k))
    if changed:
        raise RuntimeError(f"data/processed/ is stale; changed since last build: {changed}. "
                           f"Run: python src/build.py")
