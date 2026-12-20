import urllib.parse, json, urllib.request, urllib.error
import logging
import re

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

logger = logging.getLogger(__name__)

_IN_APP_UA = re.compile(
    r"FBAN|FBAV|FB_IAB|FBIOS|FB4A|Messenger|MessengerForiOS|MessengerLite|"
    r"Instagram|MicroMessenger|Line/|TikTok|BytedanceWebview|Snapchat|; wv\)",
    re.I,
)


def embedded_browser(request):
    return bool(_IN_APP_UA.search(request.META.get("HTTP_USER_AGENT", "")))


def device_platform(request) -> str:
    ua = request.META.get("HTTP_USER_AGENT", "")
    if re.search(r"iPhone|iPad|iPod", ua):
        return "ios"
    if "Android" in ua:
        return "android"
    return "other"


AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPE = "openid email profile"
_GOOGLE_PHOTO_HOST = re.compile(r"lh\d+\.googleusercontent\.com")
_UNSAFE_IMAGE_URL_CHARACTERS = re.compile(r"""[\x00-\x20\x7f"'<>\\]""")
_validate_https_url = URLValidator(schemes=["https"])
_jwk_client = None


def profile_picture_url(value):
    """Accept the HTTPS image URL returned by Google's userinfo endpoint."""
    if not isinstance(value, str) or len(value) > 2048:
        return ""
    if _UNSAFE_IMAGE_URL_CHARACTERS.search(value):
        return ""
    try:
        _validate_https_url(value)
        parsed = urllib.parse.urlsplit(value)
    except (ValidationError, ValueError):
        return ""
    if not _GOOGLE_PHOTO_HOST.fullmatch(parsed.netloc.lower()) or not parsed.path:
        return ""
    return value

def build_auth_url(client_id: str, redirect_uri: str, state: str, *, nonce: str | None = None) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "prompt": "select_account",
        "state": state,
    }
    if nonce:
        params["nonce"] = nonce
    return AUTH_ENDPOINT + "?" + urllib.parse.urlencode(params)

def _post_json(url: str, data: dict) -> dict:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        logger.error("Google OAuth POST %s returned %d", url, exc.code)
        raise ValueError(f"Google OAuth request failed (HTTP {exc.code})") from exc
    except (urllib.error.URLError, OSError) as exc:
        logger.error("Google OAuth POST %s network error: %s", url, exc)
        raise ValueError("Google OAuth request failed (network error)") from exc

def _get_json(url: str, bearer: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {bearer}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        logger.error("Google OAuth GET %s returned %d", url, exc.code)
        raise ValueError(f"Google OAuth request failed (HTTP {exc.code})") from exc
    except (urllib.error.URLError, OSError) as exc:
        logger.error("Google OAuth GET %s network error: %s", url, exc)
        raise ValueError("Google OAuth request failed (network error)") from exc

def _get_jwk_client():
    global _jwk_client
    if _jwk_client is None:
        import jwt
        _jwk_client = jwt.PyJWKClient(GOOGLE_JWKS_URI, cache_keys=True, lifespan=3600)
    return _jwk_client


def verify_google_id_token(id_token: str, *, client_id: str, expected_nonce: str | None = None) -> dict:
    """Cryptographically verify a Google OIDC ID token via Google's JWKS."""
    import jwt

    if not id_token or not isinstance(id_token, str):
        raise ValueError("Missing Google ID token")
    try:
        signing_key = _get_jwk_client().get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["sub", "exp", "iss", "aud"]},
            leeway=30,
        )
    except Exception as exc:
        logger.error("Google ID token verification failed: %s", exc)
        raise ValueError("Invalid Google identity token") from exc

    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise ValueError("Invalid Google subject")
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("Unexpected Google ID token issuer")
    if expected_nonce:
        token_nonce = claims.get("nonce")
        if not token_nonce or token_nonce != expected_nonce:
            raise ValueError("Google ID token nonce mismatch")
    return claims


def exchange_code_for_userinfo(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    expected_nonce: str | None = None,
) -> dict:
    """Exchange an authorization code and require a valid nonce-bound ID token."""
    if not expected_nonce:
        raise ValueError("Missing expected Google nonce")
    token = _post_json(TOKEN_ENDPOINT, {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    })
    id_token = token.get("id_token")
    access_token = token.get("access_token")

    # Fail closed: require a cryptographically verified Google OIDC ID token
    # (validating RS256 signature, issuer, audience, expiration, subject, and nonce).
    if not id_token:
        raise ValueError("Missing Google ID token in OAuth token response")
    verified_claims = verify_google_id_token(
        id_token,
        client_id=client_id,
        expected_nonce=expected_nonce,
    )

    userinfo: dict = {}
    if access_token:
        try:
            userinfo = _get_json(USERINFO_ENDPOINT, access_token)
        except ValueError:
            userinfo = {}

    # Authoritative identity claims (sub, email, email_verified, hd) come from the verified ID token.
    merged = {key: userinfo[key] for key in ("name", "picture", "locale") if key in userinfo}
    if userinfo.get("sub") and userinfo.get("sub") != verified_claims.get("sub"):
        raise ValueError("Google userinfo subject does not match verified ID token")
    for key in ("sub", "email", "email_verified", "hd", "name", "picture", "locale"):
        if key in verified_claims and verified_claims[key] is not None:
            merged[key] = verified_claims[key]
    return merged
