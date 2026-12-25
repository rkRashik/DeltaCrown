"""Two-step sign-in for OwnLobby staff: authenticator-app codes (RFC 6238) and recovery codes."""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote

SESSION_KEY = "control_2fa_user"
STEP = 30


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def matching_step(secret: str, code: str, after: int = 0, now: float | None = None) -> int | None:
    """The time step this code belongs to (one step of clock drift either way), if newer than ``after``."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != 6:
        return None
    current = int((now if now is not None else time.time()) // STEP)
    for step in (current - 1, current, current + 1):
        if step > after and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def _hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def new_recovery_codes(count: int = 8):
    """(codes to show once, hashes to store)."""
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(count)]
    return codes, [_hash(c) for c in codes]


def use_recovery_code(record, code: str) -> bool:
    hashed = _hash(code)
    if hashed not in record.recovery_codes:
        return False
    record.recovery_codes = [h for h in record.recovery_codes if h != hashed]
    record.save(update_fields=["recovery_codes"])
    return True


def setup_uri(secret: str, username: str) -> str:
    label = quote(f"OwnLobby Control:{username}")
    return f"otpauth://totp/{label}?secret={secret}&issuer=OwnLobby%20Control&digits=6&period={STEP}"


def qr_svg(text: str) -> str:
    """Inline SVG, so the secret never leaves the server and no outside QR service is used."""
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    out = io.BytesIO()
    img.save(out)
    svg = out.getvalue().decode()
    return svg[svg.index("<svg"):]


def is_passed(request) -> bool:
    return request.session.get(SESSION_KEY) == request.user.pk


def required() -> bool:
    from django.conf import settings
    return getattr(settings, "CONTROL_REQUIRE_2FA", True)
