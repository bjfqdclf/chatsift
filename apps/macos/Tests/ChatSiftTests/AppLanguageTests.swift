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

    func testLiveBundleSwitchingWithoutRestart() throws {
        let fm = FileManager.default
        let tempApp = fm.temporaryDirectory.appendingPathComponent("AppLanguageLiveTest-\(UUID().uuidString).app")
        defer {
            AppLanguage.apply(.system, baseBundle: .main)
            try? fm.removeItem(at: tempApp)
        }

        let res = tempApp.appendingPathComponent("Contents/Resources")
        try fm.createDirectory(at: res.appendingPathComponent("en.lproj"), withIntermediateDirectories: true)
        try fm.createDirectory(at: res.appendingPathComponent("zh-Hans.lproj"), withIntermediateDirectories: true)
        try """
        "总览" = "Overview";
        "跟随系统" = "Follow System";
        "已选 %lld/%lld" = "%lld/%lld selected";
        """.write(to: res.appendingPathComponent("en.lproj/Localizable.strings"), atomically: true, encoding: .utf8)
        try "/* zh-Hans */\n".write(
            to: res.appendingPathComponent("zh-Hans.lproj/Localizable.strings"),
            atomically: true,
            encoding: .utf8
        )
        let plist = """
        <?xml version="1.0" encoding="UTF-8"?>
        <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
        <plist version="1.0"><dict>
        <key>CFBundleIdentifier</key><string>ai.flkj.chatsift.l10ntest</string>
        <key>CFBundleDevelopmentRegion</key><string>zh-Hans</string>
        <key>CFBundleLocalizations</key><array><string>zh-Hans</string><string>en</string></array>
        </dict></plist>
        """
        try plist.write(to: tempApp.appendingPathComponent("Contents/Info.plist"), atomically: true, encoding: .utf8)

        let baseBundle = try XCTUnwrap(Bundle(url: tempApp))

        AppLanguage.apply(.english, baseBundle: baseBundle)
        XCTAssertEqual(AppLanguage.current, .english)
        XCTAssertEqual(String(localized: "总览", bundle: AppLanguage.currentBundle), "Overview")
        XCTAssertEqual(String(localized: "已选 \(2)/\(5)", bundle: AppLanguage.currentBundle), "2/5 selected")
        XCTAssertEqual(AppLanguage.system.displayName, "Follow System")

        AppLanguage.apply(.simplifiedChinese, baseBundle: baseBundle)
        XCTAssertEqual(AppLanguage.current, .simplifiedChinese)
        XCTAssertEqual(String(localized: "总览", bundle: AppLanguage.currentBundle), "总览")
        XCTAssertEqual(String(localized: "已选 \(2)/\(5)", bundle: AppLanguage.currentBundle), "已选 2/5")
        XCTAssertEqual(AppLanguage.system.displayName, "跟随系统")
    }
}
