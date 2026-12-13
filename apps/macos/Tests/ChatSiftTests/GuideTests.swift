import Foundation
import Testing
@testable import ChatSift

struct GuideStepTests {
    @Test func ordersSteps() {
        #expect(GuideStep.allCases == [.welcome, .cli, .model, .agents, .vault, .firstRun])
        #expect(GuideStep.count == 6)
        #expect(GuideStep.welcome.next == .cli)
        #expect(GuideStep.cli.next == .model)
        #expect(GuideStep.cli.previous == .welcome)
        #expect(GuideStep.welcome.previous == nil)
        #expect(GuideStep.firstRun.next == nil)
        #expect(GuideStep.firstRun.isLast)
        #expect(!GuideStep.vault.isLast)
    }

    @Test func mapsStepsToPages() {
        #expect(GuideStep.welcome.section == nil)
        #expect(GuideStep.cli.section == .cli)
        #expect(GuideStep.model.section == .settings)
        #expect(GuideStep.agents.section == .integrations)
        #expect(GuideStep.vault.section == .settings)
        #expect(GuideStep.firstRun.section == .summarize)
    }

    @Test func shortTitlesAreUnique() {
        let titles = GuideStep.allCases.map(\.shortTitle)
        #expect(Set(titles).count == titles.count)
    }
}

@MainActor
struct GuideFlowTests {
    private func makeModel() throws -> (AppModel, UserDefaults, String) {
        let suite = "ChatSiftTests.\(UUID())"
        let defaults = try #require(UserDefaults(suiteName: suite))
        return (AppModel(defaults: defaults), defaults, suite)
    }

    @Test func firstLaunchOpensGuideOnce() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }

        #expect(!model.showsGuide)
        model.presentGuideIfNeeded()
        #expect(model.showsGuide)
        #expect(model.guideStep == .welcome)

        // 关掉之后不再自动弹。
        model.dismissGuide()
        #expect(!model.showsGuide)
        model.presentGuideIfNeeded()
        #expect(!model.showsGuide)
    }

    @Test func walkingToTheEndMarksGuideSeen() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }

        model.presentGuideIfNeeded()
        for _ in 0..<(GuideStep.count - 1) {
            #expect(!model.guideStep.isLast)
            model.advanceGuide()
        }
        #expect(model.guideStep == .firstRun)
        model.advanceGuide()
        #expect(!model.showsGuide)

        let reopened = AppModel(defaults: defaults)
        reopened.presentGuideIfNeeded()
        #expect(!reopened.showsGuide)
    }

    @Test func jumpingToAPageKeepsGuidePending() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }

        model.presentGuideIfNeeded()
        model.jumpToGuideStep(.agents)
        model.openSectionFromGuide(.integrations)
        #expect(!model.showsGuide)
        #expect(model.section == .integrations)

        // 跳去处理不等于看过了：下次启动还会提醒。
        let relaunched = AppModel(defaults: defaults)
        relaunched.presentGuideIfNeeded()
        #expect(relaunched.showsGuide)
        #expect(relaunched.guideStep == .welcome)
    }

    @Test func rewindingStopsAtFirstStep() throws {
        let (model, defaults, suite) = try makeModel()
        defer { defaults.removePersistentDomain(forName: suite) }

        model.presentGuide()
        model.rewindGuide()
        #expect(model.guideStep == .welcome)
        model.jumpToGuideStep(.vault)
        model.rewindGuide()
        #expect(model.guideStep == .agents)
    }
}
