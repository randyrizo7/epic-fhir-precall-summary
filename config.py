"""Load settings from .env and fail fast if anything required is missing."""

import os

from dotenv import load_dotenv

load_dotenv()

# must be set in .env
REQUIRED = ["EPIC_CLIENT_ID", "EPIC_KID", "EPIC_PRIVATE_KEY_PATH"]

#list calls `missing` of names from REQUIRED where os.getenv(name) is empty
missing = [name for name in REQUIRED if not os.getenv(name)]

# if `missing` has anything in it, raise SystemExit with a message that
#   lists the names (", ".join(missing)) and says to copy .env.example to .env
if missing:
    missing_str = ", ".join(missing)
    raise SystemExit(
        f"Missing required environment variables: {missing_str}. "
        f"Set them in a .env file (see README: Setup)."
    )

# read variables 
CLIENT_ID = os.getenv("EPIC_CLIENT_ID")
KID = os.getenv("EPIC_KID")
PRIVATE_KEY_PATH = os.getenv("EPIC_PRIVATE_KEY_PATH")

# sandbox defaults

TOKEN_URL = os.getenv(
    "EPIC_TOKEN_URL",
    "https://fhir.epic.com/interconnect-fhir-oauth/oauth2/token",
)
FHIR_BASE = os.getenv(
    "EPIC_FHIR_BASE",
    "https://fhir.epic.com/interconnect-fhir-oauth/api/FHIR/R4",
)