import Foundation
import Testing
@testable import WalletWeatherKit

/// Splitting from CSV import and the bank's lines on the iPhone (#401,
/// phase 2, decided 2026-11-29): a CSV row split in the preview imports with
/// its parts; Split… on an Unmatched line keeps it as its own line with
/// them; a bank line you split yourself and then match gives the paid line
/// its own parts, while one you didn't split gives it the bill's (scaled).

// MARK: CSV import

struct SplitImportTests {
    let server: LocalServer
    let client: APIClient
    let day = LocalDay(year: 2026, month: 3, day: 10)

    init() throws {
        server = try LocalServer.inMemory()
        client = APIClient(connection: server.connection)
    }

    func account() async throws -> Int {
        try await client.createAccount(AccountBody(name: "Checking", startingBalance: 1000, startingDate: LocalDay(year: 2026, month: 1, day: 1))).id
    }

    func category(_ name: String) async throws -> Int {
        try #require(try await client.categories().first { $0.name == name }).id
    }

    let text = "Date,Description,Amount\n2026-01-05,Grocery run,-120.00\n2026-01-06,Coffee,-4.75\n"

    func body(splits: [Int: [SplitBody]]) async throws -> (CSVImportBody, Int) {
        let checking = try await account()
        var body = CSVImportBody(csvText: text)
        body.mapping = try await client.previewImport(body, account: checking).mapping
        body.splits = splits
        return (body, checking)
    }

    func part(_ category: Int, _ amount: Double, _ note: String? = nil) -> SplitBody {
        SplitBody(categoryId: category, amount: amount, note: note, tagIds: [])
    }

    func january(_ account: Int) async throws -> [ForecastLine] {
        try await client.forecast(account: account, month: YearMonth(year: 2026, month: 1), today: day).rows
    }

    @Test func aRowSplitInThePreviewImportsWithItsParts() async throws {
        let food = try await category("Groceries"), dining = try await category("Dining")
        let (body, checking) = try await body(splits: [0: [part(food, -90, "veg"), part(dining, -30)]])
        let result = try await client.commitImport(body, account: checking)
        #expect(result.inserted == 2)
        let rows = try await january(checking)
        let run = try #require(rows.first { $0.description == "Grocery run" })
        #expect(run.isSplit && run.categoryId == nil && run.categoryText == "Split (2)")
        #expect(run.splits?.map(\.amount) == [Money(-90.0), Money(-30.0)])
        #expect(run.splits?.map(\.categoryName) == ["Groceries", "Dining"])
        #expect(run.splits?.first?.note == "veg")
        let coffee = try #require(rows.first { $0.description == "Coffee" })
        #expect(!coffee.isSplit)
    }

    @Test func partsThatDontAddUpRefuseTheWholeImport() async throws {
        let food = try await category("Groceries"), dining = try await category("Dining")
        let (body, checking) = try await body(splits: [0: [part(food, -90), part(dining, -20)]])
        await #expect(throws: APIError.self) { try await client.commitImport(body, account: checking) }
        #expect(try await january(checking).isEmpty)               // nothing came in
    }

    @Test func oneLineAMissingRowAndAnUnknownCategoryAreRefused() async throws {
        let food = try await category("Groceries"), dining = try await category("Dining")
        let cases: [[Int: [SplitBody]]] = [
            [0: [part(food, -120)]],
            [0: [part(food, -120), part(dining, 0)]],
            [5: [part(food, -60), part(dining, -60)]],
            [0: [part(food, -60), part(424_242, -60)]],
        ]
        for splits in cases {
            let (body, checking) = try await body(splits: splits)
            await #expect(throws: APIError.self) { try await client.commitImport(body, account: checking) }
            #expect(try await january(checking).isEmpty)
        }
    }

    @Test func aSplitRowThatIsADuplicateIsLeftAlone() async throws {
        let food = try await category("Groceries"), dining = try await category("Dining")
        let (plain, checking) = try await body(splits: [:])
        _ = try await client.commitImport(plain, account: checking)
        var again = plain
        again.splits = [0: [part(food, -60), part(dining, -60)]]
        let result = try await client.commitImport(again, account: checking)
        #expect(result.inserted == 0 && result.duplicatesSkipped == 2)
        #expect(try await january(checking).allSatisfy { !$0.isSplit })
    }

    @Test func theImportBodyOnlySendsSplitsWhenThereAreSome() throws {
        var body = CSVImportBody(csvText: "a")
        let plain = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any]
        #expect(plain?["splits"] == nil)
        body.splits = [3: [SplitBody(categoryId: 1, amount: -5, note: nil, tagIds: [])]]
        let sent = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any]
        let rows = try #require(sent?["splits"] as? [String: [[String: Any]]])
        #expect(rows["3"]?.first?["amount"] as? Double == -5)
    }

    // MARK: The sheet's draft

    @Test func theDraftStartsWithTheWholeAmountAndNeedsEveryCentPlaced() {
        var draft = SplitSetDraft(total: -120, categoryId: 7)
        #expect(draft.splits.count == 2 && draft.splits[0].amountText == "120" && draft.splits[0].categoryId == 7)
        #expect(draft.problem != nil)                               // the second line has no amount yet
        #expect(!draft.touched)                                     // so it's shown as a hint (#404)
        draft.splits[0].amountText = "90"
        #expect(draft.touched)
        draft.splits[1].amountText = "30"
        #expect(draft.left == 0 && draft.problem == nil)
        let sent = draft.bodies
        #expect(sent.map(\.amount) == [-90, -30])                   // the row's own sign goes on
        draft.splits[1].amountText = "20"
        #expect(draft.left == 10 && draft.problem?.hasSuffix("left to place.") == true)
        draft.giveRest(to: draft.splits[1].id)
        #expect(draft.splits[1].amountText == "30" && draft.problem == nil)
        draft.splits[1].amountText = "40"
        #expect(draft.left == -10 && draft.problem?.contains("more than the amount") == true)
        draft.splits[1].amountText = "0"
        #expect(draft.problem == "Give every split line an amount, or remove it.")
        draft.splits.removeLast()
        #expect(draft.problem == "A split needs two or more lines.")
    }

    @Test func amountsWithCentsHaveTwoDecimals() {
        // "67.40", not "67.4"; a whole amount stays whole (#409).
        #expect(amountString(Decimal(string: "67.4")!) == "67.40")
        #expect(amountString(Decimal(string: "67.45")!) == "67.45")
        #expect(amountString(1650) == "1650")
        #expect(amountString(Decimal(string: "0.5")!) == "0.50")
        #expect(SplitSetDraft(total: Decimal(string: "-67.4")!, categoryId: nil).splits[0].amountText == "67.40")
        #expect(parseAmount(amountString(Decimal(string: "67.4")!)) == Decimal(string: "67.4"))
    }

    @Test func aDraftFromLinesSplitElsewhereHoldsThem() {
        let lines = [SplitLine(categoryId: 1, categoryName: "a", amount: Money(-30.0), note: "x", tags: [TagInfo(id: 9, name: "t", color: nil)]),
                     SplitLine(categoryId: nil, categoryName: nil, amount: Money(Decimal(string: "-12.5")!))]
        var draft = SplitSetDraft(total: Decimal(string: "-42.5")!, categoryId: nil, existing: lines)
        #expect(draft.problem == nil && draft.splits[0].tagIds == [9] && draft.splits[0].note == "x")
        draft.addSplitLine()
        #expect(draft.splits.count == 3 && draft.splits[2].amountText == "")     // nothing left to place
    }
}

// MARK: The Unmatched list

extension PhoneBankTests {
    func part(_ category: Int, _ amount: Double) -> SplitBody {
        SplitBody(categoryId: category, amount: amount, note: nil, tagIds: [])
    }

    func categoryID(_ name: String) async throws -> Int {
        try #require(try await client.categories().first { $0.name == name }).id
    }

    func send(_ method: String, _ path: String, _ body: [String: Any]) throws -> Int {
        server.answer(method: method, path: path, query: [:], body: try JSONSerialization.data(withJSONObject: body)).status
    }

    func landed(_ lines: [[String: Any]]) async throws -> Int {
        let account = try await checking()
        FakeBridge.lines = Self.accounts(lines)
        let bank = bank()
        try await bank.connect(token: Self.token)
        bank.link("ACT-1", to: account, start: today.adding(days: -30), today: today)
        try await bank.sync(today: today)
        return account
    }

    func rows(_ account: Int, in day: LocalDay) async throws -> [ForecastLine] {
        try await client.forecast(account: account, month: YearMonth(day), today: today).rows
    }

    @Test func splittingAnUnmatchedLineKeepsItAsItsOwnLine() async throws {
        let account = try await landed([line("shop", today.adding(days: -2), "-42.50", "CORNER GROCERY")])
        let food = try await categoryID("Groceries"), dining = try await categoryID("Dining")
        let shop = try #require(try await client.bankUnmatched(account: account).lines.first)
        try await client.bankSplit(account: account, line: shop.id, splits: [part(food, -30), part(dining, -12.5)])
        #expect(try await client.bankUnmatched(account: account).count == 0)        // it left the list
        let row = try #require(try await rows(account, in: today.adding(days: -2)).first { $0.description == "CORNER GROCERY" })
        #expect(row.isSplit && row.categoryId == nil && row.splits?.map(\.amount) == [Money(-30.0), Money(Decimal(string: "-12.5")!)])
    }

    @Test func splittingChecksItsParts() async throws {
        let account = try await landed([line("shop", today.adding(days: -2), "-42.50", "CORNER GROCERY")])
        let food = try await categoryID("Groceries"), dining = try await categoryID("Dining")
        let shop = try #require(try await client.bankUnmatched(account: account).lines.first)
        await #expect(throws: APIError.self) { try await client.bankSplit(account: account, line: shop.id, splits: [part(food, -30), part(dining, -10)]) }
        await #expect(throws: APIError.self) { try await client.bankSplit(account: account, line: shop.id, splits: [part(food, -42.5)]) }
        await #expect(throws: APIError.self) { try await client.bankSplit(account: account, line: shop.id, splits: [part(food, -42.5), part(dining, 0)]) }
        #expect(try await client.bankUnmatched(account: account).count == 1)         // still on the list
        // A line that isn't on the list, or isn't there, is a 404.
        let path = "/api/accounts/\(account)/bank-unmatched"
        let ok: [String: Any] = ["splits": [["category_id": food, "amount": -30], ["category_id": dining, "amount": -12.5]]]
        #expect(try send("POST", "\(path)/12345/split", ok) == 404)
        try await client.bankSplit(account: account, line: shop.id, splits: [part(food, -30), part(dining, -12.5)])
        #expect(try send("POST", "\(path)/\(shop.id)/split", ok) == 404)             // already kept
    }

    @Test func aBankLineMatchedToASplitBillTakesTheBillsScaledParts() async throws {
        let account = try await checking()
        let food = try await categoryID("Groceries"), dining = try await categoryID("Dining")
        let due = today.adding(days: -3)
        let made = try send("POST", "/api/accounts/\(account)/recurring", [
            "description": "Groceries", "amount": -60, "frequency": "monthly_day", "day_of_month": due.day,
            "splits": [["category_id": food, "amount": -36], ["category_id": dining, "amount": -24]]])
        #expect(made == 200)
        FakeBridge.lines = Self.accounts([line("shop", due, "-42.50", "CORNER GROCERY")])
        let bank = bank()
        try await bank.connect(token: Self.token)
        bank.link("ACT-1", to: account, start: today.adding(days: -30), today: today)
        try await bank.sync(today: today)
        let shop = try #require(try await client.bankUnmatched(account: account).lines.first)    // 41% off: left on the list
        let choice = try #require(try await client.bankCandidates(account: account, line: shop.id).choices.first)
        _ = try await client.bankMatch(account: account, line: shop.id, to: choice, remember: false)
        let paid = try #require(try await rows(account, in: due).first { $0.description == "Groceries" && $0.isPaid })
        #expect(paid.actualAmount == Money(Decimal(string: "-42.5")!) && paid.categoryId == nil)
        #expect(paid.splits?.map(\.amount) == [Money(Decimal(string: "-25.5")!), Money(-17.0)])   // each keeps its share
    }

    @Test func aBankLineYouSplitYourselfGivesThePaidLineItsOwnParts() async throws {
        let account = try await checking()
        let food = try await categoryID("Groceries"), dining = try await categoryID("Dining"), fun = try await categoryID("Entertainment")
        let due = today.adding(days: -3)
        _ = try send("POST", "/api/accounts/\(account)/recurring", [
            "description": "Groceries", "amount": -60, "frequency": "monthly_day", "day_of_month": due.day,
            "splits": [["category_id": food, "amount": -36], ["category_id": dining, "amount": -24]]])
        FakeBridge.lines = Self.accounts([line("shop", due, "-42.50", "CORNER GROCERY")])
        let bank = bank()
        try await bank.connect(token: Self.token)
        bank.link("ACT-1", to: account, start: today.adding(days: -30), today: today)
        try await bank.sync(today: today)
        let shop = try #require(try await client.bankUnmatched(account: account).lines.first)
        // Split from the line's own editor: it stays on the list.
        let own = try #require(try await rows(account, in: due).first { $0.description == "CORNER GROCERY" })
        let tid = try #require(own.transactionId)
        let patched = try send("PATCH", "/api/transactions/\(tid)", [
            "description": "CORNER GROCERY", "amount": -42.5, "forecast_date": due.description, "actual_date": due.description,
            "is_actual": true, "splits": [["category_id": fun, "amount": -30], ["category_id": dining, "amount": -12.5]]])
        #expect(patched == 200)
        #expect(try await client.bankUnmatched(account: account).lines.first?.splits?.count == 2)   // the list shows it
        let choice = try #require(try await client.bankCandidates(account: account, line: shop.id).choices.first)
        _ = try await client.bankMatch(account: account, line: shop.id, to: choice, remember: false)
        let paid = try #require(try await rows(account, in: due).first { $0.description == "Groceries" && $0.isPaid })
        #expect(paid.splits?.map(\.categoryName) == ["Entertainment", "Dining"])                      // yours, not the bill's
        #expect(paid.splits?.map(\.amount) == [Money(-30.0), Money(Decimal(string: "-12.5")!)])
    }
}
