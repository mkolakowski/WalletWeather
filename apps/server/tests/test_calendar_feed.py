"""Calendar links (#397): a secret .ics link for a person's bills and income,
each set up with its accounts, amounts or not, how far ahead, and whether
paid dates stay."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from conftest import register

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)


def account(c, name="Checking"):
    r = c.post("/api/accounts", json={"name": name, "starting_balance": 1000,
                                      "starting_date": TODAY.replace(day=1).isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def bill(c, acc, amount, first, description="Rent"):
    r = c.post(f"/api/accounts/{acc}/recurring", json={
        "description": description, "amount": amount, "frequency": "monthly_day",
        "day_of_month": first.day, "anchor_date": first.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def make(c, accounts, **kw):
    r = c.post("/api/calendar-feeds", json={"name": "Phone", "account_ids": accounts, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def feed(app, token):
    return TestClient(app).get(f"/calendar/{token}.ics")


def events(text):
    """[(DTSTART, SUMMARY, DESCRIPTION)] from an .ics body, folds undone."""
    unfolded = text.replace("\r\n ", "")
    out, cur = [], {}
    for line in unfolded.split("\r\n"):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            out.append((cur["DTSTART;VALUE=DATE"], cur["SUMMARY"], cur["DESCRIPTION"]))
        elif ":" in line:
            k, v = line.split(":", 1)
            cur[k] = v
    return out


def test_a_link_carries_its_accounts_bills_without_amounts(app_started):
    c, _ = register(app_started)
    acc, other = account(c, "Harbor Checking"), account(c, "Savings")
    bill(c, acc, -1450, TOMORROW)
    bill(c, other, -20, TOMORROW, "Not this one")
    made = make(c, [acc])
    assert set(made) == {"id", "name", "account_ids", "show_amounts", "days_ahead", "keep_paid",
                         "created_at", "last_used_at", "token"}
    assert (made["account_ids"], made["show_amounts"], made["days_ahead"], made["keep_paid"]) == ([acc], False, 90, True)
    listed = c.get("/api/calendar-feeds").json()
    assert [f["id"] for f in listed] == [made["id"]] and "token" not in listed[0]

    r = feed(app_started, made["token"])
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.text.startswith("BEGIN:VCALENDAR\r\n") and r.text.endswith("END:VCALENDAR\r\n")
    got = events(r.text)
    # Monthly, so it falls again within the 90 days; only this account's.
    assert got[0] == (f"{TOMORROW:%Y%m%d}", "Rent", "Harbor Checking")
    assert {s for _, s, _ in got} == {"Rent"} and 2 <= len(got) <= 4
    assert "$" not in r.text
    assert c.get("/api/calendar-feeds").json()[0]["last_used_at"] is not None


def test_amounts_when_the_link_asks(app_started):
    c, _ = register(app_started)
    acc = account(c)
    bill(c, acc, -1450, TOMORROW, "Rent; flat, 2B")
    bill(c, acc, 2100, TOMORROW, "Paycheck")
    got = events(feed(app_started, make(c, [acc], show_amounts=True)["token"]).text)
    first = sorted(s for d, s, _ in got if d == f"{TOMORROW:%Y%m%d}")
    assert first == ["Paycheck · +$2\\,100.00", "Rent\\; flat\\, 2B · $1\\,450.00"]


def test_paid_dates_stay_marked_or_drop_as_the_link_says(app_started):
    c, _ = register(app_started)
    acc = account(c)
    rec = bill(c, acc, -60, TOMORROW, "Phone")
    r = c.post(f"/api/accounts/{acc}/transactions", json={
        "description": "Phone", "amount": -60, "forecast_amount": -60, "recurring_id": rec,
        "forecast_date": TOMORROW.isoformat(), "actual_date": TODAY.isoformat(), "is_actual": True})
    assert r.status_code == 200, r.text
    kept = events(feed(app_started, make(c, [acc], keep_paid=True)["token"]).text)
    assert (f"{TOMORROW:%Y%m%d}", "✓ Paid · Phone", "Checking") in kept
    dropped = events(feed(app_started, make(c, [acc], keep_paid=False)["token"]).text)
    assert all(d != f"{TOMORROW:%Y%m%d}" for d, _, _ in dropped)


def test_how_far_ahead(app_started):
    c, _ = register(app_started)
    acc = account(c)
    first = TODAY + timedelta(days=60)
    bill(c, acc, -10, first, "Far off")
    near = events(feed(app_started, make(c, [acc], days_ahead=30)["token"]).text)
    far = events(feed(app_started, make(c, [acc], days_ahead=90)["token"]).text)
    assert near == []
    assert far[0] == (f"{first:%Y%m%d}", "Far off", "Checking")


def test_long_lines_are_folded(app_started):
    c, _ = register(app_started)
    acc = account(c)
    bill(c, acc, -5, TOMORROW, "A very long bill name " * 8)
    text = feed(app_started, make(c, [acc])["token"]).text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    long_name = "A very long bill name " * 8
    assert events(text)[0][1] in (long_name, long_name.strip())   # unfolded, it's whole again


def test_revoked_and_wrong_links_are_404(app_started):
    c, _ = register(app_started)
    acc = account(c)
    made = make(c, [acc])
    assert feed(app_started, "not-a-real-token").status_code == 404
    assert c.delete(f"/api/calendar-feeds/{made['id']}").status_code == 200
    assert feed(app_started, made["token"]).status_code == 404
    assert c.delete(f"/api/calendar-feeds/{made['id']}").status_code == 404


def test_a_password_reset_stops_every_link(app_started, admin):
    ac, _ = admin
    c, user = register(app_started)
    made = make(c, [account(c)])
    r = ac.patch(f"/api/admin/users/{user['id']}", json={"new_password": "an-admin-reset-1"})
    assert r.status_code == 200, r.text
    assert feed(app_started, made["token"]).status_code == 404


def test_making_a_link_is_checked(app_started):
    c, _ = register(app_started)
    other, _ = register(app_started)
    acc = account(c)
    theirs = account(other, "Theirs")
    r = c.post("/api/calendar-feeds", json={"name": "x", "account_ids": [acc], "days_ahead": 45})
    assert r.status_code == 400
    r = c.post("/api/calendar-feeds", json={"name": "x", "account_ids": [theirs]})
    assert r.status_code == 404
    r = c.post("/api/calendar-feeds", json={"name": "x", "account_ids": []})
    assert r.status_code == 422
    assert c.get("/api/calendar-feeds").json() == []
    # Someone else can't revoke yours.
    made = make(c, [acc])
    assert other.delete(f"/api/calendar-feeds/{made['id']}").status_code == 404


def test_signed_out_is_refused(client):
    assert client.get("/api/calendar-feeds").status_code == 401
    assert client.post("/api/calendar-feeds", json={"name": "x", "account_ids": [1]}).status_code == 401
