import Foundation

/// 一条长任务的进度：阶段列表 + 当前阶段 + 起始时间。
/// 只做「现在跑到哪一步」，不猜百分比 —— CLI 没有给出可用的比例。
struct TaskProgress: Equatable {
    let title: String
    let command: String
    let startedAt: Date
    let steps: [String]
    var stepIndex: Int = 0
    var detail: String = ""

    var isIndeterminate: Bool { steps.isEmpty }
    var currentStep: String? { steps.indices.contains(stepIndex) ? steps[stepIndex] : nil }
}

/// 把 CLI 的阶段日志映射到阶段列表。
enum ProgressPlan {
    /// 每个命令自己的阶段划分；没有划分的命令只显示转圈 + 耗时。
    static func steps(for arguments: [String]) -> [String] {
        guard let command = arguments.first else { return [] }
        switch command {
        case "summarize":
            return [
                String(localized: "读素材", bundle: AppLanguage.currentBundle),
                String(localized: "拼提示词", bundle: AppLanguage.currentBundle),
                String(localized: "跑 agent", bundle: AppLanguage.currentBundle),
                String(localized: "写笔记", bundle: AppLanguage.currentBundle),
            ]
        case "digest":
            return [
                String(localized: "读笔记", bundle: AppLanguage.currentBundle),
                String(localized: "合并", bundle: AppLanguage.currentBundle),
                String(localized: "写盘", bundle: AppLanguage.currentBundle),
            ]
        case "compile":
            return [
                String(localized: "读条目", bundle: AppLanguage.currentBundle),
                String(localized: "编译", bundle: AppLanguage.currentBundle),
                String(localized: "写盘", bundle: AppLanguage.currentBundle),
            ]
        case "ingest":
            return [
                String(localized: "读原文", bundle: AppLanguage.currentBundle),
                String(localized: "判断", bundle: AppLanguage.currentBundle),
                String(localized: "写页面", bundle: AppLanguage.currentBundle),
            ]
        case "pipeline":
            return [
                String(localized: "汇总", bundle: AppLanguage.currentBundle),
                String(localized: "编译", bundle: AppLanguage.currentBundle),
                String(localized: "收尾", bundle: AppLanguage.currentBundle),
            ]
        case "setup", "init":
            return [
                String(localized: "检查环境", bundle: AppLanguage.currentBundle),
                String(localized: "建库", bundle: AppLanguage.currentBundle),
                String(localized: "接 hook / skill", bundle: AppLanguage.currentBundle),
            ]
        default: return []
        }
    }

    /// 根据输出一行推断当前阶段；匹配不上就返回 nil（日志照常显示）。
    static func match(_ line: String, command: String, stepCount: Int) -> Int? {
        guard stepCount > 0 else { return nil }
        let text = line.trimmingCharacters(in: .whitespaces)
        switch command {
        case "summarize":
            if text.hasPrefix("读取") || text.hasPrefix("素材：") { return 0 }
            if text.hasPrefix("提示词：") { return 1 }
            if text.hasPrefix("启动 ") || text.contains("跑完") { return 2 }
            if text.hasPrefix("已写入") || text.hasPrefix("已生成") || text.hasPrefix("完成：") { return 3 }
        case "digest":
            if text.hasPrefix("读笔记") || text.hasPrefix("推导") { return 0 }
            if text.hasPrefix("合并 ") || text.hasPrefix("只渲染") { return 1 }
            if text.hasPrefix("拆分") || text.hasPrefix("已写入") || text.hasPrefix("完成") { return 2 }
        case "compile":
            if text.hasPrefix("读") || text.hasPrefix("来源") { return 0 }
            if text.hasPrefix("调模型") || text.contains("编译") { return 1 }
            if text.hasPrefix("校验通过") || text.hasPrefix("已写入") || text.hasPrefix("没有需要") { return 2 }
        case "ingest":
            if text.hasPrefix("读取") || text.hasPrefix("读") { return 0 }
            if text.hasPrefix("判断") || text.contains("值不值得") { return 1 }
            if text.hasPrefix("已写入") || text.hasPrefix("完成") { return 2 }
        case "pipeline":
            if text.contains("汇总") || text.hasPrefix("digest") { return 0 }
            if text.contains("编译") || text.hasPrefix("compile") { return 1 }
            if text.hasPrefix("完成") || text.hasPrefix("已写入") { return 2 }
        case "setup", "init":
            if text.contains("体检") || text.contains("检查") { return 0 }
            if text.contains("建库") || text.contains("知识库") { return 1 }
            if text.contains("hook") || text.contains("skill") || text.contains("MCP") { return 2 }
        default:
            break
        }
        return nil
    }

    /// 阶段推进只允许向前，避免日志里重复出现旧文案导致回退。
    static func advance(_ progress: TaskProgress, to index: Int?) -> TaskProgress {
        guard let index, index > progress.stepIndex else { return progress }
        var next = progress
        next.stepIndex = min(index, max(progress.steps.count - 1, 0))
        return next
    }
}
