"""Sign in / sign up with Google (OAuth 2.0 authorization code flow with PKCE, done on the server).

The browser only ever sees Google's own page and a redirect back to us. The secret stays on the server. We trust nothing but what Google's userinfo
endpoint returns for the one-time code we exchange, and we need the address to be verified by Google.
"""
import base64
import hashlib
import secrets
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
COOKIE = "gl_state"


class GoogleError(Exception):
    pass


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class GoogleLogin:
    def __init__(self, client_id: Callable[[], str], client_secret: Callable[[], str], client: Optional[httpx.AsyncClient] = None):
        self._id, self._secret = client_id, client_secret
        self.client = client or httpx.AsyncClient(timeout=15)

    @property
    def enabled(self) -> bool:
        return bool(self._id().strip() and self._secret().strip())

    def start(self, redirect_uri: str) -> Dict[str, str]:
        """{url, state, verifier}: send the person to url; keep state and verifier in a short-lived cookie to check on the way back."""
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        query = urlencode({"client_id": self._id().strip(), "redirect_uri": redirect_uri, "response_type": "code", "scope": "openid email profile",
                           "state": state, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
                           "prompt": "select_account", "access_type": "online"})
        return {"url": f"{AUTH_URL}?{query}", "state": state, "verifier": verifier}

    async def identity(self, code: str, verifier: str, redirect_uri: str) -> Dict[str, Any]:
        """{sub, email, name} of the person who just signed in at Google. Raises GoogleError when anything is off, including an unverified address."""
        try:
            r = await self.client.post(TOKEN_URL, data={"code": code, "client_id": self._id().strip(), "client_secret": self._secret().strip(),
                                                        "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier})
            if r.status_code != 200 or not r.json().get("access_token"):
                raise GoogleError("Google did not accept the sign-in. Try again.")
            u = await self.client.get(USERINFO_URL, headers={"Authorization": "Bearer " + r.json()["access_token"]})
            info = u.json() if u.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            raise GoogleError("Google could not be reached. Try again in a minute.")
        sub, email = str(info.get("sub") or ""), str(info.get("email") or "").strip().lower()
        if not sub or not email:
            raise GoogleError("Google did not share an e-mail address.")
        if info.get("email_verified") is not True:
            raise GoogleError("That Google address is not verified.")
        return {"sub": sub, "email": email, "name": str(info.get("name") or "")}
