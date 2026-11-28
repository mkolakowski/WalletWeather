# Calendar links

Decisions made for roadmap item 20, an iCal feed for bills (#397).

## 2026-11-28: what each link carries

**Decided:** 2026-11-28, by Matthew. **Status:** accepted.

**The questions:** a calendar app subscribes to a secret link without signing in, and the calendar provider keeps a copy. Should events show amounts? Which items go in? How far ahead? Should a date already marked paid stay?

**Options considered:**
- Amounts: names only; names and amounts; a choice per link.
- Items: bills and income; bills only; accounts picked per link.
- How far: 30 days, 90 days or a year.
- Paid dates: keep them, marked paid; drop them.

**The decision:** every choice is made per link, when the link is made. That covers the accounts it carries, whether events show amounts, how far ahead it reaches, and whether paid dates stay, marked paid, or drop out.

**What it changes:** `GET`/`POST /api/calendar-feeds`, `DELETE /api/calendar-feeds/{id}` and the public `GET /calendar/{token}.ics`; schema 43 adds `calendar_feeds`. Shipped in 1.104.0 (web 1.125.0).

**Set while building, not asked:**
- How far ahead offers 30 days, 90 days (the default) or a year. Every link also carries the last 30 days, so a bill just missed still shows.
- Amounts start off, and paid dates start kept.
- A person may have up to 20 links. Each is shown once, stored only as a SHA-256, and revoked by deleting it.
- Making a link needs a browser sign-in. Any password reset revokes all of a person's links, as it stops their API tokens.
- The feed has one all-day event per date a bill or income falls on. The event names the item and its account, and a paid one starts "✓ Paid". Apps are asked to refresh it every 6 hours.
- An account the person can no longer see drops out of their links on its own.
- The panel sits in Settings → Sharing.
