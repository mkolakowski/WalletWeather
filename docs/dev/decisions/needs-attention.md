# Needs attention

Decisions made for roadmap item 6, notifications (#396).

## 2026-11-28: where it lives, what counts, how far ahead

**Decided:** 2026-11-28, by Matthew. **Status:** accepted.

**The questions:** where a list of things needing attention should show, which things count, how far ahead it looks, and whether a line can be hidden.

**Options considered:**
- Where: a strip at the top of the Dashboard; a bell with a count in the top bar on every page; both.
- What counts: bills and income due soon; accounts going below zero; categories over budget; bills past their date and not marked paid.
- How far ahead: 3, 7 or 14 days, or a setting.
- Hiding a line: no, it goes when fixed; or hide it until something about it changes.

**The decision:** a "Needs attention" strip at the top of the Dashboard, above "Rest of this month", hidden when empty. All four kinds count. How far ahead is a setting per person (3, 7 or 14 days, 7 to start), in Settings → Appearance. Nothing can be dismissed: a line goes when it's dealt with.

**What it changes:** `GET /api/attention` and `users.attention_days` (schema 42), in 1.103.0 (web 1.124.0).

**Set while building, not asked:**
- "Past due" looks back 30 days.
- "Below zero" uses the Forecast table's actual balance: today's balance if it's already below zero, else the first day within the window.
- Over budget is this month's budgets, worked out as Settings → Budgets does.
- Every account the person can see counts, shared ones included, as on the Dashboard.
- The lines run below zero, then past due, then due soon (income reads "Coming in"), then over budget. Five show at first.
- Email and the iPhone app are left for later.
