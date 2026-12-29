import SwiftUI

/// 设置页 / 指引 / 集成页共用的 MCP 路径警告条与确认框。
///
/// 只负责展示和发起「确认同步」；真正的写盘仍由 AppModel 调 `sift mcp install --agent` 完成。
struct MCPSyncBanner: View {
    @EnvironmentObject private var model: AppModel
    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            if let check = model.mcpPathCheck {
                if check.cannotCompare {
                    infoRow("当前环境未提供库路径（SIFT_HOME / SIFT_VAULT），无法比对 MCP 路径。")
                }
                if model.mcpPathSyncPending {
                    warningBar(check)
                }
                if !check.unreadableAgents.isEmpty {
                    unreadableBar(check.unreadableAgents)
                }
            }
            if let failure = model.mcpPathSyncFailure {
                failureBar(failure)
            }
            if model.mcpPathCheckUnsupported {
                degradedBar(
                    String(localized: "当前 sift 不支持 MCP 路径检查，请升级 CLI 或运行 sift mcp install", bundle: AppLanguage.currentBundle)
                )
            } else if let error = model.mcpPathCheckError {
                degradedBar(String(localized: "无法检查 MCP 路径：\(error)", bundle: AppLanguage.currentBundle))
            }
            if model.mcpPathCheckLoading && model.mcpPathCheck == nil
                && model.mcpPathCheckError == nil && !model.mcpPathCheckUnsupported {
                HStack(spacing: DS.Space.sm) {
                    ProgressView().controlSize(.small)
                    Text("正在检查各 Agent 的 MCP 路径…")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .sheet(isPresented: Binding(
            get: { model.mcpPathSyncConfirmation != nil },
            set: { if !$0 { model.cancelMCPSync() } }
        )) {
            MCPSyncConfirmationSheet()
                .environmentObject(model)
        }
    }

    private func warningBar(_ check: McpPathCheck) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(DS.StatusColor.warn)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("MCP 仍指向旧库：\(check.affectedLabels)")
                        .font(DS.Typo.rowTitle)
                    Text("换库后需要重新注册 chatsift-wiki，Agent 才会读到新路径；写前会备份到 .codex-backups/。")
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: DS.Space.sm)
            }
            if expanded {
                VStack(alignment: .leading, spacing: DS.Space.xs) {
                    ForEach(check.syncTargets) { status in
                        VStack(alignment: .leading, spacing: 1) {
                            Text(status.label).font(DS.Typo.rowTitle)
                            Text(status.path)
                                .font(DS.Typo.mono)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                            Text(status.pathChangeDescription)
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(.vertical, 2)
                    }
                }
                .padding(DS.Space.sm)
                .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.control))
            }
            HStack(spacing: DS.Space.sm) {
                Button(expanded ? "收起详情" : "查看详情") {
                    expanded.toggle()
                }
                .buttonStyle(.pressable)
                Button("立即同步") {
                    model.requestMCPSync()
                }
                .buttonStyle(.pressableProminent)
                .disabled(model.isRunning)
                Button("稍后处理") {
                    expanded = false
                    model.deferMCPSync()
                }
                .buttonStyle(.pressable)
                Spacer(minLength: 0)
            }
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.1), in: RoundedRectangle(cornerRadius: DS.Radius.card))
        .overlay {
            RoundedRectangle(cornerRadius: DS.Radius.card)
                .strokeBorder(DS.StatusColor.warn.opacity(0.28))
        }
    }

    private func unreadableBar(_ agents: [McpPathAgentStatus]) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.xs) {
            HStack(spacing: DS.Space.sm) {
                Image(systemName: "doc.badge.ellipsis")
                    .foregroundStyle(DS.StatusColor.fail)
                    .accessibilityHidden(true)
                Text("部分 Agent 的 MCP 配置无法读取，请打开配置修复：\(agents.map(\.label).joined(separator: "、"))")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
            }
            ForEach(agents) { status in
                HStack(spacing: DS.Space.sm) {
                    Text(status.label).font(DS.Typo.caption)
                    Text(status.path)
                        .font(DS.Typo.mono)
                        .foregroundStyle(.tertiary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer(minLength: DS.Space.sm)
                    Button("打开配置") {
                        model.openPath(URL(fileURLWithPath: status.path))
                    }
                    .buttonStyle(.pressable)
                }
                if let error = status.error {
                    Text(error)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.fail.opacity(0.08), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func failureBar(_ failure: McpPathSyncFailure) -> some View {
        VStack(alignment: .leading, spacing: DS.Space.sm) {
            HStack(alignment: .top, spacing: DS.Space.sm) {
                Image(systemName: "xmark.octagon.fill")
                    .foregroundStyle(DS.StatusColor.fail)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("同步 \(failure.label) MCP 失败")
                        .font(DS.Typo.rowTitle)
                    Text(failure.message)
                        .font(DS.Typo.caption)
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    if !failure.path.isEmpty {
                        Text(failure.path)
                            .font(DS.Typo.mono)
                            .foregroundStyle(.tertiary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                }
                Spacer(minLength: DS.Space.sm)
            }
            HStack(spacing: DS.Space.sm) {
                Button("重试") { model.requestMCPSync() }
                    .buttonStyle(.pressableProminent)
                    .disabled(model.isRunning)
                if !failure.path.isEmpty {
                    Button("打开配置") {
                        model.openPath(URL(fileURLWithPath: failure.path))
                    }
                    .buttonStyle(.pressable)
                }
            }
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.fail.opacity(0.08), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func degradedBar(_ text: String) -> some View {
        HStack(alignment: .top, spacing: DS.Space.sm) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(DS.StatusColor.warn)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(text)
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                Text("换库本身已生效，不影响本 App 使用；可稍后重试检查。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.tertiary)
            }
            Spacer(minLength: DS.Space.sm)
            Button("重试") { model.refreshMCPPathStatus() }
                .buttonStyle(.pressable)
                .disabled(model.mcpPathCheckLoading)
        }
        .padding(DS.Space.md)
        .background(DS.StatusColor.warn.opacity(0.08), in: RoundedRectangle(cornerRadius: DS.Radius.card))
    }

    private func infoRow(_ text: LocalizedStringKey) -> some View {
        HStack(spacing: DS.Space.sm) {
            Image(systemName: "info.circle")
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
            Text(text)
                .font(DS.Typo.caption)
                .foregroundStyle(.secondary)
            Spacer(minLength: DS.Space.sm)
            Button("重新检查") { model.refreshMCPPathStatus() }
                .buttonStyle(.pressable)
        }
    }
}

struct MCPSyncConfirmationSheet: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: DS.Space.md) {
            Text("立即同步 MCP？")
                .font(DS.Typo.sectionTitle)
            if let confirmation = model.mcpPathSyncConfirmation {
                VStack(alignment: .leading, spacing: DS.Space.sm) {
                    ForEach(confirmation.targets) { target in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(target.label).font(DS.Typo.rowTitle)
                            Text(target.path)
                                .font(DS.Typo.mono)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .help(target.path)
                            Text(target.state == "missing_env"
                                 ? "MCP 未绑定当前库路径（可能为 HTTP 或手工配置）：\(target.change)；同步后将改写为标准 stdio 并写入新库 env"
                                 : "旧路径 → 新路径：\(target.change)")
                                .font(DS.Typo.caption)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(DS.Space.sm)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: DS.Radius.control))
                    }
                }
                Text("会重新注册 chatsift-wiki，保留其他 MCP 服务，写前备份到 .codex-backups/；将使用当前 App 的新库路径，不改全局配置。同步完成后请重启对应 Agent 让新配置生效。")
                    .font(DS.Typo.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Spacer()
                Button("取消") { model.cancelMCPSync() }
                    .buttonStyle(.pressable)
                Button("确认同步") { model.confirmMCPSync() }
                    .buttonStyle(.pressableProminent)
                    .disabled(model.isRunning
                              || model.mcpPathSyncConfirmation?.targets.isEmpty == true)
            }
        }
        .padding(DS.Space.xl)
        .frame(width: 560)
    }
}
