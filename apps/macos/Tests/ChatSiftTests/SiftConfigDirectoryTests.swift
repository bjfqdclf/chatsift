import Foundation
import Testing
@testable import ChatSift

@Suite("配置目录解析")
struct SiftConfigDirectoryTests {
    private func makeTempRoot(_ label: String) throws -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftConfig-\(label)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        return root
    }

    @Test func resolvesTableMatchingPython() {
        let home = URL(fileURLWithPath: "/Users/tester", isDirectory: true)
        let cwd = FileManager.default.currentDirectoryPath
        let cwdPrefix = cwd.hasSuffix("/") ? String(cwd.dropLast()) : cwd
        let cases: [(env: [String: String], expected: String, source: SiftConfigDirectory.Source)] = [
            ([:], "/Users/tester/.config/chatsift", .defaultHomeConfig),
            (["XDG_CONFIG_HOME": ""], "/Users/tester/.config/chatsift", .defaultHomeConfig),
            (["XDG_CONFIG_HOME": "/tmp/x"], "/tmp/x/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "/tmp/x/"], "/tmp/x/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "/tmp/x//"], "/tmp/x/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "/"], "/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "//tmp/x"], "//tmp/x/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "///tmp/x"], "/tmp/x/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "//"], "//chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "///"], "/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "~/cfg"], "\(cwdPrefix)/~/cfg/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "rel/dir"], "\(cwdPrefix)/rel/dir/chatsift", .xdgConfigHome),
            (["XDG_CONFIG_HOME": "rel//dir/"], "\(cwdPrefix)/rel/dir/chatsift", .xdgConfigHome),
        ]
        for item in cases {
            let dir = SiftConfigDirectory(environment: item.env, homeDirectory: home)
            #expect(dir.chatsiftDirectory.path == item.expected)
            #expect(dir.source == item.source)
        }

        let tilde = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": "~/cfg"], homeDirectory: home)
        #expect(!tilde.chatsiftDirectory.path.hasPrefix("/Users/tester/"))
        #expect(tilde.isXDGConfigHomeNonAbsolute)
        #expect(tilde.xdgConfigHomeWarning != nil)
    }

    @Test func derivesDefaultAndXDGPaths() throws {
        let root = try makeTempRoot("derive")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)

        let defaultDir = SiftConfigDirectory(environment: [:], homeDirectory: home)
        #expect(defaultDir.sourceLabel == "默认 ~/.config")
        #expect(!defaultDir.isXDGConfigHomeNonAbsolute)
        #expect(defaultDir.envFileURL.path == home.path + "/.config/chatsift/.env")
        #expect(defaultDir.notificationsFileURL.path == home.path + "/.config/chatsift/notifications.json")
        #expect(defaultDir.scheduleLastRunURL.path == home.path + "/.config/chatsift/schedule-last-run.json")
        #expect(defaultDir.exclusionsFileURL.path == home.path + "/.config/chatsift/exclusions.json")
        #expect(defaultDir.exclusionsStateURL.path == home.path + "/.config/chatsift/exclusions-state.json")
        #expect(defaultDir.hookStatusURL.path == home.path + "/.config/chatsift/hook-status.json")

        let xdgDir = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdg.path + "/"],
            homeDirectory: home
        )
        #expect(xdgDir.sourceLabel == "XDG_CONFIG_HOME")
        #expect(xdgDir.envFileURL.path == xdg.path + "/chatsift/.env")
        #expect(xdgDir.notificationsFileURL.path == xdg.path + "/chatsift/notifications.json")
        #expect(xdgDir.scheduleLastRunURL.path == xdg.path + "/chatsift/schedule-last-run.json")
        #expect(xdgDir.exclusionsFileURL.path == xdg.path + "/chatsift/exclusions.json")
        #expect(xdgDir.exclusionsStateURL.path == xdg.path + "/chatsift/exclusions-state.json")
        #expect(xdgDir.hookStatusURL.path == xdg.path + "/chatsift/hook-status.json")
        #expect(xdgDir.logDirectoryURL.path == xdg.path + "/chatsift/logs")
        #expect(!FileManager.default.fileExists(atPath: xdgDir.chatsiftDirectory.path))
    }

    @Test func readsEnvAndModelConfigFromInjectedDirectory() throws {
        let root = try makeTempRoot("read")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)
        let dir = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": xdg.path], homeDirectory: home)
        try FileManager.default.createDirectory(at: dir.chatsiftDirectory, withIntermediateDirectories: true)
        try """
        SIFT_API_BASE_URL="https://xdg.example/v1"
        SIFT_API_KEY="sk-xdg"
        SIFT_API_MODEL="xdg-model"
        """.write(to: dir.envFileURL, atomically: true, encoding: .utf8)

        let values = SiftEnvironment.fileValues(directory: dir)
        #expect(values["SIFT_API_MODEL"] == "xdg-model")
        let loaded = ModelConfigStore.load(directory: dir)
        #expect(loaded == ModelConfig(
            baseURL: "https://xdg.example/v1",
            apiKey: "sk-xdg",
            model: "xdg-model"
        ))
        #expect(SiftEnvironment.configFilePath(in: dir).path == dir.envFileURL.path)
        #expect(ModelConfigStore.configFilePath(in: dir).path == dir.envFileURL.path)
        #expect(!FileManager.default.fileExists(atPath: home.path + "/.config/chatsift/.env"))
    }

    @Test func notificationPreferenceDefaultURLFollowsInjectedDirectory() throws {
        let root = try makeTempRoot("notify")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)

        let xdgURL = NotificationPreferenceFile.resolvedURL(
            environment: ["XDG_CONFIG_HOME": xdg.path],
            homeDirectory: home
        )
        #expect(xdgURL.path == xdg.path + "/chatsift/notifications.json")
        let defaultURL = NotificationPreferenceFile.resolvedURL(
            environment: [:],
            homeDirectory: home
        )
        #expect(defaultURL.path == home.path + "/.config/chatsift/notifications.json")
        #expect(NotificationPreferenceFile.defaultURL.path == SiftConfigDirectory.current.notificationsFileURL.path)

        let dir = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": xdg.path], homeDirectory: home)
        #expect(NotificationPreferenceFile.write(enabled: true, to: dir.notificationsFileURL))
        #expect(FileManager.default.fileExists(atPath: dir.notificationsFileURL.path))
        let attrs = try FileManager.default.attributesOfItem(atPath: dir.notificationsFileURL.path)
        #expect(((attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0) & 0o777 == 0o600)
        #expect(!FileManager.default.fileExists(atPath: defaultURL.path))
    }

    @Test func scheduleLastRunPrefersCLIPathAndFallsBackToInjectedDirectory() throws {
        let root = try makeTempRoot("lastrun")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)
        let dir = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": xdg.path], homeDirectory: home)

        #expect(dir.scheduleLastRunPath(preferring: nil) == xdg.path + "/chatsift/schedule-last-run.json")
        #expect(dir.scheduleLastRunPath(preferring: "") == xdg.path + "/chatsift/schedule-last-run.json")
        #expect(dir.scheduleLastRunPath(preferring: "/cli/returned.json") == "/cli/returned.json")

        let defaultDir = SiftConfigDirectory(environment: [:], homeDirectory: home)
        #expect(defaultDir.scheduleLastRunPath(preferring: nil)
            == home.path + "/.config/chatsift/schedule-last-run.json")
    }

    @Test func openTargetPrefersEnvThenDirectoryThenNearestExistingParent() throws {
        let root = try makeTempRoot("open")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let fm = FileManager.default

        // 1. .env 存在 → 打开文件
        let xdgWithFile = root.appendingPathComponent("with-file", isDirectory: true)
        let fileDir = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithFile.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: fileDir.chatsiftDirectory, withIntermediateDirectories: true)
        try "SIFT_API_MODEL=m\n".write(to: fileDir.envFileURL, atomically: true, encoding: .utf8)
        #expect(fileDir.openTarget()?.path == fileDir.envFileURL.path)

        // 2. 仅 chatsift 目录存在 → 打开目录
        let xdgWithDir = root.appendingPathComponent("with-dir", isDirectory: true)
        let dirOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithDir.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: dirOnly.chatsiftDirectory, withIntermediateDirectories: true)
        #expect(dirOnly.openTarget()?.path == dirOnly.chatsiftDirectory.path)

        // 3. chatsift 目录不存在 → 回退到已存在的 XDG_CONFIG_HOME
        let xdgOnly = root.appendingPathComponent("only-xdg", isDirectory: true)
        try fm.createDirectory(at: xdgOnly, withIntermediateDirectories: true)
        let baseOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgOnly.path],
            homeDirectory: home
        )
        #expect(baseOnly.openTarget()?.path == xdgOnly.path)
        #expect(!fm.fileExists(atPath: baseOnly.chatsiftDirectory.path))

        // 4. XDG 目录也不存在 → 回退最近的已存在上级，且不创建缺失目录
        let missingXDG = root.appendingPathComponent("missing/nested", isDirectory: true)
        let fallback = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": missingXDG.path],
            homeDirectory: home
        )
        #expect(fallback.openTarget()?.path == root.path)
        #expect(!fm.fileExists(atPath: missingXDG.path))
        #expect(!fm.fileExists(atPath: fallback.chatsiftDirectory.path))

        // 5. 默认环境：~/.config 存在但 chatsift 不存在 → 打开 ~/.config
        try fm.createDirectory(at: home.appendingPathComponent(".config"), withIntermediateDirectories: true)
        let defaultDir = SiftConfigDirectory(environment: [:], homeDirectory: home)
        #expect(defaultDir.openTarget()?.path == home.path + "/.config")
        #expect(!fm.fileExists(atPath: defaultDir.chatsiftDirectory.path))
    }

    @Test func openExclusionsTargetPrefersExclusionsFileThenDirectoryWithoutCreating() throws {
        let root = try makeTempRoot("open-exclusions")
        defer { try? FileManager.default.removeItem(at: root) }
        let home = root.appendingPathComponent("home", isDirectory: true)
        let fm = FileManager.default

        // 1. 规则文件存在 → 打开文件（即使 .env 也存在也优先规则文件）
        let xdgWithFile = root.appendingPathComponent("ex-with-file", isDirectory: true)
        let fileDir = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithFile.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: fileDir.chatsiftDirectory, withIntermediateDirectories: true)
        try "SIFT_API_MODEL=m\n".write(to: fileDir.envFileURL, atomically: true, encoding: .utf8)
        try "{\"version\":1,\"rules\":[]}\n".write(
            to: fileDir.exclusionsFileURL,
            atomically: true,
            encoding: .utf8
        )
        #expect(fileDir.openExclusionsTarget()?.path == fileDir.exclusionsFileURL.path)
        #expect(fileDir.openTarget()?.path == fileDir.envFileURL.path)

        // 2. 规则文件不存在、chatsift 目录存在 → 打开目录，不创建 exclusions.json
        let xdgWithDir = root.appendingPathComponent("ex-with-dir", isDirectory: true)
        let dirOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithDir.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: dirOnly.chatsiftDirectory, withIntermediateDirectories: true)
        #expect(dirOnly.openExclusionsTarget()?.path == dirOnly.chatsiftDirectory.path)
        #expect(!fm.fileExists(atPath: dirOnly.exclusionsFileURL.path))

        // 3. 规则文件与 chatsift 目录都不存在 → 回退到已存在的 XDG 基目录
        let xdgOnly = root.appendingPathComponent("ex-only-xdg", isDirectory: true)
        try fm.createDirectory(at: xdgOnly, withIntermediateDirectories: true)
        let baseOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgOnly.path],
            homeDirectory: home
        )
        #expect(baseOnly.openExclusionsTarget()?.path == xdgOnly.path)
        #expect(!fm.fileExists(atPath: baseOnly.chatsiftDirectory.path))
        #expect(!fm.fileExists(atPath: baseOnly.exclusionsFileURL.path))

        // 4. XDG 目录也不存在 → 回退最近已存在上级，不创建任何目录 / 文件
        let missingXDG = root.appendingPathComponent("missing/nested", isDirectory: true)
        let fallback = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": missingXDG.path],
            homeDirectory: home
        )
        #expect(fallback.openExclusionsTarget()?.path == root.path)
        #expect(!fm.fileExists(atPath: missingXDG.path))
    }
}

@Suite("配置目录接线")
@MainActor
struct AppModelConfigDirectoryTests {
    @Test func openConfigFileUsesInjectedDirectoryAndOpener() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftConfigApp-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: root)
        }

        let home = root.appendingPathComponent("home", isDirectory: true)
        let xdg = root.appendingPathComponent("xdg", isDirectory: true)
        let dir = SiftConfigDirectory(environment: ["XDG_CONFIG_HOME": xdg.path], homeDirectory: home)
        try FileManager.default.createDirectory(at: dir.chatsiftDirectory, withIntermediateDirectories: true)
        try "SIFT_API_MODEL=xdg-model\n".write(to: dir.envFileURL, atomically: true, encoding: .utf8)

        let model = AppModel(defaults: defaults)
        var opened: [URL] = []
        model.configDirectoryProvider = { dir }
        model.configTargetOpener = { opened.append($0) }
        model.openConfigFile()

        #expect(opened.map(\.path) == [dir.envFileURL.path])
        #expect(!FileManager.default.fileExists(atPath: home.path + "/.config/chatsift/.env"))
    }

    @Test func openExclusionsFileUsesInjectedDirectoryAndOpenerWithoutCreating() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("ChatSiftExclusionsConfig-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: root)
        }

        let home = root.appendingPathComponent("home", isDirectory: true)
        let fm = FileManager.default

        // 存在规则文件 → 打开文件 URL
        let xdgWithFile = root.appendingPathComponent("with-file", isDirectory: true)
        let dirWithFile = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithFile.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: dirWithFile.chatsiftDirectory, withIntermediateDirectories: true)
        try "{\"version\":1,\"rules\":[]}\n".write(
            to: dirWithFile.exclusionsFileURL,
            atomically: true,
            encoding: .utf8
        )
        let model = AppModel(defaults: defaults)
        var opened: [URL] = []
        model.configDirectoryProvider = { dirWithFile }
        model.configTargetOpener = { opened.append($0) }
        model.openExclusionsFile()
        #expect(opened.map(\.path) == [dirWithFile.exclusionsFileURL.path])

        // 不存在规则文件、目录存在 → 打开目录，不创建文件
        let xdgWithDir = root.appendingPathComponent("with-dir", isDirectory: true)
        let dirOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgWithDir.path],
            homeDirectory: home
        )
        try fm.createDirectory(at: dirOnly.chatsiftDirectory, withIntermediateDirectories: true)
        opened.removeAll()
        model.configDirectoryProvider = { dirOnly }
        model.openExclusionsFile()
        #expect(opened.map(\.path) == [dirOnly.chatsiftDirectory.path])
        #expect(!fm.fileExists(atPath: dirOnly.exclusionsFileURL.path))

        // chatsift 目录不存在、XDG 基目录存在 → 回退基目录；不创建缺失目录
        let xdgOnly = root.appendingPathComponent("only-xdg", isDirectory: true)
        try fm.createDirectory(at: xdgOnly, withIntermediateDirectories: true)
        let baseOnly = SiftConfigDirectory(
            environment: ["XDG_CONFIG_HOME": xdgOnly.path],
            homeDirectory: home
        )
        opened.removeAll()
        model.configDirectoryProvider = { baseOnly }
        model.openExclusionsFile()
        #expect(opened.map(\.path) == [xdgOnly.path])
        #expect(!fm.fileExists(atPath: baseOnly.chatsiftDirectory.path))
        #expect(!fm.fileExists(atPath: baseOnly.exclusionsFileURL.path))
    }
}
