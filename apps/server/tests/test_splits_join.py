"""Split lines and email alerts joined to bank rows (split-transactions plan,
phase 2, #401; the join is bank-alert-emails phase 5, #210).

- An alert's line you split, then joined to a bank row at another amount:
  its parts scale to the bank's amount, and back when the join is undone.
- A bank row you split yourself, then joined by hand to an alert's line: the
  parts go onto the alert's line (which had none) and come back to the bank
  row when the join is undone.
"""
from datetime import timedelta

import pytest

import test_mail_alerts as mail
from test_mail_alerts import TODAY, ms  # noqa: F401  (the stand-in Microsoft)
from test_mail_alerts_join import DAY, alert, bank_rows, both, check, fake, line_named, sync, unmatched_line  # noqa: F401
from test_splits import amounts, ln, make_category

# About 1.5-2 s a test (the stand-ins, real scrypt): the slow tier (#274).
pytestmark = pytest.mark.slow


def resplit(c, line, parts, amount=None):
    r = c.patch(f"/api/transactions/{line['id']}", json={
        "description": line["description"], "amount": line["amount"] if amount is None else amount,
        "forecast_date": line["forecast_date"], "actual_date": line["actual_date"], "is_actual": True,
        "splits": parts})
    assert r.status_code == 200, r.text


def test_a_split_alert_line_joined_at_the_banks_amount_scales_its_parts_and_back(both, fake, ms):
    c, u, acc = both
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    alert(ms, "a1", amount="40.00", merchant="BISTRO", day=DAY - timedelta(days=3))
    check(c)
    line = line_named(c, acc, "BISTRO")
    resplit(c, line, [ln(food, -25.0), ln(home, -15.0)])
    bank_rows(fake, ("T-1", DAY, "-48.00", "BISTRO 123"))          # 20% more, 3 days on
    assert sync(c)["joined"] == 1
    joined = line_named(c, acc, "BISTRO")
    assert joined["amount"] == -48.0 and amounts(joined["splits"]) == [-30.0, -18.0]
    assert joined["category_id"] is None
    # Undo: the alert's amount, and its parts with it.
    r = c.post(f"/api/transactions/{joined['id']}/alert-unjoin")
    assert r.status_code == 200, r.text
    back = line_named(c, acc, "BISTRO")
    assert back["amount"] == -40.0 and amounts(back["splits"]) == [-25.0, -15.0]


def test_a_bank_row_you_split_gives_its_parts_to_the_alerts_line_and_gets_them_back(both, fake, ms):
    c, u, acc = both
    food, home = make_category(c, "Zs food"), make_category(c, "Zs home")
    alert(ms, "a1", amount="30.00", merchant="GARAGE", day=DAY - timedelta(days=12))
    check(c)
    bank_rows(fake, ("T-1", DAY, "-31.00", "AUTO REPAIR 44"))        # 12 days on: past 7, so by hand
    assert sync(c)["joined"] == 0
    a = unmatched_line(c, acc, "GARAGE")
    b = line_named(c, acc, "AUTO REPAIR 44")
    resplit(c, b, [ln(food, -20.0), ln(home, -11.0)])
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{a['id']}/join", json={"transaction_id": b["id"]})
    assert r.status_code == 200, r.text
    joined = line_named(c, acc, "GARAGE")
    assert joined["amount"] == -31.0 and amounts(joined["splits"]) == [-20.0, -11.0]
    assert joined["category_id"] is None
    r = c.post(f"/api/transactions/{joined['id']}/alert-unjoin")
    assert r.status_code == 200, r.text
    assert line_named(c, acc, "GARAGE")["splits"] == []             # the alert's line is as it was
    assert amounts(line_named(c, acc, "AUTO REPAIR 44")["splits"]) == [-20.0, -11.0]


def test_a_split_alert_line_keeps_its_own_parts_when_a_split_bank_row_joins_it(both, fake, ms):
    c, u, acc = both
    food, home, fun = (make_category(c, f"Zs {n}") for n in ("food", "home", "fun"))
    alert(ms, "a1", amount="30.00", merchant="GARAGE", day=DAY - timedelta(days=12))
    check(c)
    bank_rows(fake, ("T-1", DAY, "-31.00", "AUTO REPAIR 44"))
    assert sync(c)["joined"] == 0
    a = unmatched_line(c, acc, "GARAGE")
    resplit(c, line_named(c, acc, "GARAGE"), [ln(food, -18.0), ln(home, -12.0)])
    b = line_named(c, acc, "AUTO REPAIR 44")
    resplit(c, b, [ln(fun, -20.0), ln(home, -11.0)])
    r = c.post(f"/api/accounts/{acc}/bank-unmatched/{a['id']}/join", json={"transaction_id": b["id"]})
    assert r.status_code == 200, r.text
    joined = line_named(c, acc, "GARAGE")
    assert [s["category_name"] for s in joined["splits"]] == ["Zs food", "Zs home"]   # the alert's own
    assert round(sum(amounts(joined["splits"])), 2) == -31.0
    r = c.post(f"/api/transactions/{joined['id']}/alert-unjoin")
    assert r.status_code == 200, r.text
    assert [s["category_name"] for s in line_named(c, acc, "AUTO REPAIR 44")["splits"]] == ["Zs fun", "Zs home"]
    assert [s["category_name"] for s in line_named(c, acc, "GARAGE")["splits"]] == ["Zs food", "Zs home"]
