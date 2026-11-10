"""CLI: build a pre-call patient summary from Epic FHIR."""

import truststore

truststore.inject_into_ssl()

import argparse
from datetime import datetime, timezone
import json
import sys

import requests

import config
from auth import EpicAuth
from fhir_client import FhirClient
from summary import find_patient, get_active_medications, get_active_problems


def _valid_date(value: str) -> str:
    """Validate that the argument is a valid YYYY-MM-DD date."""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError("birthdate must be YYYY-MM-DD")
    return value


def build_summary(family: str, given: str, birthdate: str) -> dict:
    auth = EpicAuth(
        config.CLIENT_ID, config.KID, config.PRIVATE_KEY_PATH, config.TOKEN_URL
    )
    fhir = FhirClient(config.FHIR_BASE, auth)

    summary = {
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "match_status": None,
        "patient": None,
        "active_medications": [],
        "active_problems": [],
        "warnings": [],
    }

    match = find_patient(fhir, family, given, birthdate)
    summary["match_status"] = match["match_status"]

    if match["match_status"] != "matched":
        if match.get("reason"):
            summary["warnings"].append(match["reason"])
        return summary

    summary["patient"] = match["patient"]

    patient_id = match["patient"]["fhir_id"]
    meds, med_warnings = get_active_medications(fhir, patient_id)
    problems, prob_warnings = get_active_problems(fhir, patient_id)

    summary["active_medications"] = meds
    summary["active_problems"] = problems
    summary["warnings"].extend(med_warnings + prob_warnings)

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", required=True, help="Patient family name")
    parser.add_argument("--given", required=True, help="Patient given name")
    parser.add_argument(
        "--birthdate",
        required=True,
        type=_valid_date,
        help="Patient birthdate (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--out", help="write JSON to this file instead of stdout"
    )
    args = parser.parse_args()

    try:
        summary = build_summary(args.family, args.given, args.birthdate)
    except (RuntimeError, PermissionError, requests.RequestException, OSError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    output = json.dumps(summary, indent=2)

    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(output + "\n")
        except OSError as err:
            print(f"Error writing to {args.out}: {err}", file=sys.stderr)
            return 1
    else:
        print(output)

    return 0


if __name__ == "__main__":
    sys.exit(main())