"""Sign marketplace/apps.json for the Marketplace's app catalog.

Prints the signed catalog. The key is a base64 Ed25519 private key (32 raw
bytes) in KAMRA_CATALOG_KEY; it never leaves the maintainer's machine.
The signature is the one kamra.apps.signed_by_trusted_key checks."""

import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SOURCE = Path(__file__).resolve().parents[2] / "marketplace" / "apps.json"


def sign(catalog: dict, private_key: bytes) -> dict:
	body = {k: v for k, v in catalog.items() if k != "signature"}
	data = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
	key = Ed25519PrivateKey.from_private_bytes(private_key)
	return {**body, "signature": base64.b64encode(key.sign(data)).decode()}


if __name__ == "__main__":
	raw = os.environ.get("KAMRA_CATALOG_KEY")
	if not raw:
		sys.exit("Set KAMRA_CATALOG_KEY to the base64 Ed25519 private key.")
	print(json.dumps(sign(json.loads(SOURCE.read_text()), base64.b64decode(raw)), indent=1))
