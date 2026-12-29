import Foundation
import Testing
@testable import ChatSift

@Suite("退出状态语义文案")
struct ExitStatusPresentationTests {
    @Test func mapsKnownExitCodesToSemanticTitlesAndTones() {
        let success = ExitStatusPresentation.describe(code: 0)
        #expect(success.title == "成功")
        #expect(success.tone == .ok)
        #expect(success.kind == .success)

        let failure = ExitStatusPresentation.describe(code: 1)
        #expect(failure.title == "执行失败")
        #expect(failure.tone == .fail)

        let usage = ExitStatusPresentation.describe(code: 2)
        #expect(usage.kind == .usage)
        #expect(usage.title == "参数或用法有误")
        #expect(usage.tone == .warn)

        let empty = ExitStatusPresentation.describe(code: 3)
        #expect(empty.kind == .empty)
        #expect(empty.title == "没有可处理内容")

        let conflict = ExitStatusPresentation.describe(code: 4)
        #expect(conflict.kind == .conflict)
        #expect(conflict.title == "内容已被修改")

        let busy = ExitStatusPresentation.describe(code: 5)
        #expect(busy.kind == .busy)
        #expect(busy.title == "已有任务正在运行")
    }

    @Test func cancelledOverridesFailureAndUnknownCodesStayReadable() {
        let cancelled = ExitStatusPresentation.describe(code: 1, cancelled: true)
        #expect(cancelled.kind == .terminated)
        #expect(cancelled.title == "已中断")

        let unknown = ExitStatusPresentation.describe(code: 99)
        #expect(unknown.title == "执行失败")
        #expect(!unknown.detail.contains("99"))

        let record = RunRecord(
            title: "测试",
            command: "compile",
            startedAt: Date(),
            duration: 1,
            exitCode: 5,
            cancelled: false,
            tail: []
        )
        #expect(record.statusText == "已有任务正在运行")
        #expect(!record.statusText.contains("5"))
    }

    @Test func userFacingMessagesNeverLeakRawExitLabels() {
        let titles = [0, 1, 2, 3, 4, 5, 7].map { ExitStatusPresentation.shortTitle(for: Int32($0)) }
        for title in titles {
            #expect(!title.contains("退出码"))
            #expect(!title.lowercased().contains("exit"))
        }
        #expect(ExitStatusPresentation.fallbackReason(for: 2) == "参数或用法有误")
    }
}
