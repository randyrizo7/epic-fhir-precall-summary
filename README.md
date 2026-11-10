# Pre-Call Patient Summary (Epic FHIR R4)

A Python CLI that uses SMART Backend Services authentication to retrieve patient demographics, active medication orders, and problem-list conditions from Epic's FHIR R4 sandbox. It produces a structured JSON summary for pre-call preparation.

## Setup

Requires Python 3.10+ and an Epic Backend Systems application with the appropriate Patient, MedicationRequest, Medication, and Condition permissions.

1. Create a virtual environment and install dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Create a `.env` file:

   ```dotenv
   EPIC_CLIENT_ID=<your non-production client ID>
   EPIC_KID=precall-np-2026-11
   EPIC_PRIVATE_KEY_PATH=privatekey.pem
   ```

3. Supply the RSA private key corresponding to the public JWKS registered with Epic. The sandbox endpoints are configured by default and can be overridden using `EPIC_TOKEN_URL` and `EPIC_FHIR_BASE`.

The sandbox application and public JWKS are already registered. The private key and `.env` are excluded from the submission. 

The project uses `truststore` to work with the certificate chain presented by Epic's sandbox. TLS certificate verification remains enabled.

## Run

```bash
python main.py --family Lopez --given Camila --birthdate 1987-09-12
```

The CLI prints JSON to stdout. Use `--out output.json` to save the result to a file. `sample_output.json` contains a successful live sandbox result.

In addition to `matched`, `no_match`, and `multiple_matches`, `match_status` can return `deceased` when a verified patient record indicates the patient has died. No clinical data is fetched in that case.

Run tests with:

```bash
python -m pip install pytest
python -m pytest -v
```

All seven tests passed locally, covering patient matching, ambiguous or invalid matches, deceased patients, and successful or failed Medication reference resolution.

## Key Design Decisions

- **Authentication:** RS384-signed JWT client assertions and cached access tokens.
- **Patient safety:** Verify demographics locally, count only Patient resources in search results, and reject ambiguous or deceased matches.
- **FHIR reliability:** Follow pagination links, validate their destination host before forwarding authorization headers, retry transient failures, refresh expired tokens, and fail fast on 403 responses.
- **Clinical interpretation:** Retrieve active medication orders and active problem-list conditions, resolve Medication references when necessary, and preserve warnings for unresolved or uncertain data.
- **Failure handling:** Avoid returning a seemingly complete patient summary when a required FHIR request fails. An active medication order is not necessarily proof that a patient is currently taking the medication.

## Design Questions

### 1. What could break or behave differently in production, and how would you detect it?

Three areas I'd focus on are authorization, clinical data variability, and patient identity. 
Production Epic organizations may grant different FHIR permissions, which I'd detect by validating granted scopes and monitoring authorization failures. 
Medication and problem-list data may be represented differently or incompletely, so I'd compare sample summaries against Epic charts and monitor missing-data warnings. 
Patient identity can also change through duplicate records or merges, which I'd detect through ambiguous-match reporting, ADT merge events where available, and reconciliation of stored patient identifiers.

### 2. How would you scale this to 10,000 patients every morning?

I'd move from a single-patient CLI to a scheduled batch process using a durable queue and a controlled number of workers. 
Each patient would be processed independently, so if Epic is unavailable or a request fails, that patient's job could be retried later without holding up the remaining patients; unresolved failures would be flagged rather than producing incomplete summaries. 
If the same patients are processed regularly, I'd store their verified Epic FHIR IDs to avoid repeated demographic searches, while accounting for patient merges through ADT A40 events or supported FHIR patient links. 
Where supported and authorized, I'd also evaluate Bulk FHIR `$export` for overnight retrieval and monitor processing times, failures, and rate limits to ensure summaries are ready before calls begin.

### 3. What would you add or change before running this in production with real patient data?

I'd first validate the application's FHIR permissions and move the RSA private key into managed secret storage with a rotation process.
I'd add audit logging to track patient record access, summary generation, and retrieval failures without logging unnecessary PHI. 
I'd expand testing to cover expired tokens, rate limits, patient merges, and incomplete clinical data. 
Finally, I'd work with clinical stakeholders to define when an agent can proceed, when warnings such as an unresolved medication name or missing condition status require review, and when failed retrievals or ambiguous patient matches should prevent the call.


## AI Tool Disclosure

I used Claude for Python syntax and library references, debugging, generating synthetic FHIR test fixtures, and code review. 
I also used an AI coding assistant in VS Code for inline code suggestions and development assistance. 
I independently developed the core authentication, FHIR API integration, patient matching, and clinical processing logic. 
I validated the implementation against Epic's live sandbox and confirmed all seven automated tests passed.