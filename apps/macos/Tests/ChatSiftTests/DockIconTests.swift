import Foundation
import Testing

@testable import ChatSift

/// Dock 图标开关只负责存偏好；切激活策略那一步在 AppDelegate / 设置页里调。
@Suite("Dock 图标偏好")
struct DockIconTests {
    private func scratchDefaults() -> (UserDefaults, String) {
        let suite = "chatsift.dock.test.\(UUID().uuidString)"
        return (UserDefaults(suiteName: suite)!, suite)
    }

    @Test func storesHidePreference() {
        let (defaults, suite) = scratchDefaults()
        defer { defaults.removePersistentDomain(forName: suite) }

        // 默认显示 Dock 图标
        #expect(!DockIcon.isHidden(in: defaults))

        DockIcon.setHidden(true, in: defaults)
        #expect(DockIcon.isHidden(in: defaults))
        #expect(defaults.bool(forKey: DockIcon.defaultsKey))

        DockIcon.setHidden(false, in: defaults)
        #expect(!DockIcon.isHidden(in: defaults))
    }
}
