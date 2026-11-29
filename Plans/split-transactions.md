# Split transactions: one line, several categories

Tracking issue: #402

## Status

| Phase | Apps | Issue | State |
| --- | --- | --- | --- |
| 1. Split lines everywhere | Server, Web, Core, iOS | #400 | Released 2026-11-29 in v1.105.0 (web 1.126.0, schema 44, iOS 0.74.0 not on TestFlight yet) |
| 2. Splitting from CSV import and the bank's lines | Server, Web, iOS | #401 | Released 2026-11-29 in v1.106.0 (web 1.127.0, core 0.7.0, iOS 0.75.0 not on TestFlight yet) |

**Phase 1, built 2026-11-29** (1.105.0, web 1.126.0, schema 44, core 0.6.0, iOS 0.74.0; released as v1.105.0 the same night). Verified by the full server suite (1448 passed, then `test_splits.py`'s 63 tests and the new `splits` answer-key household of 25 cases), `swift test` (580 passed, 25 of them `SplitTests`, and the core's `splits` cases), a build of the iPhone app, and a headless-browser run of the web dialog (split, Rest, save, Split (2) on the row, remove the split). The simulator walk (`/ios-ui-review`, now with `line-editor-split`) hasn't been run yet.

**Phase 2, built 2026-11-29** (1.106.0, web 1.127.0, schema 44 unchanged, core 0.7.0, iOS 0.75.0; released as v1.106.0 the same night). Two calls settled that day ([decision](../docs/dev/decisions/split-transactions.md#2026-11-29-splitting-on-the-unmatched-list-and-matching-a-split-line)): Split… on an Unmatched line also keeps it, and a bank line you split yourself keeps its own parts when matched. Verified by the full server suite (1469 passed, 20 of them new in `test_splits_import.py` and `test_splits_join.py`), `swift test` (591 passed, 11 new in `SplitImportTests`), a build of the iPhone app and a headless-browser run of the web CSV preview (split, edit, import). Not run in a browser or simulator: the web Unmatched list's Split… button and the iPhone's sheets (the walk has a new `settings-unmatched-split` stop).

Planned 2026-11-28, from roadmap item 9, picked in a whats-next round. Your calls that day: a split is **split lines** under one transaction (not child transactions); the first phase is **everything at once** (server, web, the shared core, the iPhone, households on the iPhone alone, splits on bills, and tags per split line); **splitting straight from CSV import and the bank's lines waits** for phase 2; each phase is checked with **API tests**, plus `swift test` wherever the iPhone changes, as this project's rules already require.

Sessions: may span: phase 1 touches every app (its five questions were settled 2026-11-28). Phase 2 follows its release.

## Agents and tools

| Phase | Main session | Subagents | Why |
| --- | --- | --- | --- |
| 1. Split lines everywhere | Opus | Sonnet: API tests for the split routes and every total that reads categories; Sonnet: answer-key cases for the core; Sonnet: Swift tests and the simulator walk (through `with-simulator.sh`) | A schema change read by reports, budgets, charts, backups, the shared core and the iPhone's own store: many files and one model that must agree everywhere. |
| 2. From CSV and bank lines | Sonnet | Sonnet: API tests | Reuses phase 1's split editor on two existing screens. |

## Open questions

None. Questions 1 to 5 were settled 2026-11-28 ([decision](../docs/dev/decisions/split-transactions.md#2026-11-28-open-questions-1-to-5)):

1. ~~**What category does a split transaction show?**~~ "Split (n)", with no category of its own; the lines carry them all.
2. ~~**Must the lines add up to the total?**~~ Exactly, or it won't save; the editor shows what's left to place.
3. ~~**Where the split editor sits.**~~ Web: "Split…" on the Forecast row's menu opens a dialog (and the same on a bill in Bills & income). iPhone: a Split section in the edit sheet, under Category.
4. ~~**A split bill marked paid at a different amount.**~~ The lines are scaled to match, each keeping its share; any odd cent goes on the largest line.
5. ~~**Tags on a split transaction.**~~ Both count: the transaction's tags cover the whole amount, and a line's tags its own amount.

## The plan

Today a transaction has one category (`transactions.category_id`), so a $120 grocery run that's really $90 groceries and $30 household counts as $120 of one or the other, and reports and budgets are off by the difference. The roadmap (item 9) calls this the ceiling on categorising accurately.

**The model (your call, 2026-11-28):** a transaction can carry **split lines**, each with a category, an amount, a note and (from phase 1) its own tags. The transaction keeps its full amount, date, account and bank match. Its Forecast row, the running balance and bank sync don't change, because no money moves differently. Everything that adds up by category or tag reads the split lines in place of the transaction's own category when it has them: reports, budgets, the Dashboard's spending chart, category and tag counts, and search.

**Out of scope:** child transactions with their own dates (a split is one line on one day); splitting a transfer; splitting across accounts; a split that changes the balance.

### Phase 1: Split lines everywhere

**Server:** a `transaction_splits` table (transaction, category, amount and note encrypted like the transaction's own fields, position; schema bump), with tags per line through a link table like `transaction_tags`. Splits are read and written with the transaction (`GET`/`POST`/`PATCH` on transactions gain `splits`), checked against open questions 1 and 2. Reports (`_compute_report` by category and by tag), `GET /api/budgets/progress`, the Dashboard's charts, category and tag counts and search count split lines. Backups (`export_user`/`import_user`) carry them, and a backup from before this version still restores. A bill or income (`recurring_transactions`) can carry split lines too. Each date it falls on shows them, and marking a date paid copies them onto the paid line (open question 4).

**Shared core** (`packages/core`, with the iPhone's copy): the forecast rows, `dashboardCharts`, the search rows and the report and budget sums take split lines, with answer-key cases so the server, the web and the iPhone give the same totals.

**Web:** a split editor on a Forecast row (open question 3): add lines, pick each one's category and tags, and see what's left to place. A split row shows "Split" (or its main category, by question 1) with its lines a tap away. The same editor appears on a bill or income in Bills & income.

**iPhone:** shows a split line's lines on Forecast and in the transaction sheet, and edits them there (question 3), against a server or in a household kept on the iPhone alone (`LocalStore`, the iPhone's backups and Copy to server). The UI conventions in `UISourceTests` apply, and each new sheet or state gets a line in `apps/ios/UITests/Screens.swift`.

**You:** nothing up front; the five questions were answered 2026-11-28. Try a split on your instance after the release.

**Done when:**
- API tests cover the split routes (happy path and errors: lines that don't add up, another person's category, a transfer, a read-only share) and every total above with splits present.
- The core's answer key has split cases that the server tests run.
- `swift test` passes with split cases for the iPhone's own store.
- The full suite passes, and the release is out.

### Phase 2: Splitting from CSV import and the bank's lines

**Server and web:** CSV import's preview lets a row be split before it's committed. A line on the bank's Unmatched list (bank sync or an email alert) can be split as it's matched or kept. A bank line matched to a split bill keeps the bill's lines (question 4's rule).

**iPhone:** the same on the iPhone's Unmatched list and CSV import.

**Done when:** API tests for a split CSV row and a split bank line, `swift test` for the iPhone's import, the full suite passes, and the release is out.
