"""Password reset (#395): an admin's one-time reset link, and resetting your
own password with a two-factor code when an admin has switched that on."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD, register
from test_two_factor import events, fresh_code, wrong_code

NEW_PASSWORD = "a-brand-new-password"


def sign_in(app, email, password):
    return TestClient(app).post("/api/auth/login", json={"email": email, "password": password})


def make_link(admin_client, uid, hours=24):
    r = admin_client.post(f"/api/admin/users/{uid}/reset-link", json={"hours": hours})
    assert r.status_code == 200, r.text
    return r.json()


def turn_on_two_factor(client, email):
    r = client.post("/api/me/two-factor/setup", json={"password": PASSWORD})
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r = client.post("/api/me/two-factor/enable", json={"code": fresh_code(email, secret)})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


@pytest.fixture
def self_reset_on(admin):
    """Self-reset switched on by an admin for the test, and off afterwards
    (it's one setting for the whole instance)."""
    c, _ = admin
    r = c.put("/api/admin/self-reset", json={"enabled": True})
    assert r.status_code == 200, r.text
    yield c
    c.put("/api/admin/self-reset", json={"enabled": False})


@pytest.fixture
def limits():
    from app import main
    saved = (main.LOGIN_MAX_FAILURES, main.LOGIN_WINDOW_MINUTES, main.TRUST_PROXY_HEADERS)
    main.LOGIN_MAX_FAILURES, main.LOGIN_WINDOW_MINUTES, main.TRUST_PROXY_HEADERS = 5, 15, False
    yield main
    main.LOGIN_MAX_FAILURES, main.LOGIN_WINDOW_MINUTES, main.TRUST_PROXY_HEADERS = saved


def _set_link(token_hash_of, **values):
    from app.db import PasswordResetLink, SessionLocal
    db = SessionLocal()
    try:
        db.query(PasswordResetLink).filter_by(token_hash=token_hash_of).update(values)
        db.commit()
    finally:
        db.close()


# ---------- The admin's reset link ----------

def test_a_link_sets_a_new_password_once(app_started, admin):
    ac, au = admin
    uc, user = register(app_started)
    made = make_link(ac, user["id"], hours=24)
    assert set(made) == {"token", "expires_at", "hours", "email"}
    assert made["email"] == user["email"] and made["hours"] == 24
    assert len(made["token"]) >= 40
    expires = datetime.fromisoformat(made["expires_at"].rstrip("Z"))
    assert timedelta(hours=23, minutes=59) < expires - datetime.utcnow() <= timedelta(hours=24)

    anon = TestClient(app_started)
    r = anon.post("/api/auth/reset-link/check", json={"token": made["token"]})
    assert r.status_code == 200, r.text
    assert r.json()["email"] == user["email"] and r.json()["two_factor"] is False

    r = anon.post("/api/auth/reset-link", json={"token": made["token"], "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "email": user["email"]}

    assert sign_in(app_started, user["email"], PASSWORD).status_code == 401
    assert sign_in(app_started, user["email"], NEW_PASSWORD).status_code == 200
    # Spent: neither the check nor a second use works.
    assert anon.post("/api/auth/reset-link/check", json={"token": made["token"]}).status_code == 404
    r = anon.post("/api/auth/reset-link", json={"token": made["token"], "new_password": "another-one-1"})
    assert r.status_code == 404
    assert "expired or was already used" in r.json()["detail"]

    assert ("password_reset", "by link") in events(user["email"])
    assert ("password_reset_link_made", f"user #{user['id']}; 24 h") in events(au["email"])


def test_using_a_link_signs_out_everywhere_and_stops_tokens(app_started, admin):
    ac, _ = admin
    uc, user = register(app_started)
    token = uc.post("/api/tokens", json={"name": "phone", "access": "read"}).json()["token"]
    assert TestClient(app_started).get(
        "/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    made = make_link(ac, user["id"], hours=1)
    r = TestClient(app_started).post("/api/auth/reset-link",
                                     json={"token": made["token"], "new_password": NEW_PASSWORD})
    assert r.status_code == 200
    assert uc.get("/api/me").status_code == 401
    assert TestClient(app_started).get(
        "/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_two_factor_stays_on_after_a_link(app_started, admin):
    ac, _ = admin
    uc, user = register(app_started)
    turn_on_two_factor(uc, user["email"])
    made = make_link(ac, user["id"])
    anon = TestClient(app_started)
    assert anon.post("/api/auth/reset-link/check",
                     json={"token": made["token"]}).json()["two_factor"] is True
    assert anon.post("/api/auth/reset-link",
                     json={"token": made["token"], "new_password": NEW_PASSWORD}).status_code == 200
    r = sign_in(app_started, user["email"], NEW_PASSWORD)
    assert r.status_code == 200 and r.json() == {"two_factor_required": True}


def test_an_expired_link_is_refused(app_started, admin):
    from app.main import _reset_link_hash
    ac, _ = admin
    _, user = register(app_started)
    made = make_link(ac, user["id"], hours=1)
    _set_link(_reset_link_hash(made["token"]), expires_at=datetime.utcnow() - timedelta(seconds=1))
    r = TestClient(app_started).post("/api/auth/reset-link",
                                     json={"token": made["token"], "new_password": NEW_PASSWORD})
    assert r.status_code == 404
    assert sign_in(app_started, user["email"], PASSWORD).status_code == 200


def test_another_password_change_voids_the_link(app_started, admin):
    ac, _ = admin
    uc, user = register(app_started)
    made = make_link(ac, user["id"])
    r = uc.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "changed-myself-1"})
    assert r.status_code == 200, r.text
    r = TestClient(app_started).post("/api/auth/reset-link",
                                     json={"token": made["token"], "new_password": NEW_PASSWORD})
    assert r.status_code == 404
    assert sign_in(app_started, user["email"], "changed-myself-1").status_code == 200


def test_a_new_link_voids_the_older_one(app_started, admin):
    ac, _ = admin
    _, user = register(app_started)
    first = make_link(ac, user["id"])
    second = make_link(ac, user["id"], hours=168)
    anon = TestClient(app_started)
    assert anon.post("/api/auth/reset-link/check", json={"token": first["token"]}).status_code == 404
    assert anon.post("/api/auth/reset-link/check", json={"token": second["token"]}).status_code == 200


def test_a_disabled_user_gets_no_link_and_cant_use_one(app_started, admin):
    ac, _ = admin
    _, user = register(app_started)
    made = make_link(ac, user["id"])
    assert ac.patch(f"/api/admin/users/{user['id']}", json={"disabled": True}).status_code == 200
    r = TestClient(app_started).post("/api/auth/reset-link",
                                     json={"token": made["token"], "new_password": NEW_PASSWORD})
    assert r.status_code == 404
    r = ac.post(f"/api/admin/users/{user['id']}/reset-link", json={"hours": 24})
    assert r.status_code == 409


def test_making_a_link_is_checked(app_started, admin):
    ac, _ = admin
    uc, user = register(app_started)
    r = ac.post(f"/api/admin/users/{user['id']}/reset-link", json={"hours": 5})
    assert r.status_code == 400
    assert ac.post("/api/admin/users/999999999/reset-link", json={"hours": 24}).status_code == 404
    # Not an admin: refused, and nothing is made.
    _, other = register(app_started)
    assert uc.post(f"/api/admin/users/{other['id']}/reset-link", json={"hours": 24}).status_code == 403


def test_wrong_tokens_and_short_passwords_are_refused(app_started, admin):
    ac, _ = admin
    _, user = register(app_started)
    made = make_link(ac, user["id"])
    anon = TestClient(app_started)
    assert anon.post("/api/auth/reset-link/check", json={"token": "not-a-real-token"}).status_code == 404
    assert anon.post("/api/auth/reset-link/check", json={"token": ""}).status_code == 404
    r = anon.post("/api/auth/reset-link", json={"token": made["token"], "new_password": "short"})
    assert r.status_code == 422
    # A refused try doesn't spend the link.
    assert anon.post("/api/auth/reset-link/check", json={"token": made["token"]}).status_code == 200


def test_the_database_keeps_only_the_links_hash(app_started, admin):
    from app.db import PasswordResetLink, SessionLocal
    ac, _ = admin
    _, user = register(app_started)
    made = make_link(ac, user["id"])
    db = SessionLocal()
    try:
        row = db.query(PasswordResetLink).filter_by(user_id=user["id"]).one()
        assert made["token"] not in row.token_hash and len(row.token_hash) == 64
    finally:
        db.close()


# ---------- Resetting your own password with two-factor ----------

def test_self_reset_is_off_by_default(app_started, admin):
    ac, _ = admin
    assert ac.get("/api/admin/self-reset").json()["enabled"] is False
    assert TestClient(app_started).get("/api/auth/config").json()["self_reset_enabled"] is False
    r = TestClient(app_started).post("/api/auth/self-reset",
                                     json={"email": "x@example.test", "code": "123456",
                                           "new_password": NEW_PASSWORD})
    assert r.status_code == 403


def test_self_reset_with_a_code(app_started, self_reset_on):
    uc, user = register(app_started)
    secret, _ = turn_on_two_factor(uc, user["email"])
    assert TestClient(app_started).get("/api/auth/config").json()["self_reset_enabled"] is True
    r = self_reset_on.get("/api/admin/self-reset")
    assert r.json()["enabled"] is True and r.json()["users_able"] >= 1

    r = TestClient(app_started).post("/api/auth/self-reset", json={
        "email": user["email"].upper(), "code": fresh_code(user["email"], secret),
        "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert uc.get("/api/me").status_code == 401
    assert sign_in(app_started, user["email"], PASSWORD).status_code == 401
    r = sign_in(app_started, user["email"], NEW_PASSWORD)
    assert r.json() == {"two_factor_required": True}
    assert ("password_reset", "self, code") in events(user["email"])


def test_self_reset_with_a_recovery_code(app_started, self_reset_on):
    uc, user = register(app_started)
    _, codes = turn_on_two_factor(uc, user["email"])
    r = TestClient(app_started).post("/api/auth/self-reset", json={
        "email": user["email"], "code": codes[0], "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert ("password_reset", "self, recovery code") in events(user["email"])


def test_self_reset_refusals_read_the_same(app_started, self_reset_on):
    uc, user = register(app_started)
    secret, _ = turn_on_two_factor(uc, user["email"])
    _, plain = register(app_started)   # no two-factor
    anon = TestClient(app_started)
    answers = [
        anon.post("/api/auth/self-reset", json={"email": user["email"], "code": wrong_code(secret),
                                                 "new_password": NEW_PASSWORD}),
        anon.post("/api/auth/self-reset", json={"email": plain["email"], "code": "123456",
                                                 "new_password": NEW_PASSWORD}),
        anon.post("/api/auth/self-reset", json={"email": "nobody-here@example.test", "code": "123456",
                                                 "new_password": NEW_PASSWORD}),
    ]
    assert [a.status_code for a in answers] == [401, 401, 401]
    assert len({a.json()["detail"] for a in answers}) == 1
    assert sign_in(app_started, user["email"], PASSWORD).status_code == 200
    assert sign_in(app_started, plain["email"], PASSWORD).status_code == 200


def test_self_reset_is_under_the_sign_in_limits(app_started, self_reset_on, limits):
    uc, user = register(app_started)
    secret, _ = turn_on_two_factor(uc, user["email"])
    anon = TestClient(app_started)
    for _ in range(5):
        r = anon.post("/api/auth/self-reset", json={"email": user["email"], "code": wrong_code(secret),
                                                     "new_password": NEW_PASSWORD})
        assert r.status_code == 401
    # Blocked now, a right code too.
    r = anon.post("/api/auth/self-reset", json={"email": user["email"],
                                                 "code": fresh_code(user["email"], secret),
                                                 "new_password": NEW_PASSWORD})
    assert r.status_code == 429
    assert sign_in(app_started, user["email"], PASSWORD).status_code == 429


def test_switching_self_reset_is_audited_and_admin_only(app_started, admin):
    ac, au = admin
    uc, _ = register(app_started)
    assert uc.put("/api/admin/self-reset", json={"enabled": True}).status_code == 403
    try:
        assert ac.put("/api/admin/self-reset", json={"enabled": True}).json()["enabled"] is True
    finally:
        assert ac.put("/api/admin/self-reset", json={"enabled": False}).json()["enabled"] is False
    got = events(au["email"])
    assert ("self_reset_setting_changed", "on") in got and ("self_reset_setting_changed", "off") in got
