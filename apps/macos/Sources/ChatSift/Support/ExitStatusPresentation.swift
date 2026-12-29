import Foundation

/// 退出状态的语义分级：颜色只表达状态，文案不再把裸退出码直接暴露给用户。
enum ExitStatusTone: Equatable {
    case ok
    case warn
    case fail
    case neutral
}

/// 把 CLI 退出码翻译成统一的中文语义提示。
///
/// 约定与 CLI 保持一致：
/// - 0 成功
/// - 1 执行失败
/// - 2 参数 / 用法错误（旧版 CLI 也可能不理解新参数）
/// - 3 内容为空（如当天来源没有对话记录）
/// - 4 内容冲突（目标文件在处理期间被修改）
/// - 5 公共操作锁被占用（已有任务正在运行）
struct ExitStatusPresentation: Equatable {
    enum Kind: Equatable {
        case success
        case failure
        case usage
        case empty
        case conflict
        case busy
        case terminated
    }

    let code: Int32
    let kind: Kind
    let title: String
    let detail: String
    let tone: ExitStatusTone

    static func describe(code: Int32, cancelled: Bool = false) -> ExitStatusPresentation {
        if cancelled {
            return ExitStatusPresentation(
                code: code,
                kind: .terminated,
                title: String(localized: "已中断", bundle: AppLanguage.currentBundle),
                detail: String(localized: "任务被手动中断，未继续执行后续步骤。", bundle: AppLanguage.currentBundle),
                tone: .warn
            )
        }
        switch code {
        case 0:
            return ExitStatusPresentation(
                code: 0,
                kind: .success,
                title: String(localized: "成功", bundle: AppLanguage.currentBundle),
                detail: String(localized: "操作已完成。", bundle: AppLanguage.currentBundle),
                tone: .ok
            )
        case 1:
            return ExitStatusPresentation(
                code: 1,
                kind: .failure,
                title: String(localized: "执行失败", bundle: AppLanguage.currentBundle),
                detail: String(localized: "命令执行出错，请查看日志了解详情。", bundle: AppLanguage.currentBundle),
                tone: .fail
            )
        case 2:
            return ExitStatusPresentation(
                code: 2,
                kind: .usage,
                title: String(localized: "参数或用法有误", bundle: AppLanguage.currentBundle),
                detail: String(localized: "命令参数不被接受，可能需要更新 CLI 后重试。", bundle: AppLanguage.currentBundle),
                tone: .warn
            )
        case 3:
            return ExitStatusPresentation(
                code: 3,
                kind: .empty,
                title: String(localized: "没有可处理内容", bundle: AppLanguage.currentBundle),
                detail: String(localized: "没有可处理的对话记录或内容，已跳过。", bundle: AppLanguage.currentBundle),
                tone: .neutral
            )
        case 4:
            return ExitStatusPresentation(
                code: 4,
                kind: .conflict,
                title: String(localized: "内容已被修改", bundle: AppLanguage.currentBundle),
                detail: String(localized: "目标文件在处理期间被修改或删除，已暂停写入。", bundle: AppLanguage.currentBundle),
                tone: .warn
            )
        case 5:
            return ExitStatusPresentation(
                code: 5,
                kind: .busy,
                title: String(localized: "已有任务正在运行", bundle: AppLanguage.currentBundle),
                detail: String(localized: "请等待当前任务结束后再试。", bundle: AppLanguage.currentBundle),
                tone: .warn
            )
        default:
            return ExitStatusPresentation(
                code: code,
                kind: .failure,
                title: String(localized: "执行失败", bundle: AppLanguage.currentBundle),
                detail: String(localized: "命令异常结束，请查看日志了解详情。", bundle: AppLanguage.currentBundle),
                tone: .fail
            )
        }
    }

    /// 紧凑标题：用于状态标签、日志行与通知正文。
    static func shortTitle(for code: Int32, cancelled: Bool = false) -> String {
        describe(code: code, cancelled: cancelled).title
    }

    static func isSuccess(_ code: Int32) -> Bool {
        code == 0
    }

    /// 失败通知统一附带的可读原因；没有错误原文时使用语义标题而不是裸退出码。
    static func fallbackReason(for code: Int32) -> String {
        describe(code: code).title
    }
}
