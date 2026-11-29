"""Splitting from CSV import and the bank's lines (split-transactions plan,
phase 2, #401).

- CSV import: the commit takes `splits`, rows split in the preview by their
  number (from 0, as the preview lists them). Each row's parts must add up to
  the row's amount; a bad set refuses the whole import.
- The Unmatched list: POST .../bank-unmatched/{id}/split splits a line and
  keeps it as its own line (decided 2026-11-29).
- Matching a split line: a bank line you split yourself, then matched, gives
  the paid line its own parts; one you didn't split gives it the bill's
  (scaled) or a planned line's (scaled). Un-matching scales a planned line
  back.

Uses the stand-in SimpleFIN from test_bank_sync.py: CORNER GROCERY (-42.50,
two days ago) and PAYROLL ACME (+2500, yesterday).
"""
from datetime import timedelta

from conftest import make_account, register, share_account  # noqa: F401
from test_bank_sync import TODAY, connected, fake, lines, link, switched_on  # noqa: F401 (fixtures)
from test_bank_sync_matching import GROCERY_DAY, bill, forecast_rows, row, sync, unmatched
from test_splits import amounts, ln, make_category, make_tag, names


def csv_text(*rows):
    return "Date,Description,Amount,Category\n" + "\n".join(rows) + "\n"


def commit(c, acc, text, splits=None, **extra):
    body = {"csv_text": text, "has_header": True, "skip_duplicates": True,
            "mapping": {"date": 0, "description": 1, "amount": 2, "category": 3}, **extra}
    if splits is not None:
        body["splits"] = splits
    return c.post(f"/api/accounts/{acc}/import/commit", json=body)


def by_name(c, acc, name):
    return next(t for t in lines(c, acc) if t["description"] == name)


# ---------- CSV import ----------

def test_a_csv_row_split_in_the_preview_imports_with_its_parts(app_started):
    c, _ = register(app_started)
    acc = make_account(c)
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    gift = make_tag(c, "Zs gift")
    text = csv_text("2026-01-05,Grocery run,-120.00,Zs food", "2026-01-06,Coffee,-4.75,")
    r = commit(c, acc, text, splits={"0": [ln(food, -90.0, "veg", [gift]), ln(home, -30.0)]})
    assert r.status_code == 200, r.text
    assert r.json()["inserted"] == 2
    run = by_name(c, acc, "Grocery run")
    assert run["category_id"] is None and run["amount"] == -120.0
    assert amounts(run["splits"]) == [-90.0, -30.0]
    assert [s["category_name"] for s in run["splits"]] == ["Zs food", "Zs home"]
    assert run["splits"][0]["note"] == "veg" and names(run["splits"][0]["tags"]) == ["Zs gift"]
    assert by_name(c, acc, "Coffee")["splits"] == []          # the other row is as before


def test_the_preview_says_nothing_about_splits_and_other_rows_are_unchanged(app_started):
    c, _ = register(app_started)
    acc = make_account(c)
    r = c.post(f"/api/accounts/{acc}/import/preview", json={
        "csv_text": csv_text("2026-01-05,Grocery run,-120.00,"), "has_header": True})
    assert r.status_code == 200, r.text
    assert "splits" not in r.json()["rows"][0] and r.json()["row_count"] == 1


def test_rows_that_dont_add_up_refuse_the_whole_import(app_started):
    c, _ = register(app_started)
    acc = make_account(c)
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    text = csv_text("2026-01-05,Grocery run,-120.00,", "2026-01-06,Coffee,-4.75,")
    r = commit(c, acc, text, splits={"0": [ln(food, -90.0), ln(home, -20.0)]})
    assert r.status_code == 400 and "add up" in r.text
    assert lines(c, acc) == []                                   # nothing came in


def test_one_line_a_zero_line_a_missing_row_and_another_persons_category(app_started):
    c, _ = register(app_started)
    other, _ = register(app_started)
    acc = make_account(c)
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    theirs = make_category(other, "Zs theirs")
    text = csv_text("2026-01-05,Grocery run,-120.00,")
    assert commit(c, acc, text, splits={"0": [ln(food, -120.0)]}).status_code == 400
    assert commit(c, acc, text, splits={"0": [ln(food, -120.0), ln(home, 0)]}).status_code == 400
    r = commit(c, acc, text, splits={"3": [ln(food, -60.0), ln(home, -60.0)]})
    assert r.status_code == 400 and "no row 3" in r.text.lower()
    r = commit(c, acc, text, splits={"0": [ln(food, -60.0), ln(theirs, -60.0)]})
    assert r.status_code == 404
    assert lines(c, acc) == []


def test_a_split_row_that_is_a_duplicate_is_skipped_with_the_rest(app_started):
    c, _ = register(app_started)
    acc = make_account(c)
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    text = csv_text("2026-01-05,Grocery run,-120.00,")
    assert commit(c, acc, text).status_code == 200
    r = commit(c, acc, text, splits={"0": [ln(food, -60.0), ln(home, -60.0)]})
    assert r.status_code == 200 and (r.json()["inserted"], r.json()["duplicates_skipped"]) == (0, 1)
    assert by_name(c, acc, "Grocery run")["splits"] == []


def test_a_row_split_for_income_keeps_its_sign(app_started):
    c, _ = register(app_started)
    acc = make_account(c)
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    text = csv_text("2026-01-05,Refund,50.00,")
    r = commit(c, acc, text, splits={"0": [ln(food, 30.0), ln(home, 20.0)]})
    assert r.status_code == 200, r.text
    assert amounts(by_name(c, acc, "Refund")["splits"]) == [30.0, 20.0]


# ---------- The Unmatched list ----------

def grocery(c, acc):
    return next(x for x in unmatched(c, acc)["lines"] if x["description"] == "CORNER GROCERY")


def split_unmatched(c, acc, txn_id, parts):
    return c.post(f"/api/accounts/{acc}/bank-unmatched/{txn_id}/split", json={"splits": parts})


def test_splitting_an_unmatched_line_keeps_it_as_its_own_line(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    assert unmatched(c, acc)["count"] == 2
    r = split_unmatched(c, acc, line["id"], [ln(food, -30.0, "veg"), ln(home, -12.5)])
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True}
    assert unmatched(c, acc)["count"] == 1                        # it left the list, as Leave does
    got = by_name(c, acc, "CORNER GROCERY")
    assert got["category_id"] is None and amounts(got["splits"]) == [-30.0, -12.5]
    assert got["amount"] == -42.5


def test_splitting_an_unmatched_line_checks_its_parts(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    r = split_unmatched(c, acc, line["id"], [ln(food, -30.0), ln(home, -10.0)])
    assert r.status_code == 400 and "add up" in r.text
    assert split_unmatched(c, acc, line["id"], [ln(food, -42.5)]).status_code == 422   # two or more
    assert split_unmatched(c, acc, line["id"], [ln(food, -42.5), ln(home, 0)]).status_code == 400
    assert grocery(c, acc)["id"] == line["id"]                    # still on the list, untouched
    assert by_name(c, acc, "CORNER GROCERY")["splits"] == []


def test_a_line_that_isnt_on_the_list_or_isnt_yours_is_not_found(connected, fake, app_started):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    parts = [ln(food, -30.0), ln(home, -12.5)]
    assert split_unmatched(c, acc, line["id"], parts).status_code == 200
    assert split_unmatched(c, acc, line["id"], parts).status_code == 404      # already kept
    assert split_unmatched(c, acc, 99999999, parts).status_code == 404
    stranger, _ = register(app_started)
    r = split_unmatched(stranger, acc, line["id"], [ln(make_category(stranger, "Zs x"), -30.0),
                                                    ln(make_category(stranger, "Zs y"), -12.5)])
    assert r.status_code in (403, 404)


def test_the_unmatched_list_keeps_its_shape_and_shows_a_line_split_elsewhere(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    assert set(line) == {"id", "date", "description", "amount", "notes", "source"}
    # Split from Forecast's editor: it stays on the list, and the list says so.
    t = by_name(c, acc, "CORNER GROCERY")
    r = c.patch(f"/api/transactions/{t['id']}", json={
        "description": "CORNER GROCERY", "amount": -42.5, "forecast_date": t["forecast_date"],
        "actual_date": t["actual_date"], "is_actual": True,
        "splits": [ln(food, -30.0), ln(home, -12.5)]})
    assert r.status_code == 200, r.text
    again = grocery(c, acc)
    assert amounts(again["splits"]) == [-30.0, -12.5]


# ---------- Matching ----------

def forecast_row(c, acc, rec, day):
    return row(c, acc, rec, day)


def test_a_bank_line_matched_to_a_split_bill_takes_the_bills_scaled_parts(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    rec = bill(c, acc, "Groceries", -60.00, GROCERY_DAY,
               splits=[ln(food, -36.0), ln(home, -24.0)])
    link(c, status, acc)
    sync(c)                                  # 41% off: left on the Unmatched list
    line = grocery(c, acc)
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{line['id']}/match",
               json={"recurring_id": rec, "forecast_date": GROCERY_DAY.isoformat()})
    assert r.status_code == 200, r.text
    paid = row(c, acc, rec, GROCERY_DAY)
    assert paid["actual_amount"] == -42.5 and paid["category_id"] is None
    assert amounts(paid["splits"]) == [-25.5, -17.0]                # each keeps its share of 42.50
    assert "CORNER GROCERY" not in [t["description"] for t in lines(c, acc)]


def test_a_bank_line_you_split_yourself_gives_the_paid_line_its_own_parts(connected, fake):
    c, u, acc, status = connected
    food, home, fun = (make_category(c, f"Zs {n}") for n in ("food", "home", "fun"))
    rec = bill(c, acc, "Groceries", -60.00, GROCERY_DAY, splits=[ln(food, -36.0), ln(home, -24.0)])
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    t = by_name(c, acc, "CORNER GROCERY")
    r = c.patch(f"/api/transactions/{t['id']}", json={          # split from Forecast: still on the list
        "description": "CORNER GROCERY", "amount": -42.5, "forecast_date": t["forecast_date"],
        "actual_date": t["actual_date"], "is_actual": True,
        "splits": [ln(fun, -30.0), ln(home, -12.5)]})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{line['id']}/match",
               json={"recurring_id": rec, "forecast_date": GROCERY_DAY.isoformat()})
    assert r.status_code == 200, r.text
    paid = row(c, acc, rec, GROCERY_DAY)
    assert amounts(paid["splits"]) == [-30.0, -12.5]               # yours, not the bill's
    assert [s["category_name"] for s in paid["splits"]] == ["Zs fun", "Zs home"]
    assert paid["category_id"] is None


def test_a_planned_split_line_paid_by_a_bank_line_scales_to_it(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    r = c.post(f"/api/accounts/{acc}/transactions", json={
        "description": "Big shop", "amount": -60.0, "is_actual": False,
        "forecast_date": GROCERY_DAY.isoformat(), "splits": [ln(food, -36.0), ln(home, -24.0)]})
    assert r.status_code == 200, r.text
    shop = r.json()["id"]
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{line['id']}/match", json={"transaction_id": shop})
    assert r.status_code == 200, r.text
    got = next(t for t in lines(c, acc) if t["id"] == shop)
    assert got["amount"] == -42.5 and amounts(got["splits"]) == [-25.5, -17.0]
    # Un-match: back to its plan, and its parts go back with it.
    r = c.post(f"/api/transactions/{shop}/bank-unmatch")
    assert r.status_code == 200, r.text
    back = next(t for t in lines(c, acc) if t["id"] == shop)
    assert back["amount"] == -60.0 and amounts(back["splits"]) == [-36.0, -24.0]
    assert [x["description"] for x in lines(c, acc) if x["description"] == "CORNER GROCERY"] == ["CORNER GROCERY"]


def test_a_bill_paid_by_sync_on_its_own_takes_the_bills_parts(connected, fake):
    c, u, acc, status = connected
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    rec = bill(c, acc, "Groceries", -42.50, GROCERY_DAY, splits=[ln(food, -30.0), ln(home, -12.5)])
    link(c, status, acc)
    assert sync(c)["matched"] == 1
    paid = row(c, acc, rec, GROCERY_DAY)
    assert paid["bank_match"] == "auto" and amounts(paid["splits"]) == [-30.0, -12.5]


def test_teaching_a_bill_a_name_catches_up_a_line_you_split(connected, fake):
    c, u, acc, status = connected
    food, home, fun = (make_category(c, f"Zs {n}") for n in ("food", "home", "fun"))
    rec = bill(c, acc, "Groceries", -60.00, GROCERY_DAY, splits=[ln(food, -36.0), ln(home, -24.0)])
    link(c, status, acc)
    sync(c)
    line = grocery(c, acc)
    t = by_name(c, acc, "CORNER GROCERY")
    assert c.patch(f"/api/transactions/{t['id']}", json={
        "description": "CORNER GROCERY", "amount": -42.5, "forecast_date": t["forecast_date"],
        "actual_date": t["actual_date"], "is_actual": True,
        "splits": [ln(fun, -30.0), ln(home, -12.5)]}).status_code == 200
    # Teach the bill another bank line's name; the grocery line is caught up by it.
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{line['id']}/match",
               json={"recurring_id": rec, "forecast_date": GROCERY_DAY.isoformat(), "remember": True})
    assert r.status_code == 200, r.text
    assert amounts(row(c, acc, rec, GROCERY_DAY)["splits"]) == [-30.0, -12.5]


# ---------- The shared core ----------

def test_the_core_names_the_split_rows_and_only_those():
    from app import jscore
    text = csv_text("2026-01-05,Grocery run,-120.00,", "2026-01-06,Coffee,-4.75,", "2026-01-06,Coffee,-4.75,")
    base = {"csv_text": text, "has_header": True, "lines": [], "recurring": [], "categories": [], "tags": [],
            "mapping": {"date": 0, "description": 1, "amount": 2, "category": 3}, "skip_duplicates": True}
    plain = jscore.run("csvCommit", base)
    assert all("row" not in t for t in plain["transactions"])        # without `splits`, the plan is as it was
    plan = jscore.run("csvCommit", {**base, "splits": {"0": True, "2": True}})
    # Row 2 is a duplicate of row 1 in the file and is skipped, so it has no line to carry its parts.
    assert [(t["description"], t.get("row")) for t in plan["transactions"]] == [("Grocery run", 0), ("Coffee", None)]


def test_the_core_lists_a_line_split_elsewhere_on_the_unmatched_list():
    from app import jscore
    t = {"id": 1, "recurring_id": None, "transfer_id": None, "description": "SHOP", "notes": None,
         "amount": "-42.50", "forecast_date": "2026-01-05", "actual_date": "2026-01-05", "is_actual": True,
         "bank_match": None, "has_bank_ref": True, "has_mail_ref": False, "bank_left": False}
    parts = [{"category_id": 1, "category_name": "a", "category_color": None, "amount": -30.0, "note": None, "tags": []},
             {"category_id": 2, "category_name": "b", "category_color": None, "amount": -12.5, "note": None, "tags": []}]
    got = jscore.run("bankUnmatched", {"transactions": [t, {**t, "id": 2, "splits": parts}]})
    lines = {x["id"]: x for x in got["lines"]}
    assert "splits" not in lines[1] and amounts(lines[2]["splits"]) == [-30.0, -12.5]
