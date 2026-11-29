"""Split lines: one transaction (or bill) across several categories (#400,
Plans/split-transactions.md; decided 2026-11-28 in
docs/dev/decisions/split-transactions.md).

- A transaction keeps its amount, dates, account and bank match; its split
  lines each carry a category, an amount, a note and their own tags.
- A split transaction has no category of its own ("Split (n)"), and its
  lines add up to its amount exactly, or it won't save.
- A bill or income can carry split lines too: each date it falls on shows
  them, and a paid date gets a copy scaled to what was paid, each line
  keeping its share, rounded to the cent, with any odd cent on the largest
  line ($60 + $40 paid at $110 gives $66 + $44). The shared core's
  `scaleSplits` does the same for the iPhone app.
- The transaction's tags cover its whole amount; a line's tags its own.

Totals by category or tag read the lines in place of the transaction's own
category (the core's forecast rows carry them as `splits`).
"""
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .db import (Category, RecurringSplit, RecurringSplitTag, Tag, TransactionSplit,
                 TransactionSplitTag)

SPLIT_LINES_MAX = 50
CENT = Decimal("0.01")

# (line model, its owner's id column name, tag link model)
KINDS = {
    "transaction": (TransactionSplit, "transaction_id", TransactionSplitTag),
    "recurring": (RecurringSplit, "recurring_id", RecurringSplitTag),
}


def _dec(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def scale(amounts: list, total) -> list[Decimal]:
    """Each line's amount scaled so they add up to `total`, each keeping its
    share rounded to the cent (half away from zero), with whatever is left
    on the largest line (the first of equals). Lines that already add up
    come back as they are."""
    amounts = [_dec(a) for a in amounts]
    total = _dec(total)
    if not amounts or sum(amounts) == total:
        return amounts
    base = sum(amounts)
    if base == 0:
        out = [Decimal("0")] * len(amounts)
    else:
        out = [(a * total / base).quantize(CENT, rounding=ROUND_HALF_UP) for a in amounts]
    largest = max(range(len(amounts)), key=lambda i: (abs(amounts[i]), -i))
    out[largest] += total - sum(out)
    return out


def check_lines(lines: list, total) -> None:
    """The rules a set of split lines must meet before it's saved: two or
    more lines (none splits nothing), none of them zero, adding up to the
    amount exactly. 400 with what's wrong otherwise."""
    if len(lines) == 1:
        raise HTTPException(400, "A split needs two or more lines")
    if len(lines) > SPLIT_LINES_MAX:
        raise HTTPException(400, f"A split can have at most {SPLIT_LINES_MAX} lines")
    amounts = [_dec(ln.amount) for ln in lines]
    if any(a == 0 for a in amounts):
        raise HTTPException(400, "A split line can't be zero")
    left = _dec(total) - sum(amounts)
    if left != 0:
        raise HTTPException(400, f"The split lines must add up to the amount ({left:+.2f} left to place)")


def _existing(db: Session, kind: str, owner_id: int) -> tuple[set, set]:
    """The categories and tags already on an item's lines: a person editing
    a shared account may keep them (they're the owner's), as with a line's
    own category (#88)."""
    model, key, link = KINDS[kind]
    rows = db.query(model).filter(getattr(model, key) == owner_id).all()
    cats = {r.category_id for r in rows if r.category_id is not None}
    tags = {tid for (tid,) in db.query(link.tag_id).filter(link.split_id.in_([r.id for r in rows] or [0]))}
    return cats, tags


def apply(db: Session, user, kind: str, owner, lines: list | None, total, keep_category=None) -> None:
    """Replace an item's split lines (None leaves them; [] un-splits it).
    `lines` are SplitIn models; `total` the item's amount, which they must
    add up to. Each category and tag must be the user's own, or one the
    item's lines (or its own category, `keep_category`) already carry.
    Splitting clears the item's own category. The caller commits."""
    if lines is None:
        return
    if lines:
        check_lines(lines, total)
    model, key, link = KINDS[kind]
    kept_cats, kept_tags = _existing(db, kind, owner.id)
    if keep_category is not None:
        kept_cats.add(keep_category)
    for ln in lines:
        if ln.category_id is not None and ln.category_id not in kept_cats:
            cat = db.get(Category, ln.category_id)
            if not cat or cat.owner_id != user.id:
                raise HTTPException(404, "Category not found")
        for tid in ln.tag_ids or []:
            if tid not in kept_tags:
                tag = db.get(Tag, tid)
                if not tag or tag.owner_id != user.id:
                    raise HTTPException(404, "Tag not found")
    _replace(db, kind, owner.id, [(ln.category_id, _dec(ln.amount), ln.note, list(dict.fromkeys(ln.tag_ids or [])))
                                  for ln in lines])
    if lines:
        owner.category_id = None


def _replace(db: Session, kind: str, owner_id: int, rows: list) -> None:
    """Swap an item's lines for `rows` [(category_id, amount, note, tag_ids)]."""
    model, key, link = KINDS[kind]
    for old in db.query(model).filter(getattr(model, key) == owner_id).all():
        db.delete(old)
    db.flush()
    for pos, (cat_id, amount, note, tag_ids) in enumerate(rows):
        line = model(category_id=cat_id, position=pos, **{key: owner_id})
        line.amount = amount
        line.note = (note or "").strip() or None
        db.add(line)
        db.flush()
        for tid in tag_ids:
            db.add(link(split_id=line.id, tag_id=tid))


def lines_of(db: Session, kind: str, ids: list[int]) -> dict[int, list[dict]]:
    """{item id: its split lines in order} for a batch of transactions or
    bills, each {category_id, category_name, category_color, amount, note,
    tags [{id, name, color}] in name order}. Items with no lines are left
    out."""
    model, key, link = KINDS[kind]
    ids = [i for i in ids if i is not None]
    if not ids:
        return {}
    rows = (db.query(model).filter(getattr(model, key).in_(ids))
            .order_by(getattr(model, key), model.position, model.id).all())
    if not rows:
        return {}
    tags: dict[int, list] = {}
    for sid, tid, name, color in (
            db.query(link.split_id, Tag.id, Tag.name, Tag.color).join(Tag, Tag.id == link.tag_id)
            .filter(link.split_id.in_([r.id for r in rows])).order_by(Tag.name, Tag.id)):
        tags.setdefault(sid, []).append({"id": tid, "name": name, "color": color})
    out: dict[int, list] = {}
    for r in rows:
        out.setdefault(getattr(r, key), []).append({
            "category_id": r.category_id,
            "category_name": r.category.name if r.category else None,
            "category_color": r.category.color if r.category else None,
            "amount": float(r.amount),
            "note": r.note,
            "tags": tags.get(r.id, []),
        })
    return out


def _raw(db: Session, kind: str, owner_id: int) -> list:
    """[(category_id, amount, note, tag_ids)] for an item's lines, in order."""
    model, key, link = KINDS[kind]
    rows = (db.query(model).filter(getattr(model, key) == owner_id)
            .order_by(model.position, model.id).all())
    out = []
    for r in rows:
        tag_ids = [tid for (tid,) in db.query(link.tag_id).filter(link.split_id == r.id).order_by(link.tag_id)]
        out.append((r.category_id, r.amount, r.note, tag_ids))
    return out


def copy_from_recurring(db: Session, rec_id: int, t, total) -> None:
    """A line saved from a bill or income starts with the bill's split
    lines, scaled to `total` (what was paid; open question 4), and so
    without a category of its own. Needs t.id."""
    rows = _raw(db, "recurring", rec_id)
    if not rows:
        return
    amounts = scale([r[1] for r in rows], total)
    _replace(db, "transaction", t.id, [(c, a, n, tg) for (c, _, n, tg), a in zip(rows, amounts)])
    t.category_id = None


def rescale(db: Session, kind: str, owner, total) -> None:
    """After an item's amount changed without new lines being given, scale
    its lines to the new amount (each keeping its share)."""
    rows = _raw(db, kind, owner.id)
    if not rows or sum(r[1] for r in rows) == _dec(total):
        return
    amounts = scale([r[1] for r in rows], total)
    _replace(db, kind, owner.id, [(c, a, n, tg) for (c, _, n, tg), a in zip(rows, amounts)])


def has_lines(db: Session, kind: str, owner_id: int) -> bool:
    model, key, _ = KINDS[kind]
    return db.query(model.id).filter(getattr(model, key) == owner_id).first() is not None


def clear(db: Session, kind: str, owner_id: int) -> None:
    _replace(db, kind, owner_id, [])


# ---------- Totals: a split row counts as its lines ----------
# The forecast rows (from the shared core) carry a split line's lines as
# `splits`. Everything that adds up by category or tag reads a row as its
# pieces: one per line, each with the line's category, the row's tags plus
# the line's own, and the line's share of the row's planned and actual
# amounts. The core's `rowPieces` does the same for the Dashboard's charts.

def _cents(x: float) -> int:
    """x in cents, rounded half away from zero (as the core rounds)."""
    c = abs(x) * 100
    whole = int(c)
    if c - whole >= 0.5:
        whole += 1
    return -whole if x < 0 else whole


def _share_cents(amounts: list[int], total: int) -> list[int]:
    """`scale` in whole cents, on integers, so the core gets the same."""
    base = sum(amounts)
    if base == total:
        return list(amounts)
    out = []
    for a in amounts:
        num = a * total
        if base == 0:
            out.append(0)
            continue
        q, r = divmod(abs(num), abs(base))
        if 2 * r >= abs(base):
            q += 1
        out.append(q if (num >= 0) == (base > 0) else -q)
    largest = max(range(len(amounts)), key=lambda i: (abs(amounts[i]), -i))
    out[largest] += total - sum(out)
    return out


def shares(lines: list[dict], total: float | None) -> list[float | None]:
    """Each line's part of `total` (a row's planned or actual amount): the
    lines' own amounts when they add up to it to the cent, which is nearly
    always, otherwise scaled to it."""
    if total is None:
        return [None] * len(lines)
    amounts = [ln["amount"] for ln in lines]
    if _cents(sum(amounts)) == _cents(total):
        return amounts
    return [c / 100 for c in _share_cents([_cents(a) for a in amounts], _cents(total))]


def row_pieces(row: dict) -> list[dict]:
    """A forecast row as the pieces totals count: {category, category_id,
    tags, forecast_amount, actual_amount}. A row that isn't split is one
    piece, itself."""
    lines = row.get("splits") or []
    if not lines:
        return [{"category": row.get("category"), "category_id": row.get("category_id"),
                 "tags": row.get("tags") or [], "forecast_amount": row.get("forecast_amount"),
                 "actual_amount": row.get("actual_amount")}]
    f = shares(lines, row.get("forecast_amount"))
    a = shares(lines, row.get("actual_amount"))
    own = row.get("tags") or []
    out = []
    for i, ln in enumerate(lines):
        seen = {t["id"] for t in own}
        tags = list(own) + [t for t in ln.get("tags") or [] if t["id"] not in seen]
        out.append({"category": ln.get("category_name"), "category_id": ln.get("category_id"),
                    "tags": tags, "forecast_amount": f[i], "actual_amount": a[i]})
    return out


# ---------- Moving lines between items (#401) ----------

def copy_lines(db: Session, from_kind: str, from_id: int, to_kind: str, to_id: int) -> None:
    """Replace one item's split lines with a copy of another's (a bank line
    you split, then matched to a bill's date: its own lines win). Both must
    have ids."""
    _replace(db, to_kind, to_id, _raw(db, from_kind, from_id))


def lines_json(db: Session, kind: str, owner_id: int) -> list[dict]:
    """An item's split lines as plain JSON, to keep on a joined line so
    undoing the join brings them back: [{category_id, amount, note,
    tag_ids}] with the amount as text."""
    return [{"category_id": c, "amount": str(a), "note": n, "tag_ids": list(t)}
            for c, a, n, t in _raw(db, kind, owner_id)]


def restore_json(db: Session, kind: str, owner, data) -> bool:
    """Give an item the lines `lines_json` kept (needs owner.id), leaving out
    a category or tag that's gone since and refusing a set that no longer
    adds up to the item's amount. True when the lines went on."""
    if not isinstance(data, list) or not 2 <= len(data) <= SPLIT_LINES_MAX:
        return False
    cats = {i for (i,) in db.query(Category.id)}
    tags = {i for (i,) in db.query(Tag.id)}
    rows = []
    try:
        for ln in data:
            cat = ln.get("category_id")
            rows.append((cat if cat in cats else None, Decimal(str(ln["amount"])), ln.get("note"),
                         [t for t in ln.get("tag_ids") or [] if t in tags]))
    except (AttributeError, KeyError, TypeError, ArithmeticError, ValueError):
        return False
    if any(r[1] == 0 for r in rows) or sum(r[1] for r in rows) != owner.amount:
        return False
    _replace(db, kind, owner.id, rows)
    owner.category_id = None
    return True
