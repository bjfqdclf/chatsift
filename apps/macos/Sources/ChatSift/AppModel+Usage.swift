import Foundation

@MainActor
extension AppModel {
    var modelUsageState: ModelUsageState { modelUsageStore.state }

    /// 打开活动页的模型用量分段。
    func openModelUsage() {
        activityTab = .usage
        section = .activity
        reloadModelUsageIfNeeded()
    }

    /// 进入用量页时加载一次；已有结果或正在加载时不重复请求。
    func reloadModelUsageIfNeeded() {
        if modelUsageStore.state == .idle {
            loadModelUsage()
        }
    }

    /// 显式刷新（切换时间范围 / 筛选 / 点击刷新都走这里）。
    func loadModelUsage() {
        modelUsageStore.load(binary: binaryURL, environment: envForChild)
    }

    func cancelModelUsage() {
        modelUsageStore.cancel()
    }

    func refreshModelUsage() {
        loadModelUsage()
    }
}
