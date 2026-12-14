import AppKit

/// Dock 图标开关：隐藏后 app 变成「只在菜单栏常驻」——没有 Dock 图标、不参与 ⌘Tab，
/// 激活时也没有 App 菜单（退出走菜单栏的「退出 ChatSift」）。
///
/// 只切 `NSApplication.ActivationPolicy`，不碰窗口：切回 `.regular` 时窗口还在原处。
enum DockIcon {
    /// 偏好键。放这里而不是 AppModel.Keys，是因为 AppDelegate 在模型之前就要读它。
    static let defaultsKey = "hideDockIcon"

    static func isHidden(in defaults: UserDefaults = .standard) -> Bool {
        defaults.bool(forKey: defaultsKey)
    }

    /// 只写偏好，立即生效靠 `apply(hidden:)`。
    static func setHidden(_ hidden: Bool, in defaults: UserDefaults = .standard) {
        defaults.set(hidden, forKey: defaultsKey)
    }

    /// 切换激活策略。`.accessory` 去掉 Dock 图标与 App 菜单，`.regular` 恢复。
    static func apply(hidden: Bool) {
        let app = NSApplication.shared
        _ = app.setActivationPolicy(hidden ? .accessory : .regular)
        // 从菜单栏模式切回来时窗口可能被压在别的 app 后面，顺手拉到前台。
        if !hidden { app.activate(ignoringOtherApps: true) }
    }
}
