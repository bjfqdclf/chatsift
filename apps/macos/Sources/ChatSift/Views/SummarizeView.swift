import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
            CardHeader("选一个来源，让 agent 自己写完", symbol: "wand.and.stars")

            VStack(alignment: .leading, spacing: DS.Space.lg) {
                field("来源") {
                    Picker("", selection: $model.summarizeSource) {
                        ForEach(AgentSource.allCases) { source in
                            Text(source.title).tag(source)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(maxWidth: 420)
                }

                field("日期") {
                    HStack(spacing: DS.Space.md) {
                        DatePicker("", selection: $model.summarizeDate, displayedComponents: .date)
                            .labelsHidden()
                            .frame(width: 130)
                        Text(SiftDate.day(for: model.summarizeDate))
                            .font(DS.Typo.mono)
                            .foregroundStyle(.tertiary)
                            .monospacedDigit()
                    }
                }

                field("模型") {
                    TextField("留空用 agent 默认，例如 sonnet / gpt-5.6-sol", text: $model.summarizeModel)
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 340)
                }

                Divider().opacity(0.4)

                HStack(spacing: DS.Space.sm) {
                    Button {
                        model.summarize(date: model.summarizeDate, source: model.summarizeSource)
                    } label: {
                        Label("开始总结", systemImage: "play.fill")
                    }
                    .buttonStyle(.pressableProminent)
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(model.isRunning || model.binaryURL == nil)

                    Button {
                        model.cancel()
                    } label: {
                        Label("中断", systemImage: "stop.fill")
                    }
                    .buttonStyle(.pressable)
                    .disabled(!model.isRunning)

                    Spacer(minLength: DS.Space.sm)

                    if !model.isRunning, let exit = model.lastExit {
                        HStack(spacing: DS.Space.xs) {
                            StatusDot(color: exit == 0 ? DS.StatusColor.ok : DS.StatusColor.fail, size: 6)
                            Text(exit == 0 ? "上次成功" : "上次退出码 \(exit)")
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                        }
                        .transition(.opacity)
                        .animation(DS.Motion.state(reduceMotion), value: exit)
                    }
                }
            }
            .cardSurface(padding: DS.Space.lg)

            VStack(alignment: .leading, spacing: DS.Space.xs) {
                Text("sift summarize --source \(model.summarizeSource.rawValue) --date \(SiftDate.day(for: model.summarizeDate))")
                    .font(DS.Typo.mono)
                    .foregroundStyle(.tertiary)
                    .textSelection(.enabled)
                HStack(spacing: DS.Space.xs) {
                    Text("写入")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.tertiary)
                    Text(targetPath)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.tertiary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Button("活动页看日志") { model.section = .activity }
                        .buttonStyle(.pressable)
                }
            }

            LogConsole(minHeight: 260)

            Text("总结由该 agent 自己完成，需要它已登录；结果写入 raw/sessions/<日期>/<来源>.md，重复总结会覆盖原笔记。")
                .font(DS.Typo.caption)
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, DS.Space.xl)
        .padding(.vertical, DS.Space.xl)
        .frame(maxWidth: 780, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private var targetPath: String {
        guard let daily = model.snapshot.dailyRoot else { return "raw/sessions/<日期>/<来源>.md" }
        return daily
            .appendingPathComponent(SiftDate.day(for: model.summarizeDate))
            .appendingPathComponent(model.summarizeSource.rawValue + ".md")
            .path
    }

    private func field<Content: View>(_ label: String, @ViewBuilder content: () -> Content) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: DS.Space.md) {
            Text(label)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
                .frame(width: 44, alignment: .leading)
            content()
            Spacer(minLength: 0)
        }
    }
}
