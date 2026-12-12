import SwiftUI

struct SummarizeView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Card(title: "立即总结", systemImage: "wand.and.stars") {
                VStack(alignment: .leading, spacing: 12) {
                    HStack(spacing: 16) {
                        Picker("来源", selection: $model.summarizeSource) {
                            ForEach(AgentSource.allCases) { source in
                                Text(source.title).tag(source)
                            }
                        }
                        .pickerStyle(.segmented)
                        .frame(maxWidth: 420)
                    }
                    HStack(spacing: 16) {
                        DatePicker(
                            "日期",
                            selection: $model.summarizeDate,
                            displayedComponents: .date
                        )
                        .frame(maxWidth: 220)
                        TextField("模型（可选，例如 sonnet / gpt-5.6-sol）", text: $model.summarizeModel)
                            .textFieldStyle(.roundedBorder)
                            .frame(maxWidth: 300)
                    }
                    Text("等价命令：sift summarize --source \(model.summarizeSource.rawValue) --date \(SiftDate.day(for: model.summarizeDate))")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                    HStack(spacing: 8) {
                        Button {
                            model.summarize(date: model.summarizeDate, source: model.summarizeSource)
                        } label: {
                            Label("开始总结", systemImage: "play.fill")
                        }
                        .keyboardShortcut(.return, modifiers: .command)
                        .disabled(model.isRunning || model.binaryURL == nil)
                        Button {
                            model.cancel()
                        } label: {
                            Label("中断", systemImage: "stop.fill")
                        }
                        .disabled(!model.isRunning)
                        Spacer()
                        if let exit = model.lastExit, !model.isRunning {
                            Label(exit == 0 ? "上次成功" : "上次退出码 \(exit)",
                                  systemImage: exit == 0 ? "checkmark.circle" : "xmark.circle")
                                .font(.caption)
                                .foregroundStyle(exit == 0 ? .green : .red)
                        }
                    }
                    .controlSize(.regular)
                }
            }

            LogConsole(minHeight: 260)

            Text("提示：总结会调用对应 agent 自身完成，记得它已登录且能正常对话；输出写到 raw/sessions/<日期>/<来源>.md。")
                .font(.caption)
                .foregroundStyle(.tertiary)
        }
        .padding(20)
        .frame(maxWidth: 900, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}
