import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

RULES_DIR = BASE_DIR / "regulatory_library"
RULES_DIR.mkdir(exist_ok=True)

DATABASE_URL = f"sqlite:///{BASE_DIR}/adversiq.db"

# Pharmacopeial Default Thresholds (USP / Ph. Eur / IP)
DEFAULT_SYSTEM_SUITABILITY = {
    "min_theoretical_plates": 2000.0,
    "max_tailing_factor": 2.0,
    "max_rsd_percentage": 2.0,
    "min_resolution": 1.5
}
