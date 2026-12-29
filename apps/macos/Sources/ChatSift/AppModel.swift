import AppKit
import Foundation
import SwiftUI

/// 待办交互来源：总览卡片与菜单栏面板各自展示轻提示 / 错误，避免双弹窗。
enum TodoPresentationSurface: Equatable {
    case dashboard
    case menuBar
}

/// 点击即完成后的 5 秒撤销现场：只记录最近一次操作与发起界面。
struct TodoUndoState: Identifiable, Equatable {
    let id = UUID()
    let item: TodoOverviewItem
    let surface: TodoPresentationSurface
    let message: String
    let expiresAt: Date
}

struct LogEntry: Identifiable, Equatable {
    enum Kind { case command, output, success, failure, notice }
    let id = UUID()
    let time = Date()
    var text: String
    var kind: Kind
}

enum WikiState: Equatable {
    case stopped
    case starting
    case running(URL)
    case failed(String)

    var isBusy: Bool {
        switch self {
        case .starting: true
        default: false
        }
    }

    var url: URL? {
        if case let .running(url) = self { return url }
        return nil
    }
}

/// 更新提示的内容：同一份 GitHub Release 拆成客户端与 CLI 两行。
///
/// 两边共用一个最新版本号（Release 是同一个），但各自比各自的已装版本：
/// 客户端 2.0.0 配 CLI 2.0.2 时只有客户端那一行有「一键更新」。
struct UpdatePrompt: Equatable {
    var release: LatestRelease?
    /// 客户端可更新到的版本；已是最新时为 nil。
    var appVersion: String?
    /// CLI 可更新到的版本；未安装或已是最新时为 nil。
    var cliVersion: String?

    var hasUpdate: Bool { appVersion != nil || cliVersion != nil }
}

/// 点击保存 / 启用定时任务时，预检发现缺失项后等待用户确认的动作。
struct SchedulePreflightConfirmation: Equatable {
    enum Action: Equatable {
        case save
        case enable

        var runTitle: String {
            switch self {
            case .save: String(localized: "设置定时任务", bundle: AppLanguage.currentBundle)
            case .enable: String(localized: "启用定时任务", bundle: AppLanguage.currentBundle)
            }
        }

        var confirmLabel: String {
            switch self {
            case .save: String(localized: "仍要保存", bundle: AppLanguage.currentBundle)
            case .enable: String(localized: "仍要启用", bundle: AppLanguage.currentBundle)
            }
        }
    }

    var action: Action
    var issues: [SchedulePreflightIssue]
    var baseArguments: [String]

    var alertTitle: String { String(localized: "启用前检查发现 \(issues.count) 个问题", bundle: AppLanguage.currentBundle) }
    var confirmLabel: String { action.confirmLabel }
    var runTitle: String { action.runTitle }

    /// 用户确认后实际执行的命令：在原命令末尾追加 `--yes`。
    var argumentsWithYes: [String] {
        baseArguments.contains("--yes") ? baseArguments : baseArguments + ["--yes"]
    }

    var message: String {
        issues.map { issue in
            issue.hint.isEmpty ? "• \(issue.message)" : "• \(issue.message)\n  \(issue.hint)"
        }.joined(separator: "\n")
    }
}

/// 点击「同步为默认来源」后等待用户确认的动作。
struct ScheduleSyncConfirmation: Equatable {
    var currentSources: [AgentSource]
    var defaultSources: [AgentSource]

    var alertTitle: String { String(localized: "同步为默认来源？", bundle: AppLanguage.currentBundle) }
    var confirmLabel: String { String(localized: "同步并保存", bundle: AppLanguage.currentBundle) }

    var message: String {
        let current = currentSources.isEmpty ? String(localized: "（空）", bundle: AppLanguage.currentBundle) : currentSources.map(\.title).joined(separator: "、")
        let defaults = defaultSources.map(\.title).joined(separator: "、")
        return String(localized: """
        定时任务当前来源：\(current)
        常用设置默认来源：\(defaults)

        同步后会把定时任务来源更新为默认来源，并立即保存、更新系统调度。
        """, bundle: AppLanguage.currentBundle)
    }
}

/// 一键更新的现场状态：下载安装包 → 准备替换 → 退出重启。
enum AppUpdatePhase: Equatable {
    case idle
    case downloading
    case preparing
    case failed(String)

    var isBusy: Bool { self == .downloading || self == .preparing }

    var failure: String? {
        if case let .failed(reason) = self { return reason }
        return nil
    }
}

@MainActor
final class AppModel: ObservableObject {
    // 界面状态
    @Published var section: AppSection = .dashboard
    /// 活动页当前分段：运行记录 / 模型用量。
    @Published var activityTab: ActivityTab = .runs
    /// 模型用量加载器（独立只读子进程，不占用主任务队列）。
    let modelUsageStore = ModelUsageStore()
    /// 新手指引弹窗是否显示；首次启动自动打开一次。
    @Published var showsGuide = false
    @Published private(set) var guideStep: GuideStep = .welcome

    // 设置
    @Published var binaryPathSetting: String {
        didSet { defaults.set(binaryPathSetting, forKey: Keys.binary) }
    }
    /// 手动指定的 uv 路径；留空时自动探测。
    @Published var uvPathSetting: String {
        didSet { defaults.set(uvPathSetting, forKey: Keys.uv) }
    }
    @Published var homeOverride: String {
        didSet { defaults.set(homeOverride, forKey: Keys.home) }
    }
    @Published private(set) var defaultSources: Set<AgentSource> {
        didSet {
            defaults.set(orderedDefaults.map(\.rawValue), forKey: Keys.sources)
            if summarizeSelection == oldValue { summarizeSelection = defaultSources }
        }
    }

    var orderedDefaults: [AgentSource] {
        AgentSource.allCases.filter { defaultSources.contains($0) }
    }

    func toggleDefaultSource(_ source: AgentSource) {
        guard defaultSources != [source] else { return }
        defaultSources.formSymmetricDifference([source])
    }

    @Published var webPort: Int {
        didSet { defaults.set(webPort, forKey: Keys.port) }
    }

    // 运行状态
    @Published private(set) var binaryURL: URL?
    /// `sift --version` 报的 CLI 版本；探测不到时为 nil。
    @Published private(set) var cliVersion: String?

    // CLI 管理
    /// 找到的 uv；找不到就装不了 CLI，界面要提示先装 uv。
    @Published private(set) var uvURL: URL?
    @Published private(set) var uvVersion: String?
    /// `uv tool list` 里登记的 chatsift 版本；装过才非空。
    @Published private(set) var toolVersion: String?
    @Published private(set) var cliLogs: [LogEntry] = []
    /// 正在跑的 CLI 动作；非空表示 uv 子进程还活着。
    @Published private(set) var cliAction: CLIAction?
    @Published private(set) var cliNote: CLINote?
    /// 动作开始前的 CLI 版本；用来判断「更新」到底有没有真的换版本。
    private var cliVersionBeforeAction: String?
    /// 是否有新版 CLI；只比 GitHub 最新 Release，不看客户端版本。
    @Published private(set) var updateCheck: VersionCheck = .idle
    /// 是否有新版客户端；比的是 `Resources/Info.plist` 的版本号。
    @Published private(set) var appUpdateCheck: VersionCheck = .idle
    /// 非空表示更新提示正在显示；由主窗口之外独立窗口承载。
    @Published private(set) var updatePrompt: UpdatePrompt?
    /// 一键更新客户端的现场状态（下载 / 准备替换 / 失败原因）。
    @Published private(set) var appUpdatePhase: AppUpdatePhase = .idle
    /// 上次查最新版本的时间；定时检查据此判断该不该再查。
    @Published private(set) var lastUpdateCheckAt: Date?
    /// 最近一次成功查到的最新 Release；一键更新和「更新说明」都靠它。
    @Published private(set) var latestRelease: LatestRelease?

    // Agent 集成（Hook / Skill / MCP）
    @Published private(set) var integrations: [AgentIntegration] = []
    @Published private(set) var hookStatus: HookStatus = HookStatus()
    @Published private(set) var builtinSkills: [SkillSpec] = []
    @Published private(set) var integrationsRefreshing = false
    private var integrationSession = UUID()

    // MCP 路径检查（只读）
    /// 最近一次成功解析的 `sift mcp status --json`，绑定当前 homeOverride / envForChild 快照。
    @Published private(set) var mcpPathCheck: McpPathCheck?
    @Published private(set) var mcpPathCheckLoading = false
    /// 无法检查时的可读原因；旧版 CLI 单独用 unsupported 提示升级。
    @Published private(set) var mcpPathCheckError: String?
    @Published private(set) var mcpPathCheckUnsupported = false
    @Published private(set) var mcpPathSyncPending = false
    @Published private(set) var mcpPathSyncConfirmation: McpPathSyncConfirmation?
    @Published private(set) var mcpPathSyncDeferred = false
    @Published private(set) var mcpPathSyncFailure: McpPathSyncFailure?
    private var mcpPathCheckSession = UUID()
    private var mcpPathCheckSnapshot: [String: String]?
    private var mcpPathCheckHomeSnapshot: String?
    private var mcpSyncQueueAgents: [String] = []
    private var mcpSyncActive = false
    /// 测试可替换 MCP 路径查询器；默认调用 `sift mcp status --json`。
    var mcpPathStatusProvider: (@Sendable (URL?, [String: String]) -> Result<McpPathCheck, McpPathCheckFailure>)?
    /// 测试可替换同步命令启动器；默认走 `runSequence`（单任务互斥 + envForChild）。
    var mcpSyncLauncher: (@Sendable ([(title: String, arguments: [String])], [String: String]) -> Void)?

    /// 非空时从本地目录安装（自己 clone 的仓库），否则走 GitHub。
    @Published var cliLocalPath: String = "" {
        didSet { if cliLocalPath != oldValue { cliNote = nil } }
    }
    /// 隐藏 Dock 图标：只留菜单栏常驻。偏好存在 UserDefaults，见 `DockIcon`。
    @Published private(set) var hidesDockIcon = false
    /// 界面语言偏好，支持运行期免重启即时切换。
    @Published private(set) var appLanguage: AppLanguage = .system
    var appLocale: Locale { appLanguage.locale }
    @Published private(set) var snapshot = VaultSnapshot(knowledgeRoot: nil, dailyRoot: nil, today: SiftDate.today)
    @Published private(set) var logs: [LogEntry] = []
    @Published private(set) var runningTask: String?
    @Published private(set) var progress: TaskProgress?
    @Published private(set) var isCancelling = false
    @Published private(set) var lastExit: Int32?
    @Published private(set) var history: [RunRecord] = []
    @Published private(set) var doctorChecks: [DoctorCheck] = []
    @Published private(set) var wikiState: WikiState = .stopped

    // 本地搜索（独立于主任务队列，不占用 isRunning / 公共操作锁）
    @Published var searchQuery: String = "" {
        didSet { if searchQuery != oldValue { searchQueryDidChange() } }
    }
    @Published var searchScope: SearchScope = .all {
        didSet { if searchScope != oldValue { searchScopeDidChange() } }
    }
    /// 当前生效的项目筛选；`nil` 表示全部项目。跨查询保留并持久化到偏好。
    @Published var searchProject: String? = nil {
        didSet {
            let previous = normalizedSearchProject(oldValue)
            let current = normalizedSearchProject(searchProject)
            guard current != previous else { return }
            if let current {
                defaults.set(current, forKey: Keys.searchProject)
            } else {
                defaults.removeObject(forKey: Keys.searchProject)
            }
            if !isBatchUpdatingSearchFilters {
                searchProjectDidChange()
            }
        }
    }
    /// 日期 / 来源 / 类型筛选（含多值、排除与自定义日期）：持久化到 UserDefaults，启动恢复。
    @Published var searchDateRange: SearchDateRange = .all {
        didSet {
            guard searchDateRange != oldValue else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchCustomFrom: String? = nil {
        didSet {
            guard normalizedSearchDateString(oldValue) != normalizedSearchDateString(searchCustomFrom) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchCustomTo: String? = nil {
        didSet {
            guard normalizedSearchDateString(oldValue) != normalizedSearchDateString(searchCustomTo) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchSources: [String] = [] {
        didSet {
            guard normalizedSearchSources(oldValue) != normalizedSearchSources(searchSources) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchKinds: [String] = [] {
        didSet {
            guard normalizedSearchKinds(oldValue) != normalizedSearchKinds(searchKinds) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchExcludeSources: [String] = [] {
        didSet {
            guard normalizedSearchSources(oldValue) != normalizedSearchSources(searchExcludeSources) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    @Published var searchExcludeKinds: [String] = [] {
        didSet {
            guard normalizedSearchKinds(oldValue) != normalizedSearchKinds(searchExcludeKinds) else { return }
            searchFilterPreferenceDidChange()
        }
    }
    /// 保存的搜索（项目 + 筛选组合），持久化在 UserDefaults。
    @Published private(set) var savedSearches: [SavedSearch] = []
    private var isBatchUpdatingSearchFilters = false
    private var isRestoringSearchFilters = false
    /// 全量项目词典（`sift projects list --json`），供搜索入口自动补全 / 筛选。
    @Published private(set) var searchProjectDictionary: [String] = []
    @Published private(set) var searchState: SearchState = .idle
    private var searchDebounceTask: Task<Void, Never>?
    private var searchTimeoutTask: Task<Void, Never>?
    private var searchGeneration = 0
    private var searchStdout = ""
    private var searchStderr = ""
    /// 输入防抖与超时；测试可调小。
    var searchDebounce: TimeInterval = 0.3
    var searchTimeout: TimeInterval = 10
    /// 日期窗口基准（测试可注入固定日期 / 日历）。
    var searchToday: () -> Date = { Date() }
    var searchCalendar: Calendar = .current
    /// 搜索子进程执行器；测试可替换为 fake runner。
    var searchRunner: SearchProcessRunning = SearchRunner()
    /// 项目词典子进程执行器（独立于搜索，避免互相取消）。
    var projectDictionaryRunner: SearchProcessRunning = SearchRunner()
    private var projectDictionaryStdout = ""
    private var projectDictionaryGeneration = 0
    /// 可执行文件定位器；测试可注入返回 nil 模拟未安装。
    var binaryResolver: (String) -> URL? = { SiftLocator.detect(manual: $0) }
    /// 打开 / 在 Finder 显示结果的可注入闭包。
    var searchOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }
    var searchRevealer: (URL) -> Void = { NSWorkspace.shared.activateFileViewerSelecting([$0]) }

    // 原文摄入（预览独立于主任务队列，不占用 isRunning / 公共操作锁）
    @Published private(set) var ingestPreviewState: IngestPreviewState = .idle
    /// 最近一次成功预览的逐篇列表与汇总。
    @Published private(set) var ingestPreview: IngestResponse?
    /// 最近一次 `sift ingest --json` 执行结果（仅内存保留，下次运行 / 刷新预览时替换）。
    @Published private(set) var ingestResult: IngestResponse?
    /// 拒绝打开越界 / 不存在结果页时的弱提示（不弹窗、不改预览与结果状态）。
    @Published private(set) var ingestOpenNotice: String?
    /// 点击主按钮后等待确认弹层的现场。
    @Published private(set) var ingestConfirmationPending = false
    /// 当前按篇勾选的原文绝对路径（仅在 `.loaded` 且支持选择时有效）。
    @Published private(set) var ingestSelectedPaths: Set<String> = []
    /// 选择提示：按篇上限或旧 CLI 缺 `path` 降级说明。
    @Published private(set) var ingestSelectionNotice: String?
    /// 是否在「运行全部」末尾追加原文摄入；默认关，持久化在 UserDefaults。
    @Published var includeIngestInPipeline: Bool {
        didSet { defaults.set(includeIngestInPipeline, forKey: Keys.includeIngestInPipeline) }
    }
    private var ingestPreviewGeneration = 0
    private var ingestPreviewTimeoutTask: Task<Void, Never>?
    private var ingestPreviewStdout = ""
    private var ingestPreviewStderr = ""
    private var ingestOutputBuffer = ""
    /// 预览超时；测试可调小。
    var ingestPreviewTimeout: TimeInterval = 30
    /// 预览子进程执行器；测试可替换为 fake runner。
    var ingestRunner: IngestProcessRunning = IngestRunner()
    /// 打开 / 在 Finder 显示摄入结果页面的可注入闭包。
    var ingestOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }
    var ingestRevealer: (URL) -> Void = { NSWorkspace.shared.activateFileViewerSelecting([$0]) }

    // Wiki 检查（独立只读子进程，不占用 isRunning / 公共操作锁，不写日志 / 历史 / UserDefaults）
    @Published private(set) var wikiLintState: WikiLintState = .idle
    /// 近义重复候选状态；仅用户显式打开开关后才带 `--near-duplicates` 重新请求。
    @Published private(set) var wikiLintNearDuplicatesState: WikiLintNearDuplicatesState = .idle
    /// 点击越界 / 已删除页面或缺少 lint 报告时的内联弱提示。
    @Published private(set) var wikiLintOpenNotice: String?
    private var wikiLintGeneration = 0
    private var wikiLintTimeoutTask: Task<Void, Never>?
    private var wikiLintStdout = ""
    private var wikiLintStderr = ""
    private var wikiLintStdoutBytes = 0
    /// 一键生成完整报告后，待命令成功结束时自动打开 outputs/lint.md。
    private var wikiLintOpenReportAfterGenerate = false
    /// 检查超时；测试可调小。
    var wikiLintTimeout: TimeInterval = 30
    /// 检查子进程执行器；测试可替换为 fake runner。
    var wikiLintRunner: WikiLintProcessRunning = WikiLintRunner()
    /// 打开页面 / 在 Finder 显示 / 打开 lint 报告的可注入闭包。
    var wikiLintOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }
    var wikiLintRevealer: (URL) -> Void = { NSWorkspace.shared.activateFileViewerSelecting([$0]) }
    var wikiLintReportOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }
    /// 写入剪贴板的可注入闭包；测试不触碰系统剪贴板。
    var wikiLintPasteboard: (String) -> Void = { text in
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    // Wiki 两阶段 AI 操作（fix / dedupe）：生成计划只读，应用需再次校验与备份
    @Published var wikiFixFlow: WikiFlowPhase = .idle
    @Published var wikiDedupeFlow: WikiFlowPhase = .idle
    @Published var showsWikiFixSheet = false
    @Published var showsWikiDedupeSheet = false
    var wikiFlowGeneration = 0
    var wikiFlowTimeoutTask: Task<Void, Never>?
    var wikiFlowStdout = ""
    var wikiFlowStderr = ""
    var wikiFlowStderrPending = ""
    var wikiFlowStdoutBytes = 0
    @Published var wikiFlowProgress = ""
    var wikiFlowTimeout: TimeInterval = 180
    var wikiFixRunner: WikiLintProcessRunning = WikiLintRunner()
    /// 重新生成计划时保留的页面范围 / 配对页面。
    var wikiFixPendingPages: [String] = []
    var wikiDedupePendingPair = WikiDedupePair()

    // 总结表单
    @Published var summarizeDate: Date = Date() {
        didSet {
            guard SiftDate.day(for: summarizeDate) != SiftDate.day(for: oldValue) else { return }
            clearSummarizeExclusions()
            clearSecretWarnings()
            refreshSummaryCoverage()
        }
    }
    @Published var summarizeModel: String = ""
    /// 总结页多选的来源。空集合时不会启动任何步骤。
    @Published var summarizeSelection: Set<AgentSource>
    /// 当前选中日期的只读覆盖状态（加载中 / 不可用 / 已加载）。
    @Published private(set) var summaryCoverage: SummaryCoverageLoad = .loading
    /// 流水线队列进度；非空表示正在跑一串命令。
    @Published private(set) var queueStatus: QueueStatus?
    private var summaryCoverageCache: [String: SummaryCoverageLoad] = [:]
    private var summaryCoverageGeneration = 0
    private var summaryCoverageTargetDay: String?
    /// 测试可替换覆盖加载器；默认只读扫描本地知识库。
    var summaryCoverageLoader: (String, [String: String]) -> SummaryCoverageLoad = { day, env in
        VaultScanner.summaryCoverage(day: day, env: env)
    }
    /// 打开笔记的可注入闭包；默认走系统默认应用。
    var noteOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }
    /// 「只选缺失来源」是否只把默认来源作为候选集（可配置，持久化）。
    @Published var missingSourcesOnlyDefaults: Bool {
        didSet { defaults.set(missingSourcesOnlyDefaults, forKey: Keys.missingSourcesOnlyDefaults) }
    }

    // 接入模型（草稿值，保存后由 CLI 写入 .env）
    @Published var modelBaseURL: String = "" {
        didSet { if modelBaseURL != oldValue { modelStatus = nil; modelList.removeAll() } }
    }
    @Published var modelAPIKey: String = "" {
        didSet { if modelAPIKey != oldValue { modelStatus = nil; modelList.removeAll() } }
    }
    @Published var modelName: String = "" {
        didSet { if modelName != oldValue { modelStatus = nil } }
    }
    @Published private(set) var savedModel = ModelConfig()
    @Published private(set) var modelStatus: ModelStatusNote?
    @Published private(set) var modelList: [String] = []
    @Published private(set) var scheduleState = ScheduleState()
    @Published private(set) var scheduleLogPreview: String?
    /// 保存 / 启用前预检发现缺失项时，等待用户确认的待执行命令。
    @Published private(set) var schedulePendingConfirmation: SchedulePreflightConfirmation?
    /// 点击「同步为默认来源」后等待用户确认的现场。
    @Published private(set) var scheduleSyncConfirmation: ScheduleSyncConfirmation?
    /// 点击次要入口「强制全新重跑…」后等待用户确认的现场。
    @Published private(set) var scheduleFreshRetryConfirmation: ScheduleFreshRetryConfirmation?
    /// 正在后台运行 `sift schedule preflight`；用于禁用重复点击。
    @Published private(set) var isCheckingSchedulePreflight = false
    /// 测试可替换预检执行器；默认调用真实 CLI。
    var schedulePreflightProvider: ((URL, [String], [String: String]) -> Result<SchedulePreflightResult, SchedulePreflightFailure>)?
    /// 测试可替换定时任务状态读取器；默认调用 `sift schedule show --json`。
    var scheduleStatusProvider: ((URL?, [String: String]) -> ScheduleState)?
    /// 测试可替换命令启动器，避免真的起子进程。
    var scheduleCommandLauncher: ((String, [String]) -> Void)?
    private var snapshotSession = UUID()
    private var vaultMonitor: VaultFileMonitor?
    private var vaultMonitorRootPath: String?
    private var vaultMonitorTask: DispatchWorkItem?
    private var lastTodoReminderDay: String?
    /// 定时任务编辑草稿放在 AppModel：切换页面再回来也不会被重建的视图重置。
    @Published var scheduleTime = "23:30" {
        didSet { if !syncingScheduleDraft && scheduleTime != oldValue { scheduleDraftEdited = true } }
    }
    @Published var scheduleTarget = ScheduleCLI.today {
        didSet { if !syncingScheduleDraft && scheduleTarget != oldValue { scheduleDraftEdited = true } }
    }
    @Published var schedulePipeline = true {
        didSet { if !syncingScheduleDraft && schedulePipeline != oldValue { scheduleDraftEdited = true } }
    }
    private var scheduleSession = UUID()
    private var scheduleDraftEdited = false
    private var syncingScheduleDraft = false

    private let defaults: UserDefaults
    private let runner = SiftRunner()
    private let wikiRunner = SiftRunner()
    private let cliRunner = SiftRunner()
    let notifications: NotificationCoordinator
    @Published private(set) var notificationsEnabled = true
    @Published private(set) var notificationAuthorizationStatus: NotificationAuthorizationStatus = .notDetermined
    /// 最近一次点击完成后的撤销 Toast；nil 表示没有可撤销操作。
    @Published var todoUndo: TodoUndoState?
    /// 最近一次勾选 / 配置 / 置顶失败原因（供界面提示 / 测试断言）。
    @Published var todoCompletionError: String?
    /// 撤销 Toast 停留时长（默认 5 秒；测试可缩短）。
    var todoUndoDuration: TimeInterval = 5
    private var todoUndoTimer: Task<Void, Never>?
    /// 最近一次待办错误的发起界面；只有发起界面展示错误弹窗。
    @Published private(set) var todoErrorSurface: TodoPresentationSurface = .dashboard
    /// 测试可替换子进程执行器；默认走 SiftRunner。
    var runProcessLauncher: ((URL, [String], [String: String], @escaping (String) -> Void, @escaping (Int32) -> Void) throws -> Void)?
    private var taskBatch: TaskNotificationBatch?
    private var scheduleTriggeredByApp = false
    private var scheduleBaselineFingerprint: String?
    private var notificationWatcherStarted = false
    private var scheduleMonitor: ScheduleFileMonitor?
    private var watchedScheduleLastRunPath: String?
    private var lastObservedScheduleData: Data?
    private var isCheckingScheduleResult = false
    private var isHandlingBackgroundNotification = false
    /// 测试可替换后台 URL 处理完成后的退出动作，避免测试进程真的 exit。
    var backgroundExitHandler: (() -> Void)?
    /// 测试观察 watcher 是否已完成启动水位初始化。
    var hasStartedScheduleWatcher: Bool { watchedScheduleLastRunPath != nil && scheduleMonitor != nil }
    private var cliBuffer = ""
    private var lineBuffer = ""
    private var outputTail: [String] = []
    /// 当前命令的合并输出尾部（用于旧 CLI 拒绝 `--fresh` 的运行时判定）。
    private var runOutputBuffer = ""
    private var runStartedAt: Date?
    private var runCommand = ""
    private var runTitle = ""
    private var cancelledRun = false
    private var queue: [PlannedCommand] = []
    /// 「全部安装 / 全部移除」这类串联动作：当前命令成功后接着跑下一条。
    private var pendingRuns: [(title: String, arguments: [String])] = []
    private var queueDone = 0
    private var queueTotal = 0
    /// 正在跑（或等待重试）的命令；重试与「空结果」判定都靠它。
    private var currentCommand: PlannedCommand?
    /// 当前命令已经尝试过几次（从 1 开始）。
    private var attempts = 0
    /// 队列里是否有「总结来源」步骤；只有这种队列在全部为空时才跳过合并与编译。
    private var queueHasSummarize = false
    /// 队列针对的日期；判断「当天是否已有可用总结」时用。
    private var queueDay: String?
    /// 每个来源本轮总结的结局：成功 / 空 / 失败。
    private var summarizeOutcomes: [AgentSource: SummarizeOutcome] = [:]
    /// 本轮总结各来源被本地排除规则跳过的会话数（仅内存，不写入磁盘或 UserDefaults）。
    @Published private(set) var summarizeExcludedCounts: [AgentSource: Int] = [:]
    /// 本轮总结中整来源全部会话命中排除规则并被跳过的来源。
    @Published private(set) var summarizeExcludedAll: Set<AgentSource> = []
    /// 最近一次 / 本轮任务命中的本地凭据扫描条目（仅内存，不持久化，不含原值）。
    @Published private(set) var secretWarningItems: [SecretWarningItem] = []
    /// 按凭据类型汇总的命中条数。
    @Published private(set) var secretWarningCounts: [String: Int] = [:]
    @Published private(set) var secretWarningTotal = 0
    @Published private(set) var secretWarningIsRedacted = false
    @Published private(set) var secretWarningTruncated = false
    @Published private(set) var secretWarningSuggestsRedact = false
    /// 单条总结命令最多尝试 4 次：首次 + 3 次重试。
    private static let maxAttemptsPerCommand = 4
    private var runArguments: [String] = []
    private var modelListBuffer: [String] = []
    @Published private(set) var wikiLogs: [LogEntry] = []
    private var wikiSession = UUID()
    private var wikiBuffer = ""
    private var wikiEndpoint: URL?
    private var wikiPollTask: Task<Void, Never>?
    /// 正在跑的最新版本查询；避免定时检查与手动检查叠在一起。
    private var updateCheckTask: Task<Void, Never>?
    /// 定时检查的循环任务；启动后每 30 分钟醒一次，间隔够了才真查。
    private var updateWatcher: Task<Void, Never>?

    private enum Keys {
        static let binary = "siftBinaryPath"
        static let uv = "uvBinaryPath"
        static let home = "siftHomeOverride"
        static let legacySource = "defaultSource"
        static let sources = "defaultSources"
        static let missingSourcesOnlyDefaults = "missingSourcesOnlyDefaults"
        static let port = "wikiPort"
        static let guideSeen = "hasSeenGuide"
        static let skippedVersion = "skippedUpdateVersion"
        static let promptedVersion = "promptedUpdateVersion"
        static let lastUpdateCheck = "lastUpdateCheckAt"
        static let notificationsEnabled = "notificationsEnabled"
        static let includeIngestInPipeline = "includeIngestInPipeline"
        static let searchProject = "searchProjectPreference"
        static let searchDateRange = "searchDateRangePreference"
        static let searchCustomFrom = "searchCustomFromPreference"
        static let searchCustomTo = "searchCustomToPreference"
        static let searchSources = "searchSourcesPreference"
        static let searchKinds = "searchKindsPreference"
        static let searchExcludeSources = "searchExcludeSourcesPreference"
        static let searchExcludeKinds = "searchExcludeKindsPreference"
        static let searchSavedSearches = "searchSavedSearchesPreference"
    }

    /// 单个来源一轮总结的结局。
    private enum SummarizeOutcome {
        case ok
        case empty
        case failed
        case conflict
    }

    private struct TaskNotificationBatch {
        let id: UUID
        let displayTitle: String
        let day: String?
        var conflictDetected = false
        var conflictCount = 0
        var errorLine: String?
        var ended = false
    }

    private enum TaskBatchAbortOutcome {
        case cancelled
        case busy
        case allEmpty
        case allFailed
        case completed
        case stepFailed(exitCode: Int32, conflict: Bool, errorLine: String?)
    }

    init(
        defaults: UserDefaults = .standard,
        notificationCoordinator: NotificationCoordinator? = nil,
        summaryCoverageLoader: ((String, [String: String]) -> SummaryCoverageLoad)? = nil
    ) {
        self.defaults = defaults
        if let summaryCoverageLoader {
            self.summaryCoverageLoader = summaryCoverageLoader
        }
        let enabled = (defaults.object(forKey: Keys.notificationsEnabled) as? Bool) ?? true
        notificationsEnabled = enabled
        notifications = notificationCoordinator
            ?? NotificationEnvironment.makeCoordinator(defaults: defaults, enabled: enabled)
        let stored = defaults.stringArray(forKey: Keys.sources) ?? []
        let sources = Set(stored.compactMap(AgentSource.init(rawValue:)))
        let legacy = defaults.string(forKey: Keys.legacySource).flatMap(AgentSource.init(rawValue:))
        let initial: Set<AgentSource> = sources.isEmpty ? [legacy ?? .claude] : sources
        binaryPathSetting = defaults.string(forKey: Keys.binary) ?? ""
        uvPathSetting = defaults.string(forKey: Keys.uv) ?? ""
        homeOverride = defaults.string(forKey: Keys.home) ?? ""
        defaultSources = initial
        summarizeSelection = initial
        missingSourcesOnlyDefaults = defaults.bool(forKey: Keys.missingSourcesOnlyDefaults)
        let savedPort = defaults.integer(forKey: Keys.port)
        webPort = savedPort == 0 ? 8766 : savedPort
        let loadedModel = ModelConfigStore.load()
        savedModel = loadedModel
        modelBaseURL = loadedModel.baseURL
        modelAPIKey = loadedModel.apiKey
        modelName = loadedModel.model
        lastUpdateCheckAt = defaults.object(forKey: Keys.lastUpdateCheck) as? Date
        hidesDockIcon = DockIcon.isHidden(in: defaults)
        if defaults == .standard {
            let initialLanguage = AppLanguage.stored(in: defaults)
            appLanguage = initialLanguage
            AppLanguage.apply(initialLanguage)
        } else {
            appLanguage = .system
        }
        includeIngestInPipeline = (defaults.object(forKey: Keys.includeIngestInPipeline) as? Bool) ?? false
        if let saved = defaults.string(forKey: Keys.searchProject) {
            let trimmed = saved.trimmingCharacters(in: .whitespacesAndNewlines)
            searchProject = trimmed.isEmpty ? nil : trimmed
        }
        isRestoringSearchFilters = true
        defer { isRestoringSearchFilters = false }
        if let rawRange = defaults.string(forKey: Keys.searchDateRange),
           let range = SearchDateRange(rawValue: rawRange) {
            searchDateRange = range
        }
        let loadedFrom = defaults.string(forKey: Keys.searchCustomFrom)
        if SearchDateInput.isValid(loadedFrom) {
            searchCustomFrom = SearchDateInput.normalized(loadedFrom)
        }
        let loadedTo = defaults.string(forKey: Keys.searchCustomTo)
        if SearchDateInput.isValid(loadedTo) {
            searchCustomTo = SearchDateInput.normalized(loadedTo)
        }
        searchSources = SearchFilters.normalizeSources(
            defaults.stringArray(forKey: Keys.searchSources) ?? []
        )
        searchKinds = SearchFilters.normalizeKinds(
            defaults.stringArray(forKey: Keys.searchKinds) ?? []
        ).filter { SearchFilterOptions.allKinds.contains($0) }
        searchExcludeSources = SearchFilters.normalizeSources(
            defaults.stringArray(forKey: Keys.searchExcludeSources) ?? []
        )
        searchExcludeKinds = SearchFilters.normalizeKinds(
            defaults.stringArray(forKey: Keys.searchExcludeKinds) ?? []
        ).filter { SearchFilterOptions.allKinds.contains($0) }
        savedSearches = SavedSearchStore.decode(defaults.data(forKey: Keys.searchSavedSearches))
        if searchDateRange == .custom && searchCustomFrom == nil && searchCustomTo == nil {
            searchDateRange = .all
        }
        notifications.onAuthorizationChanged = { [weak self] status in
            self?.notificationAuthorizationStatus = status
        }
        notifications.mirrorPreference()
        reload()
        refreshCLI()
    }

    // MARK: - 派生信息

    var isRunning: Bool { runningTask != nil }

    var knowledgeRoot: URL? { snapshot.knowledgeRoot }

    var envForChild: [String: String] {
        var overrides: [String: String] = [:]
        if !homeOverride.isEmpty { overrides["SIFT_HOME"] = homeOverride }
        var env = SiftEnvironment.resolved(overrides: overrides)
        var dirs = (env["PATH"] ?? "/usr/bin:/bin").split(separator: ":").map(String.init)
        // 把 sift 所在目录放进 PATH：`sift setup-hooks` 会用 shutil.which("sift") 解析 hook 命令，
        // Finder 启动的 app 默认 PATH 里没有 ~/.local/bin，不加就会退化成 uv run。
        if let binary = binaryURL {
            let dir = binary.deletingLastPathComponent().path
            if !dirs.contains(dir) { dirs.insert(dir, at: 0) }
        }
        for extra in ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"] where !dirs.contains(extra) {
            dirs.append(extra)
        }
        env["PATH"] = dirs.joined(separator: ":")
        env["TERM"] = "dumb"
        env["NO_COLOR"] = "1"
        // 子进程 stdout 走管道，Python 默认块缓冲会把过程日志憋到进程退出才出来；
        // 定时任务重跑的阶段日志要实时进「本次执行输出」。
        env["PYTHONUNBUFFERED"] = "1"
        // App 发起的子进程由客户端自己负责通知，CLI 不再后台唤醒。
        env["CHATSIFT_NO_MACOS_NOTIFY_WAKE"] = "1"
        return env
    }

    var envForDisplay: [String: String] {
        var overrides: [String: String] = [:]
        if !homeOverride.isEmpty { overrides["SIFT_HOME"] = homeOverride }
        return SiftEnvironment.resolved(overrides: overrides)
    }

    // MARK: - 刷新

    func reload(scanVault: Bool = true) {
        // 根 / 二进制 / Wiki 根刷新路径：取消在途 Wiki 检查并清空结果与提示。
        cancelWikiLint()
        let discovered = binaryResolver(binaryPathSetting)
        let changed = discovered != binaryURL
        binaryURL = discovered
        // 只在可执行文件变了或还没读到过版本时重新跑，避免每次刷新都多起一个进程。
        if changed || cliVersion == nil { refreshCliVersion() }
        // 任何命令结束 / 知识库重载都清空覆盖缓存并重扫当前选中日期（只读）。
        reloadSummaryCoverage()
        guard scanVault else { return }
        let env = envForChild
        let session = UUID()
        snapshotSession = session
        // 知识库在 iCloud / 外置盘时目录扫描可能卡住；放到后台，主线程先保持可交互。
        Task.detached(priority: .utility) {
            let snapshot = VaultScanner.scan(env: env)
            await MainActor.run { [weak self] in
                guard let self, self.snapshotSession == session else { return }
                withAnimation(.easeOut(duration: 0.15)) { self.snapshot = snapshot }
                self.ensureVaultMonitor(for: snapshot.knowledgeRoot)
                self.maybeNotifyTodoReminder(snapshot)
            }
        }
    }

    // MARK: - 文件变更监听与待办提醒

    /// 知识库根目录变了就重建 FSEvents 监听；事件做 350ms 抖动合并后重扫快照。
    @MainActor
    private func ensureVaultMonitor(for root: URL?) {
        let path = root?.standardizedFileURL.path
        guard path != vaultMonitorRootPath else { return }
        vaultMonitorTask?.cancel()
        vaultMonitorTask = nil
        vaultMonitor?.stop()
        vaultMonitor = nil
        vaultMonitorRootPath = path
        guard let path else { return }
        let monitor = VaultFileMonitor()
        monitor.start(paths: [path]) { [weak self] in
            guard let self else { return }
            self.vaultMonitorTask?.cancel()
            let work = DispatchWorkItem { [weak self] in
                guard let self else { return }
                self.reload()
            }
            self.vaultMonitorTask = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: work)
        }
        vaultMonitor = monitor
    }

    /// 每个自然日最多发一次未完成待办桌面提醒；只报数量，不放正文。
    @MainActor
    private func maybeNotifyTodoReminder(_ snapshot: VaultSnapshot) {
        guard notificationsEnabled,
              let overview = snapshot.todoOverview,
              overview.config.remind,
              overview.openCount > 0 else { return }
        let day = snapshot.today
        guard lastTodoReminderDay != day else { return }
        lastTodoReminderDay = day
        let highCount = overview.items.filter { $0.priority == "高" }.count
        notifications.sendTodoReminder(day: day, openCount: overview.openCount, highCount: highCount)
    }

    /// 当前待办配置；没有待办目录时返回 nil。
    func currentTodoConfig() -> TodoConfig? {
        guard let root = snapshot.todoOverview?.todoRoot else { return nil }
        return TodoConfig.load(todoRoot: root)
    }

    /// 该界面是否应展示待办错误提示。
    func isPresentingTodoError(on surface: TodoPresentationSurface) -> Bool {
        todoCompletionError != nil && todoErrorSurface == surface
    }

    /// 只在错误发起界面关闭错误提示；另一界面不误清。
    func clearTodoError(for surface: TodoPresentationSurface) {
        guard todoErrorSurface == surface else { return }
        todoCompletionError = nil
    }

    /// 从总览页 / 菜单栏修改待办配置并原子写回 `.chatsift-todo.json`，随后重扫。
    func updateTodoConfig(
        from surface: TodoPresentationSurface = .dashboard,
        _ mutate: (inout TodoConfig) -> Void
    ) {
        guard let root = snapshot.todoOverview?.todoRoot else { return }
        var config = TodoConfig.load(todoRoot: root)
        mutate(&config)
        config.windowDays = max(1, min(config.windowDays, 366))
        config.windows = Array(Set(config.windows.filter { (1...366).contains($0) })).sorted()
        do {
            try config.save(todoRoot: root)
            reload()
        } catch {
            todoErrorSurface = surface
            todoCompletionError = String(localized: "保存待办配置失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)
            append(String(localized: "保存待办配置失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    /// 切换一条待办的置顶状态：有账本时写账本，同时同步 `.chatsift-todo.json` 的 pinned。
    func toggleTodoPin(_ item: TodoOverviewItem, from surface: TodoPresentationSurface = .dashboard) {
        let key = item.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { return }
        guard let root = snapshot.todoOverview?.todoRoot ?? (item.isLedgerItem ? nil : item.url.deletingLastPathComponent()) else {
            return
        }
        do {
            if item.isLedgerItem, TodoLedgerStore.load(todoRoot: root) != nil {
                _ = try TodoLedgerStore.setPinned(todoRoot: root, itemID: item.ledgerID, pinned: !item.pinned)
            }
            var config = TodoConfig.load(todoRoot: root)
            if item.pinned {
                config.pinned.removeAll { $0 == key }
            } else if !config.pinned.contains(key) {
                config.pinned.append(key)
            }
            try config.save(todoRoot: root)
            todoCompletionError = nil
            append(item.pinned ? String(localized: "已取消置顶：\(item.text)", bundle: AppLanguage.currentBundle) : String(localized: "已置顶：\(item.text)", bundle: AppLanguage.currentBundle), kind: .notice)
            reload()
        } catch {
            let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            todoErrorSurface = surface
            todoCompletionError = message
            append(String(localized: "更新待办置顶失败：\(message)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    /// 点击复选框即完成：账本条目写账本并回写 Markdown，无账本时沿用旧 Markdown 回写；
    /// 完成后弹出 5 秒撤销 Toast（不再使用确认弹窗）。
    func completeTodo(_ item: TodoOverviewItem, from surface: TodoPresentationSurface = .dashboard) {
        let root = snapshot.todoOverview?.todoRoot ?? item.url.deletingLastPathComponent()
        do {
            if item.isLedgerItem, TodoLedgerStore.load(todoRoot: root) != nil {
                let config = TodoConfig.load(todoRoot: root)
                _ = try TodoLedgerStore.complete(
                    todoRoot: root,
                    itemID: item.ledgerID,
                    config: config
                )
            } else {
                try TodoCompleter.complete(item: item, todoRoot: root)
            }
            todoCompletionError = nil
            todoErrorSurface = surface
            presentTodoUndo(
                item: item,
                surface: surface,
                message: String(localized: "已完成：\(item.text)", bundle: AppLanguage.currentBundle)
            )
            append(String(localized: "已标记待办完成：\(item.day) · \(item.text)", bundle: AppLanguage.currentBundle), kind: .notice)
            reload()
        } catch {
            let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            todoErrorSurface = surface
            todoCompletionError = message
            append(String(localized: "标记待办完成失败：\(message)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    /// 兼容旧调用名：现在直接完成，不再进入确认弹窗。
    func requestCompleteTodo(_ item: TodoOverviewItem, from surface: TodoPresentationSurface = .dashboard) {
        completeTodo(item, from: surface)
    }

    /// 撤销最近一次点击完成：恢复为 open（账本 + 按配置回写 Markdown）。
    func undoTodoCompletion() {
        guard let undo = todoUndo else { return }
        todoUndoTimer?.cancel()
        todoUndoTimer = nil
        todoUndo = nil
        let root = snapshot.todoOverview?.todoRoot ?? undo.item.url.deletingLastPathComponent()
        let today = snapshot.todoOverview?.today ?? SiftDate.today
        do {
            if undo.item.isLedgerItem, TodoLedgerStore.load(todoRoot: root) != nil {
                let config = TodoConfig.load(todoRoot: root)
                _ = try TodoLedgerStore.reopen(
                    todoRoot: root,
                    itemID: undo.item.ledgerID,
                    config: config,
                    note: "用户撤销完成",
                    today: today
                )
            } else {
                try TodoCompleter.reopen(item: undo.item, todoRoot: root)
            }
            todoCompletionError = nil
            append(String(localized: "已撤销完成：\(undo.item.text)", bundle: AppLanguage.currentBundle), kind: .notice)
            reload()
        } catch {
            let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            todoErrorSurface = undo.surface
            todoCompletionError = message
            append(String(localized: "撤销待办完成失败：\(message)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    func dismissTodoUndo() {
        todoUndoTimer?.cancel()
        todoUndoTimer = nil
        todoUndo = nil
    }

    private func presentTodoUndo(item: TodoOverviewItem, surface: TodoPresentationSurface, message: String) {
        todoUndoTimer?.cancel()
        let state = TodoUndoState(
            item: item,
            surface: surface,
            message: message,
            expiresAt: Date().addingTimeInterval(todoUndoDuration)
        )
        todoUndo = state
        let targetID = state.id
        let delay = max(0, todoUndoDuration)
        todoUndoTimer = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard !Task.isCancelled else { return }
            if self?.todoUndo?.id == targetID {
                self?.todoUndo = nil
                self?.todoUndoTimer = nil
            }
        }
    }

    /// 确认 `needs_confirm` 条目已完成（写账本 done，不弹确认框）。
    func confirmTodo(_ item: TodoOverviewItem, from surface: TodoPresentationSurface = .dashboard) {
        completeTodo(item, from: surface)
    }

    /// 驳回 `needs_confirm` 或恢复系统自动处理的条目：回到 open 并写入防误判锁。
    func reopenTodo(_ item: TodoOverviewItem, note: String = "", from surface: TodoPresentationSurface = .dashboard) {
        guard item.isLedgerItem else { return }
        let root = snapshot.todoOverview?.todoRoot ?? item.url.deletingLastPathComponent()
        let today = snapshot.todoOverview?.today ?? SiftDate.today
        do {
            let config = TodoConfig.load(todoRoot: root)
            _ = try TodoLedgerStore.reopen(
                todoRoot: root,
                itemID: item.ledgerID,
                config: config,
                note: note,
                today: today
            )
            todoCompletionError = nil
            append(String(localized: "已恢复为未完成：\(item.text)", bundle: AppLanguage.currentBundle), kind: .notice)
            reload()
        } catch {
            let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            todoErrorSurface = surface
            todoCompletionError = message
            append(String(localized: "恢复待办失败：\(message)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    /// `+7天` 延期并恢复 open（账本条目）。
    func snoozeTodo(_ item: TodoOverviewItem, days: Int = 7, from surface: TodoPresentationSurface = .dashboard) {
        guard item.isLedgerItem else { return }
        let root = snapshot.todoOverview?.todoRoot ?? item.url.deletingLastPathComponent()
        let today = snapshot.todoOverview?.today ?? SiftDate.today
        do {
            let config = TodoConfig.load(todoRoot: root)
            _ = try TodoLedgerStore.snooze(
                todoRoot: root,
                itemID: item.ledgerID,
                days: days,
                config: config,
                today: today
            )
            todoCompletionError = nil
            append(String(localized: "已延期 \(days) 天：\(item.text)", bundle: AppLanguage.currentBundle), kind: .notice)
            reload()
        } catch {
            let message = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
            todoErrorSurface = surface
            todoCompletionError = message
            append(String(localized: "延期待办失败：\(message)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    /// 立即核对：跑 `sift todo reconcile`，完成后自动重扫快照。
    func runTodoReconcileNow() {
        run(String(localized: "核对待办", bundle: AppLanguage.currentBundle), arguments: ["todo", "reconcile"])
    }

    /// 浏览器 / 菜单栏勾选后重新扫描当前快照，保持界面即时更新。
    func reloadTodoSnapshot() {
        reload()
    }

    /// 后台跑一次 `sift --version`，回来只在入口没被换掉时写回。
    ///
    /// 装 / 卸 / 更新之后必须显式调一次：`uv tool upgrade` 改的是同一路径下的内容，
    /// `binaryURL` 不变，`reload()` 的「路径变了才重读」判断跳过了这里，
    /// 结果「CLI 版本」停在旧值、`uv tool 记录` 却是新的，界面自相矛盾。
    private func refreshCliVersion(done: ((String?) -> Void)? = nil) {
        guard let binary = binaryURL else {
            cliVersion = nil
            done?(nil)
            return
        }
        Task.detached(priority: .utility) {
            let version = BuildInfo.siftVersion(at: binary)
            await MainActor.run { [weak self] in
                guard let self, self.binaryURL == binary else { return }
                self.cliVersion = version
                // 已经知道最新 Release 就不用再问一次网络：按新版本本地重算，
                // 否则「可更新到 2.0.1」会一直挂在一个已经更新完的 CLI 上。
                if let release = self.latestRelease {
                    self.updateCheck = CLIManager.updateState(installed: version, latest: release.version)
                } else {
                    self.updateCheck = .idle
                }
                done?(version)
            }
        }
    }

    /// `uv tool list` 说装的是这个版本，`sift --version` 报的是另一个：
    /// 要么装了一半，要么界面上选中的 sift 不是 uv 装的那一个。
    var cliVersionDiverged: Bool {
        guard let tool = toolVersion, let cli = cliVersion else { return false }
        return tool != cli
    }

    // MARK: - 日志

    func append(_ text: String, kind: LogEntry.Kind = .output) {
        logs.append(LogEntry(text: text, kind: kind))
        if logs.count > 800 { logs.removeFirst(logs.count - 800) }
    }

    func clearLogs() { logs.removeAll() }

    private func consume(_ chunk: String) {
        runOutputBuffer += chunk
        if runOutputBuffer.count > 16_384 {
            runOutputBuffer = String(runOutputBuffer.suffix(16_384))
        }
        // `ingest --json` 的输出单独缓冲，结束时解析成结构化结果与可读摘要，
        // 不把整段 JSON 逐行灌进活动日志。
        if runCommand == "ingest", runArguments.contains("--json") {
            ingestOutputBuffer += chunk
            return
        }
        lineBuffer += chunk
        while let idx = lineBuffer.firstIndex(of: "\n") {
            let line = String(lineBuffer[lineBuffer.startIndex..<idx]).replacingOccurrences(of: "\r", with: "")
            lineBuffer.removeSubrange(lineBuffer.startIndex...idx)
            if !line.isEmpty {
                append(line)
                advanceProgress(with: line)
                recordTail(line)
                ingestDoctor(line)
                ingestModel(line)
            }
        }
    }

    private func flushBuffer() {
        let rest = lineBuffer.replacingOccurrences(of: "\r", with: "")
        lineBuffer.removeAll()
        if !rest.isEmpty { append(rest) }
    }

    // MARK: - 跑命令

    func run(
        _ title: String,
        arguments: [String],
        workingDirectory: URL? = nil,
        envOverrides: [String: String] = [:]
    ) {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        // 队列内的步骤共用同一轮凭据提示；独立启动的新命令先清掉上一轮结果。
        if currentCommand == nil { clearSecretWarnings() }
        guard let binary = binaryURL else {
            append(String(localized: "找不到 sift 可执行文件，先去「设置」里指定路径。", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        lineBuffer.removeAll()
        outputTail.removeAll()
        runOutputBuffer.removeAll()
        let command = arguments.first ?? ""
        let capturesIngestJSON = command == "ingest" && arguments.contains("--json")
        if capturesIngestJSON {
            ingestOutputBuffer = ""
            ingestResult = nil
        }
        runningTask = title
        isCancelling = false
        cancelledRun = false
        runStartedAt = Date()
        runTitle = title
        runArguments = arguments
        runCommand = command
        if taskBatch == nil, let implicit = Self.implicitTaskBatch(arguments: arguments) {
            taskBatch = implicit
        }
        if command == "doctor" { doctorChecks.removeAll() }
        if command == "model" {
            modelStatus = nil
            modelListBuffer.removeAll()
            if arguments.dropFirst().first == "list" { modelList.removeAll() }
        }
        progress = TaskProgress(
            title: title,
            command: command,
            startedAt: Date(),
            steps: ProgressPlan.steps(for: arguments)
        )
        append("$ sift " + arguments.joined(separator: " "), kind: .command)
        var env = envForChild
        for (key, value) in envOverrides { env[key] = value }
        do {
            let onOutput: (String) -> Void = { [weak self] chunk in self?.consume(chunk) }
            let onExit: (Int32) -> Void = { [weak self] code in self?.finish(code) }
            if let launcher = runProcessLauncher {
                try launcher(binary, arguments, env, onOutput, onExit)
            } else {
                try runner.start(
                    binary: binary,
                    arguments: arguments,
                    environment: env,
                    workingDirectory: workingDirectory,
                    onOutput: onOutput,
                    onExit: onExit
                )
            }
        } catch {
            runningTask = nil
            append(String(localized: "启动失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle), kind: .failure)
            if taskBatch != nil {
                abortQueue(
                    reason: String(localized: "启动失败", bundle: AppLanguage.currentBundle),
                    outcome: .stepFailed(
                        exitCode: 1,
                        conflict: false,
                        errorLine: String(localized: "启动失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle)
                    )
                )
            }
        }
    }

    private static func implicitTaskBatch(arguments: [String]) -> TaskNotificationBatch? {
        let command = arguments.first ?? ""
        let titles: [String: String] = [
            "summarize": String(localized: "总结来源", bundle: AppLanguage.currentBundle),
            "digest": String(localized: "合并汇总", bundle: AppLanguage.currentBundle),
            "compile": String(localized: "编译 Wiki", bundle: AppLanguage.currentBundle),
            "ingest": String(localized: "摄入原文", bundle: AppLanguage.currentBundle),
            "pipeline": String(localized: "流水线", bundle: AppLanguage.currentBundle),
        ]
        guard let title = titles[command] else { return nil }
        let rest = Array(arguments.dropFirst())
        var day: String?
        if let index = rest.firstIndex(of: "--date"), rest.indices.contains(index + 1) {
            day = rest[index + 1]
        } else if command == "summarize" || command == "digest" {
            day = SiftDate.today
        }
        return TaskNotificationBatch(
            id: UUID(),
            displayTitle: title,
            day: day
        )
    }

    private func finish(_ code: Int32) {
        flushBuffer()
        let wasIngestJSON = runCommand == "ingest" && runArguments.contains("--json")
        if wasIngestJSON {
            finishIngestCapture(code: code)
        } else if ["summarize", "digest", "compile", "ingest", "pipeline"].contains(runCommand) {
            if let notice = SecretWarningNotice.parse(text: runOutputBuffer)
                ?? SecretWarningNotice.parse(lines: outputTail) {
                recordSecretWarningNotice(notice)
            }
        }
        if let started = runStartedAt {
            let record = RunRecord(
                title: runTitle,
                command: runCommand,
                startedAt: started,
                duration: Date().timeIntervalSince(started),
                exitCode: code,
                cancelled: cancelledRun,
                tail: outputTail
            )
            history.insert(record, at: 0)
            if history.count > 20 { history.removeLast(history.count - 20) }
        }
        runStartedAt = nil
        runningTask = nil
        progress = nil
        isCancelling = false
        lastExit = code
        append(code == 0 ? String(localized: "完成", bundle: AppLanguage.currentBundle) : String(localized: "结束：\(ExitStatusPresentation.shortTitle(for: code, cancelled: cancelledRun))", bundle: AppLanguage.currentBundle), kind: code == 0 ? .success : .failure)
        if runCommand == "schedule",
           runArguments.dropFirst().first == "retry",
           runArguments.contains("--fresh"),
           ScheduleRetryUI.isUnsupportedFreshCLI(
               exitCode: code,
               stdout: runOutputBuffer,
               stderr: ""
           ) {
            append(ScheduleRetryUI.unsupportedFreshHint, kind: .notice)
        }
        let operationBusy = PipelineExit.isOperationBusy(code)
        if code != 0, code != PipelineExit.emptySource, !operationBusy, !cancelledRun,
           let log = VaultScanner.runLogPath(env: envForChild) {
            // 内存日志重启就没了，把 sift 落盘的完整报错指出来；忙碌不是故障，不提示日志
            append(String(localized: "完整报错：\(log.path)", bundle: AppLanguage.currentBundle), kind: .notice)
        }
        if runCommand == "model" { finishModel(code: code) }
        if runCommand == "schedule" {
            if code == 0 {
                scheduleDraftEdited = false
                applyScheduleCommandSuccess()
            }
            refreshSchedule()
        }
        completeCommand(
            command: runCommand,
            arguments: runArguments,
            code: code,
            tail: outputTail
        )
        let command = currentCommand
        currentCommand = nil
        let wasCancelled = cancelledRun
        cancelledRun = false

        // 一键生成完整报告：仅成功结束时自动打开 outputs/lint.md，失败 / 中断不打开。
        if wikiLintOpenReportAfterGenerate,
           runCommand == "wiki",
           runArguments == WikiLintCLI.reportArguments {
            wikiLintOpenReportAfterGenerate = false
            if code == 0, !wasCancelled {
                openWikiLintReport()
            }
        }

        if wasCancelled {
            abortQueue(reason: String(localized: "已中断", bundle: AppLanguage.currentBundle), outcome: .cancelled)
            reload()
            if wasIngestJSON { refreshIngestPreview(preserveResult: true) }
            return
        }

        // 公共操作锁被占用：不自动重试、不继续队列，也不当成故障留完整报错提示。
        if operationBusy {
            append(String(localized: "已有任务正在运行，请稍后再试", bundle: AppLanguage.currentBundle), kind: .notice)
            pendingRuns.removeAll()
            abortQueue(reason: String(localized: "已有任务正在运行，请稍后再试", bundle: AppLanguage.currentBundle), outcome: .busy)
            reload()
            if wasIngestJSON { refreshIngestPreview(preserveResult: true) }
            return
        }

        if runCommand == "schedule", scheduleTriggeredByApp,
           let sub = runArguments.dropFirst().first, sub == "run" || sub == "retry" {
            scheduleTriggeredByApp = false
            notifyScheduleCommandFinished(exitCode: code)
        }

        // 串联动作（全部安装 / 全部移除）：成功才继续，失败或中断就停在原地。
        if !pendingRuns.isEmpty {
            if code != 0 {
                append(String(localized: "后续步骤不再执行：\(ExitStatusPresentation.shortTitle(for: code))。", bundle: AppLanguage.currentBundle), kind: .notice)
                pendingRuns.removeAll()
            } else {
                let next = pendingRuns.removeFirst()
                append(String(localized: "继续：\(next.title)", bundle: AppLanguage.currentBundle), kind: .notice)
                run(next.title, arguments: next.arguments)
                return
            }
        }

        if let source = command?.source {
            let exclusionNotice = SummaryExclusionNotice.parse(
                lines: outputTail,
                defaultSource: source
            )
            if let exclusionNotice {
                let owner = exclusionNotice.source ?? source
                if let count = exclusionNotice.count {
                    summarizeExcludedCounts[owner] = count
                }
                if exclusionNotice.excludedAll {
                    summarizeExcludedAll.insert(owner)
                }
            }
            // 总结来源这一步：空 = 跳过继续；普通异常 = 重试，仍失败才标记错误并继续。
            if code == 0 {
                summarizeOutcomes[source] = .ok
            } else if code == PipelineExit.emptySource {
                summarizeOutcomes[source] = .empty
                if exclusionNotice?.excludedAll == true {
                    append(String(localized: "\(source.title)：全部会话命中本地排除规则，已跳过", bundle: AppLanguage.currentBundle), kind: .notice)
                } else {
                    append(String(localized: "\(source.title)：当天没有对话记录，标记为空并继续。", bundle: AppLanguage.currentBundle), kind: .notice)
                }
                reload()
                startNextInQueue()
                return
            } else if code == PipelineExit.summaryConflict {
                summarizeOutcomes[source] = .conflict
                if var batch = taskBatch {
                    batch.conflictDetected = true
                    batch.conflictCount += 1
                    if batch.errorLine == nil {
                        batch.errorLine = String(localized: "\(source.title)：生成期间笔记被修改，已暂停写入", bundle: AppLanguage.currentBundle)
                    }
                    taskBatch = batch
                }
                append(String(localized: "\(source.title)：生成期间笔记被修改，已暂停写入，未自动重试。", bundle: AppLanguage.currentBundle), kind: .failure)
                reload()
                startNextInQueue()
                return
            } else if attempts < Self.maxAttemptsPerCommand, let command {
                attempts += 1
                currentCommand = command
                append(
                    String(localized: "\(source.title) 失败（\(ExitStatusPresentation.shortTitle(for: code))），第 \(attempts)/\(Self.maxAttemptsPerCommand) 次尝试…", bundle: AppLanguage.currentBundle),
                    kind: .failure
                )
                launch(command)
                return
            } else {
                summarizeOutcomes[source] = .failed
                if var batch = taskBatch {
                    if batch.errorLine == nil {
                        batch.errorLine = TaskOutcomeClassifier.firstErrorLine(in: outputTail)
                            ?? String(localized: "\(source.title) 已尝试 \(attempts) 次仍失败", bundle: AppLanguage.currentBundle)
                    }
                    taskBatch = batch
                }
                append(
                    String(localized: "\(source.title) 已尝试 \(attempts) 次仍失败，标记为错误并继续后续步骤。", bundle: AppLanguage.currentBundle),
                    kind: .failure
                )
                reload()
                startNextInQueue()
                return
            }
        } else if code != 0 {
            // 合并 / 编译等步骤失败就停下：后面没有意义了。
            let conflict = TaskOutcomeClassifier.isConflict(exitCode: code, outputLines: outputTail)
            let statusTitle = ExitStatusPresentation.shortTitle(for: code)
            let errorLine = TaskOutcomeClassifier.firstErrorLine(in: outputTail)
                ?? String(localized: "上一步失败：\(statusTitle)", bundle: AppLanguage.currentBundle)
            abortQueue(
                reason: String(localized: "上一步失败：\(statusTitle)", bundle: AppLanguage.currentBundle),
                outcome: .stepFailed(exitCode: code, conflict: conflict, errorLine: errorLine)
            )
            reload()
            if wasIngestJSON { refreshIngestPreview(preserveResult: true) }
            return
        }

        let affectsVault = !(runCommand == "schedule"
            && ["set", "enable", "disable", "remove"].contains(runArguments.dropFirst().first ?? ""))
        // 编译成功后：若 Wiki 检查区块当前已有结构化结果，自动重新执行一次只读检查刷新结果；
        // 未加载结果时保持 idle，不主动发起进程。
        let refreshWikiAfterCompile = runCommand == "compile" && code == 0 && wikiLintState.isLoaded
        reload(scanVault: affectsVault)
        if refreshWikiAfterCompile { checkWiki() }
        startNextInQueue()
        if wasIngestJSON { refreshIngestPreview(preserveResult: true) }
    }

    func cancel() {
        guard isRunning, !isCancelling else { return }
        isCancelling = true
        cancelledRun = true
        pendingRuns.removeAll()
        clearSecretWarnings()
        append(String(localized: "正在中断：整棵进程树 SIGINT，2.5 秒不退出就升级 SIGTERM / SIGKILL…", bundle: AppLanguage.currentBundle), kind: .notice)
        runner.interrupt()
    }

    private func recordTail(_ line: String) {
        outputTail.append(line)
        if outputTail.count > 60 { outputTail.removeFirst(outputTail.count - 60) }
    }

    /// `sift ingest --json` 结束：从缓冲提取最外层 JSON，写可读摘要到活动日志并保存结果。
    /// 非法 JSON / IngestError 回退到单行 ≤160 字符错误；busy / 中断不写失败摘要。
    private func finishIngestCapture(code: Int32) {
        let output = ingestOutputBuffer
        ingestOutputBuffer = ""
        guard !cancelledRun, !PipelineExit.isOperationBusy(code) else { return }
        if let notice = SecretWarningNotice.parse(text: output) {
            recordSecretWarningNotice(notice)
        }
        if let json = IngestCLI.extractJSONObject(from: output),
           let response = IngestCLI.parseResponse(json) {
            ingestResult = response
            for line in IngestCLI.summaryLines(for: response) {
                let kind: LogEntry.Kind = (line.hasPrefix("失败：") || line.hasPrefix("Failed:")) ? .failure : .output
                append(line, kind: kind)
                recordTail(line)
            }
            let failures = response.failureCount
            if failures > 0 {
                let line = String(localized: "\(failures) 篇失败", bundle: AppLanguage.currentBundle)
                append(line, kind: .failure)
                recordTail(line)
            }
            return
        }
        let message = IngestCLI.errorMessage(stderr: output, stdout: "", exitCode: code)
        append(message, kind: .failure)
        recordTail(message)
    }

    /// 体检输出解析成结构化结果，供页面直接渲染。
    private func ingestDoctor(_ line: String) {
        guard runCommand == "doctor" else { return }
        if let (level, title) = DoctorParser.parseHeader(line) {
            doctorChecks.append(DoctorCheck(level: level, title: title))
        } else if DoctorParser.isDetail(line), !doctorChecks.isEmpty {
            let detail = line.trimmingCharacters(in: .whitespaces)
            let last = doctorChecks.count - 1
            let existing = doctorChecks[last].detail
            doctorChecks[last].detail = existing.isEmpty ? detail : existing + " " + detail
        }
    }

    /// 从 CLI 的阶段日志推断进度；匹配不到也不影响日志显示。
    private func advanceProgress(with line: String) {
        guard var current = progress else { return }
        current.detail = line
        if let index = ProgressPlan.match(line, command: current.command, stepCount: current.steps.count) {
            current = ProgressPlan.advance(current, to: index)
        }
        progress = current
    }

    // MARK: - 接入模型

    var modelConfigFilled: Bool {
        !modelBaseURL.trimmingCharacters(in: .whitespaces).isEmpty
            && !modelAPIKey.trimmingCharacters(in: .whitespaces).isEmpty
            && !modelName.trimmingCharacters(in: .whitespaces).isEmpty
    }

    /// 测试可替换模型配置读取器；默认读取 `.env`。
    var modelConfigLoader: () -> ModelConfig = { ModelConfigStore.load() }

    /// 从 `.env` 重新读一遍；保存或清除之后调用，保证界面显示的是文件里的真值。
    func reloadModelConfig() {
        modelStatus = nil
        let config = modelConfigLoader()
        savedModel = config
        modelBaseURL = config.baseURL
        modelAPIKey = config.apiKey
        modelName = config.model
    }

    /// 草稿值作为子进程环境变量传入，Key 不会出现在命令行参数里。
    private func modelOverrides() -> [String: String] {
        var overrides: [String: String] = [:]
        let base = modelBaseURL.trimmingCharacters(in: .whitespaces)
        let key = modelAPIKey.trimmingCharacters(in: .whitespaces)
        let name = modelName.trimmingCharacters(in: .whitespaces)
        if !base.isEmpty { overrides[ModelConfigStore.baseURLKey] = base }
        if !key.isEmpty { overrides[ModelConfigStore.apiKeyKey] = key }
        if !name.isEmpty { overrides[ModelConfigStore.modelKey] = name }
        return overrides
    }

    /// 当前是否正在运行 `sift model ...` 系列任务（不依赖界面语言文案）。
    var isRunningModelTask: Bool {
        isRunning && runCommand == "model"
    }

    /// 交给 `sift model set`：它先测一次最小对话，通过后再备份并写入 `.env`（0600）。
    func saveModelConfig() {
        guard modelConfigFilled else {
            modelStatus = ModelStatusNote(level: .warn, text: String(localized: "接口地址、API Key、模型名都要填才能保存", bundle: AppLanguage.currentBundle))
            return
        }
        let name = modelName.trimmingCharacters(in: .whitespaces)
        run(
            String(localized: "保存模型配置", bundle: AppLanguage.currentBundle),
            arguments: ["model", "set", "--model", name],
            envOverrides: modelOverrides()
        )
    }

    func testModelConfig() {
        run(String(localized: "测试模型连接", bundle: AppLanguage.currentBundle), arguments: ["model", "test"], envOverrides: modelOverrides())
    }

    func listModels() {
        run(String(localized: "拉取模型列表", bundle: AppLanguage.currentBundle), arguments: ["model", "list"], envOverrides: modelOverrides())
    }

    func clearModelConfig() {
        run(String(localized: "清除模型配置", bundle: AppLanguage.currentBundle), arguments: ["model", "clear"])
    }

    private func ingestModel(_ line: String) {
        guard runCommand == "model" else { return }
        if runArguments.dropFirst().first == "list" {
            let name = line.trimmingCharacters(in: .whitespaces)
            if !name.isEmpty { modelListBuffer.append(name) }
        }
        if let note = ModelConfigStore.note(for: line) { modelStatus = note }
    }

    func finishModel(code: Int32, arguments: [String]? = nil) {
        let args = arguments ?? runArguments
        let sub = args.dropFirst().first ?? ""
        switch (sub, code) {
        case ("list", 0):
            modelList = modelListBuffer
            modelStatus = ModelStatusNote(level: .ok, text: String(localized: "拉到 \(modelList.count) 个模型", bundle: AppLanguage.currentBundle))
        case ("set", 0):
            let result = modelStatus
            reloadModelConfig()
            modelStatus = result
        case ("clear", 0):
            reloadModelConfig()
        case ("set", _):
            if modelStatus?.level != .fail {
                modelStatus = ModelStatusNote(
                    level: .fail,
                    text: String(localized: "保存失败，原配置仍生效；请检查地址 / Key / 模型名后重试，或查看日志", bundle: AppLanguage.currentBundle)
                )
            }
        case ("list", _):
            if modelList.isEmpty {
                modelStatus = ModelStatusNote(level: .fail, text: String(localized: "拉取失败，看一眼日志里的接口报错", bundle: AppLanguage.currentBundle))
            }
        default:
            break
        }
    }

    // MARK: - 定时任务

    /// 已保存的定时任务来源（按稳定顺序归一化）。
    ///
    /// 定时任务来源由 CLI 的 `schedule.json` 独立保存，客户端只读展示并原样传回；
    /// 与「常用设置 → 默认来源」不同不算未保存修改，也不应被保存动作静默覆盖。
    var scheduleSavedSources: [AgentSource] {
        ScheduleCLI.orderedSources(scheduleState.sources)
    }

    /// 保存 / 预检 / 启用时实际使用的来源：已配置且来源非空时保留已保存来源，
    /// 未配置或来源为空（异常数据）时回退「常用设置」的默认来源。
    var scheduleEffectiveSources: [AgentSource] {
        if scheduleState.configured, !scheduleSavedSources.isEmpty {
            return scheduleSavedSources
        }
        return orderedDefaults
    }

    /// 当前是否有未保存到定时任务的修改（只比较可编辑草稿字段：时间 / 日期 / 流水线）。
    var scheduleHasUnsavedChanges: Bool {
        guard scheduleState.configured else { return false }
        return !scheduleState.matchesDraft(
            time: scheduleTime,
            target: scheduleTarget,
            pipeline: schedulePipeline
        )
    }

    /// 已保存的定时任务来源是否与常用设置默认来源不同（独立来源）。
    var scheduleSourcesDrifted: Bool {
        guard scheduleState.configured else { return false }
        let saved = scheduleSavedSources
        guard !saved.isEmpty else { return false }
        return saved != orderedDefaults
    }

    /// 当前是否有定时任务命令正在执行。
    var isRunningSchedule: Bool {
        isRunning && runCommand == "schedule"
    }

    /// 从 CLI 读一次定时任务状态（只读，不注册/修改系统调度）。
    func refreshSchedule() {
        let session = UUID()
        scheduleSession = session
        let binary = binaryURL
        let provider = scheduleStatusProvider
        guard provider != nil || binary != nil else {
            scheduleState = ScheduleState(error: String(localized: "找不到 sift 可执行文件", bundle: AppLanguage.currentBundle))
            scheduleLogPreview = nil
            return
        }
        let env = envForChild
        Task.detached(priority: .utility) {
            let state = provider?(binary, env) ?? ScheduleCLI.load(binary: binary, environment: env)
            let logText = ScheduleCLI.readRecentLog(path: state.logPath)
            await MainActor.run { [weak self] in
                guard let self, self.scheduleSession == session else { return }
                self.scheduleState = state
                self.scheduleLogPreview = logText
                self.applyScheduleState(state)
            }
        }
    }

    /// 仅刷新定时任务日志预览。
    func refreshScheduleLog() {
        let path = scheduleState.logPath
        guard !path.isEmpty else {
            scheduleLogPreview = nil
            return
        }
        Task.detached(priority: .utility) {
            let logText = ScheduleCLI.readRecentLog(path: path)
            await MainActor.run { [weak self] in
                self?.scheduleLogPreview = logText
            }
        }
    }

    /// 撤销草稿修改，还原为当前已保存的定时任务配置。
    func discardScheduleDraft() {
        scheduleDraftEdited = false
        applyScheduleState(scheduleState)
    }

    /// 从 CLI 状态回填草稿；用户已经改过的草稿不覆盖（切页刷新不吞输入）。
    private func applyScheduleState(_ state: ScheduleState) {
        guard !scheduleDraftEdited, state.configured else { return }
        syncingScheduleDraft = true
        defer { syncingScheduleDraft = false }
        if let time = ScheduleCLI.normalizeTime(state.time) { scheduleTime = time }
        scheduleTarget = state.target == ScheduleCLI.yesterday ? ScheduleCLI.yesterday : ScheduleCLI.today
        schedulePipeline = state.pipeline
    }

    /// 启用 / 停用 / 保存成功时先就地更新状态，界面不必等下一次 `schedule show --json` 才变。
    private func applyScheduleCommandSuccess() {
        let sub = runArguments.dropFirst().first ?? ""
        var state = scheduleState
        switch sub {
        case "enable":
            state.configured = true
            state.enabled = true
            state.installed = true
            state.catchUpInstalled = true
            state.error = nil
        case "set":
            state.configured = true
            state.enabled = true
            state.installed = true
            state.catchUpInstalled = true
            state.error = nil
            if let time = scheduleArgumentValue("--time") {
                state.time = ScheduleCLI.normalizeTime(time) ?? time
            }
            if let target = scheduleArgumentValue("--target"),
               target == ScheduleCLI.today || target == ScheduleCLI.yesterday {
                state.target = target
            }
            state.pipeline = !runArguments.contains("--only-summary")
            if let raw = scheduleArgumentValue("--sources") {
                let parsed = raw.split(separator: ",").compactMap { AgentSource(rawValue: String($0)) }
                if !parsed.isEmpty { state.sources = ScheduleCLI.orderedSources(parsed) }
            }
        case "disable":
            state.enabled = false
            state.installed = false
        case "remove":
            state = ScheduleState()
        default:
            return
        }
        scheduleState = state
    }

    private func scheduleArgumentValue(_ flag: String) -> String? {
        guard let index = runArguments.firstIndex(of: flag),
              runArguments.indices.contains(index + 1)
        else { return nil }
        return runArguments[index + 1]
    }

    /// 交给 `sift schedule set`：保存配置并注册到 launchd / cron。
    ///
    /// 已配置任务保留其已保存来源（只读展示、原样传回）；未配置或来源为空时才使用默认来源。
    /// 写入前先只读预检当前草稿，有缺失项时等待用户确认后再追加 `--yes` 执行。
    func saveSchedule() {
        notifications.prepareForegroundAuthorizationIfNeeded()
        guard let normalized = ScheduleCLI.normalizeTime(scheduleTime) else {
            append(String(localized: "定时任务时间格式应为 HH:MM（00:00–23:59）", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        beginScheduleSave(sources: scheduleEffectiveSources, time: normalized)
    }

    private func beginScheduleSave(sources: [AgentSource], time: String) {
        let ordered = ScheduleCLI.orderedSources(sources)
        guard !ordered.isEmpty else {
            append(String(localized: "定时任务至少要保留一个默认总结来源", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        let arguments = ScheduleCLI.setArguments(
            time: time,
            target: scheduleTarget == ScheduleCLI.yesterday ? ScheduleCLI.yesterday : ScheduleCLI.today,
            sources: ordered,
            pipeline: schedulePipeline,
            model: summarizeModel
        )
        beginSchedulePreflight(
            action: .save,
            baseArguments: arguments,
            sources: ordered,
            pipeline: schedulePipeline
        )
    }

    /// 用户点击「同步为默认来源」：只进入确认状态，不写盘；确认后才走保存流程。
    func syncScheduleSourcesToDefaults() {
        guard scheduleState.configured else { return }
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard !isCheckingSchedulePreflight else { return }
        let defaults = orderedDefaults
        guard !defaults.isEmpty else {
            append(String(localized: "常用设置尚未选择默认来源，请先在「设置 → 常用设置」选择至少一个来源。", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        let current = scheduleSavedSources
        guard current != defaults else { return }
        scheduleSyncConfirmation = ScheduleSyncConfirmation(
            currentSources: current,
            defaultSources: defaults
        )
    }

    /// 确认同步为默认来源：按当前草稿时间 / 日期 / 流水线立即走既有预检与保存流程。
    func confirmScheduleSourcesSyncToDefaults() {
        guard let pending = scheduleSyncConfirmation else { return }
        scheduleSyncConfirmation = nil
        guard let normalized = ScheduleCLI.normalizeTime(scheduleTime) else {
            append(String(localized: "定时任务时间格式应为 HH:MM（00:00–23:59）", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        beginScheduleSave(sources: pending.defaultSources, time: normalized)
    }

    /// 取消同步：不执行写命令，原有来源保持不变。
    func cancelScheduleSourcesSyncToDefaults() {
        guard scheduleSyncConfirmation != nil else { return }
        scheduleSyncConfirmation = nil
        append(String(localized: "已取消同步，定时任务来源保持不变。", bundle: AppLanguage.currentBundle), kind: .notice)
    }

    /// 重新启用已保存的定时任务（注册系统调度）；同样先做启用前预检。
    func enableSchedule() {
        notifications.prepareForegroundAuthorizationIfNeeded()
        let sources = scheduleEffectiveSources
        beginSchedulePreflight(
            action: .enable,
            baseArguments: ScheduleCLI.enableArguments(),
            sources: sources,
            pipeline: schedulePipeline
        )
    }

    /// 后台运行只读预检；无问题直接执行，有问题停在待确认状态，预检失败则停止保存。
    private func beginSchedulePreflight(
        action: SchedulePreflightConfirmation.Action,
        baseArguments: [String],
        sources: [AgentSource],
        pipeline: Bool
    ) {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard !isCheckingSchedulePreflight else { return }
        let binary = binaryURL
        if schedulePreflightProvider == nil, binary == nil {
            append(String(localized: "找不到 sift 可执行文件，先去「设置」里指定路径。", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        isCheckingSchedulePreflight = true
        let arguments = ScheduleCLI.preflightArguments(sources: sources, pipeline: pipeline)
        let env = envForChild
        let binaryURL = binary ?? URL(fileURLWithPath: "/dev/null")
        let provider = schedulePreflightProvider ?? {
            ScheduleCLI.preflight(binary: $0, arguments: $1, environment: $2)
        }
        Task.detached(priority: .utility) {
            let result = provider(binaryURL, arguments, env)
            await MainActor.run { [weak self] in
                self?.finishSchedulePreflight(
                    result,
                    action: action,
                    baseArguments: baseArguments
                )
            }
        }
    }

    /// 预检结果处理：无问题直接跑原命令；有缺失项先弹确认；预检失败停止保存。
    func finishSchedulePreflight(
        _ result: Result<SchedulePreflightResult, SchedulePreflightFailure>,
        action: SchedulePreflightConfirmation.Action,
        baseArguments: [String]
    ) {
        isCheckingSchedulePreflight = false
        switch result {
        case let .success(preflight):
            if preflight.issues.isEmpty {
                launchScheduleCommand(title: action.runTitle, arguments: baseArguments)
            } else {
                schedulePendingConfirmation = SchedulePreflightConfirmation(
                    action: action,
                    issues: preflight.issues,
                    baseArguments: baseArguments
                )
            }
        case let .failure(failure):
            append(
                String(localized: "启用前检查失败：\(failure.message)；请更新 sift CLI，或改在终端加 --yes 继续。", bundle: AppLanguage.currentBundle),
                kind: .failure
            )
        }
    }

    /// 用户确认带缺失项继续：执行原命令并追加 `--yes`。
    func confirmSchedulePendingConfirmation() {
        guard let pending = schedulePendingConfirmation else { return }
        schedulePendingConfirmation = nil
        launchScheduleCommand(title: pending.runTitle, arguments: pending.argumentsWithYes)
    }

    /// 用户取消确认：不执行写命令，原有配置与系统调度保持不变。
    func cancelSchedulePendingConfirmation() {
        guard schedulePendingConfirmation != nil else { return }
        schedulePendingConfirmation = nil
        append(String(localized: "已取消，未修改配置或系统调度。", bundle: AppLanguage.currentBundle), kind: .notice)
    }

    private func launchScheduleCommand(title: String, arguments: [String]) {
        if let launcher = scheduleCommandLauncher {
            launcher(title, arguments)
        } else {
            run(title, arguments: arguments)
        }
    }

    func disableSchedule() {
        run(String(localized: "停用定时任务", bundle: AppLanguage.currentBundle), arguments: ["schedule", "disable"])
    }

    func removeSchedule() {
        run(String(localized: "移除定时任务", bundle: AppLanguage.currentBundle), arguments: ["schedule", "remove"])
    }

    /// 按当前已保存的定时任务规则立即执行一次（不等待到点，不写自动执行记录）。
    func runScheduleNow() {
        notifications.prepareForegroundAuthorizationIfNeeded()
        scheduleTriggeredByApp = true
        scheduleBaselineFingerprint = currentScheduleBaselineFingerprint()
        run(String(localized: "立即运行定时任务", bundle: AppLanguage.currentBundle), arguments: ["schedule", "run", "--now"])
    }

    /// 已知 CLI 版本支持强制全新重跑；未知 / 无法解析版本按允许尝试处理。
    var scheduleFreshRetrySupported: Bool {
        ScheduleRetryUI.isFreshRetrySupported(cliVersion: cliVersion)
    }

    /// 强制全新重跑入口是否可用：运行中 / 无 CLI / 预检中 / 已知旧版本均禁用。
    var canRequestScheduleFreshRetry: Bool {
        ScheduleRetryUI.canStartFreshRetry(
            isRunning: isRunning,
            hasBinary: binaryURL != nil,
            isCheckingPreflight: isCheckingSchedulePreflight,
            cliVersion: cliVersion
        )
    }

    /// 点击「强制全新重跑…」：只进入确认态，不发命令；禁用条件不满足时直接忽略。
    /// `reusedSources` 为历史记录入口传入的对应记录最新 attempt 的复用来源；
    /// 缺省（最近一次执行入口 / 旧调用）回退到全局 `last_run` 的复用来源。
    /// `expectedSources` 为确认文案展示的预计重新调用来源，缺省取当前定时任务有效来源配置。
    func requestScheduleFreshRetry(
        _ target: String,
        reusedSources: [String]? = nil,
        expectedSources: [String]? = nil
    ) {
        guard !isRunning, binaryURL != nil, !isCheckingSchedulePreflight else { return }
        guard scheduleFreshRetrySupported else {
            append(ScheduleRetryUI.oldCLIHint, kind: .notice)
            return
        }
        guard scheduleFreshRetryConfirmation == nil else { return }
        scheduleFreshRetryConfirmation = ScheduleFreshRetryConfirmation(
            target: target,
            reusedSources: reusedSources ?? ScheduleRetryUI.lastRunReusedSources(scheduleState.lastRun),
            expectedSources: expectedSources ?? scheduleEffectiveSources.map(\.rawValue)
        )
    }

    /// 取消强制全新重跑确认：清空待确认现场，不发起命令、不改变现有状态。
    func cancelScheduleFreshRetry() {
        scheduleFreshRetryConfirmation = nil
    }

    /// 用户确认强制全新重跑：只发起一次含 `--fresh` 的重跑命令。
    func confirmScheduleFreshRetry() {
        guard let pending = scheduleFreshRetryConfirmation else { return }
        scheduleFreshRetryConfirmation = nil
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        runScheduleRetry(pending.target, fresh: true)
    }

    /// 重跑指定目标日期（失败 / 错过补跑窗口后的一键重跑，绕过窗口与自动重试上限）。
    /// 默认复用已成功来源；`fresh == true` 时追加 `--fresh` 强制重新生成所有来源。
    func runScheduleRetry(_ target: String, fresh: Bool = false) {
        if fresh, !scheduleFreshRetrySupported {
            append(ScheduleRetryUI.oldCLIHint, kind: .notice)
            return
        }
        notifications.prepareForegroundAuthorizationIfNeeded()
        scheduleTriggeredByApp = true
        scheduleBaselineFingerprint = currentScheduleBaselineFingerprint()
        run(
            String(localized: "重跑定时任务 \(target)", bundle: AppLanguage.currentBundle),
            arguments: ScheduleCLI.retryArguments(target: target, fresh: fresh)
        )
    }

    private func currentScheduleBaselineFingerprint() -> String? {
        scheduleState.lastRun.flatMap(ScheduleFingerprint.make) ?? notifications.deduper.latest
    }

    /// 用默认应用打开定时任务日志文件。
    func openScheduleLog() {
        guard !scheduleState.logPath.isEmpty else { return }
        let url = URL(fileURLWithPath: scheduleState.logPath)
        if FileManager.default.fileExists(atPath: url.path) {
            NSWorkspace.shared.open(url)
        } else {
            NSWorkspace.shared.open(url.deletingLastPathComponent())
        }
    }

    /// 在访达中定位定时任务日志文件。
    func revealScheduleLog() {
        guard !scheduleState.logPath.isEmpty else { return }
        let url = URL(fileURLWithPath: scheduleState.logPath)
        if FileManager.default.fileExists(atPath: url.path) {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        } else {
            NSWorkspace.shared.open(url.deletingLastPathComponent())
        }
    }

    // MARK: - 原文摄入（只读预览 + 确认执行）

    var ingestPendingCount: Int { ingestPreview?.pendingCount ?? 0 }
    var ingestNewCount: Int { ingestPreview?.newCount ?? 0 }
    var ingestChangedCount: Int { ingestPreview?.changedCount ?? 0 }
    var ingestUnchangedCount: Int { ingestPreview?.unchangedCount ?? 0 }
    var ingestFailureCount: Int { ingestPreview?.failureCount ?? 0 }
    var ingestHiddenItemCount: Int {
        ingestPreview.map { IngestCLI.hiddenItemCount(in: $0) } ?? 0
    }
    var supportsIngestSelection: Bool {
        ingestPreview.map { IngestCLI.supportsSelection(in: $0) } ?? false
    }
    var ingestSelectedCount: Int {
        guard let preview = ingestPreview else { return 0 }
        return IngestCLI.selectedPendingPaths(in: preview, from: ingestSelectedPaths).count
    }
    var ingestUnselectedPendingCount: Int {
        max(0, ingestPendingCount - ingestSelectedCount)
    }
    var ingestHiddenSelectedCount: Int {
        guard let preview = ingestPreview else { return 0 }
        return IngestCLI.hiddenSelectedCount(in: preview, selectedPaths: ingestSelectedPaths)
    }
    var ingestSelectsAllPending: Bool {
        ingestPendingCount > 0 && ingestSelectedCount == ingestPendingCount
    }
    var ingestSelectedPathsInPreviewOrder: [String] {
        guard let preview = ingestPreview else { return [] }
        return IngestCLI.selectedPendingPaths(in: preview, from: ingestSelectedPaths)
    }
    var ingestSummaryText: String {
        guard let preview = ingestPreview else { return "" }
        if supportsIngestSelection {
            return IngestCLI.summaryText(for: preview, selectedCount: ingestSelectedCount)
        }
        return IngestCLI.degradedSummaryText(for: preview)
    }
    var ingestHiddenNotice: String? {
        guard ingestPreview != nil else { return nil }
        return IngestCLI.hiddenNotice(
            hidden: ingestHiddenItemCount,
            selectedHidden: ingestHiddenSelectedCount,
            selectionSupported: supportsIngestSelection
        )
    }
    var ingestPrimaryTitle: String {
        IngestCLI.primaryTitle(
            pending: ingestPendingCount,
            unchanged: ingestUnchangedCount,
            selected: ingestSelectedCount,
            supportsSelection: supportsIngestSelection,
            failureCount: ingestFailureCount
        )
    }
    var ingestPrimaryHelp: String {
        guard canRunIngest else { return ingestPrimaryTitle }
        guard supportsIngestSelection else {
            return String(localized: "确认后通过任务队列执行 sift ingest --json", bundle: AppLanguage.currentBundle)
        }
        if ingestSelectsAllPending {
            if ingestHiddenItemCount > 0 {
                return String(localized: "确认后通过任务队列执行 sift ingest --json，摄入全部待摄入（含未显示的 \(ingestHiddenItemCount) 篇）", bundle: AppLanguage.currentBundle)
            }
            return String(localized: "确认后通过任务队列执行 sift ingest --json，摄入全部待摄入", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "确认后只摄入已选 \(ingestSelectedCount) 篇：sift ingest --json <已选绝对路径>", bundle: AppLanguage.currentBundle)
    }
    var ingestConfirmationCount: Int {
        supportsIngestSelection ? ingestSelectedCount : ingestPendingCount
    }
    var ingestConfirmationSelectionText: String? {
        guard let preview = ingestPreview else { return nil }
        return IngestCLI.confirmationSelectionText(
            for: preview,
            selectedPaths: ingestSelectedPaths,
            selectionSupported: supportsIngestSelection
        )
    }
    var canRunIngest: Bool {
        guard !isRunning, binaryURL != nil else { return false }
        if supportsIngestSelection {
            return ingestSelectedCount > 0
        }
        return ingestPendingCount > 0
    }

    private func resetIngestSelection() {
        ingestSelectedPaths = []
        ingestSelectionNotice = nil
    }

    private func loadIngestSelection(for response: IngestResponse) {
        if IngestCLI.supportsSelection(in: response) {
            ingestSelectedPaths = Set(IngestCLI.pendingPaths(in: response))
            ingestSelectionNotice = nil
        } else {
            ingestSelectedPaths = []
            ingestSelectionNotice = IngestCLI.legacySelectionNotice
        }
    }

    /// 应用一次选择变更；严格子集超过上限时保持原选择并提示，全选待摄入不受上限限制。
    private func applyIngestSelection(_ next: Set<String>) {
        guard let preview = ingestPreview, supportsIngestSelection else { return }
        let valid = Set(IngestCLI.pendingPaths(in: preview))
        let filtered = next.intersection(valid)
        guard IngestCLI.allowsSelection(
            count: filtered.count,
            pendingCount: preview.pendingCount
        ) else {
            ingestSelectionNotice = IngestCLI.maxExplicitPathsNotice
            return
        }
        ingestSelectedPaths = filtered
        ingestSelectionNotice = nil
    }

    func toggleIngestSelection(_ item: IngestItem) {
        guard let preview = ingestPreview, supportsIngestSelection else { return }
        guard IngestCLI.isSelectable(item), let path = item.path else { return }
        guard preview.items.contains(where: { IngestCLI.isSelectable($0) && $0.path == path }) else {
            return
        }
        var next = ingestSelectedPaths
        if next.contains(path) {
            next.remove(path)
        } else {
            next.insert(path)
        }
        applyIngestSelection(next)
    }

    func selectAllIngest() {
        guard let preview = ingestPreview, supportsIngestSelection else { return }
        applyIngestSelection(Set(IngestCLI.pendingPaths(in: preview)))
    }

    func clearIngestSelection() {
        guard supportsIngestSelection else { return }
        applyIngestSelection([])
    }

    func selectOnlyNewIngest() {
        guard let preview = ingestPreview, supportsIngestSelection else { return }
        let newPaths = Set(
            preview.items
                .filter { IngestCLI.isSelectable($0) && $0.status == .new }
                .compactMap(\.path)
        )
        guard !newPaths.isEmpty else { return }
        applyIngestSelection(newPaths)
    }

    /// 预览环境：沿用现有子进程环境并明确关闭颜色与交互输出。
    var ingestPreviewEnvironment: [String: String] {
        var env = envForChild
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        return env
    }

    /// 手动 / 首次进入卡片的预览：替换旧结果与预览数据。
    func refreshIngestPreview() {
        refreshIngestPreview(preserveResult: false)
    }

    private func refreshIngestPreview(preserveResult: Bool) {
        if !preserveResult { ingestResult = nil }
        ingestOpenNotice = nil
        ingestConfirmationPending = false
        resetIngestSelection()
        ingestPreviewTimeoutTask?.cancel()
        ingestPreviewTimeoutTask = nil
        ingestPreviewGeneration += 1
        let generation = ingestPreviewGeneration
        ingestRunner.terminateAll()
        ingestPreviewStdout = ""
        ingestPreviewStderr = ""
        ingestPreview = nil
        guard let binary = binaryURL else {
            ingestPreviewState = .failed(IngestCLI.missingCLIMessage)
            return
        }
        ingestPreviewState = .loading
        do {
            try ingestRunner.start(
                binary: binary,
                arguments: IngestCLI.previewArguments,
                environment: ingestPreviewEnvironment,
                onStdout: { [weak self] chunk in
                    guard let self, self.ingestPreviewGeneration == generation else { return }
                    self.ingestPreviewStdout += chunk
                },
                onStderr: { [weak self] chunk in
                    guard let self, self.ingestPreviewGeneration == generation else { return }
                    self.ingestPreviewStderr += chunk
                },
                onExit: { [weak self] code in
                    self?.finishIngestPreview(generation: generation, exitCode: code)
                }
            )
        } catch {
            ingestPreviewState = .failed(
                String(localized: "无法启动预览：\(IngestCLI.clipSingleLine(error.localizedDescription))", bundle: AppLanguage.currentBundle)
            )
            return
        }
        let timeout = max(0.01, ingestPreviewTimeout)
        ingestPreviewTimeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeoutIngestPreview(generation: generation)
        }
    }

    private func timeoutIngestPreview(generation: Int) {
        guard generation == ingestPreviewGeneration, ingestPreviewState == .loading else { return }
        ingestPreviewGeneration += 1
        ingestPreviewTimeoutTask = nil
        ingestRunner.terminateAll()
        ingestPreview = nil
        resetIngestSelection()
        ingestPreviewState = .failed(IngestCLI.timeoutMessage)
    }

    private func finishIngestPreview(generation: Int, exitCode: Int32) {
        guard generation == ingestPreviewGeneration else { return }
        ingestPreviewTimeoutTask?.cancel()
        ingestPreviewTimeoutTask = nil
        let stdout = ingestPreviewStdout
        let stderr = ingestPreviewStderr
        ingestPreviewStdout = ""
        ingestPreviewStderr = ""
        guard exitCode == 0 else {
            if let response = IngestCLI.parseResponse(stdout), !response.items.isEmpty {
                ingestPreview = response
                loadIngestSelection(for: response)
                ingestPreviewState = .loaded
                return
            }
            ingestPreview = nil
            resetIngestSelection()
            if IngestCLI.isUnsupportedCLI(exitCode: exitCode, stderr: stderr, stdout: stdout) {
                ingestPreviewState = .failed(IngestCLI.unsupportedMessage)
            } else if IngestCLI.isEmptyResult(stderr: stderr, stdout: stdout) {
                ingestPreviewState = .empty
            } else {
                ingestPreviewState = .failed(
                    IngestCLI.errorMessage(stderr: stderr, stdout: stdout, exitCode: exitCode)
                )
            }
            return
        }
        guard let response = IngestCLI.parseResponse(stdout) else {
            ingestPreview = nil
            resetIngestSelection()
            ingestPreviewState = .failed(String(localized: "无法解析预览结果", bundle: AppLanguage.currentBundle))
            return
        }
        if response.items.isEmpty {
            ingestPreview = nil
            resetIngestSelection()
            ingestPreviewState = .empty
        } else {
            ingestPreview = response
            loadIngestSelection(for: response)
            ingestPreviewState = .loaded
        }
    }

    /// 页面离开 / 退出 App：终止预览进程并丢弃旧代次响应。
    func cancelIngestPreview() {
        ingestPreviewTimeoutTask?.cancel()
        ingestPreviewTimeoutTask = nil
        ingestPreviewGeneration += 1
        ingestRunner.terminateAll()
        ingestPreviewStdout = ""
        ingestPreviewStderr = ""
        ingestConfirmationPending = false
        resetIngestSelection()
        if ingestPreviewState == .loading {
            ingestPreviewState = .idle
        }
    }

    /// 点击主按钮：只打开确认弹层，不发命令。
    func requestIngestConfirmation() {
        guard canRunIngest else { return }
        ingestConfirmationPending = true
    }

    func cancelIngestConfirmation() {
        ingestConfirmationPending = false
    }

    /// 确认后仅发一条 `sift ingest --json` 队列命令，沿用现有队列 / busy / 中断 / 通知。
    /// 全选待摄入或旧 CLI 降级走无路径全量命令；严格子集按预览顺序传已选绝对路径。
    func confirmIngest() {
        guard ingestConfirmationPending else { return }
        ingestConfirmationPending = false
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard binaryURL != nil else {
            append(String(localized: "未找到 sift，先去「设置」里指定路径。", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        guard ingestPendingCount > 0 else {
            append(String(localized: "没有待摄入的原文。", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        let arguments: [String]
        if supportsIngestSelection {
            let paths = ingestSelectedPathsInPreviewOrder
            guard !paths.isEmpty else {
                append(String(localized: "未选择要摄入的原文。", bundle: AppLanguage.currentBundle), kind: .notice)
                return
            }
            if paths.count >= ingestPendingCount {
                arguments = IngestCLI.runArguments
            } else {
                guard paths.count <= IngestCLI.maxExplicitPaths else {
                    ingestSelectionNotice = IngestCLI.maxExplicitPathsNotice
                    return
                }
                arguments = IngestCLI.runArguments(paths: paths)
            }
        } else {
            arguments = IngestCLI.runArguments
        }
        notifications.prepareForegroundAuthorizationIfNeeded()
        enqueue([
            PlannedCommand(
                title: String(localized: "摄入原文", bundle: AppLanguage.currentBundle),
                arguments: arguments,
                step: nil
            )
        ])
        section = .activity
    }

    /// 结果页面路径先校验位于 `wiki/` 下且仍存在，再交给注入的 opener / revealer。
    func ingestPageURL(_ path: String) -> URL? {
        guard let root = ingestResult?.root ?? ingestPreview?.root,
              IngestCLI.isPath(path, insideWikiRoot: root) else { return nil }
        let url = URL(fileURLWithPath: path).standardizedFileURL
        guard FileManager.default.fileExists(atPath: url.path) else { return nil }
        return url
    }

    func openIngestPage(_ path: String) {
        guard let url = ingestPageURL(path) else {
            ingestOpenNotice = IngestCLI.rejectedPathHint
            return
        }
        ingestOpenNotice = nil
        ingestOpener(url)
    }

    func revealIngestPage(_ path: String) {
        guard let url = ingestPageURL(path) else {
            ingestOpenNotice = IngestCLI.rejectedPathHint
            return
        }
        ingestOpenNotice = nil
        ingestRevealer(url)
    }

    // MARK: - 流水线

    /// 多选来源：点一下加入、再点一下移除；允许清空，界面据此禁用步骤。
    func toggleSummarySource(_ source: AgentSource) {
        if summarizeSelection.contains(source) {
            summarizeSelection.remove(source)
        } else {
            summarizeSelection.insert(source)
        }
    }

    func setAllSources(selected: Bool) {
        summarizeSelection = selected ? Set(AgentSource.allCases) : []
    }

    // MARK: - 总结覆盖（只读）

    /// 选中日期是否正在运行总结（队列目标日与选中日相同）。
    var summaryCoverageDayIsRunning: Bool {
        isRunning && queueDay == SiftDate.day(for: summarizeDate)
    }

    /// 页面出现 / 日期变化 / 应用激活 / 跨日时刷新；有缓存先展示缓存并后台重扫。
    func refreshSummaryCoverage() {
        loadSummaryCoverage(useCache: true)
    }

    /// 清空缓存并强制重扫当前选中日期（`reload()` / 命令完成 / 显式失效）。
    func reloadSummaryCoverage() {
        summaryCoverageCache.removeAll()
        loadSummaryCoverage(useCache: false)
    }

    private func loadSummaryCoverage(useCache: Bool) {
        let day = SiftDate.day(for: summarizeDate)
        summaryCoverageGeneration += 1
        let generation = summaryCoverageGeneration
        summaryCoverageTargetDay = day
        if useCache, let cached = summaryCoverageCache[day] {
            summaryCoverage = cached
        } else {
            summaryCoverage = .loading
        }
        let env = envForChild
        let loader = summaryCoverageLoader
        Task.detached(priority: .utility) {
            let load = loader(day, env)
            await MainActor.run { [weak self] in
                guard let self else { return }
                guard self.summaryCoverageGeneration == generation,
                      self.summaryCoverageTargetDay == day,
                      SiftDate.day(for: self.summarizeDate) == day else { return }
                self.summaryCoverageCache[day] = load
                self.summaryCoverage = load
            }
        }
    }

    /// 当前「只选缺失来源」候选集：开启「仅默认来源」时为默认来源，否则全部内置来源。
    var missingSourceCandidates: [AgentSource] {
        missingSourcesOnlyDefaults ? orderedDefaults : AgentSource.allCases
    }

    func missingSummarySources(for load: SummaryCoverageLoad) -> [AgentSource] {
        SummaryCoverageRules.missingSources(in: load, candidates: missingSourceCandidates)
    }

    /// 仅当覆盖已加载、缺失非空且选中日期未在运行总结时，把勾选替换为缺失来源集合。
    /// 不运行任何步骤、不写盘；返回是否发生变更。
    @discardableResult
    func applyMissingSummarySources() -> Bool {
        let day = SiftDate.day(for: summarizeDate)
        guard !summaryCoverageDayIsRunning else { return false }
        guard case let .loaded(coverage) = summaryCoverage,
              coverage.day == day else { return false }
        let missing = SummaryCoverageRules.missingSources(in: coverage, candidates: missingSourceCandidates)
        guard !missing.isEmpty else { return false }
        let next = Set(missing)
        guard summarizeSelection != next else { return false }
        summarizeSelection = next
        return true
    }

    /// 二次确认后：替换勾选为缺失来源，并仅运行「总结来源」一步（不运行汇总 / 编译 / 摄入）。
    @discardableResult
    func applyMissingSummarySourcesAndRun() -> Bool {
        let day = SiftDate.day(for: summarizeDate)
        guard !isRunning, !summaryCoverageDayIsRunning else { return false }
        guard binaryURL != nil else { return false }
        guard case let .loaded(coverage) = summaryCoverage,
              coverage.day == day else { return false }
        let missing = SummaryCoverageRules.missingSources(in: coverage, candidates: missingSourceCandidates)
        guard !missing.isEmpty else { return false }
        summarizeSelection = Set(missing)
        runPipeline([.summarize])
        return true
    }

    /// 月历按显示月批量只读扫描，返回合法日期的完整加载状态（含 unavailable / 自定义来源）。
    func refreshSummaryMonthLoads(days: [String]) async -> [String: SummaryCoverageLoad] {
        var unique: [String] = []
        var seen = Set<String>()
        for day in days where SummaryCoverageRules.isValidDay(day) && seen.insert(day).inserted {
            unique.append(day)
        }
        guard !unique.isEmpty else { return [:] }
        let env = envForChild
        let loader = summaryCoverageLoader
        return await Task.detached(priority: .utility) { () -> [String: SummaryCoverageLoad] in
            var result: [String: SummaryCoverageLoad] = [:]
            for day in unique {
                if Task.isCancelled { break }
                result[day] = loader(day, env)
            }
            return result
        }.value
    }

    /// 月历按显示月批量只读扫描，返回有内置来源笔记的日期集合；失败 / 非法日期返回空。
    func refreshSummaryMonthCoverage(days: [String]) async -> Set<String> {
        let loads = await refreshSummaryMonthLoads(days: days)
        return SummaryCoverageRules.calendarCoveredDays(from: loads)
    }

    /// 按界面顺序（而不是 Set 的哈希顺序）展开，日志里才不会跳来跳去。
    var orderedSelection: [AgentSource] {
        AgentSource.allCases.filter { summarizeSelection.contains($0) }
    }

    /// 某一步要跑的命令；总结一步会摊平成「每个来源一条」。
    func plannedCommands(for step: PipelineStep, date: Date) -> [PlannedCommand] {
        PipelinePlan.commands(
            steps: [step],
            date: date,
            sources: orderedSelection,
            model: summarizeModel
        )
    }

    /// 顺序执行若干步。总结来源是容错的：空结果跳过、异常重试 3 次后记为错误，
    /// 都继续往下跑；合并 / 编译失败或中断才停下。
    /// 开启「运行全部时包含原文摄入」时，仅在运行全部（三步齐全）末尾追加 ingest。
    func runPipeline(_ steps: [PipelineStep]) {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        var commands = PipelinePlan.commands(
            steps: steps,
            date: summarizeDate,
            sources: orderedSelection,
            model: summarizeModel
        )
        if includeIngestInPipeline && steps == PipelineStep.allCases && !commands.isEmpty {
            commands.append(PlannedCommand(
                title: String(localized: "摄入原文", bundle: AppLanguage.currentBundle),
                arguments: IngestCLI.runArguments,
                step: nil
            ))
        }
        guard !commands.isEmpty else {
            append(String(localized: "先选至少一个来源，再跑这一步。", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        notifications.prepareForegroundAuthorizationIfNeeded()
        enqueue(commands)
        // 运行后直接看进度与日志：总结页只负责配置，活动页才是执行现场。
        section = .activity
    }

    /// 「查看待执行命令」折叠区展示的命令文本；开关开启时在来源步骤之后追加 ingest。
    func plannedText(for date: Date) -> String {
        var lines: [String] = []
        for step in PipelineStep.allCases {
            for command in plannedCommands(for: step, date: date) {
                lines.append("sift " + command.arguments.joined(separator: " "))
            }
        }
        if includeIngestInPipeline, !lines.isEmpty {
            lines.append("sift " + IngestCLI.runArguments.joined(separator: " "))
        }
        return lines.isEmpty ? String(localized: "（先选来源）", bundle: AppLanguage.currentBundle) : lines.joined(separator: "\n")
    }

    private func enqueue(_ commands: [PlannedCommand]) {
        queue = commands
        queueTotal = commands.count
        queueDone = 0
        attempts = 0
        currentCommand = nil
        queueHasSummarize = commands.contains { $0.step == .summarize }
        queueDay = commands.first?.day
        summarizeOutcomes.removeAll()
        clearSummarizeExclusions()
        clearSecretWarnings()
        let steps = Set(commands.compactMap(\.step))
        let batchTitle: String
        if steps.count > 1 {
            batchTitle = String(localized: "运行全部", bundle: AppLanguage.currentBundle)
        } else if let step = steps.first {
            batchTitle = step.title
        } else {
            batchTitle = commands.first?.title ?? String(localized: "长任务", bundle: AppLanguage.currentBundle)
        }
        taskBatch = TaskNotificationBatch(
            id: UUID(),
            displayTitle: batchTitle,
            day: commands.first?.day
        )
        append(String(localized: "排入 \(commands.count) 个步骤：\(commands.map(\.title).joined(separator: " → "))", bundle: AppLanguage.currentBundle), kind: .notice)
        startNextInQueue()
    }

    private func startNextInQueue() {
        guard !queue.isEmpty else {
            currentCommand = nil
            queueTotal = 0
            queueStatus = nil
            queueHasSummarize = false
            queueDay = nil
            settleTaskBatch(outcome: .completed)
            summarizeOutcomes.removeAll()
            clearSummarizeExclusions()
            return
        }
        if skipDownstreamIfNothingSummarized() { return }
        let command = queue.removeFirst()
        currentCommand = command
        attempts = 1
        queueDone += 1
        queueStatus = QueueStatus(done: queueDone, total: queueTotal)
        launch(command)
    }

    private func launch(_ command: PlannedCommand) {
        let label = queueTotal > 1
            ? String(localized: "第 \(queueDone)/\(queueTotal) 步 · \(command.title)", bundle: AppLanguage.currentBundle)
            : command.title
        append(label, kind: .notice)
        run(label, arguments: command.arguments)
    }

    /// 合并与编译只在「当天没有任何可用来源总结」时才跳过。
    /// 不能只看本轮结果：之前单独总结过 Claude、这次只跑 Codex 且为空时，仍应继续合并与编译。
    private func skipDownstreamIfNothingSummarized() -> Bool {
        guard queueHasSummarize else { return false }
        guard let next = queue.first, next.step != .summarize else { return false }
        guard !summarizeOutcomes.values.contains(.ok) else { return false }
        if let day = queueDay, !VaultScanner.summaryNotes(day: day, env: envForChild).isEmpty {
            append(String(localized: "当天已有其他来源的总结，继续合并与编译。", bundle: AppLanguage.currentBundle), kind: .notice)
            return false
        }
        let allEmpty = summarizeOutcomes.values.contains(.empty)
            && !summarizeOutcomes.values.contains(.failed)
            && !summarizeOutcomes.values.contains(.conflict)
        let reason = allEmpty
            ? String(localized: "当天没有任何可用的来源总结，跳过合并与编译", bundle: AppLanguage.currentBundle)
            : String(localized: "所有来源都执行失败且当天没有可用总结，跳过合并与编译", bundle: AppLanguage.currentBundle)
        abortQueue(reason: reason, outcome: allEmpty ? .allEmpty : .allFailed)
        return true
    }

    private func abortQueue(reason: String, outcome: TaskBatchAbortOutcome = .allFailed) {
        guard !queue.isEmpty || queueStatus != nil || taskBatch != nil else { return }
        if !queue.isEmpty {
            append(String(localized: "跳过剩余 \(queue.count) 个步骤：\(reason)", bundle: AppLanguage.currentBundle), kind: .notice)
        }
        queue.removeAll()
        currentCommand = nil
        attempts = 0
        queueTotal = 0
        queueStatus = nil
        queueHasSummarize = false
        queueDay = nil
        settleTaskBatch(outcome: outcome)
        summarizeOutcomes.removeAll()
        clearSummarizeExclusions()
        clearSecretWarnings()
    }

    /// 清空本轮总结的本地排除提示（重新运行 / 切换任务 / 切换日期时）。
    private func clearSummarizeExclusions() {
        summarizeExcludedCounts.removeAll()
        summarizeExcludedAll.removeAll()
    }

    /// 当前展示用的凭据提示（无命中返回 nil）。
    var secretWarningNotice: SecretWarningNotice? {
        guard secretWarningTotal > 0 || !secretWarningItems.isEmpty else { return nil }
        return SecretWarningNotice(
            items: secretWarningItems,
            totalCount: max(secretWarningTotal, secretWarningItems.count),
            isRedacted: secretWarningIsRedacted,
            truncated: secretWarningTruncated,
            suggestsRedact: secretWarningSuggestsRedact
        )
    }

    /// 合并一条新的凭据提示；跨步骤累加汇总计数，条目去重，不保存原文值。
    private func recordSecretWarningNotice(_ notice: SecretWarningNotice) {
        guard notice.hasWarnings else { return }
        for item in notice.items where !secretWarningItems.contains(item) {
            secretWarningItems.append(item)
            secretWarningCounts[item.kind, default: 0] += 1
        }
        secretWarningTotal += max(notice.totalCount, notice.items.count)
        secretWarningIsRedacted = secretWarningIsRedacted || notice.isRedacted
        secretWarningTruncated = secretWarningTruncated || notice.truncated
        secretWarningSuggestsRedact = secretWarningSuggestsRedact || notice.suggestsRedact
    }

    /// 清空本地凭据提示（任务开始 / 切换 / 取消 / 跨日时）。
    private func clearSecretWarnings() {
        secretWarningItems.removeAll()
        secretWarningCounts.removeAll()
        secretWarningTotal = 0
        secretWarningIsRedacted = false
        secretWarningTruncated = false
        secretWarningSuggestsRedact = false
    }

    private func settleTaskBatch(outcome: TaskBatchAbortOutcome) {
        guard let batch = taskBatch, !batch.ended else { return }
        taskBatch = nil
        let failedSources = AgentSource.allCases.filter {
            let value = summarizeOutcomes[$0]
            return value == .failed || value == .conflict
        }.map(\.title)
        let emptySources = AgentSource.allCases.filter { summarizeOutcomes[$0] == .empty }.map(\.title)
        let okCount = summarizeOutcomes.values.filter { $0 == .ok }.count
        let conflictOutcome = batch.conflictDetected || summarizeOutcomes.values.contains(.conflict)
        let status: TaskNotificationStatus
        var exitCode: Int32?
        var errorLine = batch.errorLine
        switch outcome {
        case .cancelled:
            status = .cancelled
        case .busy:
            status = .busy
        case .allEmpty:
            status = .allEmpty
        case .allFailed:
            status = conflictOutcome ? .conflict : .failure
        case let .stepFailed(code, conflict, error):
            exitCode = code
            if conflict || conflictOutcome {
                status = .conflict
                if errorLine == nil { errorLine = error }
            } else if code == PipelineExit.emptySource {
                status = .allEmpty
            } else if code == PipelineExit.operationBusy {
                status = .busy
            } else {
                status = .failure
                if errorLine == nil { errorLine = error }
            }
        case .completed:
            if conflictOutcome {
                status = .conflict
            } else if !failedSources.isEmpty {
                status = okCount > 0 ? .partialFailure : .failure
            } else if okCount == 0, !emptySources.isEmpty {
                status = .allEmpty
            } else {
                status = .success
            }
        }
        let summary = TaskNotificationSummary(
            batchID: batch.id,
            title: batch.displayTitle,
            day: batch.day,
            status: status,
            exitCode: exitCode,
            errorLine: errorLine,
            failedSources: failedSources,
            emptySources: emptySources,
            conflictCount: max(batch.conflictCount, status == .conflict ? 1 : 0)
        )
        notifications.sendLongTask(summary)
    }

    // MARK: - CLI 管理

    var isCLIRunning: Bool { cliAction != nil }

    /// 装没装过：能定位到可执行文件，或 uv 里登记了这个包，都算装过。
    var cliInstalled: Bool { binaryURL != nil || toolVersion != nil }

    /// 当前安装来源：填了本地目录就从目录装，否则走 GitHub。
    var cliSource: CLIInstallSource {
        let trimmed = cliLocalPath.trimmingCharacters(in: .whitespaces)
        return trimmed.isEmpty ? .github : .local(SiftLocator.expand(trimmed))
    }

    /// 本地目录里有没有 `pyproject.toml`：没有就装不成，界面先提醒。
    var cliLocalPathHasProject: Bool {
        let trimmed = cliLocalPath.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return true }
        let url = SiftLocator.expand(trimmed).appendingPathComponent("pyproject.toml")
        return FileManager.default.fileExists(atPath: url.path)
    }

    func installCLI() { runCLI(.install) }
    func updateCLI() { runCLI(.update) }
    func uninstallCLI() { runCLI(.uninstall) }

    func clearCLILogs() { cliLogs.removeAll() }

    func cancelCLI() {
        guard isCLIRunning else { return }
        appendCLI(String(localized: "正在中断 uv…", bundle: AppLanguage.currentBundle), kind: .notice)
        cliRunner.interrupt()
    }

    func openUVDocs() { NSWorkspace.shared.open(CLIManager.uvInstallURL) }

    func copyToPasteboard(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    // MARK: - 更新检查（客户端 + CLI）

    /// 自动检查的间隔：6 小时。再勤会被 GitHub 限流，再疏就形同没有。
    private static let autoCheckInterval: TimeInterval = 6 * 60 * 60
    /// 定时循环每 30 分钟醒一次：正在跑任务时顺延，不必等满 6 小时。
    private static let watcherTick: TimeInterval = 30 * 60

    var hasAppUpdate: Bool { appUpdateCheck.availableVersion != nil }

    /// 最近一次检查是不是失败了：设置页据此多给一个「下载页」出口。
    var updateCheckFailed: Bool {
        if case .failed(_) = appUpdateCheck { return true }
        if case .failed(_) = updateCheck { return true }
        return false
    }

    /// 菜单栏与设置页共用的入口标题：客户端或 CLI 任一新版都要提示。
    var updateMenuTitle: String {
        if let version = appUpdateCheck.availableVersion ?? updateCheck.availableVersion {
            return String(localized: "有新版 \(version) · 查看更新…", bundle: AppLanguage.currentBundle)
        }
        return String(localized: "检查更新…", bundle: AppLanguage.currentBundle)
    }

    /// 查一次最新 Release，同时给客户端和 CLI 各算一次结果。
    ///
    /// 一次网络请求服务两边：同一个仓库、同一个 tag，没必要查两次（也少吃一次限流）。
    /// `manual` 为 true 时，即使没更新 / 查询失败也要给一句反馈。
    func checkForUpdates(manual: Bool = false) {
        guard updateCheckTask == nil else { return }
        appUpdateCheck = .checking
        if cliVersion != nil { updateCheck = .checking }
        let installedApp = BuildInfo.shortVersion
        let installedCLI = cliVersion
        updateCheckTask = Task { [weak self] in
            let result = await CLIManager.fetchLatestRelease()
            await MainActor.run {
                guard let self else { return }
                self.updateCheckTask = nil
                self.lastUpdateCheckAt = Date()
                self.defaults.set(self.lastUpdateCheckAt, forKey: Keys.lastUpdateCheck)
                switch result {
                case let .failure(reason):
                    self.appUpdateCheck = .failed(reason)
                    if installedCLI != nil { self.updateCheck = .failed(reason) }
                    if manual {
                        self.presentUpdateFailure(reason)
                    }
                case let .success(release):
                    self.latestRelease = release
                    self.appUpdateCheck = CLIManager.updateState(installed: installedApp, latest: release.version)
                    if let installedCLI {
                        self.updateCheck = CLIManager.updateState(installed: installedCLI, latest: release.version)
                    }
                    self.presentUpdatePromptIfNeeded(release: release, manual: manual)
                }
            }
        }
    }

    /// 有更新才弹窗；自动检查对「同一版本」只提醒一次，点过「跳过」就彻底静默。
    private func presentUpdatePromptIfNeeded(release: LatestRelease, manual: Bool) {
        let appVersion = appUpdateCheck.availableVersion
        let cliVersion = updateCheck.availableVersion
        guard appVersion != nil || cliVersion != nil else {
            if manual {
                if case let .failed(reason) = appUpdateCheck {
                    presentUpdateNotice(String(localized: "无法判断客户端版本", bundle: AppLanguage.currentBundle), informative: reason)
                } else if case let .failed(reason) = updateCheck {
                    presentUpdateNotice(String(localized: "无法判断 CLI 版本", bundle: AppLanguage.currentBundle), informative: reason)
                } else {
                    let cli = installedCLIVersionText()
                    presentUpdateNotice(String(localized: "已是最新版本", bundle: AppLanguage.currentBundle), informative: String(localized: "最新 Release 是 \(release.version)\(cli)", bundle: AppLanguage.currentBundle))
                }
            }
            return
        }
        if !UpdatePolicy.shouldPrompt(
            manual: manual,
            release: release.version,
            skippedVersion: defaults.string(forKey: Keys.skippedVersion),
            promptedVersion: defaults.string(forKey: Keys.promptedVersion)
        ) { return }
        defaults.set(release.version, forKey: Keys.promptedVersion)
        appUpdatePhase = .idle
        updatePrompt = UpdatePrompt(release: release, appVersion: appVersion, cliVersion: cliVersion)
        UpdatePromptWindowController.shared.show(model: self)
    }

    /// 弹窗里的第二、三行。前面用换行而不是分号：一句话里塞两条信息，读起来像报错串。
    private func installedCLIVersionText() -> String {
        guard let cli = cliVersion else { return "\n" + String(localized: "未检测到 sift 版本", bundle: AppLanguage.currentBundle) }
        return "\n" + String(localized: "本机 sift 是 \(cli)", bundle: AppLanguage.currentBundle)
    }

    /// 启动后 8 秒查一次（避开新手指引），之后每 30 分钟醒一次、间隔够了才真查。
    ///
    /// 由主窗口的 `.task` 调用，而不是 init：单元测试构造 AppModel 时不该起网络请求。
    /// 窗口关掉后任务仍留在 model 上，定时检查照旧。
    func startUpdateWatcher() {
        guard updateWatcher == nil else { return }
        updateWatcher = Task { [weak self] in
            try? await Task.sleep(for: .seconds(8))
            while !Task.isCancelled {
                guard let self else { return }
                if self.shouldAutoCheck() { self.checkForUpdates() }
                try? await Task.sleep(for: .seconds(Self.watcherTick))
            }
        }
    }

    /// 任务正在跑、uv 正在装东西、新手指引正开着时都不打扰；
    /// 距离上次检查不足 6 小时也跳过。
    private func shouldAutoCheck() -> Bool {
        guard !isRunning, !isCLIRunning, !showsGuide else { return false }
        guard let last = lastUpdateCheckAt else { return true }
        return Date().timeIntervalSince(last) >= Self.autoCheckInterval
    }

    /// 一键更新客户端：下载 DMG → 写脱离脚本 → 退出，脚本替换后自动重开。
    ///
    /// 安装位置不可写（比如从只读镜像里跑）或 Release 没挂 DMG 时退回下载页，
    /// 至少保证「有更新」这件事一定能把人领到安装包前面。
    func updateApp() {
        guard !appUpdatePhase.isBusy else { return }
        guard !isRunning, !isCLIRunning else {
            appUpdatePhase = .failed(String(localized: "还有任务在跑，等它结束再更新。", bundle: AppLanguage.currentBundle))
            return
        }
        // 从设置页 / 菜单栏直接点「一键更新」时没有弹窗，这里把进度窗口补上。
        presentUpdateWindowForCurrentState()
        guard let release = updatePrompt?.release ?? latestRelease else { return }
        let incoming = updatePrompt?.appVersion ?? appUpdateCheck.availableVersion ?? release.version
        guard let dmgURL = release.dmgURL else {
            appUpdatePhase = .failed(String(localized: "这条 Release 没挂 DMG 安装包，已打开下载页手动安装。", bundle: AppLanguage.currentBundle))
            openDownloadPage()
            return
        }
        let target = AppUpdater.installTarget()
        guard AppUpdater.canReplaceInPlace(target: target) else {
            appUpdatePhase = .failed(String(localized: "\(target.deletingLastPathComponent().path) 没有写权限，已打开下载页，请手动替换。", bundle: AppLanguage.currentBundle))
            openDownloadPage()
            return
        }
        appUpdatePhase = .downloading
        Task { [weak self] in
            let downloaded: Result<URL, Error>
            do {
                downloaded = .success(try await AppUpdater.download(dmgURL))
            } catch {
                downloaded = .failure(error)
            }
            guard let self else { return }
            switch downloaded {
            case let .failure(error):
                self.appUpdatePhase = .failed(error.localizedDescription)
            case let .success(dmg):
                self.appUpdatePhase = .preparing
                do {
                    try AppUpdater.install(dmg: dmg, version: incoming, target: target)
                } catch {
                    self.appUpdatePhase = .failed(error.localizedDescription)
                    return
                }
                self.append(String(localized: "更新包已就绪，将退出并替换为 \(incoming)。", bundle: AppLanguage.currentBundle), kind: .notice)
                // 留一点时间把「正在准备替换」画出来，再走正常退出（顺带收掉子进程）。
                try? await Task.sleep(for: .milliseconds(700))
                self.quit()
            }
        }
    }

    /// 提示里点「更新 CLI」：交给 CLI 页跑 `uv tool upgrade`，日志留在那里。
    func updateCLIFromPrompt() {
        dismissUpdatePrompt()
        section = .cli
        updateCLI()
    }

    func openCLIPageFromPrompt() {
        dismissUpdatePrompt()
        section = .cli
    }

    func openDownloadPage() { NSWorkspace.shared.open(AppUpdater.downloadPage) }

    func openReleaseNotes() {
        let url = updatePrompt?.release?.pageURL
            ?? latestRelease?.pageURL
            ?? CLIManager.latestReleasePageURL
        NSWorkspace.shared.open(url)
    }

    /// 从设置页 / 菜单栏直接更新时补一扇窗：进度、失败原因都要有地方显示。
    private func presentUpdateWindowForCurrentState() {
        guard updatePrompt == nil, let release = latestRelease else { return }
        updatePrompt = UpdatePrompt(
            release: release,
            appVersion: appUpdateCheck.availableVersion,
            cliVersion: updateCheck.availableVersion
        )
        UpdatePromptWindowController.shared.show(model: self)
    }

    func dismissUpdatePrompt() {
        if !appUpdatePhase.isBusy { appUpdatePhase = .idle }
        updatePrompt = nil
        UpdatePromptWindowController.shared.close()
    }

    /// 「跳过这个版本」：写进偏好，自动检查不再为这个版本弹窗，手动检查照旧。
    func skipUpdateVersion() {
        if let version = updatePrompt?.release?.version
            ?? latestRelease?.version
            ?? appUpdateCheck.availableVersion
            ?? updateCheck.availableVersion {
            defaults.set(version, forKey: Keys.skippedVersion)
        }
        dismissUpdatePrompt()
    }

    /// 手动检查失败：不能只留一个「好」，得给出口 —— 官网下载页永远指向最新版。
    private func presentUpdateFailure(_ reason: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = String(localized: "检查更新失败", bundle: AppLanguage.currentBundle)
        alert.informativeText = String(localized: "\(reason)\n\n可以直接打开官网下载页，装最新版本。", bundle: AppLanguage.currentBundle)
        alert.addButton(withTitle: String(localized: "打开下载页", bundle: AppLanguage.currentBundle))
        alert.addButton(withTitle: String(localized: "好", bundle: AppLanguage.currentBundle))
        if alert.runModal() == .alertFirstButtonReturn { openDownloadPage() }
    }

    /// 手动检查的「已是最新 / 查询失败」用一张居中的简单提示：一句话的事，不值得开一扇复杂的窗。
    private func presentUpdateNotice(_ title: String, informative: String? = nil) {
        UpdateNotice.present(title: title, informative: informative)
    }

    /// 自检用：塞一份假的更新提示，不联网也能把卡片排版渲染出来核对。
    func previewUpdatePrompt(phase: AppUpdatePhase = .idle) {
        let release = LatestRelease(
            version: "2.0.2",
            dmgURL: URL(string: "https://example.com/ChatSift-2.0.2.dmg"),
            pageURL: CLIManager.latestReleasePageURL
        )
        appUpdateCheck = .outdated("2.0.2")
        updateCheck = .outdated("2.0.2")
        latestRelease = release
        appUpdatePhase = phase
        updatePrompt = UpdatePrompt(release: release, appVersion: "2.0.2", cliVersion: "2.0.2")
    }

    /// 重新找 uv、读 uv 版本与 `uv tool list`；安装 / 卸载之后也要再调一次。
    func refreshCLI() {
        let located = CLIManager.locateUV(manual: uvPathSetting)
        uvURL = located
        guard let uv = located else {
            uvVersion = nil
            toolVersion = nil
            return
        }
        Task.detached(priority: .utility) {
            let version = CLIManager.parseUVVersion(CLIManager.capture(["--version"], uv: uv).text)
            let tool = CLIManager.parseToolVersion(CLIManager.capture(["tool", "list"], uv: uv).text)
            await MainActor.run { [weak self] in
                guard let self, self.uvURL == uv else { return }
                self.uvVersion = version
                self.toolVersion = tool
            }
        }
    }

    private func appendCLI(_ text: String, kind: LogEntry.Kind = .output) {
        cliLogs.append(LogEntry(text: text, kind: kind))
        if cliLogs.count > 400 { cliLogs.removeFirst(cliLogs.count - 400) }
    }

    private func consumeCLI(_ chunk: String) {
        cliBuffer += chunk
        while let idx = cliBuffer.firstIndex(of: "\n") {
            let line = String(cliBuffer[cliBuffer.startIndex..<idx]).replacingOccurrences(of: "\r", with: "")
            cliBuffer.removeSubrange(cliBuffer.startIndex...idx)
            if !line.isEmpty { appendCLI(line) }
        }
    }

    private func runCLI(_ action: CLIAction) {
        guard cliAction == nil else {
            appendCLI(String(localized: "还有一个 CLI 动作在跑：\(cliAction?.title ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard let uv = uvURL else {
            cliNote = CLINote(level: .fail, text: String(localized: "没有找到 uv。安装 sift 需要 uv，先按上面的提示装好 uv。", bundle: AppLanguage.currentBundle))
            return
        }
        let arguments = CLIManager.arguments(for: action, source: cliSource)
        cliBuffer.removeAll()
        cliVersionBeforeAction = cliVersion
        cliAction = action
        cliNote = nil
        appendCLI("$ " + CLIManager.commandPreview(arguments, uv: uv.path), kind: .command)
        var env = envForChild
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        do {
            try cliRunner.start(
                binary: uv,
                arguments: arguments,
                environment: env,
                onOutput: { [weak self] chunk in self?.consumeCLI(chunk) },
                onExit: { [weak self] code in self?.finishCLI(action, code: code) }
            )
        } catch {
            cliAction = nil
            cliNote = CLINote(level: .fail, text: String(localized: "启动 uv 失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle))
            appendCLI(String(localized: "启动失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle), kind: .failure)
        }
    }

    private func finishCLI(_ action: CLIAction, code: Int32) {
        let rest = cliBuffer.replacingOccurrences(of: "\r", with: "")
        cliBuffer.removeAll()
        if !rest.isEmpty { appendCLI(rest) }
        cliAction = nil
        let before = cliVersionBeforeAction
        cliVersionBeforeAction = nil
        switch (action, code) {
        case (.install, 0):
            cliNote = CLINote(level: .ok, text: String(localized: "已安装 sift CLI。", bundle: AppLanguage.currentBundle))
        case (.update, 0):
            cliNote = CLINote(level: .ok, text: String(localized: "uv 更新完成，正在重新读取版本…", bundle: AppLanguage.currentBundle))
        case (.uninstall, 0):
            cliNote = CLINote(level: .warn, text: String(localized: "已卸载 sift CLI。", bundle: AppLanguage.currentBundle))
        case (_, 0):
            cliNote = CLINote(level: .ok, text: String(localized: "\(action.title)完成。", bundle: AppLanguage.currentBundle))
        default:
            let statusTitle = ExitStatusPresentation.shortTitle(for: code)
            appendCLI(String(localized: "\(action.title)失败（\(statusTitle)）", bundle: AppLanguage.currentBundle), kind: .failure)
            cliNote = CLINote(level: .fail, text: String(localized: "\(action.title)失败（\(statusTitle)），看一眼下面的日志。", bundle: AppLanguage.currentBundle))
        }
        // 装 / 卸 / 更新之后版本会变，这里再查一次是不是最新。
        // `reload()` 只在 sift 路径变化时才重读版本，升级是原地换内容，必须显式再读一次。
        updateCheck = .idle
        reload()
        refreshCLI()
        refreshCliVersion { [weak self] version in
            guard let self, action == .update, code == 0 else { return }
            if version != before {
                self.cliNote = CLINote(level: .ok, text: String(localized: "已更新到 \(version ?? String(localized: "新版本", bundle: AppLanguage.currentBundle))。", bundle: AppLanguage.currentBundle))
            } else {
                // uv 说 updated 但版本没动：多半是安装来源（git / 目录）里本来就没有更新的内容。
                let current = version ?? before ?? String(localized: "未知", bundle: AppLanguage.currentBundle)
                self.cliNote = CLINote(level: .warn, text: String(localized: "没有可更新的内容，仍是 \(current)。uv 只认安装来源里的版本，来源本身没更新就不会变。", bundle: AppLanguage.currentBundle))
            }
        }
        refreshIntegrations()
    }

    // MARK: - 新手指引

    /// 只在第一次启动时自动打开；关掉后不再打扰，可从「帮助 → 新手指引」重新打开。
    func presentGuideIfNeeded() {
        guard !defaults.bool(forKey: Keys.guideSeen) else { return }
        presentGuide()
    }

    func presentGuide() {
        guideStep = .welcome
        showsGuide = true
        // 指引里要显示 CLI / 集成 / 知识库 / 模型的真实状态，打开时顺手刷一遍。
        reload()
        reloadModelConfig()
        if integrations.isEmpty { refreshIntegrations() }
        refreshMCPPathStatusIfNeeded()
    }

    /// `markSeen` 为 false 时（跳去某页处理），下次启动还会再弹一次。
    func dismissGuide(markSeen: Bool = true) {
        showsGuide = false
        if markSeen { defaults.set(true, forKey: Keys.guideSeen) }
    }

    func advanceGuide() {
        guard let next = guideStep.next else {
            dismissGuide()
            return
        }
        guideStep = next
    }

    func rewindGuide() {
        guard let previous = guideStep.previous else { return }
        guideStep = previous
    }

    func jumpToGuideStep(_ step: GuideStep) {
        guideStep = step
    }

    /// 从指引里跳到对应页面：先关弹窗，但不算「看过了」，下次还会提醒。
    func openSectionFromGuide(_ section: AppSection) {
        dismissGuide(markSeen: false)
        self.section = section
    }

    // MARK: - Agent 集成

    /// 读一遍各 agent 的 hook / skill / mcp 状态；内置 skill 列表由 `sift skills list` 提供。
    func refreshIntegrations() {
        let session = UUID()
        integrationSession = session
        integrationsRefreshing = true
        let binary = binaryURL
        let env = envForChild
        refreshMCPPathStatus()
        Task.detached(priority: .utility) {
            let specs = binary.map {
                IntegrationScanner.fetchSkillSpecs(binary: $0, environment: env)
            } ?? []
            let configDirectory = SiftConfigDirectory.current
            let loadedHookStatus = HookStatusStore.load(url: configDirectory.hookStatusURL)
            let scanned = IntegrationScanner.scan(
                expectedSkills: specs,
                configDirectory: configDirectory,
                hookStatus: loadedHookStatus
            )
            await MainActor.run { [weak self] in
                guard let self, self.integrationSession == session else { return }
                self.builtinSkills = specs
                self.hookStatus = loadedHookStatus
                self.integrations = scanned
                self.integrationsRefreshing = false
            }
        }
    }

    // MARK: - MCP 路径检查（只读）

    /// 集成页 / 设置页 / 指引展示层：把路径检查结果合并进 MCP 行与摘要。
    var mergedIntegrations: [AgentIntegration] {
        mcpPathCheck?.merged(into: integrations) ?? integrations
    }

    /// 当前环境快照是否还没有对应的检查结果，或环境已经变化。
    func refreshMCPPathStatusIfNeeded() {
        let env = McpPathCheck.libraryEnvironment(from: envForChild)
        let homeChanged = mcpPathCheckHomeSnapshot != homeOverride
        let missing = mcpPathCheck == nil && mcpPathCheckError == nil && !mcpPathCheckUnsupported
        if missing || homeChanged || mcpPathCheckSnapshot != env {
            refreshMCPPathStatus()
        }
    }

    /// 只读运行 `sift mcp status --json`；旧响应按 session + 环境快照丢弃。
    func refreshMCPPathStatus() {
        let session = UUID()
        mcpPathCheckSession = session
        let binary = binaryURL
        let env = envForChild
        let libraryEnv = McpPathCheck.libraryEnvironment(from: env)
        let homeSnapshot = homeOverride
        let homeChanged = mcpPathCheckHomeSnapshot != nil && mcpPathCheckHomeSnapshot != homeSnapshot
        mcpPathCheckSnapshot = libraryEnv
        mcpPathCheckHomeSnapshot = homeSnapshot
        mcpPathCheckLoading = true
        mcpPathCheckError = nil
        mcpPathCheckUnsupported = false
        let provider = mcpPathStatusProvider ?? McpPathStatusLoader.load

        Task.detached(priority: .utility) {
            let result = provider(binary, env)
            await MainActor.run { [weak self] in
                guard let self, self.mcpPathCheckSession == session else { return }
                self.mcpPathCheckLoading = false
                // 目录 / 环境又变了但还没发新请求时，也不把旧结果贴到新库上。
                guard McpPathCheck.libraryEnvironment(from: self.envForChild) == libraryEnv else { return }
                switch result {
                case let .success(check):
                    self.mcpPathCheck = check
                    self.mcpPathCheckError = nil
                    self.mcpPathCheckUnsupported = false
                    self.mcpPathSyncPending = check.needsSync
                    if check.needsSync {
                        if homeChanged { self.mcpPathSyncDeferred = false }
                    } else {
                        self.mcpPathSyncConfirmation = nil
                        self.mcpPathSyncDeferred = false
                        self.mcpPathSyncFailure = nil
                    }
                case let .failure(failure):
                    if failure.unsupported {
                        self.mcpPathCheckUnsupported = true
                        self.mcpPathCheckError = nil
                    } else {
                        self.mcpPathCheckUnsupported = false
                        self.mcpPathCheckError = failure.message
                    }
                    // 失败时保留上一次的检查结果与待同步状态，不静默清空警告。
                }
            }
        }
    }

    /// 用户点击「立即同步 / 重试」：生成确认框内容，不直接写盘。
    func requestMCPSync() {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard let check = mcpPathCheck else { return }
        let targets = check.syncTargets
        guard !targets.isEmpty else { return }
        mcpPathSyncConfirmation = McpPathSyncConfirmation(targets: targets, expected: check.expected)
    }

    /// 关闭确认框但不表示永久忽略。
    func cancelMCPSync() {
        mcpPathSyncConfirmation = nil
    }

    /// 「稍后处理」：收起确认 / 详情，保留待同步警告，不写配置也不持久化忽略。
    func deferMCPSync() {
        mcpPathSyncConfirmation = nil
        mcpPathSyncDeferred = true
    }

    /// 确认后只对 stale / missing_env 的受影响 Agent 依次执行 `mcp install --agent`。
    func confirmMCPSync() {
        guard let confirmation = mcpPathSyncConfirmation else { return }
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        mcpPathSyncConfirmation = nil
        mcpPathSyncDeferred = false
        mcpPathSyncFailure = nil
        let targets = confirmation.targets
        guard !targets.isEmpty else { return }
        mcpSyncQueueAgents = targets.map(\.agent)
        mcpSyncActive = true
        let items = targets.map { target in
            (title: String(localized: "同步 \(target.label) MCP", bundle: AppLanguage.currentBundle),
             arguments: ["mcp", "install", "--agent", target.agent])
        }
        let env = envForChild
        if let launcher = mcpSyncLauncher {
            launcher(items, env)
        } else {
            runSequence(items)
        }
    }

    /// 命令结束时的集成刷新与同步结果记录；`finish(code:)` 会调用这里。
    func completeCommand(command: String, arguments: [String], code: Int32, tail: [String]) {
        if command == "mcp", let index = arguments.firstIndex(of: "--agent"),
           index + 1 < arguments.count {
            let agent = arguments[index + 1]
            if mcpSyncActive && mcpSyncQueueAgents.contains(agent) {
                if code == 0 {
                    mcpSyncQueueAgents.removeAll { $0 == agent }
                    if mcpSyncQueueAgents.isEmpty { mcpSyncActive = false }
                } else {
                    let status = mcpPathCheck?.agents.first { $0.agent == agent }
                    let label = status?.label ?? agent
                    let path = status?.path ?? ""
                    let detail = tail.suffix(4).joined(separator: " ; ")
                    let statusTitle = ExitStatusPresentation.shortTitle(for: code)
                    let reason = detail.isEmpty ? statusTitle : "\(statusTitle)：\(detail)"
                    mcpPathSyncFailure = McpPathSyncFailure(
                        agent: agent,
                        label: label,
                        path: path,
                        message: reason
                    )
                    mcpSyncActive = false
                    mcpSyncQueueAgents = []
                }
            }
        }
        if code == 0 && ["mcp", "setup-hooks", "setup-skills"].contains(command) {
            refreshIntegrations()
            refreshMCPPathStatus()
        }
        if code == 0 && command == "hook-status" && arguments.contains("--clear") {
            refreshIntegrations()
        }
    }

    /// hook 命令锁定 app 正在用的 sift，避免 PATH 里找不到时写成 `uv run`。
    private func hookArguments(_ source: AgentSource?, remove: Bool) -> [String] {
        var arguments = ["setup-hooks"]
        if let source { arguments.append(source.cliFlag) }
        if !remove, let binary = binaryURL {
            arguments += ["--command", IntegrationScanner.hookCommand(for: binary)]
        }
        if remove { arguments.append("--remove") }
        return arguments
    }

    func installHook(_ source: AgentSource) {
        run(String(localized: "写入 \(source.title) Hook", bundle: AppLanguage.currentBundle), arguments: hookArguments(source, remove: false))
    }

    func removeHook(_ source: AgentSource) {
        run(String(localized: "移除 \(source.title) Hook", bundle: AppLanguage.currentBundle), arguments: hookArguments(source, remove: true))
    }

    func installSkills(_ source: AgentSource) {
        run(String(localized: "安装 \(source.title) Skill", bundle: AppLanguage.currentBundle), arguments: ["setup-skills", source.cliFlag])
    }

    func removeSkills(_ source: AgentSource) {
        run(String(localized: "移除 \(source.title) Skill", bundle: AppLanguage.currentBundle), arguments: ["setup-skills", source.cliFlag, "--remove"])
    }

    func installMCP(_ source: AgentSource) {
        run(String(localized: "注册 \(source.title) MCP", bundle: AppLanguage.currentBundle), arguments: ["mcp", "install", "--agent", source.rawValue])
    }

    func removeMCP(_ source: AgentSource) {
        run(String(localized: "移除 \(source.title) MCP", bundle: AppLanguage.currentBundle), arguments: ["mcp", "install", "--agent", source.rawValue, "--remove"])
    }

    /// 通过 CLI 删除本地 hook 运行记录（客户端不直接写配置目录）。
    func clearHookStatus() {
        run(String(localized: "清空 hook 运行记录", bundle: AppLanguage.currentBundle), arguments: ["hook-status", "--clear"])
    }

    /// 一键装到全部 agent：Hook → Skill → MCP，前一条成功才继续。
    func installAllIntegrations() {
        runSequence([
            (String(localized: "写入全部 Hook", bundle: AppLanguage.currentBundle), hookArguments(nil, remove: false)),
            (String(localized: "安装全部 Skill", bundle: AppLanguage.currentBundle), ["setup-skills"]),
            (String(localized: "注册 MCP", bundle: AppLanguage.currentBundle), ["mcp", "install"]),
        ])
    }

    func removeAllIntegrations() {
        runSequence([
            (String(localized: "移除全部 Hook", bundle: AppLanguage.currentBundle), hookArguments(nil, remove: true)),
            (String(localized: "移除全部 Skill", bundle: AppLanguage.currentBundle), ["setup-skills", "--remove"]),
            (String(localized: "移除 MCP", bundle: AppLanguage.currentBundle), ["mcp", "install", "--remove"]),
        ])
    }

    private func runSequence(_ items: [(title: String, arguments: [String])]) {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard let first = items.first else { return }
        pendingRuns = items.dropFirst().map { (title: $0.title, arguments: $0.arguments) }
        run(first.title, arguments: first.arguments)
    }

    /// 打开配置文件；文件不存在时退到所在目录。
    func openPath(_ url: URL) {
        if FileManager.default.fileExists(atPath: url.path) {
            NSWorkspace.shared.open(url)
        } else {
            NSWorkspace.shared.open(url.deletingLastPathComponent())
        }
    }

    // MARK: - 通知服务、监听与点击路由

    func setNotificationsEnabled(_ enabled: Bool) {
        notificationsEnabled = enabled
        notifications.setEnabled(enabled)
        if enabled {
            notifications.prepareForegroundAuthorizationIfNeeded()
        }
        refreshNotificationAuthorization()
    }

    func refreshNotificationAuthorization() {
        notifications.refreshAuthorizationStatus { [weak self] in
            guard let self else { return }
            self.notificationAuthorizationStatus = self.notifications.authorizationStatus
        }
    }

    /// 点击通知：schedule 切到定时任务页并刷新状态，activity 切到活动页；非法值忽略。
    func handleNotificationDestination(_ destination: NotificationDestination?) {
        guard let destination else { return }
        switch destination {
        case .schedule:
            openSection(.schedule)
            refreshSchedule()
        case .activity:
            openSection(.activity)
        case .todo:
            openSection(.dashboard)
        }
    }

    /// 前台正常启动：登记当前已有摘要为水位（不补发），并开始监听 last_run 变化。
    func startNotificationServices() {
        refreshNotificationAuthorization()
        guard !notificationWatcherStarted else { return }
        notificationWatcherStarted = true
        let binary = binaryURL
        let env = envForChild
        let provider = scheduleStatusProvider
        Task.detached(priority: .utility) {
            let state = provider?(binary, env) ?? ScheduleCLI.load(binary: binary, environment: env)
            let path = SiftConfigDirectory.current.scheduleLastRunPath(preferring: state.lastRunPath)
            let data = try? Data(contentsOf: URL(fileURLWithPath: path))
            let decoded = data.flatMap { try? JSONDecoder().decode(ScheduleLastRun.self, from: $0) }
            let lastRun = (data != nil ? decoded : nil) ?? state.lastRun
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.watchedScheduleLastRunPath = path
                self.lastObservedScheduleData = data
                self.notifications.initializeScheduleWatermark(lastRun: lastRun, rawData: data)
                self.startScheduleMonitor(path: path)
            }
        }
    }

    private func startScheduleMonitor(path: String) {
        scheduleMonitor?.stop()
        let monitor = ScheduleFileMonitor(path: path) { [weak self] in
            self?.checkScheduleFileChange()
        }
        scheduleMonitor = monitor
        monitor.start()
    }

    /// 监听事件 / 低频轮询 / 激活兜底共用：只有摘要文件内容变化才处理，缺失文件不补造通知。
    func checkScheduleFileChange() {
        guard let path = watchedScheduleLastRunPath, !isCheckingScheduleResult else { return }
        let data = try? Data(contentsOf: URL(fileURLWithPath: path))
        guard let data, !data.isEmpty else {
            lastObservedScheduleData = nil
            return
        }
        guard data != lastObservedScheduleData else { return }
        lastObservedScheduleData = data
        isCheckingScheduleResult = true
        let binary = binaryURL
        let env = envForChild
        let provider = scheduleStatusProvider
        Task.detached(priority: .utility) {
            let state = provider?(binary, env) ?? ScheduleCLI.load(binary: binary, environment: env)
            let decoded = try? JSONDecoder().decode(ScheduleLastRun.self, from: data)
            let lastRun = decoded
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.isCheckingScheduleResult = false
                guard self.watchedScheduleLastRunPath == path else { return }
                self.notifications.processScheduleResult(
                    lastRun: lastRun,
                    rawData: data,
                    exitCode: nil,
                    origin: .watcher,
                    retryPendingCheck: { last in
                        ScheduleRetryPolicy.isRetryPending(lastRun: last, state: state)
                    }
                )
            }
        }
    }

    /// 应用已运行时收到 `chatsift://schedule/result`：只读取最新摘要去重发通知，不切页不激活。
    func handleNotificationURL(_ url: URL) {
        guard ScheduleWakeURL.matches(url) else { return }
        loadLatestScheduleResult { [weak self] lastRun, data, state in
            self?.notifications.processScheduleResult(
                lastRun: lastRun,
                rawData: data,
                exitCode: nil,
                origin: .urlSignal,
                retryPendingCheck: { last in
                    ScheduleRetryPolicy.isRetryPending(lastRun: last, state: state)
                }
            )
        }
    }

    /// 应用未运行时被 URL 后台拉起：不弹窗、不激活、不请求权限；发完或未授权直接退出。
    func handleBackgroundNotificationURL(_ url: URL) {
        guard ScheduleWakeURL.matches(url), !isHandlingBackgroundNotification else { return }
        isHandlingBackgroundNotification = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
            self?.exitBackgroundLaunch()
        }
        loadLatestScheduleResult { [weak self] lastRun, data, state in
            guard let self else { return }
            self.notifications.processScheduleResult(
                lastRun: lastRun,
                rawData: data,
                exitCode: nil,
                origin: .backgroundLaunch,
                retryPendingCheck: { last in
                    ScheduleRetryPolicy.isRetryPending(lastRun: last, state: state)
                },
                completion: { _ in
                    self.exitBackgroundLaunch()
                }
            )
        }
    }

    private func exitBackgroundLaunch() {
        if let handler = backgroundExitHandler {
            handler()
        } else {
            exit(0)
        }
    }

    private func loadLatestScheduleResult(
        _ completion: @escaping (ScheduleLastRun?, Data?, ScheduleState?) -> Void
    ) {
        let binary = binaryURL
        let env = envForChild
        let provider = scheduleStatusProvider
        Task.detached(priority: .utility) {
            let state = provider?(binary, env) ?? ScheduleCLI.load(binary: binary, environment: env)
            let path = SiftConfigDirectory.current.scheduleLastRunPath(preferring: state.lastRunPath)
            let data = try? Data(contentsOf: URL(fileURLWithPath: path))
            let decoded = data.flatMap { try? JSONDecoder().decode(ScheduleLastRun.self, from: $0) }
            let lastRun = (data != nil ? decoded : nil) ?? state.lastRun
            await MainActor.run {
                completion(lastRun, data, state)
            }
        }
    }

    /// 应用内「立即运行 / 重跑」结束：读取最新 last_run，沿用同一指纹去重。
    private func notifyScheduleCommandFinished(exitCode: Int32) {
        guard exitCode != PipelineExit.operationBusy else { return }
        let baseline = scheduleBaselineFingerprint
        scheduleBaselineFingerprint = nil
        let binary = binaryURL
        let env = envForChild
        let provider = scheduleStatusProvider
        Task.detached(priority: .utility) {
            let state = provider?(binary, env) ?? ScheduleCLI.load(binary: binary, environment: env)
            let path = SiftConfigDirectory.current.scheduleLastRunPath(preferring: state.lastRunPath)
            let data = try? Data(contentsOf: URL(fileURLWithPath: path))
            let decoded = data.flatMap { try? JSONDecoder().decode(ScheduleLastRun.self, from: $0) }
            let lastRun = (data != nil ? decoded : nil) ?? state.lastRun
            let fingerprint = lastRun.flatMap(ScheduleFingerprint.make)
            let isNew = fingerprint != nil && fingerprint != baseline
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.notifications.processScheduleResult(
                    lastRun: isNew ? lastRun : nil,
                    rawData: isNew ? data : nil,
                    exitCode: Int(exitCode),
                    origin: .appTrigger,
                    fallbackFingerprint: isNew ? nil : "app-\(UUID().uuidString)"
                )
                self.scheduleState = state
                self.applyScheduleState(state)
            }
        }
    }

    // MARK: - 常用动作

    func summarizeToday() {
        guard !isRunning, binaryURL != nil else { return }
        notifications.prepareForegroundAuthorizationIfNeeded()
        enqueue(PipelinePlan.commands(
            steps: [.summarize], date: Date(), sources: orderedDefaults, model: summarizeModel
        ))
    }

    func doctor() {
        run(String(localized: "体检", bundle: AppLanguage.currentBundle), arguments: ["doctor"])
    }

    func digestToday() {
        notifications.prepareForegroundAuthorizationIfNeeded()
        run(String(localized: "合并今日汇总", bundle: AppLanguage.currentBundle), arguments: ["digest", "--date", SiftDate.today])
    }

    func compileWiki() {
        notifications.prepareForegroundAuthorizationIfNeeded()
        run(String(localized: "编译 Wiki", bundle: AppLanguage.currentBundle), arguments: ["compile"])
    }

    func wikiLint() {
        run(String(localized: "Wiki 体检", bundle: AppLanguage.currentBundle), arguments: ["wiki", "lint"])
    }

    // MARK: - Wiki 检查（只读结构化）

    private enum WikiLintRequestKind {
        case issues
        case nearDuplicates
    }

    private var currentWikiKnowledgeRoot: URL? {
        VaultScanner.knowledgeRoot(env: envForChild) ?? knowledgeRoot
    }

    private var currentWikiRoot: URL? {
        guard let root = currentWikiKnowledgeRoot else { return nil }
        return VaultScanner.wikiRoot(knowledgeRoot: root, env: envForChild)
    }

    /// 启动独立只读 `sift wiki lint --json --dry-run`；仅非 loading 可启动，不检查 isRunning。
    /// 重新检查会取消在途的近义重复请求并清空其旧结果。
    func checkWiki() {
        guard wikiLintState != .loading else { return }
        wikiLintNearDuplicatesState = .idle
        startWikiLint(kind: .issues)
    }

    /// 显式开关开启：额外带 `--near-duplicates` 再请求一次，保留当前问题列表；
    /// 仅在已有主检查结果且当前没有在途请求时允许。
    func checkWikiNearDuplicates() {
        guard wikiLintState.isLoaded, !wikiLintNearDuplicatesState.isLoading else { return }
        startWikiLint(kind: .nearDuplicates)
    }

    /// 取消在途近义重复请求与旧结果，保留已加载的问题列表。
    func cancelWikiLintNearDuplicates() {
        guard wikiLintNearDuplicatesState == .loading else { return }
        wikiLintTimeoutTask?.cancel()
        wikiLintTimeoutTask = nil
        wikiLintGeneration += 1
        wikiLintRunner.terminateAll()
        wikiLintStdout = ""
        wikiLintStderr = ""
        wikiLintStdoutBytes = 0
        wikiLintNearDuplicatesState = .idle
    }

    /// 关闭近义重复开关：取消在途请求（如有）并回到 idle，不影响主检查结果。
    func clearWikiLintNearDuplicates() {
        if wikiLintNearDuplicatesState == .loading {
            cancelWikiLintNearDuplicates()
        } else {
            wikiLintNearDuplicatesState = .idle
        }
    }

    private func startWikiLint(kind: WikiLintRequestKind) {
        wikiLintTimeoutTask?.cancel()
        wikiLintTimeoutTask = nil
        wikiLintGeneration += 1
        let generation = wikiLintGeneration
        wikiLintOpenNotice = nil
        wikiLintStdout = ""
        wikiLintStderr = ""
        wikiLintStdoutBytes = 0
        wikiLintRunner.terminateAll()

        func fail(_ message: String) {
            switch kind {
            case .issues:
                wikiLintState = .failed(message)
            case .nearDuplicates:
                wikiLintNearDuplicatesState = .failed(message)
            }
        }

        guard let binary = binaryURL else {
            fail(WikiLintCLI.missingCLIMessage)
            return
        }
        let env = envForChild
        guard let knowledge = VaultScanner.knowledgeRoot(env: env) ?? knowledgeRoot else {
            fail(WikiLintCLI.missingKnowledgeRootMessage)
            return
        }
        var knowledgeIsDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: knowledge.path, isDirectory: &knowledgeIsDir),
              knowledgeIsDir.boolValue else {
            fail(WikiLintCLI.missingKnowledgeRootMessage)
            return
        }
        guard let wikiRoot = VaultScanner.wikiRoot(knowledgeRoot: knowledge, env: env) else {
            fail(WikiLintCLI.missingWikiRootMessage)
            return
        }
        var wikiIsDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: wikiRoot.path, isDirectory: &wikiIsDir),
              wikiIsDir.boolValue else {
            fail(WikiLintCLI.missingWikiRootMessage)
            return
        }

        switch kind {
        case .issues:
            wikiLintState = .loading
        case .nearDuplicates:
            wikiLintNearDuplicatesState = .loading
        }
        let arguments = kind == .issues
            ? WikiLintCLI.arguments
            : WikiLintCLI.nearDuplicatesArguments
        do {
            try wikiLintRunner.start(
                binary: binary,
                arguments: arguments,
                environment: env,
                onStdout: { [weak self] chunk in
                    self?.appendWikiLintStdout(chunk, generation: generation, kind: kind)
                },
                onStderr: { [weak self] chunk in
                    guard let self, self.wikiLintGeneration == generation else { return }
                    self.wikiLintStderr += chunk
                },
                onExit: { [weak self] code in
                    self?.finishWikiLint(generation: generation, exitCode: code, kind: kind)
                }
            )
        } catch {
            fail(WikiLintCLI.launchFailureMessage(for: error))
            return
        }
        let timeout = max(0.01, wikiLintTimeout)
        wikiLintTimeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeoutWikiLint(generation: generation, kind: kind)
        }
    }

    private func appendWikiLintStdout(_ chunk: String, generation: Int, kind: WikiLintRequestKind) {
        guard wikiLintGeneration == generation else { return }
        switch kind {
        case .issues:
            guard wikiLintState == .loading else { return }
        case .nearDuplicates:
            guard wikiLintNearDuplicatesState == .loading else { return }
        }
        wikiLintStdout += chunk
        wikiLintStdoutBytes += chunk.utf8.count
        if wikiLintStdoutBytes > WikiLintCLI.maxOutputBytes {
            wikiLintGeneration += 1
            wikiLintTimeoutTask?.cancel()
            wikiLintTimeoutTask = nil
            wikiLintRunner.terminateAll()
            wikiLintStdout = ""
            wikiLintStderr = ""
            wikiLintStdoutBytes = 0
            switch kind {
            case .issues:
                wikiLintState = .failed(WikiLintCLI.oversizedMessage)
            case .nearDuplicates:
                wikiLintNearDuplicatesState = .failed(WikiLintCLI.oversizedMessage)
            }
        }
    }

    private func timeoutWikiLint(generation: Int, kind: WikiLintRequestKind) {
        guard generation == wikiLintGeneration else { return }
        switch kind {
        case .issues:
            guard wikiLintState == .loading else { return }
        case .nearDuplicates:
            guard wikiLintNearDuplicatesState == .loading else { return }
        }
        wikiLintGeneration += 1
        wikiLintTimeoutTask = nil
        wikiLintRunner.terminateAll()
        wikiLintStdout = ""
        wikiLintStderr = ""
        wikiLintStdoutBytes = 0
        switch kind {
        case .issues:
            wikiLintState = .failed(WikiLintCLI.timeoutMessage)
        case .nearDuplicates:
            wikiLintNearDuplicatesState = .failed(WikiLintCLI.timeoutMessage)
        }
    }

    private func finishWikiLint(generation: Int, exitCode: Int32, kind: WikiLintRequestKind) {
        guard generation == wikiLintGeneration else { return }
        wikiLintTimeoutTask?.cancel()
        wikiLintTimeoutTask = nil
        let stdout = wikiLintStdout
        let stderr = wikiLintStderr
        wikiLintStdout = ""
        wikiLintStderr = ""
        wikiLintStdoutBytes = 0
        switch kind {
        case .issues:
            switch exitCode {
            case 0, 1:
                if let response = WikiLintCLI.parse(stdout) {
                    wikiLintState = .loaded(response)
                } else {
                    wikiLintState = .fallback(WikiLintCLI.fallbackMessage)
                }
            case 2:
                wikiLintState = .fallback(WikiLintCLI.fallbackMessage)
            default:
                if let response = WikiLintCLI.parse(stdout) {
                    wikiLintState = .loaded(response)
                } else {
                    wikiLintState = .failed(
                        WikiLintCLI.failureMessage(stderr: stderr, stdout: stdout, exitCode: exitCode)
                    )
                }
            }
        case .nearDuplicates:
            switch exitCode {
            case 0, 1:
                if let response = WikiLintCLI.parse(stdout), let items = response.nearDuplicates {
                    wikiLintNearDuplicatesState = .loaded(items)
                } else {
                    wikiLintNearDuplicatesState = .failed(WikiLintCLI.nearDuplicatesFallbackMessage)
                }
            case 2:
                wikiLintNearDuplicatesState = .failed(WikiLintCLI.nearDuplicatesFallbackMessage)
            default:
                if let response = WikiLintCLI.parse(stdout), let items = response.nearDuplicates {
                    wikiLintNearDuplicatesState = .loaded(items)
                } else {
                    wikiLintNearDuplicatesState = .failed(
                        WikiLintCLI.failureMessage(stderr: stderr, stdout: stdout, exitCode: exitCode)
                    )
                }
            }
        }
    }

    /// 主动取消 / 刷新路径：终止进程、丢弃旧代次回调并恢复 idle。
    func cancelWikiLint() {
        wikiLintTimeoutTask?.cancel()
        wikiLintTimeoutTask = nil
        wikiLintGeneration += 1
        wikiLintRunner.terminateAll()
        wikiLintStdout = ""
        wikiLintStderr = ""
        wikiLintStdoutBytes = 0
        wikiLintOpenNotice = nil
        wikiLintState = .idle
        wikiLintNearDuplicatesState = .idle
    }

    private func resolveWikiLintPage(_ page: String) -> URL? {
        guard let root = currentWikiRoot,
              let url = WikiLintCLI.resolvePage(page, wikiRoot: root) else {
            wikiLintOpenNotice = WikiLintCLI.rejectedPathHint
            return nil
        }
        wikiLintOpenNotice = nil
        return url
    }

    /// 点击问题行：每次重新计算当前 wikiRoot 并做路径边界校验后打开。
    func openWikiLintIssue(_ issue: LintIssue) {
        openWikiLintPage(issue.page)
    }

    /// 打开任意相对 Wiki 页面路径（问题行与近义重复候选共用路径边界校验）。
    func openWikiLintPage(_ page: String) {
        guard let url = resolveWikiLintPage(page) else { return }
        wikiLintOpener(url)
    }

    /// 在 Finder 中显示问题页面：同样重新校验路径。
    func revealWikiLintIssue(_ issue: LintIssue) {
        revealWikiLintPage(issue.page)
    }

    /// 在 Finder 中显示任意相对 Wiki 页面路径。
    func revealWikiLintPage(_ page: String) {
        guard let url = resolveWikiLintPage(page) else { return }
        wikiLintRevealer(url)
    }

    /// 打开 `<知识库>/outputs/lint.md`（不信任 JSON path、不读正文、不改 wikiLintState）。
    func openWikiLintReport() {
        guard let root = currentWikiKnowledgeRoot else { return }
        let url = root
            .appendingPathComponent("outputs")
            .appendingPathComponent("lint.md")
        let values = try? url.resourceValues(forKeys: [.isRegularFileKey])
        guard values?.isRegularFile == true else {
            wikiLintOpenNotice = WikiLintCLI.missingReportHint
            return
        }
        wikiLintOpenNotice = nil
        wikiLintReportOpener(url)
    }

    /// 一键生成并打开最新完整报告：必须由调用方先取得用户明确写盘确认；
    /// 复用原 `sift wiki lint` 主任务队列写入 outputs/lint.md，成功结束后自动打开。
    func generateWikiLintReport() {
        guard !isRunning else {
            append(String(localized: "还有一条命令在跑：\(runningTask ?? String(localized: "未知", bundle: AppLanguage.currentBundle))", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        guard binaryURL != nil else {
            append(String(localized: "找不到 sift 可执行文件，先去「设置」里指定路径。", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        guard currentWikiKnowledgeRoot != nil else {
            wikiLintOpenNotice = WikiLintCLI.missingKnowledgeRootMessage
            return
        }
        wikiLintOpenReportAfterGenerate = true
        run(String(localized: "Wiki 体检", bundle: AppLanguage.currentBundle), arguments: WikiLintCLI.reportArguments)
        if !isRunning {
            wikiLintOpenReportAfterGenerate = false
        }
    }

    /// 复制相对页面路径；空路径 / 绝对路径不写入剪贴板。
    func copyWikiLintPage(_ issue: LintIssue) {
        copyWikiLintPath(issue.page)
    }

    func copyWikiLintPath(_ page: String) {
        guard let text = WikiLintCLI.copyablePagePath(page) else { return }
        wikiLintPasteboard(text)
    }

    /// 把当前筛选下的全部问题（不受分页上限影响）复制为 Markdown。
    func copyWikiLintMarkdown(level: LintLevel?, query: String) {
        guard let response = wikiLintState.response else { return }
        let filtered = WikiLintCLI.orderedIssues(response.issues, level: level, query: query)
        guard !filtered.isEmpty else { return }
        let markdown = WikiLintCLI.markdownIssueList(
            pages: response.pages,
            counts: WikiLintCLI.displayCounts(for: response),
            issues: filtered,
            level: level,
            query: query
        )
        guard !markdown.isEmpty else { return }
        wikiLintPasteboard(markdown)
    }

    func openKnowledgeRoot() {
        guard let root = snapshot.knowledgeRoot else {
            append(String(localized: "还没找到知识库目录，请先在「设置」里指定项目地址。", bundle: AppLanguage.currentBundle), kind: .notice)
            return
        }
        NSWorkspace.shared.open(root)
    }

    /// 换库后只覆盖本 App 的 SIFT_HOME 并重扫，同时只读检查各 Agent 的 MCP 路径。
    func applyHomeOverride(_ path: String) {
        homeOverride = path
        reload()
        refreshMCPPathStatus()
    }

    /// 选知识库所在的父目录（实际库是其中的 `chatsift-knowledge`），只覆盖本 App 的 SIFT_HOME。
    func chooseHomeDirectory() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = String(localized: "选择知识库所在的父目录", bundle: AppLanguage.currentBundle)
        panel.message = String(localized: "笔记会写到这个目录下的 chatsift-knowledge 里；只影响本 App。", bundle: AppLanguage.currentBundle)
        if panel.runModal() == .OK, let url = panel.url {
            applyHomeOverride(url.path)
        }
    }

    func openTodayFolder() {        guard let daily = snapshot.dailyRoot else { return }
        let dir = daily.appendingPathComponent(snapshot.today)
        if FileManager.default.fileExists(atPath: dir.path) {
            NSWorkspace.shared.open(dir)
        } else {
            NSWorkspace.shared.open(daily)
        }
    }

    func openNote(_ note: NoteInfo?) {
        guard let note else { return }
        noteOpener(note.url)
    }

    /// 打开一条未完成待办的源文件（只读跳转，不修改勾选状态）。
    func openTodoItem(_ item: TodoOverviewItem) {
        noteOpener(item.url)
    }

    /// 查看全部未完成待办：生成页存在则打开它，否则打开待办目录。
    func openAllTodos() {
        guard let overview = snapshot.todoOverview else { return }
        if let page = overview.pageURL {
            noteOpener(page)
        } else {
            noteOpener(overview.todoRoot)
        }
    }

    /// 测试可注入配置目录与打开动作，默认跟随进程环境并用系统默认方式打开。
    var configDirectoryProvider: () -> SiftConfigDirectory = { .current }
    var configTargetOpener: (URL) -> Void = { NSWorkspace.shared.open($0) }

    /// 打开配置目标：`.env` → 解析后的 chatsift 目录 → 最近已存在上级；只读探测、不自动建目录。
    func openConfigFile() {
        guard let target = configDirectoryProvider().openTarget() else { return }
        configTargetOpener(target)
    }

    /// 打开会话排除规则：文件存在打开 `exclusions.json`，否则打开配置目录 / 最近存在上级；
    /// 只读探测，不创建任何文件或目录。复用同一组配置目录与打开动作注入点。
    func openExclusionsFile() {
        guard let target = configDirectoryProvider().openExclusionsTarget() else { return }
        configTargetOpener(target)
    }

    func revealInFinder(_ url: URL?) {
        guard let url else { return }
        NSWorkspace.shared.activateFileViewerSelecting([url])
    }

    /// 切页并确保窗口在眼前：窗口关掉时菜单命令（⌘1…⌘9、⌘,）也要能把它叫回来。
    func openSection(_ section: AppSection) {
        self.section = section
        WindowReopener.reopenMain()
    }

    // MARK: - 本地搜索

    private var trimmedSearchQuery: String {
        searchQuery.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func normalizedSearchProject(_ value: String?) -> String? {
        guard let value else { return nil }
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private var trimmedSearchProject: String? {
        normalizedSearchProject(searchProject)
    }

    private func normalizedSearchDateString(_ value: String?) -> String? {
        SearchDateInput.normalized(value)
    }

    private func normalizedSearchSources(_ values: [String]) -> [String] {
        SearchFilters.normalizeSources(values)
    }

    private func normalizedSearchKinds(_ values: [String]) -> [String] {
        SearchFilters.normalizeKinds(values)
    }

    private var currentSearchFilters: SearchFilters {
        SearchFilters(
            dateRange: searchDateRange,
            customFrom: searchCustomFrom,
            customTo: searchCustomTo,
            sources: searchSources,
            kinds: searchKinds,
            excludeSources: searchExcludeSources,
            excludeKinds: searchExcludeKinds
        )
    }

    private func persistSearchPreferences() {
        let filters = currentSearchFilters.normalized()
        defaults.set(filters.dateRange.rawValue, forKey: Keys.searchDateRange)
        if let from = filters.normalizedCustomFrom {
            defaults.set(from, forKey: Keys.searchCustomFrom)
        } else {
            defaults.removeObject(forKey: Keys.searchCustomFrom)
        }
        if let to = filters.normalizedCustomTo {
            defaults.set(to, forKey: Keys.searchCustomTo)
        } else {
            defaults.removeObject(forKey: Keys.searchCustomTo)
        }
        func persistList(_ values: [String], _ key: String) {
            if values.isEmpty {
                defaults.removeObject(forKey: key)
            } else {
                defaults.set(values, forKey: key)
            }
        }
        persistList(filters.normalizedSources, Keys.searchSources)
        persistList(filters.normalizedKinds, Keys.searchKinds)
        persistList(filters.normalizedExcludeSources, Keys.searchExcludeSources)
        persistList(filters.normalizedExcludeKinds, Keys.searchExcludeKinds)
    }

    private func persistSavedSearches() {
        if let data = SavedSearchStore.encode(savedSearches) {
            defaults.set(data, forKey: Keys.searchSavedSearches)
        } else {
            defaults.removeObject(forKey: Keys.searchSavedSearches)
        }
    }

    private func searchFilterPreferenceDidChange() {
        guard !isRestoringSearchFilters else { return }
        persistSearchPreferences()
        guard !isBatchUpdatingSearchFilters else { return }
        searchFiltersDidChange()
    }

    private func searchQueryDidChange() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        let query = trimmedSearchQuery
        guard !query.isEmpty else {
            resetSearch(clearQueryState: true)
            return
        }
        guard binaryURL != nil else {
            resetSearch(clearQueryState: false)
            searchState = .unavailable
            return
        }
        // 输入一变就终止上一次搜索并递增代次，防抖等待期间的旧响应也丢弃。
        resetSearch(clearQueryState: false)
        searchState = .loading
        let delay = searchDebounce
        searchDebounceTask = Task { [weak self] in
            if delay > 0 {
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            }
            guard !Task.isCancelled else { return }
            self?.beginSearch()
        }
    }

    private func searchScopeDidChange() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        let wasBatchUpdating = isBatchUpdatingSearchFilters
        isBatchUpdatingSearchFilters = true
        if searchScope == .wiki {
            searchSources = []
            searchExcludeSources = []
        }
        let allowedKinds = SearchFilterOptions.kinds(for: searchScope)
        let filteredKinds = normalizedSearchKinds(searchKinds).filter {
            allowedKinds.contains($0.lowercased())
        }
        if filteredKinds != searchKinds {
            searchKinds = filteredKinds
        }
        let filteredExcludedKinds = normalizedSearchKinds(searchExcludeKinds).filter {
            allowedKinds.contains($0.lowercased())
        }
        if filteredExcludedKinds != searchExcludeKinds {
            searchExcludeKinds = filteredExcludedKinds
        }
        isBatchUpdatingSearchFilters = wasBatchUpdating
        persistSearchPreferences()
        guard !trimmedSearchQuery.isEmpty else { return }
        searchFiltersDidChange()
    }

    private func searchProjectDidChange() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        guard !trimmedSearchQuery.isEmpty else { return }
        beginSearch()
    }

    private func searchFiltersDidChange() {
        guard !isBatchUpdatingSearchFilters else { return }
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        guard !trimmedSearchQuery.isEmpty else { return }
        if let error = currentSearchFilters.validationError(calendar: searchCalendar) {
            // 自定义日期不完整 / 非法：不发送无效请求，终止旧进程并丢弃旧代次。
            _ = error
            searchGeneration += 1
            searchRunner.terminateAll()
            if searchState.isLoading {
                searchState = .idle
            }
            return
        }
        beginSearch()
    }

    /// 清空日期 / 来源 / 类型 / 排除 / 自定义日期（保留项目筛选）。
    func clearSearchFilters() {
        guard currentSearchFilters.hasFacetFilters else { return }
        isBatchUpdatingSearchFilters = true
        searchDateRange = .all
        searchCustomFrom = nil
        searchCustomTo = nil
        searchSources = []
        searchKinds = []
        searchExcludeSources = []
        searchExcludeKinds = []
        isBatchUpdatingSearchFilters = false
        persistSearchPreferences()
        searchFiltersDidChange()
    }

    /// 清空全部筛选（日期 / 来源 / 类型 / 排除 / 自定义日期 + 项目），供无结果一键清除入口使用。
    func clearAllSearchFilters() {
        guard currentSearchFilters.hasFacetFilters || trimmedSearchProject != nil else { return }
        isBatchUpdatingSearchFilters = true
        searchDateRange = .all
        searchCustomFrom = nil
        searchCustomTo = nil
        searchSources = []
        searchKinds = []
        searchExcludeSources = []
        searchExcludeKinds = []
        searchProject = nil
        isBatchUpdatingSearchFilters = false
        persistSearchPreferences()
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        guard !trimmedSearchQuery.isEmpty else { return }
        beginSearch()
    }

    /// 保存当前项目 + 日期 / 来源 / 类型（含排除）筛选组合；同名覆盖。
    func saveCurrentSearch(named name: String) {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        savedSearches = SavedSearchStore.upsert(
            savedSearches,
            name: trimmed,
            project: trimmedSearchProject,
            filters: currentSearchFilters
        )
        persistSavedSearches()
    }

    /// 应用一条保存的搜索（一次性批量更新后仅发起一次搜索）。
    func applySavedSearch(_ id: UUID) {
        guard let saved = savedSearches.first(where: { $0.id == id }) else { return }
        isBatchUpdatingSearchFilters = true
        searchProject = saved.project
        searchDateRange = saved.filters.dateRange
        searchCustomFrom = saved.filters.customFrom
        searchCustomTo = saved.filters.customTo
        searchSources = saved.filters.sources
        searchKinds = saved.filters.kinds
        searchExcludeSources = saved.filters.excludeSources
        searchExcludeKinds = saved.filters.excludeKinds
        isBatchUpdatingSearchFilters = false
        persistSearchPreferences()
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        guard !trimmedSearchQuery.isEmpty else { return }
        searchFiltersDidChange()
    }

    func deleteSavedSearch(_ id: UUID) {
        savedSearches = SavedSearchStore.remove(savedSearches, id: id)
        persistSavedSearches()
    }

    /// 回车立即搜索（跳过 300ms 防抖）。
    func submitSearch() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        guard !trimmedSearchQuery.isEmpty else {
            resetSearch(clearQueryState: true)
            return
        }
        beginSearch()
    }

    /// 清空输入：立即回到初始态，不发新请求并终止在跑的搜索进程。
    func clearSearch() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        if searchQuery.isEmpty {
            resetSearch(clearQueryState: true)
        } else {
            // didSet 会取消任务并调用 resetSearch。
            searchQuery = ""
        }
    }

    private func resetSearch(clearQueryState: Bool) {
        searchTimeoutTask?.cancel()
        searchTimeoutTask = nil
        searchGeneration += 1
        searchRunner.terminateAll()
        searchStdout = ""
        searchStderr = ""
        if clearQueryState { searchState = .idle }
    }

    /// 读取全部项目词典（`sift projects list --json`），失败时保留已有列表。
    func refreshProjectDictionary() {
        guard let binary = binaryURL else { return }
        projectDictionaryGeneration += 1
        let generation = projectDictionaryGeneration
        projectDictionaryStdout = ""
        do {
            try projectDictionaryRunner.start(
                binary: binary,
                arguments: SearchCLI.projectListArguments,
                environment: envForChild,
                onStdout: { [weak self] chunk in
                    guard let self, self.projectDictionaryGeneration == generation else { return }
                    self.projectDictionaryStdout += chunk
                },
                onStderr: { _ in },
                onExit: { [weak self] code in
                    self?.finishProjectDictionary(generation: generation, exitCode: code)
                }
            )
        } catch {
            // 词典只是补全辅助；启动失败不影响搜索。
        }
    }

    private func finishProjectDictionary(generation: Int, exitCode: Int32) {
        guard generation == projectDictionaryGeneration, exitCode == 0 else { return }
        let data = Data(projectDictionaryStdout.utf8)
        let loaded = SearchCLI.parseProjectDictionary(data)
        searchProjectDictionary = SearchProjectFilter.merged(searchProjectDictionary, loaded)
    }

    private func beginSearch() {
        let query = trimmedSearchQuery
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        searchTimeoutTask?.cancel()
        searchTimeoutTask = nil
        searchGeneration += 1
        let generation = searchGeneration
        searchRunner.terminateAll()
        searchStdout = ""
        searchStderr = ""
        guard !query.isEmpty else {
            searchState = .idle
            return
        }
        if currentSearchFilters.validationError(calendar: searchCalendar) != nil {
            searchGeneration += 1
            searchRunner.terminateAll()
            if searchState.isLoading { searchState = .idle }
            return
        }
        guard let binary = binaryURL else {
            searchState = .unavailable
            return
        }
        searchState = .loading
        let arguments = SearchCLI.arguments(
            scope: searchScope,
            query: query,
            project: trimmedSearchProject,
            filters: currentSearchFilters,
            today: searchToday(),
            calendar: searchCalendar
        )
        do {
            try searchRunner.start(
                binary: binary,
                arguments: arguments,
                environment: envForChild,
                onStdout: { [weak self] chunk in
                    guard let self, self.searchGeneration == generation else { return }
                    self.searchStdout += chunk
                },
                onStderr: { [weak self] chunk in
                    guard let self, self.searchGeneration == generation else { return }
                    self.searchStderr += chunk
                },
                onExit: { [weak self] code in
                    self?.finishSearch(generation: generation, exitCode: code)
                }
            )
        } catch {
            searchState = .failed(String(localized: "无法启动搜索：\(error.localizedDescription)", bundle: AppLanguage.currentBundle))
            return
        }
        let timeout = max(0.01, searchTimeout)
        searchTimeoutTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.timeoutSearch(generation: generation)
        }
    }

    private func timeoutSearch(generation: Int) {
        guard generation == searchGeneration, searchState.isLoading else { return }
        searchGeneration += 1
        searchTimeoutTask = nil
        searchRunner.terminateAll()
        searchState = .failed(String(localized: "搜索超时，请稍后重试", bundle: AppLanguage.currentBundle))
    }

    private func finishSearch(generation: Int, exitCode: Int32) {
        guard generation == searchGeneration else { return }
        searchTimeoutTask?.cancel()
        searchTimeoutTask = nil
        guard exitCode == 0 else {
            let parseFailure = SearchCLI.isArgumentParseError(
                exitCode: exitCode,
                stderr: searchStderr,
                stdout: searchStdout
            )
            if parseFailure, currentSearchFilters.hasFacetFilters {
                searchState = .failed(
                    String(localized: "当前 sift CLI 不支持日期、来源或类型筛选，请更新 CLI 或清除筛选", bundle: AppLanguage.currentBundle)
                )
                return
            }
            if parseFailure, trimmedSearchProject != nil {
                searchState = .failed(String(localized: "当前 sift CLI 不支持按项目筛选，请更新 CLI 或清除项目筛选", bundle: AppLanguage.currentBundle))
                return
            }
            searchState = .failed(
                SearchCLI.errorMessage(stderr: searchStderr, stdout: searchStdout, exitCode: exitCode)
            )
            return
        }
        guard let data = searchStdout.data(using: .utf8),
              let response = SearchCLI.parseResponse(data) else {
            searchState = .failed(String(localized: "无法解析搜索结果", bundle: AppLanguage.currentBundle))
            return
        }
        let hitProjects = SearchProjectFilter.options(from: response.hits)
        if !hitProjects.isEmpty {
            searchProjectDictionary = SearchProjectFilter.merged(
                searchProjectDictionary, hitProjects
            )
        }
        searchState = .loaded(response)
    }

    func openSearchHit(_ hit: SearchHit) {
        searchOpener(URL(fileURLWithPath: hit.path))
    }

    func revealSearchHit(_ hit: SearchHit) {
        searchRevealer(URL(fileURLWithPath: hit.path))
    }

    /// 隐藏 / 恢复 Dock 图标。隐藏后 app 只在菜单栏常驻，退出走菜单栏的「退出 ChatSift」。
    func setHidesDockIcon(_ hidden: Bool) {
        hidesDockIcon = hidden
        DockIcon.setHidden(hidden, in: defaults)
        DockIcon.apply(hidden: hidden)
    }

    /// 切换界面语言并立即生效，无需重启 App。
    func setAppLanguage(_ language: AppLanguage) {
        guard language != appLanguage else { return }
        AppLanguage.store(language, in: defaults)
        AppLanguage.apply(language)
        appLanguage = language
        if !isRunning {
            reload()
        }
    }

    // MARK: - 图谱服务

    func clearWikiLogs() { wikiLogs.removeAll() }

    private func logWiki(_ text: String, kind: LogEntry.Kind = .output) {
        wikiLogs.append(LogEntry(text: text, kind: kind))
        if wikiLogs.count > 200 { wikiLogs.removeFirst() }
        append(text, kind: kind)
    }

    // 服务可以和体检、模型列表同时运行，避免串入它们的结构化输出。
    private func consumeWiki(_ chunk: String) {
        wikiBuffer += chunk
        while let end = wikiBuffer.firstIndex(of: "\n") {
            let line = String(wikiBuffer[..<end]).trimmingCharacters(in: .whitespacesAndNewlines)
            wikiBuffer.removeSubrange(...end)
            guard !line.isEmpty else { continue }
            logWiki(line)
            // CLI 在端口被占用时可能顺延，只连接它实际报告的本机地址。
            if wikiEndpoint == nil, line.hasPrefix("SiftWiki 图谱：http://127.0.0.1:"),
               let port = Int(line.dropFirst("SiftWiki 图谱：http://127.0.0.1:".count).prefix(while: { $0.isNumber })),
               (1...65535).contains(port) {
                wikiEndpoint = URL(string: "http://127.0.0.1:\(port)/")
            }
        }
    }

    func startWiki() {
        guard let binary = binaryURL else {
            logWiki(String(localized: "找不到 sift 可执行文件，先去「设置」里指定路径。", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        stopWiki()
        clearWikiLogs()
        let session = wikiSession
        wikiState = .starting
        logWiki("$ sift wiki serve --no-open --port \(webPort)", kind: .command)
        let args = ["wiki", "serve", "--no-open", "--port", String(webPort)]
        do {
            try wikiRunner.start(
                binary: binary,
                arguments: args,
                environment: envForChild,
                onOutput: { [weak self] chunk in
                    guard let self, self.wikiSession == session else { return }
                    self.consumeWiki(chunk)
                },
                onExit: { [weak self] code in
                    guard let self, self.wikiSession == session else { return }
                    self.wikiPollTask?.cancel()
                    let statusTitle = ExitStatusPresentation.shortTitle(for: code)
                    self.logWiki(String(localized: "图谱服务已退出：\(statusTitle)", bundle: AppLanguage.currentBundle), kind: code == 0 ? .notice : .failure)
                    self.wikiState = .failed(String(localized: "服务已退出（\(statusTitle)），请查看服务日志。", bundle: AppLanguage.currentBundle))
                }
            )
        } catch {
            wikiState = .failed(error.localizedDescription)
            logWiki(String(localized: "启动图谱失败：\(error.localizedDescription)", bundle: AppLanguage.currentBundle), kind: .failure)
            return
        }
        waitForWiki()
    }

    private func waitForWiki() {
        wikiPollTask = Task { [weak self] in
            for _ in 0..<40 {
                if Task.isCancelled { return }
                if let url = self?.wikiEndpoint, await Self.ping(url) == true {
                    guard let self, !Task.isCancelled, self.wikiState.isBusy else { return }
                    self.wikiState = .running(url)
                    self.logWiki(String(localized: "图谱就绪：\(url.absoluteString)", bundle: AppLanguage.currentBundle), kind: .success)
                    return
                }
                try? await Task.sleep(nanoseconds: 400_000_000)
            }
            guard let self, !Task.isCancelled, self.wikiState.isBusy else { return }
            self.stopWiki()
            self.wikiState = .failed(String(localized: "等待服务超时，请查看服务日志。", bundle: AppLanguage.currentBundle))
        }
    }

    private static func ping(_ url: URL) async -> Bool? {
        var request = URLRequest(url: url)
        request.timeoutInterval = 2
        do {
            let (_, response) = try await URLSession.shared.data(for: request)
            if let http = response as? HTTPURLResponse { return (200..<400).contains(http.statusCode) }
            return false
        } catch {
            return false
        }
    }

    func stopWiki() {
        wikiSession = UUID()
        wikiEndpoint = nil
        wikiBuffer = ""
        wikiPollTask?.cancel()
        wikiPollTask = nil
        if wikiRunner.isRunning {
            wikiRunner.terminateAll()
            logWiki(String(localized: "图谱服务已停止", bundle: AppLanguage.currentBundle), kind: .notice)
        }
        if wikiState != .stopped { wikiState = .stopped }
    }

    func openWikiInBrowser() {
        guard let url = wikiState.url else { return }
        NSWorkspace.shared.open(url)
    }

    /// 取消搜索防抖 / 超时任务并终止搜索子进程（退出 App 与测试共用）。
    func cancelSearchWork() {
        searchDebounceTask?.cancel()
        searchDebounceTask = nil
        searchTimeoutTask?.cancel()
        searchTimeoutTask = nil
        searchGeneration += 1
        searchRunner.terminateAll()
    }

    func quit() {
        cancelSearchWork()
        cancelIngestPreview()
        cancelWikiLint()
        runner.terminateAll()
        wikiRunner.terminateAll()
        cliRunner.terminateAll()
        projectDictionaryRunner.terminateAll()
        NSApplication.shared.terminate(nil)
    }
}
