"""Split lines (split-transactions plan, phase 1, #400).

A transaction (or a bill or income) can carry split lines: each has a
category, an amount, a note and its own tags. A split transaction has no
category of its own; its lines add up to its amount exactly, there are two or
more, and none is zero. The transaction's own tags cover the whole amount, a
line's tags only that line's. A split bill paid at another amount gets its
lines scaled (each keeps its share, rounded to the cent, the odd cent on the
largest line: planned -60 and -40, paid -110 gives -66 and -44). A transfer
leg can't be split.

Decided 2026-11-28 in docs/dev/decisions/split-transactions.md.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import jscore
from app import splits as splitting
from conftest import make_account, register, share_account

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)


# ---------- helpers ----------

def make_category(c, name):
    r = c.post("/api/categories", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def make_tag(c, name):
    r = c.post("/api/tags", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def ln(category_id, amount, note=None, tag_ids=()):
    return {"category_id": category_id, "amount": amount, "note": note, "tag_ids": list(tag_ids)}


def post_line(c, acc, amount=-100.0, description="Shop", splits=None, **extra):
    """A paid line today; `splits` as given (None leaves the key out)."""
    body = {"description": description, "amount": amount, "forecast_amount": amount, "is_actual": True,
            "forecast_date": TODAY.isoformat(), "actual_date": TODAY.isoformat(), **extra}
    if splits is not None:
        body["splits"] = splits
    return c.post(f"/api/accounts/{acc}/transactions", json=body)


def new_line(c, acc, **kw):
    r = post_line(c, acc, **kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def get_line(c, acc, tid):
    return next(t for t in c.get(f"/api/accounts/{acc}/transactions").json() if t["id"] == tid)


def put_line(c, tid, current, **changes):
    """PATCH the line as the web app does: the whole line again, with changes."""
    body = {"description": current["description"], "amount": current["amount"],
            "forecast_date": current["forecast_date"], "actual_date": current["actual_date"],
            "forecast_amount": current["forecast_amount"], "is_actual": current["is_actual"],
            "category_id": current["category_id"], "notes": current["notes"]}
    body.update(changes)
    return c.patch(f"/api/transactions/{tid}", json=body)


def amounts(lines):
    return [x["amount"] for x in lines]


def names(tags):
    return sorted(t["name"] for t in tags)


def weekly_bill(c, acc, splits=None, amount=-100.0, **extra):
    body = {"description": "Groceries and home", "amount": amount, "frequency": "weekly",
            "anchor_date": TOMORROW.isoformat(), **extra}
    if splits is not None:
        body["splits"] = splits
    return c.post(f"/api/accounts/{acc}/recurring", json=body)


def new_bill(c, acc, **kw):
    r = weekly_bill(c, acc, **kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def bill_row(c, acc, rec_id):
    """The bill as /api/recurring lists it (the per-account list leaves out its lines)."""
    items = c.get("/api/recurring", params={"today": TODAY.isoformat()}).json()["items"]
    return next(r for r in items if r["id"] == rec_id)


def forecast_rows(c, acc, days=14):
    r = c.get(f"/api/accounts/{acc}/forecast", params={
        "start": TODAY.isoformat(), "end": (TODAY + timedelta(days=days)).isoformat(),
        "today": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()["rows"]


@pytest.fixture
def shop(app_started):
    """A user with Checking, three categories and three tags."""
    c, uid = register(app_started)
    acc = make_account(c, balance=1000.0)
    cats = {n: make_category(c, f"Zq {n}") for n in ("food", "home", "fun")}
    tags = {n: make_tag(c, f"Zq {n}") for n in ("trip", "gift", "kids")}
    return {"c": c, "uid": uid, "acc": acc, "cat": cats, "tag": tags}


@pytest.fixture
def split_line(shop):
    """A -100 line split into food -60 (note "veg", tag gift) and home -40,
    with the tag trip on the whole line."""
    s = shop
    tid = new_line(s["c"], s["acc"], tag_ids=[s["tag"]["trip"]], splits=[
        ln(s["cat"]["food"], -60.0, "veg", [s["tag"]["gift"]]),
        ln(s["cat"]["home"], -40.0)])
    return {**s, "tid": tid}


# ---------- happy paths ----------

def test_a_split_line_lists_its_lines_in_order_with_no_category(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    assert t["category_id"] is None and t["category_name"] is None
    assert t["amount"] == -100.0
    assert names(t["tags"]) == ["Zq trip"]
    first, second = t["splits"]
    assert (first["category_id"], first["category_name"], first["amount"], first["note"]) == \
        (s["cat"]["food"], "Zq food", -60.0, "veg")
    assert {"id", "name", "color"} <= set(first["tags"][0])
    assert names(first["tags"]) == ["Zq gift"]
    assert (second["category_id"], second["category_name"], second["amount"], second["note"], second["tags"]) == \
        (s["cat"]["home"], "Zq home", -40.0, None, [])
    assert {"category_color"} <= set(first)


def test_a_line_that_isnt_split_has_an_empty_list(shop):
    tid = new_line(shop["c"], shop["acc"], category_id=shop["cat"]["food"])
    t = get_line(shop["c"], shop["acc"], tid)
    assert t["splits"] == [] and t["category_id"] == shop["cat"]["food"]


def test_a_split_that_names_a_category_on_the_line_clears_it(shop):
    """The line's own category is dropped once it has lines."""
    s = shop
    tid = new_line(s["c"], s["acc"], category_id=s["cat"]["fun"], splits=[
        ln(s["cat"]["food"], -60.0), ln(s["cat"]["home"], -40.0)])
    assert get_line(s["c"], s["acc"], tid)["category_id"] is None


def test_patch_replaces_the_lines(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    r = put_line(s["c"], s["tid"], t, tag_ids=[s["tag"]["trip"]], splits=[
        ln(s["cat"]["fun"], -70.0, "game", [s["tag"]["kids"]]),
        ln(s["cat"]["food"], -30.0)])
    assert r.status_code == 200, r.text
    got = get_line(s["c"], s["acc"], s["tid"])
    assert [x["category_id"] for x in got["splits"]] == [s["cat"]["fun"], s["cat"]["food"]]
    assert amounts(got["splits"]) == [-70.0, -30.0]
    assert got["splits"][0]["note"] == "game" and names(got["splits"][0]["tags"]) == ["Zq kids"]
    assert got["splits"][1]["tags"] == []
    assert got["category_id"] is None


def test_an_empty_list_un_splits_and_keeps_the_category_sent(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    r = put_line(s["c"], s["tid"], t, category_id=s["cat"]["fun"], splits=[])
    assert r.status_code == 200, r.text
    got = get_line(s["c"], s["acc"], s["tid"])
    assert got["splits"] == []
    assert got["category_id"] == s["cat"]["fun"]
    assert got["amount"] == -100.0


def test_leaving_splits_out_keeps_it_split_and_scales_to_a_new_amount(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    # A client that doesn't know about splits sends a category too.
    r = put_line(s["c"], s["tid"], t, amount=-110.0, forecast_amount=-110.0, category_id=s["cat"]["fun"])
    assert r.status_code == 200, r.text
    got = get_line(s["c"], s["acc"], s["tid"])
    assert got["amount"] == -110.0
    assert got["category_id"] is None
    assert amounts(got["splits"]) == [-66.0, -44.0]
    # The lines keep their categories, notes and tags.
    assert [x["category_id"] for x in got["splits"]] == [s["cat"]["food"], s["cat"]["home"]]
    assert got["splits"][0]["note"] == "veg" and names(got["splits"][0]["tags"]) == ["Zq gift"]


def test_leaving_splits_out_with_the_same_amount_changes_nothing(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    r = put_line(s["c"], s["tid"], t, description="Renamed")
    assert r.status_code == 200, r.text
    got = get_line(s["c"], s["acc"], s["tid"])
    assert amounts(got["splits"]) == [-60.0, -40.0] and got["description"] == "Renamed"


def test_three_lines_in_one_category_are_allowed(shop):
    s = shop
    tid = new_line(s["c"], s["acc"], amount=-30.0, splits=[
        ln(s["cat"]["food"], -10.0), ln(s["cat"]["food"], -10.0), ln(None, -10.0)])
    got = get_line(s["c"], s["acc"], tid)
    assert amounts(got["splits"]) == [-10.0, -10.0, -10.0]
    assert got["splits"][2]["category_id"] is None and got["splits"][2]["category_name"] is None


# ---------- errors ----------

def test_lines_that_dont_add_up_are_refused(shop):
    s = shop
    r = post_line(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -60.0), ln(s["cat"]["home"], -30.0)])
    assert r.status_code == 400 and "add up" in r.text
    # Nothing was saved.
    assert s["c"].get(f"/api/accounts/{s['acc']}/transactions").json() == []


def test_one_line_is_not_a_split(shop):
    s = shop
    r = post_line(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -100.0)])
    assert r.status_code == 400 and "two or more" in r.text


def test_a_zero_line_is_refused(shop):
    s = shop
    r = post_line(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -100.0), ln(s["cat"]["home"], 0)])
    assert r.status_code == 400 and "zero" in r.text


def test_a_patch_that_doesnt_add_up_leaves_the_lines_as_they_were(split_line):
    s = split_line
    t = get_line(s["c"], s["acc"], s["tid"])
    r = put_line(s["c"], s["tid"], t, splits=[ln(s["cat"]["fun"], -50.0), ln(s["cat"]["food"], -40.0)])
    assert r.status_code == 400
    assert amounts(get_line(s["c"], s["acc"], s["tid"])["splits"]) == [-60.0, -40.0]


def test_another_persons_category_or_tag_is_not_found(app_started, shop):
    s = shop
    other, _ = register(app_started)
    foreign_cat = make_category(other, "Theirs")
    foreign_tag = make_tag(other, "Theirs")
    r = post_line(s["c"], s["acc"], splits=[ln(foreign_cat, -60.0), ln(s["cat"]["home"], -40.0)])
    assert r.status_code == 404
    r = post_line(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -60.0, tag_ids=[foreign_tag]),
                                            ln(s["cat"]["home"], -40.0)])
    assert r.status_code == 404
    assert s["c"].get(f"/api/accounts/{s['acc']}/transactions").json() == []


def test_a_transfer_leg_cant_be_split(shop):
    s = shop
    c = s["c"]
    savings = make_account(c, "Savings", 500.0)
    r = c.post("/api/transfers", json={"from_account_id": s["acc"], "to_account_id": savings,
                                       "amount": 100.0, "transfer_date": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    leg = next(t for t in c.get(f"/api/accounts/{s['acc']}/transactions").json() if t["amount"] == -100.0)
    r = put_line(c, leg["id"], leg, splits=[ln(s["cat"]["food"], -60.0), ln(s["cat"]["home"], -40.0)])
    assert r.status_code == 400 and "transfer" in r.text.lower()
    assert get_line(c, s["acc"], leg["id"])["splits"] == []


def test_a_read_only_share_cant_split_a_line(app_started, split_line):
    s = split_line
    viewer, _ = register(app_started)
    share_account(s["c"], s["acc"], "read", viewer)
    t = get_line(viewer, s["acc"], s["tid"])
    assert amounts(t["splits"]) == [-60.0, -40.0]          # they can see the lines
    # As everywhere, an account without edit access answers 404, not 403.
    r = put_line(viewer, s["tid"], t, splits=[])
    assert r.status_code == 404
    assert amounts(get_line(s["c"], s["acc"], s["tid"])["splits"]) == [-60.0, -40.0]


def test_a_line_in_an_account_you_cant_see_is_not_found(app_started, split_line):
    s = split_line
    stranger, _ = register(app_started)
    t = get_line(s["c"], s["acc"], s["tid"])
    r = put_line(stranger, s["tid"], t, splits=[])
    assert r.status_code == 404
    assert stranger.get(f"/api/accounts/{s['acc']}/transactions").status_code == 404


def test_an_editor_can_keep_the_owners_categories_when_they_change_a_note(app_started, split_line):
    """On a shared account the categories are the owner's: an editor may
    resave lines that already carry them, but not name another of theirs."""
    s = split_line
    editor, _ = register(app_started)
    share_account(s["c"], s["acc"], "edit", editor)
    t = get_line(editor, s["acc"], s["tid"])
    same = [ln(x["category_id"], x["amount"], "edited", [tg["id"] for tg in x["tags"]]) for x in t["splits"]]
    r = put_line(editor, s["tid"], t, splits=same)       # the line's own tags are left as they are
    assert r.status_code == 200, r.text
    assert [x["note"] for x in get_line(s["c"], s["acc"], s["tid"])["splits"]] == ["edited", "edited"]
    r = put_line(editor, s["tid"], t, splits=[ln(s["cat"]["fun"], -60.0), ln(s["cat"]["home"], -40.0)])
    assert r.status_code == 404


# ---------- bills and income ----------

@pytest.fixture
def split_bill(shop):
    """A weekly -100 bill from tomorrow: food -60 (tag gift), home -40."""
    s = shop
    rec = new_bill(s["c"], s["acc"], splits=[
        ln(s["cat"]["food"], -60.0, "veg", [s["tag"]["gift"]]), ln(s["cat"]["home"], -40.0)])
    return {**s, "rec": rec}


def test_a_bill_with_lines_shows_them_and_no_category(split_bill):
    s = split_bill
    row = bill_row(s["c"], s["acc"], s["rec"])
    assert row["category_id"] is None
    assert amounts(row["splits"]) == [-60.0, -40.0]
    assert row["splits"][0]["category_name"] == "Zq food" and names(row["splits"][0]["tags"]) == ["Zq gift"]


def test_the_accounts_own_bill_list_carries_the_lines_too(split_bill):
    """GET /api/accounts/{id}/recurring, as well as /api/recurring."""
    s = split_bill
    r = s["c"].get(f"/api/accounts/{s['acc']}/recurring")
    assert r.status_code == 200, r.text
    row = next(x for x in r.json() if x["id"] == s["rec"])
    assert amounts(row["splits"]) == [-60.0, -40.0]
    assert row["category_id"] is None
    plain = new_bill(s["c"], s["acc"], category_id=s["cat"]["fun"])
    rows = s["c"].get(f"/api/accounts/{s['acc']}/recurring").json()
    assert next(x for x in rows if x["id"] == plain)["splits"] == []


def test_a_bill_without_lines_has_no_splits_key_or_an_empty_one(shop):
    rec = new_bill(shop["c"], shop["acc"], category_id=shop["cat"]["food"])
    assert not bill_row(shop["c"], shop["acc"], rec).get("splits")


def test_a_bills_lines_must_add_up_too(shop):
    s = shop
    r = weekly_bill(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -60.0), ln(s["cat"]["home"], -30.0)])
    assert r.status_code == 400
    r = weekly_bill(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -100.0)])
    assert r.status_code == 400
    assert s["c"].get(f"/api/accounts/{s['acc']}/recurring").json() == []


def test_the_forecast_carries_a_split_bills_lines_on_each_date(split_bill):
    s = split_bill
    rows = [r for r in forecast_rows(s["c"], s["acc"]) if r.get("recurring_id") == s["rec"]]
    assert len(rows) == 2                                    # tomorrow and a week on
    for r in rows:
        assert r["forecast_amount"] == -100.0
        assert amounts(r["splits"]) == [-60.0, -40.0]
        assert r["splits"][0]["category_name"] == "Zq food"
        assert names(r["splits"][0]["tags"]) == ["Zq gift"]
        assert r["category_id"] is None


def test_rows_that_arent_split_have_no_splits_key(shop):
    s = shop
    new_line(s["c"], s["acc"], category_id=s["cat"]["food"])
    rows = forecast_rows(s["c"], s["acc"])
    assert rows and all("splits" not in r for r in rows)


def test_patching_a_bill_replaces_unsplits_and_rescales(split_bill):
    s = split_bill
    c, acc, rec = s["c"], s["acc"], s["rec"]
    base = {"description": "Groceries and home", "frequency": "weekly", "anchor_date": TOMORROW.isoformat()}
    # Replace the lines.
    r = c.patch(f"/api/recurring/{rec}", json={**base, "amount": -100.0, "splits": [
        ln(s["cat"]["fun"], -25.0), ln(s["cat"]["food"], -75.0)]})
    assert r.status_code == 200, r.text
    assert [x["category_id"] for x in bill_row(c, acc, rec)["splits"]] == [s["cat"]["fun"], s["cat"]["food"]]
    # Left out with a new amount: scaled, still no category.
    r = c.patch(f"/api/recurring/{rec}", json={**base, "amount": -200.0, "category_id": s["cat"]["home"]})
    assert r.status_code == 200, r.text
    row = bill_row(c, acc, rec)
    assert amounts(row["splits"]) == [-50.0, -150.0] and row["category_id"] is None
    # An empty list un-splits and keeps the category sent.
    r = c.patch(f"/api/recurring/{rec}", json={**base, "amount": -200.0, "category_id": s["cat"]["home"],
                                               "splits": []})
    assert r.status_code == 200, r.text
    row = bill_row(c, acc, rec)
    assert not row.get("splits") and row["category_id"] == s["cat"]["home"]


def test_marking_a_split_bill_paid_at_another_amount_scales_the_lines(split_bill):
    s = split_bill
    c = s["c"]
    r = c.post(f"/api/accounts/{s['acc']}/forecast/actual", json={
        "recurring_id": s["rec"], "forecast_date": TOMORROW.isoformat(), "forecast_amount": -100.0,
        "actual_amount": -110.0, "actual_date": TOMORROW.isoformat()})
    assert r.status_code == 200, r.text
    t = get_line(c, s["acc"], r.json()["transaction_id"])
    assert t["amount"] == -110.0 and t["category_id"] is None
    assert amounts(t["splits"]) == [-66.0, -44.0]
    assert t["splits"][0]["note"] == "veg" and names(t["splits"][0]["tags"]) == ["Zq gift"]
    # The bill itself is untouched.
    assert amounts(bill_row(c, s["acc"], s["rec"])["splits"]) == [-60.0, -40.0]
    # And the paid date in the forecast shows the paid lines.
    row = next(r for r in forecast_rows(c, s["acc"]) if r.get("transaction_id") == t["id"])
    assert amounts(row["splits"]) == [-66.0, -44.0]


def test_paying_at_the_planned_amount_copies_the_lines_as_they_are(split_bill):
    s = split_bill
    r = s["c"].post(f"/api/accounts/{s['acc']}/forecast/actual", json={
        "recurring_id": s["rec"], "forecast_date": TOMORROW.isoformat(), "forecast_amount": -100.0})
    assert r.status_code == 200, r.text
    assert amounts(get_line(s["c"], s["acc"], r.json()["transaction_id"])["splits"]) == [-60.0, -40.0]


def test_changing_what_a_paid_split_date_cost_rescales_its_lines(split_bill):
    s = split_bill
    c = s["c"]
    r = c.post(f"/api/accounts/{s['acc']}/forecast/actual", json={
        "recurring_id": s["rec"], "forecast_date": TOMORROW.isoformat(), "forecast_amount": -100.0})
    tid = r.json()["transaction_id"]
    r = c.post(f"/api/accounts/{s['acc']}/forecast/actual", json={
        "transaction_id": tid, "actual_amount": -110.0, "actual_date": TOMORROW.isoformat()})
    assert r.status_code == 200, r.text
    assert amounts(get_line(c, s["acc"], tid)["splits"]) == [-66.0, -44.0]


def test_a_line_saved_from_a_split_bill_starts_with_its_lines_scaled(split_bill):
    s = split_bill
    tid = new_line(s["c"], s["acc"], amount=-110.0, recurring_id=s["rec"], description="Groceries and home",
                   forecast_date=TOMORROW.isoformat(), actual_date=TOMORROW.isoformat())
    t = get_line(s["c"], s["acc"], tid)
    assert t["category_id"] is None
    assert amounts(t["splits"]) == [-66.0, -44.0]
    assert [x["category_id"] for x in t["splits"]] == [s["cat"]["food"], s["cat"]["home"]]
    assert names(t["splits"][0]["tags"]) == ["Zq gift"]


def test_a_line_from_a_split_bill_can_name_its_own_lines(split_bill):
    s = split_bill
    tid = new_line(s["c"], s["acc"], amount=-100.0, recurring_id=s["rec"], splits=[
        ln(s["cat"]["fun"], -90.0), ln(s["cat"]["food"], -10.0)])
    assert amounts(get_line(s["c"], s["acc"], tid)["splits"]) == [-90.0, -10.0]
    # An empty list saves it unsplit.
    tid = new_line(s["c"], s["acc"], amount=-100.0, recurring_id=s["rec"], splits=[],
                   category_id=s["cat"]["fun"])
    t = get_line(s["c"], s["acc"], tid)
    assert t["splits"] == [] and t["category_id"] == s["cat"]["fun"]


def test_bulk_update_a_category_un_splits_and_an_amount_rescales(shop):
    s = shop
    c, acc = s["c"], s["acc"]
    lines = [ln(s["cat"]["food"], -60.0), ln(s["cat"]["home"], -40.0)]
    keep, drop = new_bill(c, acc, splits=lines), new_bill(c, acc, splits=lines)
    r = c.post("/api/recurring/bulk-update", json={"recurring_ids": [keep], "amount_abs": 110})
    assert r.status_code == 200 and r.json()["updated"] == 1, r.text
    row = bill_row(c, acc, keep)
    assert row["amount"] == -110.0 and amounts(row["splits"]) == [-66.0, -44.0]
    assert row["category_id"] is None
    r = c.post("/api/recurring/bulk-update", json={"recurring_ids": [drop], "category_id": s["cat"]["fun"]})
    assert r.status_code == 200 and r.json()["updated"] == 1, r.text
    row = bill_row(c, acc, drop)
    assert not row.get("splits") and row["category_id"] == s["cat"]["fun"] and row["amount"] == -100.0


# ---------- totals ----------

def test_budget_spend_lands_in_each_lines_category(split_line):
    s = split_line
    c = s["c"]
    for name in ("food", "home"):
        r = c.post("/api/budgets", json={"category_id": s["cat"][name], "amount": 100.0})
        assert r.status_code == 200, r.text
    r = c.get("/api/budgets/progress", params={"window": "month"})
    assert r.status_code == 200, r.text
    rows = {x["category_name"]: x for x in r.json()["rows"]}
    assert rows["Zq food"]["spend"] == 60.0 and rows["Zq home"]["spend"] == 40.0
    assert rows["Zq food"]["remaining"] == 40.0 and rows["Zq home"]["remaining"] == 60.0
    assert rows["Zq food"]["has_budget"] and rows["Zq home"]["has_budget"]
    assert "(uncategorized)" not in rows
    assert r.json()["totals"]["spend"] == 100.0


def test_budget_spend_of_an_unbudgeted_line_category_is_listed(shop):
    s = shop
    new_line(s["c"], s["acc"], splits=[ln(s["cat"]["fun"], -75.0), ln(None, -25.0)])
    rows = {x["category_name"]: x for x in s["c"].get("/api/budgets/progress").json()["rows"]}
    assert rows["Zq fun"]["spend"] == 75.0 and not rows["Zq fun"]["has_budget"]
    assert rows["Zq fun"]["category_id"] == s["cat"]["fun"]
    assert rows["(uncategorized)"]["spend"] == 25.0


def run_report(c, **params):
    r = c.post("/api/report/run", json={"range_mode": "month", "kind": "any", **params})
    assert r.status_code == 200, r.text
    return r.json()


def groups(report):
    return {g["name"]: g for g in report["groups"]}


def test_report_by_category_counts_each_line_in_its_category(split_line):
    s = split_line
    g = groups(run_report(s["c"], group_by="category"))
    assert g["Zq food"]["actual_total"] == -60.0 and g["Zq home"]["actual_total"] == -40.0
    assert g["Zq food"]["actual_count"] == 1
    assert "(uncategorized)" not in g
    rep = run_report(s["c"], group_by="category")
    assert rep["totals"]["actual_spending"] == -100.0


def test_report_by_tag_the_lines_tag_covers_only_its_line(split_line):
    s = split_line
    g = groups(run_report(s["c"], group_by="tag"))
    # trip is on the whole transaction, gift only on the food line.
    assert g["Zq trip"]["actual_total"] == -100.0
    assert g["Zq gift"]["actual_total"] == -60.0


def test_report_by_account_counts_the_whole_line_once(split_line):
    s = split_line
    rep = run_report(s["c"], group_by="account")
    assert [g["actual_total"] for g in rep["groups"]] == [-100.0]
    assert rep["groups"][0]["actual_count"] == 1


def test_report_category_filter_keeps_only_matching_lines(split_line):
    s = split_line
    rep = run_report(s["c"], group_by="category", category_ids=[s["cat"]["food"]])
    g = groups(rep)
    assert list(g) == ["Zq food"] and g["Zq food"]["actual_total"] == -60.0
    assert rep["totals"]["actual_spending"] == -60.0


def test_report_tag_filter_keeps_the_lines_carrying_that_tag(split_line):
    s = split_line
    # The line's own tag keeps just that line; the transaction's keeps both.
    g = groups(run_report(s["c"], group_by="category", tag_ids=[s["tag"]["gift"]]))
    assert list(g) == ["Zq food"] and g["Zq food"]["actual_total"] == -60.0
    g = groups(run_report(s["c"], group_by="category", tag_ids=[s["tag"]["trip"]]))
    assert set(g) == {"Zq food", "Zq home"}


def test_dashboard_charts_spend_in_each_lines_category(split_line):
    s = split_line
    r = s["c"].get("/api/dashboard/charts", params={"window": "month"})
    assert r.status_code == 200, r.text
    body = r.json()
    accounts = body["accounts"] if isinstance(body, dict) and "accounts" in body else body
    acct = next(a for a in accounts if a.get("account_id", a.get("id")) == s["acc"])
    cats = {x["name"]: x for x in acct["categories"]}
    assert cats["Zq food"]["spending_actual"] == 60.0
    assert cats["Zq home"]["spending_actual"] == 40.0
    assert "Uncategorized" not in cats and "(uncategorized)" not in cats
    assert acct["totals"]["spending_actual"] == 100.0


def test_search_by_category_finds_a_split_line_by_a_lines_category(split_line):
    s = split_line
    c = s["c"]
    plain = new_line(c, s["acc"], amount=-5.0, description="Plain", category_id=s["cat"]["fun"])
    for name in ("food", "home"):
        r = c.get("/api/transactions/search", params={"category_id": s["cat"][name]})
        assert r.status_code == 200, r.text
        assert [x["id"] for x in r.json()["results"]] == [s["tid"]]
    found = c.get("/api/transactions/search", params={"category_id": s["cat"]["fun"]}).json()
    assert [x["id"] for x in found["results"]] == [plain]
    assert c.get("/api/transactions/search").json()["total"] == 2


def test_search_by_tag_finds_a_split_line_by_the_transactions_or_a_lines_tag(split_line):
    s = split_line
    c = s["c"]
    kids_only = new_line(c, s["acc"], amount=-20.0, description="Kids", splits=[
        ln(s["cat"]["fun"], -10.0, tag_ids=[s["tag"]["kids"]]), ln(s["cat"]["food"], -10.0)])
    ids = lambda tag: [x["id"] for x in c.get("/api/transactions/search", params={"tag_id": tag}).json()["results"]]  # noqa: E731
    assert ids(s["tag"]["trip"]) == [s["tid"]]       # the transaction's own tag
    assert ids(s["tag"]["gift"]) == [s["tid"]]       # a line's tag
    assert ids(s["tag"]["kids"]) == [kids_only]


def test_search_results_carry_the_lines(split_line):
    s = split_line
    [row] = s["c"].get("/api/transactions/search", params={"category_id": s["cat"]["home"]}).json()["results"]
    assert row["category_id"] is None
    assert amounts(row["splits"]) == [-60.0, -40.0]


def test_search_everything_counts_a_split_line_once_per_category_and_tag(shop):
    s = shop
    c = s["c"]
    # Two lines in food and one in home; the tag trip on the whole line and on a line.
    new_line(c, s["acc"], amount=-30.0, description="Zq market", tag_ids=[s["tag"]["trip"]], splits=[
        ln(s["cat"]["food"], -10.0, tag_ids=[s["tag"]["trip"]]), ln(s["cat"]["food"], -10.0),
        ln(s["cat"]["home"], -10.0)])
    new_line(c, s["acc"], amount=-10.0, description="Zq plain", category_id=s["cat"]["food"])
    r = c.get("/api/search", params={"q": "zq", "today": TODAY.isoformat()})
    assert r.status_code == 200, r.text
    body = r.json()
    cats = {x["name"]: x for x in body["categories"]["results"]}
    tags = {x["name"]: x for x in body["tags"]["results"]}
    assert cats["Zq food"]["transaction_count"] == 2      # the split line once, and the plain one
    assert cats["Zq home"]["transaction_count"] == 1
    assert cats["Zq fun"]["transaction_count"] == 0
    assert tags["Zq trip"]["transaction_count"] == 1      # on the line and on a line of it: once
    assert tags["Zq gift"]["transaction_count"] == 0


# ---------- backups ----------

def export(c):
    r = c.get("/api/backup/export")
    assert r.status_code == 200, r.text
    return r.json()


def exported(data, account_name, description):
    acc = next(a for a in data["accounts"] if a["name"] == account_name)
    return next(t for t in acc["transactions"] if t["description"] == description)


@pytest.fixture
def source(app_started, shop):
    """The shop with a split line "Zq big shop" (tag trip on the whole, gift
    on the food line), a plain line, and a split bill."""
    s = shop
    tid = new_line(s["c"], s["acc"], description="Zq big shop", tag_ids=[s["tag"]["trip"]], splits=[
        ln(s["cat"]["food"], -60.0, "veg", [s["tag"]["gift"]]), ln(s["cat"]["home"], -40.0)])
    new_line(s["c"], s["acc"], amount=-7.0, description="Zq plain", category_id=s["cat"]["fun"])
    rec = new_bill(s["c"], s["acc"], splits=[ln(s["cat"]["food"], -60.0, tag_ids=[s["tag"]["kids"]]),
                                             ln(s["cat"]["home"], -40.0, "tidy")])
    return {**s, "tid": tid, "rec": rec}


def restore(app, data):
    other, _ = register(app)
    r = other.post("/api/backup/import", json={"payload": data})
    assert r.status_code == 200, r.text
    acc = other.get("/api/accounts").json()[0]["id"]
    return other, acc


def restored_line(c, acc, description):
    return next(t for t in c.get(f"/api/accounts/{acc}/transactions").json() if t["description"] == description)


def test_export_carries_lines_by_name_only_where_there_are_some(source):
    data = export(source["c"])
    split = exported(data, "Checking", "Zq big shop")
    assert split["splits"] == [
        {"category_name": "Zq food", "amount": -60.0, "note": "veg", "tags": ["Zq gift"]},
        {"category_name": "Zq home", "amount": -40.0, "note": None, "tags": []}]
    assert split["tags"] == ["Zq trip"]
    assert "splits" not in exported(data, "Checking", "Zq plain")
    [bill] = data["accounts"][0]["recurring"]
    assert [x["category_name"] for x in bill["splits"]] == ["Zq food", "Zq home"]
    assert bill["splits"][0]["tags"] == ["Zq kids"] and bill["splits"][1]["note"] == "tidy"


def test_an_export_with_nothing_split_has_no_splits_keys(shop):
    new_line(shop["c"], shop["acc"], category_id=shop["cat"]["food"])
    new_bill(shop["c"], shop["acc"], category_id=shop["cat"]["food"])
    data = export(shop["c"])
    assert all("splits" not in t for a in data["accounts"] for t in a["transactions"])
    assert all("splits" not in r for a in data["accounts"] for r in a["recurring"])


def test_import_into_another_user_restores_the_lines(app_started, source):
    other, acc = restore(app_started, export(source["c"]))
    t = restored_line(other, acc, "Zq big shop")
    assert t["category_id"] is None and t["amount"] == -100.0
    assert names(t["tags"]) == ["Zq trip"]
    assert [x["category_name"] for x in t["splits"]] == ["Zq food", "Zq home"]
    assert amounts(t["splits"]) == [-60.0, -40.0] and t["splits"][0]["note"] == "veg"
    assert names(t["splits"][0]["tags"]) == ["Zq gift"] and t["splits"][1]["tags"] == []
    # The ids are the importing user's own.
    mine = {x["name"]: x["id"] for x in other.get("/api/categories").json()}
    assert t["splits"][0]["category_id"] == mine["Zq food"]
    assert restored_line(other, acc, "Zq plain")["splits"] == []
    [bill] = other.get("/api/recurring").json()["items"]
    assert bill["category_id"] is None and amounts(bill["splits"]) == [-60.0, -40.0]
    assert names(bill["splits"][0]["tags"]) == ["Zq kids"] and bill["splits"][1]["note"] == "tidy"


def test_lines_that_dont_add_up_in_a_backup_restore_the_line_unsplit(app_started, source):
    data = export(source["c"])
    exported(data, "Checking", "Zq big shop")["splits"][0]["amount"] = -50.0
    data["accounts"][0]["recurring"][0]["splits"][1]["amount"] = -1.0
    other, acc = restore(app_started, data)
    t = restored_line(other, acc, "Zq big shop")
    assert t["splits"] == [] and t["amount"] == -100.0
    [bill] = other.get("/api/recurring").json()["items"]
    assert not bill.get("splits") and bill["amount"] == -100.0


def test_a_backup_with_one_line_or_a_zero_line_restores_unsplit(app_started, source):
    data = export(source["c"])
    exported(data, "Checking", "Zq big shop")["splits"] = [
        {"category_name": "Zq food", "amount": -100.0, "note": None, "tags": []}]
    data["accounts"][0]["recurring"][0]["splits"] = [
        {"category_name": "Zq food", "amount": -100.0, "note": None, "tags": []},
        {"category_name": "Zq home", "amount": 0, "note": None, "tags": []}]
    other, acc = restore(app_started, data)
    assert restored_line(other, acc, "Zq big shop")["splits"] == []
    assert not other.get("/api/recurring").json()["items"][0].get("splits")


def test_a_backup_from_before_splits_still_restores(app_started, source):
    data = export(source["c"])
    for a in data["accounts"]:
        for t in a["transactions"]:
            t.pop("splits", None)
        for r in a["recurring"]:
            r.pop("splits", None)
    other, acc = restore(app_started, data)
    t = restored_line(other, acc, "Zq big shop")
    assert t["splits"] == [] and t["amount"] == -100.0
    assert len(other.get(f"/api/accounts/{acc}/transactions").json()) == 2


# ---------- the arithmetic ----------

def test_scale_gives_each_line_its_share():
    D = Decimal
    assert splitting.scale([D("-60"), D("-40")], D("-110")) == [D("-66.00"), D("-44.00")]
    assert splitting.scale([D("60"), D("40")], D("110")) == [D("66.00"), D("44.00")]
    # Whole numbers in, any numbers (floats too) are taken by their text.
    assert splitting.scale([-60.0, -40.0], -110.0) == [D("-66.00"), D("-44.00")]


def test_scale_puts_an_odd_cent_on_the_largest_line():
    D = Decimal
    # Three equal lines: 33.33 each is a cent short; the first of equals takes it.
    assert splitting.scale([D("10"), D("10"), D("10")], D("100")) == [D("33.34"), D("33.33"), D("33.33")]
    out = splitting.scale([D("1"), D("1"), D("1")], D("1"))
    assert out == [D("0.34"), D("0.33"), D("0.33")] and sum(out) == D("1")
    # Shares round half away from zero (0.035 -> 0.04), and a cent too many comes off the largest.
    assert splitting.scale([D("40"), D("35"), D("25")], D("0.10")) == [D("0.03"), D("0.04"), D("0.03")]
    assert splitting.scale([D("-40"), D("-35"), D("-25")], D("-0.10")) == [D("-0.03"), D("-0.04"), D("-0.03")]
    # The largest by size, not by position.
    out = splitting.scale([D("10"), D("80"), D("10")], D("100.01"))
    assert sum(out) == D("100.01") and out[1] == D("80.01")


def test_scale_leaves_lines_that_already_add_up_alone():
    D = Decimal
    assert splitting.scale([D("60"), D("40")], D("100")) == [D("60"), D("40")]
    assert splitting.scale([D("33.33"), D("33.33"), D("33.34")], D("100")) == [D("33.33"), D("33.33"), D("33.34")]
    assert splitting.scale([], D("5")) == []


def test_scale_always_adds_up_to_the_total():
    D = Decimal
    for amounts_, total in (([D("7.11"), D("3.07"), D("0.01")], D("9.99")),
                            ([D("-12.34"), D("-0.66")], D("-100.01")),
                            ([D("1"), D("2"), D("3"), D("4")], D("0.07")),
                            ([D("5"), D("-5")], D("10"))):   # lines summing to nothing
        assert sum(splitting.scale(amounts_, total)) == total, (amounts_, total)


CASES = [
    # (the lines, forecast_amount, actual_amount)
    ([-60.0, -40.0], -110.0, -110.0),
    ([-60.0, -40.0], -100.0, -100.0),
    ([-60.0, -40.0], -100.0, None),
    ([-33.33, -33.33, -33.34], -100.01, -99.99),
    ([-10.0, -10.0, -10.0], -100.0, -100.0),
    ([40.0, 35.0, 25.0], 0.10, 0.10),
    ([-40.0, -35.0, -25.0], -0.10, -0.10),
    ([-0.01, -0.01, -0.01], -0.04, -0.02),
    ([-70.0, -20.0, -10.0], -0.07, -123456.78),
]


@pytest.mark.parametrize("lines,forecast,actual", CASES)
def test_row_pieces_agree_with_the_cores_scale_splits(lines, forecast, actual):
    row = {"category": None, "category_id": None, "tags": [], "forecast_amount": forecast,
           "actual_amount": actual,
           "splits": [{"category_id": i, "category_name": f"C{i}", "amount": a, "note": None, "tags": []}
                      for i, a in enumerate(lines, 1)]}
    pieces = splitting.row_pieces(row)
    assert [p["category"] for p in pieces] == [f"C{i}" for i in range(1, len(lines) + 1)]
    for key, total in (("forecast_amount", forecast), ("actual_amount", actual)):
        if total is None:
            assert [p[key] for p in pieces] == [None] * len(lines)
            continue
        core = jscore.run("scaleSplits", {"amounts": lines, "total": total})
        assert [p[key] for p in pieces] == core, (lines, total)
        assert round(sum(p[key] for p in pieces), 2) == round(total, 2)


def test_row_pieces_of_a_row_that_isnt_split_is_the_row():
    row = {"category": "Food", "category_id": 3, "tags": [{"id": 1, "name": "x", "color": None}],
           "forecast_amount": -5.0, "actual_amount": None}
    assert splitting.row_pieces(row) == [{"category": "Food", "category_id": 3, "tags": row["tags"],
                                          "forecast_amount": -5.0, "actual_amount": None}]


def test_row_pieces_carry_the_rows_tags_then_the_lines_own():
    trip = {"id": 1, "name": "trip", "color": None}
    gift = {"id": 2, "name": "gift", "color": None}
    row = {"category": None, "category_id": None, "tags": [trip], "forecast_amount": -100.0,
           "actual_amount": -100.0,
           "splits": [{"category_id": 7, "category_name": "Food", "amount": -60.0, "note": None, "tags": [gift, trip]},
                      {"category_id": 8, "category_name": "Home", "amount": -40.0, "note": None, "tags": []}]}
    first, second = splitting.row_pieces(row)
    assert [t["id"] for t in first["tags"]] == [1, 2]          # no tag twice
    assert [t["id"] for t in second["tags"]] == [1]
    assert (first["category_id"], first["actual_amount"]) == (7, -60.0)
