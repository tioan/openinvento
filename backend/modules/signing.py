"""Signed documents: how the catalog says which external modules were reviewed.

A signed document is a JSON object with the signed text and its Ed25519 signature:

    {"payload": "{\\"name\\": ...}", "signature": "<base64>"}

The payload is kept as text, so that nobody has to write JSON the same way twice to check it. The kind of the
document is part of what is signed, so a signed module can't be passed off as a signed index.
"""

import base64
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# The public keys (base64) of the module catalog of the project. Empty as long as there is none.
# MODULE_CATALOG_KEYS replaces them, for a catalog of one's own.
CATALOG_KEYS = ()

ENTRY = "module-entry"
INDEX = "module-index"


class SignatureError(ValueError):
    """The document isn't signed by one of the keys, or isn't a signed document at all."""


def _message(kind, payload):
    return f"openinvento:{kind}:1\n{payload}".encode()


def load_public_key(text):
    """The key behind a base64 text. Raises ValueError."""
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(text, validate=True))


def sign(kind, data, private_key):
    """Return the signed document for data. Used by the tool that builds a catalog and by tests."""
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return {"payload": payload, "signature": base64.b64encode(private_key.sign(_message(kind, payload))).decode()}


def read_signed(kind, document, keys):
    """Check a signed document with the public keys (base64) and return its data. Raises SignatureError."""
    if not isinstance(document, dict) or not all(isinstance(document.get(key), str) for key in ("payload", "signature")):
        raise SignatureError("It is not a signed document.")
    try:
        signature = base64.b64decode(document["signature"], validate=True)
        message = _message(kind, document["payload"])
    except ValueError:
        raise SignatureError("It is not a signed document.") from None
    for key in keys:
        try:
            load_public_key(key).verify(signature, message)
        except InvalidSignature:
            continue
        try:
            data = json.loads(document["payload"])
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            raise SignatureError("The signed text is not a JSON object.")
        return data
    raise SignatureError("It is not signed by a key that this instance trusts.")
