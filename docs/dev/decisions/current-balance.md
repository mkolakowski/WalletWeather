# The current balance

The "Current balance" on the Forecast page, the Dashboard and Accounts (`current_balance` on `GET /api/accounts` and `GET /api/accounts/{id}/forecast`), and how it's worked out (`actualBalanceAsOf` in `packages/core/walletweather-core.js`).

## 2026-11-30: an earlier month's unpaid line leaves it when the month turns

**Decided:** 2026-11-30, by Matthew (#413). **Status:** accepted.

**The question:** the current balance is the Forecast table's "Actual bal" at today's row: the month's opening balance plus the month's lines up to today, unpaid ones at their planned amount. The opening balance counts only paid lines from earlier months. So an unpaid bill dated the 30th counts on the 30th and drops out on the 1st, until it's marked paid. A server test expected it to keep counting, and failed on every month's last day by CI's clock.

**The decision:** keep it as it is. Unpaid lines from an earlier month leave the current balance and the table when the month turns; they're listed under "Past their date, not marked paid" until they're marked paid (paid on a day in the new month, they count again). The test's server date is pinned so it doesn't depend on the calendar, and a test pins this rule.

**The other options:** count every earlier line in the opening balance, paid or not (a change to the shared core for the web, the server and the iPhone, its answer key and the changelog); or count them in the current balance only, leaving the table's opening paid-only (the two numbers would disagree on the 1st).

**What it changes:** `apps/server/tests/test_current_balance.py` only.
