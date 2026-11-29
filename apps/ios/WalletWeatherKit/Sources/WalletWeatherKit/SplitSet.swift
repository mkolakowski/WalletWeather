import Foundation

/// A set of split lines being edited away from a Forecast line (#401): a CSV
/// row in the import's preview, or a line on the Unmatched list. The lines
/// add up to `total` exactly, there are two or more, none is zero, as the
/// editor's (`LineDraft`) and the server's. Amounts are typed without a sign;
/// the row's own sign goes on when they're sent.
public struct SplitSetDraft: Sendable, Equatable {
    /// What the lines must add up to, signed.
    public let total: Decimal
    public var splits: [SplitDraft]
    /// The lines it opened with, to tell whether anything was typed since
    /// (#404): until then a problem is shown as a hint, not an error.
    public let started: [SplitDraft]

    public init(total: Decimal, categoryId: Int?, existing: [SplitLine] = []) {
        self.total = total
        if existing.isEmpty {
            splits = [SplitDraft(id: 0, categoryId: categoryId, amountText: amountString(abs(total))),
                      SplitDraft(id: 1, categoryId: nil, amountText: "")]
        } else {
            splits = existing.enumerated().map { i, ln in
                SplitDraft(id: i, categoryId: ln.categoryId, categoryName: ln.categoryName,
                           amountText: amountString(abs(ln.amount.amount)), note: ln.note ?? "",
                           tagIds: (ln.tags ?? []).map(\.id))
            }
        }
        started = splits
    }

    /// Whether a line was changed since the sheet opened.
    public var touched: Bool { splits != started }

    /// What's still to place (negative when the lines come to more).
    public var left: Decimal {
        splits.reduce(Money(abs(total)).amount) { $0 - Money($1.amount ?? 0).amount }
    }

    /// Why it can't be saved yet, or nil.
    public var problem: String? {
        if splits.count < 2 { return "A split needs two or more lines." }
        if splits.count > LineDraft.splitLinesMax { return "A split can have up to \(LineDraft.splitLinesMax) lines." }
        if splits.contains(where: { ($0.amount ?? 0) == 0 }) { return "Give every split line an amount, or remove it." }
        if splits.contains(where: { $0.note.count > 256 }) { return "A split line's note can be up to 256 characters." }
        let left = left
        if left > 0 { return "\(Money(left).formatted) left to place." }
        if left < 0 { return "The split lines come to \(Money(-left).formatted) more than the amount." }
        return nil
    }

    public mutating func addSplitLine() {
        let rest = left
        splits.append(SplitDraft(id: (splits.map(\.id).max() ?? -1) + 1, categoryId: nil,
                                 amountText: rest > 0 ? amountString(rest) : ""))
    }

    /// A line takes what's left to place.
    public mutating func giveRest(to id: Int) {
        guard let i = splits.firstIndex(where: { $0.id == id }) else { return }
        splits[i].amountText = amountString(max(0, (splits[i].amount ?? 0) + left))
    }

    /// The lines as they're sent, with the total's sign.
    public var bodies: [SplitBody] {
        let sign: Decimal = total < 0 ? -1 : 1
        return splits.map { ln in
            let note = ln.note.trimmingCharacters(in: .whitespacesAndNewlines)
            return SplitBody(categoryId: ln.categoryId, amount: SplitBody.number(sign * abs(ln.amount ?? 0)),
                             note: note.isEmpty ? nil : note, tagIds: ln.tagIds)
        }
    }
}
