import SwiftUI

struct DoctorView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Card(title: "体检", systemImage: "stethoscope") {
                VStack(alignment: .leading, spacing: 10) {
                    Text("只读检查库路径、agent、hook、skill 与模型接口，给出修复入口，不改任何配置。")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                    HStack(spacing: 8) {
                        Button {
                            model.doctor()
                        } label: {
                            Label("开始体检", systemImage: "play.fill")
                        }
                        .disabled(model.isRunning || model.binaryURL == nil)
                        Button {
                            model.section = .settings
                        } label: {
                            Label("设置", systemImage: "gearshape")
                        }
                        Spacer()
                        if let exit = model.lastExit, !model.isRunning {
                            Text(exit == 0 ? "全部通过" : "有问题（exit \(exit)）")
                                .font(.caption)
                                .foregroundStyle(exit == 0 ? .green : .orange)
                        }
                    }
                    .controlSize(.small)
                }
            }

            LogConsole(minHeight: 300)

            HStack(spacing: 8) {
                Text("需要修的时候：")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Button("一键配置 sift setup") {
                    model.run("一键配置", arguments: ["setup"])
                }
                .controlSize(.small)
                .disabled(model.isRunning || model.binaryURL == nil)
                Button("只修 hook") {
                    model.run("修复 hook", arguments: ["setup-hooks"])
                }
                .controlSize(.small)
                .disabled(model.isRunning || model.binaryURL == nil)
                Button("只修 skill") {
                    model.run("修复 skill", arguments: ["setup-skills"])
                }
                .controlSize(.small)
                .disabled(model.isRunning || model.binaryURL == nil)
                Spacer()
            }
        }
        .padding(20)
        .frame(maxWidth: 900, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}
