import SwiftUI
import WalletWeatherKit

/// Splitting a CSV row in the import's preview, or a line on the Unmatched
/// list (#401, decided 2026-11-29): the lines of a `SplitSetDraft` in a
/// sheet, the same rows as the line editor's Split section, with what's left
/// to place. Save waits until the lines add up to the amount.
struct SplitSetSheet: View {
    @Environment(\.dismiss) private var dismiss
    let name: String
    /// The date and what it's for, under the name.
    let detail: String
    let categories: [TransactionCategory]
    @State var draft: SplitSetDraft
    /// Keeps the lines; throws to say why not.
    let onSave: ([SplitBody]) async throws -> Void
    /// A row that's split already can be put back (CSV rows only).
    var onRemove: (() -> Void)?

    @State private var saving = false
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach($draft.splits) { $split in
                        SplitLineRow(split: $split, categories: choices(split)) { draft.giveRest(to: split.id) }
                    }
                    .onDelete { draft.splits.remove(atOffsets: $0) }
                    Button {
                        draft.addSplitLine()
                    } label: {
                        Label("Add a line", systemImage: "plus")
                    }
                    .disabled(draft.splits.count >= LineDraft.splitLinesMax)
                } header: {
                    Text("\(name), \(detail)")
                } footer: {
                    footer
                }
                if let problem { Section { Text(problem).foregroundStyle(Palette.bad) } }
                if let onRemove {
                    Section {
                        Button("Remove the split", role: .destructive) {
                            onRemove()
                            dismiss()
                        }
                        .foregroundStyle(Palette.bad)
                    }
                }
            }
            .navigationTitle("Split")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { Task { await save() } }
                        .prominentButton()
                        .disabled(saving || draft.problem != nil)
                }
            }
            .disabled(saving)
        }
    }

    @ViewBuilder
    private var footer: some View {
        if let message = draft.problem {
            // A hint until something's typed, an error after, as in the line editor (#404).
            Text(message).foregroundStyle(draft.touched ? Palette.bad : .secondary)
        } else {
            Text("Every cent is placed.")
        }
    }

    /// Your categories, plus a line's own when it isn't one of them (a line
    /// on an account someone shares with you carries theirs).
    private func choices(_ split: SplitDraft) -> [TransactionCategory] {
        guard let id = split.categoryId, !categories.contains(where: { $0.id == id }) else { return categories }
        return categories + [TransactionCategory(id: id, name: split.categoryName ?? "Its category", color: nil)]
    }

    private func save() async {
        saving = true
        defer { saving = false }
        do {
            try await onSave(draft.bodies)
            dismiss()
        } catch {
            problem = AppModel.describe(error)
        }
    }
}
