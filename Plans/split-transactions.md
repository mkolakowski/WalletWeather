# Split transactions: one line, several categories

Tracking issue: #402

## Status

| Phase | Apps | Issue | State |
| --- | --- | --- | --- |
| 1. Split lines everywhere | Server, Web, Core, iOS | #400 | Open; waits on open questions 1 to 5 |
| 2. Splitting from CSV import and the bank's lines | Server, Web, iOS | #401 | Open; waits on phase 1 |

Planned 2026-11-28, from roadmap item 9, picked in a whats-next round. Your calls that day: a split is **split lines** under one transaction (not child transactions); the first phase is **everything at once** (server, web, the shared core, the iPhone, households on the iPhone alone, splits on bills, and tags per split line); **splitting straight from CSV import and the bank's lines waits** for phase 2; each phase is checked with **API tests**, plus `swift test` wherever the iPhone changes, as this project's rules already require.

Sessions: may span: phase 1 touches every app and starts by settling five open questions with you. Phase 2 follows its release.

## Agents and tools

| Phase | Main session | Subagents | Why |
| --- | --- | --- | --- |
| 1. Split lines everywhere | Opus | Sonnet: API tests for the split routes and every total that reads categories; Sonnet: answer-key cases for the core; Sonnet: Swift tests and the simulator walk (through `with-simulator.sh`) | A schema change read by reports, budgets, charts, backups, the shared core and the iPhone's own store: many files and one model that must agree everywhere. |
| 2. From CSV and bank lines | Sonnet | Sonnet: API tests | Reuses phase 1's split editor on two existing screens. |

## Open questions

All five block phase 1. `/resolve-open-questions` works through them at its start.

1. **What category does a split transaction show?** Options: "Split" with no category of its own (the lines carry them all); or keep a main category, which the lines then split from. Blocks phase 1.
2. **Must the lines add up to the total?** Options: exactly, or it won't save; or whatever is left over stays in the transaction's own category as a "rest" line. Blocks phase 1.
3. **Where the split editor sits.** On the web: a "Split…" item on the Forecast row's menu, opening a dialog; or lines that open under the row itself. On the iPhone: a section in the transaction's edit sheet; or a sheet of its own. Blocks phase 1.
4. **A split bill marked paid at a different amount.** When a bill's planned $100 (say $60 and $40) is paid at $110, are the lines scaled to match ($66 and $44), or does the difference go to the first or last line? Blocks phase 1 (splits on bills).
5. **Tags on a split transaction.** Do the transaction's own tags still count for the whole amount when its lines have tags of their own, or only the lines' tags? Blocks phase 1 (tags per split line).

## The plan

Today a transaction has one category (`transactions.category_id`), so a $120 grocery run that's really $90 groceries and $30 household counts as $120 of one or the other, and reports and budgets are off by the difference. The roadmap (item 9) calls this the ceiling on categorising accurately.

**The model (your call, 2026-11-28):** a transaction can carry **split lines**, each with a category, an amount, a note and (from phase 1) its own tags. The transaction keeps its full amount, date, account and bank match. Its Forecast row, the running balance and bank sync don't change, because no money moves differently. Everything that adds up by category or tag reads the split lines in place of the transaction's own category when it has them: reports, budgets, the Dashboard's spending chart, category and tag counts, and search.

**Out of scope:** child transactions with their own dates (a split is one line on one day); splitting a transfer; splitting across accounts; a split that changes the balance.

### Phase 1: Split lines everywhere

**Server:** a `transaction_splits` table (transaction, category, amount and note encrypted like the transaction's own fields, position; schema bump), with tags per line through a link table like `transaction_tags`. Splits are read and written with the transaction (`GET`/`POST`/`PATCH` on transactions gain `splits`), checked against open questions 1 and 2. Reports (`_compute_report` by category and by tag), `GET /api/budgets/progress`, the Dashboard's charts, category and tag counts and search count split lines. Backups (`export_user`/`import_user`) carry them, and a backup from before this version still restores. A bill or income (`recurring_transactions`) can carry split lines too. Each date it falls on shows them, and marking a date paid copies them onto the paid line (open question 4).

**Shared core** (`packages/core`, with the iPhone's copy): the forecast rows, `dashboardCharts`, the search rows and the report and budget sums take split lines, with answer-key cases so the server, the web and the iPhone give the same totals.

**Web:** a split editor on a Forecast row (open question 3): add lines, pick each one's category and tags, and see what's left to place. A split row shows "Split" (or its main category, by question 1) with its lines a tap away. The same editor appears on a bill or income in Bills & income.

**iPhone:** shows a split line's lines on Forecast and in the transaction sheet, and edits them there (question 3), against a server or in a household kept on the iPhone alone (`LocalStore`, the iPhone's backups and Copy to server). The UI conventions in `UISourceTests` apply, and each new sheet or state gets a line in `apps/ios/UITests/Screens.swift`.

**You:** answer open questions 1 to 5 at the start.

**Done when:**
- API tests cover the split routes (happy path and errors: lines that don't add up, another person's category, a transfer, a read-only share) and every total above with splits present.
- The core's answer key has split cases that the server tests run.
- `swift test` passes with split cases for the iPhone's own store.
- The full suite passes, and the release is out.

### Phase 2: Splitting from CSV import and the bank's lines

**Server and web:** CSV import's preview lets a row be split before it's committed. A line on the bank's Unmatched list (bank sync or an email alert) can be split as it's matched or kept. A bank line matched to a split bill keeps the bill's lines (question 4's rule).

**iPhone:** the same on the iPhone's Unmatched list and CSV import.

**Done when:** API tests for a split CSV row and a split bank line, `swift test` for the iPhone's import, the full suite passes, and the release is out.
