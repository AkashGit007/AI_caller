"""Verify the ElevenLabs-Signature header on post-call webhooks.

Header format: t=<unix timestamp>,v0=<hex hmac>.  The hash is the hex SHA-256 HMAC of
"<timestamp>.<raw request body>" using your webhook secret.
"""
import hashlib
import hmac
import time


def verify_signature(raw_body: bytes, header, secret: str, tolerance_secs: int = 1800, now=None) -> bool:
    if not header or not secret:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    ts, sig = parts.get("t"), parts.get("v0")
    if not ts or not sig or not ts.isdigit():
        return False
    if abs((now or time.time()) - int(ts)) > tolerance_secs:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)
