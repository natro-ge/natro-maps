"""The public address: nothing without Cloudflare Access's word, whatever else a request says."""
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from test_web import client

from natro_maps.access import HEADER, Access
from natro_maps.history import History

KEY, OTHER = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
TEAM = "team.cloudflareaccess.com"
ACCESS = Access(TEAM, "aud-1", key_for=lambda token: jwt.get_unverified_header(token) and SimpleNamespace(key=KEY.public_key()))


def token(key=KEY, algorithm="RS256", **changed):
    said = {"email": "Boss@example.com", "aud": ["aud-1"], "iss": f"https://{TEAM}", "iat": time.time() - 5,
            "exp": time.time() + 60} | changed
    return jwt.encode({name: value for name, value in said.items() if value is not None}, key, algorithm=algorithm)


def test_a_good_one():
    assert ACCESS.login(token()) == "boss@example.com"


@pytest.mark.parametrize("bad", [
    None, "", "nonsense", "a.b.c", token(OTHER), token(aud=["aud-2"]), token(iss="https://other.cloudflareaccess.com"),
    token(exp=time.time() - 60), token(exp=None), token(email=None), token(email=""), token(email=["boss@example.com"]),
    token("k" * 32, "HS256"), jwt.encode({"email": "boss@example.com", "aud": "aud-1", "iss": f"https://{TEAM}"}, None, "none")])
def test_not_a_good_one(bad):
    assert ACCESS.login(bad) is None


@pytest.mark.parametrize("path", ["/", "/main.js", "/api/setup", "/api/places?q=vake", "/api/drives", "/api/commutes"])
def test_nothing_without_signing_in(path, tmp_path):
    app = client(access=ACCESS, owners={"boss@example.com"}, history=History(None, None, tmp_path / "drives.db"))
    assert app.get(path).status_code == 403
    # What the page on Tailscale goes by is anyone's to write here.
    assert app.get(path, headers={"Tailscale-User-Login": "boss@example.com"}).status_code == 403
    assert app.post("/api/owntracks", json={"_type": "location", "tst": 1, "lat": 41.7, "lon": 44.8}).status_code == 403


def test_each_is_who_access_says(tmp_path):
    app = client(access=ACCESS, owners={"boss@example.com"}, history=History(None, None, tmp_path / "drives.db"),
                 owntracks="https://phone.example")
    boss, friend = {HEADER: token()}, {HEADER: token(email="friend@example.com"), "Tailscale-User-Login": "boss@example.com"}
    assert app.get("/", headers=boss).status_code == 200
    assert app.get("/api/setup", headers=boss).json()["owntracks"] == "https://phone.example"
    assert app.post("/api/drives", json={"on": True}, headers=boss).json()["on"]
    assert not app.get("/api/drives", headers=friend).json()["on"]
    # The owner is one person, on this address and on the other.
    assert client(history=History(None, None, tmp_path / "drives.db")).get("/api/drives").json()["on"]


def test_both_settings_or_neither(monkeypatch):
    for name in ("TEAM", "AUD"):
        monkeypatch.delenv(f"NATRO_MAPS_ACCESS_{name}", raising=False)
    assert Access.from_env() is None
    monkeypatch.setenv("NATRO_MAPS_ACCESS_TEAM", TEAM)
    with pytest.raises(SystemExit):
        Access.from_env()


def test_anyone_may_read_the_privacy_page():
    app = client(access=ACCESS)
    page = app.get("/privacy")
    assert page.status_code == 200 and "contact@natro.ge" in page.text and "content-security-policy" in page.headers
    assert all(app.get(path).status_code == 403 for path in ("/privacy.html", "/privacy/", "/privacy/../api/setup", "//privacy"))
