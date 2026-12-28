"""Who's asking on the page's public address (nav.natro.ge). Cloudflare Access stands in front of it: it signs people in
and lets through only those on its list, and says who each one is in a signed token. This checks the token, so nothing
gets in that didn't come through there, whatever happens to Cloudflare's settings.
https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorizing-access/
"""
import os

import jwt

HEADER = "cf-access-jwt-assertion"
PORT = 8094


class Access:
    """team: "<name>.cloudflareaccess.com". audience: the application's AUD tag. key_for: for tests, a token's key."""

    def __init__(self, team, audience, key_for=None):
        self.issuer, self.audience = f"https://{team}", audience
        # Cloudflare turns away Python's own User-Agent. Its keys change every few weeks, so they're asked for again.
        self.key_for = key_for or jwt.PyJWKClient(f"{self.issuer}/cdn-cgi/access/certs", lifespan=3600, timeout=10,
                                                  headers={"User-Agent": "natro-navigation"}).get_signing_key_from_jwt

    @classmethod
    def from_env(cls):
        """None with nothing set: no public address."""
        team, audience = (os.environ.get(f"NATRO_NAVIGATION_ACCESS_{name}", "").strip() for name in ("TEAM", "AUD"))
        if bool(team) != bool(audience):
            raise SystemExit("Set both NATRO_NAVIGATION_ACCESS_TEAM and NATRO_NAVIGATION_ACCESS_AUD, or neither.")
        return cls(team, audience) if team else None

    def login(self, token):
        """The email of whoever this token was made for, or None if it isn't a good one."""
        try:
            said = jwt.decode(token or "", self.key_for(token or "").key, algorithms=["RS256"], audience=self.audience,
                              issuer=self.issuer, options={"require": ["exp", "iat", "aud", "iss"]})
        except jwt.PyJWTError:
            return None
        email = said.get("email")
        return email.strip().lower() or None if isinstance(email, str) else None
