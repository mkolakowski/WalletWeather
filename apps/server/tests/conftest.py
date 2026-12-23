"""Shared test setup: a real app against a throwaway PostgreSQL database.

The app reads its settings from the environment when it's imported, so they
are set here first. TEST_DATABASE_URL is required on purpose, and the tests
never fall back to DATABASE_URL: they create users, and must not be pointed
at a database with real data in it by accident.

Run them with `docker compose -f docker-compose.test.yml run --rm tests`
from the repo root (see README "Tests").
"""
import base64
import hashlib
import os
import secrets
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path

import pytest

_test_db = os.environ.get("TEST_DATABASE_URL")
if not _test_db:
    pytest.exit(
        "Set TEST_DATABASE_URL to a throwaway PostgreSQL database, or run "
        "`docker compose -f docker-compose.test.yml run --rm tests` from the "
        "repo root.",
        returncode=2,
    )

os.environ["DATABASE_URL"] = _test_db
# The same test database gets the same key on every run (#147): rows an earlier
# run left behind, until `docker compose -f docker-compose.test.yml down`,
# still decrypt. A random key per run made the system backup, which reads
# every user, fail on them.
os.environ.setdefault("ENCRYPTION_KEY", base64.urlsafe_b64encode(
    hashlib.sha256(("walletweather-tests " + _test_db).encode()).digest()).decode())
os.environ.setdefault("SESSION_SECRET", secrets.token_urlsafe(48))
os.environ.setdefault("BACKUP_DIR", tempfile.mkdtemp(prefix="ww-test-backups-"))
# System backups are sealed with this (#193); tests that need it unset patch
# app.main.BACKUP_PASSPHRASE.
os.environ.setdefault("BACKUP_PASSPHRASE", "test-system-backup-passphrase")
os.environ["DEMO_MODE"] = "false"
os.environ["ALLOW_REGISTRATION"] = "true"
os.environ["ALLOWED_EMAILS"] = ""
os.environ["ADMIN_EMAILS"] = ""
os.environ["REGISTRATION_CODE"] = ""
# Every test registers and signs in from one address ("testclient"), so the
# limits that count per address are lifted; test_security_fixes.py puts
# them back for its own tests.
os.environ["REGISTRATIONS_PER_HOUR"] = "1000000"
os.environ["LOGIN_MAX_FAILURES_PER_ADDRESS"] = "1000000"

# Make `import app` work however pytest is started.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

import bcrypt  # noqa: E402

# Passwords are hashed at bcrypt's lowest cost in tests (#273): the app's
# cost 12 is about a quarter of a second per hash, and nearly every test
# registers and signs people in, so it was half of the whole run. The app's
# own hash_password keeps asking for 12; a stored hash carries its cost, so
# checking one is unchanged. `real_bcrypt_cost` puts the real cost back for
# a test that checks it.
_real_gensalt = bcrypt.gensalt
TEST_BCRYPT_ROUNDS = 4


def _test_gensalt(rounds: int = 12, prefix: bytes = b"2b") -> bytes:
    return _real_gensalt(TEST_BCRYPT_ROUNDS, prefix)


bcrypt.gensalt = _test_gensalt


@pytest.fixture
def real_bcrypt_cost(monkeypatch):
    monkeypatch.setattr(bcrypt, "gensalt", _real_gensalt)


@pytest.fixture(scope="session")
def app_started():
    """Run the app's startup (database setup) once for the whole run.

    Without its background loops (#399): the mail scheduler woke every minute
    and checked whatever mailbox was due in the shared test database, so a
    tick that landed mid-test changed what that test saw. Tests call the
    loops' work (run_due_mail_checks, run_due_bank_syncs, ...) themselves.
    """
    from app import main
    loops = ("_backup_scheduler_loop", "_bank_scheduler_loop",
             "_mail_scheduler_loop", "_demo_reset_scheduler_loop")
    saved = {name: getattr(main, name) for name in loops}
    for name in loops:
        setattr(main, name, lambda: None)
    try:
        with TestClient(app):
            yield app
    finally:
        for name, loop in saved.items():
            setattr(main, name, loop)


@pytest.fixture
def client(app_started):
    """A fresh client per test, so session cookies don't leak between tests.

    Not used as a context manager: that would run the app's startup (and its
    background threads) again for every test.
    """
    return TestClient(app_started)


def unique_email() -> str:
    return f"test-{uuid.uuid4().hex[:12]}@example.test"


PASSWORD = "correct-horse-battery"


def register(app):
    """A new signed-in user with their own client (their own cookies):
    (client, {"email", "id"}). Files whose tests need another shape (a
    different return value, extra setup such as bank or mail access) keep
    their own."""
    c = TestClient(app)
    email = unique_email()
    r = c.post("/api/auth/register", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c, {"email": email, "id": r.json()["id"]}


def make_account(c, name="Checking", balance=100.0):
    """An account starting today; returns its id."""
    r = c.post("/api/accounts", json={
        "name": name, "starting_balance": balance,
        "starting_date": date.today().isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.fixture
def admin(app_started):
    """A signed-in admin: (client, {"email", "id"}). ADMIN_EMAILS is read at
    start-up, so the address is added for the test and taken out again."""
    from app import main
    c, u = register(app_started)
    main.ADMIN_EMAILS.add(u["email"])
    yield c, u
    main.ADMIN_EMAILS.discard(u["email"])


@pytest.fixture
def registered(client):
    """A new user registered through the API; the client is signed in as them."""
    email, password = unique_email(), "correct-horse-battery"
    r = client.post("/api/auth/register",
                    json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"email": email, "password": password, "id": r.json()["id"]}


def share_account(owner_client, account_id, level, invitee_client=None, email=None,
                  password="correct-horse-battery"):
    """Share an account the way the app does: the owner invites an address
    and that person accepts. Pass the invitee's signed-in client, or their
    email (and password) to sign in as them here."""
    if invitee_client is None:
        invitee_client = TestClient(owner_client.app)
        r = invitee_client.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
    email = email or invitee_client.get("/api/me").json()["email"]
    r = owner_client.post("/api/invitations",
                          json={"account_id": account_id, "email": email, "level": level})
    assert r.status_code == 200, r.text
    r = invitee_client.post(f"/api/invitations/{r.json()['id']}/accept")
    assert r.status_code == 200, r.text
    return invitee_client


@pytest.fixture(autouse=True)
def no_real_bank_providers(monkeypatch):
    """No test reaches the real Teller or Plaid (#276). Connections and keys
    from earlier tests stay in the shared database, so a daily sync run by a
    later test without a stand-in would otherwise go out to the network
    (where DNS can hang past httpx's timeout). Fixtures that bring a stand-in
    replace this transport for their test."""
    import httpx
    from app import plaid, teller

    def refuse(request):
        raise httpx.ConnectError("no network in tests", request=request)
    monkeypatch.setattr(teller, "_transport", httpx.MockTransport(refuse))
    monkeypatch.setattr(plaid, "_transport", httpx.MockTransport(refuse))
