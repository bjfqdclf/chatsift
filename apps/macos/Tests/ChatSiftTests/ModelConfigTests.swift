import Foundation
import Testing
@testable import ChatSift

struct ModelConfigNoteTests {
    @Test func parsesModelCliNotes() {
        let ok = ModelConfigStore.note(for: "连接成功：m 可用（0.4 秒）")
        #expect(ok?.level == .ok)
        #expect(ok?.text.contains("连接成功") == true)

        let wrote = ModelConfigStore.note(for: "已写入 /tmp/.env")
        #expect(wrote?.level == .ok)
        #expect(wrote?.text.contains("已保存到") == true)

        let failed = ModelConfigStore.note(for: "连接失败：401 Unauthorized")
        #expect(failed?.level == .fail)
        let unsaved = ModelConfigStore.note(for: "未保存：原配置保持不变")
        #expect(unsaved?.level == .fail)
        #expect(ModelConfigStore.note(for: "写入配置失败：磁盘满")?.level == .fail)

        let skipped = ModelConfigStore.note(for: "已跳过连接测试（可稍后运行 sift model test）")
        #expect(skipped?.level == .warn)
        #expect(skipped?.text.contains("已跳过连接测试") == true)

        let cleared = ModelConfigStore.note(for: "已清除大模型接口配置：/tmp/.env")
        #expect(cleared?.level == .warn)
        #expect(ModelConfigStore.note(for: "普通日志") == nil)
    }
}

@MainActor
struct ModelSaveFinishTests {
    private func makeModel() throws -> (AppModel, UserDefaults, String) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        defaults.removePersistentDomain(forName: suite)
        return (AppModel(defaults: defaults), defaults, suite)
    }

    @Test func finishSetSuccessReloadsConfig() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let fresh = ModelConfig(baseURL: "https://new/v1", apiKey: "sk-new", model: "new-model")
        var loads = 0
        model.modelConfigLoader = {
            loads += 1
            return fresh
        }

        model.finishModel(code: 0, arguments: ["model", "set", "--model", "new-model"])

        #expect(loads == 1)
        #expect(model.savedModel == fresh)
        #expect(model.modelBaseURL == "https://new/v1")
        #expect(model.modelAPIKey == "sk-new")
        #expect(model.modelName == "new-model")
    }

    @Test func finishSetFailureKeepsSavedConfigAndDraft() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }
        let before = model.savedModel
        var loads = 0
        model.modelConfigLoader = {
            loads += 1
            return ModelConfig(baseURL: "https://bad/v1", apiKey: "sk-bad", model: "bad")
        }
        model.modelBaseURL = "https://draft/v1"
        model.modelAPIKey = "sk-draft"
        model.modelName = "draft-model"

        model.finishModel(code: 1, arguments: ["model", "set", "--model", "draft-model"])

        #expect(loads == 0)
        #expect(model.savedModel == before)
        #expect(model.modelBaseURL == "https://draft/v1")
        #expect(model.modelAPIKey == "sk-draft")
        #expect(model.modelName == "draft-model")
        #expect(model.modelStatus?.level == .fail)
        #expect(model.modelStatus?.text.contains("原配置仍生效") == true)
    }
}
