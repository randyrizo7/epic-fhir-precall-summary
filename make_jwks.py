
"""Generate a public JSON Web Key Set (JWKS) for Epic authentication."""

import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from config import KID


# Load the RSA public key generated during application setup.
# The corresponding private key remains local and is never included in the JWKS.
with open("publickey.pem", "rb") as file:
    public_key = serialization.load_pem_public_key(file.read())

if not isinstance(public_key, rsa.RSAPublicKey):
    raise ValueError("Expected an RSA public key")

# Convert the public key into JWK format and add signing metadata.
# The kid must match the key identifier used when signing JWT assertions.
jwk = json.loads(RSAAlgorithm.to_jwk(public_key))
jwk.update({
    "kid": KID,
    "use": "sig",
    "alg": "RS384",
})

# Wrap the JWK in a key set and save it for Epic to retrieve.
# Only public key information is included in this file.
with open("jwks.json", "w", encoding="utf-8") as file:
    json.dump({"keys": [jwk]}, file, indent=2)

print("Generated jwks.json successfully")
