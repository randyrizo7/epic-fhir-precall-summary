"""Thin FHIR R4 client: auth headers, errors, retries, paging."""

import time
from urllib.parse import urljoin
import requests


class FhirClient:
    def __init__(self, base_url: str, auth, max_retries: int = 3, max_pages: int = 50):
        self.base_url = base_url.rstrip("/")
        self.auth = auth  # an EpicAuth instance
        self.max_retries = max_retries
        self.max_pages = max_pages
        self.session = requests.Session()

    def _extract_outcome_details(self, body: dict) -> str:
        """Summarize an OperationOutcome using only coded fields.

        Free-text fields (details.text, diagnostics) are deliberately excluded:
        servers can echo request parameters there, which may include PHI.
        """
        if not isinstance(body, dict) or body.get("resourceType") != "OperationOutcome":
            return ""

        parts = [
            f"{issue.get('severity', 'error')}/{issue.get('code', 'unknown')}"
            for issue in body.get("issue") or []
        ]
        return "; ".join(parts)


    def _request(self, url: str, params: dict | None = None) -> dict:
        """Internal worker executing GET with 401 retry, 429/5xx exponential backoff,
        network error handling, and OperationOutcome/403 failure detection.
        """
        token_refreshed = False
        attempt = 0

        while True:
            headers = {
                "Authorization": f"Bearer {self.auth.get_token()}",
                "Accept": "application/fhir+json",
            }

            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=30)
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as net_err:
                attempt += 1
                if attempt > self.max_retries:
                    raise RuntimeError(
                        f"FHIR GET failed after {self.max_retries} retries due to network issue: {net_err.__class__.__name__}"
                    ) from net_err
                time.sleep(2 ** attempt)
                continue

            
            # Success
            if resp.ok:
                try:
                    return resp.json()
                except ValueError as exc:
                    raise RuntimeError("FHIR server returned invalid JSON") from exc

            # Inspect error body for FHIR OperationOutcome without logging params (PHI protection)
            outcome_msg = ""
            try:
                error_body = resp.json()
                outcome_msg = self._extract_outcome_details(error_body)
            except ValueError:
                pass

            details = f": {outcome_msg}" if outcome_msg else ""

            #  401 Unauthorized handling: Invalidate cached token and retry exactly once
            if resp.status_code == 401 and not token_refreshed:
                self.auth.invalidate()
                token_refreshed = True
                continue

            #  403 Forbidden: Fail fast (permissions/break-the-glass/scopes)
            if resp.status_code == 403:
                raise PermissionError(f"FHIR GET failed: HTTP 403 Forbidden{details}")

            #  429 Rate Limit & 5xx Server Errors: Back off and retry
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                attempt += 1
                if attempt > self.max_retries:
                    raise RuntimeError(
                        f"FHIR GET failed after {self.max_retries} retries: "
                        f"HTTP {resp.status_code}{details}"
                    )

                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        sleep_seconds = float(retry_after)
                    except ValueError:
                        sleep_seconds = 2 ** attempt
                else:
                    sleep_seconds = 2 ** attempt

                time.sleep(sleep_seconds)
                continue

            # All other client/server errors (e.g., 400 Bad Request, 404)
            raise RuntimeError(f"FHIR GET failed: HTTP {resp.status_code}{details}")

    def get(self, path: str, params: dict | None = None) -> dict:
        """Fetch a single FHIR resource or search Bundle."""
        url = urljoin(f"{self.base_url}/", path.lstrip("/"))
        return self._request(url=url, params=params)

    def get_all_pages(
        self, path: str, params: dict | None = None
    ) -> tuple[list[dict], list[dict]]:
        """Paging: Follows link[relation="next"] across pages and collects all entry resources.

        Returns:
            tuple[list[dict], list[dict]]: (resources, outcomes)
            - resources: matching FHIR domain resources (e.g., Patient, Condition)
            - outcomes: OperationOutcome warning/filter notifications returned in search entries
        """
        next_url = urljoin(f"{self.base_url}/", path.lstrip("/"))
        current_params = params
        all_resources: list[dict] = []
        outcomes: list[dict] = []
        page_count = 0

        while next_url:
            # Security check: never send the Bearer token outside the FHIR base URL.
            # The URL itself isn't included in the error because paging links can carry search params (PHI).
            if not next_url.startswith(self.base_url + "/"):
                raise RuntimeError("Refusing to follow paging link outside FHIR base URL")

            # Circuit breaker: Defend against infinite paging loops
            page_count += 1
            if page_count > self.max_pages:
                raise RuntimeError(
                    f"Paging limit exceeded ({self.max_pages} pages). "
                    "Aborting to avoid infinite loop."
                )

            bundle = self._request(url=next_url, params=current_params)

            # Separate matching resources from OperationOutcome notifications
            for entry in bundle.get("entry", []):
                resource = entry.get("resource")
                if not resource:
                    continue

                is_outcome = (
                    resource.get("resourceType") == "OperationOutcome"
                    or entry.get("search", {}).get("mode") == "outcome"
                )

                if is_outcome:
                    outcomes.append(resource)
                else:
                    all_resources.append(resource)

            # Extract next page link
            next_link = None
            for link in bundle.get("link", []):
                if link.get("relation") == "next":
                    next_link = link.get("url")
                    break

            if next_link:
                # Handle relative URLs while preserving standard base targeting
                next_url = urljoin(next_url, next_link)
                current_params = None  # Clear params so they are not duplicated
            else:
                next_url = None

        return all_resources, outcomes


