"""Epic SMART Backend Services authentication with token caching."""

import time
import uuid

import jwt
import requests


class EpicAuth:
    def __init__(self, client_id, kid, private_key_path, token_url):
        self.client_id = client_id
        self.kid = kid
        self.token_url = token_url

        with open(private_key_path, "rb") as f:
            self._private_key = f.read()

        self._token = None
        self._expires_at = 0.0

    def _build_assertion(self) -> str:
        now = int(time.time())
        claims = {
            
            "iss": self.client_id,          # issuer client
            "sub": self.client_id,                # same as iss for backend services
            "aud": self.token_url,          # audience Epic's token endpoint, exact URL
            "jti": str(uuid.uuid4()),       # unique ID so it can't be replayed
            "iat": now,
            "exp": now + 240,               # 4 min: under Epic's 5-min max, with clock-skew room
            }
            
        
        return jwt.encode(
            claims, self._private_key, algorithm="RS384", headers={"kid": self.kid}
        )

    def _fetch_token(self) -> dict:
        resp = requests.post(
            self.token_url,
            data={
                "grant_type": "client_credentials",
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                "client_assertion": self._build_assertion(),
            },
            timeout=30,
        )

        if not resp.ok:
            try:
                error = resp.json().get("error", "unknown_error")
            except ValueError:  # body wasn't JSON (e.g. an HTML 502 page)
                error = "non-JSON response"
            raise RuntimeError(f"Token request failed: HTTP {resp.status_code} ({error})")

        return resp.json()
    
    def get_token(self) -> str:
        # if self._token exists AND we're more than 60s before self._expires_at,
        #         return self._token (no network call)
        if self._token and (time.time() < (self._expires_at - 60)):
            return self._token
        
        # otherwise call self._fetch_token()
        body = self._fetch_token()

        # save body["access_token"] to self._token
        #         save time.time() + body["expires_in"] to self._expires_at
        self._token = body["access_token"]
        self._expires_at = time.time() + int(body["expires_in"])

        # return self._token
        return self._token

        

    def invalidate(self) -> None:
        self._token = None
        self._expires_at = 0.0