from summary import find_patient, get_active_medications


class FakeFhir:
    """Stands in for FhirClient: canned search results and single-resource reads."""
    def __init__(self, resources, outcomes=None, by_path=None):
        self.resources = resources
        self.outcomes = outcomes or []
        self.by_path = by_path or {}

    def get_all_pages(self, path, params=None):
        return self.resources, self.outcomes

    def get(self, path, params=None):
        if path not in self.by_path:
            raise RuntimeError(f"FHIR GET {path} failed: HTTP 404")
        return self.by_path[path]


# --- Patient matching ---

CAMILA = {
    "resourceType": "Patient",
    "id": "abc",
    "birthDate": "1987-09-12",
    "gender": "female",
    "name": [{"use": "official", "family": "Lopez", "given": ["Camila", "Maria"]}],
}


def test_only_operation_outcome_is_no_match():
    # Epic's "no results" bundle: zero Patients, one OperationOutcome
    fhir = FakeFhir([], outcomes=[{"resourceType": "OperationOutcome"}])
    assert find_patient(fhir, "Lopez", "Camila", "1987-09-12")["match_status"] == "no_match"


def test_single_verified_patient_is_matched():
    result = find_patient(FakeFhir([CAMILA]), "Lopez", "Camila", "1987-09-12")
    assert result["match_status"] == "matched"
    assert result["patient"]["fhir_id"] == "abc"


def test_two_patients_is_multiple_matches():
    other = {**CAMILA, "id": "xyz"}
    result = find_patient(FakeFhir([CAMILA, other]), "Lopez", "Camila", "1987-09-12")
    assert result["match_status"] == "multiple_matches"
    assert "patient" not in result


def test_wrong_birthdate_is_no_match():
    wrong_dob = {**CAMILA, "birthDate": "1990-01-01"}
    result = find_patient(FakeFhir([wrong_dob]), "Lopez", "Camila", "1987-09-12")
    assert result["match_status"] == "no_match"


def test_deceased_patient_is_not_summarized():
    deceased = {**CAMILA, "deceasedBoolean": True}
    result = find_patient(FakeFhir([deceased]), "Lopez", "Camila", "1987-09-12")
    assert result["match_status"] == "deceased"
    assert "patient" not in result


# --- Medication reference resolution ---

# A MedicationRequest whose reference has no display and wasn't included in the Bundle
BARE_REF_ORDER = {
    "resourceType": "MedicationRequest",
    "id": "mr-1",
    "status": "active",
    "medicationReference": {"reference": "Medication/test-123"},
    "dosageInstruction": [{"text": "Take 1 tablet daily"}],
}


def test_unincluded_medication_reference_is_fetched():
    fhir = FakeFhir(
        [BARE_REF_ORDER],
        by_path={"Medication/test-123": {
            "resourceType": "Medication",
            "id": "test-123",
            "code": {"text": "Lisinopril 10 MG tablet"},
        }},
    )
    meds, warnings = get_active_medications(fhir, "abc")
    assert meds[0]["name"] == "Lisinopril 10 MG tablet"
    assert warnings == []


def test_failed_medication_fetch_keeps_med_with_warning():
    fhir = FakeFhir([BARE_REF_ORDER])            # no by_path, so get() fails
    meds, warnings = get_active_medications(fhir, "abc")
    assert len(meds) == 1                         # never dropped
    assert meds[0]["name"] == "Unknown medication"
    assert any("could not fetch" in w for w in warnings)