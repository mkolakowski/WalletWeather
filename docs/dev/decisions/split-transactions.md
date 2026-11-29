# Split transactions

Decisions for [`Plans/split-transactions.md`](../../../Plans/split-transactions.md) (tracking issue #402).

## 2026-11-28: the model, the first slice, and what waits

**Decided:** 2026-11-28, by Matthew. **Status:** accepted.

**The questions:** how a split is stored, how big the first phase is, what waits, and how a phase is checked.

**Options considered:**
- Model: split lines under one transaction; or child transactions under a hidden parent (the roadmap's idea).
- First slice: web and server, usable; the smallest (API and reports only); everything at once.
- What waits: the iPhone; splits on bills; tags per split line; splitting from CSV import and bank lines.
- Checks: API tests; answer-key tests; a headless browser; a try on the instance.

**The decision:**
- **Model:** split lines. The transaction keeps its amount, date, account and bank match, so the balance and bank sync don't change.
- **First slice:** everything at once in phase 1: server, web, the shared core, the iPhone (households on the iPhone alone included), splits on bills, and tags per line.
- **What waits:** only splitting straight from CSV import and the bank's lines, which is phase 2.
- **Checks:** API tests, plus `swift test` where the iPhone changes, as the project's rules already require.

## 2026-11-28: open questions 1 to 5

**Decided:** 2026-11-28, by Matthew. **Status:** accepted. Settles all five of the plan's open questions, which blocked phase 1 (#400).

1. **What category a split transaction shows:** "Split (n)", with no category of its own. The lines carry every category. Splitting clears the transaction's own category, and un-splitting asks for one again. Turned down: keeping a main category the lines split parts off.
2. **Whether lines must add up:** exactly. It won't save until the lines add up to the total. The editor shows what's left to place, and a line can take the rest. Turned down: leaving the rest unsplit.
3. **Where the editor sits:**
   - **On the web:** "Split…" on the Forecast row's menu opens a dialog with the lines (category, amount, note, tags, remove), "Add a line", what's left to place, and Cancel and Save. The same dialog serves a bill in Bills & income. Turned down: lines unfolding under the row.
   - **On the iPhone:** a Split section in the transaction's edit sheet, under Category, with a row per line, "Add a line" and what's left to place. Turned down: a sheet of its own.
4. **A split bill paid at a different amount:** the lines are scaled to match. Each keeps its share, rounded to the cent, with any odd cent on the largest line (planned $60 + $40, paid $110, gives $66 + $44). Turned down: the difference going to the last line; asking each time.
5. **Tags on a split transaction:** both count. The transaction's own tags cover the whole amount, and a line's tags add to that line's amount only. Turned down: moving everything onto the lines.

**What it changes:** phase 1 (#400) builds on these answers and has nothing left to wait for.
