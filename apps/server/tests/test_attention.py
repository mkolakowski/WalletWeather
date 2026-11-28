"""Needs attention (#396): GET /api/attention lists bills and income due
soon, lines past their date not marked paid, accounts going below zero and
budgets overspent this month; how far ahead it looks is attention_days."""
from datetime import date, timedelta

from conftest import register

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
LINE_KEYS = {"account_id", "account_name", "date", "description", "amount",
             "recurring_id", "transaction_id", "transfer_id"}


def attention(c):
    r = c.get("/api/attention", params={"today": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


def account(c, name="Checking", balance=100.0):
    r = c.post("/api/accounts", json={"name": name, "starting_balance": balance,
                                      "starting_date": TODAY.replace(day=1).isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def bill(c, acc, amount, first, description="Rent"):
    """A monthly bill whose first date is `first`, so nothing earlier counts."""
    r = c.post(f"/api/accounts/{acc}/recurring", json={
        "description": description, "amount": amount, "frequency": "monthly_day",
        "day_of_month": first.day, "anchor_date": first.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def line(c, acc, amount, when, cleared, description="Groceries", category_id=None):
    r = c.post(f"/api/accounts/{acc}/transactions", json={
        "description": description, "amount": amount, "forecast_amount": amount,
        "forecast_date": when.isoformat(), "actual_date": when.isoformat() if cleared else None,
        "is_actual": cleared, "category_id": category_id})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_nothing_needs_attention_at_first(app_started):
    c, _ = register(app_started)
    account(c)
    body = attention(c)
    assert body == {"today": TODAY.isoformat(), "days": 7, "count": 0,
                    "counts": {"due_soon": 0, "past_due": 0, "below_zero": 0, "over_budget": 0},
                    "due_soon": [], "past_due": [], "below_zero": [], "over_budget": []}


def test_a_bill_due_tomorrow_that_takes_the_account_below_zero(app_started):
    c, _ = register(app_started)
    acc = account(c, "Harbor Checking", 100)
    rec = bill(c, acc, -500, TOMORROW)
    body = attention(c)
    [due] = body["due_soon"]
    assert set(due) == LINE_KEYS
    assert (due["account_id"], due["account_name"], due["date"], due["description"], due["amount"],
            due["recurring_id"], due["transaction_id"]) == (
        acc, "Harbor Checking", TOMORROW.isoformat(), "Rent", -500, rec, None)
    [below] = body["below_zero"]
    assert below == {"account_id": acc, "account_name": "Harbor Checking",
                     "date": TOMORROW.isoformat(), "balance": -400, "now": False}
    assert body["counts"] == {"due_soon": 1, "past_due": 0, "below_zero": 1, "over_budget": 0}
    assert body["count"] == 2


def test_how_far_ahead_follows_the_setting(app_started):
    c, _ = register(app_started)
    acc = account(c, balance=5000)
    bill(c, acc, -50, TODAY + timedelta(days=10), "Phone")
    assert attention(c)["due_soon"] == []
    r = c.patch("/api/me/preferences", json={"attention_days": 14})
    assert r.status_code == 200 and r.json()["attention_days"] == 14
    assert c.get("/api/me").json()["attention_days"] == 14
    body = attention(c)
    assert body["days"] == 14
    assert [d["description"] for d in body["due_soon"]] == ["Phone"]
    assert c.patch("/api/me/preferences", json={"attention_days": 3}).status_code == 200
    assert attention(c)["due_soon"] == []


def test_only_three_seven_or_fourteen_days(app_started):
    c, _ = register(app_started)
    assert c.get("/api/me").json()["attention_days"] is None
    for bad in (0, 5, 30, -7):
        r = c.patch("/api/me/preferences", json={"attention_days": bad})
        assert r.status_code == 400, bad
    assert c.get("/api/me").json()["attention_days"] is None


def test_past_due_lists_only_what_isnt_marked_paid(app_started):
    c, _ = register(app_started)
    acc = account(c, balance=1000)
    planned = line(c, acc, -30, TODAY - timedelta(days=5), cleared=False, description="Water bill")
    line(c, acc, -20, TODAY - timedelta(days=3), cleared=True, description="Coffee")
    line(c, acc, -40, TODAY - timedelta(days=45), cleared=False, description="Too old")
    body = attention(c)
    [past] = body["past_due"]
    assert (past["description"], past["date"], past["amount"], past["transaction_id"]) == (
        "Water bill", (TODAY - timedelta(days=5)).isoformat(), -30, planned)
    assert body["due_soon"] == [] and body["below_zero"] == []


def test_an_account_already_below_zero(app_started):
    c, _ = register(app_started)
    acc = account(c, "Card", -25)
    [below] = attention(c)["below_zero"]
    assert below == {"account_id": acc, "account_name": "Card", "date": TODAY.isoformat(),
                     "balance": -25, "now": True}


def test_a_budget_overspent_this_month(app_started):
    c, _ = register(app_started)
    acc = account(c, balance=1000)
    cat = c.post("/api/categories", json={"name": "Eating out", "color": "#3fb950"}).json()["id"]
    other = c.post("/api/categories", json={"name": "Books", "color": "#58a6ff"}).json()["id"]
    assert c.post("/api/budgets", json={"category_id": cat, "amount": 50}).status_code == 200
    assert c.post("/api/budgets", json={"category_id": other, "amount": 500}).status_code == 200
    line(c, acc, -80, TODAY, cleared=True, description="Dinner", category_id=cat)
    line(c, acc, -20, TODAY, cleared=True, description="Novel", category_id=other)
    [over] = attention(c)["over_budget"]
    assert over == {"category_id": cat, "category_name": "Eating out", "category_color": "#3fb950",
                    "budget": 50, "spend": 80, "over_by": 30}


def test_another_persons_accounts_never_show(app_started):
    c, _ = register(app_started)
    other, _ = register(app_started)
    acc = account(other, "Theirs", -10)
    bill(other, acc, -100, TOMORROW)
    body = attention(c)
    assert body["count"] == 0
    assert all(x["account_id"] != acc for kind in ("due_soon", "below_zero") for x in body[kind])


def test_signed_out_is_refused(client):
    assert client.get("/api/attention").status_code == 401
