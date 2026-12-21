"""ATMS / TWE URL classification (avoid matching OAuth redirect_uri query params)."""

from __future__ import annotations

from urllib.parse import urlparse


def is_auth_url(url: str) -> bool:
    """True on Cognito or other sign-in pages (not the translation editor)."""
    parsed = urlparse(str(url or ""))
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").lower()

    if "amazoncognito.com" in host:
        return True
    if "cognito" in host and "auth" in host:
        return True
    if "atms.a2z.com" in host and ("/login" in path or path.rstrip("/").endswith("login")):
        return True
    if "signin" in host or "sign-in" in host:
        return True
    return False


def is_editor_url(url: str) -> bool:
    """True only when the browser host is the translation web editor."""
    if is_auth_url(url):
        return False
    parsed = urlparse(str(url or ""))
    host = (parsed.netloc or "").lower()
    path = (parsed.path or "").lower()

    if host == "twe.atms.a2z.com":
        return "/translation" in path or "/twe/" in path or "/job/" in path
    if host.endswith(".twe.atms.a2z.com"):
        return True
    if "web.atms.a2z.com" in host and ("/twe/" in path or "/translation" in path):
        return True
    return False