import Foundation
import XCTest
@testable import ChatSift

final class AppLanguageTests: XCTestCase {
    private var suiteName: String!
    private var defaults: UserDefaults!

    override func setUp() {
        super.setUp()
        suiteName = "AppLanguageTests.\(UUID().uuidString)"
        defaults = UserDefaults(suiteName: suiteName)
    }

    override func tearDown() {
        defaults.removePersistentDomain(forName: suiteName)
        defaults = nil
        suiteName = nil
        super.tearDown()
    }

    func testDefaultIsSystem() {
        XCTAssertEqual(AppLanguage.stored(in: defaults, domain: suiteName), .system)
    }

    func testStoreAndReadEnglishAndChinese() {
        AppLanguage.store(.english, in: defaults)
        XCTAssertEqual(defaults.persistentDomain(forName: suiteName)?[AppLanguage.defaultsKey] as? [String], ["en"])
        XCTAssertEqual(AppLanguage.stored(in: defaults, domain: suiteName), .english)

        AppLanguage.store(.simplifiedChinese, in: defaults)
        XCTAssertEqual(defaults.persistentDomain(forName: suiteName)?[AppLanguage.defaultsKey] as? [String], ["zh-Hans"])
        XCTAssertEqual(AppLanguage.stored(in: defaults, domain: suiteName), .simplifiedChinese)

        AppLanguage.store(.system, in: defaults)
        XCTAssertNil(defaults.persistentDomain(forName: suiteName)?[AppLanguage.defaultsKey])
        XCTAssertEqual(AppLanguage.stored(in: defaults, domain: suiteName), .system)
    }

    func testLanguageCodeMapping() {
        XCTAssertEqual(AppLanguage.from(languageCode: "en"), .english)
        XCTAssertEqual(AppLanguage.from(languageCode: "en-US"), .english)
        XCTAssertEqual(AppLanguage.from(languageCode: "zh-Hans"), .simplifiedChinese)
        XCTAssertEqual(AppLanguage.from(languageCode: "zh-CN"), .simplifiedChinese)
        XCTAssertEqual(AppLanguage.from(languageCode: "ja"), .system)
    }

    func testEnglishStringsFileIsValidAndCoversCoreUI() {
        let packageRoot = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let stringsURL = packageRoot
            .appendingPathComponent("Resources")
            .appendingPathComponent("en.lproj")
            .appendingPathComponent("Localizable.strings")

        let dict = NSDictionary(contentsOf: stringsURL) as? [String: String]
        XCTAssertNotNil(dict, "en.lproj/Localizable.strings should parse as a valid strings table")
        guard let dict else { return }

        XCTAssertGreaterThanOrEqual(dict.count, 1300)
        XCTAssertEqual(dict["总览"], "Overview")
        XCTAssertEqual(dict["设置"], "Settings")
        XCTAssertEqual(dict["界面语言"], "Language")
        XCTAssertEqual(dict["跟随系统"], "Follow System")
        XCTAssertTrue(dict["失败：%@ — %@"]?.hasPrefix("Failed:") == true)
        XCTAssertTrue(
            dict["无法确认 sift hook 是否已信任（%@），请在 codex 中运行 /hooks 确认"]?
                .localizedCaseInsensitiveContains("unable to verify") == true
        )
    }
}
