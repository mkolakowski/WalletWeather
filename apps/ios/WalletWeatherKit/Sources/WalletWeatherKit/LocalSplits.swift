import Foundation
import SwiftData

/// Split lines in a household kept on this iPhone (#400, decided
/// 2026-11-28; the server's app/splits.py). A line or a bill keeps its split
/// lines as JSON in `splitsJSON`; they reach the core as the server hands
/// them over (`splits` on a row only when it has lines), so the numbers
/// agree with a server's.
///
/// - A split line has no category of its own; its lines add up to its
///   amount exactly, two or more of them, none zero.
/// - A line saved from a split bill starts with the bill's lines, scaled to
///   what was paid (the core's `scaleSplits`: each keeps its share, rounded
///   to the cent, any odd cent on the largest).
/// - A line's amount changed without new lines given scales its lines.
extension LocalServer {
    /// One split line as the store keeps it.
    struct StoredSplit: Codable, Equatable {
        var categoryID: Int?
        var amount: Double
        var note: String?
        var tagIDs: [Int]

        enum CodingKeys: String, CodingKey {
            case amount, note
            case categoryID = "category_id", tagIDs = "tag_ids"
        }
    }

    static let splitLinesMax = 50

    static func storedSplits(_ json: String?) -> [StoredSplit] {
        guard let json, let data = json.data(using: .utf8),
              let lines = try? JSONDecoder().decode([StoredSplit].self, from: data) else { return [] }
        return lines
    }

    static func splitsJSON(_ lines: [StoredSplit]) -> String? {
        guard !lines.isEmpty, let data = try? JSONEncoder().encode(lines) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// The lines as the core takes them (forecast._line_row's `splits`), or
    /// nil for an item that isn't split.
    func splitRows(_ json: String?, _ categories: [Int: LocalCategory], tags: TagIndex) -> [[String: Any]]? {
        let lines = Self.storedSplits(json)
        guard !lines.isEmpty else { return nil }
        return lines.map { ln in
            let category = ln.categoryID.flatMap { categories[$0] }
            return [
                "category_id": ln.categoryID as Any? ?? NSNull(),
                "category_name": category?.name as Any? ?? NSNull(),
                "category_color": category?.color as Any? ?? NSNull(),
                "amount": ln.amount,
                "note": ln.note as Any? ?? NSNull(),
                "tags": ln.tagIDs.compactMap { tags.tags[$0] },
            ]
        }
    }

    /// Whole cents, rounded half away from zero, as the core counts them.
    static func cents(_ value: Double) -> Int {
        let c = (abs(value) * 100).rounded(.toNearestOrAwayFromZero)
        return value < 0 ? -Int(c) : Int(c)
    }

    /// A body's `splits`: nil when it has none (leave them), [] to un-split,
    /// or the checked lines. They must add up to `total` exactly.
    func readSplits(_ body: [String: Any], total: Double, _ context: ModelContext) throws -> [StoredSplit]? {
        guard let value = body["splits"], !(value is NSNull) else { return nil }
        guard let items = value as? [Any] else { throw Problem.invalid("splits must be a list") }
        if items.isEmpty { return [] }
        if items.count == 1 { throw Problem.invalid("A split needs two or more lines") }
        if items.count > Self.splitLinesMax { throw Problem.invalid("A split can have at most \(Self.splitLinesMax) lines") }
        let known = try categoryIDs(context)
        let tagsKnown = Set(try context.fetch(FetchDescriptor<LocalTag>()).map(\.id))
        var lines: [StoredSplit] = []
        for item in items {
            guard let ln = item as? [String: Any] else { throw Problem.invalid("Each split line must be an object") }
            guard let amount = (ln["amount"] as? NSNumber)?.doubleValue, amount.isFinite, abs(amount) <= 1e12 else {
                throw Problem.invalid("A split line needs an amount")
            }
            if Self.cents(amount) == 0 { throw Problem.invalid("A split line can't be zero") }
            let category = (ln["category_id"] as? NSNumber)?.intValue
            if let category, !known.contains(category) { throw Problem.notFound("Category not found") }
            var tagIDs: [Int] = []
            for case let tag as NSNumber in ln["tag_ids"] as? [Any] ?? [] {
                guard tagsKnown.contains(tag.intValue) else { throw Problem.notFound("Tag not found") }
                if !tagIDs.contains(tag.intValue) { tagIDs.append(tag.intValue) }
            }
            var note = (ln["note"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
            if let text = note, text.count > Self.notesMax { throw Problem.invalid("A split line's note is longer than \(Self.notesMax) characters") }
            if note?.isEmpty == true { note = nil }
            lines.append(StoredSplit(categoryID: category, amount: amount, note: note, tagIDs: tagIDs))
        }
        let left = Self.cents(total) - lines.reduce(0) { $0 + Self.cents($1.amount) }
        if left != 0 {
            throw Problem.invalid(String(format: "The split lines must add up to the amount (%+.2f left to place)", Double(left) / 100))
        }
        return lines
    }

    private func categoryIDs(_ context: ModelContext) throws -> Set<Int> {
        Set(try context.fetch(FetchDescriptor<LocalCategory>()).map(\.id))
    }

    /// The lines scaled to add up to `total`, each keeping its share (the
    /// core's `scaleSplits`). Lines that already add up come back as they are.
    func scaled(_ lines: [StoredSplit], to total: Double) throws -> [StoredSplit] {
        guard !lines.isEmpty, lines.reduce(0, { $0 + Self.cents($1.amount) }) != Self.cents(total) else { return lines }
        let amounts = try run("scaleSplits", ["amounts": lines.map(\.amount), "total": total]) as? [Any] ?? []
        guard amounts.count == lines.count else { return lines }
        return zip(lines, amounts).map { ln, value in
            var out = ln
            out.amount = (value as? NSNumber)?.doubleValue ?? ln.amount
            return out
        }
    }

    /// A PATCH's or POST's split lines for a line (#400): given, they replace
    /// its own ([] un-splits it, keeping the category sent); left out, a
    /// split line stays split without a category, its lines scaled to the
    /// amount. A line saved from a split bill starts with the bill's.
    func applySplits(_ line: LocalTransaction, _ body: [String: Any], creating: Bool, _ context: ModelContext) throws {
        if let given = try readSplits(body, total: line.amount, context) {
            if !given.isEmpty, line.transferID != nil { throw Problem.invalid("A transfer can't be split") }
            line.splitsJSON = Self.splitsJSON(given)
        } else if creating, let rid = line.recurringID,
                  let rec = try context.fetch(FetchDescriptor<LocalRecurring>(predicate: #Predicate { $0.id == rid })).first {
            line.splitsJSON = Self.splitsJSON(try scaled(Self.storedSplits(rec.splitsJSON), to: line.amount))
        } else if !creating {
            line.splitsJSON = Self.splitsJSON(try scaled(Self.storedSplits(line.splitsJSON), to: line.amount))
        }
        if line.splitsJSON != nil { line.categoryID = nil }
    }

    /// The same for a bill or income.
    func applySplits(_ rec: LocalRecurring, _ body: [String: Any], creating: Bool, _ context: ModelContext) throws {
        if let given = try readSplits(body, total: rec.amount, context) {
            rec.splitsJSON = Self.splitsJSON(given)
        } else if !creating {
            rec.splitsJSON = Self.splitsJSON(try scaled(Self.storedSplits(rec.splitsJSON), to: rec.amount))
        }
        if rec.splitsJSON != nil { rec.categoryID = nil }
    }

    /// A bill's date paid by the bank (`payBill`): the bill's lines, scaled
    /// to what was paid.
    func copyBillSplits(_ rec: LocalRecurring, to line: LocalTransaction) throws {
        line.splitsJSON = Self.splitsJSON(try scaled(Self.storedSplits(rec.splitsJSON), to: line.amount))
        if line.splitsJSON != nil { line.categoryID = nil }
    }
}
