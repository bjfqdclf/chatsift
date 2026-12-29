import AppKit
import Foundation

/// 客户端自更新：下载 Release 上的 DMG，校验版本后替换自身并重启。
///
/// 替换不能在本进程里做：正在运行的 bundle 被删掉会直接崩，`mv` 之后当前进程的
/// 代码页也拿不回来了。所以这里只负责「下载 + 写一个脱离的脚本 + 退出」，
/// 脚本等本进程真正退出后：挂载 DMG → 核对 `Info.plist` 版本 → ditto 到暂存目录 →
/// 换掉旧 bundle → 去掉隔离属性 → 重新打开。
///
/// 任何一步失败都退回「打开 DMG 让用户手动拖」：自动替换是便利，不能变成唯一的出路。
enum AppUpdater {
    enum Failure: LocalizedError, Equatable {
        case missingAsset
        case invalidVersion(String)
        case download(String)
        case install(String)

        var errorDescription: String? {
            switch self {
            case .missingAsset: String(localized: "这条 Release 没有挂 DMG 安装包，只能打开下载页手动安装。", bundle: AppLanguage.currentBundle)
            case let .invalidVersion(version): String(localized: "版本号不正常（\(version)），不敢拿它拼路径。", bundle: AppLanguage.currentBundle)
            case let .download(reason): String(localized: "下载安装包失败：\(reason)", bundle: AppLanguage.currentBundle)
            case let .install(reason): String(localized: "启动更新脚本失败：\(reason)", bundle: AppLanguage.currentBundle)
            }
        }
    }

    /// 附件缺失、或安装位置不可写时的兜底：官网下载页永远指向最新版。
    static let downloadPage = URL(string: "https://sift.bjfqdclf.cn/dmg")!

    /// 下载到 `~/Library/Caches/ai.flkj.chatsift/updates`，脚本失败时用户还能在这里找到 DMG。
    static func updatesDirectory() -> URL {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory
        return base
            .appendingPathComponent("ai.flkj.chatsift", isDirectory: true)
            .appendingPathComponent("updates", isDirectory: true)
    }

    /// 更新日志：脚本脱离 app 运行，出问题只能靠这里回溯。
    static var logURL: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs/ChatSift/update.log")
    }

    /// 自动替换的目标。
    ///
    /// 正常安装是 `/Applications/ChatSift.app`，直接原地换；
    /// 从只读镜像（`/Volumes/...`）里运行时原地写不进去，改为装到 `/Applications`。
    static func installTarget(
        bundle: URL = Bundle.main.bundleURL,
        applications: URL = URL(fileURLWithPath: "/Applications", isDirectory: true)
    ) -> URL {
        if bundle.path.hasPrefix("/Volumes/") {
            return applications.appendingPathComponent(bundle.lastPathComponent, isDirectory: true)
        }
        return bundle
    }

    /// 目标所在目录可写才做自动替换；不可写就别把用户骗到「更新完 app 没了」。
    static func canReplaceInPlace(target: URL = installTarget()) -> Bool {
        FileManager.default.isWritableFile(atPath: target.deletingLastPathComponent().path)
    }

    /// 只接受 `2.0.2` / `1.10.0-beta.1` 这类版本号：会拿它拼文件名与做比对，先挡住怪字符。
    static func isValidVersion(_ value: String) -> Bool {
        guard !value.isEmpty, value.count <= 32, value.first?.isNumber == true else { return false }
        let allowed = CharacterSet(charactersIn: "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-+")
        return value.unicodeScalars.allSatisfy { allowed.contains($0) }
    }

    /// 下载安装包到缓存目录；已有同名文件先删掉，避免拿到上一次的半截结果。
    static func download(_ url: URL, session: URLSession = .shared) async throws -> URL {
        guard url.isFileURL == false, url.scheme == "https" else {
            throw Failure.download(String(localized: "只接受 https 的安装包地址", bundle: AppLanguage.currentBundle))
        }
        let directory = updatesDirectory()
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        } catch {
            throw Failure.download(error.localizedDescription)
        }
        let destination = directory.appendingPathComponent(url.lastPathComponent)
        do {
            let (temp, response) = try await session.download(from: url)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                throw Failure.download(String(localized: "服务器返回 \(http.statusCode)", bundle: AppLanguage.currentBundle))
            }
            if FileManager.default.fileExists(atPath: destination.path) {
                try FileManager.default.removeItem(at: destination)
            }
            try FileManager.default.moveItem(at: temp, to: destination)
            return destination
        } catch let failure as Failure {
            throw failure
        } catch {
            throw Failure.download(error.localizedDescription)
        }
    }

    /// 写更新脚本并脱离启动；返回脚本路径，方便自检与日志里指认。
    ///
    /// `pid` 默认是当前进程：脚本会等它退出，否则替换的会是正在运行的 bundle。
    @discardableResult
    static func install(
        dmg: URL,
        version: String,
        target: URL = installTarget(),
        pid: Int32 = ProcessInfo.processInfo.processIdentifier,
        relaunch: Bool = true
    ) throws -> URL {
        guard isValidVersion(version) else { throw Failure.invalidVersion(version) }
        let script = updatesDirectory().appendingPathComponent("install-\(version).sh")
        do {
            try FileManager.default.createDirectory(
                at: script.deletingLastPathComponent(), withIntermediateDirectories: true
            )
            try scriptText.write(to: script, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: script.path)
        } catch {
            throw Failure.install(error.localizedDescription)
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/bash")
        process.arguments = [
            script.path,
            String(pid),
            dmg.path,
            target.path,
            version,
            relaunch ? "1" : "0",
        ]
        process.standardInput = FileHandle.nullDevice
        // 脚本自己把输出写进 update.log；这里不接管管道，免得父进程退出后写管道报错。
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            throw Failure.install(error.localizedDescription)
        }
        return script
    }

    /// 干跑用的脚本正文；测试里比对关键字，保证改坏时能立刻发现。
    static let scriptText = """
    #!/bin/bash
    # ChatSift 自更新（由 app 写入、脱离启动；等旧进程退出后替换自身）
    # 参数：1=旧进程 PID 2=DMG 3=目标 App 4=期望版本 5=替换后是否重新打开
    set -u

    PID="$1"; DMG="$2"; TARGET="$3"; EXPECT="$4"; RELAUNCH="${5:-1}"
    WORK="$(mktemp -d "${TMPDIR:-/tmp}/chatsift-update.XXXXXX")"
    LOG="$HOME/Library/Logs/ChatSift/update.log"
    mkdir -p "$(dirname "$LOG")"
    exec >>"$LOG" 2>&1
    echo "=== $(date '+%F %T') 更新 ChatSift 到 ${EXPECT}（等待 pid ${PID} 退出）"

    # 等旧进程真的退出：bundle 被替换时若还有进程在跑，新实例会起不来。
    while kill -0 "$PID" 2>/dev/null; do sleep 0.3; done

    MOUNT="$WORK/mnt"
    mkdir -p "$MOUNT"
    if ! hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT" "$DMG" >/dev/null; then
        echo "挂载失败：$DMG"
        open "$DMG"
        [ -d "$TARGET" ] && open "$TARGET"
        exit 1
    fi
    detach() { hdiutil detach "$MOUNT" -quiet >/dev/null 2>&1; }

    SRC="$MOUNT/ChatSift.app"
    GOT="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$SRC/Contents/Info.plist" 2>/dev/null)"
    if [ "$GOT" != "$EXPECT" ]; then
        echo "版本不符：镜像里是 ${GOT:-未知}，期望 ${EXPECT}，放弃替换"
        detach
        open "$DMG"
        [ -d "$TARGET" ] && open "$TARGET"
        exit 2
    fi

    STAGE="$WORK/ChatSift.app"
    if ! ditto "$SRC" "$STAGE"; then
        echo "复制到暂存目录失败"
        detach
        open "$DMG"
        [ -d "$TARGET" ] && open "$TARGET"
        exit 3
    fi
    detach
    xattr -dr com.apple.quarantine "$STAGE" >/dev/null 2>&1 || true

    OLD="$TARGET.old-$$"
    if ! mv "$TARGET" "$OLD" 2>/dev/null; then
        echo "没有权限替换 ${TARGET}，请手动把 DMG 里的 ChatSift 拖进「应用程序」"
        open "$DMG"
        [ -d "$TARGET" ] && open "$TARGET"
        exit 4
    fi
    if ! mv "$STAGE" "$TARGET"; then
        echo "替换失败，回滚到旧版本"
        mv "$OLD" "$TARGET"
        open "$DMG"
        [ -d "$TARGET" ] && open "$TARGET"
        exit 5
    fi
    rm -rf "$OLD"
    echo "已替换为 $EXPECT"

    if [ "$RELAUNCH" = "1" ]; then open "$TARGET"; fi
    rm -rf "$WORK"
    exit 0
    """
}

/// 提醒策略：手动检查一律弹；自动检查同一版本只提醒一次，点过「跳过」就彻底静默。
///
/// 抽成纯函数是为了能不起网络、不建 AppModel 就把这套规则钉住。
enum UpdatePolicy {
    static func shouldPrompt(
        manual: Bool,
        release: String,
        skippedVersion: String?,
        promptedVersion: String?
    ) -> Bool {
        if manual { return true }
        if skippedVersion == release { return false }
        if promptedVersion == release { return false }
        return true
    }
}
