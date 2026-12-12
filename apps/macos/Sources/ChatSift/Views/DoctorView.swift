import SwiftUI

struct DoctorView: View {
    @EnvironmentObject private var model: AppModel
    @State private var showRaw = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            header
            results
            rawToggle
            if showRaw {
                LogConsole(minHeight: 240)
            }
            actions
        }
        .padding(.horizontal, DS.Space.xl)
        .padding(.vertical, DS.Space.xl)
        .frame(maxWidth: 820, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private var header: some View {
        HStack(alignment: .firstTextBaseline) {
            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("体检")
                    .font(DS.Typo.display(20))
                    .tracking(-0.4)
                Text("只读检查库路径、agent、hook、skill 与模型接口，不改任何配置。")
                    .font(DS.Typo.body)
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: DS.Space.lg)
            if model.isRunning {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.small)
                    Text("检查中")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                    Button {
                        model.cancel()
                    } label: {
                        Label("中断", systemImage: "stop.fill")
                    }
                    .buttonStyle(.pressable)
                    .disabled(model.isCancelling)
                }
            } else {
                Button {
                    model.doctor()
                } label: {
                    Label("开始体检", systemImage: "play.fill")
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.binaryURL == nil)
            }
        }
    }

    private var results: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            if !model.doctorChecks.isEmpty {
                HStack(spacing: DS.Space.md) {
                    SummaryChip(count: model.doctorChecks.filter { $0.level == .ok }.count, level: .ok, label: "通过")
                    SummaryChip(count: model.doctorChecks.filter { $0.level == .warn }.count, level: .warn, label: "提醒")
                    SummaryChip(count: model.doctorChecks.filter { $0.level == .fail }.count, level: .fail, label: "失败")
                    Spacer(minLength: 0)
                }
            }

            if model.doctorChecks.isEmpty {
                EmptyState(
                    title: model.isRunning ? "正在读取检查项…" : "还没有体检结果",
                    detail: "点右上角「开始体检」，结果会按通过 / 提醒 / 失败分组显示。"
                )
                .cardSurface()
            } else {
                VStack(spacing: 0) {
                    ForEach(model.doctorChecks) { check in
                        HStack(alignment: .firstTextBaseline, spacing: DS.Space.md) {
                            StatusDot(color: color(check.level), size: 6)
                                .frame(width: 12)
                                .padding(.top, 5)
                            VStack(alignment: .leading, spacing: DS.Space.xxs) {
                                Text(check.title)
                                    .font(DS.Typo.rowTitle)
                                if !check.detail.isEmpty {
                                    Text(check.detail)
                                        .font(DS.Typo.caption)
                                        .foregroundStyle(.secondary)
                                        .textSelection(.enabled)
                                }
                            }
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, DS.Space.md)
                        .padding(.vertical, DS.Space.sm)
                        if check.id != model.doctorChecks.last?.id {
                            Divider().padding(.leading, 34).opacity(0.35)
                        }
                    }
                }
                .cardSurface(padding: DS.Space.sm)
            }
        }
    }

    private var rawToggle: some View {
        HStack(spacing: DS.Space.sm) {
            Toggle("显示原始输出", isOn: $showRaw)
                .toggleStyle(.checkbox)
                .font(DS.Typo.caption)
            Spacer(minLength: 0)
            if !model.logs.isEmpty {
                Text("\(model.logs.count) 行")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
                    .monospacedDigit()
            }
        }
    }

    private var actions: some View {
        HStack(spacing: DS.Space.sm) {
            Text("需要修的时候")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
            Button("一键配置") { model.run("一键配置", arguments: ["setup"]) }
                .buttonStyle(.pressable)
            Button("只修 hook") { model.run("修复 hook", arguments: ["setup-hooks"]) }
                .buttonStyle(.pressable)
            Button("只修 skill") { model.run("修复 skill", arguments: ["setup-skills"]) }
                .buttonStyle(.pressable)
            Divider().frame(height: 14)
            Button("Wiki 体检") { model.wikiLint() }
                .buttonStyle(.pressable)
            Spacer(minLength: 0)
        }
        .disabled(model.isRunning || model.binaryURL == nil)
    }

    private func color(_ level: DoctorCheck.Level) -> Color {
        switch level {
        case .ok: DS.StatusColor.ok
        case .warn: DS.StatusColor.warn
        case .fail: DS.StatusColor.fail
        }
    }
}

private struct SummaryChip: View {
    let count: Int
    let level: DoctorCheck.Level
    let label: String

    var body: some View {
        HStack(spacing: DS.Space.xs) {
            StatusDot(color: color, size: 6)
            Text("\(count)")
                .font(.system(size: 12, weight: .semibold))
                .monospacedDigit()
            Text(label)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, DS.Space.sm)
        .padding(.vertical, 3)
        .background {
            Capsule().fill(Color.primary.opacity(0.05))
        }
    }

    private var color: Color {
        switch level {
        case .ok: DS.StatusColor.ok
        case .warn: DS.StatusColor.warn
        case .fail: DS.StatusColor.fail
        }
    }
}
