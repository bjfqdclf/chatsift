import SwiftUI

struct DoctorView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.lg) {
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
                Button {
                    model.doctor()
                } label: {
                    Label("开始体检", systemImage: "play.fill")
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.isRunning || model.binaryURL == nil)
            }

            LogConsole(minHeight: 320)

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
                Spacer(minLength: 0)
            }
            .disabled(model.isRunning || model.binaryURL == nil)
        }
        .padding(.horizontal, DS.Space.xl)
        .padding(.vertical, DS.Space.xl)
        .frame(maxWidth: 820, alignment: .leading)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }
}
