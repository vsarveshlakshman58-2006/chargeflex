"""Signed booking tokens.

Format:  base64url(payload_json) + "." + base64url(signature)
Signature: ECDSA P-256 over SHA-256 of the payload bytes, as raw r||s (64 bytes).
P-256 is built into the ESP32's mbedTLS (with hardware acceleration), so the
station can verify a token with only the server's public key, no internet needed.
"""
import base64
import json
import logging
import secrets
from functools import lru_cache
from typing import Optional

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

from . import config

log = logging.getLogger("chargeflex.tokens")


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def generate_keys():
    config.PRIVATE_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    config.PRIVATE_KEY_PATH.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    config.PUBLIC_KEY_PATH.write_bytes(
        key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    _private_key.cache_clear()


def ensure_keys():
    """Use CF_PRIVATE_KEY_PEM if set (cloud); otherwise the key files, creating them if missing (laptop)."""
    if config.PRIVATE_KEY_PEM:
        return
    if not config.PRIVATE_KEY_PATH.exists():
        log.warning("No signing key found; generating a new one in %s", config.PRIVATE_KEY_PATH)
        generate_keys()


@lru_cache(maxsize=1)
def _private_key():
    pem = config.PRIVATE_KEY_PEM.encode() if config.PRIVATE_KEY_PEM else config.PRIVATE_KEY_PATH.read_bytes()
    return serialization.load_pem_private_key(pem, password=None)


def public_key_pem() -> str:
    return _private_key().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def sign(payload: dict) -> str:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    der = _private_key().sign(body, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return b64u(body) + "." + b64u(raw)


def verify(token: str, public_pem: Optional[str] = None) -> dict:
    """Same check the ESP32 does. Raises ValueError if the token was tampered with."""
    pub = serialization.load_pem_public_key((public_pem or public_key_pem()).encode())
    try:
        body_s, sig_s = token.split(".")
        body, raw = b64u_dec(body_s), b64u_dec(sig_s)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        pub.verify(der, body, ec.ECDSA(hashes.SHA256()))
    except Exception as e:  # noqa: BLE001
        raise ValueError("bad signature") from e
    return json.loads(body)


def new_token_id() -> str:
    return secrets.token_hex(6)


def new_code6() -> str:
    return f"{secrets.randbelow(10**6):06d}"
