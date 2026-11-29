import Foundation
import Testing
@testable import WalletWeatherKit

/// Split transactions on the iPhone (#400, phase 1, decided 2026-11-28): a
/// line or a bill carries split lines (category, amount, note, own tags)
/// that add up to its amount exactly; a line saved from a split bill starts
/// with the bill's lines scaled to what was paid; leaving `splits` out of a
/// PATCH keeps the lines (scaled), `[]` un-splits.
struct SplitTests {
    let server: LocalServer
    let client: APIClient
    let day = LocalDay(year: 2026, month: 3, day: 10)

    init() throws {
        server = try LocalServer.inMemory()
        client = APIClient(connection: server.connection)
    }

    // MARK: Helpers

    @discardableResult
    func call(_ method: String, _ path: String, _ body: [String: Any]? = nil, query: [String: String] = [:]) throws -> (Int, Any) {
        let data = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        let (status, answer) = server.answer(method: method, path: path, query: query, body: data)
        return (status, try JSONSerialization.jsonObject(with: answer, options: [.fragmentsAllowed]))
    }

    func id(_ answer: (Int, Any)) throws -> Int {
        try #require(answer.0 == 200, "\(answer.1)")
        return try #require((answer.1 as? [String: Any])?["id"] as? Int)
    }

    func category(_ name: String) async throws -> Int {
        try #require(try await client.categories().first { $0.name == name }).id
    }

    func account() async throws -> Int {
        try await client.createAccount(AccountBody(name: "Checking", startingBalance: 1000, startingDate: day)).id
    }

    func rows(_ account: Int) throws -> [[String: Any]] {
        let (status, forecast) = try call("GET", "/api/accounts/\(account)/forecast",
                                          query: ["start": "2026-03-01", "end": "2026-03-31", "today": day.description])
        try #require(status == 200)
        return try #require((forecast as? [String: Any])?["rows"] as? [[String: Any]])
    }

    func row(_ account: Int, _ description: String, projected: Bool = false) throws -> [String: Any] {
        try #require(try rows(account).first {
            $0["description"] as? String == description && (($0["transaction_id"] is NSNull) == projected)
        })
    }

    func lines(_ row: [String: Any]) -> [[String: Any]] { row["splits"] as? [[String: Any]] ?? [] }
    func amounts(_ row: [String: Any]) -> [Double] { lines(row).compactMap { ($0["amount"] as? NSNumber)?.doubleValue } }
    func names(_ tags: Any?) -> [String] { (tags as? [[String: Any]] ?? []).compactMap { $0["name"] as? String } }

    func lineBody(_ description: String, amount: Double, splits: [[String: Any]]? = nil, extra: [String: Any] = [:]) -> [String: Any] {
        var body: [String: Any] = ["description": description, "amount": amount, "forecast_date": "2026-03-05",
                                   "actual_date": "2026-03-05", "is_actual": true]
        if let splits { body["splits"] = splits }
        return body.merging(extra) { _, new in new }
    }

    // MARK: Lines on the household

    @Test func aSplitLineComesBackWithItsLinesInOrder() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let kids = try id(try call("POST", "/api/tags", ["name": "kids"]))
        let created = try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -100, splits: [
            ["category_id": food, "amount": -60, "note": "veg", "tag_ids": [kids]],
            ["category_id": dining, "amount": -40],
        ]))
        #expect(created.0 == 200, "\(created.1)")
        let big = try row(checking, "Big shop")
        #expect(big["category_id"] is NSNull)
        #expect(amounts(big) == [-60, -40])
        #expect(lines(big).map { $0["category_name"] as? String } == ["Groceries", "Dining"])
        #expect(lines(big).map { $0["category_id"] as? Int } == [food, dining])
        #expect(lines(big)[0]["note"] as? String == "veg")
        #expect(lines(big)[1]["note"] is NSNull)
        #expect(names(lines(big)[0]["tags"]) == ["kids"] && names(lines(big)[1]["tags"]).isEmpty)

        // A line that isn't split carries no `splits` at all.
        _ = try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Coffee", amount: -4.5, extra: ["category_id": dining]))
        let coffee = try row(checking, "Coffee")
        #expect(coffee["splits"] == nil && coffee["category_id"] as? Int == dining)
    }

    @Test func aSplitIsRefusedWhenItDoesNotAddUp() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let kids = try id(try call("POST", "/api/tags", ["name": "kids"]))
        func post(_ splits: [[String: Any]]) throws -> Int {
            try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Bad", amount: -100, splits: splits)).0
        }
        // Not adding up (too little, too much).
        #expect(try post([["category_id": food, "amount": -60], ["category_id": dining, "amount": -39.99]]) == 400)
        #expect(try post([["category_id": food, "amount": -60], ["category_id": dining, "amount": -41]]) == 400)
        // One line; a zero line; a line with no amount; not a list.
        #expect(try post([["category_id": food, "amount": -100]]) == 400)
        #expect(try post([["category_id": food, "amount": -100], ["category_id": dining, "amount": 0]]) == 400)
        #expect(try post([["category_id": food, "amount": -100], ["category_id": dining]]) == 400)
        #expect(try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Bad", amount: -100, extra: ["splits": "x"])).0 == 400)
        // Unknown category and tag are 404s.
        #expect(try post([["category_id": 424242, "amount": -60], ["category_id": dining, "amount": -40]]) == 404)
        #expect(try post([["category_id": food, "amount": -60, "tag_ids": [424242]], ["category_id": dining, "amount": -40]]) == 404)
        // Nothing was saved by any of them.
        #expect(try rows(checking).filter { $0["description"] as? String == "Bad" }.isEmpty)
        _ = kids
    }

    @Test func aPatchWithEmptySplitsUnsplitsAndKeepsTheCategorySent() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let line = try id(try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -100, splits: [
            ["category_id": food, "amount": -60], ["category_id": dining, "amount": -40]])))
        let patched = try call("PATCH", "/api/transactions/\(line)", lineBody("Big shop", amount: -100, splits: [], extra: ["category_id": dining]))
        #expect(patched.0 == 200, "\(patched.1)")
        let after = try row(checking, "Big shop")
        #expect(after["splits"] == nil)
        #expect(after["category_id"] as? Int == dining)
    }

    @Test func aPatchLeavingSplitsOutKeepsThemAndScalesToANewAmount() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let line = try id(try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -100, splits: [
            ["category_id": food, "amount": -60], ["category_id": dining, "amount": -40]])))
        // The same amount, a category sent: still split, no category.
        #expect(try call("PATCH", "/api/transactions/\(line)", lineBody("Big shop", amount: -100, extra: ["category_id": food])).0 == 200)
        var big = try row(checking, "Big shop")
        #expect(amounts(big) == [-60, -40] && big["category_id"] is NSNull)
        // A new amount rescales: -66 / -44.
        #expect(try call("PATCH", "/api/transactions/\(line)", lineBody("Big shop", amount: -110)).0 == 200)
        big = try row(checking, "Big shop")
        #expect(amounts(big) == [-66, -44])
        #expect(lines(big).map { $0["category_name"] as? String } == ["Groceries", "Dining"])
        // New lines that don't match a new amount are refused, and change nothing.
        #expect(try call("PATCH", "/api/transactions/\(line)", lineBody("Big shop", amount: -50, splits: [
            ["category_id": food, "amount": -30], ["category_id": dining, "amount": -10]])).0 == 400)
        #expect(amounts(try row(checking, "Big shop")) == [-66, -44])
    }

    @Test func aTransferLegCantBeSplit() async throws {
        let checking = try await account()
        let savings = try await client.createAccount(AccountBody(name: "Savings", startingBalance: 0, startingDate: day)).id
        let food = try await category("Groceries"), dining = try await category("Dining")
        var move = MoveMoneyDraft(today: LocalDay(year: 2026, month: 3, day: 5), from: checking, to: savings)
        move.amountText = "100"
        _ = try await client.moveMoney(try #require(TransferBody(move)))
        let leg = try #require(try rows(checking).first { !($0["transfer_id"] is NSNull) })
        let legID = try #require(leg["transaction_id"] as? Int)
        let amount = try #require((leg["actual_amount"] as? NSNumber)?.doubleValue ?? (leg["forecast_amount"] as? NSNumber)?.doubleValue)
        let patched = try call("PATCH", "/api/transactions/\(legID)", lineBody("Transfer", amount: amount, splits: [
            ["category_id": food, "amount": amount / 2], ["category_id": dining, "amount": amount / 2]]))
        #expect(patched.0 == 400, "\(patched.1)")
    }

    // MARK: Bills

    @Test func aSplitBillCarriesItsLinesOnItsProjectedDatesAndInTheBillList() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let created = try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Shop", "amount": -100, "frequency": "monthly_day", "day_of_month": 20,
            "splits": [["category_id": food, "amount": -60], ["category_id": dining, "amount": -40, "note": "treat"]]])
        #expect(created.0 == 200, "\(created.1)")
        let projected = try row(checking, "Shop", projected: true)
        #expect(amounts(projected) == [-60, -40] && projected["category_id"] is NSNull)
        #expect(lines(projected)[1]["note"] as? String == "treat")

        let (_, list) = try call("GET", "/api/recurring", query: ["today": day.description])
        let item = try #require(((list as? [String: Any])?["items"] as? [[String: Any]])?.first)
        #expect((item["splits"] as? [[String: Any]])?.count == 2 && item["category_id"] is NSNull)

        // A bill with lines that don't add up is refused.
        let bad = try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Bad", "amount": -100, "frequency": "monthly_day", "day_of_month": 21,
            "splits": [["category_id": food, "amount": -60], ["category_id": dining, "amount": -30]]])
        #expect(bad.0 == 400)

        // Changing the bill's amount without lines scales them; [] un-splits it.
        let bill = try #require(item["id"] as? Int)
        let patch: (Double, [[String: Any]]?) throws -> Int = { amount, splits in
            var body: [String: Any] = ["description": "Shop", "amount": amount, "frequency": "monthly_day", "day_of_month": 20,
                                       "category_id": food]
            if let splits { body["splits"] = splits }
            return try self.call("PATCH", "/api/recurring/\(bill)", body).0
        }
        #expect(try patch(-110, nil) == 200)
        #expect(amounts(try row(checking, "Shop", projected: true)) == [-66, -44])
        #expect(try patch(-110, []) == 200)
        let plain = try row(checking, "Shop", projected: true)
        #expect(plain["splits"] == nil && plain["category_id"] as? Int == food)
    }

    @Test func aLineSavedFromASplitBillStartsWithTheBillsLinesScaled() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let bill = try id(try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Shop", "amount": -100, "frequency": "monthly_day", "day_of_month": 20,
            "splits": [["category_id": food, "amount": -60, "note": "veg"], ["category_id": dining, "amount": -40]]]))
        // Paid at a different amount: -66 / -44, notes kept.
        let paid = try call("POST", "/api/accounts/\(checking)/transactions", lineBody(
            "Shop", amount: -110, extra: ["forecast_date": "2026-03-20", "forecast_amount": -100,
                                          "actual_date": "2026-03-20", "recurring_id": bill]))
        #expect(paid.0 == 200, "\(paid.1)")
        let line = try row(checking, "Shop")
        #expect(amounts(line) == [-66, -44] && line["category_id"] is NSNull)
        #expect(lines(line)[0]["note"] as? String == "veg")
        let (_, list) = try call("GET", "/api/recurring", query: ["today": day.description])
        let item = try #require(((list as? [String: Any])?["items"] as? [[String: Any]])?.first)
        #expect(((item["splits"] as? [[String: Any]])?.compactMap { ($0["amount"] as? NSNumber)?.doubleValue }) == [-60, -40])
    }

    @Test func aSplitBillPaidAtTheSameAmountKeepsItsLinesAsTheyAre() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let bill = try id(try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Shop", "amount": -100.01, "frequency": "monthly_day", "day_of_month": 20,
            "splits": [["category_id": food, "amount": -60.01], ["category_id": dining, "amount": -40]]]))
        _ = try call("POST", "/api/accounts/\(checking)/transactions", lineBody(
            "Shop", amount: -100.01, extra: ["forecast_date": "2026-03-20", "actual_date": "2026-03-20", "recurring_id": bill]))
        #expect(amounts(try row(checking, "Shop")) == [-60.01, -40])
    }

    // MARK: Charts and search

    @Test func theDashboardChartsPutSpendingInEachLinesCategory() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        _ = try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -110, splits: [
            ["category_id": food, "amount": -66], ["category_id": dining, "amount": -44]]))
        let (status, charts) = try call("GET", "/api/dashboard/charts", query: ["window": "month", "today": day.description])
        #expect(status == 200)
        let accounts = try #require((charts as? [String: Any])?["accounts"] as? [[String: Any]])
        let categories = try #require(accounts.first?["categories"] as? [[String: Any]])
        var spent: [String: Double] = [:]
        for entry in categories {
            spent[entry["name"] as? String ?? ""] = (entry["spending_actual"] as? NSNumber)?.doubleValue
        }
        #expect(spent["Groceries"] == 66 && spent["Dining"] == 44)
        #expect(categories.count == 2)
    }

    @Test func transactionSearchByALinesCategoryFindsTheSplitLine() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        let fun = try await category("Entertainment")
        _ = try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -100, splits: [
            ["category_id": food, "amount": -60], ["category_id": dining, "amount": -40]]))
        _ = try call("POST", "/api/accounts/\(checking)/transactions", lineBody("Pizza", amount: -20, extra: ["category_id": dining]))
        func found(_ category: Int) throws -> [String] {
            let (status, answer) = try call("GET", "/api/transactions/search", query: ["category_id": String(category)])
            try #require(status == 200)
            return ((answer as? [String: Any])?["results"] as? [[String: Any]] ?? []).compactMap { $0["description"] as? String }.sorted()
        }
        #expect(try found(food) == ["Big shop"])
        #expect(try found(dining) == ["Big shop", "Pizza"])
        #expect(try found(fun).isEmpty)
        // The hit carries its lines, and a nil category.
        let (_, answer) = try call("GET", "/api/transactions/search", query: ["category_id": String(food)])
        let hit = try #require(((answer as? [String: Any])?["results"] as? [[String: Any]])?.first)
        #expect(hit["category_id"] is NSNull && (hit["splits"] as? [[String: Any]])?.count == 2)
    }

    // MARK: Backup

    func splitHousehold() async throws -> LocalServer {
        let source = try LocalServer.inMemory()
        let source_client = APIClient(connection: source.connection)
        let checking = try await source_client.createAccount(AccountBody(name: "Checking", startingBalance: 1000, startingDate: day)).id
        let categories = try await source_client.categories()
        let food = try #require(categories.first { $0.name == "Groceries" }).id
        let dining = try #require(categories.first { $0.name == "Dining" }).id
        func send(_ method: String, _ path: String, _ body: [String: Any]) throws -> Any {
            let (status, answer) = source.answer(method: method, path: path, query: [:], body: try JSONSerialization.data(withJSONObject: body))
            try #require(status == 200, "\(String(decoding: answer, as: UTF8.self))")
            return try JSONSerialization.jsonObject(with: answer, options: [.fragmentsAllowed])
        }
        let kids = try #require((try send("POST", "/api/tags", ["name": "kids"]) as? [String: Any])?["id"] as? Int)
        _ = try send("POST", "/api/accounts/\(checking)/transactions", lineBody("Big shop", amount: -100, splits: [
            ["category_id": food, "amount": -60, "note": "veg", "tag_ids": [kids]], ["category_id": dining, "amount": -40]]))
        _ = try send("POST", "/api/accounts/\(checking)/transactions", lineBody("Coffee", amount: -4.5, extra: ["category_id": dining]))
        _ = try send("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Weekly shop", "amount": -90, "frequency": "monthly_day", "day_of_month": 20,
            "splits": [["category_id": food, "amount": -50], ["category_id": dining, "amount": -40, "tag_ids": [kids]]]])
        return source
    }

    func transactions(_ payload: [String: Any]) throws -> [[String: Any]] {
        try #require(((payload["accounts"] as? [[String: Any]])?.first)?["transactions"] as? [[String: Any]])
    }

    func bills(_ payload: [String: Any]) throws -> [[String: Any]] {
        try #require(((payload["accounts"] as? [[String: Any]])?.first)?["recurring"] as? [[String: Any]])
    }

    @Test func aBackupWritesSplitsByNameOnlyOnSplitItems() async throws {
        let payload = try await splitHousehold().backupPayload()
        let lines = try transactions(payload)
        let big = try #require(lines.first { $0["description"] as? String == "Big shop" })
        let out = try #require(big["splits"] as? [[String: Any]])
        #expect(out.map { $0["category_name"] as? String } == ["Groceries", "Dining"])
        #expect(out.map { ($0["amount"] as? NSNumber)?.doubleValue } == [-60, -40])
        #expect(out[0]["note"] as? String == "veg" && out[1]["note"] is NSNull)
        #expect(out[0]["tags"] as? [String] == ["kids"] && (out[1]["tags"] as? [String])?.isEmpty == true)
        #expect(big["category_name"] is NSNull || big["category_name"] == nil)
        let coffee = try #require(lines.first { $0["description"] as? String == "Coffee" })
        #expect(coffee["splits"] == nil && coffee["category_name"] as? String == "Dining")
        let bill = try #require(try bills(payload).first)
        #expect((bill["splits"] as? [[String: Any]])?.map { $0["category_name"] as? String } == ["Groceries", "Dining"])
    }

    @Test func aBackupWithSplitsImportsBackIntoAFreshHousehold() async throws {
        let payload = try await splitHousehold().backupPayload()
        let copy = try LocalServer.inMemory()
        try copy.importBackup(payload)
        let (_, list) = copy.answer(method: "GET", path: "/api/accounts", query: ["today": day.description], body: nil)
        let accountID = try #require((try JSONSerialization.jsonObject(with: list) as? [[String: Any]])?.first?["id"] as? Int)
        let (status, data) = copy.answer(method: "GET", path: "/api/accounts/\(accountID)/forecast",
                                         query: ["start": "2026-03-01", "end": "2026-03-31", "today": day.description], body: nil)
        #expect(status == 200)
        let all = try #require((try JSONSerialization.jsonObject(with: data) as? [String: Any])?["rows"] as? [[String: Any]])
        let big = try #require(all.first { $0["description"] as? String == "Big shop" })
        #expect(amounts(big) == [-60, -40] && big["category_id"] is NSNull)
        #expect(lines(big).map { $0["category_name"] as? String } == ["Groceries", "Dining"])
        #expect(lines(big)[0]["note"] as? String == "veg" && names(lines(big)[0]["tags"]) == ["kids"])
        let coffee = try #require(all.first { $0["description"] as? String == "Coffee" })
        #expect(coffee["splits"] == nil && coffee["category_id"] is Int)
        let shop = try #require(all.first { $0["description"] as? String == "Weekly shop" })
        #expect(amounts(shop) == [-50, -40] && names(lines(shop)[1]["tags"]) == ["kids"])
        // Exporting the copy gives the same splits.
        let again = try transactions(try copy.backupPayload()).first { $0["description"] as? String == "Big shop" }
        #expect((again?["splits"] as? [[String: Any]])?.count == 2)
    }

    @Test func aBackupWhoseLinesDontAddUpImportsTheLineUnsplit() async throws {
        var payload = try await splitHousehold().backupPayload()
        var accounts = try #require(payload["accounts"] as? [[String: Any]])
        var txs = try #require(accounts[0]["transactions"] as? [[String: Any]])
        let i = try #require(txs.firstIndex { $0["description"] as? String == "Big shop" })
        var splits = try #require(txs[i]["splits"] as? [[String: Any]])
        splits[1]["amount"] = -39
        txs[i]["splits"] = splits
        // A one-line split and a zero line are dropped too.
        var one = txs[i]
        one["description"] = "One line"
        one["splits"] = [splits[0]]
        var zero = txs[i]
        zero["description"] = "Zero line"
        zero["splits"] = [["category_name": "Groceries", "amount": -100, "note": NSNull(), "tags": [String]()],
                          ["category_name": "Dining", "amount": 0, "note": NSNull(), "tags": [String]()]]
        txs.append(contentsOf: [one, zero])
        accounts[0]["transactions"] = txs
        payload["accounts"] = accounts

        let copy = try LocalServer.inMemory()
        let summary = try copy.importBackup(payload)
        #expect(summary.transactions == 4)
        let (_, list) = copy.answer(method: "GET", path: "/api/accounts", query: [:], body: nil)
        let accountID = try #require((try JSONSerialization.jsonObject(with: list) as? [[String: Any]])?.first?["id"] as? Int)
        let (_, data) = copy.answer(method: "GET", path: "/api/accounts/\(accountID)/forecast",
                                    query: ["start": "2026-03-01", "end": "2026-03-31", "today": day.description], body: nil)
        let all = try #require((try JSONSerialization.jsonObject(with: data) as? [String: Any])?["rows"] as? [[String: Any]])
        for name in ["Big shop", "One line", "Zero line"] {
            let line = try #require(all.first { $0["description"] as? String == name })
            #expect(line["splits"] == nil, "\(name) should import unsplit")
            #expect((line["amount"] as? NSNumber) != nil || line["actual_amount"] != nil)
        }
    }

    // MARK: Models

    static let decoder = APIClient.decoder()

    static func lineJSON(splits: String? = nil, category: String = #""category":"Dining","category_id":3"#,
                         amount: Double = -100) -> Data {
        Data("""
        {"forecast_date":"2026-03-05","actual_date":"2026-03-05","description":"Big shop",\(category),
         "notes":null,"forecast_amount":\(amount),"forecast_balance":900,"actual_amount":\(amount),"actual_balance":900,
         "diff_amount":0,"diff_balance":0,"is_actual_real":true,"recurring_id":null,"transaction_id":7,"transfer_id":null
         \(splits.map { ",\"splits\":" + $0 } ?? "")}
        """.utf8)
    }

    static let twoLines = """
    [{"category_id":1,"category_name":"Groceries","category_color":"#3fb950","amount":-60,"note":"veg","tags":[{"id":9,"name":"kids","color":null}]},
     {"category_id":3,"category_name":"Dining","category_color":null,"amount":-40,"note":null,"tags":[]}]
    """

    static func splitLine() throws -> ForecastLine {
        try decoder.decode(ForecastLine.self, from: lineJSON(splits: twoLines, category: #""category":null,"category_id":null"#))
    }

    @Test func aRowWithSplitsDecodesAsSplit() throws {
        let line = try Self.splitLine()
        #expect(line.isSplit)
        #expect(line.categoryText == "Split (2)")
        #expect(line.splits?.map(\.amount) == [Money(Decimal(-60)), Money(Decimal(-40))])
        #expect(line.splits?.first?.categoryName == "Groceries" && line.splits?.first?.note == "veg")
        #expect(line.splits?.first?.tags?.map(\.name) == ["kids"] && line.splits?[1].note == nil)
        #expect(line.category == nil)
    }

    @Test func aRowWithoutSplitsKeepsItsCategory() throws {
        let line = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON())
        #expect(line.splits == nil && !line.isSplit)
        #expect(line.categoryText == "Dining")
        let empty = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON(splits: "[]"))
        #expect(!empty.isSplit && empty.categoryText == "Dining")
    }

    @Test func aSearchHitAndABillCarrySplitsToo() throws {
        let hit = try Self.decoder.decode(TransactionSearch.Hit.self, from: Data("""
        {"id":7,"account_id":1,"account_name":"Checking","description":"Big shop","amount":-100,"forecast_amount":-100,
         "actual_date":"2026-03-05","forecast_date":"2026-03-05","is_actual":true,"category_id":null,"category_name":null,
         "recurring_id":null,"transfer_id":null,"notes":null,"tags":[],"splits":\(Self.twoLines)}
        """.utf8))
        #expect(hit.splits?.count == 2 && hit.categoryText == "Split (2)")
        #expect(hit.line.isSplit && hit.line.splits?.count == 2)
    }

    @Test func aDraftOfASplitLineEqualsAFreshOneAndIsntChanged() throws {
        let line = try Self.splitLine()
        let draft = LineDraft(line, today: day)
        #expect(draft == LineDraft(line, today: day))
        #expect(draft.isSplit && !draft.splitsChanged && draft.splitProblem == nil && draft.problem == nil)
        #expect(draft.splits.map(\.id) == [0, 1])
        #expect(draft.splits.map(\.categoryId) == [1, 3])
        #expect(draft.splits.map(\.amountText) == ["60", "40"])
        #expect(draft.splits[0].note == "veg" && draft.splits[0].tagIds == [9])
        #expect(draft.splitLeft == 0)
    }

    @Test func startingASplitGivesTwoLinesWithTheWholeAmountFirst() throws {
        let line = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON())
        var draft = LineDraft(line, today: day)
        #expect(!draft.isSplit && !draft.splitsChanged)
        draft.startSplit()
        #expect(draft.splits.count == 2)
        #expect(draft.splits[0].categoryId == 3 && draft.splits[0].amount == 100)
        #expect(draft.splits[1].categoryId == nil && draft.splits[1].amountText.isEmpty)
        #expect(draft.splitsChanged)
        // Nothing left to place yet, but the empty line has no amount: a
        // hint until something's typed, an error after (#404).
        #expect(draft.splitProblem == "Give every split line an amount, or remove it.")
        #expect(!draft.splitTouched)
        draft.splits[1].amountText = "0"
        #expect(draft.splitTouched)
        draft.splits[1].amountText = ""
        draft.addSplitLine()
        #expect(draft.splits.count == 3 && draft.splits[2].id == 2)
        #expect(draft.splits[2].amountText.isEmpty)   // nothing was left
    }

    @Test func givingTheRestToALineMakesTheLinesAddUp() throws {
        let line = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON())
        var draft = LineDraft(line, today: day)
        draft.startSplit()
        draft.splits[0].amountText = "60"
        draft.splits[1].amountText = "10"
        #expect(draft.splitLeft == 30)
        #expect(draft.splitProblem == "$30.00 left to place.")
        draft.addSplitLine()
        #expect(draft.splits[2].amount == 30)       // the new line starts with what's left
        draft.splits[2].amountText = ""
        draft.giveRest(to: 1)
        #expect(draft.splits[1].amount == 40 && draft.splitLeft == 0)
        draft.splits[2].amountText = "5"
        #expect(draft.splitLeft == -5)
        // Taking the rest from a line that's over shrinks it (never below zero).
        draft.giveRest(to: 1)
        #expect(draft.splits[1].amount == 35 && draft.splitLeft == 0)
        draft.splits[0].amountText = "200"
        draft.giveRest(to: 1)
        #expect(draft.splits[1].amount == 0)
    }

    @Test func theSplitProblemsAreNamed() throws {
        let line = try Self.splitLine()
        var draft = LineDraft(line, today: day)
        // Unchanged lines are never checked.
        #expect(draft.splitProblem == nil)
        // A zero line.
        draft.splits[1].amountText = "0"
        #expect(draft.splitProblem == "Give every split line an amount, or remove it.")
        // Lines that don't add up: left to place, then too much.
        draft.splits[1].amountText = "30"
        #expect(draft.splitProblem == "$10.00 left to place.")
        draft.splits[1].amountText = "45"
        #expect(draft.splitProblem == "The split lines come to $5.00 more than the amount.")
        // One line.
        draft.splits[1].amountText = "40"
        draft.splits.removeLast()
        draft.splits[0].amountText = "100"
        #expect(draft.splitProblem == "A split needs two or more lines.")
        #expect(draft.problem == "A split needs two or more lines.")
        // Too many lines, and a long note.
        var many = LineDraft(line, today: day)
        many.splits = (0..<51).map { SplitDraft(id: $0, categoryId: nil, amountText: "1") }
        #expect(many.splitProblem == "A split can have up to 50 lines.")
        var note = LineDraft(line, today: day)
        note.splits[0].note = String(repeating: "x", count: 257)
        #expect(note.splitProblem == "A split line's note can be up to 256 characters.")
        // It adds up again: no problem.
        var fine = LineDraft(line, today: day)
        fine.splits[0].amountText = "70"
        fine.splits[1].amountText = "30"
        #expect(fine.splitsChanged && fine.splitProblem == nil)
    }

    @Test func unchangedLinesMeetingAChangedPaidAmountAreNotAProblem() throws {
        let line = try Self.splitLine()
        var draft = LineDraft(line, today: day)
        draft.amountText = "110"
        #expect(draft.splitLeft == 10)       // shown, but...
        #expect(draft.splitProblem == nil && draft.problem == nil)
        // ...and nothing is sent for the lines: the server scales them.
        let body = TransactionBody(line: line, draft: draft)
        #expect(body.splits == nil && body.categoryId == nil && body.amount == -110)
        let json = try #require(try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any])
        #expect(json["splits"] == nil && json["category_id"] is NSNull)
    }

    @Test func theBodySendsSplitsOnlyWhenChangedWithTheLinesSign() throws {
        let line = try Self.splitLine()
        var draft = LineDraft(line, today: day)
        draft.splits[0].amountText = "70"
        draft.splits[1].amountText = "30"
        draft.splits[1].note = "  lunch  "
        let body = TransactionBody(line: line, draft: draft)
        #expect(body.categoryId == nil)
        #expect(body.splits?.map(\.amount) == [-70, -30])
        #expect(body.splits?.map(\.categoryId) == [1, 3])
        #expect(body.splits?[0].note == "veg" && body.splits?[1].note == "lunch")
        #expect(body.splits?[0].tagIds == [9])
        let json = try #require(try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any])
        let sent = try #require(json["splits"] as? [[String: Any]])
        #expect(sent.count == 2 && sent[0]["category_id"] as? Int == 1 && sent[0]["tag_ids"] as? [Int] == [9])
        #expect(json["category_id"] is NSNull)
        // A split line saved with nothing changed sends neither lines nor a category.
        let same = TransactionBody(line: line, draft: LineDraft(line, today: day))
        #expect(same.splits == nil && same.categoryId == nil)
        // An income line takes a positive sign.
        let income = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON(splits: """
        [{"category_id":1,"category_name":"Groceries","amount":60,"note":null,"tags":[]},
         {"category_id":3,"category_name":"Dining","amount":40,"note":null,"tags":[]}]
        """, category: #""category":null,"category_id":null"#, amount: 100))
        var incomeDraft = LineDraft(income, today: day)
        incomeDraft.splits[0].amountText = "50"
        incomeDraft.splits[1].amountText = "50"
        #expect(TransactionBody(line: income, draft: incomeDraft).splits?.map(\.amount) == [50, 50])
    }

    @Test func aNewSplitOfAPlainLineSendsItsLinesAndNoCategory() throws {
        let line = try Self.decoder.decode(ForecastLine.self, from: Self.lineJSON())
        var draft = LineDraft(line, today: day)
        draft.startSplit()
        draft.splits[0].amountText = "60"
        draft.splits[1].amountText = "40"
        draft.splits[1].categoryId = 1
        let body = TransactionBody(line: line, draft: draft)
        #expect(body.categoryId == nil)
        #expect(body.splits?.map(\.amount) == [-60, -40] && body.splits?.map(\.categoryId) == [3, 1])
    }

    @Test func removingTheSplitSendsAnEmptyListWithTheFirstLinesCategory() throws {
        let line = try Self.splitLine()
        var draft = LineDraft(line, today: day)
        draft.removeSplit()
        #expect(!draft.isSplit && draft.categoryId == 1 && draft.splitsChanged && draft.splitProblem == nil)
        let body = TransactionBody(line: line, draft: draft)
        #expect(body.splits?.isEmpty == true)
        #expect(body.categoryId == 1)
        let json = try #require(try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any])
        #expect((json["splits"] as? [Any])?.isEmpty == true && json["category_id"] as? Int == 1)
    }

    @Test func aBillsTextIsSplitWhenItHasLines() async throws {
        let checking = try await account()
        let food = try await category("Groceries"), dining = try await category("Dining")
        _ = try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Shop", "amount": -100, "frequency": "monthly_day", "day_of_month": 20,
            "splits": [["category_id": food, "amount": -60], ["category_id": dining, "amount": -40]]])
        _ = try call("POST", "/api/accounts/\(checking)/recurring", [
            "description": "Gym", "amount": -30, "frequency": "monthly_day", "day_of_month": 21, "category_id": dining])
        let (_, data) = server.answer(method: "GET", path: "/api/recurring", query: ["today": day.description], body: nil)
        let list = try Self.decoder.decode(RecurringList.self, from: data)
        let shop = try #require(list.items.first { $0.description == "Shop" })
        #expect(shop.splits?.count == 2 && shop.categoryText == "Split (2)" && shop.categoryName == nil)
        let gym = try #require(list.items.first { $0.description == "Gym" })
        #expect(gym.splits == nil && gym.categoryText == "Dining")
    }
}
