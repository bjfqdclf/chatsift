import SwiftUI

/// 模型用量视图：时间范围切换、汇总、按操作 / 模型 / 日期拆分与最近调用。
struct ModelUsageView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var store: ModelUsageStore
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            toolbar
            filterControls
            content
        }
        .onAppear { model.reloadModelUsageIfNeeded() }
        .onChange(of: store.days) { _, _ in model.loadModelUsage() }
        .onChange(of: store.operation) { _, _ in model.loadModelUsage() }
        .onChange(of: store.model) { _, _ in model.loadModelUsage() }
    }

    private var toolbar: some View {
        HStack(spacing: DS.Space.sm) {
            Text("模型用量")
                .font(DS.Typo.sectionTitle)
            Text("只读查看本机模型调用与 token 消耗，不调用模型")
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Spacer(minLength: DS.Space.sm)
            ForEach(ModelUsageCLI.dayOptions, id: \.self) { days in
                Button {
                    store.days = days
                } label: {
                    Text(ModelUsageCLI.dayLabel(days))
                        .font(DS.Typo.caption)
                        .monospacedDigit()
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(
                            store.days == days ? Color.accentColor.opacity(0.14) : Color.primary.opacity(0.04),
                            in: Capsule()
                        )
                        .overlay {
                            Capsule().strokeBorder(
                                store.days == days ? Color.accentColor.opacity(0.3) : Color.primary.opacity(0.06)
                            )
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("时间范围：\(ModelUsageCLI.windowTitle(days: days))")
                .accessibilityAddTraits(store.days == days ? .isSelected : [])
                .help("切换到\(ModelUsageCLI.windowTitle(days: days))")
            }
            refreshButton
        }
    }

    private var filterControls: some View {
        HStack(spacing: DS.Space.sm) {
            Menu {
                Button("全部操作") { store.operation = nil }
                Divider()
                ForEach(store.operationOptions, id: \.self) { option in
                    Button {
                        store.operation = option
                    } label: {
                        if store.operation == option {
                            Label(option, systemImage: "checkmark")
                        } else {
                            Text(option)
                        }
                    }
                }
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "funnel")
                        .font(.system(size: 10.5, weight: .medium))
                    Text(store.operation ?? String(localized: "全部操作", bundle: AppLanguage.currentBundle))
                        .lineLimit(1)
                }
                .font(DS.Typo.caption)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .disabled(store.operationOptions.isEmpty && store.operation == nil)
            .help("按操作筛选用量")
            .accessibilityLabel("按操作筛选，当前：\(store.operation ?? String(localized: "全部操作", bundle: AppLanguage.currentBundle))")

            Menu {
                Button("全部模型") { store.model = nil }
                Divider()
                ForEach(store.modelOptions, id: \.self) { option in
                    Button {
                        store.model = option
                    } label: {
                        if store.model == option {
                            Label(option, systemImage: "checkmark")
                        } else {
                            Text(option)
                        }
                    }
                }
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: "cpu")
                        .font(.system(size: 10.5, weight: .medium))
                    Text(store.model ?? String(localized: "全部模型", bundle: AppLanguage.currentBundle))
                        .lineLimit(1)
                }
                .font(DS.Typo.caption)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .disabled(store.modelOptions.isEmpty && store.model == nil)
            .help("按模型筛选用量")
            .accessibilityLabel("按模型筛选，当前：\(store.model ?? String(localized: "全部模型", bundle: AppLanguage.currentBundle))")

            if store.operation != nil || store.model != nil {
                Button("清除筛选") {
                    store.operation = nil
                    store.model = nil
                }
                .buttonStyle(.pressable)
            }
        }
    }

    @ViewBuilder
    private var refreshButton: some View {
        if store.state.isLoading {
            ProgressView().controlSize(.small)
            Button("取消") { model.cancelModelUsage() }
                .buttonStyle(.pressable)
        } else {
            Button {
                model.refreshModelUsage()
            } label: {
                Label("刷新", systemImage: "arrow.clockwise")
            }
            .buttonStyle(.pressable)
            .disabled(model.binaryURL == nil)
            .help(model.binaryURL == nil ? "先在设置中指定 sift 路径" : "重新读取本地用量账本")
        }
    }

    @ViewBuilder
    private var content: some View {
        switch store.state {
        case .idle:
            EmptyState(title: String(localized: "尚未加载用量", bundle: AppLanguage.currentBundle), detail: String(localized: "点击刷新读取 outputs/usage/ 下的本地账本。", bundle: AppLanguage.currentBundle))
                .cardSurface()
        case .loading:
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                ProgressView().controlSize(.small)
                Text("正在读取本地用量账本…")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .cardSurface()
        case let .failed(message):
            VStack(alignment: .leading, spacing: DS.Space.sm) {
                Label(message, systemImage: "exclamationmark.triangle")
                    .font(DS.Typo.body)
                    .foregroundStyle(DS.StatusColor.warn)
                    .textSelection(.enabled)
                Button("重试") { model.refreshModelUsage() }
                    .buttonStyle(.pressableProminent)
                    .disabled(model.binaryURL == nil)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .cardSurface()
        case let .loaded(response):
            loaded(response)
                .animation(DS.Motion.state(reduceMotion), value: response.records.count)
        }
    }

    @ViewBuilder
    private func loaded(_ response: ModelUsageResponse) -> some View {
        let totals = response.totals
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            HStack(spacing: DS.Space.md) {
                summaryTile(
                    title: String(localized: "调用次数", bundle: AppLanguage.currentBundle),
                    value: "\(totals.calls)",
                    detail: ModelUsageCLI.callSummary(totals),
                    symbol: "bolt.horizontal.circle"
                )
                summaryTile(
                    title: String(localized: "总 Token", bundle: AppLanguage.currentBundle),
                    value: ModelUsageCLI.tokenText(totals.totalTokens),
                    detail: ModelUsageCLI.tokenBreakdown(totals),
                    symbol: "number.circle"
                )
                summaryTile(
                    title: String(localized: "失败 / 未知", bundle: AppLanguage.currentBundle),
                    value: "\(totals.error) / \(totals.unavailable)",
                    detail: totals.calls == 0 ? String(localized: "暂无调用", bundle: AppLanguage.currentBundle) : String(localized: "窗口：\(ModelUsageCLI.windowTitle(days: response.days))", bundle: AppLanguage.currentBundle),
                    symbol: "exclamationmark.circle"
                )
            }

            if response.records.isEmpty {
                EmptyState(
                    title: String(localized: "还没有模型调用记录", bundle: AppLanguage.currentBundle),
                    detail: String(localized: "运行总结、合并、编译或摄入后，这里会出现用量与 token 消耗。", bundle: AppLanguage.currentBundle)
                )
                .cardSurface()
            } else {
                breakdownSection(title: String(localized: "按操作", bundle: AppLanguage.currentBundle), symbol: "square.stack.3d.up", rows: response.byOperation)
                breakdownSection(title: String(localized: "按模型", bundle: AppLanguage.currentBundle), symbol: "cpu", rows: response.byModel)
                dailySection(response.byDate)
                recordsSection(response.records)
            }
        }
    }

    private func summaryTile(title: String, value: String, detail: String, symbol: String) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            Label(title, systemImage: symbol)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Text(value)
                .font(DS.Typo.display(21))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.7)
            Text(detail)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardSurface(padding: DS.Space.md)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(title)，\(value)，\(detail)")
    }

    private func breakdownSection(title: String, symbol: String, rows: [ModelUsageBreakdownRow]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(title, symbol: symbol)
            if rows.isEmpty {
                EmptyState(title: String(localized: "暂无数据", bundle: AppLanguage.currentBundle))
                    .cardSurface()
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        HStack(spacing: DS.Space.md) {
                            Text(row.title)
                                .font(DS.Typo.rowTitle)
                                .lineLimit(1)
                                .frame(minWidth: 110, alignment: .leading)
                            Text(ModelUsageCLI.callSummary(row.bucket))
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                            Spacer(minLength: DS.Space.sm)
                            VStack(alignment: .trailing, spacing: 1) {
                                Text(ModelUsageCLI.tokensText(row.bucket.totalTokens))
                                    .font(DS.Typo.body)
                                    .monospacedDigit()
                                Text(ModelUsageCLI.tokenBreakdown(row.bucket))
                                    .font(DS.Typo.caption)
                                    .foregroundStyle(.tertiary)
                                    .monospacedDigit()
                            }
                        }
                        .padding(.horizontal, DS.Space.sm)
                        .padding(.vertical, DS.Space.sm)
                        if index < rows.count - 1 {
                            Divider().padding(.leading, DS.Space.sm).opacity(0.5)
                        }
                    }
                }
                .cardSurface(padding: DS.Space.sm)
            }
        }
    }

    private func dailySection(_ rows: [ModelUsageBreakdownRow]) -> some View {
        let maxTotal = max(1, rows.map(\.bucket.totalTokens).max() ?? 1)
        return VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(String(localized: "按日", bundle: AppLanguage.currentBundle), symbol: "calendar")
            if rows.isEmpty {
                EmptyState(title: String(localized: "暂无按日数据", bundle: AppLanguage.currentBundle))
                    .cardSurface()
            } else {
                VStack(spacing: 6) {
                    ForEach(rows) { row in
                        HStack(spacing: DS.Space.sm) {
                            Text(row.title)
                                .font(DS.Typo.mono)
                                .foregroundStyle(.secondary)
                                .frame(width: 82, alignment: .leading)
                                .monospacedDigit()
                            GeometryReader { proxy in
                                let ratio = CGFloat(row.bucket.totalTokens) / CGFloat(maxTotal)
                                ZStack(alignment: .leading) {
                                    Capsule().fill(Color.primary.opacity(0.06))
                                    Capsule()
                                        .fill(Color.accentColor.opacity(row.bucket.error > 0 ? 0.45 : 0.75))
                                        .frame(width: max(2, proxy.size.width * ratio))
                                }
                            }
                            .frame(height: 8)
                            Text("\(row.bucket.calls) 次 · \(ModelUsageCLI.tokenText(row.bucket.totalTokens))")
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                                .frame(width: 132, alignment: .trailing)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel("\(row.title)，\(row.bucket.calls) 次调用，\(ModelUsageCLI.tokenText(row.bucket.totalTokens)) tokens")
                    }
                }
                .cardSurface(padding: DS.Space.md)
            }
        }
    }

    private func recordsSection(_ records: [ModelUsageRecord]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            CardHeader(String(localized: "最近调用", bundle: AppLanguage.currentBundle), symbol: "list.bullet.rectangle", trailing: AnyView(
                Text("显示最近 \(records.count) 条")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .monospacedDigit()
            ))
            VStack(spacing: 0) {
                ForEach(Array(records.enumerated()), id: \.element.id) { index, record in
                    recordRow(record)
                    if index < records.count - 1 {
                        Divider().padding(.leading, DS.Space.sm).opacity(0.4)
                    }
                }
            }
            .cardSurface(padding: DS.Space.sm)
        }
    }

    private func recordRow(_ record: ModelUsageRecord) -> some View {
        let status = ModelUsageStatus(raw: record.status)
        let tone: StatusTone = switch status {
        case .ok: .ok
        case .error: .fail
        case .unavailable: .warn
        case .unknown: .neutral
        }
        return HStack(alignment: .top, spacing: DS.Space.sm) {
            StatusDot(color: tone.color, size: 6)
                .frame(width: 12)
                .padding(.top, 4)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: DS.Space.sm) {
                    Text(record.operation)
                        .font(DS.Typo.rowTitle)
                    Text(record.model.isEmpty ? String(localized: "（未记录）", bundle: AppLanguage.currentBundle) : record.model)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    StatusPill(text: status.title, tone: tone)
                }
                HStack(spacing: DS.Space.sm) {
                    Text(ModelUsageCLI.timestampDisplay(record.timestamp))
                        .monospacedDigit()
                    Text(ModelUsageCLI.tokensText(record.totalTokens))
                        .monospacedDigit()
                    if let duration = record.durationMs {
                        Text(ModelUsageCLI.durationText(duration))
                            .monospacedDigit()
                    }
                }
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
            }
            Spacer(minLength: DS.Space.sm)
            if record.promptTokens != nil || record.completionTokens != nil {
                Text("输入 \(ModelUsageCLI.tokenText(record.promptTokens)) / 输出 \(ModelUsageCLI.tokenText(record.completionTokens))")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
                    .multilineTextAlignment(.trailing)
            }
        }
        .padding(.horizontal, DS.Space.sm)
        .padding(.vertical, DS.Space.sm)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(
            "\(ModelUsageCLI.timestampDisplay(record.timestamp))，\(record.operation)，\(record.model.isEmpty ? String(localized: "模型未记录", bundle: AppLanguage.currentBundle) : record.model)，\(status.title)，\(ModelUsageCLI.tokensText(record.totalTokens))"
        )
    }
}
