import Foundation

/// 一条排队等待执行的命令。流水线按顺序把命令塞进队列，前一步成功才跑下一步。
struct PlannedCommand: Equatable {
    let title: String
    let arguments: [String]
    /// 仅「总结来源」这一步带来源；队列据此区分「空」（跳过）与失败（重试）。
    var source: AgentSource? = nil
    /// 这条命令针对的日期（yyyy-MM-dd），用于判断当天是否已有可用总结。
    var day: String? = nil
    /// 这条命令属于流水线的哪一步；nil 表示不是流水线里的命令。
    var step: PipelineStep? = nil
}

/// 总结页的三个步骤：总结 → 合并汇总 → 编译 Wiki。
/// 单独跑某一步和「一键跑完」共用同一份定义，避免两处文案漂移。
enum PipelineStep: String, CaseIterable, Identifiable {
    case summarize
    case digest
    case compile

    var id: String { rawValue }

    var index: Int {
        switch self {
        case .summarize: 1
        case .digest: 2
        case .compile: 3
        }
    }

    var title: String {
        switch self {
        case .summarize: String(localized: "总结来源", bundle: AppLanguage.currentBundle)
        case .digest: String(localized: "合并汇总", bundle: AppLanguage.currentBundle)
        case .compile: String(localized: "编译 Wiki", bundle: AppLanguage.currentBundle)
        }
    }

    var symbol: String {
        switch self {
        case .summarize: "wand.and.stars"
        case .digest: "arrow.triangle.merge"
        case .compile: "square.stack.3d.up"
        }
    }

    var command: String {
        switch self {
        case .summarize: "sift summarize"
        case .digest: "sift digest"
        case .compile: "sift compile"
        }
    }

    /// 该步骤写到哪里，用来在页面上说清楚后果。
    var writesTo: String {
        switch self {
        case .summarize: String(localized: "raw/sessions/<日期>/<来源>.md", bundle: AppLanguage.currentBundle)
        case .digest: "DailySiftWiki / DailySiftTODO"
        case .compile: String(localized: "wiki/ 页面与索引", bundle: AppLanguage.currentBundle)
        }
    }
}

/// 队列进度：第 done 步 / 共 total 步。
struct QueueStatus: Equatable {
    var done: Int
    var total: Int

    var label: String { String(localized: "第 \(done)/\(total) 步", bundle: AppLanguage.currentBundle) }
}

/// 与 CLI 的约定：summarize 当天该来源没有对话记录时返回这个退出码，
/// 队列据此把它当成「空」而不是失败。
enum PipelineExit {
    static let emptySource: Int32 = 3
    /// summarize 检测到生成期间目标每日笔记被修改 / 新建 / 删除 / 不可读：
    /// 已暂停写入，队列不得自动重试，以免覆盖用户刚改的内容。
    static let summaryConflict: Int32 = 4
    /// 公共操作锁被其他任务占用（定时任务 / 终端 / 另一入口在运行）。
    /// 预期互斥：不自动重试、不继续队列，只提示稍后再试。
    static let operationBusy: Int32 = 5

    static func isOperationBusy(_ code: Int32) -> Bool {
        code == operationBusy
    }
}

/// 把「步骤 + 日期 + 来源」翻译成真正要跑的命令。
/// 纯函数，自检和无界面测试可以直接调用，不必造一个 AppModel。
enum PipelinePlan {
    static func commands(
        steps: [PipelineStep],
        date: Date,
        sources: [AgentSource],
        model: String
    ) -> [PlannedCommand] {
        let day = SiftDate.day(for: date)
        let trimmed = model.trimmingCharacters(in: .whitespaces)
        var result: [PlannedCommand] = []
        for step in steps {
            switch step {
            case .summarize:
                for source in sources {
                    var args = ["summarize", "--source", source.rawValue, "--date", day]
                    if !trimmed.isEmpty { args += ["--model", trimmed] }
                    result.append(PlannedCommand(
                        title: String(localized: "总结 \(source.title) · \(day)", bundle: AppLanguage.currentBundle),
                        arguments: args,
                        source: source,
                        day: day,
                        step: .summarize
                    ))
                }
            case .digest:
                result.append(PlannedCommand(
                    title: String(localized: "合并汇总 · \(day)", bundle: AppLanguage.currentBundle),
                    arguments: ["digest", "--date", day],
                    day: day,
                    step: .digest
                ))
            case .compile:
                result.append(PlannedCommand(
                    title: String(localized: "编译 Wiki · \(day)", bundle: AppLanguage.currentBundle),
                    arguments: ["compile", "--date", day],
                    day: day,
                    step: .compile
                ))
            }
        }
        return result
    }
}
