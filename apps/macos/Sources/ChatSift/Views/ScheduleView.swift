import SwiftUI

/// 顶部独立页：配置每天定时跑总结流水线（当天 / 前一天），到点由 launchd / cron 调 `sift schedule run`。
struct ScheduleView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: DS.Space.lg) {
                Text("按设定时间自动运行总结、汇总与编译 Wiki；写入和系统调度都交给 `sift schedule`，到点执行 `sift schedule run`。")
                    .font(DS.Typo.caption).foregroundStyle(.secondary)
                ScheduleCard()
                if model.binaryURL == nil {
                    HStack {
                        Label("未找到 sift，请先安装 CLI，或手动选择可执行文件。", systemImage: "exclamationmark.triangle")
                        Spacer()
                        Button { model.section = .cli } label: {
                            Label("去安装", systemImage: "arrow.down.circle")
                        }
                        .buttonStyle(.pressableProminent)
                    }
                    .cardSurface()
                }
            }
            .padding(DS.Space.xl)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// 定时任务配置卡片：独立页和设置页共用同一份逻辑与文案，避免两处入口行为漂移。
struct ScheduleCard: View {
    @EnvironmentObject private var model: AppModel
    @State private var scheduleTime = "23:30"
    @State private var scheduleTarget = ScheduleCLI.today
    @State private var scheduleSources: Set<AgentSource> = []
    @State private var schedulePipeline = true
    @State private var scheduleLoaded = false

    private var unavailable: Bool { model.isRunning || model.binaryURL == nil }

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            HStack(spacing: DS.Space.sm) {
                CardHeader("定时任务", symbol: "clock")
                StatusDot(color: scheduleColor)
                Text(scheduleStatusText)
                    .font(DS.Typo.caption).foregroundStyle(.secondary).fixedSize()
                Spacer()
            }
            if let error = model.scheduleState.error {
                Text(error).font(DS.Typo.caption).foregroundStyle(DS.StatusColor.fail)
                    .textSelection(.enabled)
            }
            row("执行时间") {
                TextField("23:30", text: $scheduleTime)
                    .frame(width: 70).monospacedDigit()
                    .accessibilityLabel("定时任务执行时间")
                Text("每天 HH:MM（Asia/Shanghai）")
                    .font(DS.Typo.caption).foregroundStyle(.secondary)
                if !scheduleTimeValid {
                    Text("格式应为 00:00–23:59").font(DS.Typo.caption).foregroundStyle(DS.StatusColor.fail)
                }
            }
            row("总结日期") {
                Picker("", selection: $scheduleTarget) {
                    Text("当天（总结今天）").tag(ScheduleCLI.today)
                    Text("当天执行时间总结前一天").tag(ScheduleCLI.yesterday)
                }
                .pickerStyle(.segmented).labelsHidden()
                .accessibilityLabel("定时任务总结日期")
            }
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                HStack {
                    Text("总结来源").font(DS.Typo.rowTitle).frame(width: 82, alignment: .leading)
                    Text("到点依次总结所选来源，空来源自动跳过")
                        .font(DS.Typo.caption).foregroundStyle(.secondary)
                }
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 145), spacing: DS.Space.sm)], spacing: DS.Space.sm) {
                    ForEach(AgentSource.allCases) { source in
                        SourceChip(source: source, selected: scheduleSources.contains(source)) {
                            toggleScheduleSource(source)
                        }
                        .disabled(scheduleSources == [source])
                        .help(scheduleSources == [source] ? "先选其他来源，再取消这一项" : source.title)
                    }
                }
            }
            HStack(spacing: DS.Space.md) {
                Toggle("总结后汇总并编译 Wiki", isOn: $schedulePipeline)
                    .font(DS.Typo.caption)
                    .toggleStyle(.checkbox)
                Spacer()
                if model.scheduleState.configured {
                    Button("停用") { model.disableSchedule() }
                        .buttonStyle(.pressable)
                        .disabled(unavailable)
                        .help("移除系统定时调度，保留当前配置")
                    Button("移除", role: .destructive) { model.removeSchedule() }
                        .buttonStyle(.pressable)
                        .disabled(unavailable)
                        .help("删除系统调度和定时任务配置")
                }
                Button(model.scheduleState.configured ? "保存定时任务" : "启用定时任务") {
                    model.saveSchedule(
                        time: scheduleTime,
                        target: scheduleTarget,
                        sources: scheduleSources,
                        pipeline: schedulePipeline
                    )
                }
                .buttonStyle(.pressableProminent)
                .disabled(unavailable || scheduleSources.isEmpty || !scheduleTimeValid)
            }
            if let next = model.scheduleState.nextRun, model.scheduleState.isActive {
                Text("下次执行：\(nextDisplay(next)) → 总结 \(model.scheduleState.nextTarget ?? "—")")
                    .font(DS.Typo.caption).foregroundStyle(.secondary).textSelection(.enabled)
            }
            if !model.scheduleState.logPath.isEmpty {
                Text("日志：\(model.scheduleState.logPath)")
                    .font(DS.Typo.mono).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                    .help(model.scheduleState.logPath)
            }
        }
        .cardSurface()
        .task {
            if !scheduleLoaded { scheduleSources = model.defaultSources }
            model.refreshSchedule()
        }
        .onChange(of: model.scheduleState) { _, state in
            syncSchedule(from: state)
        }
        .onAppear {
            // 设置页里与「常用设置」并排时也能先填好默认来源，避免来源区空着。
            if !scheduleLoaded { scheduleSources = model.defaultSources }
        }
    }

    private var scheduleTimeValid: Bool {
        ScheduleCLI.normalizeTime(scheduleTime) != nil
    }

    private var scheduleColor: Color {
        let state = model.scheduleState
        if state.error != nil { return DS.StatusColor.fail }
        if state.isActive { return DS.StatusColor.ok }
        if state.configured && state.enabled { return DS.StatusColor.warn }
        return DS.StatusColor.idle
    }

    private var scheduleStatusText: String {
        let state = model.scheduleState
        if state.error != nil { return "读取失败" }
        if !state.configured { return "未配置" }
        if state.isActive { return "已启用" }
        if state.enabled { return "已配置，但系统调度未安装" }
        return "已停用"
    }

    private func row<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        HStack(spacing: DS.Space.md) {
            Text(title).font(DS.Typo.rowTitle).frame(width: 82, alignment: .leading)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func nextDisplay(_ iso: String) -> String {
        String(iso.replacingOccurrences(of: "T", with: " ").prefix(16))
    }

    private func toggleScheduleSource(_ source: AgentSource) {
        if scheduleSources.contains(source) {
            scheduleSources.remove(source)
        } else {
            scheduleSources.insert(source)
        }
    }

    private func syncSchedule(from state: ScheduleState) {
        if state.configured {
            if let time = ScheduleCLI.normalizeTime(state.time) { scheduleTime = time }
            scheduleTarget = state.target == ScheduleCLI.yesterday ? ScheduleCLI.yesterday : ScheduleCLI.today
            if !state.sources.isEmpty { scheduleSources = Set(state.sources) }
            schedulePipeline = state.pipeline
        } else if !scheduleLoaded || scheduleSources.isEmpty {
            scheduleSources = model.defaultSources
        }
        scheduleLoaded = true
    }
}
