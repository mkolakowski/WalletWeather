import SwiftUI
import WalletWeatherKit

/// A line open in the editor, with what's been typed. It lives in the page
/// that opened it, not in the editor, so closing or opening the Duo
/// mid-edit keeps it: a sheet on the front screen, the right half open.
struct OpenLine: Identifiable, Equatable {
    let line: ForecastLine
    let account: Account
    let editable: Bool
    /// A transfer's lines aren't changed one by one, but a person who can
    /// edit the account may delete the transfer (#246) or change it whole
    /// (#324).
    let canDeleteTransfer: Bool
    /// The same person may also change it (Change transfer, #324), in the
    /// app's own Move money form.
    var canChangeTransfer: Bool { canDeleteTransfer }
    var draft: LineDraft
    var id: String { line.id }

    init(_ line: ForecastLine, account: Account, editable: Bool, today: LocalDay = .today()) {
        self.line = line
        self.account = account
        self.editable = editable && line.canEdit(onEditableAccount: true)
        canDeleteTransfer = editable && line.isTransfer && line.transactionId != nil
        draft = LineDraft(line, today: today)
    }
}

/// A binding to what's inside an optional, for the sheet or pane that shows
/// it; nil when there's nothing to show. SwiftUI's own `Binding($open)` does
/// the same but force-unwraps when it's read, and it is read once more after
/// `open` becomes nil, while the sheet is still going away: closing an editor
/// stopped the app (#357). This one answers that last read with the value it
/// was made with, and ignores a write that arrives after the close.
@MainActor
func lasting<Value>(_ base: Binding<Value?>) -> Binding<Value>? {
    guard let last = base.wrappedValue else { return nil }
    return Binding(get: { base.wrappedValue ?? last },
                   set: { if base.wrappedValue != nil { base.wrappedValue = $0 } })
}

extension View {
    /// On a compact width (any iPhone, the Duo closed) the open line is a
    /// sheet. On a regular width the page shows it in its right half
    /// instead, and the sheet steps aside without closing the line.
    func lineEditorSheet(_ open: Binding<OpenLine?>, categories: [TransactionCategory],
                         onSaved: @escaping () async -> Void) -> some View {
        modifier(LineEditorSheet(open: open, categories: categories, onSaved: onSaved))
    }
}

private struct LineEditorSheet: ViewModifier {
    @Environment(\.horizontalSizeClass) private var sizeClass
    @Binding var open: OpenLine?
    let categories: [TransactionCategory]
    let onSaved: () async -> Void

    func body(content: Content) -> some View {
        content.sheet(isPresented: Binding(
            get: { open != nil && sizeClass != .regular },
            // Only a swipe down on the front screen closes the line; the
            // sheet going away because the Duo opened keeps it.
            set: { if !$0 && sizeClass != .regular { open = nil } })) {
            if let binding = lasting($open) {
                LineEditor(open: binding, categories: categories, onClose: { open = nil }, onSaved: onSaved)
                    .presentationDetents([.large])
            }
        }
    }
}

/// The editor: mark the line paid with its real amount and date (or undo
/// that), change its category and notes, or delete it. On a read-only
/// account or token it shows the line and nothing to change.
struct LineEditor: View {
    @Environment(AppModel.self) private var model
    @Binding var open: OpenLine
    let categories: [TransactionCategory]
    /// In the right half of the open Duo, inside the page's own navigation:
    /// the editor carries its own header row instead of a navigation bar.
    var embedded = false
    let onClose: () -> Void
    let onSaved: () async -> Void
    /// Embedded, how far it keeps from its pane's sides (`FoldLayout`, #304).
    @Environment(\.paneEdges) private var edges

    @State private var saving = false
    @State private var problem: FormProblem?
    @State private var confirmDelete = false
    /// Change transfer (#324): the Move money form, filled in, over the editor.
    @State private var changing: ChangingTransfer?
    @State private var loadingTransfer = false
    /// Counts saves that went through, for the success haptic (#315).
    @State private var savedCount = 0

    private var line: ForecastLine { open.line }

    var body: some View {
        if embedded {
            VStack(spacing: 0) {
                paneBar
                form
            }
        } else {
            NavigationStack {
                form
                    .navigationTitle(line.description)
                    .navigationBarTitleDisplayMode(.inline)
                    .toolbar { toolbar }
            }
        }
    }

    private var paneBar: some View {
        HStack(spacing: 12) {
            Button(open.editable ? "Cancel" : "Done", action: onClose)
                .buttonStyle(.glass)
                .keyShortcut(.cancel)
            Spacer(minLength: 0)
            Text(line.description).font(.headline).lineLimit(1)
            Spacer(minLength: 0)
            if open.editable {
                Button("Save", action: save)
                    .prominentButton()
                    .keyShortcut(.save)
                    .disabled(!canSave)
            }
        }
        .padding(.leading, edges.leading).padding(.trailing, edges.trailing).padding(.vertical, 8)
    }

    private func save() {
        Task { await run(buzz: true) { try await $0.save(line, draft: open.draft, account: open.account.id) } }
    }

    private var form: some View {
            Form {
                Group {
                    aboutSection
                    if open.editable {
                        paidSection
                        detailsSection
                        if !line.isTransfer { splitSection }
                        deleteSection
                    } else {
                        readOnlySection
                        if open.canChangeTransfer, !model.isDemo { changeTransferSection }
                        if open.canDeleteTransfer { deleteSection }
                    }
                }
                .listRowBackground(Palette.row)
            }
            .scrollContentBackground(.hidden)
            .background { if !embedded { PageBackground().ignoresSafeArea() } }
            // Clear of the fold in the open Duo's pane; the usual margins in a
            // sheet (a zero here ran the rows into the screen's edge, #161).
            .contentMargins(.leading, embedded ? edges.formMargin : nil, for: .scrollContent)
            .disabled(saving)
            .problemBanner($problem, edges: embedded ? edges : .plain)
            .sensoryFeedback(.success, trigger: savedCount)
            // Another line in the pane: the last one's problem goes with it.
            .onChange(of: open.id) { problem = nil }
            .sheet(item: $changing) { change in
                MoveMoneySheet(accounts: change.accounts, draft: Binding(get: { changing?.draft ?? change.draft },
                                                                         set: { changing?.draft = $0 }),
                               changing: change.id) {
                    await onSaved()
                    onClose()
                }
            }
            // Debug only: `WW_DEBUG_CHANGE_TRANSFER=1` opens Change transfer on a transfer line (#324).
            .task {
                if AppModel.debugSetting("WW_DEBUG_CHANGE_TRANSFER") == "1", open.canChangeTransfer { await startChanging() }
            }
            .confirmationDialog(deleteTitle, isPresented: $confirmDelete, titleVisibility: .visible) {
                Button(line.isTransfer ? "Delete transfer" : line.isProjection ? "Delete this date" : "Delete", role: .destructive) {
                    Task { await run { try await $0.delete(line) } }
                }
            } message: {
                Text(deleteMessage)
            }
    }

    // MARK: - Sections

    /// A line you added (saved, not a transfer, not from a bill) on an
    /// account you may edit has its name, planned date and planned amount as
    /// fields (#316); every other line shows them as text.
    private var editsPlan: Bool { open.editable && open.draft.editsPlan }

    @ViewBuilder
    private var aboutSection: some View {
        if editsPlan { planFieldsSection } else { aboutTextSection }
    }

    private var planFieldsSection: some View {
        Section {
            LabeledContent("Account", value: open.account.name)
            LabeledContent("Name") {
                TextField("Name", text: $open.draft.name)
                    .multilineTextAlignment(.trailing)
                    .accessibilityLabel("Name")
            }
            // An unpaid line's actual amount and date follow its plan until
            // they're changed, as they do when the line is first opened.
            DatePicker("Planned for", selection: Binding(get: { open.draft.plannedOn.date }, set: {
                open.draft.plannedOn = LocalDay.today(now: $0)
                if !open.draft.paid { open.draft.paidOn = LineDraft.paidOn(planned: open.draft.plannedOn, today: .today()) }
            }), displayedComponents: .date)
            LabeledContent("Planned amount") {
                TextField("0.00", text: Binding(get: { open.draft.plannedAmountText }, set: {
                    open.draft.plannedAmountText = $0
                    if !open.draft.paid { open.draft.amountText = $0 }
                }))
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
                .accessibilityLabel("Planned amount")
            }
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if let problem = open.draft.planProblem {
                    Text(problem).foregroundStyle(Palette.bad)
                }
                Text("For a line you added. A date that comes from a repeating bill changes in its bill.")
            }
        }
    }

    private var aboutTextSection: some View {
        Section {
            LabeledContent("Account", value: open.account.name)
            if let planned = line.plannedDate {
                LabeledContent("Planned for", value: planned.written())
            }
            LabeledContent("Planned amount") {
                Text(line.plannedAmount.formatted).monospacedDigit()
                    .foregroundStyle(Palette.amount(line.plannedAmount.isNegative))
            }
            if line.recurringId != nil {
                Label(line.isProjection ? "From a repeating bill or paycheck" : "Saved from a repeating bill or paycheck",
                      systemImage: "repeat")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    /// Paid, with the actual amount and date always showing (#161), filled in
    /// with the planned ones until changed. Changing either marks it paid;
    /// the switch undoes that.
    private var paidSection: some View {
        Section {
            Toggle("Paid", isOn: $open.draft.paid.animation())
            LabeledContent("Actual amount") {
                TextField("0.00", text: Binding(get: { open.draft.amountText }, set: {
                    open.draft.amountText = $0
                    open.draft.paid = true
                }))
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
                .accessibilityLabel("Actual amount")
            }
            DatePicker("Actual date", selection: Binding(get: { open.draft.paidOn.date }, set: {
                open.draft.paidOn = LocalDay.today(now: $0)
                open.draft.paid = true
            }), displayedComponents: .date)
        } footer: {
            if open.draft.paid, open.draft.planProblem == nil, let problem = open.draft.problem {
                Text(problem).foregroundStyle(Palette.bad)
            } else if !open.draft.paid && line.isPaid {
                Text("Saving marks it not paid: it goes back to its planned amount and date.")
            } else if !open.draft.paid {
                Text("Not paid yet. Changing the actual amount or date marks it paid.")
            }
        }
    }

    private var detailsSection: some View {
        Section {
            if open.draft.isSplit {
                // A split line has no category of its own (#400).
                LabeledContent("Category", value: "Split (\(open.draft.splits.count))")
            } else {
                Picker("Category", selection: $open.draft.categoryId) {
                    Text("None").tag(Int?.none)
                    ForEach(categoryChoices) { Text($0.name).tag(Optional($0.id)) }
                }
            }
            TextField("Notes", text: $open.draft.notes, axis: .vertical)
                .lineLimit(1...4)
            TagsRow(selected: $open.draft.tagIds)
        } footer: {
            if open.draft.notes.count > 256 {
                Text("Notes can be up to 256 characters.").foregroundStyle(Palette.bad)
            }
        }
    }

    /// Split (#400, decided 2026-11-28): a row per split line (category,
    /// amount, note, tags), Add a line, and what's left to place. Saving
    /// waits until the lines add up to the amount.
    @ViewBuilder
    private var splitSection: some View {
        if open.draft.isSplit {
            Section {
                ForEach($open.draft.splits) { $split in
                    SplitLineRow(split: $split, categories: splitChoices(split)) {
                        open.draft.giveRest(to: split.id)
                    }
                }
                .onDelete { open.draft.splits.remove(atOffsets: $0) }
                Button {
                    open.draft.addSplitLine()
                } label: {
                    Label("Add a line", systemImage: "plus")
                }
                .disabled(open.draft.splits.count >= LineDraft.splitLinesMax)
                Button("Remove the split", role: .destructive) {
                    withAnimation { open.draft.removeSplit() }
                }
                .foregroundStyle(Palette.bad)
            } header: {
                Text("Split")
            } footer: {
                splitFooter
            }
        } else {
            Section {
                Button {
                    withAnimation { open.draft.startSplit() }
                } label: {
                    Label("Split across categories", systemImage: "square.split.2x1")
                }
            } footer: {
                Text("Put parts of this amount in different categories, such as groceries and household.")
            }
        }
    }

    @ViewBuilder
    private var splitFooter: some View {
        if let left = open.draft.splitLeft {
            // What keeps Save off, as the Split… sheet says it (#404): a hint
            // until something's typed, an error after.
            if let problem = open.draft.splitProblem {
                Text(problem).foregroundStyle(open.draft.splitTouched ? Palette.bad : .secondary)
            } else if left == 0 {
                Text("Every cent is placed.")
            } else {
                Text("Saving scales the lines to the new amount, each keeping its share.")
            }
        }
    }

    /// Your categories, plus a split line's own when it isn't one of them.
    private func splitChoices(_ split: SplitDraft) -> [TransactionCategory] {
        guard let id = split.categoryId, !categories.contains(where: { $0.id == id }) else { return categories }
        return categories + [TransactionCategory(id: id, name: split.categoryName ?? "Its category", color: nil)]
    }

    private var deleteSection: some View {
        Section {
            Button(line.isTransfer ? "Delete transfer" : line.isProjection ? "Delete this date" : "Delete line", role: .destructive) {
                confirmDelete = true
            }
            .foregroundStyle(Palette.bad)  // kept red under a look's own text colour
        }
    }

    /// A transfer you may change: Change transfer opens the Move money form
    /// filled in from the server's copy of it (#324).
    private var changeTransferSection: some View {
        Section {
            Button {
                Task { await startChanging() }
            } label: {
                Label("Change transfer", systemImage: "arrow.left.arrow.right")
            }
            .disabled(loadingTransfer)
        }
    }

    private func startChanging() async {
        guard let client = model.client, let id = line.transferId else { return }
        loadingTransfer = true
        problem = nil
        defer { loadingTransfer = false }
        do {
            try FormProblem.failIfAsked()
            let transfer = try await client.transfer(id)
            let editable = try await client.accounts().filter(model.canEdit)
            changing = ChangingTransfer(id: id, accounts: editable, draft: MoveMoneyDraft(changing: transfer))
        } catch {
            problem = FormProblem(error) { Task { await startChanging() } }
        }
    }

    private var readOnlySection: some View {
        Section {
            LabeledContent("Paid", value: line.isPaid ? "Yes" : "Not yet")
            if line.isPaid {
                LabeledContent("Real amount", value: line.amount.formatted)
                if let day = line.actualDate { LabeledContent("Paid on", value: day.short) }
            }
            LabeledContent("Category", value: line.categoryText ?? "None")
            ForEach(Array((line.splits ?? []).enumerated()), id: \.offset) { _, split in
                LabeledContent(split.categoryName ?? "Uncategorized") {
                    Text(Money(abs(split.amount.amount)).formatted).monospacedDigit()
                }
                .font(.subheadline)
            }
            if let tags = line.tags, !tags.isEmpty { LabeledContent("Tags") { TagChips(tags: tags) } }
            if let notes = line.notes, !notes.isEmpty { LabeledContent("Notes", value: notes) }
        } footer: {
            if let reason = readOnlyReason { Text(reason) }
        }
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button(open.editable ? "Cancel" : "Done", role: .cancel, action: onClose)
                .keyShortcut(.cancel)
        }
        if open.editable {
            ToolbarItem(placement: .confirmationAction) {
                Button("Save", action: save)
                    .prominentButton()
                    .keyShortcut(.save)
                    .disabled(!canSave)
            }
        }
    }

    // MARK: - Helpers

    private var canSave: Bool {
        open.draft.problem == nil && open.draft.notes.count <= 256 && open.draft != LineDraft(line, today: .today())
    }

    /// Your categories, plus the line's own when it isn't one of them (a
    /// line on an account someone shares with you carries theirs). Keeping
    /// it is allowed; choosing it for another line isn't.
    private var categoryChoices: [TransactionCategory] {
        guard let id = line.categoryId, !categories.contains(where: { $0.id == id }) else { return categories }
        return categories + [TransactionCategory(id: id, name: line.category ?? "This line's category", color: nil)]
    }

    /// Why nothing can be changed; none for a transfer you may change or
    /// delete, which has its own buttons (#324).
    private var readOnlyReason: String? {
        if line.isTransfer, open.canDeleteTransfer { return nil }
        if model.me?.isReadOnly == true { return "This iPhone signed in with a read-only token, so nothing can be changed here." }
        return "You can see this account but not change it."
    }

    private var deleteTitle: String {
        if line.isTransfer { return "Delete this transfer?" }
        return line.isProjection ? "Delete the \(line.plannedDate?.short ?? "") date?" : "Delete this line?"
    }

    private var deleteMessage: String {
        if line.isTransfer { return "Both its lines, here and on the other account, are removed. This can't be undone." }
        if line.isProjection {
            return "The repeating bill or paycheck keeps its other dates; only this one is removed."
                + " You can bring deleted dates back from the bill's editor in Bills & income."
        }
        if line.recurringId != nil {
            return "This can't be undone. Its repeating bill or paycheck stays, but this date won't be projected again"
                + " (bring it back from the bill's editor in Bills & income)."
        }
        return "This can't be undone."
    }

    private func dayBinding(_ key: WritableKeyPath<LineDraft, LocalDay>) -> Binding<Date> {
        Binding(get: { open.draft[keyPath: key].date },
                set: { open.draft[keyPath: key] = LocalDay.today(now: $0) })
    }

    private func run(buzz: Bool = false, _ action: @escaping (APIClient) async throws -> Void) async {
        guard let client = model.client else { return }
        saving = true
        problem = nil
        defer { saving = false }
        do {
            try FormProblem.failIfAsked()
            try await action(client)
        } catch {
            problem = FormProblem(error) { Task { await run(buzz: buzz, action) } }
            return
        }
        if buzz { savedCount += 1 }
        await onSaved()
        onClose()
    }
}

/// One split line in the editor (#400): its category and amount on top, its
/// note and tags under them, and Rest to give it what's left to place.
struct SplitLineRow: View {
    @Binding var split: SplitDraft
    let categories: [TransactionCategory]
    let takeRest: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            // The category's name whole, the amount only as wide as an
            // amount (#405); at the larger sizes the amount goes underneath.
            FitsAcross {
                HStack {
                    category.layoutPriority(1)
                    Spacer(minLength: 8)
                    amountAndRest
                }
            } stacked: {
                VStack(alignment: .leading, spacing: 4) {
                    category
                    HStack { Spacer(minLength: 0); amountAndRest }
                }
            }
            TextField("Note", text: $split.note)
            TagsRow(selected: $split.tagIds, tapArea: true)
        }
        .padding(.vertical, 4)
    }

    private var category: some View {
        Picker("Category", selection: $split.categoryId) {
            Text("Uncategorized").tag(Int?.none)
            ForEach(categories) { Text($0.name).tag(Optional($0.id)) }
        }
        .labelsHidden()
    }

    private var amountAndRest: some View {
        HStack(spacing: 4) {
            TextField("0.00", text: $split.amountText)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .monospacedDigit()
                .fixedSize()
                .frame(minWidth: 64, alignment: .trailing)
                .accessibilityLabel("Amount")
            Button("Rest", action: takeRest)
                .buttonStyle(.borderless)
                .tapTarget()
                .accessibilityHint("Gives this line what's left to place")
        }
    }
}

/// A transfer open in the Move money form to be changed (#324).
struct ChangingTransfer: Identifiable {
    let id: Int
    let accounts: [Account]
    var draft: MoveMoneyDraft
}

/// Add transaction: Spending or Income, the amount, a name, the date and
/// Paid (on, dated today, unless you turn it off to plan one ahead).
struct AddTransactionSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let account: Account
    /// The accounts it may go on, when the page shows more than one (the
    /// Calendar on all accounts); empty to keep it on `account`.
    var accountChoices: [Account] = []
    let categories: [TransactionCategory]
    @Binding var draft: NewTransactionDraft
    let onSaved: () async -> Void

    @State private var saving = false
    @State private var problem: FormProblem?
    @State private var addedCount = 0
    @State private var chosenAccount: Int?
    @FocusState private var amountFocused: Bool
    /// Names used on past lines and the tag rules, read when the sheet
    /// opens (#325); empty if they can't be, and Add works the same.
    @State private var pastNames: [NameSuggestion] = []
    @State private var tagRules: [TagRule] = []

    private var suggestions: [NameSuggestion] { NameSuggestions.suggest(draft.name, in: pastNames) }

    private func categoryName(of suggestion: NameSuggestion) -> String? {
        categories.first { $0.id == suggestion.categoryId }?.name ?? suggestion.categoryName
    }

    /// Picking a name fills it and the category it was last used with.
    private func pick(_ suggestion: NameSuggestion) {
        draft.name = suggestion.name
        if let id = suggestion.categoryId, categories.contains(where: { $0.id == id }) { draft.categoryId = id }
    }

    /// "Will be tagged Work", when a tag rule matches the name typed.
    private var tagNote: String? {
        TagRuleNote.text(rules: tagRules, name: draft.name, categoryId: draft.categoryId, alreadyTagged: draft.tagIds)
    }

    private var target: Account { accountChoices.first { $0.id == chosenAccount } ?? account }

    var body: some View {
        NavigationStack {
            Form {
                Group {
                    Section {
                        Picker("Kind", selection: $draft.kind) {
                            ForEach(NewTransactionDraft.Kind.allCases) { Text($0.title).tag($0) }
                        }
                        .pickerStyle(.segmented)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets())
                    }
                    Section {
                        if accountChoices.count > 1 {
                            Picker("Account", selection: Binding(get: { target.id }, set: { chosenAccount = $0 })) {
                                ForEach(accountChoices) { Text($0.name).tag($0.id) }
                            }
                        }
                        LabeledContent("Amount") {
                            TextField("0.00", text: $draft.amountText)
                                .keyboardType(.decimalPad)
                                .multilineTextAlignment(.trailing)
                                .monospacedDigit()
                                .focused($amountFocused)
                        }
                        TextField("Name", text: $draft.name)
                            .textInputAutocapitalization(.words)
                        ForEach(suggestions) { suggestion in
                            Button { pick(suggestion) } label: {
                                HStack {
                                    Label(suggestion.name, systemImage: "clock.arrow.circlepath")
                                    Spacer(minLength: 8)
                                    if let category = categoryName(of: suggestion) {
                                        Text(category).font(.footnote).foregroundStyle(.secondary)
                                    }
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(categoryName(of: suggestion).map { "\(suggestion.name), \($0)" } ?? suggestion.name)
                            .accessibilityHint("Fills in the name and its category")
                        }
                        if let note = tagNote {
                            Label(note, systemImage: "tag").font(.footnote).foregroundStyle(.secondary)
                        }
                        DatePicker("Date", selection: Binding(get: { draft.date.date },
                                                              set: { draft.date = LocalDay.today(now: $0) }),
                                   displayedComponents: .date)
                        Toggle("Paid", isOn: $draft.paid)
                    } footer: {
                        Text(draft.paid ? "Recorded as paid on this date." : "Planned for this date; mark it paid when it clears.")
                    }
                    Section {
                        Picker("Category", selection: $draft.categoryId) {
                            Text("None").tag(Int?.none)
                            ForEach(categories) { Text($0.name).tag(Optional($0.id)) }
                        }
                        TextField("Notes", text: $draft.notes, axis: .vertical).lineLimit(1...4)
                        TagsRow(selected: $draft.tagIds)
                    }
                }
                .listRowBackground(Palette.row)
            }
            .scrollContentBackground(.hidden)
            .background(PageBackground().ignoresSafeArea())
            .navigationTitle(accountChoices.count > 1 ? "Add line" : "Add to \(account.name)")
            .navigationBarTitleDisplayMode(.inline)
            .disabled(saving)
            .problemBanner($problem)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", role: .cancel) { dismiss() }
                        .keyShortcut(.cancel)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add") { Task { await add() } }
                        .prominentButton()
                        .keyShortcut(.save)
                        .disabled(draft.problem != nil || draft.notes.count > 256)
                }
            }
            .onAppear { amountFocused = draft.amountText.isEmpty }
            .task {
                pastNames = await model.nameSuggestions()
                tagRules = (try? await model.client?.tagRules()) ?? []
            }
            .sensoryFeedback(.success, trigger: addedCount)
        }
    }

    private func add() async {
        guard let client = model.client else { return }
        saving = true
        problem = nil
        defer { saving = false }
        do {
            try FormProblem.failIfAsked()
            try await client.add(draft, account: target.id)
        } catch {
            problem = FormProblem(error) { Task { await add() } }
            return
        }
        addedCount += 1
        model.forgetNameHistory()
        draft = NewTransactionDraft(today: .today())
        await onSaved()
        dismiss()
    }
}
