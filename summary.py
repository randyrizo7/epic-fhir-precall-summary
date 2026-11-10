"""Build a pre-call summary: patient match, active meds, active problems."""

from datetime import date

ACTIVE_CLINICAL = {"active", "recurrence", "relapse"}
EXCLUDED_VERIFICATION = {"entered-in-error", "refuted"}

SNOMED_SYSTEM = "http://snomed.info/sct"
ICD10_SYSTEM = "http://hl7.org/fhir/sid/icd-10-cm"


#Patient Verification Helpers 

def _display_name(patient: dict) -> str:
    """Prefer the official name; fall back to the first one."""
    names = patient.get("name") or []
    if not names:
        return ""
    name = next((n for n in names if n.get("use") == "official"), names[0])
    if name.get("text"):
        return name["text"]

    given_parts = [g for g in (name.get("given") or []) if g]
    family_part = name.get("family") or ""
    return " ".join(given_parts + [family_part]).strip()


def _name_matches(patient: dict, family: str, given: str) -> bool:
    """Verify that at least one usable name entry contains both family and given."""
    family_lower = family.strip().lower()
    given_lower = given.strip().lower()

    for name_entry in patient.get("name") or []:
        entry_family = (name_entry.get("family") or "").strip().lower()
        entry_givens = [
            (g or "").strip().lower() for g in (name_entry.get("given") or [])
        ]

        if entry_family == family_lower and given_lower in entry_givens:
            return True

    return False


def find_patient(fhir, family: str, given: str, birthdate: str) -> dict:
    """Search for a patient and return a standardized match dictionary."""
    patients, outcomes = fhir.get_all_pages(
        "Patient", {"family": family, "given": given, "birthdate": birthdate}
    )

    if len(patients) == 0:
        return {
            "match_status": "no_match",
            "reason": "No patient matched the given name and birth date.",
        }

    if len(patients) > 1:
        return {
            "match_status": "multiple_matches",
            "reason": f"{len(patients)} patients matched; refusing to guess.",
        }

    candidate = patients[0]

    if candidate.get("birthDate") != birthdate:
        return {
            "match_status": "no_match",
            "reason": "Returned record did not match the requested birth date.",
        }

    if not _name_matches(candidate, family, given):
        return {
            "match_status": "no_match",
            "reason": "Returned record did not match the requested name.",
        }

    if candidate.get("deceasedBoolean") is True or candidate.get("deceasedDateTime"):
        return {
            "match_status": "deceased",
            "reason": "Matched patient is deceased; pre-call summary not generated.",
        }

    return {
        "match_status": "matched",
        "patient": {
            "fhir_id": candidate.get("id"),
            "name": _display_name(candidate),
            "birth_date": candidate.get("birthDate"),
            "gender": candidate.get("gender"),
        },
    }


# Shared Concept / Coding Helpers 

def _concept_text(concept: dict | None) -> str | None:
    """Extract human-readable text from a CodeableConcept: text first, then first coding display."""
    if not concept or not isinstance(concept, dict):
        return None

    text = (concept.get("text") or "").strip()
    if text:
        return text

    for coding in concept.get("coding") or []:
        display = (coding.get("display") or "").strip()
        if display:
            return display

    return None


def _code_of(concept: dict | None) -> str | None:
    """Extract the first coding.code from a status CodeableConcept."""
    if not concept or not isinstance(concept, dict):
        return None
    for coding in concept.get("coding") or []:
        code = coding.get("code")
        if code:
            return code
    return None


# --- Medication Helpers ---

def _dosage_text(med_request: dict) -> str | None:
    """Prefer patient-facing instructions (best for a phone call); fall back to the full sig text."""
    for instruction in med_request.get("dosageInstruction") or []:
        text = (instruction.get("patientInstruction") or instruction.get("text") or "").strip()
        if text:
            return text
    return None


def _med_end_date(med_request: dict) -> str | None:
    """Extract explicit end date from boundsPeriod or validityPeriod."""
    for instruction in med_request.get("dosageInstruction") or []:
        timing = instruction.get("timing") or {}
        bounds_period = (timing.get("repeat") or {}).get("boundsPeriod") or {}
        end = bounds_period.get("end")
        if end:
            return end

    dispense = med_request.get("dispenseRequest") or {}
    return (dispense.get("validityPeriod") or {}).get("end")


def _is_past_date(date_str: str | None) -> bool:
    """Return True if an ISO/FHIR date string is in the past (compares YYYY-MM-DD prefix)."""
    return bool(date_str) and date_str[:10] < date.today().isoformat()


def _med_name(
    med_request: dict, medications_by_id: dict[str, dict] | None = None
) -> str | None:
    """Resolve medication name through the 5-step fallback chain."""
    if not med_request or not isinstance(med_request, dict):
        return None

    name = _concept_text(med_request.get("medicationCodeableConcept"))
    if name:
        return name

    med_ref = med_request.get("medicationReference") or {}
    ref_display = (med_ref.get("display") or "").strip()
    if ref_display:
        return ref_display

    ref_str = (med_ref.get("reference") or "").strip()
    if ref_str and medications_by_id:
        target_id = ref_str.split("/")[-1]
        med_resource = medications_by_id.get(target_id)
        if med_resource:
            ref_med_name = _concept_text(med_resource.get("code"))
            if ref_med_name:
                return ref_med_name

    return None


def get_active_medications(
    fhir, patient_id: str
) -> tuple[list[dict], list[str]]:
    """Fetch active MedicationRequests for a patient, returning (meds, warnings)."""
    entries, outcomes = fhir.get_all_pages(
        "MedicationRequest",
        {
            "patient": patient_id,
            "status": "active",
            "_include": "MedicationRequest:medication",
        },
    )

    warnings: list[str] = []

    if outcomes:
        warnings.append(
            f"MedicationRequest search returned {len(outcomes)} informational outcome(s)"
        )

    requests_: list[dict] = []
    medications_by_id: dict[str, dict] = {}

    for resource in entries:
        res_type = resource.get("resourceType")
        if res_type == "MedicationRequest":
            requests_.append(resource)
        elif res_type == "Medication":
            med_id = resource.get("id")
            if med_id:
                medications_by_id[med_id] = resource

    meds: list[dict] = []

    for mr in requests_:
        if mr.get("status") != "active":
            continue

        mr_id = mr.get("id") or "unknown_id"

        name = _med_name(mr, medications_by_id)

      
        if not name:
            ref = ((mr.get("medicationReference") or {}).get("reference") or "").strip()
            med_id = ref.split("/")[-1] if ref else None
            if med_id and med_id not in medications_by_id:
                try:
                    medications_by_id[med_id] = fhir.get(f"Medication/{med_id}")
                    name = _med_name(mr, medications_by_id)
                except (PermissionError, RuntimeError):
                    warnings.append(
                        f"MedicationRequest/{mr_id}: could not fetch referenced Medication"
                    )

        if not name:
            warnings.append(
                f"MedicationRequest/{mr_id} missing identifiable medication name; defaulting to 'Unknown medication'"
            )
            name = "Unknown medication"

        dosage = _dosage_text(mr)
        if not dosage:
            warnings.append(f"MedicationRequest/{mr_id} missing dosage instruction text")

        end_date = _med_end_date(mr)
        if _is_past_date(end_date):
            warnings.append(
                f"MedicationRequest/{mr_id} marked active but end date ({end_date}) is in the past; confirm continuation with patient"
            )

        meds.append({
            "id": mr.get("id"),
            "name": name,
            "dosage": dosage,
            "authored_on": mr.get("authoredOn"),
        })

    return meds, warnings


# Problem List Helpers 

def _has_category(cond: dict, code: str) -> bool:
    """Verify that a Condition resource contains a category with the target code."""
    return any(
        c.get("code") == code
        for cat in cond.get("category") or []
        for c in cat.get("coding") or []
    )


def _pick_coding(code_concept: dict | None) -> tuple[str | None, str | None]:
    """Pick preferred clinical coding: SNOMED CT > ICD-10-CM > first available."""
    if not code_concept or not isinstance(code_concept, dict):
        return None, None

    codings = code_concept.get("coding") or []
    if not codings:
        return None, None

    for c in codings:
        if c.get("system") == SNOMED_SYSTEM:
            return c.get("code"), c.get("system")

    for c in codings:
        if c.get("system") == ICD10_SYSTEM:
            return c.get("code"), c.get("system")

    for c in codings:
        if c.get("code"):
            return c.get("code"), c.get("system")

    return None, None


def _onset_date(condition: dict) -> str | None:
    """Extract condition onset date/datetime from onsetDateTime or onsetPeriod.start."""
    if condition.get("onsetDateTime"):
        return condition["onsetDateTime"]
    onset_period = condition.get("onsetPeriod") or {}
    return onset_period.get("start")


def get_active_problems(
    fhir, patient_id: str
) -> tuple[list[dict], list[str]]:
    """Fetch active Condition problem list items for a patient, returning (problems, warnings)."""
    resources, outcomes = fhir.get_all_pages(
        "Condition",
        {
            "patient": patient_id,
            "category": "problem-list-item",
            "clinical-status": "active",
        },
    )

    warnings: list[str] = []

    if outcomes:
        warnings.append(
            f"Condition search returned {len(outcomes)} informational outcome(s)"
        )

    problems: list[dict] = []

    for cond in resources:
        cond_id = cond.get("id") or "unknown_id"

        #  Re-check category: ensure it is a problem-list-item, not encounter diagnosis
        if not _has_category(cond, "problem-list-item"):
            continue

        #  Check clinicalStatus: warn if missing, filter by active set
        clinical_code = _code_of(cond.get("clinicalStatus"))
        if clinical_code is None:
            warnings.append(f"Condition/{cond_id} has no clinicalStatus; excluded")
            continue
        if clinical_code not in ACTIVE_CLINICAL:
            continue

        #  Exclude entered-in-error and refuted items
        verification_code = _code_of(cond.get("verificationStatus"))
        if verification_code in EXCLUDED_VERIFICATION:
            continue

        #  Extract display text (reuses _concept_text)
        display = _concept_text(cond.get("code"))
        if not display:
            warnings.append(
                f"Condition/{cond_id} missing identifiable name; defaulting to 'Unspecified condition'"
            )
            display = "Unspecified condition"

        #  Pick preferred standard clinical coding
        code, system = _pick_coding(cond.get("code"))

        # Extract onset
        onset = _onset_date(cond)

        problems.append({
            "id": cond.get("id"),
            "display": display,
            "code": code,
            "system": system,
            "onset": onset,
        })

    return problems, warnings